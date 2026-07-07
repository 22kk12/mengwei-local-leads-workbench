from __future__ import annotations

import hashlib
from datetime import timedelta
from pathlib import Path

from app.api.v1.routes import fission as fission_route_module
from app.api.v1.routes import business as business_route_module
from app.api.v1.routes import video as video_route_module
from app.models import LocalPOIAsset, LocalTask, utc_now


def test_fission_generate_endpoint_returns_unique_items(client) -> None:
    response = client.post(
        "/api/fission/generate",
        json={
            "scene": ["Nanjing Jianye", "Nanjing Jianye", ""],
            "subject": ["wedding planning"],
            "suffix": ["how to choose"],
            "advantage": ["real cases"],
            "call_to_action": ["send a private message"],
            "max_limit": 10,
        },
    )

    assert response.status_code == 200
    payload = response.json()
    assert payload["count"] == 2
    assert payload["items"] == [
        "Nanjing Jianye wedding planning how to choose real cases send a private message",
        "wedding planning how to choose real cases send a private message",
    ]


def test_fission_assist_endpoint_returns_mock_matrix(client) -> None:
    response = client.post("/api/fission/assist", json={"keyword": "wedding planning"})

    assert response.status_code == 200
    payload = response.json()
    assert payload["keyword"] == "wedding planning"
    assert len(payload["scene"]) >= 5
    assert len(payload["subject"]) >= 5
    assert len(payload["suffix"]) >= 5
    assert len(payload["advantage"]) >= 5
    assert len(payload["call_to_action"]) >= 5


def test_fission_subtitle_script_endpoint_returns_generated_lines(client, monkeypatch) -> None:
    async def fake_generate_subtitle_script(*, keyword: str, matrix: dict[str, list[str]]) -> list[str]:
        assert keyword == "本地城市装修"
        assert matrix["subject"] == ["本地城市装修公司怎么选"]
        return [
            "本地城市装修怎么选，先看这一条。",
            "先看材料和工地，再谈报价差异。",
            "评论区留词，我把避坑清单发你。",
        ]

    monkeypatch.setattr(fission_route_module.llm_service, "generate_subtitle_script", fake_generate_subtitle_script)

    response = client.post(
        "/api/fission/subtitle-script",
        json={
            "keyword": "本地城市装修",
            "scene": ["刚收房最怕报价踩坑"],
            "subject": ["本地城市装修公司怎么选"],
            "suffix": ["价格差在哪"],
            "advantage": ["材料源头直供"],
            "call_to_action": ["评论区留词领清单"],
        },
    )

    assert response.status_code == 200
    payload = response.json()
    assert payload["keyword"] == "本地城市装修"
    assert payload["script_lines"] == [
        "本地城市装修怎么选，先看这一条。",
        "先看材料和工地，再谈报价差异。",
        "评论区留词，我把避坑清单发你。",
    ]
    assert payload["subtitle_text"] == "本地城市装修怎么选，先看这一条。\n先看材料和工地，再谈报价差异。\n评论区留词，我把避坑清单发你。"


def test_fission_director_script_endpoint_returns_structured_script(client, monkeypatch) -> None:
    async def fake_generate_director_script(
        *,
        keyword: str,
        matrix: dict[str, list[str]],
        city: str = "",
        zone_tag: str = "",
        video_duration_hint: int = 12,
    ) -> dict[str, object]:
        assert keyword == "本地城市装修"
        assert city == "本地城市"
        assert zone_tag == "铜山区"
        assert video_duration_hint == 15
        assert matrix["subject"] == ["本地城市装修公司怎么选"]
        return {
            "keyword": keyword,
            "city": city,
            "zone_tag": zone_tag,
            "post_text": "同城装修先看工地，再看材料，评论区留词领清单。",
            "seo_tags": ["本地城市同城", "铜山区", "本地城市装修公司怎么选"],
            "timeline_script": [
                {"start_sec": 0, "end_sec": 2, "action": "add_text_card", "content": "刚拿房先别急着装"},
                {"start_sec": 2, "end_sec": 8, "action": "add_subtitle", "content": "本地城市装修公司怎么选，先看工地和材料"},
                {"start_sec": 8, "end_sec": 15, "action": "add_cta", "content": "评论区留词，我把避坑清单发你"},
            ],
        }

    monkeypatch.setattr(fission_route_module.llm_service, "generate_director_script", fake_generate_director_script)

    response = client.post(
        "/api/fission/director-script",
        json={
            "keyword": "本地城市装修",
            "city": "本地城市",
            "zone_tag": "铜山区",
            "video_duration_hint": 15,
            "scene": ["刚拿房最怕报价踩坑"],
            "subject": ["本地城市装修公司怎么选"],
            "suffix": ["价格差在哪"],
            "advantage": ["实体店能现场看样"],
            "call_to_action": ["评论区留词领清单"],
        },
    )

    assert response.status_code == 200
    payload = response.json()
    assert payload["post_text"] == "同城装修先看工地，再看材料，评论区留词领清单。"
    assert payload["seo_tags"] == ["本地城市同城", "铜山区", "本地城市装修公司怎么选"]
    assert payload["timeline_script"][0]["action"] == "add_text_card"
    assert payload["timeline_script"][2]["action"] == "add_cta"


def test_video_obfuscate_endpoint_returns_output_path_and_md5(client, workspace_tmp_path, monkeypatch) -> None:
    input_file = workspace_tmp_path / "input.mp4"
    input_file.write_bytes(b"fake-video-input")

    async def fake_process_video(
        input_path: str,
        output_path: str,
        *,
        burn_subtitles: bool = False,
        subtitle_text: str | None = None,
        auto_edit_enabled: bool = False,
        normalize_portrait: bool = True,
        edit_style: str | None = None,
        trim_head_max_seconds: float = 0.8,
        trim_tail_max_seconds: float = 0.8,
        intro_text: str | None = None,
        timeline_script: list[dict[str, object]] | None = None,
    ) -> str:
        assert burn_subtitles is False
        assert subtitle_text is None
        assert auto_edit_enabled is False
        assert timeline_script == []
        Path(output_path).write_bytes(b"fake-obfuscated-video")
        return output_path

    monkeypatch.setattr(video_route_module.video_obfuscator, "process_video", fake_process_video)

    response = client.post("/api/video/obfuscate", json={"input_path": str(input_file)})

    assert response.status_code == 200
    payload = response.json()
    output_file = Path(payload["output_path"])
    assert output_file.exists()
    assert payload["input_path"] == str(input_file.resolve())
    assert payload["count"] == 1
    assert payload["items"][0]["output_path"] == str(output_file.resolve())
    assert payload["obfuscated_video_md5"] == hashlib.md5(b"fake-obfuscated-video").hexdigest()
    assert payload["items"][0]["file_name"] == output_file.name
    assert payload["items"][0]["file_size"] == len(b"fake-obfuscated-video")
    assert payload["items"][0]["preview_url"] == f"/api/v1/video/files/{output_file.name}"

    preview_response = client.get(payload["items"][0]["preview_url"])
    assert preview_response.status_code == 200
    assert preview_response.content == b"fake-obfuscated-video"


