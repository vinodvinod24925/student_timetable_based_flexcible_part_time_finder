from datetime import datetime, time, timedelta
from typing import Literal
from fastapi import FastAPI, HTTPException, Request
from fastapi.middleware.cors import CORSMiddleware
from pydantic import BaseModel, Field, model_validator, field_validator, AnyHttpUrl
from fastapi import Depends, UploadFile, File, Response, Query
from fastapi.security import HTTPBearer, HTTPAuthorizationCredentials
from fastapi.exceptions import RequestValidationError
from fastapi.responses import JSONResponse
from sqlalchemy.orm import Session
from sqlalchemy import select
from sqlalchemy.exc import IntegrityError
from email_validator import validate_email, EmailNotValidError
import csv, io, os, re, json, zipfile
import uuid
import secrets
import threading
import logging
from collections import defaultdict, deque
from datetime import timezone
from .database import Base, engine, get_db
from . import models
from .auth import hash_password, verify_password, create_token, read_token
from .orchestration import CoordinatorAgent, DelegatorAgent, WorkerAgent
from .discovery import configured_connectors

app = FastAPI(title="StudentFlex AI", version="0.1.0", description="Flexible student work discovery and timetable matching")
@app.exception_handler(RequestValidationError)
async def safe_validation_error(_request:Request,exc:RequestValidationError):
    # Pydantic's default error payload can echo submitted values such as credentials.
    detail=[{"loc":item.get("loc",()),"msg":item.get("msg","Invalid value"),"type":item.get("type","value_error")} for item in exc.errors()]
    return JSONResponse(status_code=422,content={"detail":detail})
origins=[x.strip() for x in os.getenv("CORS_ORIGINS","http://localhost:3000,http://127.0.0.1:3000").split(",") if x.strip()]
if "*" in origins: raise RuntimeError("CORS_ORIGINS must list explicit origins when credentials are enabled")
logging.basicConfig(level=os.getenv("LOG_LEVEL","INFO"))
app.add_middleware(CORSMiddleware,allow_origins=origins,allow_credentials=True,allow_methods=["GET","POST","PUT","PATCH","DELETE","OPTIONS"],allow_headers=["Authorization","Content-Type","X-CSRF-Token"])
security=HTTPBearer(auto_error=False)
_rate_lock=threading.Lock()
_rate_events=defaultdict(deque)
_rate_redis=None
_rate_redis_failed=False
def _get_rate_redis():
    global _rate_redis,_rate_redis_failed
    url=os.getenv("RATE_LIMIT_REDIS_URL")
    if not url: return None
    if _rate_redis is not None: return _rate_redis
    if _rate_redis_failed: return None
    try:
        from redis import Redis
        client=Redis.from_url(url,socket_connect_timeout=2,socket_timeout=2,decode_responses=True)
        client.ping()
        _rate_redis=client
        return client
    except Exception as exc:
        _rate_redis_failed=True
        if os.getenv("APP_ENV","").lower()=="production":
            raise RuntimeError("Shared rate limiting is unavailable; check RATE_LIMIT_REDIS_URL and Redis health") from exc
        logging.warning("Redis rate limiter unavailable; using local development limiter")
        return None
def _limited(request, action, limit, window=60):
    host=request.client.host if request.client else "unknown"
    client=_get_rate_redis()
    if client is not None:
        import hashlib
        address=hashlib.sha256(host.encode("utf-8")).hexdigest()[:24]
        key=f"studentflex:rate:{action}:{address}"
        try:
            count=client.incr(key)
            if count==1: client.expire(key,window)
            if count>limit:
                retry=max(1,int(client.ttl(key) or window))
                raise HTTPException(429,"Too many requests. Try again later.",headers={"Retry-After":str(retry)})
            return
        except HTTPException: raise
        except Exception as exc:
            if os.getenv("APP_ENV","").lower()=="production": raise HTTPException(503,"Shared rate limiting is temporarily unavailable") from exc
            _rate_redis=None; _rate_redis_failed=True
            logging.warning("Redis rate limiter request failed; using local development limiter")
    now=datetime.now(timezone.utc).timestamp(); key=(host,action)
    with _rate_lock:
        events=_rate_events[key]
        while events and now-events[0]>=window: events.popleft()
        if len(events)>=limit: raise HTTPException(429,"Too many requests. Try again later.",headers={"Retry-After":str(window)})
        events.append(now)
def _cookie_mode(): return os.getenv("AUTH_COOKIE_MODE","true").lower()=="true"
def _set_auth_cookies(response, access, refresh_token):
    prod=os.getenv("APP_ENV","").lower()=="production"
    same_site=os.getenv("AUTH_COOKIE_SAMESITE","none" if prod else "lax").lower()
    secure=prod or os.getenv("AUTH_COOKIE_SECURE","false").lower()=="true"
    response.set_cookie("sf_access",access,httponly=True,secure=secure,samesite=same_site,path="/",max_age=int(os.getenv("ACCESS_TOKEN_MINUTES","30"))*60)
    response.set_cookie("sf_refresh",refresh_token,httponly=True,secure=secure,samesite=same_site,path="/api/auth",max_age=int(os.getenv("REFRESH_TOKEN_DAYS","14"))*86400)
    response.set_cookie("sf_csrf",secrets.token_urlsafe(32),httponly=False,secure=secure,samesite=same_site,path="/")
@app.middleware("http")
async def security_headers(request:Request,call_next):
    response=await call_next(request)
    response.headers["X-Content-Type-Options"]="nosniff"
    response.headers["X-Frame-Options"]="DENY"
    response.headers["Referrer-Policy"]="strict-origin-when-cross-origin"
    response.headers["Permissions-Policy"]="camera=(), microphone=(), geolocation=()"
    if os.getenv("APP_ENV","").lower()=="production": response.headers["Strict-Transport-Security"]="max-age=31536000; includeSubDomains"
    return response
@app.on_event("startup")
def create_development_schema():
    # Schema is managed by Alembic; startup must not mutate production databases.
    if os.getenv("APP_ENV","").lower()=="production":
        if not os.getenv("RATE_LIMIT_REDIS_URL"): raise RuntimeError("Production requires RATE_LIMIT_REDIS_URL for shared API rate limiting")
        _get_rate_redis()

def current_user(request:Request,credentials:HTTPAuthorizationCredentials|None=Depends(security),db:Session=Depends(get_db)):
    cookie_token=request.cookies.get("sf_access")
    token=credentials.credentials if credentials else cookie_token
    if not token: raise HTTPException(401,"Authentication required")
    if cookie_token and not credentials and request.method not in ("GET","HEAD","OPTIONS"):
        csrf=request.cookies.get("sf_csrf"); supplied=request.headers.get("X-CSRF-Token")
        if not csrf or not supplied or not secrets.compare_digest(csrf,supplied): raise HTTPException(403,"CSRF validation failed")
        origin=request.headers.get("Origin")
        if origin and origin not in origins: raise HTTPException(403,"Origin not allowed")
    try: claims=read_token(token)
    except Exception: raise HTTPException(401,"Invalid or expired access token")
    try: uid=int(claims["sub"])
    except (ValueError,TypeError,KeyError): raise HTTPException(401,"Invalid access token")
    user=db.scalar(select(models.User).where(models.User.id==uid,models.User.is_active.is_(True)))
    if user and claims.get("ver",0)!=user.token_version: raise HTTPException(401,"Token has been revoked")
    if not user: raise HTTPException(401,"Account unavailable")
    return user

