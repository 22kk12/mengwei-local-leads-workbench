from __future__ import annotations

import re
from dataclasses import dataclass, field


MAX_COPY_LENGTH = 500
MIN_COPY_LENGTH = 8
GENERIC_PHRASES = (
    "我们致力于",
    "专业高效",
    "优质服务",
    "行业领先",
    "一站式解决方案",
    "打造美好生活",
    "欢迎咨询",
)


@dataclass(slots=True)
class CopyQualityResult:
    cleaned_text: str
    error_codes: list[str] = field(default_factory=list)
    warning_codes: list[str] = field(default_factory=list)
    messages: list[str] = field(default_factory=list)

    @property
    def ready(self) -> bool:
        return not self.error_codes


def evaluate_copy_quality(text: str | None) -> CopyQualityResult:
    raw = str(text or "")
    cleaned = normalize_copy_text(raw)
    result = CopyQualityResult(cleaned_text=cleaned)

    if not cleaned:
        result.error_codes.append("missing_copy")
        result.messages.append("发布文案为空。")
        return result

    if len(cleaned) < MIN_COPY_LENGTH:
        result.error_codes.append("copy_too_short")
        result.messages.append("发布文案过短，无法表达清楚本地装修主题。")

    if len(cleaned) > MAX_COPY_LENGTH:
        result.warning_codes.append("copy_too_long")
        result.messages.append("发布文案过长，建议压缩到 500 字以内。")

    found_generic = [phrase for phrase in GENERIC_PHRASES if phrase in raw]
    if found_generic:
        result.warning_codes.append("generic_marketing_copy")
        result.messages.append(f"文案包含空泛模板词：{', '.join(found_generic[:3])}。")

    if re.search(r"([!！?？。])\1{2,}", cleaned):
        result.warning_codes.append("repeated_punctuation")
        result.messages.append("文案存在连续重复标点。")

    return result


def normalize_copy_text(text: str | None) -> str:
    cleaned = str(text or "").replace("\u3000", " ")
    cleaned = re.sub(r"[ \t]+", " ", cleaned)
    cleaned = re.sub(r"\n{3,}", "\n\n", cleaned)
    cleaned = cleaned.strip()
    for phrase in GENERIC_PHRASES:
        cleaned = cleaned.replace(phrase, "")
    cleaned = re.sub(r"[ \t]+", " ", cleaned)
    cleaned = re.sub(r"\s+([，。！？；：])", r"\1", cleaned)
    cleaned = re.sub(r"([，。！？；：]){2,}", r"\1", cleaned)
    cleaned = cleaned.strip(" ，。；,;")
    if len(cleaned) > MAX_COPY_LENGTH:
        cleaned = cleaned[:MAX_COPY_LENGTH].rstrip(" ，。；,;") + "。"
    return cleaned.strip()
