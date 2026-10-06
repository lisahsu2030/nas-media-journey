# NAS 影音之旅

独立家庭影音网站的首个开发版本，私有项目，不依赖 MoviePilot。

## 已实现

邀请码单次注册、管理员分配年龄权限、登录会话、媒体库授权、按权限搜索、现有本地音视频索引、鉴权Range播放、个人收藏与续播、顺序音乐队列/单曲循环、合并重复媒体申请、管理员审批、站内个人通知、数据库备份工具。

真实PT、qBittorrent、TMDB、CD2/115、微信机器人、转码、字幕、多版本、持久歌单与自动归档**尚未接入**。批准请求停在“等待下载接口”。无预置账号、密码或私人影音。

## 本地运行（Python 3.9+）

```sh
mkdir -p data media
python3 -m app.manage init-admin --name admin
python3 -m app.server
```

管理员密码在不回显提示输入，不放入参数。打开 http://127.0.0.1:8787 。管理员建立媒体库、邀请用户并授权，放入自有测试媒体到media目录，再填写相对路径与分级索引。未评级内容默认不显示；管理员负责确认评级，不把12岁以上视为成人。

网页音乐/视频共用账号。浏览器不兼容的格式会提示失败，首版没有自动转码。首版队列只在当前页面内存，尚非持久个人歌单。

## Docker Compose（待实际构建验收）

```sh
mkdir -p data media
# Linux/NAS上确保data可由容器UID10001写入，媒体挂载只读
sudo chown 10001:10001 data
cp .env.example .env
docker compose build
docker compose run --rm nas-media python -m app.manage init-admin --name admin
docker compose up -d
```

默认仅本机8787，不启动额外qbit/CD2。外网启用前设置正式HTTPS反向代理、NAS_PUBLIC_ORIGIN及NAS_SECURE_COOKIE=1，并完成生产安全及设备播放验收。当前是开发里程碑，尚未部署NAS。

## 验证与备份

```sh
python3 -m unittest discover -s tests -v
python3 -m app.manage backup --file backups/nas.sqlite
python3 -m app.manage verify-backup --file backups/nas.sqlite
```

恢复时停服务，将验证后的备份放到新的NAS_DATA目录，启动后核对账户/授权/记录再切换。测试实际还原至独立数据库并比较授权查询，备份不含媒体文件。

[飞牛安装教程](docs/飞牛安装教程.md) · [完整需求与架构](docs/设计与需求.md) · [参考项目与许可边界](docs/参考项目.md)

不提交密码、Cookie、令牌、私钥、运行数据库及私人影音。忽略规则不能替代提交前检查。