def require_role(role:str):
    def check(user=Depends(current_user)):
        if user.role!=role: raise HTTPException(403,"Insufficient role")
        return user
    return check

class RegisterInput(BaseModel):
    email: str = Field(min_length=3,max_length=320)
    password: str = Field(min_length=10,max_length=128)
    role: Literal["student","employer"]="student"
    name: str | None = Field(default=None,max_length=200)
class LoginInput(BaseModel): email:str=Field(min_length=3,max_length=320); password:str=Field(min_length=1,max_length=128)
class RefreshInput(BaseModel): refresh_token:str
class ProfileInput(BaseModel):
    name:str|None=Field(default=None,max_length=200); course:str|None=Field(default=None,max_length=200); year:int|None=Field(default=None,ge=1,le=12); college:str|None=Field(default=None,max_length=250); college_location:str|None=Field(default=None,max_length=400)
    locality:str|None=Field(default=None,max_length=300); precise_location_consent:bool=False; skills:list[str]=Field(default_factory=list,max_length=50); work_experience:str|None=Field(default=None,max_length=10000)
    preferred_categories:list[str]=Field(default_factory=list,max_length=50); work_mode:Literal["online","offline","both"]="both"; preferred_days:list[int]=Field(default_factory=list,max_length=7)
    preferred_shifts:list[str]=Field(default_factory=list,max_length=20); minimum_hourly_pay:float|None=Field(default=None,ge=0); max_commute_km:float=Field(default=5,gt=0,le=100)
    max_commute_minutes:int=Field(default=45,ge=0,le=240); max_weekly_hours:float=Field(default=20,gt=0,le=60)
class EventInput(BaseModel):
    day:int=Field(ge=0,le=6)
    start:time
    end:time
    subject:str=Field(min_length=1,max_length=200)
    location:str|None=None
    @model_validator(mode="after")
    def valid_interval(self):
        if self.start>=self.end: raise ValueError("Event start must be before end")
        return self
class TimetableInput(BaseModel):
    events:list[EventInput]=Field(max_length=200)
    confirmed:bool=False
    title:str="Weekly timetable"

class PersonalSlot(BaseModel):
    day:int=Field(ge=0,le=6); start:time; end:time
    @model_validator(mode='after')
    def valid_interval(self):
        if self.start>=self.end: raise ValueError('Personal unavailable period must start before it ends')
        return self
class PersonalUnavailableInput(BaseModel): slots:list[PersonalSlot]=Field(default_factory=list,max_length=100)

class EmployerJobInput(BaseModel):
    title:str=Field(min_length=2,max_length=250); description:str=Field(min_length=10,max_length=20000); category:str=Field(min_length=2,max_length=100)
    work_mode:Literal["online","offline"]; hourly_pay:float|None=Field(default=None,ge=0); source_url:str=Field(min_length=8,max_length=1000)
    commute_minutes:int|None=Field(default=None,ge=0,le=600); commute_distance_km:float|None=Field(default=None,ge=0,le=1000)
    required_skills:list[str]=Field(default_factory=list,max_length=50); payment_period:str|None=Field(default=None,max_length=30); shifts:list[EventInput]=Field(default_factory=list,max_length=50)
    @field_validator("source_url")
    @classmethod
    def require_http_source(cls,value):
        parsed=AnyHttpUrl(value)
        return str(parsed)

class JobStatusInput(BaseModel): status:Literal["employer_submitted","expired"]
class EmployerProfileInput(BaseModel): name:str=Field(min_length=2,max_length=250)
class ApplicationStatusInput(BaseModel): status:Literal["reviewing","shortlisted","rejected","hired"]
class JobReportInput(BaseModel): reason:str=Field(min_length=5,max_length=1000)

def _student_profile(user,db):
    p=db.scalar(select(models.StudentProfile).where(models.StudentProfile.user_id==user.id))
    if not p: raise HTTPException(404,"Student profile not found")
    return p

def _availability(profile,db):
    slots=db.scalars(select(models.AvailabilitySlot).where(models.AvailabilitySlot.profile_id==profile.id)).all()
    return [Slot(day=s.day,start=time.fromisoformat(s.start),end=time(23,59,59) if s.end=="24:00" else time.fromisoformat(s.end),kind=s.kind) for s in slots]

@app.put("/api/timetable")
def save_timetable(body:TimetableInput,user=Depends(require_role("student")),db:Session=Depends(get_db)):
    p=_student_profile(user,db)
    if not body.confirmed: raise HTTPException(422,"Confirm timetable entries before saving")
    if not body.events: raise HTTPException(422,"At least one timetable event is required")
    events=[e.model_dump() for e in body.events]
    for i,a in enumerate(events):
        for b in events[i+1:]:
            if a["day"]==b["day"] and a["start"]<b["end"] and b["start"]<a["end"]: raise HTTPException(422,"Timetable events overlap")
    existing_tt=db.scalars(select(models.Timetable).where(models.Timetable.profile_id==p.id)).all()
    for old in existing_tt: db.delete(old)
    timetable=models.Timetable(profile_id=p.id,title=body.title,confirmed=True)
    timetable.events=[models.TimetableEvent(day=e["day"],start=e["start"].strftime("%H:%M"),end=e["end"].strftime("%H:%M"),subject=e["subject"],location=e["location"]) for e in events]
    db.add(timetable)
    existing=db.scalars(select(models.AvailabilitySlot).where(models.AvailabilitySlot.profile_id==p.id)).all()
    for slot in existing: db.delete(slot)
    availability_count=0
    for day in range(7):
        busy=sorted([(e["start"].strftime("%H:%M"),e["end"].strftime("%H:%M")) for e in events if e["day"]==day])
        for start,end in zip(["00:00"]+[x[1] for x in busy],[x[0] for x in busy]+["24:00"]):
            if start<end: db.add(models.AvailabilitySlot(profile_id=p.id,day=day,start=start,end=end,kind="available")); availability_count+=1
        for start,end in busy: db.add(models.AvailabilitySlot(profile_id=p.id,day=day,start=start,end=end,kind="class"))
    db.commit(); db.refresh(timetable)
    total_hours=sum(((datetime.combine(datetime.today(),time(23,59,59) if s.end=="24:00" else time.fromisoformat(s.end))-datetime.combine(datetime.today(),time.fromisoformat(s.start))).total_seconds()/3600) for s in db.scalars(select(models.AvailabilitySlot).where(models.AvailabilitySlot.profile_id==p.id,models.AvailabilitySlot.kind=="available")).all())
    return {"id":timetable.id,"confirmed":True,"events":len(events),"availability_slots":availability_count,"free_days":len({s.day for s in db.scalars(select(models.AvailabilitySlot).where(models.AvailabilitySlot.profile_id==p.id,models.AvailabilitySlot.kind=="available")).all()}),"available_hours_per_week":round(total_hours,2)}

@app.get("/api/timetable")
def get_timetable(user=Depends(require_role("student")),db:Session=Depends(get_db)):
    p=_student_profile(user,db)
    tt=db.scalar(select(models.Timetable).where(models.Timetable.profile_id==p.id,models.Timetable.confirmed.is_(True)).order_by(models.Timetable.updated_at.desc()))
    if not tt: return {"confirmed":False,"events":[],"availability":[]}
    events=db.scalars(select(models.TimetableEvent).where(models.TimetableEvent.timetable_id==tt.id)).all()
    return {"id":tt.id,"title":tt.title,"confirmed":True,"events":[{"day":x.day,"start":x.start,"end":x.end,"subject":x.subject,"location":x.location} for x in events],"availability":[x.model_dump(mode="json") for x in _availability(p,db)]}

