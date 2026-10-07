import tempfile
import unittest
from pathlib import Path
from app.core import Store
from app.library import browse,save_library
class LibraryTest(unittest.TestCase):
    def test_create_rescan_edit_scope_and_preserve_sources(self):
        with tempfile.TemporaryDirectory() as tmp:
            root=Path(tmp)/'media';(root/'movies').mkdir(parents=True);(root/'other').mkdir();file=root/'movies'/'demo.mp4';file.write_bytes(b'original');(root/'other'/'new.mp4').write_bytes(b'new')
            db=Store(Path(tmp)/'db');uid=db.admin('admin','integration-password');admin={'id':uid,'role':'admin','age':18}
            b={'name':'movies','kind':'movie','path':'movies','min_age':0,'users':[]}
            result=save_library(db,admin,root,b);self.assertEqual(result['indexed'],1);lid=result['id'];mid=db.query('SELECT id FROM media')[0]['id'];db.record(admin,mid,60,True)
            self.assertEqual(save_library(db,admin,root,b,lid)['indexed'],0);self.assertEqual(db.catalog(admin)[0]['position'],60)
            b.update(path='other',name='renamed');save_library(db,admin,root,b,lid);self.assertEqual([m['title'] for m in db.catalog(admin)],['new']);self.assertEqual(db.query('SELECT * FROM records')[0]['media'],mid);self.assertEqual(file.read_bytes(),b'original');db.db.close()
    def test_directory_traversal_symlink_and_invalid_grants_atomic(self):
        with tempfile.TemporaryDirectory() as tmp:
            root=Path(tmp)/'media';root.mkdir();outside=Path(tmp)/'outside';outside.mkdir();(root/'escape').symlink_to(outside)
            for value in ('../outside','escape'):
                with self.assertRaises(ValueError):browse(root,value)
            self.assertEqual(browse(root)['directories'],[])
            db=Store(Path(tmp)/'db');admin={'role':'admin'}
            with self.assertRaises(ValueError):save_library(db,admin,root,{'name':'bad','kind':'invalid','path':''})
            self.assertEqual(db.query('SELECT * FROM libraries'),[]);db.db.close()
