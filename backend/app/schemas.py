"""Shared worker output schemas to validate agent handoffs."""
from typing import Any, Literal
from pydantic import BaseModel, Field

class WorkerResult(BaseModel):
    agent_id:str
    status:Literal["succeeded","partial","failed"]
    data:dict[str,Any]=Field(default_factory=dict)
    uncertainty:list[str]=Field(default_factory=list)

class CommuteResult(BaseModel):
    status:Literal["known","unknown","over_limit"]
    minutes:int|None=None
    distance_km:float|None=None
    buffer_minutes:int=0
    source:str|None=None
    uncertainty:str|None=None

class TrustResult(BaseModel):
    status:Literal["employer_verified","source_confirmed","unverified","suspicious","expired"]
    risk_flags:list[str]=Field(default_factory=list)
    evidence:list[str]=Field(default_factory=list)

class MatchResult(BaseModel):
    score:int=Field(ge=0,le=100)
    eligible:bool
    components:dict[str,float]
    reasons:list[str]=Field(default_factory=list)
    blockers:list[str]=Field(default_factory=list)
    missing_information:list[str]=Field(default_factory=list)
