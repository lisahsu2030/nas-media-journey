"""Immutable program generations, validated activation and recovery."""
import json,os,shutil,subprocess,time
from pathlib import Path
from .registry import allowed,version

def atomic_json(path,data):
    temp=path.with_suffix('.tmp');temp.write_text(json.dumps(data,ensure_ascii=False));os.replace(temp,path)

def activate(program,target):
    link=program/'next';link.unlink(missing_ok=True);link.symlink_to(target);os.replace(link,program/'current')

def apply(program,updates,files,release,adapter):
    current=(program/'current').resolve();old=json.loads((current/'VERSION.json').read_text())
    target=json.loads(files.get('VERSION.json',b'{}'))
    if version(release['version'])<=version(old['version']) or target.get('version')!=release['version']:raise ValueError('补丁版本与当前版本不匹配')
    if target.get('updater')!=old.get('updater'):raise ValueError('启动器已变化，需要更新容器镜像')
    if not files or any(not allowed(p) for p in files):raise ValueError('补丁包含不允许的文件')
    generation=program/'releases'/release['version']
    if generation.exists():generation=program/'releases'/(release['version']+'-'+str(time.time_ns()))
    generation.mkdir(parents=True)
    try:
        for p,data in files.items():
            dest=generation/p;dest.parent.mkdir(parents=True,exist_ok=True);dest.write_bytes(data);dest.chmod(0o644)
        for folder in [generation]+[p for p in generation.rglob('*') if p.is_dir()]:folder.chmod(0o755)
        adapter.syntax(generation)
    except Exception:
        shutil.rmtree(generation);raise
    backup=updates/'backups'/str(time.time_ns());backup.mkdir(parents=True)
    status=lambda phase,progress,message:atomic_json(updates/'status.json',{'phase':phase,'progress':progress,'message':message,'from':old['version'],'to':release['version'],'backup':backup.name,'updated':time.time()})
    journal={'previous':str(current),'backup':str(backup),'from':old['version'],'backed':False}
    atomic_json(updates/'transaction.json',journal)
    (updates/'maintenance').write_text('1');stopped=False;backed=False;switched=False
    try:
        status('backing-up',45,'正在备份数据库与应用数据');adapter.stop();stopped=True
        adapter.backup(backup);backed=True
        journal['backed']=True;atomic_json(updates/'transaction.json',journal)
        status('installing',70,'正在切换程序并启动网站');activate(program,generation);switched=True
        adapter.start();adapter.health(release['version'])
        status('complete',100,'更新成功');(updates/'transaction.json').unlink(missing_ok=True);(updates/'maintenance').unlink(missing_ok=True)
    except Exception:
        status('rolling-back',85,'新版启动失败，正在恢复原版本')
        if stopped:
            adapter.stop()
            if switched:activate(program,current)
            if backed:adapter.restore(backup)
            adapter.start()
            try:adapter.health(old['version'])
            except Exception:
                status('recovery-required',0,'回退启动失败，保留备份与维护状态');raise
        (updates/'maintenance').unlink(missing_ok=True)
        status('rolled-back',100,'更新失败，已恢复原版本');(updates/'transaction.json').unlink(missing_ok=True)

def recover(program,updates,adapter):
    journal_path=updates/'transaction.json'
    if not journal_path.exists():return False
    journal=json.loads(journal_path.read_text())
    previous=Path(journal['previous']).resolve();backup=Path(journal['backup']).resolve()
    if program.resolve() not in previous.parents or (updates/'backups').resolve() not in backup.parents:raise ValueError('恢复记录路径无效')
    activate(program,previous)
    if journal['backed']:adapter.restore(backup)
    adapter.start();adapter.health(journal['from'])
    (updates/'maintenance').unlink(missing_ok=True);journal_path.unlink()
    atomic_json(updates/'status.json',{'phase':'rolled-back','progress':100,'message':'中断更新已恢复原版本'})
    return True
