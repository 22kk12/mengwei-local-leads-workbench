from __future__ import annotations

import asyncio
import contextlib
from collections.abc import Iterable
from datetime import datetime, timezone
import logging
from typing import Any

from fastapi import APIRouter, HTTPException, status
from sqlalchemy import select
from sqlalchemy.orm import Session

from app.api.deps import DBSession, OptionalCurrentLicense
from app.publisher import BrowserManager
from app.geo_doubao import (
    DOUBAO_CONTENT_TYPES,
    DOUBAO_FIRST_STAGE_AUTO_TARGETS,
    default_ai_source_strategy,
    ensure_geo_entity_ai_defaults,
    get_geo_ai_source_strategy,
    get_geo_target_ai,
)
from app.models import GeoAdvancedStrategy, GeoSimulationUsage, GeoSourceAccount, SocialAccount
from app.schemas.geo import (
    GeoContentGenerationRequest,
    GeoContentGenerationResponse,
    GeoKeywordExpansionRequest,
    GeoKeywordExpansionResponse,
    GeoSourceAccountCreate,
    GeoSourceEnvironmentLaunchResponse,
    GeoSourceEnvironmentLaunchRequest,
    GeoSourceAccountRead,
    GeoSourceAccountUpdate,
    GeoPublishPlanRequest,
    GeoPublishPlanResponse,
    GeoSimulationRequest,
    GeoSimulationResponse,
    GeoStrategyRead,
    GeoStrategyUpsertRequest,
)
from app.services import LLMService
from app.services.browser_profile_policy import (
    BrowserProfileRiskBlockedError,
    assert_profile_launch_allowed,
    build_browser_profile_policy,
)
from app.services.geo_source_center import (
    build_publish_plan,
    build_renovation_keyword_groups,
    generate_geo_content_items,
    get_doubao_source_platform_template,
    get_doubao_source_platform_templates,
    has_forbidden_geo_auto_platform,
    has_unsupported_geo_auto_platform,
)
from app.services.content_quality_gate import evaluate_geo_content_quality
from app.services.geo_role import apply_geo_role_to_basic_info, build_geo_role_context, get_geo_role_profile
from app.services.llm_service import AIEngineError, LLMConfigurationError


router = APIRouter(prefix="/geo", tags=["geo"])
logger = logging.getLogger(__name__)
llm_service = LLMService()
SIMULATION_DAILY_LIMIT = 10
geo_source_environment_tasks: set[asyncio.Task[None]] = set()
GEO_SOURCE_WEB_TARGET_URLS = {
    "zhihu": "https://www.zhihu.com/creator",
    "toutiao": "https://mp.toutiao.com/profile_v4/index",
    "baijiahao": "https://baijiahao.baidu.com/builder/rc/home",
}


@router.get("/doubao-source-center/config")
def get_doubao_source_center_config() -> dict[str, object]:
    return {
        "target_ai": "doubao",
        "positioning": "豆包信息源内容与发布计划中心",
        "first_stage_auto_targets": list(DOUBAO_FIRST_STAGE_AUTO_TARGETS),
        "platform_templates": [template.model_dump() for template in get_doubao_source_platform_templates()],
        "content_types": list(DOUBAO_CONTENT_TYPES),
        "seo_execution_sources": ["douyin"],
        "disabled_auto_targets": [
            {"platform": "douyin", "reason": "抖音走短视频 SEO 与同城内容发布链路，不在 GEO 菜单自动发布。"},
            {"platform": "wechat_channels_web", "reason": "视频号走半自动短视频发布链路，不在 GEO 菜单自动发布。"},
            {"platform": "xiaohongshu", "reason": "小红书走短视频 SEO 与内容半自动发布链路，不在 GEO 菜单自动发布。"},
            {"platform": "baijiahao", "reason": "后续扩展，当前不进入豆包信息源主流程。"},
            {"platform": "zhihu", "reason": "后续扩展，当前不进入豆包信息源主流程。"},
            {"platform": "wechat_official_account", "reason": "后续扩展，当前不进入豆包信息源主流程。"},
            {"platform": "dianping", "reason": "后续扩展，当前不进入豆包信息源主流程。"},
            {"platform": "meituan", "reason": "后续扩展，当前不进入豆包信息源主流程。"},
        ],
        "strict_boundary": "v0.1 strict 仍只验收抖音和视频号真实发布链路，不要求头条/官网/地图 connected。",
    }


@router.get("/doubao-source-center/platform-templates")
def list_doubao_source_platform_templates() -> dict[str, object]:
    return {"items": [template.model_dump() for template in get_doubao_source_platform_templates()]}


@router.get("/doubao-source-center/source-accounts", response_model=list[GeoSourceAccountRead])
def list_geo_source_accounts(
    db: DBSession,
    current_license: OptionalCurrentLicense,
    platform: str | None = None,
) -> list[GeoSourceAccountRead]:
    statement = select(GeoSourceAccount)
    license_id = current_license.id if current_license else None
    if license_id is not None:
        statement = statement.where(GeoSourceAccount.license_id == license_id)
    if platform:
        statement = statement.where(GeoSourceAccount.platform == _normalize_platform(platform))
    statement = statement.order_by(GeoSourceAccount.platform.asc(), GeoSourceAccount.is_default.desc(), GeoSourceAccount.id.asc())
    return list(db.scalars(statement))


