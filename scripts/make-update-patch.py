"""Build an exact-source-version verification patch (runtime files only)."""
import argparse,hashlib,json,zipfile
from pathlib import Path
p=argparse.ArgumentParser();p.add_argument('source');p.add_argument('output');a=p.parse_args()
release=json.loads(Path('VERSION.json').read_text());files={}
for root in ('app','static'):
 for f in Path(root).rglob('*'):
  if f.is_file() and '__pycache__' not in f.parts and f.suffix!='.pyc':files[f.as_posix()]=f.read_bytes()
files['VERSION.json']=Path('VERSION.json').read_bytes()
manifest={'requires_bootstrap':a.source.startswith('0.4.'),'from':a.source,'to':release['version'],'files':{p:hashlib.sha256(v).hexdigest() for p,v in files.items()}}
with zipfile.ZipFile(a.output,'x',zipfile.ZIP_DEFLATED) as z:
 for p,data in files.items():z.writestr(p,data)
 z.writestr('manifest.json',json.dumps(manifest,ensure_ascii=False))
print('[DONE] 精确版本补丁已生成')
