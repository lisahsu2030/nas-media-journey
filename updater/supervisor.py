"""Single-container bootstrap and online update monitor; website runs unprivileged."""
import hashlib,json,os,shutil,signal,subprocess,sys,time,urllib.request
from pathlib import Path
from .registry import Registry,version
from .worker import atomic_json,activate,apply
PROGRAM=Path(os.environ.get('NAS_PROGRAM','/program'));UPDATES=Path(os.environ.get('NAS_UPDATES','/updates'));DATA=Path(os.environ.get('NAS_DATA','/srv/nas/data'))
TEMPLATE=Path('/srv/nas');UID=int(os.environ.get('NAS_APP_UID','10001'));GID=int(os.environ.get('NAS_APP_GID','10001'))
class Adapter:
    child=None
    def start(self):
        if self.child and self.child.poll() is None:raise ValueError('网站已运行')
        self.child=subprocess.Popen([sys.executable,'-m','app.boot'],cwd=PROGRAM/'current',env=os.environ,user=UID,group=GID,extra_groups=[])
    def stop(self):
        if self.child and self.child.poll() is None:
            self.child.terminate()
            try:self.child.wait(timeout=15)
            except subprocess.TimeoutExpired:self.child.kill();self.child.wait()
        self.child=None
    def health(self,v):
        for _ in range(40):
            try:
                with urllib.request.urlopen('http://127.0.0.1:'+os.environ.get('NAS_PORT','8787')+'/api/health',timeout=2) as r:
                    if json.load(r)['version']==v and self.child.poll() is None:return
            except Exception:pass
            time.sleep(1)
        raise ValueError('新版健康检查未通过')
    def syntax(self,root):
        for p in (root/'app').rglob('*.py'):compile(p.read_bytes(),str(p),'exec')
    def pg(self,command,file):
        env=os.environ.copy();env['PGPASSWORD']=Path(env['NAS_DATABASE_PASSWORD_FILE']).read_text().strip()
        args=[command,'--dbname',env['NAS_DATABASE_DSN']]
        args+=['--clean','--if-exists','--no-owner','--no-privileges','--file',str(file)] if command=='pg_dump' else ['--set','ON_ERROR_STOP=1','--single-transaction','--file',str(file)]
        r=subprocess.run(args,env=env,stdout=subprocess.DEVNULL,stderr=subprocess.PIPE,timeout=300)
        if r.returncode:raise ValueError('数据库备份或恢复失败，保留维护状态')
    def backup(self,backup):
        self.pg('pg_dump',backup/'database.sql')
        if not (backup/'database.sql').stat().st_size:raise ValueError('数据库备份为空')
        (backup/'database.sql').chmod(0o600)
        shutil.copytree(DATA,backup/'data',symlinks=True)
    def restore(self,backup):
        self.pg('psql',backup/'database.sql')
        for p in DATA.iterdir():
            if p.is_dir() and not p.is_symlink():shutil.rmtree(p)
            else:p.unlink()
        shutil.copytree(backup/'data',DATA,dirs_exist_ok=True,symlinks=True)
        for p in [DATA]+list(DATA.rglob('*')):
            if not p.is_symlink():os.chown(p,UID,GID)

def main():
    PROGRAM.mkdir(parents=True,exist_ok=True);PROGRAM.chmod(0o755)
    UPDATES.mkdir(parents=True,exist_ok=True);os.chown(UPDATES,UID,GID);UPDATES.chmod(0o755)
    DATA.mkdir(parents=True,exist_ok=True);os.chown(DATA,UID,GID)
    if not (PROGRAM/'current').exists():
        v=json.loads((TEMPLATE/'VERSION.json').read_text())['version'];target=PROGRAM/'releases'/v;target.mkdir(parents=True,exist_ok=True)
        for name in ('app','static'):shutil.copytree(TEMPLATE/name,target/name,dirs_exist_ok=True)
        shutil.copy2(TEMPLATE/'VERSION.json',target/'VERSION.json');activate(PROGRAM,target)
    adapter=Adapter();stopping=False
    def stop(*_):
        nonlocal stopping
        stopping=True;adapter.stop()
    signal.signal(signal.SIGTERM,stop);signal.signal(signal.SIGINT,stop)
    # A container restart cannot silently lose an interrupted update request.
    if (UPDATES/'processing.json').exists():
        atomic_json(UPDATES/'status.json',{'phase':'interrupted','progress':0,'message':'上次更新被中断，请重新检查；已保留程序与备份'})
        (UPDATES/'processing.json').unlink()
    if (UPDATES/'transaction.json').exists():
        journal=json.loads((UPDATES/'transaction.json').read_text())
        previous=Path(journal['previous']).resolve();backup=Path(journal['backup']).resolve()
        if PROGRAM.resolve() not in previous.parents or (UPDATES/'backups').resolve() not in backup.parents:raise ValueError('恢复记录路径无效')
        activate(PROGRAM,previous)
        if journal['backed']:adapter.restore(backup)
        adapter.start();adapter.health(journal['from'])
        (UPDATES/'maintenance').unlink(missing_ok=True);(UPDATES/'transaction.json').unlink()
        atomic_json(UPDATES/'status.json',{'phase':'rolled-back','progress':100,'message':'中断更新已恢复原版本'})
    else:
        (UPDATES/'maintenance').unlink(missing_ok=True);adapter.start()
    while not stopping:
        request=UPDATES/'request.json';processing=UPDATES/'processing.json'
        if request.exists():
            os.replace(request,processing)
            try:
                task=json.loads(processing.read_text());current=json.loads((PROGRAM/'current'/'VERSION.json').read_text())['version']
                atomic_json(UPDATES/'status.json',{'phase':'checking','progress':10,'message':'正在检查 GitHub 最新镜像'})
                registry=Registry();release=registry.release()
                runtime=Path('/opt/nas-updater/runtime').read_text().strip()
                available=version(release['version'])>version(current);compatible=release['runtime']==runtime
                online={'current':current,'version':release['version'],'digest':release['digest'],'available':available,'compatible':compatible,'checked':time.time()}
                atomic_json(UPDATES/'online.json',online)
                if task['action']=='install':
                    if not available or task.get('version')!=release['version'] or task.get('digest')!=release['digest']:raise ValueError('版本已变化，请重新检查更新')
                    if not compatible:raise ValueError('依赖或启动器已变化，请更新容器镜像')
                    atomic_json(UPDATES/'status.json',{'phase':'downloading','progress':25,'message':'正在下载并校验程序更新'})
                    files=registry.files(release);apply(PROGRAM,UPDATES,files,release,adapter)
                else:atomic_json(UPDATES/'status.json',{'phase':'checked','progress':100,'message':'发现新版本' if available else '当前已是最新版本'})
            except Exception as e:
                atomic_json(UPDATES/'status.json',{'phase':'failed','progress':0,'message':str(e) if isinstance(e,ValueError) else '更新失败，已保留程序与备份'})
            finally:processing.unlink(missing_ok=True)
        if adapter.child is None or adapter.child.poll() is not None:
            if not stopping:adapter.start()
        time.sleep(1)
if __name__=='__main__':main()
