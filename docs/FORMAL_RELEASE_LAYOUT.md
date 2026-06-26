# 正式交付目录说明

## 生成命令

```powershell
powershell -ExecutionPolicy Bypass -File scripts\build-formal-release-layout.ps1
```

如果已经构建过 `backend\dist\matrix-backend.exe`，可以跳过后端构建：

```powershell
powershell -ExecutionPolicy Bypass -File scripts\build-formal-release-layout.ps1 -SkipBackendBuild
```

## 生成位置

脚本会生成：

```text
dist-private/
  formal-release-YYYYMMDD-HHMMSS/
    software-brain-server/
    admin-console/
    desktop-client-builder/
    ops-runbook/
    ops-archives/
    manifest.json
    README_FORMAL_RELEASE.txt
  formal-release-YYYYMMDD-HHMMSS.zip
```

## 目录分类

`software-brain-server/`
这就是后面上传服务器的“软件大脑”。它负责授权、版本策略、后台管理 API、客户端远程授权连接，包含：

- `matrix-backend.exe`
- `Start-Software-Brain.cmd`
- `.env.example`
- `README_SOFTWARE_BRAIN.txt`
- `docs/`
- `data/`
- `logs/`
- `runtime/`
- `backups/`

正式版后续所有容易变化的配置、第三方 key、平台策略、功能开关、版本策略都应优先放在软件大脑服务器，不写死在客户电脑里。远程热修和客户本地续用边界看：[REMOTE_HOTFIX_AND_LOCAL_CONTINUITY.md](REMOTE_HOTFIX_AND_LOCAL_CONTINUITY.md)。

`admin-console/`
这是“后台管理”的边界和说明。后台管理实际运行在软件大脑里，这个目录只放管理说明、上线清单和运营边界，避免和客户软件页面混在一起。

`desktop-client-builder/`
这是“软件页面”的构建器，留在本地构建机，用于生成给客户电脑测试/安装的正式客户端包。等服务器有正式域名后运行：

```powershell
powershell -ExecutionPolicy Bypass -File desktop-client-builder\build-formal-client-package.ps1 `
  -LicenseServerBaseUrl "https://你的软件大脑域名"
```

没有服务器时，本地正式版自测先跑：

```powershell
powershell -ExecutionPolicy Bypass -File desktop-client-builder\start-local-formal-auth-server.ps1 -Port 8010 -OpenAdmin
```

然后用 `http://127.0.0.1:8010` 作为 `-LicenseServerBaseUrl` 打正式客户端测试包。这样授权后台和客户端本地服务不会抢 `8000` 端口。

正式客户端包默认使用 `8020` 作为本地服务端口，避免和常见开发服务或授权后台端口混用。

`ops-runbook/`
运维和上线文档。上线、故障、回滚、验收都先看这里。

`ops-archives/`
放正式客户端 zip、软件大脑备份、版本归档。

## 服务器上线最小步骤

1. 上传 `software-brain-server/` 到服务器。
2. 复制 `.env.example` 为 `.env`。
3. 修改 `.env` 里的后台密码 hash、salt、session secret、数据库路径。
4. 运行 `Start-Software-Brain.cmd`。
5. 本机检查：

```powershell
Invoke-WebRequest http://127.0.0.1:8000/api/v1/health
Invoke-WebRequest http://127.0.0.1:8000/api/v1/public/version-policy
Invoke-WebRequest http://127.0.0.1:8000/api/v1/public/runtime-policy
```

6. 配置 HTTPS、域名、反向代理。
7. 再用正式域名构建客户端包。

## 风险边界

- 这个目录只是“文件分类和上传准备完成”，不是生产验收完成。
- 没有服务器时无法验证公网、HTTPS、域名、远程授权真实链路。
- 后台不得裸奔暴露公网，必须先配置强密码、HTTPS、反向代理和访问限制。
- 正式客户端包不应该内置测试激活码或你的本地客户数据。

## 补充说明

- 正式版本地测试看：[FORMAL_CLIENT_LOCAL_TESTING.md](FORMAL_CLIENT_LOCAL_TESTING.md)。
- 授权状态机看：[FORMAL_AUTH_STATE_MACHINE.md](FORMAL_AUTH_STATE_MACHINE.md)。
- 远程热修与客户本地续用边界看：[REMOTE_HOTFIX_AND_LOCAL_CONTINUITY.md](REMOTE_HOTFIX_AND_LOCAL_CONTINUITY.md)。
