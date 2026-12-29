from fastapi import FastAPI
from fastapi.middleware.cors import CORSMiddleware

from app.api.health import router as health_router
from app.api.v1.router import api_router
from app.core.config import settings
from app.core.errors import register_exception_handlers
from app.core.logging import configure_logging
from app.core.middleware import RequestContextMiddleware

OPENAPI_TAGS = [
    {"name": "auth", "description": "Аутентификация, сессии и текущий пользователь"},
    {"name": "users", "description": "Пользователи и доступы организации"},
    {"name": "tenant", "description": "Организация и её настройки"},
    {"name": "customers", "description": "Клиенты, их теги и история взаимодействий"},
    {"name": "tags", "description": "Теги клиентов"},
    {"name": "employees", "description": "Сотрудники и привязка услуг"},
    {"name": "service-categories", "description": "Категории услуг"},
    {"name": "services", "description": "Каталог услуг"},
    {"name": "scheduling", "description": "Расписание сотрудников, исключения и отсутствия"},
    {"name": "availability", "description": "Расчёт свободных слотов для записи"},
    {"name": "appointments", "description": "Записи клиентов, их жизненный цикл и история"},
    {"name": "payments", "description": "Поступления, возвраты и сводка оплаты записей"},
    {
        "name": "notifications",
        "description": "Журнал уведомлений, шаблоны и входящие уведомления сотрудников",
    },
    {"name": "health", "description": "Проверки доступности сервиса"},
]


def create_app() -> FastAPI:
    configure_logging(settings.log_level)

    app = FastAPI(
        title="CRM — Appointment Management Platform",
        description="API универсальной CRM для сервисного бизнеса с предварительной записью",
        version="0.1.0",
        docs_url="/api/docs" if settings.docs_enabled else None,
        redoc_url=None,
        openapi_url="/api/openapi.json" if settings.docs_enabled else None,
        openapi_tags=OPENAPI_TAGS,
    )

    app.add_middleware(RequestContextMiddleware)
    app.add_middleware(
        CORSMiddleware,
        allow_origins=settings.cors_origin_list,
        allow_credentials=True,
        allow_methods=["*"],
        allow_headers=["*"],
        expose_headers=["X-Request-ID"],
    )
    register_exception_handlers(app)

    app.include_router(health_router)
    app.include_router(api_router, prefix=settings.api_v1_prefix)
    return app


app = create_app()