@app.put('/api/availability/unavailable')
def set_personal_unavailable(body:PersonalUnavailableInput,user=Depends(require_role('student')),db:Session=Depends(get_db)):
    p=_student_profile(user,db)
    tt=db.scalar(select(models.Timetable).where(models.Timetable.profile_id==p.id,models.Timetable.confirmed.is_(True)).order_by(models.Timetable.updated_at.desc()))
    if not tt: raise HTTPException(409,'Confirm a timetable before configuring availability')
    existing=db.scalars(select(models.AvailabilitySlot).where(models.AvailabilitySlot.profile_id==p.id,models.AvailabilitySlot.kind=='unavailable')).all()
    for slot in existing: db.delete(slot)
    classes=db.scalars(select(models.AvailabilitySlot).where(models.AvailabilitySlot.profile_id==p.id,models.AvailabilitySlot.kind=='class')).all()
    busy_by_day={d:[] for d in range(7)}
    for s in classes: busy_by_day[s.day].append((s.start,s.end))
    for s in body.slots:
        start=s.start.strftime('%H:%M'); end=s.end.strftime('%H:%M')
        if any(start<b and a<end for a,b in busy_by_day[s.day]): raise HTTPException(422,'Unavailable period overlaps a class')
        db.add(models.AvailabilitySlot(profile_id=p.id,day=s.day,start=start,end=end,kind='unavailable')); busy_by_day[s.day].append((start,end))
    db.flush()
    for a in db.scalars(select(models.AvailabilitySlot).where(models.AvailabilitySlot.profile_id==p.id,models.AvailabilitySlot.kind=='available')).all(): db.delete(a)
    for day,periods in busy_by_day.items():
        periods.sort(); merged=[]
        for start,end in periods:
            if merged and start<merged[-1][1]: merged[-1]=(merged[-1][0],max(end,merged[-1][1]))
            else: merged.append((start,end))
        for start,end in zip(['00:00']+[x[1] for x in merged],[x[0] for x in merged]+['24:00']):
            if start<end: db.add(models.AvailabilitySlot(profile_id=p.id,day=day,start=start,end=end,kind='available'))
    db.commit()
    slots=db.scalars(select(models.AvailabilitySlot).where(models.AvailabilitySlot.profile_id==p.id,models.AvailabilitySlot.kind=='available')).all()
    minutes=sum(((datetime.combine(datetime.today(),time(23,59,59) if s.end=='24:00' else time.fromisoformat(s.end))-datetime.combine(datetime.today(),time.fromisoformat(s.start))).total_seconds()/60) for s in slots)
    return {'unavailable_periods':len(body.slots),'available_slots':len(slots),'available_hours_per_week':round(minutes/60,2)}

@app.post("/api/timetable/upload")
async def upload_timetable(request:Request,file:UploadFile=File(...),user=Depends(require_role("student"))):
    _limited(request,"timetable-upload",20,3600)
    name=(file.filename or "").lower(); data=await file.read((int(os.getenv("MAX_UPLOAD_MB","10"))*1024*1024)+1)
    if len(data)>int(os.getenv("MAX_UPLOAD_MB","10"))*1024*1024: raise HTTPException(413,"Upload too large")
    ext=os.path.splitext(name)[1]
    allowed={".csv",".xlsx",".xls",".pdf",".png",".jpg",".jpeg"}
    if ext not in allowed: raise HTTPException(415,"Unsupported timetable file type")
    if ext==".pdf" and not data.startswith(b"%PDF-"): raise HTTPException(415,"Invalid PDF file")
    if ext==".xlsx" and not data.startswith(b"PK"): raise HTTPException(415,"Invalid spreadsheet file")
    if ext==".xls" and not data.startswith(bytes.fromhex("D0CF11E0A1B11AE1")): raise HTTPException(415,"Invalid spreadsheet file")
    if ext==".xlsx":
        try:
            with zipfile.ZipFile(io.BytesIO(data)) as archive:
                if sum(item.file_size for item in archive.infolist())>50*1024*1024: raise HTTPException(413,"Expanded spreadsheet is too large")
                if "[Content_Types].xml" not in archive.namelist(): raise HTTPException(415,"Invalid spreadsheet file")
        except zipfile.BadZipFile: raise HTTPException(415,"Invalid spreadsheet file")
    if ext in (".png",) and not data.startswith(b"\x89PNG\r\n\x1a\n"): raise HTTPException(415,"Invalid image file")
    if ext in (".jpg",".jpeg") and not data.startswith(b"\xff\xd8\xff"): raise HTTPException(415,"Invalid image file")
    events=[]; extraction="text"
    try:
        if name.endswith(".csv"):
            rows=list(csv.DictReader(io.StringIO(data.decode("utf-8-sig"))))
            for r in rows: events.append(_parse_event(r))
        elif name.endswith(".xlsx") or name.endswith(".xls"):
            import pandas as pd
            rows=pd.read_excel(io.BytesIO(data)).fillna("").to_dict(orient="records")
            events=[_parse_event(r) for r in rows]
        elif name.endswith(".pdf"):
            import fitz
            doc=fitz.open(stream=data,filetype="pdf"); text="\n".join(page.get_text() for page in doc)
            try: events=_parse_text_events(text)
            except ValueError:
                extraction="ocr_required"
                from PIL import Image
                import pytesseract
                pages=[]
                for page in doc:
                    pix=page.get_pixmap(matrix=fitz.Matrix(2,2)); pages.append(pytesseract.image_to_string(Image.open(io.BytesIO(pix.tobytes("png")))))
                events=_parse_text_events("\n".join(pages)); extraction="ocr"
        elif name.endswith((".png",".jpg",".jpeg",".webp")):
            from PIL import Image
            import pytesseract
            events=_parse_text_events(pytesseract.image_to_string(Image.open(io.BytesIO(data)))); extraction="ocr"
        else: raise HTTPException(415,"Supported formats: PDF, image, XLSX, CSV")
    except HTTPException: raise
    except Exception as exc: raise HTTPException(422,f"Could not extract timetable: {str(exc)[:160]}")
    confidence=0.95 if extraction=="text" else 0.65
    seen=set(); unique=[]; duplicates=[]
    for e in events:
        key=(e["day"],e["start"],e["end"],e["subject"].strip().casefold())
        if key in seen: duplicates.append(key); continue
        seen.add(key); unique.append(e)
    overlaps=[]
    for i,a in enumerate(unique):
        for b in unique[i+1:]:
            if a["day"]==b["day"] and a["start"]<b["end"] and b["start"]<a["end"]: overlaps.append({"first":a["subject"],"second":b["subject"],"day":a["day"]})
    return {"confirmed":False,"requires_review":True,"source_filename":file.filename,"extraction_method":extraction,"confidence":confidence,"duplicates_removed":len(duplicates),"overlaps":overlaps,"warnings":["Review all extracted entries before confirmation."]+( ["Potential overlapping classes detected."] if overlaps else []),"events":[{**e,"start":e["start"].strftime("%H:%M"),"end":e["end"].strftime("%H:%M"),"confidence":confidence} for e in unique]}

