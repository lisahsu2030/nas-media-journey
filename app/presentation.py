"""User-facing configuration, ordered libraries and bounded local metadata."""
import os, shutil, json, base64, time
from pathlib import Path
from xml.etree import ElementTree as ET
VERSION='0.4.1'
def config(db,data):
    return db.setting('presentation',{'name':'NAS 影音之旅','language':'zh','announcement':'','announcement_enabled':False,'metadata_path':str(Path(data).resolve()/'metadata'),'cache_path':str(Path(data).resolve()/'cache')})
def save_config(db,user,data,b):
    db.require_admin(user);old=config(db,data);new=dict(old,**b)
    if not isinstance(new['name'],str) or not 1<=len(new['name'].strip())<=100:raise ValueError('服务器名称需1–100字')
    if new['language'] not in ('zh','en'):raise ValueError('语言无效')
    if not isinstance(new['announcement'],str) or len(new['announcement'])>2000:raise ValueError('公告最多2000字')
    root=Path(data).resolve();paths=[]
    for key in ('metadata_path','cache_path'):
        p=Path(new[key]).resolve()
        if root not in p.parents or p.parts[len(root.parts)] not in ('metadata','cache','storage'):raise ValueError('请选择应用数据目录下metadata、cache或storage中的位置')
        p.mkdir(parents=True,exist_ok=True)
        test=p/('.write-check-'+str(time.time_ns()));test.write_bytes(b'');test.unlink();paths.append(p)
    if paths[0]==paths[1] or paths[0] in paths[1].parents or paths[1] in paths[0].parents:raise ValueError('元数据和缓存位置不能重叠')
    source=Path(old['metadata_path']).resolve()
    if source!=paths[0] and source.is_dir():
        for f in source.rglob('*'):
            if f.is_symlink():raise ValueError('元数据目录含符号链接，未切换位置')
        for f in source.rglob('*'):
            target=paths[0]/f.relative_to(source)
            if f.is_file() and target.exists() and f.read_bytes()!=target.read_bytes():raise ValueError('目标位置有不同内容的同名文件，未切换位置')
        shutil.copytree(source,paths[0],dirs_exist_ok=True)
    new['name']=new['name'].strip();new['announcement_enabled']=bool(new['announcement_enabled'])
    new['metadata_path']=str(paths[0]);new['cache_path']=str(paths[1]);db.put_setting('presentation',new);db.audit(user,'settings','修改服务器展示和存储设置');return new

def ordered(db,user=None):
    rows=db.libraries(user) if user else db.query('SELECT l.*,s.kind,s.path,s.min_age FROM libraries l LEFT JOIN library_sources s ON s.library=l.id')
    order=db.setting('library_order',[]);rank={lid:i for i,lid in enumerate(order)}
    return sorted(rows,key=lambda r:(rank.get(r['id'],len(rank)),r['id']))
def reorder(db,user,ids):
    db.require_admin(user);valid={r['id'] for r in db.query('SELECT id FROM libraries')}
    if not isinstance(ids,list) or any(type(i)!=int for i in ids) or len(ids)!=len(valid) or set(ids)!=valid:raise ValueError('媒体库顺序已变化，请刷新重试')
    db.put_setting('library_order',ids);db.audit(user,'settings','调整媒体库顺序')

