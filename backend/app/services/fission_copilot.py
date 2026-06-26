from __future__ import annotations

from collections.abc import Sequence
from typing import Any


class FissionCopilot:
    """Local fallback generator for matrix suggestions, subtitle lines, and director script variants."""

    DEFAULT_SCENE = [
        "同城客户最怕踩坑的那一刻",
        "准备下单前最容易被忽悠的时候",
        "实体店老板最常被问到的问题",
        "路过门店却迟迟不敢进门的人",
        "准备比价前一定会搜的本地内容",
    ]
    DEFAULT_SUFFIX = [
        "别再盲选",
        "价格差在哪",
        "选前必看",
        "真相在这",
        "避坑要点",
    ]
    DEFAULT_ADVANTAGE = [
        "实体店可以现场看样",
        "同城上门沟通更稳",
        "报价和交付细节说得清",
        "真实案例能直接对照",
        "售后响应更快",
    ]
    DEFAULT_CTA = [
        "评论区留需求，我给你发方案",
        "私信关键词，我把避坑清单发你",
        "留言预算，我帮你拆配置",
        "同城想看案例，直接评论区说",
        "想要报价模板，评论区留词",
    ]
    ANGLE_PROFILES = [
        {
            "name": "信任建立",
            "scene_prefix": "先看服务承诺",
            "subject_hint": "怎么判断是否靠谱",
            "proof_hint": "服务流程和交付边界",
            "cta_hint": "评论区留“清单”发你对比模板",
            "tag_hint": "服务透明",
        },
        {
            "name": "现场证明",
            "scene_prefix": "先看真实现场",
            "subject_hint": "先看细节再决定",
            "proof_hint": "真实现场和关键细节",
            "cta_hint": "私信“现场”发你参考清单",
            "tag_hint": "真实现场",
        },
        {
            "name": "体验对比",
            "scene_prefix": "别只看成片效果",
            "subject_hint": "体验差异怎么看",
            "proof_hint": "产品细节和服务差异",
            "cta_hint": "评论区留“对比”发你判断表",
            "tag_hint": "体验对比",
        },
        {
            "name": "本地服务",
            "scene_prefix": "同城服务看响应",
            "subject_hint": "本地门店值不值",
            "proof_hint": "到店沟通和售后响应",
            "cta_hint": "私信“小区名”发你本地方案",
            "tag_hint": "本地服务",
        },
        {
            "name": "案例证明",
            "scene_prefix": "先看真实案例",
            "subject_hint": "案例怎么辨真假",
            "proof_hint": "前后对比和真实反馈",
            "cta_hint": "评论区留“案例”发你参考图",
            "tag_hint": "真实案例",
        },
        {
            "name": "决策建议",
            "scene_prefix": "下单前最怕选错",
            "subject_hint": "选择顺序怎么排",
            "proof_hint": "需求优先级和决策边界",
            "cta_hint": "私信“方案”发你判断清单",
            "tag_hint": "决策建议",
        },
    ]

    def generate_seed_matrix(self, keyword: str) -> dict[str, list[str]]:
        normalized = keyword.strip() or "同城门店"
        scene = [f"{normalized}同城踩坑实录", f"{normalized}到店前必看", *self.DEFAULT_SCENE[:3]]
        subject = [
            f"{normalized}怎么选",
            f"{normalized}价格差在哪",
            f"{normalized}避坑指南",
            f"同城{normalized}真实对比",
            f"{normalized}实体店值不值",
        ]
        suffix = [f"{normalized}{item}" for item in self.DEFAULT_SUFFIX]
        advantage = [
            f"{normalized}能现场体验",
            f"{normalized}方案更透明",
            f"{normalized}交付更稳",
            *self.DEFAULT_ADVANTAGE[:2],
        ]
        call_to_action = [
            f"评论区留“{normalized}”发你清单",
            f"私信“{normalized}”发你报价模板",
            *self.DEFAULT_CTA[:3],
        ]
        return {
            "scene": scene[:5],
            "subject": subject[:5],
            "suffix": suffix[:5],
            "advantage": advantage[:5],
            "call_to_action": call_to_action[:5],
        }

    def generate_subtitle_script(self, keyword: str, matrix: dict[str, list[str]]) -> list[str]:
        scene = self._pick(matrix, "scene", fallback=f"{keyword or '同城内容'}先别急着下单")
        subject = self._pick(matrix, "subject", fallback=f"{keyword or '同城门店'}怎么选")
        advantage = self._pick(matrix, "advantage", fallback="实体到店看样更稳")
        cta = self._pick(matrix, "call_to_action", fallback="评论区留词，我把避坑清单发你")
        return [
            f"{scene}，{subject}",
            f"{advantage}，少走弯路更省心",
            cta,
        ]

    def generate_director_script_batch(
        self,
        keyword: str,
        matrix: dict[str, list[str]],
        *,
        city: str = "",
        zone_tag: str = "",
        video_duration_hint: int = 12,
        script_count: int = 6,
    ) -> dict[str, Any]:
        normalized_keyword = keyword.strip() or self._pick(matrix, "subject", fallback="同城门店")
        city_prefix = city.strip() or "同城"
        zone_label = zone_tag.strip()
        scene_list = matrix.get("scene") or [f"{city_prefix}{normalized_keyword}先别急着下单"]
        subject_list = matrix.get("subject") or [f"{city_prefix}{normalized_keyword}怎么选"]
        suffix_list = matrix.get("suffix") or ["选前必看"]
        advantage_list = matrix.get("advantage") or ["实体到店更容易看清真实差异"]
        cta_list = matrix.get("call_to_action") or ["评论区留词，我把避坑清单发你"]

        script_variants: list[dict[str, Any]] = []
        for index in range(script_count):
            angle = self.ANGLE_PROFILES[index % len(self.ANGLE_PROFILES)]
            scene = scene_list[index % len(scene_list)]
            subject = subject_list[index % len(subject_list)]
            suffix = suffix_list[index % len(suffix_list)]
            advantage = advantage_list[index % len(advantage_list)]
            cta = cta_list[index % len(cta_list)]
            duration = float(max(video_duration_hint, 10))
            angle_prefix = f"{city_prefix}{zone_label}{angle['scene_prefix']}" if zone_label else f"{city_prefix}{angle['scene_prefix']}"
            scene_hook = f"{scene}，{angle_prefix}"
            subject_hook = f"{subject}，{angle['subject_hint']}"
            local_pain_line = f"{city_prefix}{zone_label}用户先别只比低价，{subject_hook}，{suffix}"
            proof_line = f"{advantage}，重点看{angle['proof_hint']}，把流程、价格和服务边界问清楚"
            action_line = self._merge_cta(cta, str(angle["cta_hint"]))
            location_badge = f"{city_prefix}{zone_label}" if zone_label else city_prefix

            hook_end = min(2.2, duration * 0.22)
            highlight_end = min(duration * 0.42, duration - 5.5)
            proof_end = min(duration * 0.68, duration - 3.6)
            price_end = min(duration * 0.82, duration - 2.0)
            badge_start = max(price_end - 1.6, proof_end + 0.2)
            badge_end = min(duration - 1.6, badge_start + 1.6)
            cta_start = max(duration - 2.2, badge_end)

            subtitle_lines = [
                scene_hook,
                f"{advantage}，先看标准再决定",
                action_line,
            ]
            post_text = (
                f"{scene_hook}。\n"
                f"{local_pain_line}。\n"
                f"{proof_line}。\n"
                f"{action_line}"
            )
            seo_tags = self._build_tags(
                city=city_prefix,
                zone_tag=zone_label,
                keyword=normalized_keyword,
                subject=subject,
                angle_tag=str(angle["tag_hint"]),
            )
            timeline_script = [
                {"start_sec": 0.0, "end_sec": round(hook_end, 2), "action": "add_text_card", "content": scene_hook},
                {
                    "start_sec": round(hook_end, 2),
                    "end_sec": round(highlight_end, 2),
                    "action": "highlight_product",
                    "content": local_pain_line,
                },
                {
                    "start_sec": round(highlight_end, 2),
                    "end_sec": round(proof_end, 2),
                    "action": "add_subtitle",
                    "content": proof_line,
                },
                {
                    "start_sec": round(proof_end, 2),
                    "end_sec": round(price_end, 2),
                    "action": "add_price_hint",
                    "content": f"先看{angle['proof_hint']}，再问{angle['cta_hint']}",
                },
                {
                    "start_sec": round(badge_start, 2),
                    "end_sec": round(badge_end, 2),
                    "action": "add_location_badge",
                    "content": location_badge,
                },
                {
                    "start_sec": round(cta_start, 2),
                    "end_sec": round(duration, 2),
                    "action": "add_cta",
                    "content": action_line,
                },
            ]
            script_variants.append(
                {
                    "variant_id": f"variant_{index + 1:02d}",
                    "post_text": post_text,
                    "seo_tags": seo_tags,
                    "subtitle_text": "\n".join(subtitle_lines),
                    "timeline_script": timeline_script,
                }
            )

        return {
            "keyword": normalized_keyword,
            "city": city.strip(),
            "zone_tag": zone_label,
            "script_variants": script_variants,
        }

    def generate_persona_director_script_batch(
        self,
        keyword: str,
        matrix: dict[str, list[str]],
        *,
        account_personas: Sequence[dict[str, Any]],
        city: str = "",
        zone_tag: str = "",
        video_duration_hint: int = 12,
        target_platform: str = "douyin",
        content_type: str = "short_video_script",
    ) -> dict[str, Any]:
        base_batch = self.generate_director_script_batch(
            keyword,
            matrix,
            city=city,
            zone_tag=zone_tag,
            video_duration_hint=video_duration_hint,
            script_count=max(len(account_personas), 1),
        )
        base_variants = base_batch["script_variants"] or []
        script_variants: list[dict[str, Any]] = []

        for index, account_profile in enumerate(account_personas):
            persona = self._normalize_persona_config(account_profile.get("persona_config"))
            role_identity = persona["role_identity"] or "同城实体店主"
            speaking_tone = persona["speaking_tone"] or "真诚、接地气、口语化"
            catchphrase = persona["catchphrase"]
            visual_style = persona["visual_style"] or "default"
            industry_type = persona["industry_type"] or keyword.strip() or "本地生活服务"
            target_audience = persona["target_audience"] or "同城潜在客户"
            store_features = persona["store_features"] or "可到店沟通、真实案例、响应及时"
            source_variant = dict(base_variants[index % len(base_variants)]) if base_variants else {
                "variant_id": f"variant_{index + 1:02d}",
                "post_text": keyword.strip() or "本地内容",
                "seo_tags": [keyword.strip() or "同城内容"],
                "subtitle_text": keyword.strip() or "本地内容",
                "timeline_script": [],
            }
            post_text = self._apply_persona_voice(
                source_variant.get("post_text", ""),
                role_identity=role_identity,
                speaking_tone=speaking_tone,
                catchphrase=catchphrase,
                visual_style=visual_style,
                industry_type=industry_type,
                target_audience=target_audience,
                store_features=store_features,
            )
            subtitle_text = self._apply_persona_voice(
                source_variant.get("subtitle_text", ""),
                role_identity=role_identity,
                speaking_tone=speaking_tone,
                catchphrase=catchphrase,
                visual_style=visual_style,
                industry_type=industry_type,
                target_audience=target_audience,
                store_features=store_features,
            )
            timeline_script = [
                {
                    **dict(item),
                    "content": self._apply_persona_timeline_line(
                        str(dict(item).get("content", "")),
                        role_identity=role_identity,
                        speaking_tone=speaking_tone,
                        catchphrase=catchphrase,
                        visual_style=visual_style,
                        industry_type=industry_type,
                        target_audience=target_audience,
                        store_features=store_features,
                        action=str(dict(item).get("action", "")),
                    ),
                }
                for item in source_variant.get("timeline_script", [])
            ]
            script_variants.append(
                {
                    "variant_id": f"variant_{index + 1:02d}",
                    "account_id": int(account_profile["account_id"]),
                    "post_text": post_text,
                    "seo_tags": self._build_persona_tags(
                        base_tags=source_variant.get("seo_tags", []),
                        role_identity=role_identity,
                    ),
                    "subtitle_text": subtitle_text,
                    "timeline_script": timeline_script,
                }
            )

        return {
            "keyword": base_batch["keyword"],
            "city": base_batch["city"],
            "zone_tag": base_batch["zone_tag"],
            "script_variants": script_variants,
        }

    def generate_director_script(
        self,
        keyword: str,
        matrix: dict[str, list[str]],
        *,
        city: str = "",
        zone_tag: str = "",
        video_duration_hint: int = 12,
    ) -> dict[str, Any]:
        batch = self.generate_director_script_batch(
            keyword,
            matrix,
            city=city,
            zone_tag=zone_tag,
            video_duration_hint=video_duration_hint,
            script_count=1,
        )
        first_variant = batch["script_variants"][0]
        return {
            **batch,
            "post_text": first_variant["post_text"],
            "seo_tags": list(first_variant["seo_tags"]),
            "subtitle_text": first_variant.get("subtitle_text", ""),
            "timeline_script": list(first_variant["timeline_script"]),
        }

    @staticmethod
    def _merge_cta(primary: str, fallback: str) -> str:
        primary = primary.strip()
        fallback = fallback.strip()
        if not primary:
            return fallback
        if fallback in primary:
            return primary
        return f"{primary}，{fallback}"

    @staticmethod
    def _build_tags(*, city: str, zone_tag: str, keyword: str, subject: str, angle_tag: str) -> list[str]:
        candidates = [city, zone_tag, keyword, subject, angle_tag]
        normalized: list[str] = []
        seen: set[str] = set()
        for raw in candidates:
            tag = str(raw).replace("#", "").replace(" ", "").strip()
            if not tag or tag in seen:
                continue
            seen.add(tag)
            normalized.append(tag[:24])
        return normalized[:5]

    @staticmethod
    def _pick(matrix: dict[str, list[str]], key: str, *, fallback: str) -> str:
        items = [str(item).strip() for item in matrix.get(key, []) if str(item).strip()]
        return items[0] if items else fallback

    @staticmethod
    def _normalize_persona_config(persona_config: Any) -> dict[str, str]:
        normalized = {
            "role_identity": "",
            "speaking_tone": "",
            "visual_style": "default",
            "catchphrase": "",
            "industry_type": "",
            "target_audience": "",
            "store_features": "",
        }
        if not isinstance(persona_config, dict):
            return normalized
        for key in normalized:
            value = str(persona_config.get(key, "") or "").strip()
            normalized[key] = value or normalized[key]
        return normalized

    @staticmethod
    def _build_persona_tags(*, base_tags: list[str] | tuple[str, ...], role_identity: str) -> list[str]:
        normalized: list[str] = []
        seen: set[str] = set()
        for raw in [*base_tags, role_identity]:
            tag = str(raw).replace("#", "").replace(" ", "").strip()
            if not tag or tag in seen:
                continue
            seen.add(tag)
            normalized.append(tag[:24])
        return normalized[:6]

    @staticmethod
    def _apply_persona_voice(
        text: str,
        *,
        role_identity: str,
        speaking_tone: str,
        catchphrase: str,
        visual_style: str,
        industry_type: str,
        target_audience: str,
        store_features: str,
    ) -> str:
        # [Fix] 剥离了单一行业硬编码，实现 SaaS 通用化。
        prefix = FissionCopilot._resolve_tone_prefix(speaking_tone)
        lines = [line.strip() for line in str(text).replace("\r", "").split("\n") if line.strip()]
        if not lines:
            lines = [role_identity]
        visual_hint = FissionCopilot._resolve_visual_style_hint(visual_style)
        context_hint = FissionCopilot._build_persona_context_hint(
            industry_type=industry_type,
            target_audience=target_audience,
            store_features=store_features,
        )
        first_line = FissionCopilot._enforce_persona_opening(
            f"{role_identity}{prefix}{lines[0]}".strip(),
            catchphrase=catchphrase,
        )
        if visual_hint and visual_hint not in first_line:
            first_line = f"{first_line}，{visual_hint}"
        if context_hint and context_hint not in first_line:
            first_line = f"{first_line}，{context_hint}"
        lines[0] = first_line
        if catchphrase and not any(catchphrase in line for line in lines):
            lines[-1] = f"{lines[-1]} {catchphrase}".strip()
        return "\n".join(lines)

    @staticmethod
    def _apply_persona_timeline_line(
        text: str,
        *,
        role_identity: str,
        speaking_tone: str,
        catchphrase: str,
        visual_style: str,
        industry_type: str,
        target_audience: str,
        store_features: str,
        action: str,
    ) -> str:
        normalized = str(text).strip()
        if not normalized:
            return role_identity
        visual_hint = FissionCopilot._resolve_visual_style_hint(visual_style)
        context_hint = FissionCopilot._build_persona_context_hint(
            industry_type=industry_type,
            target_audience=target_audience,
            store_features=store_features,
        )
        if action == "add_text_card":
            line = FissionCopilot._enforce_persona_opening(
                f"{role_identity}{FissionCopilot._resolve_tone_prefix(speaking_tone)}{normalized}",
                catchphrase=catchphrase,
            )
            if visual_hint and visual_hint not in line:
                line = f"{line}，{visual_hint}"
            if context_hint and context_hint not in line:
                line = f"{line}，{context_hint}"
            return line
        if action in {"highlight_product", "add_price_hint", "add_location_badge"} and visual_hint:
            return f"{normalized}，{visual_hint}".strip()
        if action == "add_cta" and catchphrase:
            return f"{normalized} {catchphrase}".strip()
        return normalized

    @staticmethod
    def _enforce_persona_opening(text: str, *, catchphrase: str) -> str:
        line = str(text).strip()
        if not catchphrase:
            return line
        return line if catchphrase in line else f"{catchphrase}，{line}"

    @staticmethod
    def _resolve_tone_prefix(speaking_tone: str) -> str:
        tone = str(speaking_tone).strip()
        if not tone:
            return "提醒："
        lowered = tone.lower()
        if "直" in tone or "sharp" in lowered:
            return "直说："
        if "温" in tone or "gentle" in lowered:
            return "建议："
        if "专" in tone or "professional" in lowered:
            return "提醒："
        return "视角："

    @staticmethod
    def _resolve_visual_style_hint(visual_style: str) -> str:
        style = str(visual_style).strip().lower()
        if not style or style == "default":
            return "同城现场感镜头"
        if "expert" in style or "专业" in style:
            return "专业讲解镜头"
        if "calm" in style or "静" in style:
            return "静雅细节镜头"
        if "warm" in style or "亲和" in style:
            return "亲和服务镜头"
        if "shop" in style or "门店" in style:
            return "门店实景带看镜头"
        return f"{visual_style}风格镜头"

    @staticmethod
    def _build_persona_context_hint(*, industry_type: str, target_audience: str, store_features: str) -> str:
        parts = [
            f"行业：{industry_type}" if industry_type else "",
            f"面向：{target_audience}" if target_audience else "",
            f"特色：{store_features}" if store_features else "",
        ]
        return "，".join(part for part in parts if part)
