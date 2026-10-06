import tempfile
import unittest
from pathlib import Path
from app.core import Store
class PermissionsTest(unittest.TestCase):
    def setUp(self):
        self.tmp=tempfile.TemporaryDirectory();self.s=Store(Path(self.tmp.name)/'test.db')
        self.s.admin('admin','a-test-password-123')
        self.admin=self.s.user(self.s.login('admin','a-test-password-123'))
        self.child=self.member('child',0);self.teen=self.member('teen',12);self.adult=self.member('adult',18)
        self.lib=self.s.execute("INSERT INTO libraries(name) VALUES('shared')")
        for u in (self.child,self.teen,self.adult):self.s.execute('INSERT INTO grants VALUES(?,?)',(u['id'],self.lib))
        for age in (0,12,18,99):self.s.execute("INSERT INTO media(library,kind,title,path,min_age) VALUES(?,'movie',?,'sample.mp4',?)",(self.lib,str(age),age))
    def member(self,name,age):
        code=self.s.invite(self.admin,age);self.s.register(code,name,'member-password-123');return self.s.user(self.s.login(name,'member-password-123'))
    def tearDown(self):self.s.db.close();self.tmp.cleanup()
    def test_age_and_unknown(self):
        self.assertEqual(len(self.s.catalog(self.child)),1);self.assertEqual(len(self.s.catalog(self.teen)),2);self.assertEqual(len(self.s.catalog(self.adult)),3)
        with self.assertRaises(PermissionError):self.s.media(self.teen,3)
    def test_revocation_covers_stream_and_records(self):
        self.s.execute('DELETE FROM grants WHERE user=?',(self.adult['id'],))
        self.assertEqual(self.s.catalog(self.adult),[])
        with self.assertRaises(PermissionError):self.s.record(self.adult,1,20)
    def test_invite_one_use(self):
        code=self.s.invite(self.admin,12);self.s.register(code,'new','member-password-123')
        with self.assertRaises(ValueError):self.s.register(code,'other','member-password-123')
    def test_personal_records(self):
        self.s.record(self.child,1,42,True)
        self.assertEqual(self.s.catalog(self.child)[0]['position'],42)
        self.assertEqual(self.s.catalog(self.adult)[-1]['position'],0)
    def test_task_merge_review_notifications_no_download(self):
        a=self.s.request(self.child,'tmdb:movie:1','Movie',18);b=self.s.request(self.adult,'tmdb:movie:1','Movie',18)
        self.assertEqual(a['id'],b['id'])
        with self.assertRaises(PermissionError):self.s.review(self.child,a['id'],True)
        self.s.review(self.admin,a['id'],True)
        self.assertEqual(self.s.tasks(self.child)[0]['status'],'approved_waiting_adapter')
        self.assertEqual(len(self.s.query('SELECT * FROM notifications')),2)
        with self.assertRaises(PermissionError):self.s.media(self.child,3)
    def test_backup_restore(self):
        import sqlite3
        dst=sqlite3.connect(Path(self.tmp.name)/'backup.db');self.s.db.backup(dst)
        self.assertEqual(dst.execute('PRAGMA integrity_check').fetchone()[0],'ok');dst.close()
        restored=Store(Path(self.tmp.name)/'backup.db');self.assertEqual(restored.catalog(self.adult),self.s.catalog(self.adult));restored.db.close()
if __name__=='__main__':unittest.main()