def _parse_event(row):
    lowered={str(k).strip().lower():v for k,v in row.items()}
    def get(*keys):
        for key in keys:
            for k,v in lowered.items():
                if k==key or key in k: return v
        return None
    day=get("day"); start=get("start","start time"); end=get("end","end time"); subject=get("subject","course","class")
    days={"monday":0,"tuesday":1,"wednesday":2,"thursday":3,"friday":4,"saturday":5,"sunday":6}
    if isinstance(day,str): day=days.get(day.strip().lower(),int(day) if day.strip().isdigit() else -1)
    if day is None or not 0<=int(day)<=6 or not start or not end or not subject: raise ValueError("Each row needs day, start, end, and subject")
    start_time=_normalise_time(start); end_time=_normalise_time(end)
    if start_time>=end_time: raise ValueError("Event start must be before end")
    return {"day":int(day),"start":start_time,"end":end_time,"subject":str(subject).strip(),"location":get("location","room","classroom") or None}

def _normalise_time(value):
    if hasattr(value,"strftime"): return time(value.hour,value.minute)
    raw=str(value).strip()
    for fmt in ("%H:%M","%H:%M:%S","%I:%M %p","%I:%M%p"):
        try: return datetime.strptime(raw,fmt).time()
        except ValueError: pass
    raise ValueError(f"Invalid time value: {raw[:30]}")

def _parse_text_events(text):
    events=[]; days={"mon":0,"tue":1,"wed":2,"thu":3,"fri":4,"sat":5,"sun":6}
    for line in text.splitlines():
        m=re.search(r"\b(Mon(?:day)?|Tue(?:sday)?|Wed(?:nesday)?|Thu(?:rsday)?|Fri(?:day)?|Sat(?:urday)?|Sun(?:day)?)\b.*?(\d{1,2}:\d{2})\s*(?:-|to)\s*(\d{1,2}:\d{2}).*?\s[-|:]\s*([^|,]+)",line,re.I)
        if m:
            start=_normalise_time(m.group(2)); end=_normalise_time(m.group(3))
            if start<end: events.append({"day":days[m.group(1)[:3].lower()],"start":start,"end":end,"subject":m.group(4).strip(),"location":None})
    if not events: raise ValueError("No supported timetable rows found; enter or correct events manually")
    return events

@app.post("/api/auth/logout-all",status_code=204)
def logout_all(user=Depends(current_user),db:Session=Depends(get_db)):
    user.token_version+=1
    now=datetime.now(timezone.utc)
    db.query(models.RefreshToken).filter(models.RefreshToken.user_id==user.id,models.RefreshToken.revoked_at.is_(None)).update({models.RefreshToken.revoked_at:now})
    db.commit(); return Response(status_code=204)

@app.post("/api/auth/register",status_code=201)
def register(body:RegisterInput,request:Request,db:Session=Depends(get_db)):
    _limited(request,"register",60,3600)
    try: email=validate_email(body.email,check_deliverability=False).normalized
    except EmailNotValidError as exc: raise HTTPException(422,str(exc))
    if db.scalar(select(models.User).where(models.User.email==email)): raise HTTPException(409,"Email already registered")
    user=models.User(email=email,password_hash=hash_password(body.password),role=body.role)
    db.add(user); db.flush()
    if body.role=="student": db.add(models.StudentProfile(user_id=user.id,name=body.name))
    else: db.add(models.Employer(user_id=user.id,name=body.name or email.split("@")[0]))
    try: db.commit()
    except IntegrityError:
        db.rollback(); raise HTTPException(409,"Email already registered")
    db.refresh(user)
    return {"id":user.id,"email":user.email,"role":user.role}

@app.post("/api/auth/login")
def login(body:LoginInput,request:Request,response:Response,db:Session=Depends(get_db)):
    _limited(request,"login",60,300)
    user=db.scalar(select(models.User).where(models.User.email==body.email.lower()))
    if not user or not verify_password(body.password,user.password_hash): raise HTTPException(401,"Invalid email or password")
    jti=str(uuid.uuid4()); expires=datetime.now(timezone.utc)+timedelta(days=int(os.getenv("REFRESH_TOKEN_DAYS","14")))
    db.add(models.RefreshToken(user_id=user.id,jti=jti,expires_at=expires)); db.commit()
    access=create_token(str(user.id),user.role,version=user.token_version); refresh_token=create_token(str(user.id),user.role,"refresh",user.token_version,jti)
    if _cookie_mode():
        _set_auth_cookies(response,access,refresh_token)
        return {"token_type":"cookie","user":{"id":user.id,"email":user.email,"role":user.role}}
    return {"access_token":access,"refresh_token":refresh_token,"token_type":"bearer","user":{"id":user.id,"email":user.email,"role":user.role}}

@app.post("/api/auth/refresh")
def refresh(request:Request,response:Response,body:RefreshInput|None=None,db:Session=Depends(get_db)):
    if request.cookies.get("sf_refresh"):
        csrf=request.cookies.get("sf_csrf"); supplied=request.headers.get("X-CSRF-Token")
        if not csrf or not supplied or not secrets.compare_digest(csrf,supplied): raise HTTPException(403,"CSRF validation failed")
        origin=request.headers.get("Origin")
        if origin and origin not in origins: raise HTTPException(403,"Origin not allowed")
    refresh_value=(body.refresh_token if body else None) or request.cookies.get("sf_refresh")
    if not refresh_value: raise HTTPException(401,"Refresh token required")
    try: claims=read_token(refresh_value,"refresh"); user=db.get(models.User,int(claims["sub"]))
    except Exception: user=None
    if not user or not user.is_active: raise HTTPException(401,"Invalid refresh token")
    if claims.get("ver",-1)!=user.token_version: raise HTTPException(401,"Refresh token revoked or invalid")
    stored=db.scalar(select(models.RefreshToken).where(models.RefreshToken.jti==claims.get("jti"),models.RefreshToken.user_id==user.id).with_for_update())
    now=datetime.now(timezone.utc)
    if not stored or stored.revoked_at is not None or claims.get("ver",-1)!=user.token_version: raise HTTPException(401,"Refresh token revoked or invalid")
    expiry=stored.expires_at if stored.expires_at.tzinfo else stored.expires_at.replace(tzinfo=timezone.utc)
    if expiry<=now: stored.revoked_at=now; db.commit(); raise HTTPException(401,"Refresh token expired")
    new_jti=str(uuid.uuid4()); stored.revoked_at=now; stored.replaced_by=new_jti
    db.add(models.RefreshToken(user_id=user.id,jti=new_jti,expires_at=now+timedelta(days=int(os.getenv("REFRESH_TOKEN_DAYS","14")))))
    db.commit()
    access=create_token(str(user.id),user.role,version=user.token_version); rotated=create_token(str(user.id),user.role,"refresh",user.token_version,new_jti)
    if _cookie_mode():
        _set_auth_cookies(response,access,rotated)
        return {"token_type":"cookie"}
    return {"access_token":access,"refresh_token":rotated,"token_type":"bearer"}

@app.post("/api/auth/logout",status_code=204)
def logout(request:Request,response:Response,body:RefreshInput|None=None,user=Depends(current_user),db:Session=Depends(get_db)):
    refresh_value=(body.refresh_token if body else None) or request.cookies.get("sf_refresh")
    if not refresh_value: raise HTTPException(401,"Refresh token required")
    try: claims=read_token(refresh_value,"refresh")
    except Exception: claims={}
    if str(claims.get("sub"))!=str(user.id): raise HTTPException(401,"Invalid refresh token")
    stored=db.scalar(select(models.RefreshToken).where(models.RefreshToken.jti==claims.get("jti"),models.RefreshToken.user_id==user.id))
    if stored and stored.revoked_at is None: stored.revoked_at=datetime.now(timezone.utc)
    user.token_version+=1
    db.query(models.RefreshToken).filter(models.RefreshToken.user_id==user.id,models.RefreshToken.revoked_at.is_(None)).update({models.RefreshToken.revoked_at:datetime.now(timezone.utc)})
    db.commit()
    if _cookie_mode():
        response.delete_cookie("sf_access",path="/"); response.delete_cookie("sf_refresh",path="/api/auth"); response.delete_cookie("sf_csrf",path="/")
    response.status_code=204
    return response

