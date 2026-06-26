from __future__ import annotations

import json
import platform
import shlex
import subprocess
from dataclasses import dataclass
from datetime import datetime
from pathlib import Path


@dataclass(slots=True)
class VoiceRenderResult:
    audio_path: str | None = None
    mode: str = "original"
    applied: bool = False
    warnings: list[str] | None = None

    def warning_list(self) -> list[str]:
        return list(self.warnings or [])


class VoiceRenderService:
    """Generate optional narration audio before the final FFmpeg render.

    The desktop client stays small: built-in TTS preview uses Windows SAPI;
    real voice cloning is delegated to an optional sidecar CLI so OpenVoice,
    CosyVoice, or another engine can be swapped without changing the client.
    """

    SUPPORTED_MODES = {"original", "tts_preview", "voice_clone_sidecar"}

    def __init__(
        self,
        *,
        output_dir: str,
        sidecar_binary: str = "",
        timeout_seconds: float = 120.0,
        powershell_binary: str = "powershell",
    ) -> None:
        self.output_dir = Path(output_dir).expanduser().resolve()
        self.output_dir.mkdir(parents=True, exist_ok=True)
        self.sidecar_binary = sidecar_binary.strip().strip('"').strip("'")
        self.timeout_seconds = timeout_seconds
        self.powershell_binary = powershell_binary

    def render_voice_track(
        self,
        *,
        mode: str,
        text: str | None,
        reference_audio_path: str | None = None,
        provider: str | None = None,
    ) -> VoiceRenderResult:
        normalized_mode = mode if mode in self.SUPPORTED_MODES else "original"
        if normalized_mode == "original":
            return VoiceRenderResult(mode="original", applied=False, warnings=[])

        normalized_text = self._normalize_text(text)
        if not normalized_text:
            return VoiceRenderResult(
                mode=normalized_mode,
                applied=False,
                warnings=["音色处理缺少字幕/口播文本，已保留原声。"],
            )

        if normalized_mode == "tts_preview":
            return self._render_windows_tts(normalized_text)
        return self._render_sidecar_clone(
            normalized_text,
            reference_audio_path=reference_audio_path,
            provider=provider,
        )

    def _render_windows_tts(self, text: str) -> VoiceRenderResult:
        if platform.system().lower() != "windows":
            return VoiceRenderResult(
                mode="tts_preview",
                applied=False,
                warnings=["TTS 预览当前依赖 Windows SAPI，当前系统不可用，已保留原声。"],
            )

        output_file = self._build_output_path("tts_preview")
        script = (
            "Add-Type -AssemblyName System.Speech;"
            "$s = New-Object System.Speech.Synthesis.SpeechSynthesizer;"
            "$s.Rate = 0;"
            "$s.Volume = 100;"
            "$s.SetOutputToWaveFile($args[1]);"
            "$s.Speak($args[0]);"
            "$s.Dispose();"
        )
        command = [
            self.powershell_binary,
            "-NoProfile",
            "-ExecutionPolicy",
            "Bypass",
            "-Command",
            script,
            text,
            str(output_file),
        ]
        return self._run_audio_command(
            command,
            output_file=output_file,
            mode="tts_preview",
            fallback_warning="TTS 预览生成失败，已保留原声。",
        )

    def _render_sidecar_clone(
        self,
        text: str,
        *,
        reference_audio_path: str | None,
        provider: str | None,
    ) -> VoiceRenderResult:
        if not self.sidecar_binary:
            return VoiceRenderResult(
                mode="voice_clone_sidecar",
                applied=False,
                warnings=["未配置音色克隆 sidecar，已保留原声。"],
            )

        sidecar_command = self._resolve_sidecar_command()
        output_file = self._build_output_path("voice_clone")
        text_file = output_file.with_suffix(".txt")
        text_file.write_text(text, encoding="utf-8")

        command = [
            *sidecar_command,
            "--text-file",
            str(text_file),
            "--output",
            str(output_file),
        ]
        if reference_audio_path:
            command.extend(["--reference-audio", str(Path(reference_audio_path).expanduser())])
        if provider:
            command.extend(["--provider", provider])

        return self._run_audio_command(
            command,
            output_file=output_file,
            mode="voice_clone_sidecar",
            fallback_warning="音色克隆 sidecar 生成失败，已保留原声。",
        )

    def _run_audio_command(
        self,
        command: list[str],
        *,
        output_file: Path,
        mode: str,
        fallback_warning: str,
    ) -> VoiceRenderResult:
        try:
            completed = subprocess.run(
                command,
                check=False,
                capture_output=True,
                text=True,
                encoding="utf-8",
                errors="replace",
                timeout=self.timeout_seconds,
            )
        except (FileNotFoundError, subprocess.TimeoutExpired) as exc:
            return VoiceRenderResult(mode=mode, applied=False, warnings=[f"{fallback_warning}（{exc}）"])

        if completed.returncode != 0 or not output_file.exists() or output_file.stat().st_size <= 0:
            detail = (completed.stderr or completed.stdout or "unknown error").strip()
            return VoiceRenderResult(mode=mode, applied=False, warnings=[f"{fallback_warning}（{detail}）"])

        return VoiceRenderResult(audio_path=str(output_file), mode=mode, applied=True, warnings=[])

    def _build_output_path(self, prefix: str) -> Path:
        timestamp = datetime.now().strftime("%Y%m%d%H%M%S%f")
        return self.output_dir / f"{prefix}_{timestamp}.wav"

    def _resolve_sidecar_command(self) -> list[str]:
        sidecar = Path(self.sidecar_binary).expanduser()
        if sidecar.exists():
            return [str(sidecar.resolve())]
        try:
            return shlex.split(self.sidecar_binary, posix=platform.system().lower() != "windows")
        except ValueError:
            return [self.sidecar_binary]

    @staticmethod
    def _normalize_text(text: str | None) -> str:
        return " ".join(str(text or "").replace("\\n", " ").split()).strip()

    @staticmethod
    def build_sidecar_manifest() -> str:
        return json.dumps(
            {
                "protocol": "mengwei-voice-sidecar-v1",
                "required_args": ["--text-file", "--output"],
                "optional_args": ["--reference-audio", "--provider"],
                "output_format": "wav",
            },
            ensure_ascii=False,
        )
