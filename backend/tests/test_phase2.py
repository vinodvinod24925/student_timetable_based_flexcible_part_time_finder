import sys
import unittest
import os
from pathlib import Path
sys.path.insert(0,str(Path(__file__).resolve().parents[1]))
os.environ["AUTH_COOKIE_MODE"]="false"

try:
    from fastapi.testclient import TestClient
    from app.main import app
    from app.database import Base, engine
    AVAILABLE=True
except ImportError:
    AVAILABLE=False

@unittest.skipUnless(AVAILABLE,"Install backend requirements to run API integration tests")
class Phase2ApiTests(unittest.TestCase):
    def setUp(self):
        Base.metadata.drop_all(engine); Base.metadata.create_all(engine); self.client=TestClient(app)
    def test_register_login_and_student_profile_isolation(self):
        for i in range(2):
            r=self.client.post('/api/auth/register',json={'email':f'student{i}@example.com','password':'safe-password-123','name':f'Student {i}'})
            self.assertEqual(r.status_code,201)
        a=self.client.post('/api/auth/login',json={'email':'student0@example.com','password':'safe-password-123'}).json()['access_token']
        b=self.client.post('/api/auth/login',json={'email':'student1@example.com','password':'safe-password-123'}).json()['access_token']
        self.client.put('/api/profile',headers={'Authorization':f'Bearer {a}'},json={'name':'Owner','skills':['Python']})
        self.assertEqual(self.client.get('/api/profile',headers={'Authorization':f'Bearer {b}'}).json()['name'],'Student 1')
    def test_timetable_requires_confirmation_and_returns_availability(self):
        self.client.post('/api/auth/register',json={'email':'timetable@example.com','password':'safe-password-123'})
        token=self.client.post('/api/auth/login',json={'email':'timetable@example.com','password':'safe-password-123'}).json()['access_token']
        h={'Authorization':f'Bearer {token}'}
        body={'confirmed':False,'events':[{'day':0,'start':'09:00','end':'10:00','subject':'Math'}]}
        self.assertEqual(self.client.put('/api/timetable',headers=h,json=body).status_code,422)
        body['confirmed']=True
        self.assertEqual(self.client.put('/api/timetable',headers=h,json=body).status_code,200)
        self.assertTrue(self.client.get('/api/timetable',headers=h).json()['confirmed'])
    def test_refresh_rotation_and_logout_revocation(self):
        self.client.post('/api/auth/register',json={'email':'tokens@example.com','password':'safe-password-123'})
        pair=self.client.post('/api/auth/login',json={'email':'tokens@example.com','password':'safe-password-123'}).json()
        rotated=self.client.post('/api/auth/refresh',json={'refresh_token':pair['refresh_token']})
        self.assertEqual(rotated.status_code,200)
        self.assertEqual(self.client.post('/api/auth/refresh',json={'refresh_token':pair['refresh_token']}).status_code,401)
        self.assertEqual(self.client.post('/api/auth/logout',headers={'Authorization':f'Bearer {rotated.json()["access_token"]}'},json={'refresh_token':rotated.json()['refresh_token']}).status_code,204)
        self.assertEqual(self.client.post('/api/auth/refresh',json={'refresh_token':rotated.json()['refresh_token']}).status_code,401)
        self.assertEqual(self.client.post('/api/auth/refresh',json={'refresh_token':pair['refresh_token']}).status_code,401)
        self.assertEqual(self.client.get('/api/profile',headers={'Authorization':f'Bearer {rotated.json()["access_token"]}'}).status_code,401)
    def test_recommendations_empty_without_confirmed_timetable(self):
        self.client.post('/api/auth/register',json={'email':'jobs@example.com','password':'safe-password-123'})
        token=self.client.post('/api/auth/login',json={'email':'jobs@example.com','password':'safe-password-123'}).json()['access_token']
        r=self.client.get('/api/jobs/recommendations',headers={'Authorization':f'Bearer {token}'})
        self.assertEqual(r.status_code,200)
        self.assertEqual(r.json()['items'],[])
        self.assertIn('Confirm your timetable',r.json()['empty_reason'])
    def test_conflicting_shift_is_ineligible(self):
        from app.main import Profile, Job, Slot, MatchRequest, match
        profile=Profile(availability=[Slot(day=0,start='09:00',end='16:00',kind='class'),Slot(day=0,start='16:00',end='23:00',kind='available')],max_commute_minutes=60)
        job=Job(id='1',title='Cafe assistant',employer='Cafe',category='hospitality',work_mode='offline',source_url='https://example.test/job',shift=Slot(day=0,start='14:00',end='18:00',kind='class'),commute_minutes=20)
        result=match(MatchRequest(profile=profile,jobs=[job]))[0]
        self.assertFalse(result['eligible'])
        self.assertTrue(any('overlaps' in x for x in result['blockers']))
    def test_personal_unavailable_periods_reduce_work_availability(self):
        self.client.post('/api/auth/register',json={'email':'personal@example.com','password':'safe-password-123'})
        token=self.client.post('/api/auth/login',json={'email':'personal@example.com','password':'safe-password-123'}).json()['access_token']; h={'Authorization':f'Bearer {token}'}
        self.client.put('/api/timetable',headers=h,json={'confirmed':True,'events':[{'day':0,'start':'09:00','end':'16:00','subject':'Class'}]})
        before=self.client.get('/api/dashboard',headers=h).json()['available_hours_per_week']
        r=self.client.put('/api/availability/unavailable',headers=h,json={'slots':[{'day':0,'start':'00:00','end':'07:00'},{'day':0,'start':'18:00','end':'22:00'}]})
        self.assertEqual(r.status_code,200); self.assertLess(r.json()['available_hours_per_week'],before); self.assertAlmostEqual(before-r.json()['available_hours_per_week'],11,delta=0.2)
        self.assertEqual(self.client.put('/api/availability/unavailable',headers=h,json={'slots':[{'day':0,'start':'10:00','end':'11:00'}]}).status_code,422)
    def test_overnight_personal_unavailable_split_by_day(self):
        self.client.post('/api/auth/register',json={'email':'sleep@example.com','password':'safe-password-123'})
        token=self.client.post('/api/auth/login',json={'email':'sleep@example.com','password':'safe-password-123'}).json()['access_token']; h={'Authorization':f'Bearer {token}'}
        self.client.put('/api/timetable',headers=h,json={'confirmed':True,'events':[{'day':0,'start':'09:00','end':'10:00','subject':'Class'}]})
        r=self.client.put('/api/availability/unavailable',headers=h,json={'slots':[{'day':0,'start':'22:00','end':'23:59'},{'day':1,'start':'00:00','end':'06:00'}]})
        self.assertEqual(r.status_code,200); self.assertEqual(r.json()['unavailable_periods'],2)

if __name__=='__main__': unittest.main()