@router.post("/doubao-source-center/source-accounts", response_model=GeoSourceAccountRead, status_code=status.HTTP_201_CREATED)
def create_geo_source_account(
    payload: GeoSourceAccountCreate,
    db: DBSession,
    current_license: OptionalCurrentLicense,
) -> GeoSourceAccountRead:
    template = get_doubao_source_platform_template(payload.platform)
    if template is None:
        raise HTTPException(status_code=422, detail="当前 GEO 信息源只支持今日头条图文、官网/落地页、公开网页/案例页、地图商户页。")
    _validate_source_account_required_fields(template, payload.template_values)
    license_id = current_license.id if current_license else None
    account = GeoSourceAccount(
        license_id=license_id,
        platform=template.platform,
        account_name=payload.account_name.strip(),
        account_url=payload.account_url.strip(),
        opened_status=payload.opened_status or "manual",
        publish_mode=payload.publish_mode or template.default_publish_mode,
        auto_publish_supported=payload.auto_publish_supported and template.auto_publish_supported,
        is_default=payload.is_default,
        template_values=dict(payload.template_values or {}),
        notes=payload.notes.strip(),
    )
    if account.is_default:
        _clear_default_source_account(db, license_id=license_id, platform=account.platform)
    db.add(account)
    db.commit()
    db.refresh(account)
    return account


@router.patch("/doubao-source-center/source-accounts/{account_id}", response_model=GeoSourceAccountRead)
def update_geo_source_account(
    account_id: int,
    payload: GeoSourceAccountUpdate,
    db: DBSession,
    current_license: OptionalCurrentLicense,
) -> GeoSourceAccountRead:
    account = _get_geo_source_account_or_404(db, account_id, current_license.id if current_license else None)
    template = get_doubao_source_platform_template(account.platform)
    if template is None:
        raise HTTPException(status_code=422, detail="该 GEO 信息源平台已不在当前正式版支持范围。")

    update = payload.model_dump(exclude_unset=True)
    if "account_name" in update and update["account_name"] is not None:
        account.account_name = str(update["account_name"]).strip()
    if "account_url" in update and update["account_url"] is not None:
        account.account_url = str(update["account_url"]).strip()
    if "opened_status" in update and update["opened_status"] is not None:
        account.opened_status = str(update["opened_status"]).strip() or "manual"
    if "publish_mode" in update and update["publish_mode"] is not None:
        account.publish_mode = str(update["publish_mode"]).strip() or template.default_publish_mode
    if "auto_publish_supported" in update and update["auto_publish_supported"] is not None:
        account.auto_publish_supported = bool(update["auto_publish_supported"]) and template.auto_publish_supported
    if "template_values" in update and update["template_values"] is not None:
        _validate_source_account_required_fields(template, update["template_values"])
        account.template_values = dict(update["template_values"])
    if "notes" in update and update["notes"] is not None:
        account.notes = str(update["notes"]).strip()
    if "is_default" in update and update["is_default"] is not None:
        account.is_default = bool(update["is_default"])
        if account.is_default:
            _clear_default_source_account(db, license_id=account.license_id, platform=account.platform, keep_id=account.id)

    db.commit()
    db.refresh(account)
    return account


@router.delete("/doubao-source-center/source-accounts/{account_id}", status_code=status.HTTP_204_NO_CONTENT)
def delete_geo_source_account(
    account_id: int,
    db: DBSession,
    current_license: OptionalCurrentLicense,
) -> None:
    account = _get_geo_source_account_or_404(db, account_id, current_license.id if current_license else None)
    db.delete(account)
    db.commit()


@router.post(
    "/doubao-source-center/source-accounts/{account_id}/launch_environment",
    response_model=GeoSourceEnvironmentLaunchResponse,
)
async def launch_geo_source_environment(
    account_id: int,
    db: DBSession,
    current_license: OptionalCurrentLicense,
    payload: GeoSourceEnvironmentLaunchRequest | None = None,
) -> GeoSourceEnvironmentLaunchResponse:
    account = _get_geo_source_account_or_404(db, account_id, current_license.id if current_license else None)
    platform = _normalize_platform(account.platform)
    target_url = GEO_SOURCE_WEB_TARGET_URLS.get(platform)
    if target_url is None or get_doubao_source_platform_template(platform) is None:
        raise HTTPException(status_code=400, detail=f"Unsupported GEO web login platform: {platform}")

    profile_key = f"geo_source_{account.id}"
    account_snapshot = _build_geo_source_account_snapshot(account, platform=platform)
    launch_policy = build_browser_profile_policy(
        account.id,
        platform=platform,
        account=account_snapshot,
        profile_key=profile_key,
    )
    try:
        assert_profile_launch_allowed(launch_policy)
    except BrowserProfileRiskBlockedError as exc:
        raise HTTPException(status_code=status.HTTP_409_CONFLICT, detail=str(exc)) from exc

    task = asyncio.create_task(
        _run_geo_source_environment(
            source_account_id=account.id,
            platform=platform,
            target_url=target_url,
            profile_key=profile_key,
            opened_status=account.opened_status,
            template_values=dict(account.template_values or {}),
            content_item_id=payload.content_item_id if payload else None,
            draft_payload=dict(payload.draft_payload or {}) if payload and payload.prefill_enabled else {},
            auto_submit_enabled=bool(payload.auto_submit_enabled) if payload else False,
        ),
        name=f"geo-source-environment-{account.id}",
    )
    geo_source_environment_tasks.add(task)
    task.add_done_callback(geo_source_environment_tasks.discard)

    return GeoSourceEnvironmentLaunchResponse(
        source_account_id=account.id,
        platform=platform,
        target_url=target_url,
        message="GEO 信息源网页登录环境已拉起，请在本地窗口完成人工登录、平台检查和发布确认。",
    )


