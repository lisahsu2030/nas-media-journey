# coding: utf-8
import tempfile, unittest
from pathlib import Path
from app.core import Store
from app.library import browse
from app.jobs import enqueue,execute_job

class ScaleSettingsTest(unittest.TestCase):
    def setUp(self):
        self.tmp=tempfile.TemporaryDirectory();self.root=Path(self.tmp.name)/'media';self.root.mkdir()
        self.db=Store(Path(self.tmp.name)/'test.db');self.db.admin('admin','test-password-123')
        self.admin=self.db.user(self.db.login('admin','test-password-123'))
    def tearDown(self):self.db.db.close();self.tmp.cleanup()
    def member(self,name,age=0):
        c=self.db.invite(self.admin,age);self.db.register(c,name,'test-password-123')
        return self.db.user(self.db.login(name,'test-password-123'))
    def test_defaults_dynamic_all_and_child_filter(self):
        old=self.member('old')
        self.db.update_settings(self.admin,{'default_access':{'mode':'all','libraries':[]}})
        child=self.member('child');adult=self.member('adult',18)
        lid=self.db.execute("INSERT INTO libraries(name) VALUES('future')")
        self.db.execute("INSERT INTO media(library,kind,title,path,min_age) VALUES(?,'movie','ordinary','a.mp4',0)",(lid,))
        self.db.execute("INSERT INTO media(library,kind,title,path,min_age) VALUES(?,'movie','adult','b.mp4',18)",(lid,))
        self.assertEqual(len(self.db.catalog(old)),0);self.assertEqual(len(self.db.catalog(child)),1);self.assertEqual(len(self.db.catalog(adult)),2)
        self.db.edit_user(self.admin,adult['id'],{'mode':'none','libraries':[]})
        self.assertEqual(self.db.catalog(adult),[])
    def test_policy_all_password_paths_and_private_requests(self):
        self.db.update_settings(self.admin,{'password_policy':{'minimum':6,'digit':True}})
        self.db.validate('sample','abc123')
        with self.assertRaises(ValueError):self.db.validate('sample','abcdef')
        member=self.member('member');task=self.db.request(member,'test:one','sample',0)
        self.assertEqual(len(self.db.tasks(self.admin)),1);self.assertEqual(self.db.tasks(self.admin,mine=True),[])
        with self.assertRaises(PermissionError):self.db.update_settings(member,{'log_days':1})
        self.db.change_password(member,{'current':'test-password-123','password':'abc123','confirm':'abc123'})
        self.assertTrue(self.db.login('member','abc123'))
        self.assertNotIn('abc123',str(self.db.query('SELECT * FROM activity')))
    def test_directory_paging_over_old_limit_and_search(self):
        for n in range(1101):(self.root/f'artist-{n:04d}').mkdir()
        first=browse(self.root);self.assertEqual(len(first['directories']),100)
        second=browse(self.root,after=first['next']);self.assertEqual(len(second['directories']),100)
        self.assertTrue(set(x['path'] for x in first['directories']).isdisjoint(x['path'] for x in second['directories']))
        match=browse(self.root,q='1100');self.assertEqual(len(match['directories']),1)
    def test_background_scan_over_old_limit_is_idempotent(self):
        for n in range(5001):(self.root/f'song-{n:05d}.mp3').touch()
        result=enqueue(self.db,self.admin,self.root,{'name':'Music','kind':'track','path':'','min_age':0})
        job=self.db.query('SELECT * FROM index_jobs WHERE id=?',(result['job'],))[0];execute_job(self.db,self.root,job)
        execute_job(self.db,self.root,job)
        self.assertEqual(self.db.query('SELECT COUNT(*) n FROM media')[0]['n'],5001)
        state=self.db.query('SELECT * FROM index_jobs WHERE id=?',(job['id'],))[0]
        self.assertEqual(state['status'],'done');self.assertEqual(state['found'],5001);self.assertEqual(state['added'],0)
        self.assertEqual(len(list(self.root.glob('*.mp3'))),5001)
