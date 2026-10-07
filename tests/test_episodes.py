import tempfile
import unittest
from pathlib import Path
from app.core import Store
from app.episodes import identity,page

class EpisodeTest(unittest.TestCase):
    def test_filename_identity(self):
        self.assertEqual(identity('Show.Name.S02E03.1080p'),('Show.Name',2,3))
        self.assertEqual(identity('Show S00E01'),('Show',0,1))
        self.assertIsNone(identity('Unidentified'))

    def test_group_keeps_library_and_age_permissions(self):
        with tempfile.TemporaryDirectory() as folder:
            store=Store(Path(folder)/'db');store.admin('admin','test-password-123')
            user=store.user(store.login('admin','test-password-123'));user=dict(user,age=12)
            a=store.execute("INSERT INTO libraries(name) VALUES('A')");b=store.execute("INSERT INTO libraries(name) VALUES('B')")
            for library,title,age in [(a,'Show.S01E01',0),(a,'Show.S02E01',0),(a,'Show.S01E02',18),(a,'Show Extra.S01E01',0),(b,'Show.S01E03',0)]:
                store.execute("INSERT INTO media(library,kind,title,path,min_age) VALUES(?,'episode',?,'episode.mp4',?)",(library,title,age))
            data=page(store,user,1)
            self.assertEqual([(x['season'],x['episode']) for x in data['items']],[(1,1),(2,1)])
            with self.assertRaises(PermissionError):page(store,user,3)
            store.db.close()

if __name__=='__main__':unittest.main()
