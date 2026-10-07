from .episodes import identity as episode_identity
"""Original persistence and authorization for NAS 影音之旅."""
import hashlib
import hmac
import secrets
import sqlite3
import time
import os
import json
from pathlib import Path

SCHEMA = '''
CREATE TABLE IF NOT EXISTS settings(key TEXT PRIMARY KEY, value TEXT NOT NULL);
CREATE TABLE IF NOT EXISTS users(id INTEGER PRIMARY KEY, name TEXT UNIQUE NOT NULL, password TEXT NOT NULL, role TEXT NOT NULL, age INTEGER NOT NULL);
CREATE TABLE IF NOT EXISTS invites(code TEXT PRIMARY KEY, age INTEGER NOT NULL, expires REAL NOT NULL, used INTEGER DEFAULT 0);
CREATE TABLE IF NOT EXISTS sessions(token TEXT PRIMARY KEY, user INTEGER NOT NULL, expires REAL NOT NULL);
CREATE TABLE IF NOT EXISTS libraries(id INTEGER PRIMARY KEY, name TEXT NOT NULL);
CREATE TABLE IF NOT EXISTS library_sources(library INTEGER PRIMARY KEY, kind TEXT NOT NULL, path TEXT NOT NULL, min_age INTEGER NOT NULL);
CREATE TABLE IF NOT EXISTS grants(user INTEGER, library INTEGER, PRIMARY KEY(user,library));
CREATE TABLE IF NOT EXISTS media(id INTEGER PRIMARY KEY, library INTEGER NOT NULL, kind TEXT NOT NULL, title TEXT NOT NULL, path TEXT NOT NULL, min_age INTEGER NOT NULL, artist TEXT DEFAULT '', album TEXT DEFAULT '');
CREATE TABLE IF NOT EXISTS records(user INTEGER, media INTEGER, position REAL DEFAULT 0, favorite INTEGER DEFAULT 0, played REAL, PRIMARY KEY(user,media));
CREATE TABLE IF NOT EXISTS notification_reads(user INTEGER, notification INTEGER, PRIMARY KEY(user,notification));
CREATE TABLE IF NOT EXISTS media_metadata(media INTEGER PRIMARY KEY, rating REAL, year INTEGER, genre TEXT DEFAULT '', country TEXT DEFAULT '', resolution TEXT DEFAULT '', dynamic_range TEXT DEFAULT '', audio_spec TEXT DEFAULT '', actors TEXT DEFAULT '', matched TEXT DEFAULT '');
CREATE TABLE IF NOT EXISTS favorite_times(user INTEGER, media INTEGER, created REAL NOT NULL, PRIMARY KEY(user,media));
CREATE TABLE IF NOT EXISTS tasks(id INTEGER PRIMARY KEY, identity TEXT UNIQUE NOT NULL, title TEXT NOT NULL, status TEXT NOT NULL, min_age INTEGER NOT NULL, created REAL NOT NULL);
CREATE TABLE IF NOT EXISTS requesters(task INTEGER, user INTEGER, PRIMARY KEY(task,user));
CREATE TABLE IF NOT EXISTS notifications(id INTEGER PRIMARY KEY, user INTEGER, message TEXT NOT NULL, created REAL NOT NULL);
CREATE TABLE IF NOT EXISTS user_access(user INTEGER PRIMARY KEY, mode TEXT NOT NULL);
CREATE TABLE IF NOT EXISTS activity(id INTEGER PRIMARY KEY, user INTEGER, name TEXT NOT NULL, event TEXT NOT NULL, detail TEXT NOT NULL, created REAL NOT NULL);
CREATE TABLE IF NOT EXISTS index_jobs(id INTEGER PRIMARY KEY, library INTEGER NOT NULL, status TEXT NOT NULL, found INTEGER DEFAULT 0, added INTEGER DEFAULT 0, error TEXT DEFAULT '', created REAL NOT NULL, updated REAL NOT NULL);
'''

