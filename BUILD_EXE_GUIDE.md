# 梦未增长工作台 Windows EXE 打包方案

本文档用于规划“Vue + Tauri + Python FastAPI + Playwright”的私有化桌面部署流程。当前仓库已经具备 Tauri v2 桌面壳，后端 sidecar 仍按本文方案在后续阶段接入。

## 0. 给朋友测试的防泄露原则

不要把整个项目目录复制给测试用户。能泄露源码的目录包括：

- `backend/app`
- `frontend/src`
- `src-tauri/src`
- `.venv`
- `node_modules`
- `.env`
- 测试数据库、日志和浏览器登录态目录

给朋友测试只允许交付两种产物：

1. **正式方式：Tauri 安装包**，例如 `src-tauri/target/release/bundle/...` 下的 `.msi` 或 `.exe`。
2. **临时方式：打包后的 release 目录**，只包含主程序、后端可执行文件、浏览器资源、FFmpeg、必要配置和空数据目录。

风险边界：

- PyInstaller / Tauri 不是绝对防逆向，只是避免源码裸露；真正防泄露还要靠授权码、设备绑定、接口鉴权、关键策略放服务器。
- 不要把真实客户账号 cookie、浏览器 profile、SQLite 数据库一起发给朋友。
- 不要把开发机的 `.env`、API Key、LLM Key、Amap Key 打进测试包。
- 朋友测试版必须使用单独授权码，绑定他的设备，随时可冻结。

服务器职责边界：

- 服务器负责授权码、设备绑定、版本升级、远程配置、远程诊断、测试授权冻结。
- 本地软件负责浏览器自动化、账号登录态、视频剪辑、POI 挂载和真实发布执行。
- 不要把本地发布执行迁到服务器，否则会引入平台登录态集中托管、风控放大和客户账号泄露风险。

当前仓库已增加朋友测试包脚本：

```powershell
powershell -ExecutionPolicy Bypass -File scripts\build-friend-test-package.ps1
```

脚本目标：

- 打出 `matrix-backend.exe`。
- 打出 Tauri 主程序。
- 生成 `dist-private/mengwei-friend-test.zip`。
- 包内不包含 `backend/app`、`frontend/src`、`.venv`、`node_modules`、`.env`、数据库和浏览器登录态。

风险：该脚本仍依赖本机 PyInstaller、Rust/Tauri 编译环境和 Windows Build Tools；它是朋友试跑包，不是正式安装器流水线。

## 1. 总体产物结构

建议最终安装目录结构如下：

```text
梦未增长工作台/
  梦未增长工作台.exe
  resources/
    matrix-backend.exe
    ffmpeg.exe
    playwright/
      chromium-xxxx/
  data/
    app.db
    browser_profiles/
    logs/
```

核心原则：

- Tauri 负责桌面窗口、安装包、系统权限和生命周期管理。
- Python 后端打成 `matrix-backend.exe`，作为 Tauri sidecar 随主程序启动。
- Playwright 浏览器目录与后端 exe 一起分发，避免客户首次运行时再下载 Chromium。
- SQLite、账号浏览器 profile、日志统一写到用户数据目录或安装目录下的 `data/`。

## 2. 使用 PyInstaller 打包 FastAPI 后端

在 `backend` 目录准备独立入口文件，例如 `backend/app/desktop_entry.py`：

```python
import os
import uvicorn


def main() -> None:
    host = os.getenv("HOST", "127.0.0.1")
    port = int(os.getenv("PORT", "8000"))
    uvicorn.run("app.main:app", host=host, port=port, log_level="info")


if __name__ == "__main__":
    main()
```

安装打包依赖：

```powershell
cd backend
.venv\Scripts\python.exe -m pip install pyinstaller
```

基础打包命令：

```powershell
cd backend
.venv\Scripts\python.exe -m PyInstaller `
  --name matrix-backend `
  --onefile `
  --console `
  --add-data ".env.example;." `
  --add-data "app;app" `
  app\desktop_entry.py
```

推荐后续改为 `.spec` 文件维护，因为 Playwright、FFmpeg、模型配置和静态资源都需要精细化加入。

## 3. Playwright Chromium 处理方案

这是整个后端打包最大的难点。不要依赖客户机器现场下载浏览器，优先选择“随包分发 Chromium”。

### 方案 A：随安装包分发浏览器目录

在开发机下载 Chromium：

```powershell
cd backend
.venv\Scripts\python.exe -m playwright install chromium
```

找到浏览器缓存目录，Windows 默认通常在：

```text
%USERPROFILE%\AppData\Local\ms-playwright
```

将 `ms-playwright` 下的 Chromium 目录复制到最终资源目录，例如：

```text
src-tauri/binaries/playwright/
```

后端启动时设置：

```powershell
$env:PLAYWRIGHT_BROWSERS_PATH="resources/playwright"
```