def test_video_obfuscate_endpoint_supports_batch_variants(client, workspace_tmp_path, monkeypatch) -> None:
    input_a = workspace_tmp_path / "input-a.mp4"
    input_b = workspace_tmp_path / "input-b.mp4"
    input_a.write_bytes(b"video-a")
    input_b.write_bytes(b"video-b")

    async def fake_process_batch(
        input_paths: list[str],
        *,
        total_variants: int,
        output_dir: str,
        burn_subtitles: bool = False,
        subtitle_text: str | None = None,
        auto_edit_enabled: bool = False,
        normalize_portrait: bool = True,
        edit_style: str | None = None,
        trim_head_max_seconds: float = 0.8,
        trim_tail_max_seconds: float = 0.8,
        intro_text: str | None = None,
        timeline_script: list[dict[str, object]] | None = None,
    ) -> list[str]:
        assert input_paths == [str(input_a.resolve()), str(input_b.resolve())]
        assert total_variants == 4
        assert timeline_script == []
        results: list[str] = []
        for index in range(total_variants):
            output_file = Path(output_dir) / f"variant-{index + 1}.mp4"
            output_file.write_bytes(f"variant-{index + 1}".encode("utf-8"))
            results.append(str(output_file))
        return results

    monkeypatch.setattr(video_route_module.video_obfuscator, "process_batch", fake_process_batch)

    response = client.post("/api/video/obfuscate", json={"video_paths": [str(input_a), str(input_b)], "total_variants": 4})

    assert response.status_code == 200
    payload = response.json()
    assert payload["count"] == 4
    assert len(payload["items"]) == 4
    assert len(payload["output_paths"]) == 4
    assert payload["items"][0]["input_path"] == str(input_a.resolve())
    assert payload["items"][1]["input_path"] == str(input_b.resolve())


def test_video_preview_rejects_unknown_file(client) -> None:
    response = client.get("/api/v1/video/files/not-exists.mp4")

    assert response.status_code == 404


def test_video_music_upload_local_stores_music(client) -> None:
    response = client.post(
        "/api/v1/video/music/upload-local",
        content=b"fake-music",
        headers={"X-File-Name": "bgm.mp3", "Content-Type": "audio/mpeg"},
    )

    assert response.status_code == 200
    payload = response.json()
    stored_file = Path(payload["stored_path"])
    assert payload["original_filename"] == "bgm.mp3"
    assert stored_file.exists()
    assert stored_file.read_bytes() == b"fake-music"


def test_video_music_upload_rejects_unsupported_type(client) -> None:
    response = client.post(
        "/api/v1/video/music/upload-local",
        content=b"fake-music",
        headers={"X-File-Name": "bgm.txt", "Content-Type": "text/plain"},
    )

    assert response.status_code == 400


def test_video_smart_cut_preview_returns_plan(client, workspace_tmp_path, monkeypatch) -> None:
    input_file = workspace_tmp_path / "rough-cut-input.mp4"
    input_file.write_bytes(b"rough-cut-input")

    def fake_preview_cut_plan(
        input_path: str,
        *,
        silence_threshold_db: int = -35,
        min_silence_seconds: float = 0.45,
        pad_seconds: float = 0.12,
        target_aspect: str = "portrait_fit",
        subtitle_style: str = "clean",
        voice_mode: str = "original",
        music_paths: list[str] | None = None,
    ):
        assert input_path == str(input_file)
        assert silence_threshold_db == -32
        assert target_aspect == "portrait_crop"
        assert subtitle_style == "bold"
        assert voice_mode == "voice_clone_sidecar"
        assert music_paths == ["C:/music/bgm.mp3"]
        return {
            "input_path": str(input_file.resolve()),
            "duration_seconds": 12.5,
            "source_width": 1920,
            "source_height": 1080,
            "estimated_output_seconds": 10.2,
            "segments": [{"start_sec": 0.0, "end_sec": 10.2, "keep": True, "reason": "full_video"}],
            "aspect_recommendation": target_aspect,
            "subtitle_recommendation": subtitle_style,
            "voice_mode": voice_mode,
            "music_candidates": music_paths,
            "warnings": ["音色克隆当前只走 sidecar/provider 预览，不内置到正式客户端主包。"],
        }

    monkeypatch.setattr(video_route_module.smart_video_editor, "preview_cut_plan", fake_preview_cut_plan)

    response = client.post(
        "/api/v1/video/smart-cut/preview",
        json={
            "input_path": str(input_file),
            "silence_threshold_db": -32,
            "target_aspect": "portrait_crop",
            "subtitle_style": "bold",
            "voice_mode": "voice_clone_sidecar",
            "music_paths": ["C:/music/bgm.mp3"],
        },
    )

    assert response.status_code == 200
    payload = response.json()
    assert payload["estimated_output_seconds"] == 10.2
    assert payload["segments"][0]["reason"] == "full_video"
    assert payload["voice_mode"] == "voice_clone_sidecar"


def test_video_obfuscate_endpoint_passes_smart_cut_segments(client, workspace_tmp_path, monkeypatch) -> None:
    input_file = workspace_tmp_path / "smart-cut-render-input.mp4"
    input_file.write_bytes(b"smart-cut-render-input")

    async def fake_process_video(
        input_path: str,
        output_path: str,
        *,
        burn_subtitles: bool = False,
        subtitle_text: str | None = None,
        auto_edit_enabled: bool = False,
        normalize_portrait: bool = True,
        edit_style: str | None = None,
        trim_head_max_seconds: float = 0.8,
        trim_tail_max_seconds: float = 0.8,
        intro_text: str | None = None,
        timeline_script: list[dict[str, object]] | None = None,
        smart_cut_segments: list[dict[str, object]] | None = None,
    ) -> str:
        assert smart_cut_segments is not None
        assert len(smart_cut_segments) == 2
        assert smart_cut_segments[0].start_sec == 0.0
        assert smart_cut_segments[1].end_sec == 6.0
        Path(output_path).write_bytes(b"smart-cut-render-output")
        return output_path

    monkeypatch.setattr(video_route_module.video_obfuscator, "process_video", fake_process_video)

    response = client.post(
        "/api/video/obfuscate",
        json={
            "input_path": str(input_file),
            "smart_cut_segments": [
                {"start_sec": 0.0, "end_sec": 2.1, "keep": True, "reason": "speech"},
                {"start_sec": 3.0, "end_sec": 6.0, "keep": True, "reason": "speech"},
            ],
        },
    )

    assert response.status_code == 200
    assert response.json()["count"] == 1


