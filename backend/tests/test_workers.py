import asyncio,sys,time,unittest,os
from pathlib import Path
os.environ["AUTH_COOKIE_MODE"]="false"
sys.path.insert(0,str(Path(__file__).resolve().parents[1]))
from app.main import (Profile,Slot,Job,profile_worker,timetable_worker,location_worker,discovery_worker,analysis_worker,commute_worker,matching_worker,trust_worker)
from app.orchestration import DelegatorAgent,WorkerAgent

PROFILE=Profile(skills=['Python'],preferred_categories=['tutoring'],availability=[Slot(day=0,start='09:00',end='16:00',kind='class'),Slot(day=0,start='16:00',end='23:59',kind='available')])
JOB=Job(id='w-1',title='Tutor',employer='Synthetic Test Employer',description='Teach Python; no fees',category='tutoring',work_mode='online',hourly_pay=250,required_skills=['Python'],flexible=True,source_url='https://example.test/synthetic')
DATA={'profile':PROFILE.model_dump(mode='json'),'jobs':[JOB.model_dump(mode='json')],'timetable_confirmed':True}

class WorkerTests(unittest.IsolatedAsyncioTestCase):
    async def check_worker(self,name,fn,payload,assertion):
        started=time.perf_counter(); result=await fn(payload); elapsed=(time.perf_counter()-started)*1000
        self.assertIsInstance(result,dict); assertion(result); self.assertGreaterEqual(elapsed,0); return result
    async def test_profile_worker(self):
        r=await self.check_worker('profile',profile_worker,DATA,lambda x:self.assertIn('profile',x)); self.assertEqual(r['profile']['skills'],['Python'])
    async def test_timetable_worker(self):
        r=await self.check_worker('timetable',timetable_worker,DATA,lambda x:self.assertTrue(x['confirmed'])); self.assertEqual(r['explicit_slots'],1)
    async def test_location_worker_unknown_provider(self):
        r=await self.check_worker('location',location_worker,{**DATA,'locality':'synthetic'},lambda x:self.assertEqual(x['status'],'not_configured')); self.assertEqual(r['businesses'],[])
    async def test_discovery_worker_no_fabrication(self):
        r=await self.check_worker('discovery',discovery_worker,{'profile':DATA['profile'],'jobs':[]},lambda x:self.assertEqual(x['source_count'],0)); self.assertTrue(r['uncertainty'])
    async def test_analysis_worker(self):
        r=await self.check_worker('analysis',analysis_worker,{'discovery':{'jobs':DATA['jobs']}},lambda x:self.assertEqual(x['analysed_count'],1))
    async def test_commute_unknown(self):
        r=await self.check_worker('commute',commute_worker,{'discovery':{'jobs':[DATA['jobs'][0]]}},lambda x:self.assertEqual(x['commute']['w-1']['status'],'unknown'))
    async def test_matching_worker(self):
        r=await self.check_worker('matching',matching_worker,{**DATA,'trust':{'jobs':DATA['jobs']}},lambda x:self.assertEqual(x['count'],1)); self.assertTrue(r['recommendations'][0]['eligible'])
    async def test_trust_flags_deposit(self):
        bad={**DATA['jobs'][0],'description':'Pay upfront registration fee'}
        r=await self.check_worker('trust',trust_worker,{'analysis':{'jobs':[bad]}},lambda x:self.assertEqual(x['jobs'][0]['trust_status'],'suspicious'))
    async def test_delegator_runs_worker_dag(self):
        workers={n:WorkerAgent(n,fn) for n,fn in {'profile':profile_worker,'timetable':timetable_worker,'location':location_worker,'discovery':discovery_worker,'analysis':analysis_worker,'commute':commute_worker,'trust':trust_worker,'matching':matching_worker}.items()}
        specs=[{'name':'profile','agent':'profile'},{'name':'timetable','agent':'timetable'},{'name':'location','agent':'location'},{'name':'discovery','agent':'discovery'},{'name':'analysis','agent':'analysis','depends_on':['discovery']},{'name':'commute','agent':'commute','depends_on':['discovery','timetable']},{'name':'trust','agent':'trust','depends_on':['analysis']},{'name':'matching','agent':'matching','depends_on':['profile','timetable','commute','trust']}]
        trace=await DelegatorAgent(workers,timeout=2).run('synthetic-workflow',specs,DATA)
        self.assertEqual(sum(t.status=='succeeded' for t in trace),8)
        self.assertEqual(trace[-1].task_type,'matching')

if __name__=='__main__': unittest.main()
