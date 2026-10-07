"""Local management; passwords are read without echo and never placed in arguments."""
import argparse
import getpass
import os
import sqlite3
import sys
from pathlib import Path
from .core import Store

def main():
    p=argparse.ArgumentParser();p.add_argument('command',choices=['init-admin','backup','verify-backup']);p.add_argument('--name',default='admin');p.add_argument('--file');a=p.parse_args()
    data=Path(os.environ.get('NAS_DATA','data'));db=Store(data/'nas.sqlite')
    try:
        if a.command=='init-admin':
            if not sys.stdin.isatty() or not sys.stderr.isatty():
                raise ValueError('需要交互终端初始化；请使用docker compose run或docker compose exec -it，不要通过管道传密码')
            one=getpass.getpass('管理员密码（至少12字）：');two=getpass.getpass('再次输入：')
            if one!=two:raise ValueError('两次密码不同')
            db.admin(a.name,one);print('[DONE] 管理员已建立')
        elif a.command=='backup':
            if os.environ.get('NAS_DATABASE_DSN'):raise ValueError('PostgreSQL 使用数据库容器的 pg_dump 备份；原 SQLite 命令不能备份当前 PostgreSQL')
            if not a.file:raise ValueError('需指定备份目标 --file')
            path=Path(a.file)
            if path.exists():raise ValueError('目标已存在，避免覆盖')
            path.parent.mkdir(parents=True,exist_ok=True)
            fd=os.open(path,os.O_CREAT|os.O_EXCL|os.O_WRONLY,0o600);os.close(fd)
            target=sqlite3.connect(path);db.db.backup(target);target.close();print('[DONE] 数据库已备份；媒体文件需另行备份')
        else:
            if not a.file or not Path(a.file).is_file():raise ValueError('备份不存在')
            target=sqlite3.connect('file:'+str(Path(a.file).resolve())+'?mode=ro',uri=True)
            if target.execute('PRAGMA integrity_check').fetchone()[0]!='ok':raise ValueError('备份完整性失败')
            print('[DONE] 备份完整性通过；验证不修改当前数据');target.close()
    except Exception as e:print('[ERROR]',str(e));raise SystemExit(1)
    finally:db.db.close()
if __name__=='__main__':main()
