# 正式授权服务器运行手册

## 目标

正式授权服务器只负责授权与版本控制，不承载 SEO、GEO、发布任务、AI 大脑业务。

## 服务器环境变量

```powershell
$env:ADMIN_WEB_ENABLED="true"
$env:ADMIN_WEB_USERNAME="admin"
$env:ADMIN_WEB_PASSWORD_HASH="<生产密码哈希>"
$env:ADMIN_WEB_PASSWORD_SALT="<生产盐>"
$env:ADMIN_WEB_SESSION_SECRET="<随机长密钥>"
$env:DATABASE_URL="sqlite:///./data/formal_auth_server.db"
$env:MATRIX_ENV_KEY="prod-auth"
$env:MATRIX_ENV_LABEL="Formal Auth Server"
$env:MATRIX_SERVER_ROLE="auth_server"
```

## 客户端环境变量

正式客户端包由 `scripts/build-formal-client-package.ps1` 写入启动器：

```powershell
$env:ADMIN_WEB_ENABLED="false"
$env:LICENSE_AUTH_MODE="remote"
$env:LICENSE_SERVER_BASE_URL="https://your-auth-server.example.com"
```

## 本地正式授权模拟

没有正式服务器时，本机先跑 8010 端口的授权模拟服务：

```powershell
powershell -ExecutionPolicy Bypass -File scripts\start-local-formal-auth-server.ps1 -Port 8010 -OpenAdmin
```

本地自测后台账号是 `admin / admin123`。它只用于本机正式流程验证，不能作为生产后台密码。

## 必测接口

```powershell
Invoke-WebRequest https://your-auth-server.example.com/api/v1/health
Invoke-WebRequest https://your-auth-server.example.com/api/v1/public/version-policy
Invoke-WebRequest https://your-auth-server.example.com/api/v1/public/runtime-policy
```

## 后台只保留的能力

- 当前客户端版本
- 强制升级策略
- 激活码生成/查看/冻结/解冻/作废/换码/备注
- 当前绑定设备/解绑设备/最近登录设备
- 异常登录提醒

## 正式发包命令

```powershell
powershell -ExecutionPolicy Bypass -File scripts\build-formal-client-package.ps1 `
  -LicenseServerBaseUrl "https://your-auth-server.example.com"
```

## 数据边界

- 激活码代表一个客户授权身份。
- 作废激活码只禁止继续登录，不物理删除客户业务数据。
- 客户业务数据当前仍保存在客户电脑本地 `data` 目录。
- 删除服务器激活码不会自动删除客户电脑上的本地业务数据。

## 风险边界

- 当前实现是正式授权薄切片，适合小范围 Beta。
- 还没有 HTTPS 反代、速率限制、自动备份、异地灾备时，不能大规模商用。
- AI 大脑、发布链路、SEO/GEO 质量控制仍需单独验收。