def test_video_obfuscate_endpoint_passes_voice_audio_to_renderer(client, workspace_tmp_path, monkeypatch) -> None:
    input_file = workspace_tmp_path / "voice-render-input.mp4"
    input_file.write_bytes(b"voice-render-input")
    voice_file = workspace_tmp_path / "voice.wav"
    voice_file.write_bytes(b"voice")

    def fake_render_voice_track(**kwargs):
        assert kwargs["mode"] == "voice_clone_sidecar"
        assert kwargs["text"] == "本地口播文案"
        return video_route_module.voice_render_service.__class__.__mro__[0]

    class VoiceResult:
        mode = "voice_clone_sidecar"
        audio_path = str(voice_file)
        applied = True

        def warning_list(self):
            return []

    async def fake_process_video(
        input_path: str,
        output_path: str,
        *,
        narration_audio_path: str | None = None,
        **kwargs,
    ) -> str:
        assert narration_audio_path == str(voice_file)
        Path(output_path).write_bytes(b"voice-render-output")
        return output_path

    monkeypatch.setattr(
        video_route_module.voice_render_service,
        "render_voice_track",
        lambda **kwargs: VoiceResult(),
    )
    monkeypatch.setattr(video_route_module.video_obfuscator, "process_video", fake_process_video)

    response = client.post(
        "/api/video/obfuscate",
        json={
            "input_path": str(input_file),
            "voice_mode": "voice_clone_sidecar",
            "voice_text": "本地口播文案",
        },
    )

    assert response.status_code == 200
    payload = response.json()
    assert payload["items"][0]["voice_applied"] is True
    assert payload["items"][0]["voice_audio_path"] == str(voice_file)


def test_video_obfuscate_endpoint_reports_voice_fallback(client, workspace_tmp_path, monkeypatch) -> None:
    input_file = workspace_tmp_path / "voice-fallback-input.mp4"
    input_file.write_bytes(b"voice-fallback-input")

    class VoiceResult:
        mode = "voice_clone_sidecar"
        audio_path = None
        applied = False

        def warning_list(self):
            return ["未配置音色克隆 sidecar，已保留原声。"]

    async def fake_process_video(input_path: str, output_path: str, **kwargs) -> str:
        assert "narration_audio_path" not in kwargs
        Path(output_path).write_bytes(b"voice-fallback-output")
        return output_path

    monkeypatch.setattr(video_route_module.voice_render_service, "render_voice_track", lambda **kwargs: VoiceResult())
    monkeypatch.setattr(video_route_module.video_obfuscator, "process_video", fake_process_video)

    response = client.post(
        "/api/video/obfuscate",
        json={
            "input_path": str(input_file),
            "voice_mode": "voice_clone_sidecar",
            "voice_text": "本地口播文案",
        },
    )

    assert response.status_code == 200
    item = response.json()["items"][0]
    assert item["voice_applied"] is False
    assert item["warnings"] == ["未配置音色克隆 sidecar，已保留原声。"]


def test_video_obfuscate_endpoint_passes_music_selection_mode(client, workspace_tmp_path, monkeypatch) -> None:
    input_file = workspace_tmp_path / "music-selection-input.mp4"
    input_file.write_bytes(b"music-selection-input")
    music_a = workspace_tmp_path / "a.mp3"
    music_b = workspace_tmp_path / "b.mp3"
    music_a.write_bytes(b"a")
    music_b.write_bytes(b"b")

    async def fake_process_video(
        input_path: str,
        output_path: str,
        *,
        burn_subtitles: bool = False,
        subtitle_text: str | None = None,
        auto_edit_enabled: bool = False,
        normalize_portrait: bool = True,
        edit_style: str | None = None,
        trim_head_max_seconds: float = 0.8,
        trim_tail_max_seconds: float = 0.8,
        intro_text: str | None = None,
        timeline_script: list[dict[str, object]] | None = None,
        music_paths: list[str] | None = None,
        music_selection_mode: str = "random",
    ) -> str:
        assert music_paths == [str(music_a), str(music_b)]
        assert music_selection_mode == "random"
        Path(output_path).write_bytes(b"music-selection-output")
        return output_path

    monkeypatch.setattr(video_route_module.video_obfuscator, "process_video", fake_process_video)

    response = client.post(
        "/api/video/obfuscate",
        json={
            "input_path": str(input_file),
            "music_paths": [str(music_a), str(music_b)],
            "music_selection_mode": "random",
        },
    )

    assert response.status_code == 200


def test_video_obfuscate_endpoint_passes_subtitle_configuration(client, workspace_tmp_path, monkeypatch) -> None:
    input_file = workspace_tmp_path / "subtitle-input.mp4"
    input_file.write_bytes(b"subtitle-video-input")

    async def fake_process_video(
        input_path: str,
        output_path: str,
        *,
        burn_subtitles: bool = False,
        subtitle_text: str | None = None,
        auto_edit_enabled: bool = False,
        normalize_portrait: bool = True,
        edit_style: str | None = None,
        trim_head_max_seconds: float = 0.8,
        trim_tail_max_seconds: float = 0.8,
        intro_text: str | None = None,
        timeline_script: list[dict[str, object]] | None = None,
    ) -> str:
        assert burn_subtitles is True
        assert subtitle_text == "第一句\n第二句"
        assert timeline_script == []
        Path(output_path).write_bytes(b"subtitle-obfuscated-video")
        return output_path

    monkeypatch.setattr(video_route_module.video_obfuscator, "process_video", fake_process_video)

    response = client.post(
        "/api/video/obfuscate",
        json={"input_path": str(input_file), "burn_subtitles": True, "subtitle_text": "第一句\n第二句"},
    )

    assert response.status_code == 200
    payload = response.json()
    assert payload["count"] == 1