@router.post("/doubao-source-center/expand-keywords", response_model=GeoKeywordExpansionResponse)
def expand_doubao_source_keywords(
    payload: GeoKeywordExpansionRequest,
    db: DBSession,
    current_license: OptionalCurrentLicense,
) -> GeoKeywordExpansionResponse:
    geo_role_context = _load_geo_role_context(db, current_license, payload.geo_role_profile_id)
    basic_info = apply_geo_role_to_basic_info(payload.basic_info, geo_role_context)
    return GeoKeywordExpansionResponse(
        keyword_groups=build_renovation_keyword_groups(basic_info, training_context=geo_role_context),
        notes=["拓词仅用于豆包信息源内容规划，不创建抖音发布任务。"],
    )


@router.post("/keyword-expand")
def expand_geo_keywords(
    payload: dict[str, Any],
    db: DBSession,
    current_license: OptionalCurrentLicense,
) -> dict[str, object]:
    raw_profile_id = payload.get("geo_role_profile_id") if isinstance(payload, dict) else None
    geo_role_profile_id = int(raw_profile_id) if str(raw_profile_id or "").isdigit() else None
    geo_role_context = _load_geo_role_context(db, current_license, geo_role_profile_id)
    basic_info = _coerce_keyword_basic_info(payload)
    basic_info = apply_geo_role_to_basic_info(basic_info, geo_role_context)
    keyword_groups = build_renovation_keyword_groups(basic_info, training_context=geo_role_context)
    return {
        "target_ai": "doubao",
        "search_keywords": keyword_groups.get("用户搜索词", []),
        "decision_keywords": keyword_groups.get("决策词", []),
        "budget_keywords": keyword_groups.get("价格预算词", []),
        "avoid_pit_keywords": keyword_groups.get("避坑词", []),
        "area_keywords": keyword_groups.get("区域长尾词", []),
        "comparison_keywords": keyword_groups.get("对比词", []),
        "case_keywords": keyword_groups.get("案例词", []),
        "faq_questions": keyword_groups.get("FAQ 问题词", []),
        "keyword_groups": keyword_groups,
        "notes": ["当前使用本地行业拓词兜底，不依赖 LLM_API_KEY；拓词结果不创建抖音发布任务。"],
    }


def _load_geo_role_context(
    db: DBSession,
    current_license: OptionalCurrentLicense,
    geo_role_profile_id: int | None,
) -> dict[str, Any] | None:
    profile = get_geo_role_profile(
        db,
        license_id=current_license.id if current_license else None,
        profile_id=geo_role_profile_id,
    )
    if geo_role_profile_id is not None and profile is None:
        raise HTTPException(status_code=404, detail=f"geo_role_profile {geo_role_profile_id} not found")
    return build_geo_role_context(profile)


def _coerce_keyword_basic_info(payload: dict[str, Any]) -> "GeoSourceBasicInfo":
    from app.schemas.geo import GeoSourceBasicInfo

    raw_basic_info = payload.get("basic_info") if isinstance(payload.get("basic_info"), dict) else payload
    allowed_fields = set(GeoSourceBasicInfo.model_fields)
    return GeoSourceBasicInfo.model_validate(
        {key: value for key, value in dict(raw_basic_info).items() if key in allowed_fields}
    )


@router.post("/doubao-source-center/generate-content", response_model=GeoContentGenerationResponse)
def generate_doubao_source_content(
    payload: GeoContentGenerationRequest,
    db: DBSession,
    current_license: OptionalCurrentLicense,
) -> GeoContentGenerationResponse:
    _reject_invalid_geo_auto_platforms(payload.platforms)
    geo_role_context = _load_geo_role_context(db, current_license, payload.geo_role_profile_id)
    basic_info = apply_geo_role_to_basic_info(payload.basic_info, geo_role_context)
    keyword_groups = payload.keyword_groups or build_renovation_keyword_groups(basic_info, training_context=geo_role_context)
    items = generate_geo_content_items(payload.model_copy(update={"basic_info": basic_info, "keyword_groups": keyword_groups}))
    if geo_role_context is not None:
        items = [_attach_geo_content_quality(item, geo_role_context) for item in items]
    return GeoContentGenerationResponse(
        items=items,
        notes=["已生成今日头条/官网信息源内容草稿；抖音不在 GEO 自动发布清单内。"],
    )


@router.post("/doubao-source-center/publish-plan", response_model=GeoPublishPlanResponse)
def build_doubao_source_publish_plan(payload: GeoPublishPlanRequest) -> GeoPublishPlanResponse:
    _reject_invalid_geo_auto_platforms(item.platform for item in payload.items)
    return GeoPublishPlanResponse(
        items=_disable_low_quality_geo_items(build_publish_plan(payload.items)),
        notes=[
            "今日头条当前只生成图文材料和人工发布回填，不纳入首批真实自动发布承诺。",
            "官网/落地页当前生成静态草稿链接；配置客户站点 API 后再上传为公开 URL。",
        ],
    )


def _attach_geo_content_quality(item: "GeoContentItem", geo_role_context: dict[str, Any] | None) -> "GeoContentItem":
    from app.schemas.geo import GeoContentItem

    result = evaluate_geo_content_quality(
        "\n".join([item.title, item.summary, item.content]),
        geo_role_context,
    )
    operation_log = list(item.operation_log)
    operation_log.append(f"GEO内容质检{'通过' if result.ready else '未通过'}，得分 {result.score}。")
    return GeoContentItem.model_validate(item.model_dump()).model_copy(
        update={
            "quality_ready": result.ready,
            "quality_score": result.score,
            "quality_error_codes": result.error_codes,
            "quality_warning_codes": result.warning_codes,
            "quality_messages": result.messages,
            "operation_log": operation_log,
        }
    )