def digest(value):
    return hashlib.sha256(value.encode()).hexdigest()

def password_hash(value):
    salt = secrets.token_hex(16)
    return salt + ':' + hashlib.pbkdf2_hmac('sha256', value.encode(), salt.encode(), 310000).hex()

def password_ok(value, stored):
    salt, wanted = stored.split(':')
    return hmac.compare_digest(wanted, hashlib.pbkdf2_hmac('sha256', value.encode(), salt.encode(), 310000).hex())

class Store:
    def __init__(self, path):
        dsn=os.environ.get('NAS_DATABASE_DSN')
        if dsn:
            from .postgres import Connection
            self.db=Connection(dsn,SCHEMA)
        else:
            Path(path).parent.mkdir(parents=True, exist_ok=True)
            self.db = sqlite3.connect(path, timeout=15)
            self.db.row_factory = sqlite3.Row
            self.db.executescript(SCHEMA)
        self.db.execute("INSERT OR IGNORE INTO settings SELECT 'initialized','1' WHERE EXISTS(SELECT 1 FROM users) OR EXISTS(SELECT 1 FROM media) OR EXISTS(SELECT 1 FROM libraries) OR EXISTS(SELECT 1 FROM tasks) OR EXISTS(SELECT 1 FROM invites)")
        self.db.execute('UPDATE users SET age=0 WHERE age>0 AND age<18')
        self.db.execute('UPDATE invites SET age=0 WHERE age>0 AND age<18')
        self.db.commit()
    def query(self, sql, args=()):
        return [dict(r) for r in self.db.execute(sql, args)]
    def execute(self, sql, args=()):
        cur = self.db.execute(sql, args); self.db.commit(); return cur.lastrowid
    def needs_setup(self):
        return not self.query("SELECT 1 FROM settings WHERE key='initialized'") and not any(self.query('SELECT 1 FROM '+table+' LIMIT 1') for table in ('users','libraries','media','tasks','invites'))
    def admin(self, name, password):
        self.validate(name, password)
        hashed=password_hash(password)
        try:
            self.db.execute('BEGIN IMMEDIATE')
            if not self.needs_setup(): raise ValueError('管理员已初始化')
            uid=self.db.execute("INSERT INTO users(name,password,role,age) VALUES(?,?,'admin',18)",(name,hashed)).lastrowid
            self.db.execute("INSERT INTO settings VALUES('initialized','1')")
            self.db.commit();return uid
        except Exception:
            self.db.rollback();raise
    def setting(self,key,default):
        rows=self.query('SELECT value FROM settings WHERE key=?',(key,))
        return json.loads(rows[0]['value']) if rows else default
    def put_setting(self,key,value):
        self.db.execute('DELETE FROM settings WHERE key=?',(key,));self.db.execute('INSERT INTO settings VALUES(?,?)',(key,json.dumps(value)));self.db.commit()
    def password_policy(self):return self.setting('password_policy',{'minimum':12,'upper':False,'lower':False,'digit':False,'symbol':False})
    def validate(self,name,password):
        policy=self.password_policy()
        if not isinstance(name,str) or not isinstance(password,str) or not 2<=len(name)<=40:raise ValueError('用户名需2–40字')
        if not policy['minimum']<=len(password)<=256:raise ValueError('密码长度需'+str(policy['minimum'])+'–256字')
        checks={'upper':any(c.isupper() for c in password),'lower':any(c.islower() for c in password),'digit':any(c.isdigit() for c in password),'symbol':any(not c.isalnum() and not c.isspace() for c in password)}
        if any(policy[k] and not checks[k] for k in checks):raise ValueError('密码不满足当前字符组合要求')
    def default_access(self):return self.setting('default_access',{'mode':'none','libraries':[]})
    def access(self,uid):
        rows=self.query('SELECT mode FROM user_access WHERE user=?',(uid,));return {'mode':rows[0]['mode'] if rows else 'selected','libraries':[x['library'] for x in self.query('SELECT library FROM grants WHERE user=?',(uid,))]}
    def set_access(self,uid,b):
        mode=b.get('mode','selected');ids=b.get('libraries',[])
        if mode not in ('none','all','selected') or not isinstance(ids,list):raise ValueError('媒体库权限设置无效')
        ids=set(int(x) for x in ids)
        if ids-set(x['id'] for x in self.query('SELECT id FROM libraries')):raise ValueError('授权库不存在')
        self.db.execute('DELETE FROM user_access WHERE user=?',(uid,));self.db.execute('INSERT INTO user_access VALUES(?,?)',(uid,mode))
        self.db.execute('DELETE FROM grants WHERE user=?',(uid,))
        if mode=='selected':self.db.executemany('INSERT INTO grants VALUES(?,?)',[(uid,lid) for lid in ids])
    def libraries(self,user):
        return self.query("SELECT l.*,s.kind FROM libraries l LEFT JOIN library_sources s ON s.library=l.id WHERE ?='admin' OR EXISTS(SELECT 1 FROM user_access a WHERE a.user=? AND a.mode='all') OR EXISTS(SELECT 1 FROM grants g WHERE g.user=? AND g.library=l.id) ORDER BY l.id",(user['role'],user['id'],user['id']))
    def audit(self,user,event,detail=''):
        allowed={'login','logout','search','play_start','play_end','favorite','request','review','user_create','user_edit','user_delete','library_save','library_delete','password_change','settings','scan'}
        if event not in allowed:raise ValueError('日志行为无效')
        self.execute('INSERT INTO activity(user,name,event,detail,created) VALUES(?,?,?,?,?)',(user['id'],user['name'],event,str(detail)[:200],time.time()))
        self.execute('DELETE FROM activity WHERE created<?',(time.time()-86400*self.setting('log_days',30),))
    def update_settings(self,user,b):
        self.require_admin(user)
        if 'password_policy' in b:
            p=b['password_policy'];minimum=int(p.get('minimum',12))
            if not 6<=minimum<=128:raise ValueError('密码最低长度可设为6–128')
            self.put_setting('password_policy',dict(minimum=minimum,**{k:bool(p.get(k,False)) for k in ('upper','lower','digit','symbol')}))
        if 'default_access' in b:
            p=b['default_access'];mode=p.get('mode');ids=p.get('libraries',[])
            if mode not in ('none','all','selected') or not isinstance(ids,list):raise ValueError('默认权限无效')
            ids=list(set(int(x) for x in ids))
            if set(ids)-set(x['id'] for x in self.query('SELECT id FROM libraries')):raise ValueError('授权库不存在')
            self.put_setting('default_access',{'mode':mode,'libraries':ids if mode=='selected' else []})
        if 'log_days' in b:
            days=int(b['log_days'])
            if not 1<=days<=365:raise ValueError('日志保留天数需1–365')
            self.put_setting('log_days',days)
        self.audit(user,'settings','更新系统策略')
    def change_password(self,user,b):
        rows=self.query('SELECT password FROM users WHERE id=?',(user['id'],))
        if not password_ok(b.get('current',''),rows[0]['password']):raise PermissionError('当前密码不正确')
        if b.get('password')!=b.get('confirm'):raise ValueError('两次密码不同')
        self.validate(user['name'],b.get('password',''))
        with self.db:
            self.db.execute('UPDATE users SET password=? WHERE id=?',(password_hash(b['password']),user['id']))
            self.db.execute('DELETE FROM sessions WHERE user=?',(user['id'],))
        self.audit(user,'password_change','密码更新，旧会话已退出')
    def invite(self, admin, age):
        self.require_admin(admin)
        if age not in (0,18): raise ValueError('成员分组只能为儿童或成年')
        code=secrets.token_urlsafe(24)
        self.execute('INSERT INTO invites(code,age,expires) VALUES(?,?,?)',(digest(code),age,time.time()+86400*7))
        return code
    def register(self, code, name, password):
        self.validate(name,password)
        try:
            self.db.execute('BEGIN IMMEDIATE')
            row=self.db.execute('SELECT * FROM invites WHERE code=? AND used=0 AND expires>?',(digest(code),time.time())).fetchone()
            if not row: raise ValueError('邀请码无效或已使用')
            uid=self.db.execute("INSERT INTO users(name,password,role,age) VALUES(?,?,'member',?)",(name,password_hash(password),row['age'])).lastrowid
            self.set_access(uid,self.default_access())
            self.db.execute('UPDATE invites SET used=1 WHERE code=?',(digest(code),)); self.db.commit(); return uid
        except Exception:
            self.db.rollback(); raise ValueError('注册失败：名称冲突或邀请码无效')
    def login(self,name,password):
        rows=self.query('SELECT * FROM users WHERE name=?',(name,))
        if not rows or not password_ok(password, rows[0]['password']): raise PermissionError('登录失败')
        token=secrets.token_urlsafe(32)
        self.execute('INSERT INTO sessions VALUES(?,?,?)',(digest(token),rows[0]['id'],time.time()+86400))
        self.audit(rows[0],'login')
        return token
    def user(self,token):
        rows=self.query('SELECT u.id,u.name,u.role,u.age FROM users u JOIN sessions s ON u.id=s.user WHERE s.token=? AND s.expires>?',(digest(token),time.time()))
        if not rows: raise PermissionError('请先登录')
        return rows[0]
    @staticmethod
    def require_admin(user):
        if user['role']!='admin': raise PermissionError('需要管理员权限')
    def catalog(self,user,q='',limit=100,offset=0,mid=None,kind='',favorite=False,library=None,resume=False,sort='newest',watched='',count=False,filters=None,folder=None,facets=False):
        ordering={'newest':'m.id DESC','oldest':'m.id ASC','title':'m.title ASC,m.id DESC','title_desc':'m.title DESC,m.id DESC','favorite_newest':'COALESCE(f.created,0) DESC,m.id DESC','favorite_oldest':'COALESCE(f.created,0) ASC,m.id ASC'}.get(sort,'m.id DESC')
        sql='''SELECT m.id,m.library,m.kind,m.title,m.artist,m.album,m.min_age,COALESCE(r.position,0) position,COALESCE(r.favorite,0) favorite,r.played,mm.rating,mm.year,mm.resolution,mm.genre,mm.country,mm.dynamic_range,mm.audio_spec,mm.matched FROM media m LEFT JOIN records r ON r.media=m.id AND r.user=? LEFT JOIN media_metadata mm ON mm.media=m.id LEFT JOIN favorite_times f ON f.media=m.id AND f.user=r.user WHERE (?='admin' OR EXISTS(SELECT 1 FROM user_access a WHERE a.user=? AND a.mode='all') OR EXISTS(SELECT 1 FROM grants g WHERE g.user=? AND g.library=m.library)) AND m.min_age<=? AND NOT EXISTS(SELECT 1 FROM library_sources ls WHERE ls.library=m.library AND ((ls.path<>'' AND substr(m.path,1,length(ls.path)+1)<>ls.path||'/') OR ls.kind<>m.kind)) AND (lower(m.title) LIKE lower(?) OR lower(COALESCE(mm.actors,'')) LIKE lower(?)) AND (?='' OR m.kind=?) AND (?=0 OR COALESCE(r.favorite,0)=1) AND COALESCE(?,m.id)=m.id AND COALESCE(?,m.library)=m.library AND (?=0 OR COALESCE(r.position,0)>0) AND (?='' OR (?='yes' AND r.played IS NOT NULL) OR (?='no' AND r.played IS NULL)) ORDER BY CASE WHEN ?=1 THEN r.played ELSE NULL END DESC,'''+ordering+''' LIMIT ? OFFSET ?'''
        args=(user['id'],user['role'],user['id'],user['id'],user['age'],'%'+q+'%','%'+q+'%',kind,kind,int(bool(favorite)),mid,library,int(bool(resume)),watched,watched,watched,int(bool(resume)),min(200,max(1,int(limit))),max(0,int(offset)))
        where,order=sql.split(' ORDER BY ',1);extra=[];values=[]
        for key,value in (filters or {}).items():
            if key in ('genre','country','resolution','dynamic_range','audio_spec','matched','year') and value:
                if key=='matched' and value=='unmatched':extra.append("COALESCE(mm.matched,'')=''");continue
                extra.append('COALESCE(CAST(mm.'+key+" AS TEXT),'') LIKE ?");values.append('%'+str(value)[:100]+'%')
        if folder:
            prefix=str(folder).rstrip('/')+'/'
            extra.append('substr(m.path,1,?)=?');values.extend([len(prefix),prefix])
        where+=''.join(' AND '+x for x in extra);args=args[:-3]+tuple(values)+args[-3:];sql=where+' ORDER BY '+order
        if facets:
            result={}
            for key in ('genre','country','resolution','dynamic_range','audio_spec','year'):
                rows=self.query('SELECT DISTINCT mm.'+key+' value '+where[where.index('FROM media'):]+" AND mm."+key+" IS NOT NULL AND CAST(mm."+key+" AS TEXT)<>'' LIMIT 100",args[:-3])
                result[key]=sorted({v for r in rows for v in str(r['value']).split('|') if v})
            return result
        if count:return self.query('SELECT COUNT(*) total FROM ('+sql.rsplit(' ORDER BY ',1)[0]+') visible',args[:-3])[0]['total']
        rows=self.query(sql,args)
        return [dict(row,series_title=(episode_identity(row['title']) or [None])[0] if row['kind']=='episode' else None) for row in rows]
    def home(self,user):
        libraries=self.libraries(user)
        return {'libraries':[dict(l,items=self.catalog(user,library=l['id'],limit=12)) for l in libraries], 'resume':self.catalog(user,limit=12,resume=True)}
    def media(self,user,mid):
        visible=self.catalog(user,mid=mid)
        if not visible: raise PermissionError('媒体不存在或无权访问')
        return dict(self.query('SELECT * FROM media WHERE id=?',(mid,))[0],position=visible[0]['position'],favorite=visible[0]['favorite'])
    def record(self,user,mid,position=None,favorite=None):
        self.media(user,mid)
        self.execute('INSERT OR IGNORE INTO records(user,media) VALUES(?,?)',(user['id'],mid))
        if position is not None:
            position=float(position)
            if not 0<=position<=864000: raise ValueError('播放位置无效')
            self.execute('UPDATE records SET position=?,played=CASE WHEN ?>=30 THEN ? ELSE played END WHERE user=? AND media=?',(position,position,time.time(),user['id'],mid))
        if favorite is not None:
            if favorite:self.execute('INSERT OR IGNORE INTO favorite_times(user,media,created) VALUES(?,?,?)',(user['id'],mid,time.time()))
            else:self.execute('DELETE FROM favorite_times WHERE user=? AND media=?',(user['id'],mid))
            self.execute('UPDATE records SET favorite=? WHERE user=? AND media=?',(int(bool(favorite)),user['id'],mid))
    def request(self,user,identity,title,min_age):
        # Unknown rating always requires review; approval never changes user access.
        if not identity or len(identity)>160 or not title or len(title)>200: raise ValueError('身份及名称无效')
        min_age=int(min_age)
        if min_age not in (0,12,18,99):raise ValueError('分级无效')
        self.execute('INSERT OR IGNORE INTO tasks(identity,title,status,min_age,created) VALUES(?,?,?,?,?)',(identity,title,'pending_review',min_age,time.time()))
        task=self.query('SELECT * FROM tasks WHERE identity=?',(identity,))[0]
        self.execute('INSERT OR IGNORE INTO requesters VALUES(?,?)',(task['id'],user['id']))
        return task
    def tasks(self,user,mine=False):
        return self.query("SELECT t.* FROM tasks t WHERE ?='admin' OR EXISTS(SELECT 1 FROM requesters r WHERE r.task=t.id AND r.user=?)",('member' if mine else user['role'],user['id']))
    def create_user(self,actor,b):
        self.require_admin(actor)
        name=str(b.get('name','')).strip();password=b.get('password','');self.validate(name,password)
        if password!=b.get('confirm'):raise ValueError('两次密码不同')
        role=b.get('role','member');age=int(b.get('age',0));ids=b.get('libraries',[])
        if role not in ('admin','member') or age not in (0,18) or not isinstance(ids,list):raise ValueError('账户信息无效')
        ids=set(int(x) for x in ids)
        hashed=password_hash(password)
        try:
            self.db.execute('BEGIN IMMEDIATE')
            if self.query('SELECT id FROM users WHERE name=?',(name,)):raise ValueError('用户名已存在')
            if ids-set(x['id'] for x in self.query('SELECT id FROM libraries')):raise ValueError('授权库不存在')
            uid=self.db.execute('INSERT INTO users(name,password,role,age) VALUES(?,?,?,?)',(name,hashed,role,18 if role=='admin' else age)).lastrowid
            self.set_access(uid,b if 'libraries' in b or 'mode' in b else self.default_access());self.db.commit();self.audit(actor,'user_create',name);return uid
        except Exception:
            self.db.rollback();raise
    def edit_user(self,actor,uid,b,delete=False):
        self.require_admin(actor)
        try:
            self.db.execute('BEGIN IMMEDIATE')
            rows=self.query('SELECT id,name,role,age FROM users WHERE id=?',(uid,))
            if not rows:raise ValueError('用户不存在')
            old=rows[0];role=b.get('role',old['role']);age=int(b.get('age',old['age']));name=str(b.get('name',old['name'])).strip()
            if role not in ('admin','member') or age not in (0,18) or not 2<=len(name)<=40:raise ValueError('用户信息无效')
            if old['role']=='admin' and (delete or role!='admin') and len(self.query("SELECT id FROM users WHERE role='admin'"))<=1:raise ValueError('不能删除或降级最后一个管理员')
            if delete:
                for table in ('grants','records','favorite_times','notification_reads','requesters','notifications','sessions','user_access'):self.db.execute('DELETE FROM '+table+' WHERE user=?',(uid,))
                self.db.execute('DELETE FROM users WHERE id=?',(uid,))
                self.db.execute('DELETE FROM settings WHERE key=?',('preferences:'+str(uid),))
            else:
                self.db.execute('UPDATE users SET name=?,role=?,age=? WHERE id=?',(name,role,18 if role=='admin' else age,uid))
                if 'libraries' in b:
                    if not isinstance(b['libraries'],list):raise ValueError('授权库需为列表')
                    ids=set(int(x) for x in b['libraries']);valid=set(x['id'] for x in self.query('SELECT id FROM libraries'))
                    if ids-valid:raise ValueError('授权库不存在')
                    self.set_access(uid,b)
            self.db.commit();self.audit(actor,'user_delete' if delete else 'user_edit',old['name'])
        except Exception:
            self.db.rollback();raise
    def review(self,user,tid,approve):
        self.require_admin(user)
        if not self.query("SELECT id FROM tasks WHERE id=? AND status='pending_review'",(tid,)):raise ValueError('任务不在待审核状态')
        state='approved_waiting_adapter' if approve else 'rejected'
        self.audit(user,'review','批准申请' if approve else '拒绝申请')
        self.execute('UPDATE tasks SET status=? WHERE id=?',(state,tid))
        for r in self.query('SELECT user FROM requesters WHERE task=?',(tid,)):
            self.execute('INSERT INTO notifications(user,message,created) VALUES(?,?,?)',(r['user'],'申请审核结果：'+state,time.time()))