def test_video_obfuscate_endpoint_passes_auto_edit_configuration(client, workspace_tmp_path, monkeypatch) -> None:
    input_file = workspace_tmp_path / "auto-edit-input.mp4"
    input_file.write_bytes(b"auto-edit-input")

    async def fake_process_video(
        input_path: str,
        output_path: str,
        *,
        burn_subtitles: bool = False,
        subtitle_text: str | None = None,
        auto_edit_enabled: bool = False,
        normalize_portrait: bool = True,
        edit_style: str | None = None,
        trim_head_max_seconds: float = 0.8,
        trim_tail_max_seconds: float = 0.8,
        intro_text: str | None = None,
        timeline_script: list[dict[str, object]] | None = None,
    ) -> str:
        assert auto_edit_enabled is True
        assert normalize_portrait is False
        assert trim_head_max_seconds == 1.2
        assert trim_tail_max_seconds == 0.7
        assert intro_text == "本地城市装修避坑先看这一条"
        assert timeline_script == []
        Path(output_path).write_bytes(b"auto-edit-output")
        return output_path

    monkeypatch.setattr(video_route_module.video_obfuscator, "process_video", fake_process_video)

    response = client.post(
        "/api/video/obfuscate",
        json={
            "input_path": str(input_file),
            "auto_edit_enabled": True,
            "normalize_portrait": False,
            "trim_head_max_seconds": 1.2,
            "trim_tail_max_seconds": 0.7,
            "intro_text": "本地城市装修避坑先看这一条",
        },
    )

    assert response.status_code == 200
    payload = response.json()
    assert payload["count"] == 1


def test_video_obfuscate_endpoint_passes_edit_style(client, workspace_tmp_path, monkeypatch) -> None:
    input_file = workspace_tmp_path / "edit-style-input.mp4"
    input_file.write_bytes(b"edit-style-input")

    async def fake_process_video(
        input_path: str,
        output_path: str,
        *,
        burn_subtitles: bool = False,
        subtitle_text: str | None = None,
        auto_edit_enabled: bool = False,
        normalize_portrait: bool = True,
        edit_style: str | None = None,
        trim_head_max_seconds: float = 0.8,
        trim_tail_max_seconds: float = 0.8,
        intro_text: str | None = None,
        timeline_script: list[dict[str, object]] | None = None,
    ) -> str:
        assert auto_edit_enabled is True
        assert normalize_portrait is True
        assert edit_style == "portrait_crop"
        Path(output_path).write_bytes(b"edit-style-output")
        return output_path

    monkeypatch.setattr(video_route_module.video_obfuscator, "process_video", fake_process_video)

    response = client.post(
        "/api/video/obfuscate",
        json={
            "input_path": str(input_file),
            "auto_edit_enabled": True,
            "edit_style": "portrait_crop",
            "normalize_portrait": True,
        },
    )

    assert response.status_code == 200


def test_video_obfuscate_endpoint_passes_timeline_script(client, workspace_tmp_path, monkeypatch) -> None:
    input_file = workspace_tmp_path / "timeline-input.mp4"
    input_file.write_bytes(b"timeline-input")

    async def fake_process_video(
        input_path: str,
        output_path: str,
        *,
        burn_subtitles: bool = False,
        subtitle_text: str | None = None,
        auto_edit_enabled: bool = False,
        normalize_portrait: bool = True,
        edit_style: str | None = None,
        trim_head_max_seconds: float = 0.8,
        trim_tail_max_seconds: float = 0.8,
        intro_text: str | None = None,
        timeline_script: list[object] | None = None,
    ) -> str:
        assert burn_subtitles is True
        assert subtitle_text == "先看工地\n评论区留词"
        assert timeline_script is not None
        assert len(timeline_script) == 2
        assert getattr(timeline_script[0], "action", None) == "add_text_card"
        assert getattr(timeline_script[1], "action", None) == "add_cta"
        Path(output_path).write_bytes(b"timeline-output")
        return output_path

    monkeypatch.setattr(video_route_module.video_obfuscator, "process_video", fake_process_video)

    response = client.post(
        "/api/video/obfuscate",
        json={
            "input_path": str(input_file),
            "burn_subtitles": True,
            "subtitle_text": "先看工地\n评论区留词",
            "timeline_script": [
                {"start_sec": 0, "end_sec": 2, "action": "add_text_card", "content": "刚拿房先别急着装"},
                {"start_sec": 8, "end_sec": 12, "action": "add_cta", "content": "评论区留词领清单"},
            ],
        },
    )

    assert response.status_code == 200
    payload = response.json()
    assert payload["count"] == 1


def test_video_obfuscate_render_plans_keep_preview_metadata(client, workspace_tmp_path, monkeypatch) -> None:
    input_file = workspace_tmp_path / "render-plan-input.mp4"
    input_file.write_bytes(b"render-plan-input")

    async def fake_process_video(
        input_path: str,
        output_path: str,
        *,
        burn_subtitles: bool = False,
        subtitle_text: str | None = None,
        auto_edit_enabled: bool = False,
        normalize_portrait: bool = True,
        edit_style: str | None = None,
        trim_head_max_seconds: float = 0.8,
        trim_tail_max_seconds: float = 0.8,
        intro_text: str | None = None,
        timeline_script: list[object] | None = None,
    ) -> str:
        Path(output_path).write_bytes(b"render-plan-output")
        return output_path

    monkeypatch.setattr(video_route_module.video_obfuscator, "process_video", fake_process_video)
    monkeypatch.setattr(video_route_module.hyperframes_renderer, "is_ready", lambda: False)

    response = client.post(
        "/api/v1/video/obfuscate",
        json={
            "renderer_mode": "ffmpeg",
            "render_plans": [
                {
                    "input_path": str(input_file),
                    "script_variant_id": "variant_01",
                    "subtitle_text": "先看工地",
                    "timeline_script": [
                        {"start_sec": 0, "end_sec": 2, "action": "add_text_card", "content": "刚拿房先别急着装"}
                    ],
                }
            ],
            "burn_subtitles": True,
            "auto_edit_enabled": True,
            "normalize_portrait": False,
        },
    )

    assert response.status_code == 200
    item = response.json()["items"][0]
    assert item["script_variant_id"] == "variant_01"
    assert item["file_name"]
    assert item["file_size"] == len(b"render-plan-output")
    assert item["preview_url"].startswith("/api/v1/video/files/")