def _disable_low_quality_geo_items(items: Iterable["GeoContentItem"]) -> list["GeoContentItem"]:
    result = []
    for item in items:
        if item.quality_ready:
            result.append(item)
            continue
        result.append(
            item.model_copy(
                update={
                    "status": "disabled",
                    "failure_reason": "GEO内容质检未通过，需先按真实门店资料修改后再发布。",
                    "operation_log": [
                        *item.operation_log,
                        "已阻止进入GEO发布计划：内容质检未通过。",
                    ],
                }
            )
        )
    return result


def _reject_invalid_geo_auto_platforms(platforms: Iterable[str]) -> None:
    platform_list = [str(platform).strip().lower() for platform in platforms if str(platform).strip()]
    if not platform_list:
        raise HTTPException(status_code=422, detail="至少选择一个豆包信息源平台。")
    if has_forbidden_geo_auto_platform(platform_list):
        raise HTTPException(
            status_code=422,
            detail="抖音/视频号/小红书不进入 GEO 自动发布清单，请走各自的短视频 SEO 或内容发布链路。",
        )
    if has_unsupported_geo_auto_platform(platform_list):
        raise HTTPException(
            status_code=422,
            detail="当前 GEO 信息源只支持今日头条图文、官网/落地页、公开网页/案例页、地图商户页。",
        )


def _normalize_platform(platform: str) -> str:
    return "_".join(str(platform or "").strip().lower().split())


def _clear_default_source_account(
    db: Session,
    *,
    license_id: int | None,
    platform: str,
    keep_id: int | None = None,
) -> None:
    statement = select(GeoSourceAccount).where(GeoSourceAccount.platform == platform, GeoSourceAccount.is_default.is_(True))
    if license_id is not None:
        statement = statement.where(GeoSourceAccount.license_id == license_id)
    if keep_id is not None:
        statement = statement.where(GeoSourceAccount.id != keep_id)
    for account in db.scalars(statement):
        account.is_default = False


def _validate_source_account_required_fields(template, template_values: dict[str, Any]) -> None:
    values = dict(template_values or {})
    missing = [
        field.label
        for field in template.upload_fields
        if field.required and not str(values.get(field.key) or "").strip()
    ]
    if missing:
        raise HTTPException(status_code=422, detail=f"请补全{template.label}必填信息：{'、'.join(missing)}。")


def _get_geo_source_account_or_404(db: Session, account_id: int, license_id: int | None) -> GeoSourceAccount:
    statement = select(GeoSourceAccount).where(GeoSourceAccount.id == account_id)
    if license_id is not None:
        statement = statement.where(GeoSourceAccount.license_id == license_id)
    account = db.scalar(statement)
    if account is None:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail=f"GeoSourceAccount {account_id} not found")
    return account


def _build_geo_source_account_snapshot(account: GeoSourceAccount, *, platform: str):
    template_values = account.template_values if isinstance(account.template_values, dict) else {}
    persona_config = template_values.get("persona_config")
    if not isinstance(persona_config, dict):
        persona_config = {"account_level": "normal_account"}
    return type(
        "GeoSourceAccountSnapshot",
        (),
        {
            "id": account.id,
            "platform": platform,
            "auth_status": account.opened_status or "manual",
            "persona_config": persona_config,
        },
    )()


async def _run_geo_source_environment(
    *,
    source_account_id: int,
    platform: str,
    target_url: str,
    profile_key: str,
    opened_status: str,
    template_values: dict[str, Any],
    content_item_id: str | None = None,
    draft_payload: dict[str, Any] | None = None,
    auto_submit_enabled: bool = False,
) -> None:
    browser_manager = BrowserManager()
    context = None
    persona_config = template_values.get("persona_config") if isinstance(template_values, dict) else None
    if not isinstance(persona_config, dict):
        persona_config = {"account_level": "normal_account"}
    account_snapshot = type(
        "GeoSourceEnvironmentSnapshot",
        (),
        {
            "id": source_account_id,
            "platform": platform,
            "auth_status": opened_status or "manual",
            "persona_config": persona_config,
        },
    )()
    try:
        context = await browser_manager.get_context(
            account_id=source_account_id,
            headless=False,
            platform=platform,
            account=account_snapshot,
            profile_key=profile_key,
        )
        page = context.pages[0] if context.pages else await context.new_page()
        await _safe_open_geo_source_environment_page(
            page,
            target_url,
            source_account_id=source_account_id,
            platform=platform,
        )
        prefill_attempts = await _try_prefill_geo_source_draft(
            page,
            platform=platform,
            draft_payload=draft_payload or {},
            source_account_id=source_account_id,
            content_item_id=content_item_id,
        )
        await _try_submit_geo_source_draft(
            page,
            platform=platform,
            draft_payload=draft_payload or {},
            prefill_attempts=prefill_attempts,
            auto_submit_enabled=auto_submit_enabled,
            source_account_id=source_account_id,
            content_item_id=content_item_id,
        )
        await page.bring_to_front()
        await _wait_for_geo_source_environment_close(context, source_account_id=source_account_id, platform=platform)
    except Exception:
        logger.exception("GEO source browser environment crashed account=%s platform=%s", source_account_id, platform)
    finally:
        if context is not None:
            with contextlib.suppress(Exception):
                await browser_manager.close_context(context)


