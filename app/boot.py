"""Non-root startup checks. Named volumes inherit image directory ownership."""
import os
import tempfile
from pathlib import Path

def check_data(path):
    root=Path(path)
    if root.is_symlink():raise ValueError('数据目录不能是符号链接')
    root.mkdir(parents=True,exist_ok=True)
    if not root.is_dir():raise ValueError('数据目录无效')
    # Probe actual write access; never change ownership or existing data.
    with tempfile.TemporaryFile(dir=root) as probe:
        probe.write(b'check');probe.flush()
    db=root/'nas.sqlite'
    if db.exists() and (not db.is_file() or not os.access(db,os.R_OK|os.W_OK)):
        raise ValueError('已有数据库不可读写，保留原数据并修复挂载权限')

def main():
    try:
        if os.environ.get('NAS_REQUIRE_POSTGRES')=='1' and not os.environ.get('NAS_DATABASE_DSN'):
            raise ValueError('Docker部署必须配置PostgreSQL')
        if os.environ.get('NAS_REQUIRE_NONROOT')=='1' and os.geteuid()==0:
            raise ValueError('容器必须以普通用户运行')
        check_data(os.environ.get('NAS_DATA','data'))
    except (OSError,ValueError):
        print('[STOP] 数据目录不可读写或运行身份无效；未修改已有数据。请核对数据卷和UID10001权限',flush=True)
        raise SystemExit(1)
    if os.environ.get('NAS_DATABASE_DSN'):
        from .core import Store
        Store(Path(os.environ.get('NAS_DATA','data'))/'nas.sqlite').db.close()
    print('[DONE] 非破坏性数据目录与数据库检查通过',flush=True)
    from .server import main as serve
    serve()
if __name__=='__main__':main()