def read_metadata(root,row):
    root=Path(root).resolve();p=(root/row['path']).resolve()
    if root not in p.parents:return {}
    candidates=[p.with_suffix('.nfo'),p.parent/'movie.nfo',p.parent/'tvshow.nfo']
    for n in candidates:
        if n.is_symlink() or not n.is_file() or n.stat().st_size>1024*1024:continue
        raw=n.read_bytes()
        if b'<!DOCTYPE' in raw.upper() or b'<!ENTITY' in raw.upper():continue
        try:
            t=ET.fromstring(raw);v=lambda tag:(t.findtext(tag) or '').strip()[:500]
            year=int(v('year')) if v('year').isdigit() else None
            rating=float(v('rating')) if v('rating') else None
            if rating is not None and not 0<=rating<=10:rating=None
            width=v('.//video/width');height=v('.//video/height');resolution='4k' if width.isdigit() and int(width)>=3840 else '1080P' if height.isdigit() and int(height)>=1080 else '其他' if width else ''
            return {'rating':rating,'year':year,'genre':'|'.join((x.text or '').strip() for x in t.findall('genre')),'country':'|'.join((x.text or '').strip() for x in t.findall('country')),'resolution':resolution,'dynamic_range':v('.//video/hdrtype'),'audio_spec':v('.//audio/codec'),'actors':'|'.join((x.findtext('name') or '').strip() for x in t.findall('actor')),'matched':'nfo'}
        except (ET.ParseError,ValueError):continue
    return {}

def refresh_metadata(db,user,root,data,lid):
    db.require_admin(user)
    if not db.query('SELECT id FROM libraries WHERE id=?',(lid,)):raise ValueError('媒体库不存在')
    if db.query("SELECT id FROM index_jobs WHERE library=? AND status IN ('queued','running','metadata_running')",(lid,)):raise ValueError('该库正在处理，请等待完成')
    job=db.execute("INSERT INTO index_jobs(library,status,created,updated) VALUES(?,'metadata_running',?,?)",(lid,time.time(),time.time()))
    # Work occurs outside HTTP request; each worker owns its database connection.
    import threading
    from .core import Store
    def work():
        store=Store(Path(data)/'nas.sqlite');offset=0;count=0
        try:
            store.execute("UPDATE index_jobs SET status='metadata_running' WHERE id=?",(job,))
            while True:
                rows=store.query('SELECT id,path FROM media WHERE library=? AND id>? ORDER BY id LIMIT 100',(lid,offset))
                if not rows:break
                with store.db:
                    if not store.query('SELECT id FROM libraries WHERE id=?',(lid,)) or not store.query('SELECT id FROM index_jobs WHERE id=?',(job,)):return
                    for row in rows:
                        values=read_metadata(root,row)
                        store.db.execute('DELETE FROM media_metadata WHERE media=?',(row['id'],))
                        if values:store.db.execute('INSERT INTO media_metadata(media,rating,year,genre,country,resolution,dynamic_range,audio_spec,actors,matched) VALUES(?,?,?,?,?,?,?,?,?,?)',(row['id'],*[values[k] for k in ('rating','year','genre','country','resolution','dynamic_range','audio_spec','actors','matched')]))
                        count+=1;offset=row['id']
                    store.db.execute('UPDATE index_jobs SET found=?,updated=? WHERE id=?',(count,time.time(),job))
            store.execute("UPDATE index_jobs SET status='done',updated=? WHERE id=?",(time.time(),job))
        except Exception:store.execute("UPDATE index_jobs SET status='failed',error='本地元数据读取失败',updated=? WHERE id=?",(time.time(),job))
        finally:store.db.close()
    threading.Thread(target=work,daemon=True).start();db.audit(user,'scan','刷新本地NFO元数据');return {'job':job}
def save_cover(db,user,data,lid,encoded):
    db.require_admin(user)
    if not db.query('SELECT id FROM libraries WHERE id=?',(lid,)):raise ValueError('库不存在')
    raw=base64.b64decode(encoded,validate=True)
    if not 0<len(raw)<=1024*1024:raise ValueError('封面需小于1MiB')
    if raw.startswith(b'\xff\xd8\xff'):ext='jpg'
    elif raw.startswith(b'\x89PNG\r\n\x1a\n'):ext='png'
    elif raw.startswith(b'RIFF') and raw[8:12]==b'WEBP':ext='webp'
    else:raise ValueError('仅支持JPEG、PNG、WebP图片')
    p=Path(config(db,data)['metadata_path'])/'covers';p.mkdir(parents=True,exist_ok=True);name=str(lid)+'.'+ext
    (p/name).write_bytes(raw);db.put_setting('library_cover:'+str(lid),name)