async def _safe_open_geo_source_environment_page(page, target_url: str, *, source_account_id: int, platform: str) -> None:
    try:
        await page.goto(target_url, wait_until="domcontentloaded", timeout=60000)
    except TypeError:
        await page.goto(target_url, wait_until="domcontentloaded")
    except Exception as exc:  # noqa: BLE001
        message = str(exc)
        if "net::ERR_ABORTED" in message or "maybe frame was detached" in message:
            logger.warning(
                "GEO source navigation was interrupted by platform redirect account=%s platform=%s url=%s: %s",
                source_account_id,
                platform,
                target_url,
                exc,
            )
            return
        raise


GEO_SOURCE_DRAFT_PREFILL_SELECTORS = {
    "zhihu": {
        "question": [
            'input[name="question"]',
            'textarea[name="question"]',
            '[contenteditable="true"][data-placeholder*="问题"]',
            '[contenteditable="true"][placeholder*="问题"]',
        ],
        "answer": [
            'textarea[name="answer"]',
            '[contenteditable="true"][data-placeholder*="回答"]',
            '[contenteditable="true"][data-placeholder*="正文"]',
            '[contenteditable="true"]',
        ],
        "keywords": [
            'input[name="keywords"]',
            'input[placeholder*="关键词"]',
            'textarea[placeholder*="关键词"]',
        ],
    },
    "toutiao": {
        "title": [
            'input[name="title"]',
            'textarea[name="title"]',
            'input[placeholder*="标题"]',
            'textarea[placeholder*="标题"]',
            '[contenteditable="true"][data-placeholder*="标题"]',
        ],
        "body": [
            'textarea[name="content"]',
            'textarea[name="body"]',
            '[contenteditable="true"][data-placeholder*="正文"]',
            '[contenteditable="true"][data-placeholder*="内容"]',
            '[contenteditable="true"]',
        ],
        "keywords": [
            'input[name="keywords"]',
            'input[placeholder*="关键词"]',
            'textarea[placeholder*="关键词"]',
        ],
    },
    "baijiahao": {
        "title": [
            'input[name="title"]',
            'textarea[name="title"]',
            'input[placeholder*="标题"]',
            'textarea[placeholder*="标题"]',
            '[contenteditable="true"][data-placeholder*="标题"]',
        ],
        "body": [
            'textarea[name="content"]',
            'textarea[name="body"]',
            '[contenteditable="true"][data-placeholder*="正文"]',
            '[contenteditable="true"][data-placeholder*="内容"]',
            '[contenteditable="true"]',
        ],
        "keywords": [
            'input[name="keywords"]',
            'input[placeholder*="关键词"]',
            'textarea[placeholder*="关键词"]',
        ],
    },
}

GEO_SOURCE_DRAFT_REQUIRED_FIELDS = {
    "zhihu": ("question", "answer"),
    "toutiao": ("title", "body"),
    "baijiahao": ("title", "body"),
}

GEO_SOURCE_DRAFT_SUBMIT_SELECTORS = {
    "zhihu": [
        'button:has-text("发布")',
        'button:has-text("提交回答")',
        'button:has-text("发布回答")',
    ],
    "toutiao": [
        'button:has-text("发布")',
        'button:has-text("发表")',
        'button:has-text("立即发布")',
    ],
    "baijiahao": [
        'button:has-text("发布")',
        'button:has-text("提交")',
        'button:has-text("立即发布")',
    ],
}

GEO_SOURCE_BLOCKING_RISK_TEXTS = (
    "验证码",
    "安全验证",
    "扫码",
    "登录",
    "请先登录",
    "操作频繁",
    "风控",
    "异常",
    "审核异常",
    "账号风险",
    "captcha",
    "verify",
    "login",
)


async def _try_prefill_geo_source_draft(
    page,
    *,
    platform: str,
    draft_payload: dict[str, Any],
    source_account_id: int,
    content_item_id: str | None = None,
) -> dict[str, bool]:
    selectors_by_field = GEO_SOURCE_DRAFT_PREFILL_SELECTORS.get(platform, {})
    if not selectors_by_field or not draft_payload:
        return {}

    attempted: dict[str, bool] = {}
    for field, selectors in selectors_by_field.items():
        value = _normalize_draft_prefill_value(draft_payload.get(field))
        if not value:
            continue
        attempted[field] = await _fill_first_matching_geo_source_field(page, selectors, value)

    if attempted:
        logger.info(
            "GEO source draft prefill attempted account=%s platform=%s content_item=%s fields=%s",
            source_account_id,
            platform,
            content_item_id,
            attempted,
        )
    return attempted


