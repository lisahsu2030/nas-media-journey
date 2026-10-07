"""PostgreSQL connection facade for the existing parameterized store."""
import re
import os
from pathlib import Path
import threading
import psycopg
from psycopg.rows import dict_row
LOCK=threading.Lock()
READY=set()
ID_TABLES={'users','libraries','media','tasks','notifications','activity','index_jobs'}
class Cursor:
    def __init__(self,cur,lastrowid=None):self.cur=cur;self.lastrowid=lastrowid
    def __iter__(self):return iter(self.cur)
    def fetchone(self):return self.cur.fetchone()
    def fetchall(self):return self.cur.fetchall()
class Connection:
    def __init__(self,dsn,schema):
        password=Path(os.environ['NAS_DATABASE_PASSWORD_FILE']).read_text().strip() if os.environ.get('NAS_DATABASE_PASSWORD_FILE') else None
        self.raw=psycopg.connect(dsn,password=password,row_factory=dict_row,autocommit=True)
        with LOCK:
            if dsn not in READY:
                pg=schema.replace('id INTEGER PRIMARY KEY','id BIGSERIAL PRIMARY KEY').replace(' REAL',' DOUBLE PRECISION')
                for statement in pg.split(';'):
                    if statement.strip():self.execute(statement)
                self.execute('CREATE EXTENSION IF NOT EXISTS pg_trgm')
                self.execute('CREATE INDEX IF NOT EXISTS media_title_trgm ON media USING gin(lower(title) gin_trgm_ops)')
                for sql in ('CREATE INDEX IF NOT EXISTS media_library_path ON media(library,path)', 'CREATE INDEX IF NOT EXISTS media_kind_id ON media(kind,id DESC)', 'CREATE INDEX IF NOT EXISTS grants_library_user ON grants(library,"user")', 'CREATE INDEX IF NOT EXISTS notifications_user_created ON notifications("user",created DESC)', 'CREATE INDEX IF NOT EXISTS sessions_expiry ON sessions(expires)'):
                    self.execute(sql)
                self.execute('CREATE INDEX IF NOT EXISTS media_library_id ON media(library,id DESC)')
                self.execute('CREATE INDEX IF NOT EXISTS activity_user_created ON activity("user",created DESC)')
                self.execute('CREATE INDEX IF NOT EXISTS activity_created ON activity(created DESC)')
                READY.add(dsn)
    def execute(self,sql,args=()):
        if sql=='BEGIN IMMEDIATE':
            self.raw.execute('BEGIN');self.raw.execute('LOCK TABLE settings,users,invites,libraries IN SHARE ROW EXCLUSIVE MODE');return Cursor(self.raw.cursor())
        ignore='INSERT OR IGNORE' in sql;replace='INSERT OR REPLACE' in sql
        sql=sql.replace('INSERT OR IGNORE','INSERT').replace('INSERT OR REPLACE','INSERT')
        parts=re.split(r"('(?:''|[^'])*'|\"(?:\"\"|[^\"])*\")",sql)
        for i in range(0,len(parts),2):parts[i]=re.sub(r'\buser\b','"user"',parts[i]).replace('?','%s')
        sql=''.join(parts)
        if ignore:sql+=' ON CONFLICT DO NOTHING'
        if replace:sql+=' ON CONFLICT (library) DO UPDATE SET kind=EXCLUDED.kind,path=EXCLUDED.path,min_age=EXCLUDED.min_age'
        match=re.match(r'INSERT INTO (\w+)',sql)
        returning=bool(match and match[1] in ID_TABLES and 'RETURNING' not in sql)
        if returning:sql+=' RETURNING id'
        cur=self.raw.execute(sql,args)
        if returning:
            row=cur.fetchone();return Cursor(cur,row['id'] if row else None)
        return Cursor(cur)
    def executemany(self,sql,rows):
        for row in rows:self.execute(sql,row)
    def commit(self):
        if self.raw.info.transaction_status!=psycopg.pq.TransactionStatus.IDLE:self.raw.commit()
    def rollback(self):
        if self.raw.info.transaction_status!=psycopg.pq.TransactionStatus.IDLE:self.raw.rollback()
    def close(self):self.raw.close()
    def __enter__(self):self.execute('BEGIN IMMEDIATE');return self
    def __exit__(self,kind,*args):self.rollback() if kind else self.commit()
