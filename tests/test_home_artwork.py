import tempfile
import unittest
from pathlib import Path
from app.core import Store
from app.artwork import locate

class HomeArtworkTest(unittest.TestCase):
    def test_resume_not_limited_to_latest_catalog_page(self):
        with tempfile.TemporaryDirectory() as folder:
            store=Store(Path(folder)/'db')
            store.admin('admin','test-password-123')
            user=store.user(store.login('admin','test-password-123'))
            library=store.execute("INSERT INTO libraries(name) VALUES('Movies')")
            for i in range(130):
                store.execute("INSERT INTO media(library,kind,title,path,min_age) VALUES(?,'movie',?,'movie.mp4',0)",(library,str(i)))
            store.record(user,1,120,False)
            home=store.home(user)
            self.assertEqual([m['id'] for m in home['resume']],[1])
            self.assertEqual(len(home['libraries'][0]['items']),12)
            store.db.close()

    def test_catalog_sort_is_allowlisted_and_keeps_permissions(self):
        with tempfile.TemporaryDirectory() as folder:
            store=Store(Path(folder)/'db')
            store.admin('admin','test-password-123')
            user=store.user(store.login('admin','test-password-123'))
            library=store.execute("INSERT INTO libraries(name) VALUES('Movies')")
            for title in ('Zebra','Alpha','Middle'):
                store.execute("INSERT INTO media(library,kind,title,path,min_age) VALUES(?,'movie',?,'movie.mp4',0)",(library,title))
            self.assertEqual([m['title'] for m in store.catalog(user,sort='title')],['Alpha','Middle','Zebra'])
            self.assertEqual([m['title'] for m in store.catalog(user,sort='oldest')],['Zebra','Alpha','Middle'])
            self.assertEqual([m['id'] for m in store.catalog(user,sort='DROP TABLE media')],[3,2,1])
            store.db.close()

    def test_favorites_order_count_and_watched_are_personal(self):
        with tempfile.TemporaryDirectory() as folder:
            store=Store(Path(folder)/'db');store.admin('admin','test-password-123')
            user=store.user(store.login('admin','test-password-123'))
            library=store.execute("INSERT INTO libraries(name) VALUES('Movies')")
            for title in ('First','Second'):
                store.execute("INSERT INTO media(library,kind,title,path,min_age) VALUES(?,'movie',?,'movie.mp4',0)",(library,title))
            store.record(user,2,favorite=True);store.record(user,1,favorite=True)
            self.assertEqual([m['id'] for m in store.catalog(user,favorite=True,sort='favorite_newest')],[1,2])
            self.assertEqual(store.catalog(user,favorite=True,count=True),2)
            store.record(user,1,position=35)
            self.assertEqual([m['id'] for m in store.catalog(user,favorite=True,watched='yes')],[1])
            self.assertEqual(store.catalog(user,favorite=True,watched='no',count=True),1)
            before=store.query('SELECT created FROM favorite_times WHERE media=1')[0]['created']
            store.record(user,1,favorite=True)
            self.assertEqual(before,store.query('SELECT created FROM favorite_times WHERE media=1')[0]['created'])
            store.record(user,1,favorite=False)
            self.assertEqual(store.catalog(user,favorite=True,count=True),1)
            store.db.close()

    def test_artwork_scope_and_preference(self):
        with tempfile.TemporaryDirectory() as folder:
            root=Path(folder)/'root';root.mkdir()
            media=root/'film';media.mkdir()
            (media/'poster.jpg').write_bytes(b'cover')
            (media/'backdrop.jpg').write_bytes(b'wide')
            self.assertEqual(locate(root,'film/movie.mp4')[0].name,'poster.jpg')
            self.assertEqual(locate(root,'film/movie.mp4',True)[0].name,'backdrop.jpg')
            with self.assertRaises(ValueError):locate(root,'../outside/movie.mp4')
            (media/'poster.jpg').unlink()
            other=Path(folder)/'outside.jpg';other.write_bytes(b'outside')
            (media/'poster.jpg').symlink_to(other)
            self.assertIsNone(locate(root,'film/movie.mp4'))

if __name__=='__main__':unittest.main()