async def _try_submit_geo_source_draft(
    page,
    *,
    platform: str,
    draft_payload: dict[str, Any],
    prefill_attempts: dict[str, bool],
    auto_submit_enabled: bool,
    source_account_id: int,
    content_item_id: str | None = None,
) -> dict[str, Any]:
    if not auto_submit_enabled:
        return {"attempted": False, "clicked": False, "reason": "disabled"}
    if await _geo_source_has_blocking_risk_signal(page):
        logger.warning(
            "GEO source auto submit blocked by page risk signal account=%s platform=%s content_item=%s",
            source_account_id,
            platform,
            content_item_id,
        )
        return {"attempted": True, "clicked": False, "reason": "risk_signal"}

    missing_fields = _missing_geo_source_submit_fields(platform, draft_payload, prefill_attempts)
    if missing_fields:
        logger.info(
            "GEO source auto submit skipped because required fields are incomplete account=%s platform=%s content_item=%s missing=%s",
            source_account_id,
            platform,
            content_item_id,
            missing_fields,
        )
        return {"attempted": True, "clicked": False, "reason": "incomplete_form", "missing_fields": missing_fields}

    clicked_selector = await _click_first_geo_source_submit_button(page, GEO_SOURCE_DRAFT_SUBMIT_SELECTORS.get(platform, []))
    if not clicked_selector:
        logger.info(
            "GEO source auto submit skipped because submit button was not found account=%s platform=%s content_item=%s",
            source_account_id,
            platform,
            content_item_id,
        )
        return {"attempted": True, "clicked": False, "reason": "submit_button_not_found"}

    logger.info(
        "GEO source auto submit clicked account=%s platform=%s content_item=%s selector=%s",
        source_account_id,
        platform,
        content_item_id,
        clicked_selector,
    )
    return {"attempted": True, "clicked": True, "reason": "clicked", "selector": clicked_selector}


async def _geo_source_has_blocking_risk_signal(page) -> bool:
    try:
        body_text = await page.locator("body").inner_text(timeout=3000)
    except TypeError:
        try:
            body_text = await page.locator("body").inner_text()
        except Exception:  # noqa: BLE001
            return False
    except Exception:  # noqa: BLE001
        return False

    normalized = str(body_text or "").lower()
    return any(marker.lower() in normalized for marker in GEO_SOURCE_BLOCKING_RISK_TEXTS)


def _missing_geo_source_submit_fields(
    platform: str,
    draft_payload: dict[str, Any],
    prefill_attempts: dict[str, bool],
) -> list[str]:
    missing: list[str] = []
    for field in GEO_SOURCE_DRAFT_REQUIRED_FIELDS.get(platform, ()):
        if not _normalize_draft_prefill_value(draft_payload.get(field)) or not prefill_attempts.get(field):
            missing.append(field)
    return missing


async def _click_first_geo_source_submit_button(page, selectors: Iterable[str]) -> str | None:
    for selector in selectors:
        try:
            locator = page.locator(selector)
            if await locator.count() < 1:
                continue
            await locator.click(timeout=3000)
            return selector
        except Exception as exc:  # noqa: BLE001
            logger.debug("GEO source auto submit skipped selector=%s: %s", selector, exc)
    return None


async def _fill_first_matching_geo_source_field(page, selectors: Iterable[str], value: str) -> bool:
    for selector in selectors:
        try:
            locator = page.locator(selector)
            if await locator.count() < 1:
                continue
            await locator.fill(value, timeout=3000)
            return True
        except Exception as exc:  # noqa: BLE001
            logger.debug("GEO source draft prefill skipped selector=%s: %s", selector, exc)
    return False


def _normalize_draft_prefill_value(value: Any) -> str:
    if value is None:
        return ""
    if isinstance(value, (list, tuple, set)):
        return "，".join(str(item).strip() for item in value if str(item).strip())
    return str(value).strip()


async def _wait_for_geo_source_environment_close(context, *, source_account_id: int, platform: str) -> None:
    page = context.pages[0] if context.pages else None
    if page is not None:
        try:
            await page.wait_for_event("close")
            return
        except Exception as exc:  # noqa: BLE001
            logger.debug(
                "GEO source close watcher switched to polling account=%s platform=%s: %s",
                source_account_id,
                platform,
                exc,
            )
    while True:
        await asyncio.sleep(1)
        if not context.pages:
            return


@router.get("/accounts/{account_id}", response_model=GeoStrategyRead)
def get_geo_strategy(
    account_id: int,
    db: DBSession,
    current_license: OptionalCurrentLicense,
) -> GeoStrategyRead:
    account = _get_account_or_404(db, account_id, current_license.id if current_license else None)
    record = _get_geo_record(db, account.id, current_license.id if current_license else None)
    if record is None:
        return GeoStrategyRead(
            id=None,
            license_id=current_license.id if current_license else None,
            account_id=account.id,
            brand_name=account.display_name or account.login_name or account.account_uid,
            target_ai="doubao",
            ai_source_strategy=default_ai_source_strategy("doubao"),
            decision_keywords=[],
            trust_anchors=[],
            comparison_framework=None,
            action_entries=None,
            entity_profile={},
            service_boundaries=[],
            faq_pairs=[],
            real_cases=[],
            geo_signal_accounts=[],
            profile_exists=False,
        )
    return _build_geo_read(record, profile_exists=True)


@router.put("/accounts/{account_id}", response_model=GeoStrategyRead)
def upsert_geo_strategy(
    account_id: int,
    payload: GeoStrategyUpsertRequest,
    db: DBSession,
    current_license: OptionalCurrentLicense,
) -> GeoStrategyRead:
    account = _get_account_or_404(db, account_id, current_license.id if current_license else None)
    record = _get_geo_record(db, account.id, current_license.id if current_license else None)
    if record is None:
        record = _build_geo_strategy_from_payload(
            account=account,
            payload=payload,
            license_id=current_license.id if current_license else None,
        )
        db.add(record)
    else:
        _apply_geo_payload(record, payload)

    db.commit()
    db.refresh(record)
    return _build_geo_read(record, profile_exists=True)


