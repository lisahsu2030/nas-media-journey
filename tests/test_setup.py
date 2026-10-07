import concurrent.futures
import http.client
import json
import os
import tempfile
import threading
import unittest
from pathlib import Path
from http.server import ThreadingHTTPServer
from app import server
from app.core import Store
class SetupTest(unittest.TestCase):
    def setUp(self):
        self.tmp=tempfile.TemporaryDirectory();server.DATA=Path(self.tmp.name);server.ATTEMPTS.clear()
        Store(server.DATA/'nas.sqlite').db.close()
        self.http=ThreadingHTTPServer(('127.0.0.1',0),server.Handler)
        self.thread=threading.Thread(target=self.http.serve_forever,daemon=True);self.thread.start()
        self.password='setup-test-password-123'
    def tearDown(self):
        self.http.shutdown();self.http.server_close();self.thread.join();self.tmp.cleanup();server.ATTEMPTS.clear()
    def call(self,body=None,headers=None):
        c=http.client.HTTPConnection('127.0.0.1',self.http.server_port)
        h={'X-NAS-Request':'1','Content-Type':'application/json'};h.update(headers or {})
        c.request('POST' if body is not None else 'GET','/api/setup',json.dumps(body) if body is not None else None,h)
        r=c.getresponse();status=r.status;data=r.read();c.close();return status,data
    def payload(self):return {'name':'admin','password':self.password,'confirm':self.password}
    def test_setup_no_echo_and_restart_closed(self):
        self.assertTrue(json.loads(self.call()[1])['required'])
        status,body=self.call(self.payload());self.assertEqual(status,201);self.assertNotIn(self.password.encode(),body)
        self.assertFalse(json.loads(self.call()[1])['required']);self.assertEqual(self.call(self.payload())[0],409)
        s=Store(server.DATA/'nas.sqlite');self.assertFalse(s.needs_setup());row=s.query('SELECT password FROM users')[0];self.assertNotEqual(row['password'],self.password)
        s.execute('DELETE FROM users');self.assertFalse(s.needs_setup());s.db.close()
    def test_confirmation_password_and_rate_limit(self):
        bad=self.payload();bad['confirm']='different'
        self.assertEqual(self.call(bad)[0],400)
        short={'name':'admin','password':'short','confirm':'short'}
        self.assertEqual(self.call(short)[0],400)
        for _ in range(3):self.assertEqual(self.call(bad)[0],400)
        self.assertEqual(self.call(self.payload())[0],429)
    def test_concurrent_only_one_admin(self):
        with concurrent.futures.ThreadPoolExecutor(max_workers=2) as pool:
            results=list(pool.map(lambda _:self.call(self.payload())[0],range(2)))
        self.assertEqual(results.count(201),1)
        self.assertTrue(any(s in (400,409) for s in results))
        s=Store(server.DATA/'nas.sqlite');self.assertEqual(len(s.query('SELECT id FROM users')),1);s.db.close()
    def test_legacy_users_disable_setup(self):
        s=Store(server.DATA/'nas.sqlite');s.admin('existing',self.password);s.execute("DELETE FROM settings WHERE key='initialized'");s.db.close()
        self.assertFalse(json.loads(self.call()[1])['required']);self.assertEqual(self.call(self.payload())[0],409)
    def test_nonempty_orphaned_library_is_not_new_install(self):
        s=Store(server.DATA/'nas.sqlite');s.execute("INSERT INTO libraries(name) VALUES('legacy')");s.db.close()
        self.assertFalse(json.loads(self.call()[1])['required']);self.assertEqual(self.call(self.payload())[0],409)
    def test_setup_origin_and_disabled(self):
        self.assertEqual(self.call(self.payload(),{'Origin':'https://foreign.invalid'})[0],403)
        from unittest.mock import patch
        with patch.dict(os.environ,{'NAS_ALLOW_WEB_SETUP':'0'}):
            self.assertFalse(json.loads(self.call()[1])['enabled']);self.assertEqual(self.call(self.payload())[0],403)
if __name__=='__main__':unittest.main()
