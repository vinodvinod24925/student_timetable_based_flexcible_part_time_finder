"""MCP tool boundary for the CWD orchestrator (stdio transport)."""
from mcp.server.fastmcp import FastMCP
from .main import Profile, Job, MatchRequest, match
from pydantic import ValidationError
import logging
logger=logging.getLogger("studentflex.mcp")

mcp = FastMCP("studentflex-tools")

@mcp.tool()
def check_shift_compatibility(profile: dict, job: dict) -> dict:
    """Deterministically check eligibility and schedule fit for one supplied job."""
    try:
        result=match(MatchRequest(profile=Profile.model_validate(profile),jobs=[Job.model_validate(job)]))
        return result[0]
    except ValidationError as exc:
        logger.warning("MCP compatibility input validation failed")
        return {"error":{"type":"validation_error","message":"Profile or job input is invalid","details":exc.errors(include_input=False)}}
    except Exception:
        logger.exception("MCP compatibility tool failed")
        return {"error":{"type":"tool_error","message":"Compatibility check failed"}}

@mcp.tool()
def evaluate_job_trust(job: dict) -> dict:
    """Flag common suspicious job claims without asserting verification."""
    try: item=Job.model_validate(job)
    except ValidationError as exc: return {"error":{"type":"validation_error","message":"Job input is invalid","details":exc.errors(include_input=False)}}
    text=item.description.lower(); flags=[]
    if any(x in text for x in ("registration fee","pay upfront","security deposit","processing fee")): flags.append("Upfront payment request")
    if not item.source_url.startswith("https://"): flags.append("Source URL is not HTTPS")
    if item.hourly_pay is not None and item.hourly_pay>5000: flags.append("Unusually high hourly pay")
    return {"status":"suspicious" if flags else "unverified","risk_flags":flags,"verified":False}

@mcp.tool()
def analyse_job_details(job: dict) -> dict:
    """Return deterministic job requirements and missing fields."""
    try: item=Job.model_validate(job)
    except ValidationError as exc: return {"error":{"type":"validation_error","message":"Job input is invalid","details":exc.errors(include_input=False)}}
    return {"title":item.title,"category":item.category,"required_skills":item.required_skills,"shift":item.shift.model_dump(mode="json") if item.shift else None,"salary_hourly":item.hourly_pay,"missing":[name for name,value in (("salary",item.hourly_pay),("shift",item.shift),("commute",item.commute_minutes),("eligibility",item.minimum_age)) if value is None],"method":"deterministic schema extraction"}

@mcp.tool()
def estimate_commute_status(job: dict, maximum_minutes: int) -> dict:
    """Report supplied route metadata without inventing a route estimate."""
    try: item=Job.model_validate(job)
    except ValidationError as exc: return {"error":{"type":"validation_error","message":"Job input is invalid","details":exc.errors(include_input=False)}}
    if item.commute_minutes is None: return {"status":"unknown","minutes":None,"distance_km":item.commute_distance_km,"reason":"No permitted routing provider or supplied route estimate"}
    return {"status":"within_limit" if item.commute_minutes+item.travel_buffer_minutes<=maximum_minutes else "over_limit","minutes":item.commute_minutes,"buffer_minutes":item.travel_buffer_minutes,"distance_km":item.commute_distance_km}

@mcp.tool()
def list_tool_capabilities() -> dict:
    """Describe the available deterministic StudentFlex tool."""
    return {"tools":["check_shift_compatibility","analyse_job_details","estimate_commute_status","evaluate_job_trust"],"limitations":["No external routing provider configured","No employer identity verification provider configured"]}

if __name__ == "__main__":
    mcp.run()
