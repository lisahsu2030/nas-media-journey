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
from .library import browse, save_library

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
        if isinstance(body,(dict,list)):body=json.dumps(body,ensure_ascii=False).encode()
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
                if not 0<n<=16384:raise ValueError('请求大小无效')
                b=json.loads(self.rfile.read(n))
                if not isinstance(b,dict):raise ValueError('请求格式无效')
            else:b={}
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
            if not path.startswith('/api/') and not path.startswith('/stream/'):
                routes=('/', '/movies', '/series', '/music', '/favorites', '/requests', '/account', '/login')
                is_route=path in routes or bool(re.fullmatch(r'/media/\d+',path))
                filename='index.html' if is_route else path.lstrip('/')
                target=(STATIC/filename).resolve()
                if STATIC not in target.parents or not target.is_file():return self.send(404,{'error':'页面不存在'})
                return self.send(200,target.read_bytes(),mimetypes.guess_type(str(target))[0] or 'application/octet-stream')
            cookie=SimpleCookie();cookie.load(self.headers.get('Cookie',''))
            token=cookie['nas_session'].value if 'nas_session' in cookie else ''
            user=db.user(token)
            if path=='/api/me':return self.send(200,user)
            if path=='/api/logout' and post:
                db.execute('DELETE FROM sessions WHERE token=?',(digest(token),));return self.send(200,{'ok':True},extra={'Set-Cookie':'nas_session=; Path=/; Max-Age=0; HttpOnly; SameSite=Strict'})
            if path=='/api/catalog' and not post:return self.send(200,db.catalog(user,parse_qs(urlparse(self.path).query).get('q',[''])[0],int(parse_qs(urlparse(self.path).query).get('limit',['100'])[0]),int(parse_qs(urlparse(self.path).query).get('offset',['0'])[0]),kind=parse_qs(urlparse(self.path).query).get('kind',[''])[0],favorite=parse_qs(urlparse(self.path).query).get('favorite',['0'])[0]=='1'))
            if path=='/api/records' and post:
                db.record(user,int(b['media']),b.get('position'),b.get('favorite'));return self.send(200,{'ok':True})
            if path=='/api/tasks':
                if not post:return self.send(200,db.tasks(user))
                title=str(b.get('title','')).strip()
                kind=b.get('kind','movie')
                if kind not in ('movie','episode','track'):raise ValueError('媒体类型无效')
                identity=b.get('identity') or 'unresolved:'+kind+':'+digest(' '.join(title.casefold().split()))
                return self.send(201,db.request(user,identity,title,b.get('min_age',99)))
            if path=='/api/review' and post:db.review(user,int(b['task']),bool(b['approve']));return self.send(200,{'ok':True})
            if path=='/api/invites' and post:return self.send(201,{'code':db.invite(user,int(b['age']))})
            if path=='/api/notifications':return self.send(200,db.query('SELECT id,message,created FROM notifications WHERE user=? ORDER BY id DESC',(user['id'],)))
            if path=='/api/admin' and not post:
                db.require_admin(user)
                return self.send(200,{'users':db.query('SELECT id,name,age,role FROM users'),'libraries':db.query('SELECT l.*,s.kind,s.path,s.min_age FROM libraries l LEFT JOIN library_sources s ON s.library=l.id'),'grants':db.query('SELECT * FROM grants')})
            if path=='/api/system' and not post:
                db.require_admin(user)
                return self.send(200,{'version':'0.3.0','database':'PostgreSQL' if os.environ.get('NAS_DATABASE_DSN') else 'SQLite','registration':'invite_only','storage':'read_only_local', 'integrations':{'PT':'not_connected','qBittorrent':'not_connected','TMDB':'not_connected','CD2/115':'not_connected','微信':'not_connected','转码':'not_connected','归档':'not_connected'}})
            if path=='/api/media/detail' and not post:
                mid=int(parse_qs(urlparse(self.path).query).get('id',['0'])[0])
                db.media(user,mid)
                return self.send(200,next(m for m in db.catalog(user,mid=mid) if m['id']==mid))
            if path=='/api/directories' and not post:
                db.require_admin(user)
                value=parse_qs(urlparse(self.path).query).get('path',[''])[0]
                return self.send(200,browse(MEDIA,value))
            if path=='/api/libraries/delete' and post:
                db.require_admin(user);lid=int(b['library'])
                if not db.query('SELECT id FROM libraries WHERE id=?',(lid,)):raise ValueError('库不存在')
                with db.db:
                    db.db.execute('DELETE FROM records WHERE media IN (SELECT id FROM media WHERE library=?)',(lid,))
                    for table in ('media','grants','library_sources'):db.db.execute('DELETE FROM '+table+' WHERE library=?',(lid,))
                    db.db.execute('DELETE FROM libraries WHERE id=?',(lid,))
                return self.send(200,{'ok':True,'files_deleted':False})
            if path=='/api/libraries/config' and post:
                return self.send(200,save_library(db,user,MEDIA,b,int(b['library'])))
            if path=='/api/libraries' and post:
                db.require_admin(user)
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
            if path.startswith('/stream/') and not post:return self.stream(db.media(user,int(path.split('/')[-1])))
            return self.send(404,{'error':'接口不存在'})
        except PermissionError as e:self.send(403,{'error':'需要登录、管理员权限或目录读取权限'})
        except (ValueError,KeyError,TypeError,json.JSONDecodeError):self.send(400,{'error':'输入无效或状态不允许'})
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
    server=ThreadingHTTPServer((os.environ.get('NAS_HOST','127.0.0.1'),int(os.environ.get('NAS_PORT','8787'))),Handler)
    print('[DONE] NAS 影音之旅服务已启动',flush=True);server.serve_forever()
if __name__=='__main__':main()
