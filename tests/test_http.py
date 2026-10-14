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
        self.admin_token=s.login('admin','integration-password');self.token=s.login('child','integration-password');s.execute("INSERT INTO libraries VALUES(1,'music')");s.execute('INSERT INTO grants VALUES(2,1)');s.execute("INSERT INTO media(library,kind,title,path,min_age) VALUES(1,'track','test','song.wav',0)");s.db.close()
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
    def test_admin_page_and_api_are_server_protected(self):
        child={'Cookie':'nas_session='+self.token}
        admin={'Cookie':'nas_session='+self.admin_token}
        for path in ('/admin','/admin/users','/admin/system','/api/admin','/api/system'):
            self.assertEqual(self.call(path,child)[0],403)
            self.assertEqual(self.call(path,admin)[0],200)
        self.assertEqual(self.call('/admin')[0],403)
    def test_routes_refresh_and_details_hide_paths(self):
        for path in ('/movies','/series','/music','/favorites','/requests','/account','/media/1'):
            self.assertEqual(self.call(path)[0],200)
        status,_,body=self.call('/api/media/detail?id=1',{'Cookie':'nas_session='+self.token})
        self.assertEqual(status,200);self.assertNotIn('path',json.loads(body))
    def test_update_admin_authorization_and_health(self):
        admin={'Cookie':'nas_session='+self.admin_token,'X-NAS-Request':'1'}
        child={'Cookie':'nas_session='+self.token,'X-NAS-Request':'1'}
        self.assertEqual(self.call('/api/health')[0],200)
        self.assertEqual(self.call('/api/updates',child)[0],403)
        self.assertEqual(self.call('/api/updates',admin)[0],200)
        self.assertEqual(self.call('/api/updates',child,json.dumps({'action':'check'}))[0],403)
    def test_title_request_needs_no_technical_identity(self):
        h={'Cookie':'nas_session='+self.token,'X-NAS-Request':'1'}
        a=json.loads(self.call('/api/tasks',h,json.dumps({'title':'  Example Movie  ','kind':'movie'}))[2])
        b=json.loads(self.call('/api/tasks',h,json.dumps({'title':'example movie','kind':'movie'}))[2])
        self.assertEqual(a['id'],b['id']);self.assertEqual(a['status'],'pending_review')
    def test_library_lifecycle_permissions_and_original_file(self):
        admin={'Cookie':'nas_session='+self.admin_token,'X-NAS-Request':'1'};child={'Cookie':'nas_session='+self.token,'X-NAS-Request':'1'}
        folder=server.MEDIA/'album';folder.mkdir();file=folder/'extra.wav';file.write_bytes(b'keep original')
        self.assertEqual(self.call('/api/directories',child)[0],403)
        self.assertEqual(self.call('/api/directories?path=../',admin)[0],400)
        payload={'name':'new music','kind':'track','path':'album','min_age':0}
        status,_,data=self.call('/api/libraries',admin,json.dumps(payload));self.assertEqual(status,201);result=json.loads(data);lid=result['id'];self.assertEqual(result['indexed'],1)
        self.assertEqual(self.call('/api/libraries/config',child,json.dumps(dict(payload,library=lid)))[0],403)
        self.call('/api/grants',admin,json.dumps({'user':2,'library':lid,'allowed':True}));rows=json.loads(self.call('/api/catalog',child)[2]);mid=next(m['id'] for m in rows if m['title']=='extra')
        self.call('/api/records',child,json.dumps({'media':mid,'position':42,'favorite':True}))
        result=json.loads(self.call('/api/libraries/config',admin,json.dumps(dict(payload,library=lid,name='renamed')))[2]);self.assertEqual(result['indexed'],0)
        self.assertEqual(self.call('/api/libraries/delete',child,json.dumps({'library':lid}))[0],403)
        self.assertEqual(self.call('/api/libraries/delete',admin,json.dumps({'library':lid}))[0],200)
        store=Store(server.DATA/'nas.sqlite');self.assertEqual(store.query('SELECT * FROM records WHERE media=?',(mid,)),[]);self.assertEqual(store.query('SELECT * FROM grants WHERE library=?',(lid,)),[]);store.db.close();self.assertEqual(file.read_bytes(),b'keep original');self.assertEqual(self.call('/stream/'+str(mid),child)[0],403)
    def test_only_two_member_groups_and_safe_legacy_migration(self):
        admin={'Cookie':'nas_session='+self.admin_token,'X-NAS-Request':'1'};child={'Cookie':'nas_session='+self.token,'X-NAS-Request':'1'}
        self.assertEqual(self.call('/api/invites',admin,json.dumps({'age':12}))[0],400)
        self.assertEqual(self.call('/api/users/group',child,json.dumps({'user':2,'age':18}))[0],403)
        self.assertEqual(self.call('/api/users/group',admin,json.dumps({'user':2,'age':18}))[0],200)
        s=Store(server.DATA/'nas.sqlite');s.execute('UPDATE users SET age=12 WHERE id=2');s.db.close()
        self.assertEqual(json.loads(self.call('/api/me',child)[2])['age'],0)
    def test_account_edit_delete_last_admin_and_record_cleanup(self):
        admin={'Cookie':'nas_session='+self.admin_token,'X-NAS-Request':'1'};child={'Cookie':'nas_session='+self.token,'X-NAS-Request':'1'}
        self.assertEqual(self.call('/api/users/delete',admin,json.dumps({'user':1}))[0],400)
        self.assertEqual(self.call('/api/users/edit',admin,json.dumps({'user':1,'role':'member'}))[0],400)
        payload={'user':2,'name':'edited child','role':'member','age':0,'libraries':[1]}
        self.assertEqual(self.call('/api/users/edit',child,json.dumps(payload))[0],403)
        self.assertEqual(self.call('/api/users/edit',admin,json.dumps(payload))[0],200)
        self.assertEqual(json.loads(self.call('/api/me',child)[2])['name'],'edited child')
        self.call('/api/records',child,json.dumps({'media':1,'position':42,'favorite':True}))
        self.assertEqual(self.call('/api/users/delete',admin,json.dumps({'user':2}))[0],200)
        self.assertEqual(self.call('/api/me',child)[0],403)
        db=Store(server.DATA/'nas.sqlite')
        for table in ('sessions','grants','records','requesters','notifications'):self.assertEqual(db.query('SELECT * FROM '+table+' WHERE user=2'),[])
        self.assertEqual(len(db.query('SELECT * FROM media')),1);db.db.close();self.assertTrue((server.MEDIA/'song.wav').exists())
    def test_admin_direct_creation_and_atomic_validation(self):
        admin={'Cookie':'nas_session='+self.admin_token,'X-NAS-Request':'1'};child={'Cookie':'nas_session='+self.token,'X-NAS-Request':'1'}
        payload={'name':'new member','password':'new-account-password','confirm':'new-account-password','role':'member','age':0,'libraries':[1]}
        self.assertEqual(self.call('/api/users/create',child,json.dumps(payload))[0],403)
        for invalid in (dict(payload,confirm='different'),dict(payload,libraries=[999]),dict(payload,age=12)):
            self.assertEqual(self.call('/api/users/create',admin,json.dumps(invalid))[0],400)
        s=Store(server.DATA/'nas.sqlite');self.assertEqual(len(s.query('SELECT * FROM users')),2);s.db.close()
        status,_,body=self.call('/api/users/create',admin,json.dumps(payload));self.assertEqual(status,201);uid=json.loads(body)['id'];self.assertNotIn(b'password',body)
        self.assertEqual(self.call('/api/users/create',admin,json.dumps(payload))[0],400)
        s=Store(server.DATA/'nas.sqlite');token=s.login(payload['name'],payload['password']);self.assertEqual(s.user(token)['age'],0);self.assertNotEqual(s.query('SELECT password FROM users WHERE id=?',(uid,))[0]['password'],payload['password']);self.assertEqual(len(s.query('SELECT * FROM grants WHERE user=?',(uid,))),1);s.db.close()
        self.assertEqual(len(json.loads(self.call('/api/catalog',{'Cookie':'nas_session='+token})[2])),1)
        payload.update(name='second admin',role='admin');status,_,body=self.call('/api/users/create',admin,json.dumps(payload));self.assertEqual(status,201)
        s=Store(server.DATA/'nas.sqlite');self.assertEqual(s.query('SELECT age FROM users WHERE id=?',(json.loads(body)['id'],))[0]['age'],18);s.db.close()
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


    def test_artwork_respects_media_permissions(self):
        (server.MEDIA/'poster.jpg').write_bytes(b'artwork-sample')
        self.assertEqual(self.call('/artwork/1')[0],403)
        h={'Cookie':'nas_session='+self.token}
        status,headers,body=self.call('/artwork/1',h)
        self.assertEqual(status,200)
        self.assertEqual(headers['Content-Type'],'image/jpeg')
        self.assertEqual(body,b'artwork-sample')
        s=Store(server.DATA/'nas.sqlite');s.execute('DELETE FROM grants');s.db.close()
        self.assertEqual(self.call('/artwork/1',h)[0],403)

    def test_home_excludes_ungranted_libraries(self):
        s=Store(server.DATA/'nas.sqlite')
        s.execute("INSERT INTO libraries VALUES(2,'private')")
        s.execute("INSERT INTO media(library,kind,title,path,min_age) VALUES(2,'track','private','song.wav',0)")
        s.db.close()
        status,_,body=self.call('/api/home',{'Cookie':'nas_session='+self.token})
        self.assertEqual(status,200)
        self.assertEqual([x['id'] for x in json.loads(body)['libraries']],[1])

    def test_public_login_info_discloses_only_server_name(self):
        conn=http.client.HTTPConnection('127.0.0.1',self.http.server_port)
        conn.request('GET','/api/login-info')
        response=conn.getresponse()
        self.assertEqual(response.status,200)
        self.assertEqual(json.loads(response.read()),{'name':'NAS 影音之旅'})
        conn.close()

if __name__=='__main__':unittest.main()
