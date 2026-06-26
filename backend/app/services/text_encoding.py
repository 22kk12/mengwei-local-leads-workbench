from __future__ import annotations


def repair_mojibake(value: object) -> str:
    """Repair common UTF-8 text that was accidentally decoded with a wrong codec."""

    text = str(value or "")
    if not text:
        return ""

    candidates = [text]
    for encoding in ("latin1", "cp1252", "gbk", "cp936"):
        try:
            candidates.append(text.encode(encoding).decode("utf-8"))
        except UnicodeError:
            continue

    return max(candidates, key=_text_quality_score)


def _text_quality_score(text: str) -> int:
    score = 0
    for char in text:
        codepoint = ord(char)
        if 0x4E00 <= codepoint <= 0x9FFF:
            score += 3
        elif char.isascii() and (char.isalnum() or char in " -_/.:()[]"):
            score += 1
        elif char in {"�", "□", "?"} or 0x80 <= codepoint <= 0x9F:
            score -= 4
        elif 0xE000 <= codepoint <= 0xF8FF:
            score -= 4
        elif char in "åæçèéäöüÃÂ¤¥¦§¨©ª«¬®¯°±²³µ¶·¸¹º»¼½¾¿":
            score -= 2
    return score