def test_tasks_create_batch_creates_pending_tasks(client, workspace_tmp_path) -> None:
    merchant = client.post("/api/v1/merchants", json={"name": "merchant-queue"}).json()
    account = client.post(
        "/api/v1/social-accounts",
        json={
            "merchant_id": merchant["id"],
            "platform": "wechat_channels_web",
            "account_uid": "channels-1001",
            "target_city": "Nanjing",
            "area_keyword": "Jianye",
            "target_zone": "wealth_zone",
        },
    ).json()

    obfuscated_file = workspace_tmp_path / "obfuscated.mp4"
    obfuscated_file.write_bytes(b"queued-video")

    response = client.post(
        "/api/tasks/create_batch",
        json={
            "account_id": account["id"],
            "obfuscated_video_path": str(obfuscated_file),
            "city": "Nanjing",
            "zone_tag": "Jianye",
            "fission_texts": [
                "Nanjing Jianye wedding planning how to choose",
                "Nanjing Jianye wedding planning how to choose",
                "send a private message to learn pricing",
            ],
            "local_tags": "#NanjingLocal\n#weddingplanning",
            "target_poi_id": "poi-1",
            "target_poi_name": "Jianye CBD",
            "target_poi_payload": {"name": "Jianye CBD"},
        },
    )

    assert response.status_code == 201
    payload = response.json()
    assert payload["created_count"] == 2
    assert len(payload["task_ids"]) == 2

    task_list = client.get(f"/api/v1/local-tasks?account_id={account['id']}").json()
    assert len(task_list) == 2
    assert {task["status"] for task in task_list} == {"pending"}
    assert {task["target_platform"] for task in task_list} == {"wechat_channels_web"}
    assert {task["fission_text"] for task in task_list} == {
        "Nanjing Jianye wedding planning how to choose",
        "send a private message to learn pricing",
    }
    assert {task["local_tags"] for task in task_list} == {"#NanjingLocal #weddingplanning"}


def test_tasks_create_batch_pairs_multiple_variants_into_global_ammo_pool(client, workspace_tmp_path) -> None:
    variant_a = workspace_tmp_path / "variant-a.mp4"
    variant_b = workspace_tmp_path / "variant-b.mp4"
    variant_a.write_bytes(b"variant-a")
    variant_b.write_bytes(b"variant-b")

    response = client.post(
        "/api/tasks/create_batch",
        json={
            "account_id": None,
            "city": "Xuzhou",
            "zone_tag": "Tongshan",
            "video_variants": [
                {"original_video_path": "C:/videos/source-a.mp4", "obfuscated_video_path": str(variant_a), "obfuscated_video_md5": "md5-a"},
                {"original_video_path": "C:/videos/source-b.mp4", "obfuscated_video_path": str(variant_b), "obfuscated_video_md5": "md5-b"},
            ],
            "fission_texts": ["Xuzhou local copy 1", "Xuzhou local copy 2", "Xuzhou local copy 3"],
            "local_tags": "#本地城市 #同城",
        },
    )

    assert response.status_code == 201
    payload = response.json()
    assert payload["created_count"] == 3

    task_list = client.get("/api/v1/local-tasks").json()
    global_tasks = [task for task in task_list if task["id"] in payload["task_ids"]]
    assert len(global_tasks) == 3
    assert {task["account_id"] for task in global_tasks} == {None}
    assert {task["local_tags"] for task in global_tasks} == {"#本地城市 #同城"}
    assert {task["obfuscated_video_md5"] for task in global_tasks} == {"md5-a", "md5-b"}


def test_tasks_create_batch_cycles_single_director_copy_across_multiple_variants(client, workspace_tmp_path) -> None:
    variant_a = workspace_tmp_path / "director-variant-a.mp4"
    variant_b = workspace_tmp_path / "director-variant-b.mp4"
    variant_a.write_bytes(b"director-a")
    variant_b.write_bytes(b"director-b")

    response = client.post(
        "/api/tasks/create_batch",
        json={
            "account_id": None,
            "city": "Xuzhou",
            "zone_tag": "Tongshan",
            "video_variants": [
                {"original_video_path": "C:/videos/source-a.mp4", "obfuscated_video_path": str(variant_a), "obfuscated_video_md5": "director-a"},
                {"original_video_path": "C:/videos/source-b.mp4", "obfuscated_video_path": str(variant_b), "obfuscated_video_md5": "director-b"},
            ],
            "fission_texts": ["同城装修先看工地，再看材料，评论区留词领清单。"],
            "local_tags": "#本地城市同城 #铜山区",
        },
    )

    assert response.status_code == 201
    payload = response.json()
    assert payload["created_count"] == 2

    task_list = client.get("/api/v1/local-tasks").json()
    new_tasks = [task for task in task_list if task["id"] in payload["task_ids"]]
    assert len(new_tasks) == 2
    assert {task["fission_text"] for task in new_tasks} == {"同城装修先看工地，再看材料，评论区留词领清单。"}
    assert {task["obfuscated_video_md5"] for task in new_tasks} == {"director-a", "director-b"}


def test_tasks_create_batch_duplicates_materials_per_target_platform(client, workspace_tmp_path) -> None:
    obfuscated_file = workspace_tmp_path / "cross-platform.mp4"
    obfuscated_file.write_bytes(b"cross-platform-video")

    response = client.post(
        "/api/tasks/create_batch",
        json={
            "obfuscated_video_path": str(obfuscated_file),
            "city": "Nanjing",
            "zone_tag": "Jianye",
            "fission_texts": ["Nanjing same-city offer"],
            "target_platforms": ["douyin", "wechat_channels_web"],
        },
    )

    assert response.status_code == 201
    payload = response.json()
    assert payload["created_count"] == 2

    task_list = client.get("/api/v1/local-tasks").json()
    new_tasks = [task for task in task_list if task["id"] in payload["task_ids"]]
    assert len(new_tasks) == 2
    assert {task["account_id"] for task in new_tasks} == {None}
    assert {task["target_platform"] for task in new_tasks} == {"douyin", "wechat_channels_web"}


def test_tasks_create_batch_duplicates_materials_for_channels_and_xiaohongshu(client, workspace_tmp_path) -> None:
    obfuscated_file = workspace_tmp_path / "channels-xhs-platform.mp4"
    obfuscated_file.write_bytes(b"channels-xhs-video")

    response = client.post(
        "/api/tasks/create_batch",
        json={
            "obfuscated_video_path": str(obfuscated_file),
            "city": "Nanjing",
            "zone_tag": "Jianye",
            "fission_texts": ["Nanjing same-city offer for xhs and channels"],
            "target_platforms": ["wechat_channels_web", "xiaohongshu"],
            "edit_settings": {"auto_click_publish": True},
        },
    )

    assert response.status_code == 201
    payload = response.json()
    assert payload["created_count"] == 2

    task_list = client.get("/api/v1/local-tasks").json()
    new_tasks = [task for task in task_list if task["id"] in payload["task_ids"]]
    assert len(new_tasks) == 2
    assert {task["target_platform"] for task in new_tasks} == {"wechat_channels_web", "xiaohongshu"}
    assert all(task["edit_settings"]["auto_click_publish"] is True for task in new_tasks)