@app.get("/api/profile")
def get_profile(user=Depends(require_role("student")),db:Session=Depends(get_db)):
    p=db.scalar(select(models.StudentProfile).where(models.StudentProfile.user_id==user.id))
    if not p: raise HTTPException(404,"Profile not found")
    return {"name":p.name,"course":p.course,"year":p.year,"college":p.college.name if p.college else None,"college_location":p.college.location if p.college else None,"locality":p.locality,"precise_location_consent":p.precise_location_consent,"skills":[x.skill for x in p.skills],"work_experience":p.work_experience,"preferred_categories":[x.value for x in p.preferences if x.key=="category"],"preferred_days":[int(x.value) for x in p.preferences if x.key=="day"],"preferred_shifts":[x.value for x in p.preferences if x.key=="shift"],"work_mode":p.work_mode,"minimum_hourly_pay":p.min_hourly_pay,"max_commute_km":p.max_commute_km,"max_commute_minutes":p.max_commute_minutes,"max_weekly_hours":p.max_weekly_hours}

@app.put("/api/profile")
def put_profile(body:ProfileInput,user=Depends(require_role("student")),db:Session=Depends(get_db)):
    p=db.scalar(select(models.StudentProfile).where(models.StudentProfile.user_id==user.id))
    if not p: p=models.StudentProfile(user_id=user.id); db.add(p)
    for field,attr in [("name","name"),("course","course"),("year","year"),("locality","locality"),("work_experience","work_experience"),("work_mode","work_mode"),("minimum_hourly_pay","min_hourly_pay"),("max_commute_km","max_commute_km"),("max_commute_minutes","max_commute_minutes"),("max_weekly_hours","max_weekly_hours")]: setattr(p,attr,getattr(body,field))
    p.precise_location_consent=body.precise_location_consent
    college=None
    if body.college:
        college=db.scalar(select(models.College).where(models.College.name==body.college))
        if not college: college=models.College(name=body.college,location=body.college_location); db.add(college); db.flush()
        p.college_id=college.id
    elif body.college_location and p.college_id: db.get(models.College,p.college_id).location=body.college_location
    p.skills.clear(); p.skills.extend(models.StudentSkill(skill=s.strip()) for s in dict.fromkeys(body.skills) if s.strip())
    p.preferences.clear()
    p.preferences.extend(models.StudentPreference(key="category",value=x) for x in body.preferred_categories)
    p.preferences.extend(models.StudentPreference(key="day",value=str(x)) for x in body.preferred_days)
    p.preferences.extend(models.StudentPreference(key="shift",value=x) for x in body.preferred_shifts)
    db.commit(); return {"status":"saved"}

class Slot(BaseModel):
    day: int = Field(ge=0, le=6)
    start: time
    end: time
    kind: Literal["class", "unavailable", "available"] = "class"

    @model_validator(mode="after")
    def valid_interval(self):
        if self.start >= self.end: raise ValueError("Slot start must be before end")
        return self

class Profile(BaseModel):
    skills: list[str] = Field(default_factory=list)
    preferred_categories: list[str] = Field(default_factory=list)
    work_mode: Literal["online", "offline", "both"] = "both"
    max_weekly_hours: float = Field(default=20, gt=0, le=60)
    max_commute_minutes: int = Field(default=45, ge=0, le=240)
    minimum_hourly_pay: float | None = Field(default=None, ge=0)
    age: int | None = Field(default=None, ge=14, le=100)
    availability: list[Slot] = Field(default_factory=list)

class Job(BaseModel):
    id: str
    title: str
    employer: str
    description: str = ""
    category: str
    work_mode: Literal["online", "offline"]
    location: str | None = None
    hourly_pay: float | None = None
    required_skills: list[str] = Field(default_factory=list)
    minimum_age: int | None = None
    shift: Slot | None = None
    flexible: bool = False
    commute_minutes: int | None = Field(default=None, ge=0)
    travel_buffer_minutes: int = Field(default=0, ge=0, le=240)
    source_url: str
    commute_distance_km: float | None = Field(default=None,ge=0)
    status: Literal["open", "expired", "unverified", "suspicious"] = "unverified"
    discovered_at: datetime | None = None

class MatchRequest(BaseModel):
    profile: Profile
    jobs: list[Job]
    weights: dict[str, float] = Field(default_factory=lambda: {"schedule":.30,"skills":.20,"location":.15,"salary":.15,"preference":.10,"flexibility":.10})

@app.get("/health")
def health(): return {"status":"ok"}

@app.post("/api/match")
def match(req: MatchRequest):
    if set(req.weights)!={"schedule","skills","location","salary","preference","flexibility"} or abs(sum(req.weights.values())-1) > .001 or any(v < 0 for v in req.weights.values()):
        raise HTTPException(422, "Matching weights must be nonnegative and sum to 1")
    out=[]
    for job in req.jobs:
        reasons=[]; blockers=[]
        if job.status in ("expired","suspicious"): blockers.append(f"Listing is {job.status}")
        if job.minimum_age and req.profile.age and req.profile.age < job.minimum_age: blockers.append("Minimum age requirement not met")
        if job.minimum_age and req.profile.age is None: blockers.append("Age eligibility is unknown")
        if job.hourly_pay is not None and req.profile.minimum_hourly_pay is not None and job.hourly_pay < req.profile.minimum_hourly_pay: blockers.append("Pay is below the student's minimum")
        if req.profile.work_mode != "both" and job.work_mode != req.profile.work_mode: blockers.append("Work mode does not match preference")
        if job.work_mode=="offline" and job.commute_minutes is None: reasons.append("Commute duration is unknown; student review required")
        elif job.commute_minutes is not None and job.commute_minutes + job.travel_buffer_minutes > req.profile.max_commute_minutes: blockers.append("Commute and travel buffer exceed the stated limit")
        schedule=1.0
        if job.shift and job.work_mode == "offline":
            day=job.shift.day
            for s in req.profile.availability:
                if s.day==day and s.kind in ("class","unavailable") and s.start < job.shift.end and job.shift.start < s.end:
                    blockers.append("Shift overlaps a class or unavailable period"); schedule=0; break
            # Require explicit available interval; absent data is unknown, not free time.
            avail=[s for s in req.profile.availability if s.day==day and s.kind=="available"]
            if not avail: blockers.append("No explicit availability recorded for this shift"); schedule=0
            elif not any((datetime.combine(datetime.today(),a.start) <= datetime.combine(datetime.today(),job.shift.start)-timedelta(minutes=job.travel_buffer_minutes) and datetime.combine(datetime.today(),a.end) >= datetime.combine(datetime.today(),job.shift.end)+timedelta(minutes=job.travel_buffer_minutes)) for a in avail): blockers.append("Shift plus travel buffer is outside explicit availability"); schedule=0
            if schedule: reasons.append("Shift fits explicit availability")
        elif job.work_mode=="online" and job.flexible:
            reasons.append("Flexible online work can fit around classes")
        elif job.shift and job.work_mode=="online":
            if any(s.day==job.shift.day and s.kind in ("class","unavailable") and s.start < job.shift.end and job.shift.start < s.end for s in req.profile.availability): blockers.append("Shift overlaps a class or unavailable period"); schedule=0
        skills=set(x.lower() for x in req.profile.skills); needed=set(x.lower() for x in job.required_skills)
        skill=len(skills & needed)/len(needed) if needed else .5
        if needed and skill: reasons.append("Matches skills: " + ", ".join(sorted(skills & needed)))
        loc=max(0,1-(job.commute_minutes or 0)/max(1,req.profile.max_commute_minutes)) if job.work_mode=="offline" else 1
        salary=1 if req.profile.minimum_hourly_pay is None or job.hourly_pay is None else min(1,job.hourly_pay/max(req.profile.minimum_hourly_pay,1))
        pref=1 if job.category.lower() in [x.lower() for x in req.profile.preferred_categories] else .5
        flex=1 if job.flexible else .5
        score=round(100*sum(req.weights[k]*v for k,v in {"schedule":schedule,"skills":skill,"location":loc,"salary":salary,"preference":pref,"flexibility":flex}.items()))
        out.append({"job":job,"score":score,"eligible":not blockers,"blockers":blockers,"reasons":reasons,"components":{"schedule":schedule,"skills":skill,"location":loc,"salary":salary,"preference":pref,"flexibility":flex},"verification":"Source-confirmed; employer status must be reviewed" if job.status=="open" else "Unverified; inspect source before applying"})
    return sorted(out,key=lambda x:(x["eligible"],x["score"]),reverse=True)

