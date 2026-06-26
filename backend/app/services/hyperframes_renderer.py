from __future__ import annotations

import asyncio
import json
import logging
import shutil
import subprocess
from dataclasses import dataclass
from datetime import datetime
from pathlib import Path

from app.schemas.video import VideoRenderPlan


logger = logging.getLogger(__name__)


class HyperFramesRendererError(RuntimeError):
    """Raised when the local HyperFrames worker cannot finish a render."""


@dataclass(slots=True)
class HyperFramesRenderResult:
    output_path: str
    renderer_used: str


class HyperFramesRenderer:
    """Local Node-based HyperFrames rendering shell for desktop deployments."""

    def __init__(
        self,
        *,
        node_binary: str = "node",
        worker_dir: str | Path,
        logs_dir: str | Path,
        logger_: logging.Logger | None = None,
    ) -> None:
        self.node_binary = node_binary
        self.worker_dir = Path(worker_dir).expanduser().resolve()
        self.logs_dir = Path(logs_dir).expanduser().resolve()
        self.logger = logger_ or logger

    @property
    def worker_script(self) -> Path:
        return self.worker_dir / "scripts" / "render.mjs"

    @property
    def package_json_path(self) -> Path:
        return self.worker_dir / "package.json"

    def is_ready(self) -> bool:
        return (
            shutil.which(self.node_binary) is not None
            and self.package_json_path.exists()
            and self.worker_script.exists()
            and (self.worker_dir / "node_modules").exists()
        )

    async def render_video(
        self,
        *,
        input_path: str,
        output_path: str,
        render_plan: VideoRenderPlan,
        normalize_portrait: bool,
        trim_head_max_seconds: float,
        trim_tail_max_seconds: float,
        burn_subtitles: bool,
    ) -> HyperFramesRenderResult:
        if not shutil.which(self.node_binary):
            raise HyperFramesRendererError(
                f"未找到 Node.js 可执行文件：{self.node_binary}。请在客户本地安装 Node.js 22+，或在 .env 中配置 NODE_BINARY。"
            )
        if not self.package_json_path.exists() or not self.worker_script.exists():
            raise HyperFramesRendererError(
                f"未找到 HyperFrames worker：{self.worker_dir}。请确认 renderers/hyperframes-worker 已随软件一起分发。"
            )
        if not (self.worker_dir / "node_modules").exists():
            raise HyperFramesRendererError(
                f"HyperFrames worker 尚未安装依赖：{self.worker_dir}。请在该目录执行 npm install。"
            )

        self.logs_dir.mkdir(parents=True, exist_ok=True)
        payload_path = self.logs_dir / f"hyperframes_payload_{datetime.now().strftime('%Y%m%d%H%M%S%f')}.json"
        payload = {
            "input_path": str(Path(input_path).expanduser().resolve()),
            "output_path": str(Path(output_path).expanduser().resolve()),
            "script_variant_id": render_plan.script_variant_id,
            "subtitle_text": render_plan.subtitle_text,
            "intro_text": render_plan.intro_text,
            "timeline_script": [item.model_dump() for item in render_plan.timeline_script],
            "normalize_portrait": normalize_portrait,
            "trim_head_max_seconds": trim_head_max_seconds,
            "trim_tail_max_seconds": trim_tail_max_seconds,
            "burn_subtitles": burn_subtitles,
        }
        payload_path.write_text(json.dumps(payload, ensure_ascii=False, indent=2), encoding="utf-8")

        command = [
            self.node_binary,
            str(self.worker_script),
            "--payload",
            str(payload_path),
        ]
        try:
            completed = await asyncio.to_thread(
                subprocess.run,
                command,
                cwd=str(self.worker_dir),
                check=True,
                capture_output=True,
                text=True,
                encoding="utf-8",
                errors="replace",
            )
        except subprocess.CalledProcessError as exc:
            stderr = (exc.stderr or exc.stdout or "").strip()
            raise HyperFramesRendererError(
                f"HyperFrames 本地渲染失败：{stderr or 'worker exited with non-zero code'}"
            ) from exc
        except FileNotFoundError as exc:
            raise HyperFramesRendererError(
                f"无法启动 HyperFrames worker，未找到 Node.js：{self.node_binary}"
            ) from exc

        try:
            result_payload = json.loads((completed.stdout or "").strip() or "{}")
        except json.JSONDecodeError as exc:
            raise HyperFramesRendererError(
                f"HyperFrames worker 返回了无法解析的结果：{(completed.stdout or '').strip()}"
            ) from exc

        resolved_output = str(Path(result_payload.get("output_path") or output_path).expanduser().resolve())
        if not Path(resolved_output).exists():
            raise HyperFramesRendererError(f"HyperFrames worker 未生成输出文件：{resolved_output}")

        return HyperFramesRenderResult(
            output_path=resolved_output,
            renderer_used=str(result_payload.get("renderer_used") or "hyperframes"),
        )
