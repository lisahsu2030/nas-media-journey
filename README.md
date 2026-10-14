# NAS 影音之旅

独立家庭影音网站开发版本，私有项目，不依赖MoviePilot。

0.5.0 已接入管理员在线更新入口；当前 GitHub 镜像发布受账单/用量限制阻碍，自动下载新版尚未完成验收，详见[在线升级](docs/在线升级.md)。网站镜像由 GitHub Actions 发布到 GHCR；网站更新保留 PostgreSQL、应用数据与媒体文件。新安装只需完整源码、一份Compose YAML和首次网页设置，无需.env或NAS终端初始化。

## 飞牛安装

1. 下载私有仓库最新main源码，上传解压到飞牛独立项目目录，确保Dockerfile、requirements.txt、app/、static/、docker/与compose.yaml同级。
2. 在飞牛Docker Compose项目选择该源码目录，粘贴compose.yaml，修改端口绑定的NAS局域网IP、NAS_PUBLIC_ORIGIN实际网址、媒体只读路径，以及与NAS目录所有者一致的网站/数据库准备UID和GID。
3. 部署项目。Compose拉取网站成品镜像、构建项目数据库镜像，启动网站和项目专属PostgreSQL两个长期运行容器；数据库首次启动自动准备项目数据目录和内部连接凭据，网站始终非root运行。
4. 在可信局域网浏览器打开配置网址，输入并确认自己的管理员密码（至少12字），随后登录。没有默认密码，不把密码写YAML。

默认127.0.0.1仅允许NAS本机；局域网测试改为NAS的具体局域网IP。完整步骤、旧数据兼容和故障说明见[飞牛安装教程](docs/飞牛安装教程.md)。HMNAS-5288HV5镜像构建、PostgreSQL迁移及真实接口读写已经验收；不能只上传YAML，网站预构建镜像由 GitHub Actions 发布；数据库首次初始化仍使用项目内 Dockerfile。

## 已实现

媒体库创建/编辑/删除、受限服务器目录选择与有界递归索引，用户逐行展开编辑/删除/角色/儿童成年分组与库授权、管理员直接新增账户、PostgreSQL全业务持久化、索引与分页、首启网页管理员设置（原子唯一、确认密码、限速、已有用户/完成初始化后关闭）、邀请码单次注册、年龄权限、登录会话、媒体库授权、按权限搜索、现有本地音视频索引、鉴权Range播放、个人收藏续播、顺序音乐队列/单曲循环、重复申请合并、管理员审批、站内个人通知及数据库备份。

PT、qBittorrent、TMDB、CD2/115、微信、转码、字幕、多版本、持久歌单与自动归档尚未接入。批准请求停在“等待下载接口”。首版队列仅页面内存，浏览器格式不兼容时无自动转码。此版仅适合NAS内网小样本测试。

## 本地开发与维护（可选）

以下不设置NAS_DATABASE_DSN时使用SQLite测试后端；Docker生产入口必须设置PostgreSQL，不允许静默退回SQLite。PostgreSQL部署的备份恢复见安装教程，下面SQLite命令只适用于测试后端。

```sh
python3 -m app.server
python3 -m unittest discover -s tests -v
```

打开 http://127.0.0.1:8787 首次设置管理员；默认data目录可自动创建。命令行getpass初始化仍可选 `python3 -m app.manage init-admin --name admin`，不是安装必需步骤。

```sh
python3 -m app.manage backup --file backups/nas.sqlite
python3 -m app.manage verify-backup --file backups/nas.sqlite
```

恢复时停服务，将验证后的备份放入新的NAS_DATA目录，核对账户/授权/记录后切换。媒体内容另行备份。正式Compose采用项目内data/、postgres/data/及postgres/credentials/目录。原SQLite仅作为迁移备份；部署运行的业务数据均在PostgreSQL中，不可直接用SQLite备份覆盖PostgreSQL。

[完整需求与架构](docs/设计与需求.md) · [参考项目](docs/参考项目.md) · [验收记录](docs/验收记录.md)

首次设置采用局域网先到先设模式：仅在可信私有网络启动，立即建立管理员，完成前不能公网开放/接入公共反向代理。服务看到代理内网地址并不能识别外部访问者。外网仍需HTTPS、Secure cookie、生产安全审查与设备播放验收。凭据/运行数据/私人影音不提交。