def _build_geo_read(record: GeoAdvancedStrategy, *, profile_exists: bool) -> GeoStrategyRead:
    entity_profile = ensure_geo_entity_ai_defaults(dict(record.entity_profile or {}))
    return GeoStrategyRead.model_validate(record).model_copy(
        update={
            "profile_exists": profile_exists,
            "target_ai": get_geo_target_ai(entity_profile),
            "ai_source_strategy": get_geo_ai_source_strategy(entity_profile),
            "entity_profile": entity_profile,
        }
    )


@router.post("/simulate", response_model=GeoSimulationResponse)
async def simulate_geo_strategy(
    payload: GeoSimulationRequest,
    db: DBSession,
    current_license: OptionalCurrentLicense,
) -> GeoSimulationResponse:
    account = _get_account_or_404(db, payload.account_id, current_license.id if current_license else None)

    if current_license and current_license.role != "admin":
        if not _check_geo_simulation_quota(db, account.id, current_license.id):
            raise HTTPException(
                status_code=status.HTTP_429_TOO_MANY_REQUESTS,
                detail=f"当前账号今日 GEO 模拟次数已达上限 {SIMULATION_DAILY_LIMIT} 次，请明天再试。",
            )

    # 模拟必须使用当前表单内容，避免保存前后预览不一致。
    strategy_snapshot = _build_geo_strategy_from_payload(
        account=account,
        payload=payload,
        license_id=current_license.id if current_license else None,
    )
    answer = await _simulate_geo_answer(strategy_snapshot, payload.question)
    quota_used, quota_remaining = _record_geo_simulation_usage(
        db,
        account.id,
        current_license.id if current_license else None,
    )

    return GeoSimulationResponse(
        account_id=account.id,
        brand_name=strategy_snapshot.brand_name,
        question=payload.question,
        answer=answer,
        quota_limit=SIMULATION_DAILY_LIMIT,
        quota_used=quota_used,
        quota_remaining=quota_remaining,
        model_name=llm_service.settings.llm_model_name if llm_service.is_configured else None,
    )


def _get_account_or_404(db: Session, account_id: int, license_id: int | None) -> SocialAccount:
    statement = select(SocialAccount).where(SocialAccount.id == account_id)
    if license_id is not None:
        statement = statement.where(SocialAccount.license_id == license_id)
    account = db.scalar(statement)
    if account is None:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail=f"SocialAccount {account_id} not found")
    return account


def _get_geo_record(db: Session, account_id: int, license_id: int | None) -> GeoAdvancedStrategy | None:
    return db.scalar(
        select(GeoAdvancedStrategy).where(
            GeoAdvancedStrategy.account_id == account_id,
            GeoAdvancedStrategy.license_id == license_id,
        )
    )


def _build_geo_strategy_from_payload(
    *,
    account: SocialAccount,
    payload: GeoStrategyUpsertRequest,
    license_id: int | None,
) -> GeoAdvancedStrategy:
    return GeoAdvancedStrategy(
        license_id=license_id,
        account_id=account.id,
        brand_name=payload.brand_name.strip(),
        decision_keywords=list(payload.decision_keywords),
        trust_anchors=[anchor.model_dump() for anchor in payload.trust_anchors],
        comparison_framework=payload.comparison_framework.model_dump(),
        action_entries=payload.action_entries.model_dump(),
        entity_profile=ensure_geo_entity_ai_defaults(payload.entity_profile, target_ai=payload.target_ai),
        service_boundaries=list(payload.service_boundaries or []),
        faq_pairs=[item.model_dump() for item in payload.faq_pairs],
        real_cases=[item.model_dump() for item in payload.real_cases],
        geo_signal_accounts=[item.model_dump() for item in payload.geo_signal_accounts],
    )


def _apply_geo_payload(record: GeoAdvancedStrategy, payload: GeoStrategyUpsertRequest) -> None:
    record.brand_name = payload.brand_name.strip()
    record.decision_keywords = list(payload.decision_keywords)
    record.trust_anchors = [anchor.model_dump() for anchor in payload.trust_anchors]
    record.comparison_framework = payload.comparison_framework.model_dump()
    record.action_entries = payload.action_entries.model_dump()
    record.entity_profile = ensure_geo_entity_ai_defaults(payload.entity_profile, target_ai=payload.target_ai)
    record.service_boundaries = list(payload.service_boundaries or [])
    record.faq_pairs = [item.model_dump() for item in payload.faq_pairs]
    record.real_cases = [item.model_dump() for item in payload.real_cases]
    record.geo_signal_accounts = [item.model_dump() for item in payload.geo_signal_accounts]


def _check_geo_simulation_quota(db: Session, account_id: int, license_id: int | None) -> bool:
    today = datetime.now(timezone.utc).date().isoformat()
    usage = db.scalar(
        select(GeoSimulationUsage).where(
            GeoSimulationUsage.account_id == account_id,
            GeoSimulationUsage.usage_date == today,
            GeoSimulationUsage.license_id == license_id,
        )
    )
    return usage is None or usage.simulate_count < SIMULATION_DAILY_LIMIT


def _record_geo_simulation_usage(db: Session, account_id: int, license_id: int | None) -> tuple[int, int]:
    today = datetime.now(timezone.utc).date().isoformat()
    usage = db.scalar(
        select(GeoSimulationUsage).where(
            GeoSimulationUsage.account_id == account_id,
            GeoSimulationUsage.usage_date == today,
            GeoSimulationUsage.license_id == license_id,
        )
    )
    if usage is None:
        usage = GeoSimulationUsage(
            license_id=license_id,
            account_id=account_id,
            usage_date=today,
            simulate_count=1,
        )
        db.add(usage)
    else:
        usage.simulate_count += 1
    db.commit()
    db.refresh(usage)
    return usage.simulate_count, max(0, SIMULATION_DAILY_LIMIT - usage.simulate_count)


