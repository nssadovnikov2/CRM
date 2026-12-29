# CRM — универсальная платформа управления клиентами и записями

Модульный монолит для сервисного бизнеса, работающего по предварительной записи:
массажные кабинеты, салоны красоты, косметология, частные клиники, студии и сервисные центры.

**Демо:** https://nssadovnikov2.github.io/CRM/ — интерфейс с интерактивными данными прямо в браузере, без сервера.

**Текущий статус:** backend итерации 1–5 завершён — IAM, организации, клиенты, сотрудники, каталог услуг, расписание и доступность, ядро записей (жизненный цикл, перенос, снимки цен и скидок, история изменений, защита от двойного бронирования), платежи и возвраты (append-only регистр, вычисляемый `payment_summary`), уведомления (журнал + очередь, шаблоны, in-app и email, worker с retry/lease). Frontend — React-интерфейс: обзор, расписание (день/неделя/месяц), записи, клиенты, специалисты, услуги, финансы, уведомления, настройки. Далее по плану: аудит и аналитика, портал клиента.

## Демо-версия (GitHub Pages)

Демо собирается из `frontend/` с `VITE_DEMO_MODE=true` и работает на встроенном движке: данные и изменения хранятся в `localStorage` браузера, сервер не нужен. Сборка и публикация выполняются workflow `.github/workflows/deploy-pages.yml` при пуше в `main`.

| Роль | Email | Пароль |
| --- | --- | --- |
| Администратор | `admin@demo.local` | `demo12345` |
| Специалист (Елена Соколова) | `employee@demo.local` | `demo12345` |

Кнопка «Сбросить демо-данные» на экране входа и в меню пользователя возвращает исходное состояние.

## Frontend (локальный запуск)

```bash
cd frontend
npm ci
npm run dev          # реальный API через proxy /api → http://localhost:8000 (нужен запущенный backend)
VITE_DEMO_MODE=true npm run dev   # демо-режим без backend
npm run build        # typecheck + сборка в dist/
```

- `VITE_DEMO_MODE=true` — демо-движок вместо API (включается также на домене `*.github.io`).
- `VITE_BASE_PATH` — базовый путь при публикации в подкаталог (для Pages: `/CRM/`).

## Быстрый старт (dev)

Требуется Docker Desktop.

```bash
cp .env.development.example .env
make up                                   # PostgreSQL + API + worker уведомлений
make create-tenant ARGS='--name "Массажный кабинет «Баланс»" --slug balance --admin-email admin@balance-crm.ru --admin-password admin12345678'
make test                                 # pytest на отдельной БД crm_test
docker compose logs -f worker             # логи доставки уведомлений (make logs — api + worker)
```

- API: http://localhost:8000
- Swagger UI: http://localhost:8000/api/docs
- Health: `GET /health/live`, `GET /health/ready`
- Worker уведомлений: сервис `worker` в `docker-compose.yml`, запускается командой `python -m app.worker`
  и зависит от готовности API (`/health/ready`). In-app уведомления доставляются сразу (запись в журнале),
  email отправляется через SMTP при заданных `SMTP_HOST` и `SMTP_FROM`, иначе помечается `SKIPPED`
  (`channel_not_configured`). SMS/Telegram/Push пока имеют заглушки-адаптеры.
- Проверка линтеров и типов: `make lint`

## Документация

| Документ | Содержание |
| --- | --- |
| [01-overview.md](docs/architecture/01-overview.md) | Границы продукта, контекстная диаграмма доменов, структура репозитория, архитектурные решения, безопасность, frontend/UI |
| [02-data-model.md](docs/architecture/02-data-model.md) | ER-диаграммы, состав таблиц, инварианты, защита от двойного бронирования, multi-tenancy |
| [03-api.md](docs/architecture/03-api.md) | Контракты API, формат ошибок, права ролей, статусы и переходы |
| [04-delivery-plan.md](docs/architecture/04-delivery-plan.md) | План итераций, тестовая стратегия, критерии готовности, риски и открытые вопросы |

## Стек

- **Backend:** Python 3.13, FastAPI, Pydantic v2, SQLAlchemy 2 (async), Alembic, PostgreSQL 16, pytest.
- **Frontend:** TypeScript, React, Vite, React Router, TanStack Query, Zustand, Tailwind CSS, React Hook Form + Zod, Recharts, собственный календарь.
- **Инфраструктура:** Docker, Docker Compose (dev/prod), Nginx, отдельный процесс worker для уведомлений (тот же код, что и API).

## Кратко о ключевых решениях

1. **Модульный монолит по bounded contexts** внутри одного backend-приложения; worker уведомлений — отдельный процесс того же кода, не микросервис.
2. **Multi-tenant, shared schema:** `tenant_id` на всех бизнес-сущностях, tenant берётся только из проверенной сессии; связи дополнительно защищены составными FK.
3. **Защита от двойного бронирования на уровне PostgreSQL:** exclusion constraint по специалисту и интервалу с учётом буферов; приложение обрабатывает нарушение как `409 APPOINTMENT_SLOT_CONFLICT`.
4. **Историчность финансов:** цена, длительность, буферы и название услуги фиксируются в записи; оплаты — append-only регистр, статус оплаты вычисляется.
5. **Уведомления через БД-очередь:** in-app работает из коробки, Email — при заданном SMTP, SMS/Telegram/Push — готовые интерфейсы адаптеров.
6. **Контракт API:** OpenAPI генерируется FastAPI, TypeScript-типы клиента генерируются из OpenAPI.

## План реализации

Итерации 0–11, риски и открытые вопросы — в [04-delivery-plan.md](docs/architecture/04-delivery-plan.md).
