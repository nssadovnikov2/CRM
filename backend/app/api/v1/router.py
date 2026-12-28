from fastapi import APIRouter

from app.modules.iam.router import router as iam_router
from app.modules.tenants.router import router as tenant_router

api_router = APIRouter()
api_router.include_router(iam_router)
api_router.include_router(tenant_router)