@app.get("/api/jobs/recommendations")
def recommendations(page:int=Query(default=1,ge=1),page_size:int=Query(default=20,ge=1,le=100),work_mode:Literal["online","offline","both"]|None=None,category:str|None=None,eligible_only:bool=False,user=Depends(require_role("student")),db:Session=Depends(get_db)):
    p=_student_profile(user,db)
    tt=db.scalar(select(models.Timetable).where(models.Timetable.profile_id==p.id,models.Timetable.confirmed.is_(True)).order_by(models.Timetable.updated_at.desc()))
    if not tt: return {"items":[],"total":0,"page":page,"page_size":page_size,"empty_reason":"Confirm your timetable to receive schedule-aware recommendations."}
    events=db.scalars(select(models.TimetableEvent).where(models.TimetableEvent.timetable_id==tt.id)).all()
    availability=_availability(p,db)
    slots=[s for s in availability if s.kind=="available"]
    profile=Profile(skills=[s.skill for s in p.skills],preferred_categories=[x.value for x in p.preferences if x.key=="category"],work_mode=p.work_mode,max_weekly_hours=p.max_weekly_hours,max_commute_minutes=p.max_commute_minutes,minimum_hourly_pay=p.min_hourly_pay,availability=availability)
    stmt=select(models.Job).where(models.Job.active.is_(True))
    if work_mode and work_mode!="both": stmt=stmt.where(models.Job.work_mode==work_mode)
    if category: stmt=stmt.where(models.Job.category.ilike(f"%{category}%"))
    records=db.scalars(stmt).all()
    jobs=[]
    employer_cache={}
    for j in records:
        if j.employer_id not in employer_cache:
            employer_cache[j.employer_id]=db.get(models.Employer,j.employer_id).name if j.employer_id and db.get(models.Employer,j.employer_id) else "Employer"
        shifts=db.scalars(select(models.JobShift).where(models.JobShift.job_id==j.id)).all()
        common=dict(id=str(j.id),title=j.title,employer=employer_cache[j.employer_id],description=j.description,category=j.category,work_mode=j.work_mode,hourly_pay=j.hourly_pay,source_url=j.source_url,status="open" if j.status in ("verified","employer_verified") else "unverified",commute_minutes=j.commute_minutes,commute_distance_km=j.commute_distance_km,required_skills=json.loads(j.required_skills_json or "[]"))
        if not shifts: jobs.append(Job(**common))
        for sh in shifts:
            jobs.append(Job(**common,shift=Slot(day=sh.day,start=time.fromisoformat(sh.start),end=time.fromisoformat(sh.end),kind="class"),minimum_age=sh.min_age))
    if not jobs: return {"items":[],"total":0,"page":page,"page_size":page_size,"empty_reason":"No active job records are available yet. No vacancies were generated."}
    matched=match(MatchRequest(profile=profile,jobs=jobs))
    for item in matched:
        j=item["job"]
        item["explanation"]="; ".join(item["reasons"]+item["blockers"]) or "Scored against your confirmed schedule and preferences."
        item["commute"]={"minutes":j.commute_minutes,"distance_km":j.commute_distance_km,"status":"unknown" if j.work_mode=="offline" and j.commute_minutes is None else "provided"}
        item["eligibility"]={"eligible":item["eligible"],"reasons":item["blockers"]}
        item["job_id"]=int(j.id)
    if eligible_only: matched=[x for x in matched if x["eligible"]]
    total=len(matched); start=(page-1)*page_size
    return {"items":matched[start:start+page_size],"total":total,"page":page,"page_size":page_size,"empty_reason":None if total else "No active jobs match the selected filters and confirmed availability."}

async def profile_worker(data):
    p=Profile.model_validate(data["profile"])
    return {"profile":p.model_dump(mode="json"),"missing":[]}

async def timetable_worker(data):
    p=Profile.model_validate(data["profile"])
    return {"availability": [x.model_dump(mode="json") for x in p.availability], "explicit_slots":len([x for x in p.availability if x.kind=="available"]),"confirmed":data.get("timetable_confirmed",False),"uncertainty":[] if p.availability else ["No timetable availability supplied"]}

async def discovery_worker(data):
    jobs=[Job.model_validate(j) for j in data.get("jobs",[])]
    sources=[]; uncertainty=[]
    for connector in configured_connectors():
        result=await connector.fetch(); sources.append({"source":result.source,"status":result.status,"count":len(result.jobs)}); uncertainty.extend(result.uncertainty)
        for record in result.jobs:
            try: jobs.append(Job.model_validate(record))
            except Exception: uncertainty.append(f"A record from {result.source} failed validation")
    if not sources: uncertainty.append("No permitted external job feed is configured")
    if jobs: uncertainty.append("Caller and feed records remain subject to source verification")
    # Deduplicate only identical source URL values; do not merge unlike listings.
    unique={j.source_url:j for j in jobs}
    return {"jobs":[j.model_dump(mode="json") for j in unique.values()],"source_count":len(unique),"sources":sources,"uncertainty":uncertainty}

async def analysis_worker(data):
    jobs=data.get("discovery",{}).get("jobs",[])
    return {"jobs":jobs,"analysed_count":len(jobs),"uncertainty":["Analysis is schema/rule based; no LLM configured"]}

async def commute_worker(data):
    jobs=data.get("discovery",{}).get("jobs",[])
    return {"commute":{j["id"]:{"minutes":j.get("commute_minutes"),"distance_km":j.get("commute_distance_km"),"status":"unknown" if j.get("commute_minutes") is None else "provided","source":"caller-supplied" if j.get("commute_minutes") is not None else None} for j in jobs},"uncertainty":["No routing provider configured; missing durations remain unknown"]}

