"""Admin-only request channel; credentials and program writes belong to supervisor."""
import json,os,time
from pathlib import Path
from .presentation import VERSION

def root():return Path(os.environ['NAS_UPDATES']) if os.environ.get('NAS_UPDATES') else None

def read(path,default):
    try:return json.loads(path.read_text())
    except FileNotFoundError:return default

def status():
    p=root()
    release=read(Path(__file__).resolve().parent.parent/'VERSION.json',{'changes':[]})
    return {'enabled':p is not None,'version':VERSION,'changes':release.get('changes',[]),'online':read(p/'online.json',{}) if p else {},'status':read(p/'status.json',{'phase':'idle','progress':0,'message':'等待检查更新'}) if p else {},'busy':bool(p and ((p/'request.json').exists() or (p/'processing.json').exists()))}

def request(body):
    p=root()
    if not p:raise ValueError('在线更新未配置，请先安装支持更新的容器镜像')
    if body.get('action') not in ('check','install'):raise ValueError('更新操作无效')
    if (p/'processing.json').exists() or (p/'maintenance').exists():raise ValueError('已有更新正在处理')
    online=read(p/'online.json',{})
    task={'action':body['action']}
    if task['action']=='install':
        if not online.get('available') or not online.get('compatible') or body.get('version')!=online.get('version') or time.time()-online.get('checked',0)>3600:raise ValueError('请先重新检查可安装的新版本')
        task.update(version=online['version'],digest=online['digest'])
    p.mkdir(parents=True,exist_ok=True)
    try:
        with (p/'request.lock').open('x'):
            acquired=True
            if (p/'request.json').exists() or (p/'processing.json').exists():raise ValueError('已有更新请求正在处理')
            temp=p/'request.tmp';temp.write_text(json.dumps(task));os.replace(temp,p/'request.json')
    except FileExistsError:raise ValueError('已有更新请求正在处理') from None
    finally:
        # Only the process that acquired the lock may remove it.
        if locals().get('acquired'):(p/'request.lock').unlink(missing_ok=True)
    return {'ok':True}