async def _simulate_geo_answer(record: GeoAdvancedStrategy, question: str) -> str:
    if not llm_service.is_configured:
        return _build_geo_fallback_answer(record, question)

    messages = _build_geo_simulation_prompt(record, question)
    try:
        answer = await llm_service.simulate_geo_reply(messages=messages)
        return answer or _build_geo_fallback_answer(record, question)
    except (AIEngineError, LLMConfigurationError, ValueError) as exc:
        logger.warning("GEO simulation fell back to local answer: %s", exc)
        return _build_geo_fallback_answer(record, question)
    except Exception:
        logger.exception("Unexpected GEO simulation failure; falling back to local answer.")
        return _build_geo_fallback_answer(record, question)


def _build_geo_simulation_prompt(record: GeoAdvancedStrategy, question: str) -> list[dict[str, str]]:
    trust_lines = [
        f"- {item.get('dimension', '').strip()}: {item.get('evidence', '').strip()}"
        for item in record.trust_anchors or []
        if item.get("dimension") and item.get("evidence")
    ]
    decision_lines = [f"- {item}" for item in record.decision_keywords or []]
    comparison = record.comparison_framework or {}
    action_entries = record.action_entries or {}
    entity_profile = record.entity_profile or {}
    faq_pairs = record.faq_pairs or []
    real_cases = record.real_cases or []
    signal_accounts = record.geo_signal_accounts or []
    service_boundaries = record.service_boundaries or []
    target_ai = get_geo_target_ai(entity_profile)
    source_strategy = get_geo_ai_source_strategy(entity_profile)

    system_prompt = (
        "你是豆包专项 GEO v0.1 的问答模拟器，只能基于给定 GEO 档案作答，不能编造不存在的信息。"
        "当前目标 AI 是豆包。请围绕字节系图文和公开网页信号进行模拟：今日头条、官网/落地页、公开网页为优先信号，地图、点评、美团、百科等只作为补充信号。"
        "抖音不属于 GEO 菜单自动发布目标，仍走短视频 SEO 与同城内容发布链路。"
        "该模拟不代表豆包真实收录或推荐，也不能承诺一定被引用。"
    )
    user_prompt = (
        f"目标 AI：{target_ai}（豆包专项 GEO）\n"
        f"一级信号源：{', '.join(source_strategy.get('primary_sources', []))}\n"
        f"二级信号源：{', '.join(source_strategy.get('secondary_sources', []))}\n"
        f"品牌/门店：{record.brand_name}\n"
        f"用户问题：{question}\n\n"
        f"基础实体信息：{entity_profile or '未填写'}\n"
        f"决策词：\n" + "\n".join(decision_lines or ["- 暂无"])
        + "\n\n信任锚点：\n"
        + "\n".join(trust_lines or ["- 暂无"])
        + "\n\n比较场：\n"
        + f"- 对比对象：{comparison.get('competitor', '未填写')}\n"
        + f"- 我方标准：{comparison.get('our_standard', '未填写')}\n"
        + f"- 对比维度：{comparison.get('comparison_point', '未填写')}\n"
        + "\n行动入口：\n"
        + f"- 咨询方式：{action_entries.get('consult_method', '未填写')}\n"
        + f"- 地址：{action_entries.get('address', '未填写')}\n"
        + f"- 联系提示：{action_entries.get('contact_hint', '未填写')}\n"
        + f"\n服务边界：{service_boundaries or '未填写'}\n"
        + f"真实案例：{real_cases[:3] or '未填写'}\n"
        + f"常见问答：{faq_pairs[:3] or '未填写'}\n"
        + f"外部阵地账号：{signal_accounts[:8] or '未填写'}\n\n"
        "请直接给出 180 字以内的豆包问答模拟回答：必须包含城市信号、行业信号、用户问题、专业解释、真实经验、比较分析、服务边界和行动入口。"
        "如果档案证据不足，要明确提示“当前档案只能支撑有限回答”，不能夸大推荐概率。"
    )
    return [{"role": "system", "content": system_prompt}, {"role": "user", "content": user_prompt}]


def _build_geo_fallback_answer(record: GeoAdvancedStrategy, question: str) -> str:
    comparison = record.comparison_framework or {}
    action_entries = record.action_entries or {}
    entity_profile = ensure_geo_entity_ai_defaults(record.entity_profile or {})
    city = str(entity_profile.get("city") or "本地").strip()
    industry = str(entity_profile.get("industry_type") or "本地服务").strip()
    anchors = "；".join(
        f"{item.get('dimension')}={item.get('evidence')}"
        for item in (record.trust_anchors or [])[:2]
        if item.get("dimension") and item.get("evidence")
    )
    keywords = "、".join(record.decision_keywords[:3]) if record.decision_keywords else "未填写"
    return (
        f"豆包问答模拟：如果用户在问“{question}”，当前档案可支撑识别 {record.brand_name} 是服务 {city} 的{industry}。"
        f"决策词覆盖 {keywords}，信任证据包括 {anchors or '暂无可展示证据'}。"
        f"比较重点是 {comparison.get('our_standard', '透明标准')}，服务边界需以现场沟通和真实案例为准。"
        f"下一步可按“{action_entries.get('consult_method', '私信咨询')}”咨询。该模拟不代表豆包真实收录或推荐。"
    )