async def trust_worker(data):
    jobs=data.get("analysis",{}).get("jobs",[])
    assessed=[]
    for job in jobs:
        description=(job.get("description") or "").lower()
        flags=[]
        if any(term in description for term in ("registration fee","security deposit","pay upfront","processing fee")): flags.append("Requests an upfront fee or deposit")
        if job.get("status")=="suspicious": flags.append("Source marked listing suspicious")
        if not job.get("source_url"): flags.append("Missing source URL")
        if job.get("hourly_pay") and job.get("hourly_pay")>5000: flags.append("Unusually high hourly pay requires verification")
        assessed.append({**job,"trust_status":"suspicious" if flags else ("employer_verified" if job.get("status")=="open" else "unverified"),"risk_flags":flags})
    return {"jobs":assessed,"uncertainty":["Automated checks do not establish employer identity or guarantee legitimacy"]}

async def matching_worker(data):
    p=Profile.model_validate(data["profile"]); jobs=[Job.model_validate(j) for j in data.get("trust",{}).get("jobs",[])]
    result=match(MatchRequest(profile=p,jobs=jobs))
    return {"recommendations":result,"count":len(result),"uncertainty":[]}

async def location_worker(data):
    return {"locality":data.get("locality"),"businesses":[],"status":"not_configured","uncertainty":["No location provider configured; no nearby businesses inferred"]}

_workers={name:WorkerAgent(name,fn) for name,fn in {"student_profile":profile_worker,"timetable_intelligence":timetable_worker,"location_intelligence":location_worker,"job_discovery":discovery_worker,"job_analysis":analysis_worker,"job_matching":matching_worker,"commute_analysis":commute_worker,"trust_safety":trust_worker}.items()}
_coordinator=CoordinatorAgent(DelegatorAgent(_workers))

@app.post("/api/orchestrate")
async def orchestrate(req: MatchRequest,user=Depends(require_role("student")),db:Session=Depends(get_db)):
    """Execute the CWD workflow; jobs must be supplied from a permitted source."""
    specs=[
        {"name":"profile","agent":"student_profile","depends_on":[]},
        {"name":"timetable","agent":"timetable_intelligence","depends_on":[]},
        {"name":"location","agent":"location_intelligence","depends_on":[]},
        {"name":"discovery","agent":"job_discovery","depends_on":[]},
        {"name":"analysis","agent":"job_analysis","depends_on":["discovery"]},
        {"name":"commute","agent":"commute_analysis","depends_on":["discovery","timetable"]},
        {"name":"trust","agent":"trust_safety","depends_on":["analysis"]},
        {"name":"matching","agent":"job_matching","depends_on":["profile","timetable","commute","trust"]},
    ]
    p=_student_profile(user,db)
    tt=db.scalar(select(models.Timetable).where(models.Timetable.profile_id==p.id,models.Timetable.confirmed.is_(True)).order_by(models.Timetable.updated_at.desc()))
    if not tt: raise HTTPException(409,"Confirm a timetable before starting the student matching workflow")
    profile=req.profile.model_copy(update={"skills":[s.skill for s in p.skills],"preferred_categories":[x.value for x in p.preferences if x.key=="category"],"work_mode":p.work_mode,"minimum_hourly_pay":p.min_hourly_pay,"max_commute_minutes":p.max_commute_minutes,"max_weekly_hours":p.max_weekly_hours,"availability":_availability(p,db)})
    result=await _coordinator.handle({"profile":profile.model_dump(mode="json"),"jobs":[j.model_dump(mode="json") for j in req.jobs],"weights":req.weights,"timetable_confirmed":True},specs)
    for event in result.get("audit_log",[]):
        db.add(models.AgentExecution(workflow_id=result["workflow_id"],task_id=event["task_id"],agent_id=event["agent_id"],task_type=event["task_type"],status=event["status"],attempt=event["attempt"],duration_ms=event.get("duration_ms"),error_json=json.dumps(event["error"]) if event.get("error") else None))
    db.commit()
    return result

@app.get("/api/jobs/saved")
def saved_jobs(user=Depends(require_role("student")),db:Session=Depends(get_db)):
    rows=db.execute(select(models.Job,models.SavedJob.created_at).join(models.SavedJob,models.SavedJob.job_id==models.Job.id).where(models.SavedJob.user_id==user.id)).all()
    return [{"id":j.id,"title":j.title,"employer_id":j.employer_id,"category":j.category,"work_mode":j.work_mode,"hourly_pay":j.hourly_pay,"status":j.status,"saved_at":created} for j,created in rows]

@app.post("/api/jobs/{job_id}/save",status_code=201)
def save_job(job_id:int,user=Depends(require_role("student")),db:Session=Depends(get_db)):
    if not db.get(models.Job,job_id): raise HTTPException(404,"Job not found")
    if db.scalar(select(models.SavedJob).where(models.SavedJob.user_id==user.id,models.SavedJob.job_id==job_id)): return {"status":"already_saved"}
    db.add(models.SavedJob(user_id=user.id,job_id=job_id))
    try: db.commit()
    except IntegrityError: db.rollback(); return {"status":"already_saved"}
    return {"status":"saved"}

@app.get("/api/jobs/{job_id}")
def job_detail(job_id:int,user=Depends(require_role("student")),db:Session=Depends(get_db)):
    job=db.get(models.Job,job_id)
    if not job or not job.active: raise HTTPException(404,"Active job not found")
    employer=db.get(models.Employer,job.employer_id) if job.employer_id else None
    business=db.get(models.Business,job.business_id) if job.business_id else None
    return {"id":job.id,"title":job.title,"employer":employer.name if employer else "Employer","description":job.description,"category":job.category,"work_mode":job.work_mode,"hourly_pay":job.hourly_pay,"payment_period":job.payment_period,"location":business.address if business else None,"commute_minutes":job.commute_minutes,"commute_distance_km":job.commute_distance_km,"required_skills":json.loads(job.required_skills_json or "[]"),"status":job.status,"source_url":job.source_url,"shifts":[{"day":s.day,"start":s.start,"end":s.end,"minimum_age":s.min_age} for s in job.shifts]}

@app.post("/api/jobs/{job_id}/report",status_code=201)
def report_job(job_id:int,body:JobReportInput,user=Depends(current_user),db:Session=Depends(get_db)):
    if not db.get(models.Job,job_id): raise HTTPException(404,"Job not found")
    report=models.JobReport(job_id=job_id,user_id=user.id,reason=body.reason.strip())
    db.add(report); db.commit(); return {"status":"received"}

@app.post("/api/jobs/{job_id}/applications",status_code=201)
def apply_job(job_id:int,request:Request,user=Depends(require_role("student")),db:Session=Depends(get_db)):
    _limited(request,"student-application",40,3600)
    job=db.get(models.Job,job_id)
    if not job or not job.active: raise HTTPException(404,"Active job not found")
    approw=db.scalar(select(models.JobApplication).where(models.JobApplication.user_id==user.id,models.JobApplication.job_id==job_id))
    if approw: return {"id":approw.id,"status":approw.status}
    approw=models.JobApplication(user_id=user.id,job_id=job_id,status="saved"); db.add(approw)
    try: db.commit()
    except IntegrityError:
        db.rollback(); approw=db.scalar(select(models.JobApplication).where(models.JobApplication.user_id==user.id,models.JobApplication.job_id==job_id)); return {"id":approw.id,"status":approw.status}
    db.refresh(approw)
    return {"id":approw.id,"status":approw.status,"message":"Application tracking created; submit through the employer source if required"}

@app.get("/api/applications")
def applications(user=Depends(require_role("student")),db:Session=Depends(get_db)):
    rows=db.execute(select(models.JobApplication,models.Job).join(models.Job,models.Job.id==models.JobApplication.job_id).where(models.JobApplication.user_id==user.id)).all()
    return [{"id":a.id,"status":a.status,"job":{"id":j.id,"title":j.title,"category":j.category,"source_url":j.source_url},"created_at":a.created_at} for a,j in rows]

