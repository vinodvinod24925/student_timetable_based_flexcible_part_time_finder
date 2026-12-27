"""Password hashing and JWT helpers."""
import os
import uuid
from datetime import datetime, timedelta, timezone
import jwt
from pwdlib import PasswordHash
passwords=PasswordHash.recommended()
_configured_secret=os.getenv("JWT_SECRET")
JWT_SECRET=_configured_secret or "development-only-key-never-use-in-production-0123456789"
if os.getenv("APP_ENV","").lower()=="production" and (not _configured_secret or len(JWT_SECRET)<32 or "replace" in JWT_SECRET.lower() or "change-me" in JWT_SECRET.lower() or "example" in JWT_SECRET.lower()):
    raise RuntimeError("Production requires a private JWT_SECRET with at least 32 characters")
JWT_ALGORITHM="HS256"
ACCESS_MINUTES=int(os.getenv("ACCESS_TOKEN_MINUTES","30"))
REFRESH_DAYS=int(os.getenv("REFRESH_TOKEN_DAYS","14"))

def hash_password(value:str)->str: return passwords.hash(value)
def verify_password(value:str,hashed:str)->bool: return passwords.verify(value,hashed)
def create_token(subject:str,role:str,kind:str="access",version:int=0,jti:str|None=None)->str:
    exp=datetime.now(timezone.utc)+(timedelta(minutes=ACCESS_MINUTES) if kind=="access" else timedelta(days=REFRESH_DAYS))
    claims={"sub":subject,"role":role,"type":kind,"ver":version,"exp":exp}
    if kind=="refresh": claims["jti"]=jti or str(uuid.uuid4())
    return jwt.encode(claims,JWT_SECRET,algorithm=JWT_ALGORITHM)
def read_token(token:str,kind:str="access")->dict:
    claims=jwt.decode(token,JWT_SECRET,algorithms=[JWT_ALGORITHM])
    if claims.get("type")!=kind: raise jwt.InvalidTokenError("Wrong token type")
    return claims