def test_tasks_create_batch_binds_account_targeted_items_and_infers_platform(client, workspace_tmp_path) -> None:
    merchant = client.post("/api/v1/merchants", json={"name": "merchant-account-directed"}).json()
    douyin_account = client.post(
        "/api/v1/social-accounts",
        json={
            "merchant_id": merchant["id"],
            "platform": "douyin",
            "account_uid": "douyin-directed-001",
            "target_city": "Nanjing",
            "area_keyword": "Jianye",
        },
    ).json()
    channels_account = client.post(
        "/api/v1/social-accounts",
        json={
            "merchant_id": merchant["id"],
            "platform": "wechat_channels_web",
            "account_uid": "channels-directed-001",
            "target_city": "Nanjing",
            "area_keyword": "Jianye",
        },
    ).json()
    xiaohongshu_account = client.post(
        "/api/v1/social-accounts",
        json={
            "merchant_id": merchant["id"],
            "platform": "xiaohongshu",
            "account_uid": "xhs-directed-001",
            "target_city": "Nanjing",
            "area_keyword": "Jianye",
        },
    ).json()
    material_a = workspace_tmp_path / "account-directed-a.mp4"
    material_b = workspace_tmp_path / "account-directed-b.mp4"
    material_c = workspace_tmp_path / "account-directed-c.mp4"
    material_a.write_bytes(b"account-directed-a")
    material_b.write_bytes(b"account-directed-b")
    material_c.write_bytes(b"account-directed-c")

    response = client.post(
        "/api/tasks/create_batch",
        json={
            "city": "Nanjing",
            "zone_tag": "Jianye",
            "task_items": [
                {
                    "account_id": douyin_account["id"],
                    "original_video_path": str(material_a),
                    "obfuscated_video_path": str(material_a),
                    "fission_text": "douyin persona copy",
                },
                {
                    "account_id": channels_account["id"],
                    "original_video_path": str(material_b),
                    "obfuscated_video_path": str(material_b),
                    "fission_text": "channels persona copy",
                },
                {
                    "account_id": xiaohongshu_account["id"],
                    "original_video_path": str(material_c),
                    "obfuscated_video_path": str(material_c),
                    "fission_text": "xiaohongshu persona copy",
                },
            ],
        },
    )

    assert response.status_code == 201
    payload = response.json()
    assert payload["created_count"] == 3

    task_list = client.get("/api/v1/local-tasks").json()
    new_tasks = sorted((task for task in task_list if task["id"] in payload["task_ids"]), key=lambda task: task["account_id"])
    assert [task["account_id"] for task in new_tasks] == [douyin_account["id"], channels_account["id"], xiaohongshu_account["id"]]
    assert [task["target_platform"] for task in new_tasks] == ["douyin", "wechat_channels_web", "xiaohongshu"]


def test_tasks_create_batch_builds_account_copy_poi_matrix(client, workspace_tmp_path, monkeypatch) -> None:
    license_record = client.post(
        "/api/v1/licenses",
        json={"customer_name": "matrix", "plan_name": "Pro", "code": "MATRIX-SEO-001"},
    ).json()
    headers = {"X-License-Id": str(license_record["id"])}
    account_ids: list[int] = []
    for index in range(3):
        account = client.post(
            "/api/v1/social-accounts",
            headers=headers,
            json={
                "platform": "douyin",
                "account_uid": f"douyin-matrix-{index}",
                "display_name": f"账号{index + 1}",
                "target_city": "本地城市",
                "area_keyword": "云龙区",
                "auth_status": "connected",
                "persona_config": {"role_identity": f"设计师{index + 1}", "speaking_tone": "真实直接"},
            },
        ).json()
        account_ids.append(account["id"])

    def fake_fetch_pois(*, city: str, area_keyword: str, ring_id: str | None = None, scan_rounds: int = 1):
        items = [
            {
                "id": f"poi-{index}",
                "name": f"云龙地标{index}",
                "address": "",
                "location": f"117.2{index},34.2{index}",
                "type": "小区",
                "city": city,
                "zone_tag": area_keyword,
            }
            for index in range(6)
        ]
        return {
            "zone_tag": area_keyword,
            "center": "117.2,34.2",
            "center_name": area_keyword,
            "center_location": "117.2,34.2",
            "poi_list": items,
            "all_poi_list": items,
            "core_zone": items,
            "wealth_zone": [],
            "city_zone": [],
        }

    monkeypatch.setattr(business_route_module.amap_poi_service, "fetch_pois", fake_fetch_pois)
    fetch_response = client.post(
        "/api/v1/business/poi/fetch",
        headers=headers,
        json={"city": "本地城市", "area_keyword": "云龙区", "account_id": None},
    )
    assert fetch_response.status_code == 200

    video_file = workspace_tmp_path / "matrix-video.mp4"
    video_file.write_bytes(b"matrix-video")
    response = client.post(
        "/api/tasks/create_batch",
        headers=headers,
        json={
            "target_account_ids": account_ids,
            "obfuscated_video_path": str(video_file),
            "city": "本地城市",
            "zone_tag": "云龙区",
            "fission_texts": ["文案A", "文案B", "文案C"],
            "edit_settings": {
                "duration_seconds": 18,
                "mirror_enabled": True,
                "random_scale_enabled": True,
                "subtitle_style": "bold",
                "music_pool": ["装修轻音乐A"],
                "transition_style": "fade",
                "smart_rewrite_enabled": True,
            },
        },
    )

    assert response.status_code == 201
    payload = response.json()
    assert payload["created_count"] == 6
    assert set(payload["account_task_counts"].values()) == {2}
    assert len(payload["poi_usage_counts"]) == 6

    task_list = client.get("/api/v1/local-tasks", headers=headers).json()
    new_tasks = [task for task in task_list if task["id"] in payload["task_ids"]]
    assert len(new_tasks) == 6
    assert {task["poi_locked"] for task in new_tasks} == {True}
    assert len({task["target_poi_name"] for task in new_tasks}) == 6
    assert all(task["persona_snapshot"]["role_identity"].startswith("设计师") for task in new_tasks)
    assert {task["edit_settings"]["subtitle_style"] for task in new_tasks} == {"bold"}
    assert {task["edit_settings"]["music_pool"][0] for task in new_tasks} == {"装修轻音乐A"}
    assert {task["edit_settings"]["transition_style"] for task in new_tasks} == {"fade"}
    assert {task["edit_settings"]["smart_rewrite_enabled"] for task in new_tasks} == {True}


