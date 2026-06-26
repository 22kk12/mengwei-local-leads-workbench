# Third-party video editing references

This directory stores source references that are allowed to be inspected or adapted under their upstream licenses.

## claude-code-auto-video-edit

- Source: https://github.com/DayadaUP/claude-code-auto-video-edit
- Local path: `third_party/claude-code-auto-video-edit`
- License: MIT, verified from upstream `LICENSE` on 2026-05-17.
- Accepted usage: reference implementation for A-roll rough-cut workflow ideas such as FFmpeg extraction, silence analysis, transcript/SRT planning, and keep/drop cut planning.
- Product boundary: the DaVinci Resolve scripting workflow is not a runtime dependency of Mengwei. Production runtime uses first-party FFmpeg services in `backend/app/services`.

## Voice clone boundary

OpenVoice is the preferred future candidate for an optional sidecar because upstream states MIT for V1/V2. It is not bundled in the formal client yet because model size, GPU/runtime requirements, and consent/audit UX must be solved first.
