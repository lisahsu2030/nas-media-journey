"""One-shot volume-root preparation. Never recurse or touch media files."""
import os
from pathlib import Path

def main():
    root=Path('/srv/nas/data')
    if root.is_symlink() or not root.is_dir():raise SystemExit('[STOP] 数据卷根目录无效')
    os.chown(root,10001,10001)
    os.chmod(root,0o700)
    print('[DONE] 数据卷目录准备完成；未修改已有文件及媒体')
if __name__=='__main__':main()
