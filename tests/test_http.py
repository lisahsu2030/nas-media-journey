import http.client
import json
import tempfile
import threading
import unittest
from pathlib import Path
from http.server import ThreadingHTTPServer
from app import server
from app.core import Store
class HTTPTest(unittest.TestCase):
    def setUp(self):
        self.tmp=tempfile.TemporaryDirectory();server.DATA=Path(self.tmp.name)/'data';server.MEDIA=(Path(self.tmp.name)/'media').resolve();server.MEDIA.mkdir()
        (server.MEDIA/'song.wav').write_bytes(bytes(range(256))*4)
        s=Store(server.DATA/'nas.sqlite');s.admin('admin','integration-password')
        admin=s.user(s.login('admin','integration-password'));code=s.invite(admin,0);s.register(code,'child','integration-password')
        self.token=s.login('child','integration-password');s.execute("INSERT INTO libraries VALUES(1,'music')");s.execute('INSERT INTO grants VALUES(2,1)');s.execute("INSERT INTO media(library,kind,title,path,min_age) VALUES(1,'track','test','song.wav',0)");s.db.close()
        self.http=ThreadingHTTPServer(('127.0.0.1',0),server.Handler);self.thread=threading.Thread(target=self.http.serve_forever,daemon=True);self.thread.start()
    def tearDown(self):self.http.shutdown();self.http.server_close();self.thread.join();self.tmp.cleanup()
    def call(self,path,headers=None,body=None):
        c=http.client.HTTPConnection('127.0.0.1',self.http.server_port);c.request('POST' if body else 'GET',path,body,headers or {});r=c.getresponse();out=(r.status,dict(r.getheaders()),r.read());c.close();return out
    def test_stream_ranges_and_auth(self):
        self.assertEqual(self.call('/stream/1')[0],403)
        h={'Cookie':'nas_session='+self.token,'Range':'bytes=100-199'}
        status,headers,data=self.call('/stream/1',h);self.assertEqual(status,206);self.assertEqual(data,bytes(range(100,200)));self.assertEqual(headers['Content-Range'],'bytes 100-199/1024')
        h['Range']='bytes=-10';self.assertEqual(len(self.call('/stream/1',h)[2]),10)
        h['Range']='bytes=9000-';self.assertEqual(self.call('/stream/1',h)[0],416)
        s=Store(server.DATA/'nas.sqlite');s.execute('DELETE FROM grants');s.db.close();self.assertEqual(self.call('/stream/1',h)[0],403)
    def test_csrf_and_traversal(self):
        self.assertEqual(self.call('/api/records',{'Cookie':'nas_session='+self.token},json.dumps({'media':1,'position':30}))[0],403)
        self.assertEqual(self.call('/../app/core.py')[0],404)
        h={'Cookie':'nas_session='+self.token,'X-NAS-Request':'1','Origin':'https://foreign.invalid'}
        self.assertEqual(self.call('/api/records',h,json.dumps({'media':1,'position':30}))[0],403)
    def test_ui_and_request_flow(self):
        self.assertEqual(self.call('/')[0],200)
        h={'Cookie':'nas_session='+self.token,'X-NAS-Request':'1'}
        self.assertEqual(self.call('/api/tasks',h,json.dumps({'identity':'tmdb:movie:42','title':'demo'}))[0],201)
        self.assertEqual(json.loads(self.call('/api/tasks',h)[2])[0]['status'],'pending_review')
if __name__=='__main__':unittest.main()
