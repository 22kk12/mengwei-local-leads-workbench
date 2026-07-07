from pathlib import Path

from app.services import FissionCopilot, FissionEngine, LLMService, VideoObfuscator
from app.services.smart_video_editor import SilenceWindow, SmartVideoEditor
from app.services.voice_render_service import VoiceRenderService
from app.services.video_engine import AutoEditPlan


def test_fission_engine_deduplicates_and_keeps_empty_dimensions() -> None:
    engine = FissionEngine()

    results = engine.generate_combinations(
        {
            "scene": ["南京建邺", "南京建邺", ""],
            "subject": ["婚庆布置"],
            "suffix": ["怎么选"],
            "advantage": ["执行稳"],
            "call_to_action": ["评论区留言"],
        },
        max_limit=10,
    )

    assert results == [
        "南京建邺 婚庆布置 怎么选 执行稳 评论区留言",
        "婚庆布置 怎么选 执行稳 评论区留言",
    ]


def test_fission_engine_samples_when_combinations_exceed_limit() -> None:
    engine = FissionEngine(sample_multiplier=2)

    results = engine.generate_combinations(
        {
            "scene": [f"scene-{index}" for index in range(10)],
            "subject": [f"subject-{index}" for index in range(10)],
            "suffix": ["suffix-a", "suffix-b"],
            "advantage": ["advantage-a", "advantage-b"],
            "call_to_action": ["cta-a", "cta-b"],
        },
        max_limit=25,
    )

    assert len(results) == 25
    assert len(set(results)) == 25


def test_video_obfuscator_builds_expected_ffmpeg_command() -> None:
    obfuscator = VideoObfuscator()

    command = obfuscator.build_command(
        input_file=Path("input.mp4"),
        output_file=Path("output.mp4"),
    )

    assert command[0] == "ffmpeg"
    assert "-map_metadata" in command
    assert "-1" in command
    assert "-vf" in command
    assert any(part.startswith("eq=brightness=") for part in command)
    assert any("noise=alls=3:allf=t+u" in part for part in command)
    assert "libx264" in command
    assert command[command.index("-r") + 1] in {"29.98", "30.02"}


def test_video_obfuscator_builds_auto_edit_command() -> None:
    obfuscator = VideoObfuscator()

    command = obfuscator.build_command(
        input_file=Path("input.mp4"),
        output_file=Path("output.mp4"),
        auto_edit_plan=AutoEditPlan(
            trim_start_seconds=0.4,
            output_duration_seconds=8.6,
            normalize_portrait=True,
            intro_text="本地城市装修避坑先看这一条",
        ),
    )

    filter_value = command[command.index("-vf") + 1]
    assert command[command.index("-ss") + 1] == "0.40"
    assert command[command.index("-t") + 1] == "8.60"
    assert "scale=1080:1920" in filter_value
    assert "本地城市装修避坑先看这一条" in filter_value
    assert command[command.index("-c:a") + 1] == "aac"


def test_video_obfuscator_appends_drawtext_filter_when_subtitles_enabled(monkeypatch) -> None:
    obfuscator = VideoObfuscator()
    monkeypatch.setattr(obfuscator, "_resolve_font_file", lambda: Path("C:/Windows/Fonts/msyh.ttc"))

    command = obfuscator.build_command(
        input_file=Path("input.mp4"),
        output_file=Path("output.mp4"),
        burn_subtitles=True,
        subtitle_text="第一句\n第二句\n第三句",
    )

    filter_value = command[command.index("-vf") + 1]
    assert "drawtext=" in filter_value
    assert "第一句" in filter_value
    assert "第二句" in filter_value


def test_video_obfuscator_normalizes_literal_newlines_in_subtitles(monkeypatch) -> None:
    obfuscator = VideoObfuscator()
    monkeypatch.setattr(obfuscator, "_resolve_font_file", lambda: Path("C:/Windows/Fonts/msyh.ttc"))

    command = obfuscator.build_command(
        input_file=Path("input.mp4"),
        output_file=Path("output.mp4"),
        burn_subtitles=True,
        subtitle_text="第一句\\n第二句\\n第三句",
        duration_seconds=9.0,
    )

    filter_value = command[command.index("-vf") + 1]
    assert filter_value.count("drawtext=") == 3
    assert "第一句" in filter_value
    assert "第二句" in filter_value
    assert "第三句" in filter_value


