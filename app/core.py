"""Original persistence and authorization for NAS 影音之旅."""
import hashlib
import hmac
import secrets
import sqlite3
import time
from pathlib import Path

SCHEMA = '''
CREATE TABLE IF NOT EXISTS settings(key TEXT PRIMARY KEY, value TEXT NOT NULL);
CREATE TABLE IF NOT EXISTS users(id INTEGER PRIMARY KEY, name TEXT UNIQUE NOT NULL, password TEXT NOT NULL, role TEXT NOT NULL, age INTEGER NOT NULL);
CREATE TABLE IF NOT EXISTS invites(code TEXT PRIMARY KEY, age INTEGER NOT NULL, expires REAL NOT NULL, used INTEGER DEFAULT 0);
CREATE TABLE IF NOT EXISTS sessions(token TEXT PRIMARY KEY, user INTEGER NOT NULL, expires REAL NOT NULL);
CREATE TABLE IF NOT EXISTS libraries(id INTEGER PRIMARY KEY, name TEXT NOT NULL);
CREATE TABLE IF NOT EXISTS grants(user INTEGER, library INTEGER, PRIMARY KEY(user,library));
CREATE TABLE IF NOT EXISTS media(id INTEGER PRIMARY KEY, library INTEGER NOT NULL, kind TEXT NOT NULL, title TEXT NOT NULL, path TEXT NOT NULL, min_age INTEGER NOT NULL, artist TEXT DEFAULT '', album TEXT DEFAULT '');
CREATE TABLE IF NOT EXISTS records(user INTEGER, media INTEGER, position REAL DEFAULT 0, favorite INTEGER DEFAULT 0, played REAL, PRIMARY KEY(user,media));
CREATE TABLE IF NOT EXISTS tasks(id INTEGER PRIMARY KEY, identity TEXT UNIQUE NOT NULL, title TEXT NOT NULL, status TEXT NOT NULL, min_age INTEGER NOT NULL, created REAL NOT NULL);
CREATE TABLE IF NOT EXISTS requesters(task INTEGER, user INTEGER, PRIMARY KEY(task,user));
CREATE TABLE IF NOT EXISTS notifications(id INTEGER PRIMARY KEY, user INTEGER, message TEXT NOT NULL, created REAL NOT NULL);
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
        Path(path).parent.mkdir(parents=True, exist_ok=True)
        self.db = sqlite3.connect(path, timeout=15)
        self.db.row_factory = sqlite3.Row
        self.db.executescript(SCHEMA)
        self.db.execute("INSERT OR IGNORE INTO settings SELECT 'initialized','1' WHERE EXISTS(SELECT 1 FROM users) OR EXISTS(SELECT 1 FROM media) OR EXISTS(SELECT 1 FROM libraries) OR EXISTS(SELECT 1 FROM tasks) OR EXISTS(SELECT 1 FROM invites)")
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
    @staticmethod
    def validate(name, password):
        if not 2 <= len(name) <= 40 or not 12 <= len(password) <= 256: raise ValueError('用户名需2–40字，密码需12–256字')
    def invite(self, admin, age):
        self.require_admin(admin)
        if age not in (0,12,18): raise ValueError('年龄权限只能为0、12或18')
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
            self.db.execute('UPDATE invites SET used=1 WHERE code=?',(digest(code),)); self.db.commit(); return uid
        except Exception:
            self.db.rollback(); raise ValueError('注册失败：名称冲突或邀请码无效')
    def login(self,name,password):
        rows=self.query('SELECT * FROM users WHERE name=?',(name,))
        if not rows or not password_ok(password, rows[0]['password']): raise PermissionError('登录失败')
        token=secrets.token_urlsafe(32)
        self.execute('INSERT INTO sessions VALUES(?,?,?)',(digest(token),rows[0]['id'],time.time()+86400))
        return token
    def user(self,token):
        rows=self.query('SELECT u.id,u.name,u.role,u.age FROM users u JOIN sessions s ON u.id=s.user WHERE s.token=? AND s.expires>?',(digest(token),time.time()))
        if not rows: raise PermissionError('请先登录')
        return rows[0]
    @staticmethod
    def require_admin(user):
        if user['role']!='admin': raise PermissionError('需要管理员权限')
    def catalog(self,user,q=''):
        return self.query('''SELECT m.id,m.kind,m.title,m.artist,m.album,m.min_age,COALESCE(r.position,0) position,COALESCE(r.favorite,0) favorite FROM media m LEFT JOIN records r ON r.media=m.id AND r.user=? WHERE (?='admin' OR EXISTS(SELECT 1 FROM grants g WHERE g.user=? AND g.library=m.library)) AND m.min_age<=? AND m.title LIKE ? ORDER BY m.id DESC''',(user['id'],user['role'],user['id'],user['age'],'%'+q+'%'))
    def media(self,user,mid):
        if not any(m['id']==mid for m in self.catalog(user)): raise PermissionError('媒体不存在或无权访问')
        return self.query('SELECT * FROM media WHERE id=?',(mid,))[0]
    def record(self,user,mid,position=None,favorite=None):
        self.media(user,mid)
        self.execute('INSERT OR IGNORE INTO records(user,media) VALUES(?,?)',(user['id'],mid))
        if position is not None:
            position=float(position)
            if not 0<=position<=864000: raise ValueError('播放位置无效')
            self.execute('UPDATE records SET position=?,played=CASE WHEN ?>=30 THEN ? ELSE played END WHERE user=? AND media=?',(position,position,time.time(),user['id'],mid))
        if favorite is not None:self.execute('UPDATE records SET favorite=? WHERE user=? AND media=?',(int(bool(favorite)),user['id'],mid))
    def request(self,user,identity,title,min_age):
        # Unknown rating always requires review; approval never changes user access.
        if not identity or len(identity)>160 or not title or len(title)>200: raise ValueError('身份及名称无效')
        min_age=int(min_age)
        if min_age not in (0,12,18,99):raise ValueError('分级无效')
        self.execute('INSERT OR IGNORE INTO tasks(identity,title,status,min_age,created) VALUES(?,?,?,?,?)',(identity,title,'pending_review',min_age,time.time()))
        task=self.query('SELECT * FROM tasks WHERE identity=?',(identity,))[0]
        self.execute('INSERT OR IGNORE INTO requesters VALUES(?,?)',(task['id'],user['id']))
        return task
    def tasks(self,user):
        return self.query("SELECT t.* FROM tasks t WHERE ?='admin' OR EXISTS(SELECT 1 FROM requesters r WHERE r.task=t.id AND r.user=?)",(user['role'],user['id']))
    def review(self,user,tid,approve):
        self.require_admin(user)
        if not self.query("SELECT id FROM tasks WHERE id=? AND status='pending_review'",(tid,)):raise ValueError('任务不在待审核状态')
        state='approved_waiting_adapter' if approve else 'rejected'
        self.execute('UPDATE tasks SET status=? WHERE id=?',(state,tid))
        for r in self.query('SELECT user FROM requesters WHERE task=?',(tid,)):
            self.execute('INSERT INTO notifications(user,message,created) VALUES(?,?,?)',(r['user'],'申请审核结果：'+state,time.time()))
