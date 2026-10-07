"""One-time, all-or-nothing SQLite to PostgreSQL migration; no secrets output."""
import os
import sqlite3
from pathlib import Path
from .core import SCHEMA
from .postgres import Connection
TABLES=('settings','users','invites','sessions','libraries','library_sources','grants','media','records','tasks','requesters','notifications')
def main():
    source=sqlite3.connect('file:'+str(Path(os.environ['NAS_DATA'])/'nas.sqlite')+'?mode=ro',uri=True);source.row_factory=sqlite3.Row
    target=Connection(os.environ['NAS_DATABASE_DSN'],SCHEMA)
    try:
        target.execute('BEGIN IMMEDIATE')
        if any(target.execute('SELECT 1 FROM '+t+' LIMIT 1').fetchone() for t in TABLES):raise ValueError('目标数据库非空，拒绝覆盖')
        counts={}
        existing={row[0] for row in source.execute("SELECT name FROM sqlite_master WHERE type='table'")}
        for table in TABLES:
            rows=source.execute('SELECT * FROM '+table).fetchall() if table in existing else []
            for row in rows:
                cols=list(row.keys());values=[row[c] for c in cols]
                if table in ('users','invites') and 'age' in cols:
                    pos=cols.index('age');values[pos]=0 if values[pos]<18 else 18
                target.execute('INSERT INTO '+table+'('+','.join(cols)+') VALUES('+','.join('?' for _ in cols)+')',values)
            counts[table]=len(rows)
            actual=target.execute('SELECT count(*) n FROM '+table).fetchone()['n']
            if actual!=len(rows):raise ValueError('迁移行数校验失败')
            for row in rows:
                cols=list(row.keys());expected=dict(row)
                if table in ('users','invites'):expected['age']=0 if expected['age']<18 else 18
                # Compare all columns including hashes and records without printing them.
                where=' AND '.join(c+' IS NOT DISTINCT FROM ?' for c in cols)
                if not target.execute('SELECT 1 FROM '+table+' WHERE '+where,list(expected.values())).fetchone():raise ValueError('逐行数据校验失败')
        for table in ('users','libraries','media','tasks','notifications'):
            target.execute("SELECT setval(pg_get_serial_sequence('"+table+"','id'),COALESCE(MAX(id),1),MAX(id) IS NOT NULL) FROM "+table)
        target.commit();print('[DONE] PostgreSQL migration and full-row verification passed:',counts,flush=True)
    except Exception:
        target.rollback();print('[STOP] Migration failed; original SQLite unchanged and target rolled back',flush=True);raise
    finally:source.close();target.close()
if __name__=='__main__':main()
