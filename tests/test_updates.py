import io,json,os,tarfile,tempfile,unittest
from pathlib import Path
from unittest.mock import patch
from updater.registry import allowed,extract,version
from updater.worker import activate,apply,recover
from app import updates
class Adapter:
    def __init__(self,fail=False):self.fail=fail;self.stops=0;self.restores=0
    def syntax(self,root):compile((root/'app/server.py').read_bytes(),'server','exec')
    def stop(self):self.stops+=1
    def start(self):pass
    def backup(self,p):(p/'database.sql').write_text('fixture')
    def restore(self,p):self.restores+=1;assert (p/'database.sql').read_text()=='fixture'
    def health(self,v):
        if self.fail and v=='0.5.1':raise ValueError('unhealthy')
class UpdateTests(unittest.TestCase):
    def fixture(self,root):
        p=root/'program';u=root/'updates';u.mkdir();old=p/'releases/0.5.0';old.mkdir(parents=True);(old/'VERSION.json').write_text(json.dumps({'version':'0.5.0','updater':1}));activate(p,old)
        files={'VERSION.json':json.dumps({'version':'0.5.1','updater':1}).encode(),'app/server.py':b'print("new")','static/index.html':b'new'}
        return p,u,old,files,{'version':'0.5.1'}
    def test_activation_and_data_retention(self):
        with tempfile.TemporaryDirectory() as tmp:
            root=Path(tmp);p,u,old,files,r=self.fixture(root);data=root/'media';data.write_text('original');a=Adapter();apply(p,u,files,r,a)
            self.assertEqual((p/'current').resolve().name,'0.5.1');self.assertEqual(json.loads((u/'status.json').read_text())['phase'],'complete');self.assertEqual(data.read_text(),'original');self.assertTrue(old.exists());self.assertFalse((u/'maintenance').exists())
    def test_failed_health_rolls_back(self):
        with tempfile.TemporaryDirectory() as tmp:
            p,u,old,files,r=self.fixture(Path(tmp));a=Adapter(True);apply(p,u,files,r,a)
            self.assertEqual((p/'current').resolve(),old.resolve());self.assertEqual(a.restores,1);self.assertEqual(json.loads((u/'status.json').read_text())['phase'],'rolled-back');self.assertFalse((u/'transaction.json').exists())
    def test_reject_unsafe_wrong_version_and_runtime(self):
        for change in ('unsafe','older','runtime','syntax'):
            with self.subTest(change=change),tempfile.TemporaryDirectory() as tmp:
                p,u,old,files,r=self.fixture(Path(tmp));a=Adapter()
                if change=='unsafe':files['../data']='bad'
                if change=='older':r['version']='0.4.3'
                if change=='runtime':files['VERSION.json']=b'{"version":"0.5.1","updater":2}'
                if change=='syntax':files['app/server.py']=b'bad syntax !'
                with self.assertRaises((ValueError,SyntaxError)):apply(p,u,files,r,a)
                self.assertEqual(a.stops,0);self.assertEqual((p/'current').resolve(),old.resolve())
    def test_interrupted_install_recovers_previous_generation(self):
        with tempfile.TemporaryDirectory() as tmp:
            p,u,old,files,r=self.fixture(Path(tmp));new=p/'releases/0.5.1';new.mkdir();activate(p,new)
            backup=u/'backups/fixture';backup.mkdir(parents=True);(backup/'database.sql').write_text('fixture')
            (u/'transaction.json').write_text(json.dumps({'previous':str(old),'backup':str(backup),'from':'0.5.0','backed':True}))
            (u/'maintenance').write_text('1');a=Adapter();self.assertTrue(recover(p,u,a))
            self.assertEqual((p/'current').resolve(),old.resolve());self.assertEqual(a.restores,1);self.assertFalse((u/'maintenance').exists())
    def test_registry_layer_extraction(self):
        buffer=io.BytesIO()
        with tarfile.open(fileobj=buffer,mode='w:gz') as tar:
            for name in ('srv/nas/static/index.html','srv/nas/data/secret','srv/nas/app/../bad'):
                t=tarfile.TarInfo(name);t.size=2;tar.addfile(t,io.BytesIO(b'ok'))
        self.assertEqual(extract(buffer.getvalue()),{'static/index.html':b'ok'})
        self.assertFalse(allowed('app/._core.py'));self.assertFalse(allowed('app/../data'));self.assertFalse(allowed('updater/supervisor.py'))
        self.assertGreater(version('0.10.0'),version('0.9.9'))
    def test_request_channel_locks_and_exact_version(self):
        with tempfile.TemporaryDirectory() as tmp,patch.dict(os.environ,{'NAS_UPDATES':tmp}):
            root=Path(tmp);self.assertTrue(updates.status()['enabled']);updates.request({'action':'check'})
            with self.assertRaises(ValueError):updates.request({'action':'check'})
            (root/'request.json').unlink()
            with self.assertRaises(ValueError):updates.request({'action':'install','version':'0.5.1'})
            (root/'processing.json').write_text('{}')
            with self.assertRaises(ValueError):updates.request({'action':'check'})
