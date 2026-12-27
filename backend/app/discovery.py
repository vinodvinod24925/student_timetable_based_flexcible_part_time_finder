"""Permitted, provenance-preserving job discovery connectors.

No scraper is enabled by default. Integrations must be explicitly configured with an
authorised source endpoint and credentials. Employer-submitted records are handled
through the authenticated employer API, not invented by discovery.
"""
from __future__ import annotations
import os
from dataclasses import dataclass
from datetime import datetime, timezone
from typing import Any
import httpx

@dataclass
class DiscoveryResult:
    source: str
    jobs: list[dict[str, Any]]
    status: str
    uncertainty: list[str]

class JsonFeedConnector:
    def __init__(self,name:str,url:str,token:str|None=None): self.name,self.url,self.token=name,url,token
    async def fetch(self)->DiscoveryResult:
        headers={"Authorization":f"Bearer {self.token}"} if self.token else {}
        try:
            async with httpx.AsyncClient(timeout=12,follow_redirects=False) as client:
                response=await client.get(self.url,headers=headers); response.raise_for_status(); body=response.json()
            records=body.get("jobs",[]) if isinstance(body,dict) else body
            if not isinstance(records,list): raise ValueError("Feed must return a JSON list or an object containing jobs")
            jobs=[]
            for row in records:
                if not isinstance(row,dict) or not row.get("title") or not row.get("employer") or not row.get("source_url"): continue
                jobs.append({**row,"status":"unverified","source_name":self.name,"discovered_at":datetime.now(timezone.utc).isoformat()})
            return DiscoveryResult(self.name,jobs,"connected",["Source-confirmed records are not employer-verified"])
        except Exception as exc:
            return DiscoveryResult(self.name,[],"unavailable",[f"Configured source fetch failed: {type(exc).__name__}"])

def configured_connectors()->list[JsonFeedConnector]:
    connectors=[]
    for prefix in ("JOB_FEED_PRIMARY","JOB_FEED_SECONDARY"):
        url=os.getenv(prefix+"_URL")
        if url:
            if not url.startswith("https://"): continue
            connectors.append(JsonFeedConnector(prefix,url,os.getenv(prefix+"_TOKEN")))
    return connectors
