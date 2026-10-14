"""Fetch verified runtime files from the project's GHCR image; no shell or secrets in logs."""
import base64,hashlib,io,json,os,re,tarfile,urllib.request
from pathlib import Path
REPOSITORY='lisahsu2030/nas-media-journey'
MAX_DOWNLOAD=80*1024*1024
MAX_EXPANDED=160*1024*1024

def version(value):
    if not isinstance(value,str) or not re.fullmatch(r'\d+\.\d+\.\d+',value):raise ValueError('版本号无效')
    return tuple(map(int,value.split('.')))

def allowed(path):
    return path=='VERSION.json' or bool(re.fullmatch(r'(app|static)/[A-Za-z0-9_./-]+',path)) and not any(x.startswith('.') for x in path.split('/')) and '__pycache__' not in path.split('/') and not path.endswith('.pyc')

def extract(data):
    result={};total=0
    with tarfile.open(fileobj=io.BytesIO(data),mode='r:*') as archive:
        for entry in archive:
            total+=entry.size
            if total>MAX_EXPANDED:raise ValueError('镜像展开内容过大')
            prefix='srv/nas/'
            name=entry.name.removeprefix('./').lstrip('/')
            if not name.startswith(prefix):continue
            rel=name[len(prefix):]
            if not allowed(rel):continue
            if entry.isdir():continue
            if not entry.isfile():raise ValueError('程序层不允许符号链接')
            result[rel]=archive.extractfile(entry).read()
    return result

class Registry:
    def __init__(self,auth_file=None):
        self.auth_file=auth_file or os.environ.get('NAS_REGISTRY_AUTH_FILE','/run/registry-auth/config.json')
        auth={}
        try:
            config=json.loads(Path(self.auth_file).read_text());encoded=config.get('auths',{}).get('ghcr.io',{}).get('auth')
            if encoded:auth={'Authorization':'Basic '+encoded}
        except FileNotFoundError:pass
        except Exception:raise ValueError('镜像只读认证文件无效') from None
        value=json.loads(self.get('https://ghcr.io/token?service=ghcr.io&scope=repository:'+REPOSITORY+':pull',auth))
        if not value.get('token'):raise ValueError('GitHub 镜像认证失败')
        self.headers={'Authorization':'Bearer '+value['token'],'Accept':'application/vnd.oci.image.manifest.v1+json, application/vnd.docker.distribution.manifest.v2+json, application/vnd.oci.image.index.v1+json, application/vnd.docker.distribution.manifest.list.v2+json'}
    def get(self,url,headers):
        try:
            with urllib.request.urlopen(urllib.request.Request(url,headers=headers),timeout=30) as response:
                data=response.read(MAX_DOWNLOAD+1)
                if len(data)>MAX_DOWNLOAD:raise ValueError('下载内容过大')
                return data
        except ValueError:raise
        except Exception:raise ValueError('GitHub 镜像下载失败，请检查网络和 NAS 的只读认证') from None
    def blob(self,digest):
        if not re.fullmatch(r'sha256:[a-f0-9]{64}',digest):raise ValueError('镜像校验信息无效')
        data=self.get('https://ghcr.io/v2/'+REPOSITORY+'/blobs/'+digest,self.headers)
        if 'sha256:'+hashlib.sha256(data).hexdigest()!=digest:raise ValueError('镜像文件校验失败')
        return data
    def release(self):
        raw=self.get('https://ghcr.io/v2/'+REPOSITORY+'/manifests/latest',self.headers)
        manifest=json.loads(raw)
        if 'manifests' in manifest:
            target=next((m for m in manifest['manifests'] if m.get('platform',{}).get('os')=='linux' and m['platform'].get('architecture')=='amd64'),None)
            if not target:raise ValueError('新版缺少 NAS amd64 架构')
            digest=target['digest']
            if not re.fullmatch(r'sha256:[a-f0-9]{64}',digest):raise ValueError('镜像清单无效')
            raw=self.get('https://ghcr.io/v2/'+REPOSITORY+'/manifests/'+digest,self.headers)
            if 'sha256:'+hashlib.sha256(raw).hexdigest()!=digest:raise ValueError('镜像清单校验失败')
            manifest=json.loads(raw)
        config=json.loads(self.blob(manifest['config']['digest']))
        labels=config.get('config',{}).get('Labels',{})
        v=labels.get('org.opencontainers.image.version');version(v)
        return {'version':v,'digest':'sha256:'+hashlib.sha256(raw).hexdigest(),'runtime':labels.get('io.nas-media.runtime'),'manifest':manifest,'config':config}
    def files(self,release):
        history=[h for h in release['config']['history'] if not h.get('empty_layer')]
        layers=release['manifest']['layers']
        if len(history)!=len(layers):raise ValueError('镜像层信息无效')
        result={}
        for h,layer in zip(history,layers):
            if not re.search(r'COPY (app|static|VERSION.json)',h.get('created_by','')):continue
            result.update(extract(self.blob(layer['digest'])))
        for p in ('VERSION.json','app/server.py','app/core.py','static/index.html','static/app.js'):
            if p not in result:raise ValueError('新版程序文件不完整')
        if json.loads(result['VERSION.json'])['version']!=release['version']:raise ValueError('程序与镜像版本不一致')
        return result