PyInstaller 或 Tauri sidecar 启动时也要设置这个环境变量，让 Playwright 使用随包浏览器。

优点：客户首次运行无需下载，体验稳定。

代价：安装包体积会明显增加。

### 方案 B：首次运行自动下载

首次启动后端时检测浏览器是否存在，不存在则执行：

```powershell
playwright install chromium
```

优点：安装包更小。

风险：客户网络环境、杀毒软件、代理和下载速度都可能导致失败，不建议作为默认商业交付方案。

### 推荐策略

商业部署优先使用方案 A。首次启动自动下载可以作为兜底，但不要把它作为唯一方案。

## 4. FFmpeg 打包

当前后端视频混淆依赖 FFmpeg。建议将 `ffmpeg.exe` 放入：

```text
src-tauri/binaries/ffmpeg.exe
```

后端 sidecar 启动时设置：

```powershell
$env:FFMPEG_BINARY="resources/ffmpeg.exe"
```

代码侧已支持通过环境变量解析 FFmpeg 路径。

## 5. Tauri 拉起 Python sidecar

Tauri v2 推荐将后端 exe 作为 sidecar 管理。后续需要做两处改造：

1. 在 `src-tauri/tauri.conf.json` 的 `bundle.externalBin` 中加入后端二进制。
2. 在 `src-tauri/src/main.rs` 的 `ensure_backend_started` 命令中真正启动 sidecar。
3. 在 `src-tauri/Cargo.toml` 中加入 `tauri-plugin-shell = "2"`，并在 Rust 入口注册 shell 插件。

配置示例：

```json
{
  "bundle": {
    "externalBin": ["../backend/dist/matrix-backend"]
  }
}
```

Rust 侧伪代码：

```rust
#[tauri::command]
async fn ensure_backend_started(app: tauri::AppHandle) -> Result<bool, String> {
    let sidecar = app
        .shell()
        .sidecar("matrix-backend")
        .map_err(|err| err.to_string())?;

    let (_rx, _child) = sidecar
        .env("HOST", "127.0.0.1")
        .env("PORT", "8000")
        .env("PLAYWRIGHT_BROWSERS_PATH", "resources/playwright")
        .env("FFMPEG_BINARY", "resources/ffmpeg.exe")
        .spawn()
        .map_err(|err| err.to_string())?;

    Ok(true)
}
```

关闭主程序时应保存 `CommandChild` 句柄，并在 `RunEvent::ExitRequested` 或窗口关闭事件里执行 `kill()`，避免后台残留进程。

## 6. 当前 Tauri 开发命令

首次运行前，本机必须安装 Tauri Windows 原生编译依赖：

```powershell
winget install Rustlang.Rustup
winget install Microsoft.VisualStudio.2022.BuildTools
```

安装 Visual Studio Build Tools 时需勾选：

- MSVC v143 C++ build tools
- Windows 10/11 SDK
- C++ CMake tools for Windows

前端目录已经增加脚本：

```powershell
cd frontend
npm run tauri dev
```

它会切到项目根目录并启动 Tauri。Tauri 配置会自动执行：

```powershell
npm --prefix ../frontend run dev
```

窗口默认加载：

```text
http://localhost:5173
```

生产构建时 Tauri 会执行：

```powershell
npm --prefix ../frontend run build
```

并加载：

```text
frontend/dist
```

## 7. 后续落地清单

1. 新建 `backend/app/desktop_entry.py`。
2. 编写 PyInstaller `.spec`，纳入 FastAPI、Playwright、FFmpeg、`.env.example`。
3. 将 Chromium 浏览器目录复制到 Tauri 资源目录。
4. 在 Tauri v2 中接入 shell sidecar 插件，并保存后端进程句柄。
5. 在关闭软件时 kill 后端进程。
6. 在启动阶段轮询 `http://127.0.0.1:8000/api/v1/health`，健康后再进入主界面。
7. 在客户机上测试：首次启动、扫码接管、视频混淆、发布队列、退出清理。

## 8. 临时发朋友测试的操作边界

如果 sidecar 还没完全打包，不建议发给外部朋友。最低可接受边界：

```powershell
cd frontend
npm run tauri:build
```

然后只发：

```text
src-tauri/target/release/bundle/
```

不要发：

```text
backend/
frontend/
src-tauri/
.env
.venv
node_modules
data
```

如果当前版本必须依赖源码目录启动后端，那就还不适合给朋友电脑测试，因为这等于把源码和业务逻辑直接交出去。

正式朋友测试包必须满足：

- 后端已打成 `matrix-backend.exe` 或等价 sidecar。
- Playwright Chromium 随包分发。
- FFmpeg 随包分发。
- 授权码绑定朋友电脑设备指纹。
- 测试包不包含你的账号登录态、客户数据、API Key。
- 软件内出现问题时能点击“一键修复系统引擎”。

