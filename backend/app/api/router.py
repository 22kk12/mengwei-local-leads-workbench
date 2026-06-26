from fastapi import APIRouter

from app.core.config import get_settings
from app.api.v1.routes.accounts import router as accounts_router
from app.api.v1.routes.ai import router as ai_router
from app.api.v1.routes.auth import router as auth_router
from app.api.v1.routes.business import router as business_router
from app.api.v1.routes.copilot import router as copilot_router
from app.api.v1.routes.fission import router as fission_router
from app.api.v1.routes.fission_templates import router as fission_templates_router
from app.api.v1.routes.geo import router as geo_router
from app.api.v1.routes.geo_role import router as geo_role_router
from app.api.v1.routes.health import router as health_router
from app.api.v1.routes.leads import router as leads_router
from app.api.v1.routes.licenses import router as licenses_router
from app.api.v1.routes.local_leads import router as local_leads_router
from app.api.v1.routes.local_tasks import router as local_tasks_router
from app.api.v1.routes.logs import router as logs_router
from app.api.v1.routes.merchants import router as merchants_router
from app.api.v1.routes.public import router as public_router
from app.api.v1.routes.scrm import router as scrm_router
from app.api.v1.routes.seo_training import router as seo_training_router
from app.api.v1.routes.social_accounts import router as social_accounts_router
from app.api.v1.routes.system import router as system_router
from app.api.v1.routes.tasks import router as tasks_router
from app.api.v1.routes.video import router as video_router
from app.api.v1.routes.warmup import router as warmup_router


api_router = APIRouter()
settings = get_settings()

# Official v0.1 commercial-trial API surface. `main.py` mounts this under `/api`,
# so every formal route below is exposed as `/api/v1/...`.
auth_server_routers = (
    health_router,
    public_router,
    licenses_router,
)

full_app_routers = (
    health_router,
    public_router,
    auth_router,
    accounts_router,
    social_accounts_router,
    warmup_router,
    tasks_router,
    local_tasks_router,
    video_router,
    fission_router,
    geo_router,
    geo_role_router,
    business_router,
    system_router,
    leads_router,
    licenses_router,
    ai_router,
    copilot_router,
    merchants_router,
    scrm_router,
    seo_training_router,
    fission_templates_router,
    local_leads_router,
    logs_router,
)

active_routers = auth_server_routers if settings.server_role == "auth_server" else full_app_routers

for router in active_routers:
    api_router.include_router(router, prefix="/v1")

# Deprecated compatibility routes kept for existing local desktops. They are
# intentionally hidden from OpenAPI so the formal contract remains `/api/v1/*`.
if settings.server_role != "auth_server":
    for router in (
        accounts_router,
        tasks_router,
        video_router,
        fission_router,
        scrm_router,
    ):
        api_router.include_router(router, include_in_schema=False)