def test_tasks_preview_batch_uses_one_km_deployable_poi_pool(client, workspace_tmp_path, monkeypatch) -> None:
    from app.api.v1.routes import business as business_route_module

    license_record = client.post(
        "/api/v1/licenses",
        json={"customer_name": "poi-spacing", "plan_name": "Pro", "code": "POI-SPACING-001"},
    ).json()
    headers = {"X-License-Id": str(license_record["id"])}
    account = client.post(
        "/api/v1/social-accounts",
        headers=headers,
        json={
            "platform": "douyin",
            "account_uid": "douyin-poi-spacing",
            "target_city": "本地城市",
            "area_keyword": "云龙区",
            "auth_status": "connected",
        },
    ).json()

    def fake_fetch_pois(*, city: str, area_keyword: str, ring_id: str | None = None, scan_rounds: int = 1):
        items = [
            {"id": "near-a", "name": "A小区", "location": "117.200000,34.260000", "type": "小区"},
            {"id": "near-b", "name": "B小区", "location": "117.200500,34.260200", "type": "小区"},
            {"id": "far-c", "name": "C广场", "location": "117.214000,34.260000", "type": "广场"},
            {"id": "missing-location", "name": "D中心", "location": "", "type": "中心"},
        ]
        return {
            "zone_tag": area_keyword,
            "center": "117.2,34.2",
            "center_name": area_keyword,
            "center_location": "117.2,34.2",
            "poi_list": items,
            "all_poi_list": items,
            "core_zone": items,
            "wealth_zone": [],
            "city_zone": [],
        }

    monkeypatch.setattr(business_route_module.amap_poi_service, "fetch_pois", fake_fetch_pois)
    fetch_response = client.post(
        "/api/v1/business/poi/fetch",
        headers=headers,
        json={"city": "本地城市", "area_keyword": "云龙区", "account_id": None},
    )
    assert fetch_response.status_code == 200

    video_file = workspace_tmp_path / "poi-spacing.mp4"
    video_file.write_bytes(b"video")
    response = client.post(
        "/api/v1/tasks/preview_batch",
        headers=headers,
        json={
            "account_id": account["id"],
            "obfuscated_video_path": str(video_file),
            "city": "本地城市",
            "zone_tag": "云龙区",
            "fission_texts": ["文案A", "文案B", "文案C"],
        },
    )

    assert response.status_code == 200
    payload = response.json()
    assert payload["planned_count"] == 3
    assert payload["available_poi_count"] == 2
    assert payload["ready"] is False
    assert any("POI" in item and "2" in item for item in payload["missing"])


def test_tasks_preview_batch_respects_seven_day_poi_cooldown_and_switches_zone(client, workspace_tmp_path) -> None:
    license_record = client.post(
        "/api/v1/licenses",
        json={"customer_name": "poi-cooldown", "plan_name": "Pro", "code": "POI-COOLDOWN-001"},
    ).json()
    headers = {"X-License-Id": str(license_record["id"])}
    account = client.post(
        "/api/v1/social-accounts",
        headers=headers,
        json={
            "platform": "douyin",
            "account_uid": "douyin-poi-cooldown",
            "target_city": "Xuzhou",
            "area_keyword": "Yunlong",
            "auth_status": "connected",
        },
    ).json()

    with client.app.state.testing_session_factory() as db:
        db.add_all(
            [
                LocalPOIAsset(
                    license_id=license_record["id"],
                    city="Xuzhou",
                    zone_tag="Yunlong",
                    poi_id="used-recently",
                    name="Recently Used POI",
                    location="117.200000,34.200000",
                    raw_payload={},
                ),
                LocalPOIAsset(
                    license_id=license_record["id"],
                    city="Xuzhou",
                    zone_tag="Yunlong",
                    poi_id="used-old",
                    name="Old Used POI",
                    location="117.220000,34.200000",
                    raw_payload={},
                ),
                LocalPOIAsset(
                    license_id=license_record["id"],
                    city="Xuzhou",
                    zone_tag="Quanshan",
                    poi_id="next-zone",
                    name="Next Zone POI",
                    location="117.260000,34.200000",
                    raw_payload={},
                ),
                LocalTask(
                    license_id=license_record["id"],
                    account_id=account["id"],
                    original_video_path="C:/videos/recent.mp4",
                    obfuscated_video_path="C:/videos/recent.mp4",
                    fission_text="recent task",
                    target_city="Xuzhou",
                    target_zone_tag="Yunlong",
                    target_poi_name="Recently Used POI",
                    poi_used_at=utc_now() - timedelta(days=6),
                    status="published",
                ),
                LocalTask(
                    license_id=license_record["id"],
                    account_id=account["id"],
                    original_video_path="C:/videos/old.mp4",
                    obfuscated_video_path="C:/videos/old.mp4",
                    fission_text="old task",
                    target_city="Xuzhou",
                    target_zone_tag="Yunlong",
                    target_poi_name="Old Used POI",
                    poi_used_at=utc_now() - timedelta(days=8),
                    status="published",
                ),
            ]
        )
        db.commit()

    video_file = workspace_tmp_path / "poi-cooldown.mp4"
    video_file.write_bytes(b"video")
    response = client.post(
        "/api/v1/tasks/preview_batch",
        headers=headers,
        json={
            "account_id": account["id"],
            "obfuscated_video_path": str(video_file),
            "city": "Xuzhou",
            "zone_tag": "Yunlong",
            "fission_texts": ["copy A", "copy B"],
        },
    )

    assert response.status_code == 200
    payload = response.json()
    assert payload["ready"] is True
    assert payload["available_poi_count"] == 2
    assert payload["poi_usage_counts"] == {"Old Used POI": 1, "Next Zone POI": 1}


