"""Persistent, read-only local scan queue. No cloud scans or source-file writes."""
import json
import threading
import time
import os
from pathlib import Path
from datetime import datetime
from zoneinfo import ZoneInfo
from .core import Store
from .library import directory,VIDEO,AUDIO
WAKE=threading.Event()

def enqueue(db,user,root,b,library=None):
    db.require_admin(user)
    name=str(b.get('name','')).strip();kind=b.get('kind');age=int(b.get('min_age',99))
    if not name or len(name)>100 or kind not in ('movie','episode','track') or age not in (0,12,18,99):raise ValueError('库名称、类型或分级无效')
    target=directory(root,b.get('path',''));path=str(target.relative_to(Path(root).resolve()));path='' if path=='.' else path
    with os.scandir(target):pass
    with db.db:
        if library is None:library=db.db.execute('INSERT INTO libraries(name) VALUES(?)',(name,)).lastrowid
        else:
            if not db.query('SELECT id FROM libraries WHERE id=?',(library,)):raise ValueError('库不存在')
            if db.query("SELECT id FROM index_jobs WHERE library=? AND status IN ('queued','running','metadata_running')",(library,)):raise ValueError('该库正在索引，请等待完成')
            db.db.execute('UPDATE libraries SET name=? WHERE id=?',(name,library))
        db.db.execute('INSERT OR REPLACE INTO library_sources VALUES(?,?,?,?)',(library,kind,path,age))
        now=time.time();job=db.db.execute("INSERT INTO index_jobs(library,status,created,updated) VALUES(?,'queued',?,?)",(library,now,now)).lastrowid
    db.audit(user,'library_save',name);WAKE.set();return {'id':library,'job':job,'status':'queued'}

def execute_job(db,root,job):
    lid=job['library'];rows=db.query('SELECT * FROM library_sources WHERE library=?',(lid,))
    if not rows:raise ValueError('媒体库已删除')
    config=rows[0];target=directory(root,config['path']);found=added=0;batch=[]
    def flush():
        nonlocal added
        with db.db:
            if not db.query('SELECT id FROM libraries WHERE id=?',(lid,)):raise ValueError('媒体库已删除')
            if batch:
                existing={r['path'] for r in db.query('SELECT path FROM media WHERE library=? AND path IN ('+','.join('?' for _ in batch)+')',[lid]+[p for _,p in batch])}
                db.db.execute('UPDATE media SET kind=?,min_age=? WHERE library=? AND path IN ('+','.join('?' for _ in batch)+')',[config['kind'],config['min_age'],lid]+[p for _,p in batch])
                new=[(lid,config['kind'],title,path,config['min_age']) for title,path in batch if path not in existing]
                if new:db.db.execute('INSERT INTO media(library,kind,title,path,min_age) VALUES '+','.join('(?,?,?,?,?)' for _ in new),[x for row in new for x in row])
                added+=len(new)
            db.db.execute('UPDATE index_jobs SET found=?,added=?,updated=? WHERE id=?',(found,added,time.time(),job['id']))
        batch.clear()
    def fail(error):raise PermissionError('部分目录无法读取；已入库部分保留，可修复后重新扫描') from error
    for base,dirs,files in os.walk(target,followlinks=False,onerror=fail):
        dirs[:]=[d for d in dirs if not (Path(base)/d).is_symlink()]
        for name in files:
            p=Path(base)/name
            if p.is_symlink() or p.suffix.lower() not in (AUDIO if config['kind']=='track' else VIDEO):continue
            if not os.access(p,os.R_OK):fail(None)
            found+=1;batch.append((p.stem[:200],str(p.relative_to(Path(root).resolve()))))
            if len(batch)>=100:flush()
    flush();db.execute("UPDATE index_jobs SET status='done',updated=? WHERE id=?",(time.time(),job['id']))

def worker(data,root):
    db=Store(data/'nas.sqlite');db.execute("UPDATE index_jobs SET status='failed',error='服务重启，请重新刷新元数据' WHERE status='metadata_running'");db.execute("UPDATE index_jobs SET status='queued' WHERE status='running'");db.db.close()
    while True:
        db=Store(data/'nas.sqlite')
        try:
            schedule=db.setting('scan_schedule',{'enabled':False,'hour':3})
            clock=datetime.now(ZoneInfo('Asia/Shanghai'));day=clock.strftime('%Y-%m-%d')
            if schedule['enabled'] and clock.hour>=schedule['hour'] and db.setting('last_scan_day','')!=day:
                for source in db.query('SELECT library FROM library_sources'):
                    if not db.query("SELECT id FROM index_jobs WHERE library=? AND status IN ('queued','running','metadata_running')",(source['library'],)):
                        now=time.time();db.execute("INSERT INTO index_jobs(library,status,created,updated) VALUES(?,'queued',?,?)",(source['library'],now,now))
                db.put_setting('last_scan_day',day)
            rows=db.query("SELECT * FROM index_jobs WHERE status='queued' ORDER BY id LIMIT 1")
            if rows:
                job=rows[0];db.execute("UPDATE index_jobs SET status='running',updated=? WHERE id=?",(time.time(),job['id']))
                try:execute_job(db,root,job)
                except Exception as e:
                    msg=str(e)[:200] if isinstance(e,(ValueError,PermissionError)) else '索引失败，请检查目录和存储状态'
                    db.execute("UPDATE index_jobs SET status='failed',error=?,updated=? WHERE id=?",(msg,time.time(),job['id']))
                continue
        except Exception:pass
        finally:db.db.close()
        WAKE.wait(30);WAKE.clear()
