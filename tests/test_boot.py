import tempfile
import unittest
from pathlib import Path
from app.boot import check_data
class StartupTest(unittest.TestCase):
    def test_new_directory_and_existing_database_preserved(self):
        with tempfile.TemporaryDirectory() as tmp:
            root=Path(tmp)/'data';check_data(root)
            db=root/'nas.sqlite';db.write_bytes(b'existing database fixture');before=db.stat()
            check_data(root);self.assertEqual(db.read_bytes(),b'existing database fixture')
            self.assertEqual(db.stat().st_mtime_ns,before.st_mtime_ns)
    def test_symlink_directory_rejected(self):
        with tempfile.TemporaryDirectory() as tmp:
            root=Path(tmp);(root/'real').mkdir();(root/'link').symlink_to(root/'real')
            with self.assertRaises(ValueError):check_data(root/'link')
if __name__=='__main__':unittest.main()