def test_video_obfuscator_builds_timeline_action_filters(monkeypatch) -> None:
    obfuscator = VideoObfuscator()
    monkeypatch.setattr(obfuscator, "_resolve_font_file", lambda: Path("C:/Windows/Fonts/msyh.ttc"))

    command = obfuscator.build_command(
        input_file=Path("input.mp4"),
        output_file=Path("output.mp4"),
        burn_subtitles=True,
        timeline_script=[
            {"start_sec": 0, "end_sec": 2, "action": "add_text_card", "content": "刚拿房先别急着装"},
            {"start_sec": 2, "end_sec": 5, "action": "highlight_product", "content": "先看实际户型和主材"},
            {"start_sec": 5, "end_sec": 8, "action": "add_subtitle", "content": "先看工地和材料"},
            {"start_sec": 8, "end_sec": 10, "action": "add_price_hint", "content": "评论区留词发你报价"},
            {"start_sec": 10, "end_sec": 11, "action": "add_location_badge", "content": "本地城市铜山区"},
            {"start_sec": 11, "end_sec": 12, "action": "add_cta", "content": "评论区留词领清单"},
        ],
    )

    filter_value = command[command.index("-vf") + 1]
    assert "scale=w='" in filter_value
    assert "eval=frame" in filter_value
    assert "crop=1080:1920:(iw-1080)/2:(ih-1920)/2" in filter_value
    assert filter_value.count("drawtext=") == 6
    assert "刚拿房先别急着装" in filter_value
    assert "先看实际户型和主材" in filter_value
    assert "先看工地和材料" in filter_value
    assert "评论区留词发你报价" in filter_value
    assert "本地城市铜山区" in filter_value
    assert "评论区留词领清单" in filter_value
    assert "boxcolor=0x2563eb@0.82" in filter_value


def test_video_obfuscator_preserves_source_ratio_when_timeline_portrait_normalize_disabled(monkeypatch) -> None:
    obfuscator = VideoObfuscator()
    monkeypatch.setattr(obfuscator, "_resolve_font_file", lambda: Path("C:/Windows/Fonts/msyh.ttc"))

    command = obfuscator.build_command(
        input_file=Path("input.mp4"),
        output_file=Path("output.mp4"),
        burn_subtitles=True,
        auto_edit_plan=AutoEditPlan(normalize_portrait=False),
        timeline_script=[
            {"start_sec": 0, "end_sec": 2, "action": "add_text_card", "content": "刚拿房先别急着装"},
            {"start_sec": 2, "end_sec": 5, "action": "add_subtitle", "content": "先看工地和材料"},
        ],
    )

    filter_value = command[command.index("-vf") + 1]
    assert "scale=1080:1920" not in filter_value
    assert "crop=1080:1920" not in filter_value
    assert "drawtext=" in filter_value


def test_video_obfuscator_supports_portrait_crop_edit_style() -> None:
    obfuscator = VideoObfuscator()

    command = obfuscator.build_command(
        input_file=Path("input.mp4"),
        output_file=Path("output.mp4"),
        auto_edit_plan=AutoEditPlan(normalize_portrait=True, edit_style="portrait_crop"),
    )

    filter_value = command[command.index("-vf") + 1]
    assert "force_original_aspect_ratio=increase" in filter_value
    assert "crop=1080:1920:(iw-1080)/2:(ih-1920)/2" in filter_value
    assert "pad=1080:1920" not in filter_value


def test_video_obfuscator_builds_music_mix_command() -> None:
    obfuscator = VideoObfuscator()

    command = obfuscator.build_command(
        input_file=Path("input.mp4"),
        output_file=Path("output.mp4"),
        music_file=Path("music.mp3"),
        music_volume=0.22,
        original_audio_volume=0.85,
        source_has_audio=True,
    )

    assert "-stream_loop" in command
    assert command[command.index("-i") + 1] == "input.mp4"
    assert "music.mp3" in command
    assert "-vf" not in command
    assert "-filter_complex" in command
    filter_complex = command[command.index("-filter_complex") + 1]
    assert "[0:v]eq=brightness=" in filter_complex
    assert "volume=0.85" in filter_complex
    assert "volume=0.22" in filter_complex
    assert "amix=inputs=2" in filter_complex
    assert command[command.index("-map") + 1] == "[vout]"
    assert command[command.index("-c:a") + 1] == "aac"


