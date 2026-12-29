from fastapi import APIRouter

from app.modules.appointments.router import router as appointments_router
from app.modules.catalog.router import categories_router, services_router
from app.modules.customers.router import customers_router, tags_router
from app.modules.employees.router import router as employees_router
from app.modules.iam.router import router as iam_router
from app.modules.notifications.router import (
    me_router as me_notifications_router,
)
from app.modules.notifications.router import (
    notifications_router,
    templates_router,
)
from app.modules.payments.router import (
    appointment_payments_router,
)
from app.modules.payments.router import (
    router as payments_router,
)
from app.modules.scheduling.router import availability_router, scheduling_router
from app.modules.tenants.router import router as tenant_router

api_router = APIRouter()
api_router.include_router(iam_router)
api_router.include_router(tenant_router)
api_router.include_router(customers_router)
api_router.include_router(tags_router)
api_router.include_router(employees_router)
api_router.include_router(categories_router)
api_router.include_router(services_router)
api_router.include_router(scheduling_router)
api_router.include_router(availability_router)
api_router.include_router(appointments_router)
api_router.include_router(appointment_payments_router)
api_router.include_router(payments_router)
api_router.include_router(notifications_router)
api_router.include_router(templates_router)
api_router.include_router(me_notifications_router)