@app.get("/api/dashboard")
def dashboard(user=Depends(require_role("student")),db:Session=Depends(get_db)):
    p=_student_profile(user,db)
    slots=db.scalars(select(models.AvailabilitySlot).where(models.AvailabilitySlot.profile_id==p.id,models.AvailabilitySlot.kind=="available")).all()
    hours=sum((time(23,59,59) if s.end=="24:00" else time.fromisoformat(s.end)).hour*60+(time(23,59,59) if s.end=="24:00" else time.fromisoformat(s.end)).minute-(time.fromisoformat(s.start).hour*60+time.fromisoformat(s.start).minute) for s in slots)/60
    applications=len(db.scalars(select(models.JobApplication).where(models.JobApplication.user_id==user.id)).all())
    saved=len(db.scalars(select(models.SavedJob).where(models.SavedJob.user_id==user.id)).all())
    return {"available_hours_per_week":round(hours,2),"free_days":len({s.day for s in slots}),"saved_jobs":saved,"applications":applications,"confirmed_timetable":bool(db.scalar(select(models.Timetable.id).where(models.Timetable.profile_id==p.id,models.Timetable.confirmed.is_(True))))}

@app.post("/api/employer/jobs",status_code=201)
def create_employer_job(body:EmployerJobInput,request:Request,user=Depends(require_role("employer")),db:Session=Depends(get_db)):
    _limited(request,"employer-job-create",40,3600)
    employer=db.scalar(select(models.Employer).where(models.Employer.user_id==user.id))
    if not employer: raise HTTPException(404,"Employer profile missing")
    job=models.Job(employer_id=employer.id,title=body.title,description=body.description,category=body.category,work_mode=body.work_mode,hourly_pay=body.hourly_pay,source_url=body.source_url,status="employer_submitted",active=True,commute_minutes=body.commute_minutes,commute_distance_km=body.commute_distance_km,required_skills_json=json.dumps(body.required_skills),payment_period=body.payment_period)
    db.add(job); db.flush()
    for shift in body.shifts: db.add(models.JobShift(job_id=job.id,day=shift.day,start=shift.start.strftime("%H:%M"),end=shift.end.strftime("%H:%M")))
    db.commit(); db.refresh(job)
    return {"id":job.id,"status":"employer_submitted","verified":employer.verified}

@app.get("/api/employer/profile")
def get_employer_profile(user=Depends(require_role("employer")),db:Session=Depends(get_db)):
    employer=db.scalar(select(models.Employer).where(models.Employer.user_id==user.id))
    if not employer: raise HTTPException(404,"Employer profile missing")
    return {"id":employer.id,"name":employer.name,"verified":employer.verified}

@app.put("/api/employer/profile")
def put_employer_profile(body:EmployerProfileInput,user=Depends(require_role("employer")),db:Session=Depends(get_db)):
    employer=db.scalar(select(models.Employer).where(models.Employer.user_id==user.id))
    if not employer: raise HTTPException(404,"Employer profile missing")
    employer.name=body.name.strip(); db.commit(); return {"id":employer.id,"name":employer.name,"verified":employer.verified}

@app.get("/api/employer/jobs")
def employer_jobs(user=Depends(require_role("employer")),db:Session=Depends(get_db)):
    employer=db.scalar(select(models.Employer).where(models.Employer.user_id==user.id))
    jobs=db.scalars(select(models.Job).where(models.Job.employer_id==employer.id).order_by(models.Job.created_at.desc())).all()
    return [{"id":j.id,"title":j.title,"description":j.description,"category":j.category,"work_mode":j.work_mode,"hourly_pay":j.hourly_pay,"status":j.status,"active":j.active,"source_url":j.source_url} for j in jobs]

@app.patch("/api/employer/jobs/{job_id}")
def update_employer_job(job_id:int,body:EmployerJobInput,request:Request,user=Depends(require_role("employer")),db:Session=Depends(get_db)):
    _limited(request,"employer-job-update",60,3600)
    employer=db.scalar(select(models.Employer).where(models.Employer.user_id==user.id)); job=db.get(models.Job,job_id)
    if not job or job.employer_id!=employer.id: raise HTTPException(404,"Job not found")
    for field in ("title","description","category","work_mode","hourly_pay","source_url","commute_minutes","commute_distance_km","payment_period"): setattr(job,field,getattr(body,field))
    job.required_skills_json=json.dumps(body.required_skills); job.active=True
    for shift in list(job.shifts): db.delete(shift)
    for shift in body.shifts: db.add(models.JobShift(job_id=job.id,day=shift.day,start=shift.start.strftime("%H:%M"),end=shift.end.strftime("%H:%M")))
    db.commit(); return {"id":job.id,"updated":True}

@app.patch("/api/employer/jobs/{job_id}/status")
def employer_job_status(job_id:int,body:JobStatusInput,request:Request,user=Depends(require_role("employer")),db:Session=Depends(get_db)):
    _limited(request,"employer-job-status",60,3600)
    employer=db.scalar(select(models.Employer).where(models.Employer.user_id==user.id)); job=db.get(models.Job,job_id)
    if not job or job.employer_id!=employer.id: raise HTTPException(404,"Job not found")
    job.status=body.status; job.active=body.status!="expired"; db.commit(); return {"id":job.id,"status":job.status,"active":job.active}

@app.get("/api/employer/jobs/{job_id}/applications")
def employer_applicants(job_id:int,user=Depends(require_role("employer")),db:Session=Depends(get_db)):
    employer=db.scalar(select(models.Employer).where(models.Employer.user_id==user.id)); job=db.get(models.Job,job_id)
    if not job or job.employer_id!=employer.id: raise HTTPException(404,"Job not found")
    rows=db.execute(select(models.JobApplication,models.User.email).join(models.User,models.User.id==models.JobApplication.user_id).where(models.JobApplication.job_id==job_id)).all()
    return [{"application_id":a.id,"status":a.status,"created_at":a.created_at,"student_email":email} for a,email in rows]

@app.get("/api/employer/applications/{application_id}")
def employer_application_detail(application_id:int,user=Depends(require_role("employer")),db:Session=Depends(get_db)):
    employer=db.scalar(select(models.Employer).where(models.Employer.user_id==user.id))
    row=db.execute(select(models.JobApplication,models.User.email,models.Job.title).join(models.Job,models.Job.id==models.JobApplication.job_id).join(models.User,models.User.id==models.JobApplication.user_id).where(models.JobApplication.id==application_id,models.Job.employer_id==employer.id)).first()
    if not row: raise HTTPException(404,"Application not found")
    a,email,title=row
    return {"application_id":a.id,"job_id":a.job_id,"job_title":title,"status":a.status,"created_at":a.created_at,"student_email":email,"notes":a.notes}

@app.patch("/api/employer/applications/{application_id}/status")
def employer_application_status(application_id:int,body:ApplicationStatusInput,request:Request,user=Depends(require_role("employer")),db:Session=Depends(get_db)):
    _limited(request,"employer-application-status",60,3600)
    employer=db.scalar(select(models.Employer).where(models.Employer.user_id==user.id))
    row=db.execute(select(models.JobApplication).join(models.Job,models.Job.id==models.JobApplication.job_id).where(models.JobApplication.id==application_id,models.Job.employer_id==employer.id)).scalar_one_or_none()
    if not row: raise HTTPException(404,"Application not found")
    row.status=body.status; db.commit(); return {"application_id":row.id,"status":row.status}
