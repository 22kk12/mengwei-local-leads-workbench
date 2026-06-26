# Sidecar Placeholder

Tauri `externalBin` 已预留为 `backend/bin/matrix-backend`。

后续需要将 FastAPI 后端打包为桌面 sidecar 时，把可执行文件放到这里：

- Windows: `matrix-backend.exe`
- macOS / Linux: `matrix-backend`

建议这个 sidecar 负责：

1. 启动 `uvicorn app.main:app --host 127.0.0.1 --port 8000`
2. 继承环境变量 `SCHEDULER_AUTOSTART=true`
3. 继承环境变量 `MONITOR_AUTOSTART=true`
4. 将日志写入项目 `data/logs/`
