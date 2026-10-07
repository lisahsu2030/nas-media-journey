import json,time,base64
from pathlib import Path
from app.core import Store
from app.presentation import config,save_config,reorder,ordered,read_metadata
import test_http as http_fixture

class PresentationHTTPTest(http_fixture.HTTPTest):
    # Reuse the fixture, not the inherited test cases.
    def test_count_notifications_cover_acl_and_order(self):
        h={'Cookie':'nas_session='+self.admin_token,'Content-Type':'application/json','X-NAS-Request':'1'}
        child={'Cookie':'nas_session='+self.token,'Content-Type':'application/json','X-NAS-Request':'1'}
        self.assertEqual(json.loads(self.call('/api/catalog?count=1',h)[2]),1)
        db=Store(__import__('app.server',fromlist=['DATA']).DATA/'nas.sqlite');db.execute("INSERT INTO libraries(name) VALUES('Second')");db.execute('INSERT INTO notifications(user,message,created) VALUES(2,?,?)',('private',time.time()));db.db.close()
        self.assertEqual(self.call('/api/libraries/order',child,json.dumps({'ids':[2,1]}))[0],403)
        self.assertEqual(self.call('/api/libraries/order',h,json.dumps({'ids':[2,1]}))[0],200)
        self.assertEqual([r['id'] for r in json.loads(self.call('/api/home',h)[2])['libraries']],[2,1])
        self.assertEqual(json.loads(self.call('/api/notifications/count',child)[2])['total'],1)
        self.call('/api/notifications',h,json.dumps({'ids':[1]}))
        self.assertEqual(json.loads(self.call('/api/notifications/count',child)[2])['total'],1)
        self.call('/api/notifications',child,json.dumps({'ids':[1]}))
        self.assertEqual(json.loads(self.call('/api/notifications/count',child)[2])['total'],0)
        image=base64.b64encode(b'\x89PNG\r\n\x1a\nfixture').decode()
        self.assertEqual(self.call('/api/libraries/cover',h,json.dumps({'library':2,'image':image}))[0],200)
        self.assertEqual(self.call('/library-cover/2',child)[0],403)
        self.assertEqual(self.call('/library-cover/2',h)[0],200)
        self.assertEqual(self.call('/api/libraries/order',h,json.dumps({'ids':[1,1]}))[0],400)
    def test_metadata_filters_and_storage_conflicts(self):
        from app import server
        db=Store(server.DATA/'nas.sqlite');u=db.user(self.admin_token)
        nfo=server.MEDIA/'song.nfo';nfo.write_text('<movie><rating>8.7</rating><year>2020</year><genre>Drama</genre><actor><name>Alice</name></actor></movie>')
        data=read_metadata(server.MEDIA,{'path':'song.wav'});self.assertEqual(data['rating'],8.7)
        db.execute("INSERT INTO media_metadata(media,rating,year,genre,actors,matched) VALUES(1,8.7,2020,'Drama','Alice','nfo')")
        self.assertEqual(db.catalog(u,q='Alice',count=True),1)
        self.assertEqual(db.catalog(u,filters={'genre':'Comedy'},count=True),0)
        self.assertEqual(db.catalog(u,facets=True)['genre'],['Drama'])
        old=config(db,server.DATA);new=save_config(db,u,server.DATA,{'name':'Family','announcement':'Hello','metadata_path':str(server.DATA/'storage'/'metadata'),'cache_path':str(server.DATA/'storage'/'cache')});self.assertEqual(new['name'],'Family')
        with self.assertRaises(ValueError):save_config(db,u,server.DATA,{'metadata_path':str(server.MEDIA)})
        with self.assertRaises(ValueError):save_config(db,u,server.DATA,{'metadata_path':new['cache_path']})
        self.assertEqual(config(db,server.DATA)['metadata_path'],new['metadata_path']);db.db.close()
    def test_background_metadata_refresh_finishes_and_preserves_file(self):
        from app import server
        original=(server.MEDIA/'song.wav').read_bytes();(server.MEDIA/'song.nfo').write_text('<movie><rating>9.1</rating><year>2024</year></movie>')
        h={'Cookie':'nas_session='+self.admin_token,'Content-Type':'application/json','X-NAS-Request':'1'}
        status,_,body=self.call('/api/libraries/metadata',h,json.dumps({'library':1}));self.assertEqual(status,202);jid=json.loads(body)['job']
        for _ in range(100):
            db=Store(server.DATA/'nas.sqlite');job=db.query('SELECT status FROM index_jobs WHERE id=?',(jid,))[0]['status'];db.db.close()
            if job!='metadata_running':break
            time.sleep(.02)
        self.assertEqual(job,'done');db=Store(server.DATA/'nas.sqlite');self.assertEqual(db.query('SELECT rating FROM media_metadata WHERE media=1')[0]['rating'],9.1);db.db.close();self.assertEqual((server.MEDIA/'song.wav').read_bytes(),original)
# Only run the new acceptance tests; existing HTTP coverage already runs separately.
for name in list(vars(http_fixture.HTTPTest)):
    if name.startswith('test_'):setattr(PresentationHTTPTest,name,None)
