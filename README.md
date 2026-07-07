# Mengwei Local Leads Workbench

梦未同城增长系统是一个半开发状态的本地桌面增长工作台原型，曾用于探索同城内容矩阵、自动剪辑、自动发布、爆款关键词、账号运营和 AI 脚本生成等方向。

这个仓库开源出来主要供大家 clone 下来研究代码结构、产品思路和自动化链路。它不是完整商业软件，也不是可直接投入生产的 SaaS。

## 当前状态

- 半开发软件：功能链路不完整，部分页面、接口、脚本仍处于实验或试跑阶段。
- API 已过期：仓库内涉及的第三方平台 API、自动化入口、页面选择器、授权方式和账号状态判断都可能已经失效。
- 不保证可运行：本地环境、浏览器 profile、FFmpeg、Playwright、LLM 配置、平台登录态等都会影响实际运行。
- 不包含私有运行数据：公开仓库不应包含本地账号数据、浏览器缓存、数据库、日志、构建产物和私有发布包。
- 仅供研究：请遵守目标平台规则、法律法规和账号安全要求，不要用于垃圾发布、违规骚扰、规避风控或未经授权的自动化操作。

## 研究方向

这个项目里可以看到一些早期设计和实现尝试：

- 抖音/视频号等内容平台的发布工作流原型
- 自动剪辑、视频变体、素材处理和 FFmpeg/HyperFrames 链路
- 爆款关键词、同城关键词、POI 和 GEO 内容策略
- AI 生成短视频脚本、标题、话题和本地商家内容素材
- 账号矩阵、账号授权、账号状态检查和养号思路原型
- 任务调度、发布任务、线索监控和复盘沉淀
- Tauri 桌面壳 + Vue 前端 + FastAPI 后端的本地工作台结构

## 技术栈

- Backend: FastAPI, SQLAlchemy, SQLite
- Frontend: Vue 3, Vite, Element Plus, Tailwind CSS
- Desktop shell: Tauri 2
- Automation: Playwright browser profiles
- AI: OpenAI-compatible LLM API
- Video processing: FFmpeg / HyperFrames

## 目录结构

- `backend/`: Python 后端、API、服务层、数据库模型、测试和脚本
- `frontend/`: Vue 3 前端工作台
- `src-tauri/`: Tauri 桌面端壳
- `renderers/`: 视频渲染/处理相关实验模块
- `scripts/`: 打包、检查和辅助脚本
- `docs/`: 设计文档、运行手册和历史计划
- `third_party/`: 第三方或参考模块，使用前请自行核对许可证

## 本地启动

后端：

```powershell
cd backend
py -3 -m venv .venv
.\.venv\Scripts\Activate.ps1
pip install -e .[dev]
uvicorn app.main:app --reload
```

前端：

```powershell
cd frontend
npm install
npm run dev
```

Tauri 开发模式：

```powershell
.\run-tauri-dev.cmd
```

## 公开仓库说明

为了避免泄露账号和本地环境信息，以下内容默认不会上传：

- `data/`
- `dist-private/`
- `.runtime/`
- `.logs/`
- `backend/.env`
- `frontend/.env.local`
- `backend/build/`
- `backend/dist*/`
- `frontend/dist/`
- `node_modules/`
- `.venv/`
- `src-tauri/target/`
- 本地数据库、日志、浏览器 profile、构建 exe/pkg/pyz 文件

## 免责声明

本项目代码按现状公开，没有可用性、稳定性、合规性或平台兼容性保证。仓库中的自动化发布、自动剪辑、爆款关键词、养号、账号矩阵、GEO/POI 等模块均为历史实验和研究素材。

使用者需要自行评估第三方平台规则、接口状态、账号风险、数据安全和法律合规责任。不要把本仓库当作绕过平台限制或违规营销骚扰工具。

## License

MIT License. See [LICENSE](LICENSE).