def test_video_obfuscator_builds_narration_and_music_mix_command(tmp_path) -> None:
    narration = tmp_path / "narration.wav"
    music = tmp_path / "music.mp3"
    narration.write_bytes(b"voice")
    music.write_bytes(b"music")
    obfuscator = VideoObfuscator()

    command = obfuscator.build_command(
        input_file=Path("input.mp4"),
        output_file=Path("output.mp4"),
        narration_file=narration,
        narration_volume=0.9,
        music_file=music,
        music_volume=0.2,
        original_audio_volume=0.4,
        source_has_audio=True,
    )

    filter_complex = command[command.index("-filter_complex") + 1]
    assert str(narration) in command
    assert str(music) in command
    assert "[0:a]volume=0.40[voice]" in filter_complex
    assert "[1:a]volume=0.90[narration]" in filter_complex
    assert "[2:a]volume=0.20[music]" in filter_complex
    assert "[voice][narration][music]amix=inputs=3" in filter_complex
    assert command[command.index("-map") + 1] == "[vout]"
    assert command[command.index("-c:a") + 1] == "aac"


def test_video_obfuscator_randomly_selects_music_file(tmp_path) -> None:
    music_a = tmp_path / "a.mp3"
    music_b = tmp_path / "b.mp3"
    music_a.write_bytes(b"a")
    music_b.write_bytes(b"b")
    obfuscator = VideoObfuscator()

    selected = obfuscator._resolve_music_file([str(music_a), str(music_b)], selection_mode="random")

    assert selected in {music_a.resolve(), music_b.resolve()}


def test_video_obfuscator_can_keep_first_music_file(tmp_path) -> None:
    music_a = tmp_path / "a.mp3"
    music_b = tmp_path / "b.mp3"
    music_a.write_bytes(b"a")
    music_b.write_bytes(b"b")
    obfuscator = VideoObfuscator()

    selected = obfuscator._resolve_music_file([str(music_a), str(music_b)], selection_mode="first")

    assert selected == music_a.resolve()


def test_video_obfuscator_builds_smart_cut_filter_complex() -> None:
    obfuscator = VideoObfuscator()

    command = obfuscator.build_command(
        input_file=Path("input.mp4"),
        output_file=Path("output.mp4"),
        smart_cut_segments=[
            {"start_sec": 0.0, "end_sec": 2.1, "keep": True, "reason": "speech"},
            {"start_sec": 3.0, "end_sec": 6.0, "keep": True, "reason": "speech"},
        ],
        source_has_audio=True,
    )

    assert "-vf" not in command
    filter_complex = command[command.index("-filter_complex") + 1]
    assert "select='between(t\\,0.00\\,2.10)+between(t\\,3.00\\,6.00)'" in filter_complex
    assert "aselect='between(t\\,0.00\\,2.10)+between(t\\,3.00\\,6.00)'" in filter_complex
    assert "[vcut]eq=brightness=" in filter_complex
    assert command[command.index("-map") + 1] == "[vout]"


def test_video_obfuscator_remaps_timeline_after_smart_cut(monkeypatch) -> None:
    obfuscator = VideoObfuscator()
    monkeypatch.setattr(obfuscator, "_resolve_font_file", lambda: Path("C:/Windows/Fonts/msyh.ttc"))

    command = obfuscator.build_command(
        input_file=Path("input.mp4"),
        output_file=Path("output.mp4"),
        timeline_script=[
            {"start_sec": 0.0, "end_sec": 2.0, "action": "add_text_card", "content": "开头"},
            {"start_sec": 4.0, "end_sec": 5.0, "action": "add_cta", "content": "结尾"},
        ],
        smart_cut_segments=[
            {"start_sec": 0.0, "end_sec": 2.0, "keep": True, "reason": "speech"},
            {"start_sec": 4.0, "end_sec": 6.0, "keep": True, "reason": "speech"},
        ],
        source_has_audio=False,
    )

    filter_complex = command[command.index("-filter_complex") + 1]
    assert "between(t\\,0.00\\,2.00)" in filter_complex
    assert "between(t\\,2.00\\,3.00)" in filter_complex
    assert "between(t\\,4.00\\,5.00)" not in filter_complex


def test_smart_video_editor_builds_keep_segments_around_silence() -> None:
    editor = SmartVideoEditor(VideoObfuscator())

    segments = editor._build_keep_segments(
        duration_seconds=10.0,
        silence_windows=[SilenceWindow(start_sec=2.0, end_sec=3.0), SilenceWindow(start_sec=6.0, end_sec=7.0)],
        pad_seconds=0.1,
    )

    assert [segment.model_dump() for segment in segments] == [
        {"start_sec": 0.0, "end_sec": 2.1, "keep": True, "reason": "speech_between_silence"},
        {"start_sec": 2.9, "end_sec": 6.1, "keep": True, "reason": "speech_between_silence"},
        {"start_sec": 6.9, "end_sec": 10.0, "keep": True, "reason": "tail_speech"},
    ]


