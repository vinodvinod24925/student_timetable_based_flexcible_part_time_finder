import os,sys,unittest,subprocess
from pathlib import Path
sys.path.insert(0,str(Path(__file__).resolve().parents[1]))
os.environ["AUTH_COOKIE_MODE"]="false"
from fastapi.testclient import TestClient
from fastapi import HTTPException
from app.main import app,_limited,_rate_events
from app import main as main_module
from app.database import Base,engine
from app import models
from sqlalchemy.orm import Session
from sqlalchemy.exc import IntegrityError

class SecurityEmployerTests(unittest.TestCase):
    def setUp(self):
        os.environ["AUTH_COOKIE_MODE"]="false"
        os.environ.pop('RATE_LIMIT_REDIS_URL',None)
        os.environ.pop('APP_ENV',None); os.environ.pop('AUTH_COOKIE_SAMESITE',None)
        _rate_events.clear()
        main_module._rate_redis=None; main_module._rate_redis_failed=False
        Base.metadata.drop_all(engine); Base.metadata.create_all(engine)
        self.client=TestClient(app)
    def auth(self,email,role="student"):
        self.client.post('/api/auth/register',json={'email':email,'password':'safe-password-123','role':role,'name':'Synthetic Business'})
        return self.client.post('/api/auth/login',json={'email':email,'password':'safe-password-123'}).json()['access_token']
    def test_cookie_auth_csrf_logout_and_rotation(self):
        os.environ["AUTH_COOKIE_MODE"]="true"
        self.client.post('/api/auth/register',json={'email':'cookie@example.com','password':'safe-password-123'})
        login=self.client.post('/api/auth/login',json={'email':'cookie@example.com','password':'safe-password-123'})
        self.assertEqual(login.status_code,200); self.assertNotIn('access_token',login.json())
        self.assertTrue(self.client.cookies.get('sf_access')); self.assertTrue(self.client.cookies.get('sf_refresh'))
        self.assertIn('httponly',login.headers.get('set-cookie','').lower())
        self.assertEqual(self.client.put('/api/profile',json={'skills':[],'preferred_categories':[],'preferred_days':[],'preferred_shifts':[],'work_mode':'both','max_commute_km':5,'max_commute_minutes':45,'max_weekly_hours':20}).status_code,403)
        csrf=self.client.cookies.get('sf_csrf')
        updated=self.client.put('/api/profile',headers={'X-CSRF-Token':csrf},json={'skills':[],'preferred_categories':[],'preferred_days':[],'preferred_shifts':[],'work_mode':'both','max_commute_km':5,'max_commute_minutes':45,'max_weekly_hours':20})
        self.assertEqual(updated.status_code,200)
        rotated=self.client.post('/api/auth/refresh',headers={'X-CSRF-Token':csrf})
        self.assertEqual(rotated.status_code,200)
        csrf=self.client.cookies.get('sf_csrf')
        logout=self.client.post('/api/auth/logout',headers={'X-CSRF-Token':csrf})
        self.assertEqual(logout.status_code,204)
        self.assertEqual(self.client.get('/api/profile').status_code,401)
        self.assertEqual(self.client.post('/api/auth/refresh',headers={'X-CSRF-Token':csrf}).status_code,401)
        os.environ["AUTH_COOKIE_MODE"]="false"
    def test_rate_limiter_returns_retryable_429_without_sensitive_details(self):
        from types import SimpleNamespace
        req=SimpleNamespace(client=SimpleNamespace(host='198.51.100.9'))
        for _ in range(2): _limited(req,'test-auth',2,60)
        with self.assertRaises(HTTPException) as err: _limited(req,'test-auth',2,60)
        self.assertEqual(err.exception.status_code,429); self.assertIn('Retry-After',err.exception.headers)
        self.assertNotIn('password',err.exception.detail.lower())
    def test_shared_redis_limiter_enforces_limits(self):
        from types import SimpleNamespace
        class FakeRedisServer:
            def __init__(self): self.values={}; self.now=0
        class FakeRedisClient:
            def __init__(self,server): self.server=server
            def incr(self,key):
                count,expires=self.server.values.get(key,(0,None))
                if expires is not None and expires<=self.server.now: count=0
                count+=1; self.server.values[key]=(count,expires); return count
            def expire(self,key,seconds):
                count,_expires=self.server.values[key]; self.server.values[key]=(count,self.server.now+seconds); return True
            def ttl(self,key): return max(1,int(self.server.values[key][1]-self.server.now))
        os.environ['RATE_LIMIT_REDIS_URL']='redis://test-only'
        server=FakeRedisServer(); main_module._rate_redis=FakeRedisClient(server); main_module._rate_redis_failed=False
        req=SimpleNamespace(client=SimpleNamespace(host='198.51.100.12'))
        _limited(req,'shared-test',1,60)
        # A second application instance gets its own client but shares Redis state.
        main_module._rate_redis=FakeRedisClient(server)
        with self.assertRaises(HTTPException) as err: _limited(req,'shared-test',1,60)
        self.assertEqual(err.exception.status_code,429); self.assertEqual(err.exception.headers['Retry-After'],'60')
        server.now+=61
        _limited(req,'shared-test',1,60)
        os.environ.pop('RATE_LIMIT_REDIS_URL',None); main_module._rate_redis=None; main_module._rate_redis_failed=False
    def test_production_startup_requires_shared_rate_limiter(self):
        os.environ['APP_ENV']='production'
        os.environ.pop('RATE_LIMIT_REDIS_URL',None)
        with self.assertRaisesRegex(RuntimeError,'RATE_LIMIT_REDIS_URL'):
            main_module.create_development_schema()
        os.environ['RATE_LIMIT_REDIS_URL']='redis://127.0.0.1:1/0'
        main_module._rate_redis=None; main_module._rate_redis_failed=False
        with self.assertRaisesRegex(RuntimeError,'Shared rate limiting is unavailable'):
            main_module.create_development_schema()
    def test_production_rejects_missing_or_placeholder_jwt_secret(self):
        code="import sys; sys.path.insert(0, r'"+str(Path(__file__).resolve().parents[1])+"'); import app.auth"
        for secret in (None,'REPLACE_WITH_A_PRIVATE_RANDOM_SECRET_AT_LEAST_32_CHARACTERS'):
            env=os.environ.copy(); env['APP_ENV']='production'
            if secret is None: env.pop('JWT_SECRET',None)
            else: env['JWT_SECRET']=secret
            result=subprocess.run([sys.executable,'-c',code],cwd=str(Path(__file__).resolve().parents[1]),env=env,capture_output=True,text=True)
            self.assertNotEqual(result.returncode,0)
            self.assertIn('Production requires a private JWT_SECRET',result.stderr)
    def test_production_cookie_flags_and_cors_are_restricted(self):
        os.environ['AUTH_COOKIE_MODE']='true'; os.environ['APP_ENV']='production'; os.environ['AUTH_COOKIE_SAMESITE']='none'
        self.client.post('/api/auth/register',json={'email':'secure@example.com','password':'safe-password-123'})
        login=self.client.post('/api/auth/login',json={'email':'secure@example.com','password':'safe-password-123'})
        cookie=login.headers.get('set-cookie','').lower()
        self.assertIn('secure',cookie); self.assertIn('samesite=none',cookie); self.assertIn('httponly',cookie)
        allowed=self.client.get('/health',headers={'Origin':'http://127.0.0.1:3000'})
        self.assertEqual(allowed.headers.get('access-control-allow-origin'),'http://127.0.0.1:3000')
        rejected=self.client.get('/health',headers={'Origin':'https://unapproved.example'})
        self.assertIsNone(rejected.headers.get('access-control-allow-origin'))
        os.environ.pop('APP_ENV',None); os.environ.pop('AUTH_COOKIE_SAMESITE',None); os.environ['AUTH_COOKIE_MODE']='false'
    def test_employer_owns_profile_vacancies_and_applications(self):
        employer=self.auth('employer@example.com','employer'); eh={'Authorization':f'Bearer {employer}'}
        p=self.client.get('/api/employer/profile',headers=eh); self.assertEqual(p.status_code,200)
        self.assertEqual(self.client.put('/api/employer/profile',headers=eh,json={'name':'Changed Business'}).status_code,200)
        payload={'title':'Synthetic Cafe Assistant','description':'Synthetic vacancy description for test purposes','category':'hospitality','work_mode':'offline','source_url':'https://example.com/synthetic','shifts':[]}
        created=self.client.post('/api/employer/jobs',headers=eh,json=payload); self.assertEqual(created.status_code,201); jid=created.json()['id']
        payload['title']='Edited Cafe Assistant'
        self.assertEqual(self.client.patch(f'/api/employer/jobs/{jid}',headers=eh,json=payload).status_code,200)
        student=self.auth('student@example.com'); sh={'Authorization':f'Bearer {student}'}
        approw=self.client.post(f'/api/jobs/{jid}/applications',headers=sh); self.assertEqual(approw.status_code,201); aid=approw.json()['id']
        self.assertEqual(len(self.client.get(f'/api/employer/jobs/{jid}/applications',headers=eh).json()),1)
        detail=self.client.get(f'/api/employer/applications/{aid}',headers=eh); self.assertEqual(detail.status_code,200)
        self.assertEqual(self.client.patch(f'/api/employer/applications/{aid}/status',headers=eh,json={'status':'shortlisted'}).json()['status'],'shortlisted')
        self.assertEqual(self.client.patch(f'/api/employer/jobs/{jid}/status',headers=eh,json={'status':'expired'}).status_code,200)
        self.assertEqual(self.client.patch(f'/api/employer/jobs/{jid}/status',headers=eh,json={'status':'employer_submitted'}).json()['active'],True)
        other=self.auth('other@example.com','employer'); oh={'Authorization':f'Bearer {other}'}
        self.assertEqual(self.client.get(f'/api/employer/jobs/{jid}/applications',headers=oh).status_code,404)
        self.assertEqual(self.client.get(f'/api/employer/applications/{aid}',headers=oh).status_code,404)
    def test_upload_rejects_disguised_unsupported_file_and_sets_security_headers(self):
        token=self.auth('upload@example.com'); h={'Authorization':f'Bearer {token}'}
        r=self.client.post('/api/timetable/upload',headers=h,files={'file':('bad.pdf',b'not a pdf','application/pdf')})
        self.assertEqual(r.status_code,415)
        self.assertEqual(r.headers.get('X-Content-Type-Options'),'nosniff')
        secret='a-secret-value-that-must-not-echo'*4
        invalid=self.client.post('/api/auth/login',json={'email':'missing@example.com','password':secret})
        self.assertEqual(invalid.status_code,422); self.assertNotIn(secret,invalid.text)
    def test_database_rejects_orphan_application_foreign_keys(self):
        with Session(engine) as db:
            db.add(models.JobApplication(user_id=987654,job_id=987654,status='saved'))
            with self.assertRaises(IntegrityError): db.commit()
            db.rollback()

if __name__=='__main__': unittest.main()