def test_tasks_preview_batch_limits_each_zone_to_150_deployable_pois(client, workspace_tmp_path) -> None:
    license_record = client.post(
        "/api/v1/licenses",
        json={"customer_name": "poi-zone-limit", "plan_name": "Pro", "code": "POI-ZONE-LIMIT-001"},
    ).json()
    headers = {"X-License-Id": str(license_record["id"])}
    account = client.post(
        "/api/v1/social-accounts",
        headers=headers,
        json={
            "platform": "douyin",
            "account_uid": "douyin-poi-zone-limit",
            "target_city": "Xuzhou",
            "area_keyword": "Yunlong",
            "auth_status": "connected",
        },
    ).json()

    with client.app.state.testing_session_factory() as db:
        db.add_all(
            [
                LocalPOIAsset(
                    license_id=license_record["id"],
                    city="Xuzhou",
                    zone_tag="Yunlong",
                    poi_id=f"poi-{index:03d}",
                    name=f"Deployable POI {index:03d}",
                    location=f"{117 + index * 0.02:.6f},34.200000",
                    raw_payload={},
                )
                for index in range(151)
            ]
        )
        db.commit()

    video_file = workspace_tmp_path / "poi-zone-limit.mp4"
    video_file.write_bytes(b"video")
    response = client.post(
        "/api/v1/tasks/preview_batch",
        headers=headers,
        json={
            "account_id": account["id"],
            "obfuscated_video_path": str(video_file),
            "city": "Xuzhou",
            "zone_tag": "Yunlong",
            "fission_texts": ["copy A"],
        },
    )

    assert response.status_code == 200
    payload = response.json()
    assert payload["available_poi_count"] == 150


def test_tasks_preview_batch_explains_account_copy_video_poi_matrix(
    client, workspace_tmp_path, monkeypatch
) -> None:
    license_record = client.post(
        "/api/v1/licenses",
        json={"customer_name": "preview-matrix", "plan_name": "Pro", "code": "PREVIEW-MATRIX-001"},
    ).json()
    headers = {"X-License-Id": str(license_record["id"])}
    account_ids: list[int] = []
    for index in range(2):
        account = client.post(
            "/api/v1/social-accounts",
            headers=headers,
            json={
                "platform": "douyin",
                "account_uid": f"douyin-preview-{index}",
                "target_city": "Xuzhou",
                "area_keyword": "Yunlong",
                "auth_status": "connected",
            },
        ).json()
        account_ids.append(account["id"])

    def fake_fetch_pois(*, city: str, area_keyword: str, ring_id: str | None = None, scan_rounds: int = 1):
        items = [
            {
                "id": f"preview-poi-{index}",
                "name": f"Preview POI {index}",
                "address": "",
                "location": f"117.2{index},34.2{index}",
                "type": "community",
                "city": city,
                "zone_tag": area_keyword,
            }
            for index in range(4)
        ]
        return {
            "zone_tag": area_keyword,
            "center": "117.2,34.2",
            "center_name": area_keyword,
            "center_location": "117.2,34.2",
            "poi_list": items,
            "all_poi_list": items,
            "core_zone": items,
            "wealth_zone": [],
            "city_zone": [],
        }

    monkeypatch.setattr(business_route_module.amap_poi_service, "fetch_pois", fake_fetch_pois)
    fetch_response = client.post(
        "/api/v1/business/poi/fetch",
        headers=headers,
        json={"city": "Xuzhou", "area_keyword": "Yunlong", "account_id": None},
    )
    assert fetch_response.status_code == 200

    video_file = workspace_tmp_path / "preview-matrix-video.mp4"
    video_file.write_bytes(b"preview-matrix-video")
    response = client.post(
        "/api/v1/tasks/preview_batch",
        headers=headers,
        json={
            "target_account_ids": account_ids,
            "obfuscated_video_path": str(video_file),
            "city": "Xuzhou",
            "zone_tag": "Yunlong",
            "fission_texts": ["copy A", "copy B", "copy C"],
        },
    )

    assert response.status_code == 200
    payload = response.json()
    assert payload["ready"] is True
    assert payload["planned_count"] == 4
    assert payload["account_count"] == 2
    assert payload["copy_count"] == 3
    assert payload["video_count"] == 1
    assert payload["available_poi_count"] == 4
    assert set(payload["account_task_counts"].values()) == {2}
    assert payload["warnings"] == [
        "文案会被复用：3 篇文案分配给 4 条任务",
        "视频会被复用：1 条视频分配给 4 条任务",
    ]
    assert client.get("/api/v1/local-tasks", headers=headers).json() == []


def test_tasks_preview_batch_reports_poi_shortage_without_creating_tasks(
    client, workspace_tmp_path, monkeypatch
) -> None:
    license_record = client.post(
        "/api/v1/licenses",
        json={"customer_name": "preview-poi-shortage", "plan_name": "Pro", "code": "PREVIEW-POI-001"},
    ).json()
    headers = {"X-License-Id": str(license_record["id"])}
    account_ids: list[int] = []
    for index in range(2):
        account = client.post(
            "/api/v1/social-accounts",
            headers=headers,
            json={
                "platform": "douyin",
                "account_uid": f"douyin-poi-shortage-{index}",
                "target_city": "Xuzhou",
                "area_keyword": "Yunlong",
                "auth_status": "connected",
            },
        ).json()
        account_ids.append(account["id"])

    def fake_fetch_pois(*, city: str, area_keyword: str, ring_id: str | None = None, scan_rounds: int = 1):
        items = [
            {
                "id": "shortage-poi-1",
                "name": "Only One POI",
                "address": "",
                "location": "117.2,34.2",
                "type": "community",
                "city": city,
                "zone_tag": area_keyword,
            }
        ]
        return {
            "zone_tag": area_keyword,
            "center": "117.2,34.2",
            "center_name": area_keyword,
            "center_location": "117.2,34.2",
            "poi_list": items,
            "all_poi_list": items,
            "core_zone": items,
            "wealth_zone": [],
            "city_zone": [],
        }

    monkeypatch.setattr(business_route_module.amap_poi_service, "fetch_pois", fake_fetch_pois)
    fetch_response = client.post(
        "/api/v1/business/poi/fetch",
        headers=headers,
        json={"city": "Xuzhou", "area_keyword": "Yunlong", "account_id": None},
    )
    assert fetch_response.status_code == 200

    video_file = workspace_tmp_path / "preview-shortage-video.mp4"
    video_file.write_bytes(b"preview-shortage-video")
    response = client.post(
        "/api/v1/tasks/preview_batch",
        headers=headers,
        json={
            "target_account_ids": account_ids,
            "obfuscated_video_path": str(video_file),
            "city": "Xuzhou",
            "zone_tag": "Yunlong",
            "fission_texts": ["copy A", "copy B"],
        },
    )

    assert response.status_code == 200
    payload = response.json()
    assert payload["ready"] is False
    assert payload["planned_count"] == 4
    assert payload["available_poi_count"] == 1
    assert payload["missing"] == ["今日 POI 池不足：需要 4 个，当前可用 1 个"]
    assert client.get("/api/v1/local-tasks", headers=headers).json() == []

