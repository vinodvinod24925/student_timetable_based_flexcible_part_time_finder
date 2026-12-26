import asyncio
import sys
import time
import unittest
from pathlib import Path
sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from app.orchestration import DelegatorAgent, WorkerAgent

class OrchestrationTests(unittest.IsolatedAsyncioTestCase):
    def test_unknown_and_circular_dependencies_rejected(self):
        d=DelegatorAgent({"a":WorkerAgent("a",lambda x: asyncio.sleep(0,result={}))})
        with self.assertRaisesRegex(ValueError,"Unknown dependencies"):
            d.validate([{"name":"x","agent":"a","depends_on":["missing"]}])
        with self.assertRaisesRegex(ValueError,"circular"):
            d.validate([{"name":"x","agent":"a","depends_on":["y"]},{"name":"y","agent":"a","depends_on":["x"]}])
    async def test_independent_tasks_run_concurrently(self):
        async def slow(_): await asyncio.sleep(.1); return {"ok":True}
        d=DelegatorAgent({"a":WorkerAgent("a",slow)},timeout=1)
        start=time.monotonic()
        trace=await d.run("w",[{"name":"one","agent":"a"},{"name":"two","agent":"a"}],{})
        self.assertLess(time.monotonic()-start,.19)
        self.assertEqual([x.status for x in trace],["succeeded","succeeded"])
    async def test_bounded_retry_and_failure_propagation(self):
        calls=0
        async def fail(_):
            nonlocal calls; calls+=1; raise RuntimeError("expected")
        d=DelegatorAgent({"a":WorkerAgent("a",fail)},timeout=1)
        trace=await d.run("w",[{"name":"bad","agent":"a","max_attempts":2},{"name":"next","agent":"a","depends_on":["bad"]}],{})
        self.assertEqual(calls,2)
        self.assertEqual([x.status for x in trace],["failed","failed","skipped"])

if __name__ == "__main__": unittest.main()