def test_voice_render_service_falls_back_when_sidecar_missing(tmp_path) -> None:
    service = VoiceRenderService(output_dir=str(tmp_path), sidecar_binary="")

    result = service.render_voice_track(mode="voice_clone_sidecar", text="本地口播文案")

    assert result.mode == "voice_clone_sidecar"
    assert result.applied is False
    assert result.audio_path is None
    assert result.warning_list()


def test_voice_render_service_runs_sidecar_cli(tmp_path) -> None:
    sidecar = tmp_path / "fake_voice_sidecar.py"
    sidecar.write_text(
        "import argparse\n"
        "from pathlib import Path\n"
        "parser = argparse.ArgumentParser()\n"
        "parser.add_argument('--text-file')\n"
        "parser.add_argument('--output')\n"
        "parser.add_argument('--reference-audio', default='')\n"
        "parser.add_argument('--provider', default='')\n"
        "args = parser.parse_args()\n"
        "Path(args.output).write_bytes(b'RIFFfake-wave')\n",
        encoding="utf-8",
    )
    service = VoiceRenderService(output_dir=str(tmp_path), sidecar_binary=f"python {sidecar}")

    result = service.render_voice_track(mode="voice_clone_sidecar", text="本地口播文案", provider="openvoice")

    assert result.applied is True
    assert result.audio_path is not None
    assert Path(result.audio_path).exists()


def test_fission_copilot_generates_three_stage_subtitle_script() -> None:
    copilot = FissionCopilot()

    lines = copilot.generate_subtitle_script(
        "本地城市装修",
        {
            "scene": ["刚收房就担心装修超预算"],
            "subject": ["本地城市装修公司怎么选"],
            "suffix": ["价格差在哪"],
            "advantage": ["先看真实工地和材料清单"],
            "call_to_action": ["评论区留小区名，我把避坑清单发你"],
        },
    )

    assert len(lines) == 3
    assert "刚收房" in lines[0]
    assert "先看" in lines[1]
    assert "评论区" in lines[2]


def test_fission_copilot_generates_richer_director_script() -> None:
    copilot = FissionCopilot()

    batch = copilot.generate_director_script_batch(
        "本地城市装修",
        {
            "scene": ["刚收房别急着签单"],
            "subject": ["本地城市装修公司怎么选"],
            "suffix": ["选前先看"],
            "advantage": ["先看真实工地和材料清单"],
            "call_to_action": ["评论区留词，我把避坑清单发你"],
        },
        city="本地城市",
        zone_tag="铜山区",
        video_duration_hint=15,
        script_count=1,
    )

    assert batch["city"] == "本地城市"
    assert batch["zone_tag"] == "铜山区"
    assert len(batch["script_variants"]) == 1
    script = batch["script_variants"][0]
    post_lines = script["post_text"].splitlines()
    assert len(post_lines) >= 4
    assert not any(line.startswith(("爆点开头：", "本地痛点：", "可信证据：", "行动入口：")) for line in post_lines)
    assert "刚收房" in post_lines[0]
    assert "低价" in post_lines[1]
    assert "真实工地" in post_lines[2]
    assert "评论区" in post_lines[-1] or "私信" in post_lines[-1] or "到店" in post_lines[-1]
    assert script["subtitle_text"].count("\n") == 2
    actions = [item["action"] for item in script["timeline_script"]]
    assert actions == [
        "add_text_card",
        "highlight_product",
        "add_subtitle",
        "add_price_hint",
        "add_location_badge",
        "add_cta",
    ]
    assert script["timeline_script"][0]["start_sec"] == 0.0
    assert script["timeline_script"][0]["action"] == "add_text_card"
    assert "刚收房" in script["timeline_script"][0]["content"]
    assert script["timeline_script"][-1]["action"] == "add_cta"


def test_director_prompt_includes_short_video_viral_formula() -> None:
    service = LLMService()

    messages = service._build_director_messages(
        keyword="本地城市装修",
        matrix={
            "scene": ["刚收房别急着签单"],
            "subject": ["本地城市装修公司怎么选"],
            "suffix": ["选前先看"],
            "advantage": ["先看真实工地和材料清单"],
            "call_to_action": ["评论区留词，我把避坑清单发你"],
        },
        city="本地城市",
        zone_tag="铜山区",
        video_duration_hint=15,
        script_count=2,
    )
    combined_prompt = "\n".join(message["content"] for message in messages)

    assert "短视频爆点运营公式" in combined_prompt
    assert "0-2 秒" in combined_prompt
    assert "爆点开头 -> 本地痛点 -> 可信证据 -> 行动入口" in combined_prompt
    assert "timeline_script 第一条必须是 add_text_card" in combined_prompt

