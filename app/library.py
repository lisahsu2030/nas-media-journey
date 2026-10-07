"""Read-only, bounded directory browsing and transactional library indexing."""
import os
import time
import heapq
from pathlib import Path
VIDEO={'.mp4','.m4v','.webm','.mkv','.avi','.mov','.ts'}
AUDIO={'.mp3','.m4a','.flac','.ogg','.wav','.aac','.opus'}

def directory(root, value):
    root=Path(root).resolve()
    target=(root/str(value)).resolve()
    if target!=root and root not in target.parents:raise ValueError('目录超出媒体挂载范围')
    if not target.is_dir():raise ValueError('目录不存在')
    return target

def browse(root,value='',after='',q='',limit=100):
    root=Path(root).resolve()
    target=directory(root,value);limit=min(200,max(1,int(limit)))
    with os.scandir(target) as entries:
        rows=heapq.nsmallest(limit+1,({'name':e.name,'path':str(Path(e.path).relative_to(root))} for e in entries if not e.is_symlink() and e.is_dir(follow_symlinks=False) and e.name>after and q.casefold() in e.name.casefold()),key=lambda r:r['name'])
    more=len(rows)>limit;rows=rows[:limit]
    rel=str(target.relative_to(root))
    return {'path':'' if rel=='.' else rel,'parent':None if target==root else '' if target.parent==root else str(target.parent.relative_to(root)), 'directories':rows,'next':rows[-1]['name'] if more else None}

def scan(root,value,kind):
    root=Path(root).resolve()
    root=Path(root).resolve()
    target=directory(root,value);start=time.monotonic();found=[];visited=0
    def failed(error):raise ValueError('部分目录无读取权限；未保存，请选择可读取的媒体目录') from error
    for base,dirs,files in os.walk(target,followlinks=False,onerror=failed):
        dirs[:]=sorted(d for d in dirs if not (Path(base)/d).is_symlink())
        for name in files:
            visited+=1
            if visited>20000 or time.monotonic()-start>8:raise ValueError('目录过大，请分库或选择更小的子目录（本次未保存）')
            p=Path(base)/name
            if p.is_symlink() or p.suffix.lower() not in (AUDIO if kind=='track' else VIDEO):continue
            if not p.is_file() or not os.access(p,os.R_OK):raise ValueError('媒体文件无读取权限；本次未保存')
            found.append((p.stem[:200],str(p.relative_to(root))))
            if len(found)>5000:raise ValueError('单次索引最多5000个媒体，请分库选择子目录')
        if time.monotonic()-start>8:raise ValueError('扫描超时，本次未保存，请缩小目录范围')
    return found

def save_library(db,user,root,b,library=None):
    db.require_admin(user)
    root=Path(root).resolve()
    name=str(b.get('name','')).strip();kind=b.get('kind');age=int(b.get('min_age',99));members=b.get('users',[])
    if not name or len(name)>100 or kind not in ('movie','episode','track') or age not in (0,12,18,99):raise ValueError('库名称、类型或分级无效')
    if not isinstance(members,list):raise ValueError('权限格式无效')
    path=str(directory(root,b.get('path','')).relative_to(root));path='' if path=='.' else path
    files=scan(root,path,kind)
    try:
        db.db.execute('BEGIN IMMEDIATE')
        if library is None:library=db.db.execute('INSERT INTO libraries(name) VALUES(?)',(name,)).lastrowid
        elif not db.query('SELECT id FROM libraries WHERE id=?',(library,)):raise ValueError('库不存在')
        else:db.db.execute('UPDATE libraries SET name=? WHERE id=?',(name,library))
        db.db.execute('INSERT OR REPLACE INTO library_sources(library,kind,path,min_age) VALUES(?,?,?,?)',(library,kind,path,age))
        added=0
        for title,media_path in files:
            if db.query('SELECT id FROM media WHERE library=? AND path=?',(library,media_path)):
                db.db.execute('UPDATE media SET kind=? WHERE library=? AND path=?',(kind,library,media_path));continue
            db.db.execute('INSERT INTO media(library,kind,title,path,min_age) VALUES(?,?,?,?,?)',(library,kind,title,media_path,age));added+=1
        db.db.commit()
        return {'id':library,'indexed':added,'found':len(files),'retained':len(files)-added}
    except Exception:
        db.db.rollback();raise
