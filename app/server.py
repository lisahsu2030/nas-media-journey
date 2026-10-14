import json
import ipaddress
import threading
import mimetypes
import os
import re
import time
from http.cookies import SimpleCookie
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from urllib.parse import urlparse, parse_qs
from .core import Store, digest
from .presentation import config,save_config,ordered,reorder,refresh_metadata,save_cover,VERSION
from .library import browse, save_library
from .jobs import enqueue,worker
from .artwork import locate
from .episodes import page as episode_page

DATA=Path(os.environ.get('NAS_DATA','data'))
MEDIA=Path(os.environ.get('NAS_MEDIA','media')).resolve()
STATIC=Path(__file__).resolve().parent.parent/'static'
ATTEMPTS={}
ATTEMPTS_LOCK=threading.Lock()
def limited(key, maximum=10):
    with ATTEMPTS_LOCK:
        now=time.time()
        for old in list(ATTEMPTS):
            ATTEMPTS[old]=[x for x in ATTEMPTS[old] if x>now-60]
            if not ATTEMPTS[old]:del ATTEMPTS[old]
        recent=ATTEMPTS.get(key,[])
        if len(recent)>=maximum:return True
        ATTEMPTS[key]=recent+[now];return False

class Handler(BaseHTTPRequestHandler):
    def log_message(self,*args): pass # Never log credentials, cookies or request bodies.
    def send(self,status,body,ctype='application/json',extra=None):
        if isinstance(body,(dict,list,int,float,bool)):body=json.dumps(body,ensure_ascii=False).encode()
        if isinstance(body,str):body=body.encode()
        self.send_response(status); self.send_header('Content-Type',ctype); self.send_header('Content-Length',str(len(body)))
        self.send_header('X-Content-Type-Options','nosniff'); self.send_header('Cache-Control','no-store')
        self.send_header('Content-Security-Policy',"default-src 'self'; script-src 'self'; style-src 'self'; media-src 'self'; frame-ancestors 'none'")
        for k,v in (extra or {}).items():self.send_header(k,v)
        self.end_headers(); self.wfile.write(body)
    def do_GET(self): self.dispatch(False)
    def do_POST(self): self.dispatch(True)
    def dispatch(self,post):
        db=Store(DATA/'nas.sqlite')
        try:
            path=urlparse(self.path).path
            if post:
                # Same-origin check plus mandatory custom header prevents form CSRF.
                if self.headers.get('X-NAS-Request')!='1':raise PermissionError('请求来源无效')
                origin=self.headers.get('Origin')
                expected=os.environ.get('NAS_PUBLIC_ORIGIN','http://'+self.headers.get('Host',''))
                if origin and origin!=expected:raise PermissionError('跨站请求已拒绝')
                n=int(self.headers.get('Content-Length','0'))
                if not 0<n<=(1500000 if path=='/api/libraries/cover' else 16384):raise ValueError('请求大小无效')
                b=json.loads(self.rfile.read(n))
                if not isinstance(b,dict):raise ValueError('请求格式无效')
            else:b={}
            if path=='/api/health' and not post:
                db.query('SELECT 1');return self.send(200,{'ok':True,'version':VERSION})
            if os.environ.get('NAS_UPDATES') and (Path(os.environ['NAS_UPDATES'])/'maintenance').exists() and path!='/api/updates':
                return self.send(503,{'error':'网站正在更新，请稍后重试'})
            if path=='/api/login-info' and not post:return self.send(200,{'name':config(db,DATA)['name']})
            if path=='/api/password-policy' and not post:return self.send(200,db.password_policy())
            if path=='/api/setup':
                local=ipaddress.ip_address(self.client_address[0]).is_private
                enabled=os.environ.get('NAS_ALLOW_WEB_SETUP','1')=='1' and local
                if not post:return self.send(200,{'required':db.needs_setup(),'enabled':enabled})
                if not db.needs_setup():return self.send(409,{'error':'首次设置已关闭'})
                if not enabled:raise PermissionError('首次设置仅供私有网络访问')
                if limited('setup-global',20) or limited('setup:'+self.client_address[0],5):return self.send(429,{'error':'请稍后再试'})
                if b.get('password')!=b.get('confirm'):raise ValueError('两次密码不同')
                db.admin(b['name'],b['password']);return self.send(201,{'ok':True})
            if path in ('/api/login','/api/register') and post:
                if limited('auth:'+self.client_address[0]):return self.send(429,{'error':'请稍后再试'})
                if path.endswith('register'):db.register(b['code'],b['name'],b['password']); return self.send(201,{'ok':True})
                token=db.login(b['name'],b['password'])
                secure='; Secure' if os.environ.get('NAS_SECURE_COOKIE')=='1' else ''
                return self.send(200,{'ok':True},extra={'Set-Cookie':'nas_session='+token+'; HttpOnly; SameSite=Strict; Path=/; Max-Age=86400'+secure})
            if path=='/admin' or path.startswith('/admin/'):
                cookie=SimpleCookie();cookie.load(self.headers.get('Cookie',''))
                token=cookie['nas_session'].value if 'nas_session' in cookie else ''
                db.require_admin(db.user(token))
                return self.send(200,(STATIC/'index.html').read_bytes(),'text/html')
            if not path.startswith(('/api/','/stream/','/artwork/','/library-cover/')):
                routes=('/', '/movies', '/series', '/music', '/favorites', '/requests', '/account', '/login')
                is_route=path in routes or path.startswith('/account/') or bool(re.fullmatch(r'/(media|library)/\d+',path))
                filename='index.html' if is_route else path.lstrip('/')
                target=(STATIC/filename).resolve()
                if STATIC not in target.parents or not target.is_file():return self.send(404,{'error':'页面不存在'})
                return self.send(200,target.read_bytes(),mimetypes.guess_type(str(target))[0] or 'application/octet-stream')
            cookie=SimpleCookie();cookie.load(self.headers.get('Cookie',''))
            token=cookie['nas_session'].value if 'nas_session' in cookie else ''
            user=db.user(token)
            if path=='/api/updates':
                db.require_admin(user)
                from .updates import status,request
                if post:
                    result=request(b);db.audit(user,'settings','在线更新：'+b['action']);return self.send(202,result)
                return self.send(200,status())
            if path=='/api/presentation' and not post:
                cfg=config(db,DATA);return self.send(200,{k:v for k,v in cfg.items() if k not in ('metadata_path','cache_path')}|{'version':VERSION,'service_version':VERSION})
            if path=='/api/libraries/order' and post:
                reorder(db,user,b.get('ids'));return self.send(200,{'ok':True})
            if path=='/api/libraries/metadata' and post:return self.send(202,refresh_metadata(db,user,MEDIA,DATA,int(b['library'])))
            if path=='/api/libraries/cover' and post:
                save_cover(db,user,DATA,int(b['library']),b['image']);return self.send(200,{'ok':True})
            if path=='/api/me':return self.send(200,user)
            if path=='/api/visible-libraries' and not post:return self.send(200,ordered(db,user))
            if path=='/api/account/password' and post:
                db.change_password(user,b);return self.send(200,{'ok':True},extra={'Set-Cookie':'nas_session=; Path=/; Max-Age=0; HttpOnly; SameSite=Strict'})
            if path=='/api/account/preferences':
                key='preferences:'+str(user['id'])
                if post:
                    if b.get('theme') not in ('system','dark','light') or b.get('subtitle') not in ('zh','en','auto') or b.get('audio') not in ('zh','en','auto'):raise ValueError('个人偏好无效')
                    db.put_setting(key,{k:b[k] for k in ('theme','subtitle','audio')}|{'language':b.get('language','auto') if b.get('language','auto') in ('auto','zh','en') else 'auto','cards':{k:bool(b.get('cards',{}).get(k,True)) for k in ('rating','watched','resolution')}})
                return self.send(200,db.setting(key,{'theme':'dark','subtitle':'zh','audio':'auto'}))
            if path=='/api/activity/event' and post:
                event=b.get('event')
                if event not in ('search','play_start','play_end'):raise ValueError('行为无效')
                if event=='search':detail=str(b.get('query',''))[:100]
                else:
                    media=db.media(user,int(b['media']));detail=media['title']
                if event=='play_start' or event=='play_end' or detail:db.audit(user,event,detail)
                return self.send(200,{'ok':True})
            if path=='/api/logout' and post:
                db.audit(user,'logout')
                db.execute('DELETE FROM sessions WHERE token=?',(digest(token),));return self.send(200,{'ok':True},extra={'Set-Cookie':'nas_session=; Path=/; Max-Age=0; HttpOnly; SameSite=Strict'})
            if path=='/api/home' and not post:
                result=db.home(user);rank={l['id']:i for i,l in enumerate(ordered(db,user))};result['libraries'].sort(key=lambda l:rank[l['id']]);return self.send(200,result)
            if path in ('/api/catalog','/api/catalog/facets') and not post:
                args=parse_qs(urlparse(self.path).query)
                return self.send(200,db.catalog(user,args.get('q',[''])[0],int(args.get('limit',['100'])[0]),int(args.get('offset',['0'])[0]),kind=args.get('kind',[''])[0],favorite=args.get('favorite',['0'])[0]=='1',library=int(args['library'][0]) if 'library' in args else None,sort=args.get('sort',['newest'])[0],watched=args.get('watched',[''])[0],count=args.get('count',['0'])[0]=='1',filters={k:args.get(k,[''])[0] for k in ('genre','country','resolution','dynamic_range','audio_spec','matched','year')},folder=args.get('folder',[None])[0],facets=path.endswith('/facets')))
            if path=='/api/records' and post:
                db.record(user,int(b['media']),b.get('position'),b.get('favorite'))
                if 'favorite' in b:db.audit(user,'favorite',str(b['media'])+(' 收藏' if b['favorite'] else ' 取消收藏'))
                return self.send(200,{'ok':True})
            if path=='/api/tasks':
                if not post:return self.send(200,db.tasks(user,mine=parse_qs(urlparse(self.path).query).get('mine',[''])[0]=='1'))
                title=str(b.get('title','')).strip()
                kind=b.get('kind','movie')
                if kind not in ('movie','episode','track'):raise ValueError('媒体类型无效')
                identity=b.get('identity') or 'unresolved:'+kind+':'+digest(' '.join(title.casefold().split()))
                result=db.request(user,identity,title,b.get('min_age',99));db.audit(user,'request',title);return self.send(201,result)
            if path=='/api/review' and post:db.review(user,int(b['task']),bool(b['approve']));return self.send(200,{'ok':True})
            if path=='/api/invites' and post:return self.send(201,{'code':db.invite(user,int(b['age']))})
            if path=='/api/notifications/count' and not post:
                return self.send(200,db.query('SELECT COUNT(*) total FROM notifications n WHERE n.user=? AND NOT EXISTS(SELECT 1 FROM notification_reads r WHERE r.user=n.user AND r.notification=n.id)',(user['id'],))[0])
            if path=='/api/notifications':
                if post:
                    ids=b.get('ids',[])
                    if not isinstance(ids,list) or len(ids)>200:raise ValueError('通知参数无效')
                    for nid in ids:db.execute('INSERT OR IGNORE INTO notification_reads(user,notification) SELECT ?,id FROM notifications WHERE user=? AND id=?',(user['id'],user['id'],int(nid)))
                return self.send(200,db.query('SELECT n.id,n.message,n.created,CASE WHEN r.notification IS NULL THEN 0 ELSE 1 END is_read FROM notifications n LEFT JOIN notification_reads r ON r.notification=n.id AND r.user=n.user WHERE n.user=? ORDER BY n.id DESC LIMIT 200',(user['id'],)))
            if path=='/api/admin' and not post:
                db.require_admin(user)
                users=db.query('SELECT id,name,age,role FROM users')
                for u in users:u['access']=db.access(u['id']);u['last_visit']=db.query("SELECT MAX(created) time FROM activity WHERE user=? AND event='login'",(u['id'],))[0]['time']
                return self.send(200,{'users':users,'libraries':ordered(db),'grants':db.query('SELECT * FROM grants'),'defaults':db.default_access()})
            if path=='/api/settings':
                db.require_admin(user)
                if post:
                    if 'presentation' in b:save_config(db,user,DATA,b['presentation'])
                    db.update_settings(user,b)
                return self.send(200,{'password_policy':db.password_policy(),'default_access':db.default_access(),'log_days':db.setting('log_days',30),'presentation':config(db,DATA)})
            if path=='/api/activity' and not post:
                db.require_admin(user);args=parse_qs(urlparse(self.path).query);uid=int(args.get('user',['0'])[0]);event=args.get('event',[''])[0];since=float(args.get('since',['0'])[0]);until=float(args.get('until',[str(time.time())])[0]);offset=max(0,int(args.get('offset',['0'])[0]))
                return self.send(200,db.query("SELECT id,user,name,event,detail,created FROM activity WHERE (?=0 OR user=?) AND (?='' OR event=?) AND created>=? AND created<=? ORDER BY id DESC LIMIT 100 OFFSET ?",(uid,uid,event,event,since,until,offset)))
            if path=='/api/scan-jobs':
                db.require_admin(user)
                return self.send(200,db.query('SELECT j.*,l.name FROM index_jobs j LEFT JOIN libraries l ON l.id=j.library ORDER BY j.id DESC LIMIT 100'))
            if path=='/api/scan-schedule':
                db.require_admin(user)
                if post:
                    hour=int(b.get('hour',3))
                    if not 0<=hour<=23:raise ValueError('运行时间无效')
                    db.put_setting('scan_schedule',{'enabled':bool(b.get('enabled')),'hour':hour});db.audit(user,'settings','修改本地扫描计划')
                return self.send(200,db.setting('scan_schedule',{'enabled':False,'hour':3}))
            if path=='/api/system' and not post:
                db.require_admin(user)
                return self.send(200,{'version':VERSION,'database':'PostgreSQL' if os.environ.get('NAS_DATABASE_DSN') else 'SQLite','registration':'invite_only','storage':'read_only_local', 'integrations':{'PT':'not_connected','qBittorrent':'not_connected','TMDB':'not_connected','CD2/115':'not_connected','微信':'not_connected','转码':'not_connected','归档':'not_connected'}})
            if path.startswith('/library-cover/') and not post:
                lid=int(path.rsplit('/',1)[1])
                if lid not in [l['id'] for l in ordered(db,user)]:raise PermissionError('媒体库无权访问')
                name=db.setting('library_cover:'+str(lid),'')
                p=Path(config(db,DATA)['metadata_path'])/'covers'/name
                if not name or p.name!=name or p.is_symlink() or not p.is_file():return self.send(404,'')
                return self.send(200,p.read_bytes(),mimetypes.guess_type(str(p))[0] or 'image/jpeg')
            if path=='/api/episodes' and not post:
                args=parse_qs(urlparse(self.path).query)
                data=episode_page(db,user,int(args.get('id',['0'])[0]),max(0,int(args.get('offset',['0'])[0])))
                for row in data['items']:row.pop('path',None)
                return self.send(200,data)
            if path=='/api/media/detail' and not post:
                mid=int(parse_qs(urlparse(self.path).query).get('id',['0'])[0])
                db.media(user,mid)
                return self.send(200,next(m for m in db.catalog(user,mid=mid) if m['id']==mid))
            if path=='/api/library-folders' and not post:
                db.require_admin(user);args=parse_qs(urlparse(self.path).query);lid=int(args.get('library',['0'])[0]);source=next((l for l in ordered(db,user) if l['id']==lid),None)
                if not source or source.get('path') is None:raise ValueError('媒体库尚未配置目录')
                value=args.get('path',[source['path']])[0];base=(MEDIA/source['path']).resolve();target=(MEDIA/value).resolve()
                if target!=base and base not in target.parents:raise PermissionError('目录超出媒体库范围')
                result=browse(MEDIA,value,args.get('after',[''])[0]);result['parent']=None if target==base else result['parent'];return self.send(200,result)
            if path=='/api/directories' and not post:
                db.require_admin(user)
                args=parse_qs(urlparse(self.path).query)
                return self.send(200,browse(MEDIA,args.get('path',[''])[0],args.get('after',[''])[0],args.get('q',[''])[0]))
            if path=='/api/libraries/delete' and post:
                db.require_admin(user);lid=int(b['library'])
                if not db.query('SELECT id FROM libraries WHERE id=?',(lid,)):raise ValueError('库不存在')
                with db.db:
                    db.db.execute('DELETE FROM media_metadata WHERE media IN (SELECT id FROM media WHERE library=?)',(lid,))
                    db.db.execute('DELETE FROM favorite_times WHERE media IN (SELECT id FROM media WHERE library=?)',(lid,))
                    db.db.execute('DELETE FROM records WHERE media IN (SELECT id FROM media WHERE library=?)',(lid,))
                    for table in ('media','grants','library_sources','index_jobs'):db.db.execute('DELETE FROM '+table+' WHERE library=?',(lid,))
                    db.db.execute('DELETE FROM libraries WHERE id=?',(lid,))
                db.audit(user,'library_delete',str(lid));return self.send(200,{'ok':True,'files_deleted':False})
            if path=='/api/libraries/config' and post:
                if b.get('background'):return self.send(202,enqueue(db,user,MEDIA,b,int(b['library'])))
                return self.send(200,save_library(db,user,MEDIA,b,int(b['library'])))
            if path=='/api/libraries' and post:
                db.require_admin(user)
                if b.get('background'):return self.send(202,enqueue(db,user,MEDIA,b))
                if 'kind' in b:return self.send(201,save_library(db,user,MEDIA,b))
                name=str(b['name']).strip()
                if not name or len(name)>100:raise ValueError('库名称无效')
                return self.send(201,{'id':db.execute('INSERT INTO libraries(name) VALUES(?)',(name,))})
            if path=='/api/users/create' and post:
                return self.send(201,{'id':db.create_user(user,b)})
            if path in ('/api/users/edit','/api/users/delete') and post:
                db.edit_user(user,int(b['user']),b,path.endswith('delete'));return self.send(200,{'ok':True})
            if path=='/api/users/group' and post:
                db.require_admin(user);uid=int(b['user']);age=int(b['age'])
                if age not in (0,18) or not db.query("SELECT id FROM users WHERE id=? AND role='member'",(uid,)):raise ValueError('仅能编辑成员的儿童或成年分组')
                db.execute('UPDATE users SET age=? WHERE id=?',(age,uid));return self.send(200,{'ok':True})
            if path=='/api/grants' and post:
                db.require_admin(user)
                if not db.query('SELECT id FROM users WHERE id=?',(int(b['user']),)) or not db.query('SELECT id FROM libraries WHERE id=?',(int(b['library']),)):raise ValueError('用户或库不存在')
                db.execute('INSERT OR IGNORE INTO grants VALUES(?,?)',(int(b['user']),int(b['library']))) if b.get('allowed') else db.execute('DELETE FROM grants WHERE user=? AND library=?',(int(b['user']),int(b['library'])))
                return self.send(200,{'ok':True})
            if path=='/api/media' and post:
                db.require_admin(user)
                target=(MEDIA/b['path']).resolve()
                if MEDIA not in target.parents or not target.is_file() or target.suffix.lower() not in ('.mp4','.m4v','.webm','.mp3','.m4a','.flac','.ogg','.wav'):raise ValueError('仅支持媒体根目录内现有音视频文件')
                if b['kind'] not in ('movie','episode','track') or int(b['min_age']) not in (0,12,18,99):raise ValueError('类型或分级无效')
                if not db.query('SELECT id FROM libraries WHERE id=?',(int(b['library']),)):raise ValueError('库不存在')
                return self.send(201,{'id':db.execute('INSERT INTO media(library,kind,title,path,min_age,artist,album) VALUES(?,?,?,?,?,?,?)',(int(b['library']),b['kind'],str(b['title'])[:200],str(target.relative_to(MEDIA)),int(b['min_age']),str(b.get('artist',''))[:200],str(b.get('album',''))[:200]))})
            if path.startswith('/artwork/') and not post:
                media=db.media(user,int(path.split('/')[-1]));asset=locate(MEDIA,media['path'],parse_qs(urlparse(self.path).query).get('variant',[''])[0]=='backdrop')
                if not asset:return self.send(404,{'error':'暂无预览图'})
                return self.send(200,asset[0].read_bytes(),asset[1])
            if path.startswith('/stream/') and not post:return self.stream(db.media(user,int(path.split('/')[-1])))
            return self.send(404,{'error':'接口不存在'})
        except PermissionError as e:self.send(403,{'error':'需要登录、管理员权限或目录读取权限'})
        except ValueError as e:self.send(400,{'error':str(e) or '输入无效或状态不允许'})
        except (KeyError,TypeError,json.JSONDecodeError):self.send(400,{'error':'输入无效或状态不允许'})
        except Exception:self.send(500,{'error':'服务内部错误'})
        finally:db.db.close()
    def stream(self,media):
        target=(MEDIA/media['path']).resolve()
        if MEDIA not in target.parents or not target.is_file():return self.send(404,{'error':'媒体文件不可用'})
        size=target.stat().st_size;start=0;end=size-1;status=200
        value=self.headers.get('Range')
        if value:
            m=re.fullmatch(r'bytes=(\d*)-(\d*)',value)
            if not m or not any(m.groups()):return self.send(416,{},extra={'Content-Range':'bytes */'+str(size)})
            if m[1]:start=int(m[1]);end=min(int(m[2]) if m[2] else end,end)
            else:start=max(0,size-int(m[2]))
            if start>end or start>=size:return self.send(416,{},extra={'Content-Range':'bytes */'+str(size)})
            status=206
        self.send_response(status);self.send_header('Content-Type',mimetypes.guess_type(str(target))[0] or 'application/octet-stream')
        self.send_header('Content-Length',str(end-start+1));self.send_header('Accept-Ranges','bytes');self.send_header('Cache-Control','private, no-store');self.send_header('X-Content-Type-Options','nosniff')
        if status==206:self.send_header('Content-Range',f'bytes {start}-{end}/{size}')
        self.end_headers()
        try:
            with target.open('rb') as f:
                f.seek(start);left=end-start+1
                while left:
                    chunk=f.read(min(262144,left))
                    if not chunk:break
                    self.wfile.write(chunk);left-=len(chunk)
        except (BrokenPipeError,ConnectionResetError):pass

def main():
    threading.Thread(target=worker,args=(DATA,MEDIA),daemon=True).start()
    server=ThreadingHTTPServer((os.environ.get('NAS_HOST','127.0.0.1'),int(os.environ.get('NAS_PORT','8787'))),Handler)
    print('[DONE] NAS 影音之旅服务已启动',flush=True);server.serve_forever()
if __name__=='__main__':main()
