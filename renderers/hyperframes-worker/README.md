# HyperFrames 本地高级渲染 Worker

这个目录给桌面端客户本地运行的第 3 步【高级渲染（HyperFrames）】预留。

## 当前状态

- 已接入 **本地 Node worker 调度链**
- FastAPI 在第 3 步选择 `hyperframes` 时，会优先调用这里的 worker
- 如果本地未安装依赖，后端会自动回退到 FFmpeg 标准渲染，不会卡死工作流

## 本地安装

```bash
cd renderers/hyperframes-worker
npm install
```

要求：

- Node.js 22+
- 客户本地仍然保留 FFmpeg（当前成片主链和回退链都依赖 FFmpeg）

## 演进路线

当前 `scripts/render.mjs` 只是把 **本地 worker 调度链** 先接通，方便后面继续把：

- `add_text_card`
- `add_subtitle`
- `add_cta`
- `highlight_product`
- `add_price_hint`
- `add_location_badge`

这些时间线动作真正映射成 HyperFrames composition。

也就是说：

- **现在可选中 HyperFrames 模式**
- **当前 worker 还是第一版壳**
- **后续只需要继续升级 worker，不用再改桌面端主流程**
