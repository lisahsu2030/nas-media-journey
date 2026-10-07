# NAS 影音之旅

独立家庭影音网站开发版本，私有项目，不依赖MoviePilot。新安装只需完整源码、一份Compose YAML和首次网页设置，无需.env或NAS终端初始化。

## 飞牛安装

1. 下载私有仓库最新main源码，上传解压到飞牛独立项目目录，确保Dockerfile、app/、static/与compose.yaml同级。
2. 在飞牛Docker Compose项目选择该源码目录，粘贴compose.yaml，只修改端口绑定的NAS局域网IP、NAS_PUBLIC_ORIGIN实际网址及媒体只读路径。
3. 部署项目。Compose构建源码，一次性prepare-data服务准备专用命名数据卷，完成后才启动非root主服务。
4. 在可信局域网浏览器打开配置网址，输入并确认自己的管理员密码（至少12字），随后登录。没有默认密码，不把密码写YAML。

默认127.0.0.1仅允许NAS本机；局域网测试改为NAS的具体局域网IP。完整步骤、旧数据兼容和故障说明见[飞牛安装教程](docs/飞牛安装教程.md)。飞牛界面构建和Docker容器仍未真机验收；不能只上传YAML，尚无已发布的预构建镜像。

## 已实现

首启网页管理员设置（原子唯一、确认密码、限速、已有用户/完成初始化后关闭）、邀请码单次注册、年龄权限、登录会话、媒体库授权、按权限搜索、现有本地音视频索引、鉴权Range播放、个人收藏续播、顺序音乐队列/单曲循环、重复申请合并、管理员审批、站内个人通知及数据库备份。

PT、qBittorrent、TMDB、CD2/115、微信、转码、字幕、多版本、持久歌单与自动归档尚未接入。批准请求停在“等待下载接口”。首版队列仅页面内存，浏览器格式不兼容时无自动转码。此版仅适合NAS内网小样本测试。

## 本地开发与维护（可选）

```sh
python3 -m app.server
python3 -m unittest discover -s tests -v
```

打开 http://127.0.0.1:8787 首次设置管理员；默认data目录可自动创建。命令行getpass初始化仍可选 `python3 -m app.manage init-admin --name admin`，不是安装必需步骤。

```sh
python3 -m app.manage backup --file backups/nas.sqlite
python3 -m app.manage verify-backup --file backups/nas.sqlite
```

恢复时停服务，将验证后的备份放入新的NAS_DATA目录，核对账户/授权/记录后切换。媒体内容另行备份。命名卷与旧./data不是同一存储，不可未经迁移直接替换旧部署YAML。

[完整需求与架构](docs/设计与需求.md) · [参考项目](docs/参考项目.md) · [验收记录](docs/验收记录.md)

首次设置采用局域网先到先设模式：仅在可信私有网络启动，立即建立管理员，完成前不能公网开放/接入公共反向代理。服务看到代理内网地址并不能识别外部访问者。外网仍需HTTPS、Secure cookie、生产安全审查与设备播放验收。凭据/运行数据/私人影音不提交。
