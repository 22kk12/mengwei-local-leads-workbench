# 正式版本地测试说明

## 目标

本文件只说明“本地可测试的正式版交付包”。它不是云端大规模交付方案。

## 版本边界

`test`
- 测试包使用。
- 可以启用本地测试后台。
- 可以使用测试激活码。
- 启动器设置 `MATRIX_BUILD_PROFILE=test`、`LICENSE_AUTH_MODE=local`。

`staging`
- 预发布验证使用。
- 用于正式服务器上线前联调。
- 不建议发给真实客户长期使用。

`prod`
- 正式客户端使用。
- 不内置测试激活码。
- 不启用本地授权后台。
- 启动器设置 `MATRIX_BUILD_PROFILE=prod`、`LICENSE_AUTH_MODE=remote`。

## 本地正式版验证流程

1. 先启动本地正式授权模拟服务：

```powershell
powershell -ExecutionPolicy Bypass -File scripts\start-local-formal-auth-server.ps1 -Port 8010 -OpenAdmin
```

2. 在后台 `http://127.0.0.1:8010/admin` 生成正式自测激活码。
   本地自测后台账号为 `admin / admin123`，只允许本机测试使用，生产环境必须替换。
3. 用 8010 作为授权服务器重新打正式客户端包：

```powershell
powershell -ExecutionPolicy Bypass -File scripts\build-formal-client-package.ps1 `
  -SkipBuild `
  -LicenseServerBaseUrl http://127.0.0.1:8010 `
  -PackageName mengwei-formal-local-test
```

4. 双击 `dist-private\mengwei-formal-local-test\Start-Mengwei.cmd`。
5. 启动软件后，登录页应显示：`正式版 · 正式环境 · 正式授权`。
6. 输入后台生成的激活码后，授权失败必须显示中文原因。
7. 授权成功后进入主界面。
8. 主界面顶部应继续显示当前版本类型、环境类型、授权状态。
9. 启动失败时，双击 `Open-Logs.cmd`，把 `logs` 文件夹发给技术人员。

## 本地端口分工

- `8010`：本地正式授权模拟服务，只用于生成/校验正式自测激活码。
- `8020`：正式客户端自己的本地服务，只用于客户电脑上的业务运行。
- 两个服务不能共用同一个端口，否则会出现端口占用或授权流程绕回自身。

## 风险边界

- 没有正式服务器时，可以用 8010 本地授权模拟服务验证正式授权流程，但它不等于线上授权服务器。
- 远程授权、强制升级、设备解绑、冻结/解冻，需要软件大脑服务端上线后完整验收。
- 当前不允许把测试激活码、测试后台、测试数据混进正式客户端包。
