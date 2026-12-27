"""Coordinator–Worker–Delegator runtime with validated DAG handoffs."""
from __future__ import annotations
import asyncio
import time
import uuid
from datetime import datetime, timezone
from typing import Any, Awaitable, Callable, Literal
from pydantic import BaseModel, Field, ConfigDict

class TaskMessage(BaseModel):
    model_config = ConfigDict(extra="forbid")
    task_id: str = Field(default_factory=lambda: str(uuid.uuid4()))
    workflow_id: str
    agent_id: str
    task_type: str
    status: Literal["pending", "running", "succeeded", "failed", "timed_out", "skipped", "cancelled"] = "pending"
    input: dict[str, Any]
    output: dict[str, Any] | None = None
    error: dict[str, str] | None = None
    attempt: int = 0
    max_attempts: int = 2
    created_at: datetime = Field(default_factory=lambda: datetime.now(timezone.utc))
    started_at: datetime | None = None
    finished_at: datetime | None = None
    duration_ms: int | None = None

Worker = Callable[[dict[str, Any]], Awaitable[dict[str, Any]]]

class WorkerAgent:
    def __init__(self, agent_id: str, worker: Worker): self.agent_id, self.worker = agent_id, worker
    async def execute(self, task: TaskMessage, timeout: float = 8) -> TaskMessage:
        task.status = "running"; task.started_at = datetime.now(timezone.utc); started = time.monotonic()
        try:
            result = await asyncio.wait_for(self.worker(task.input), timeout)
            if not isinstance(result, dict): raise TypeError("Worker output must be a dictionary")
            task.output = result; task.status = "succeeded"
        except asyncio.TimeoutError:
            task.status = "timed_out"; task.error = {"type": "timeout", "message": f"Worker exceeded {timeout}s"}
        except asyncio.CancelledError:
            task.status = "cancelled"; task.error = {"type": "cancelled", "message": "Worker task was cancelled"}; raise
        except Exception as exc:
            task.status = "failed"; task.error = {"type": type(exc).__name__, "message": str(exc)[:300]}
        finally:
            task.finished_at = datetime.now(timezone.utc); task.duration_ms = round((time.monotonic()-started)*1000)
        return task

class DelegatorAgent:
    """Validate and execute dependency DAGs in concurrent ready batches."""
    def __init__(self, workers: dict[str, WorkerAgent], timeout: float = 8, max_attempts: int = 3):
        self.workers, self.timeout, self.max_attempts = workers, timeout, max_attempts
    def validate(self, specs: list[dict[str, Any]]) -> None:
        names = [s.get("name") for s in specs]
        if any(not isinstance(n, str) or not n for n in names) or len(set(names)) != len(names): raise ValueError("Task names must be nonempty and unique")
        known = set(names)
        for s in specs:
            if s.get("agent") not in self.workers: raise ValueError(f"Unknown worker for task {s['name']}")
            deps = s.get("depends_on", [])
            if not isinstance(deps, list) or len(set(deps)) != len(deps): raise ValueError(f"Invalid dependencies for task {s['name']}")
            unknown = set(deps)-known
            if unknown: raise ValueError(f"Unknown dependencies for task {s['name']}: {sorted(unknown)}")
            if s["name"] in deps: raise ValueError(f"Task {s['name']} depends on itself")
            attempts=s.get("max_attempts", 2)
            if not isinstance(attempts,int) or not 1 <= attempts <= self.max_attempts: raise ValueError(f"max_attempts must be between 1 and {self.max_attempts}")
        remaining={s["name"]:set(s.get("depends_on",[])) for s in specs}; resolved=set()
        while remaining:
            ready={n for n,d in remaining.items() if d <= resolved}
            if not ready: raise ValueError("Task graph contains a circular dependency")
            resolved.update(ready)
            for n in ready: remaining.pop(n)
    async def run(self, workflow_id: str, specs: list[dict[str, Any]], shared: dict[str, Any]) -> list[TaskMessage]:
        self.validate(specs)
        pending={s["name"]:s for s in specs}; completed={}; trace=[]
        while pending:
            ready=[n for n,s in pending.items() if all(d in completed for d in s.get("depends_on",[]))]
            blocked=[n for n in ready if any(completed[d].status!="succeeded" for d in pending[n].get("depends_on",[]))]
            for name in blocked:
                s=pending.pop(name); t=TaskMessage(workflow_id=workflow_id,agent_id=s["agent"],task_type=name,input={},status="skipped",error={"type":"dependency_failed","message":"A prerequisite failed"}); completed[name]=t; trace.append(t)
            ready=[n for n in ready if n not in blocked]
            async def run_one(name):
                spec=pending[name]; payload={**shared,**{d:completed[d].output for d in spec.get("depends_on",[])}}
                last=None; limit=spec.get("max_attempts",2)
                for attempt in range(1,limit+1):
                    last=await self.workers[spec["agent"]].execute(TaskMessage(workflow_id=workflow_id,agent_id=spec["agent"],task_type=name,input=payload,attempt=attempt,max_attempts=limit),self.timeout)
                    trace.append(last)
                    if last.status=="succeeded": break
                return name,last
            results=await asyncio.gather(*(run_one(n) for n in ready))
            for name,result in results: completed[name]=result; pending.pop(name)
        return trace

class CoordinatorAgent:
    def __init__(self, delegator: DelegatorAgent): self.delegator=delegator
    async def handle(self, request: dict[str, Any], specs: list[dict[str, Any]]) -> dict[str, Any]:
        workflow_id=str(uuid.uuid4()); started=datetime.now(timezone.utc)
        try:
            trace=await asyncio.wait_for(self.delegator.run(workflow_id,specs,request),timeout=max(30,self.delegator.timeout*len(specs)*2))
            matching=[t for t in trace if t.task_type=="matching" and t.status=="succeeded"]
            successful=[t for t in trace if t.status=="succeeded"]
            final=matching[-1].output if matching else {}
            status="succeeded" if matching else "failed"
            return {"workflow_id":workflow_id,"status":status,"started_at":started,"finished_at":datetime.now(timezone.utc),"recommendations":final.get("recommendations",[]),"worker_outputs":{t.task_type:t.output for t in successful},"execution_report":[t.model_dump(mode="json") for t in trace],"audit_log":[{"task_id":t.task_id,"workflow_id":t.workflow_id,"agent_id":t.agent_id,"task_type":t.task_type,"status":t.status,"attempt":t.attempt,"max_attempts":t.max_attempts,"error":t.error,"started_at":t.started_at,"finished_at":t.finished_at,"duration_ms":t.duration_ms} for t in trace]}
        except Exception as exc:
            return {"workflow_id":workflow_id,"status":"failed","started_at":started,"finished_at":datetime.now(timezone.utc),"recommendations":[],"worker_outputs":{},"execution_report":[],"audit_log":[],"error":{"type":type(exc).__name__,"message":str(exc)}}
