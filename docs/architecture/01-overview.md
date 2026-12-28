# 01. Архитектура: обзор, домены, структура проекта

## 1. Цели и границы первого релиза

**Цель:** рабочий SaaS-продукт для управления клиентами, расписанием, записями, оплатами и уведомлениями сервисного бизнеса. Первый пользователь — массажный кабинет, но доменная модель не содержит массажной специфики.

### Входит в MVP

- Одна или несколько независимых организаций (tenant) в одной базе, полная изоляция данных.
- Роли `ADMIN`, `EMPLOYEE`, `CUSTOMER`. Клиент может существовать без учётной записи.
- Клиенты, теги, заметки, история взаимодействий и посещений.
- Сотрудники, специализации, привязка услуг, недельное расписание, перерывы, исключения по датам, отпуска.
- Каталог услуг с категориями, ценами, длительностью и буферами.
- Расчёт доступных слотов и запись; жизненный цикл записи; защита от двойного бронирования.
- Оплаты, предоплата, возвраты, скидки; исторические цены в записях.
- Уведомления: внутренние (in-app) и журнал доставки; Email при настроенном SMTP; интерфейсы SMS/Telegram/Push.
- Dashboard, календарь (день/неделя/месяц), аналитика, аудит действий, настройки организации.
- Адаптивный интерфейс: полноценный desktop и отдельные мобильные сценарии.
- Минимальный кабинет клиента: просмотр своих записей и отмена до дедлайна. Онлайн-самозапись — следующий этап.

### Не входит в MVP (заложены точки расширения)

- Онлайн-оплата и интеграции с платёжными провайдерами.
- Реальные SMS/Telegram/Push провайдеры (адаптеры и статусы предусмотрены).
- Онлайн-самозапись клиентом, повторяющиеся записи, групповые услуги, абонементы, склад, филиалы.
- Несколько услуг в одной записи: в MVP **одна запись = одна услуга**; модель и API допускают переход к `appointment_items` без изменения календаря и платежей.
- Публичная регистрация организаций (onboarding через CLI; интерфейс платформенного администратора — позже).
- Мультиязычность и мультивалютность внутри одной организации (валюта задаётся на организацию).

## 2. Контекстная диаграмма

```mermaid
flowchart LR
    subgraph Actors["Пользователи"]
        ADM["Администратор / владелец"]
        EMP["Сотрудник-специалист"]
        CLI["Клиент: без ЛК или с ЛК"]
    end

    subgraph System["CRM — модульный монолит"]
        WEB["React SPA"]
        API["FastAPI API<br/>/api/v1"]
        WRK["Notification Worker<br/>отдельный процесс"]
        subgraph Domains["Bounded Contexts"]
            IAM["Identity &amp; Access"]
            TEN["Tenants"]
            CUS["Customers"]
            EMPL["Employees"]
            CAT["Service Catalog"]
            SCH["Scheduling &amp; Availability"]
            APT["Appointments"]
            PAY["Payments"]
            NOT["Notifications"]
            ANA["Analytics &amp; Reporting"]
            AUD["Audit Log"]
        end
    end

    DB[("PostgreSQL")]
    SMTP["SMTP / Email"]
    MSG["SMS / Telegram / Push<br/>адаптеры (интерфейсы)"]

    ADM --> WEB
    EMP --> WEB
    CLI --> WEB
    WEB -->|"HTTPS / JSON"| API
    API --> IAM & TEN & CUS & EMPL & CAT & SCH & APT & PAY & NOT & ANA & AUD
    API --> DB
    WRK --> DB
    WRK --> SMTP
    WRK -.-> MSG
```

### Контекст доменов и зависимости

| Домен | Ответственность | Зависит от (запись) | Читают другие |
| --- | --- | --- | --- |
| **Identity & Access** | Пользователи, пароли, сессии, membership, роли, tenant-контекст запроса | Tenants (проверка активности) | все домены получают `TenantContext` |
| **Tenants** | Организации, профиль, часовой пояс, валюта, рабочие настройки | — | все |
| **Customers** | Клиенты, теги, заметки, история взаимодействий | Tenants | Appointments, Payments (через запись), Notifications, Analytics |
| **Employees** | Профили специалистов, специализации, статус | Tenants | Scheduling, Appointments, Analytics |
| **Service Catalog** | Категории, услуги, цены, длительность, буферы, привязка специалистов | Employees | Appointments, Analytics |
| **Scheduling & Availability** | Недельные правила, перерывы, overrides, отпуска, расчёт слотов | Employees, Tenants, Appointments (занятые интервалы) | Appointments |
| **Appointments** | Запись, статусная модель, перенос, история изменений | Customers, Employees, Catalog, Scheduling, Notifications, Audit | Payments, Notifications, Analytics |
| **Payments** | Платежи и возвраты, скидки как часть финансовой картины записи | Appointments | Analytics, Notifications |
| **Notifications** | Шаблоны, создание уведомлений, очередь доставки, адаптеры каналов | Tenants, Appointments (данные в payload) | — |
| **Analytics & Reporting** | Read-only агрегаты по операционным данным | все операционные домены (только чтение) | Dashboard, отчёты |
| **Audit Log** | Append-only журнал значимых действий | вызывается сервисами | настройки/безопасность |

**Правила зависимостей:**

- Запись в чужие таблицы — только через сервис домена-владельца. Чтение для отчётов и проверок допускается через узкие read-функции/запросы.
- `Appointments` вызывает `SchedulingService` для проверки допустимости слота и `NotificationService` для постановки уведомлений в очередь в той же транзакции.
- `Payments` блокирует строку записи через `AppointmentService.lock_for_update(...)`, чтобы конкурентные возвраты не превысили оплаченную сумму.
- Домены не знают о HTTP: роутеры только валидируют DTO, вызывают сервис и преобразуют результат в схему ответа.
- Циклические импорты запрещены; общие данные передаются через DTO/простые value objects.

## 3. Архитектурный стиль

- **Модульный монолит**: один backend-деплой, один frontend-деплой, один экземпляр PostgreSQL.
- **Worker уведомлений** — второй процесс того же backend-образа (`python -m app.worker`), а не отдельный сервис. Общается с API только через БД-очередь (`notifications`).
- **Синхронный HTTP API** для административного интерфейса; фоновые задачи — только доставка уведомлений и повторные попытки.
- **Транзакции** на критичные операции: создание/изменение записи, платёж/возврат, изменение расписания. Внешние вызовы (SMTP) не выполняются внутри транзакции БД.
- **Никаких микросервисов, брокеров сообщений и Redis** на старте: PostgreSQL достаточно для очереди уведомлений (`FOR UPDATE SKIP LOCKED`) и блокировок.

### Поток обработки запроса

```text
HTTP → middleware (request-id, security headers, structured logging)
     → router (Pydantic DTO, extra="forbid")
     → dependencies (JWT → membership → TenantContext, проверка роли)
     → domain service (права, бизнес-правила, транзакция)
     → SQLAlchemy 2 async → PostgreSQL
     → Pydantic response schema
```

Ошибки обрабатываются централизованно: доменные исключения (`NotFound`, `Forbidden`, `Conflict`, `ValidationError`, `SlotConflict`, ...) преобразуются в единый JSON-конверт с кодом, сообщением и `request_id`. Необработанные исключения логируются и возвращаются как `500 INTERNAL_ERROR` без деталей.

## 4. Структура репозитория

```text
CRM/
├── README.md
├── docker-compose.yml              # development: db, api, worker, web
├── docker-compose.prod.yml         # production: nginx/web, api, worker, db
├── .env.development.example
├── .env.production.example
├── Makefile                        # up, migrate, seed, test, lint, openapi
├── docs/
│   └── architecture/
│       ├── 01-overview.md
│       ├── 02-data-model.md
│       ├── 03-api.md
│       └── 04-delivery-plan.md
├── backend/
│   ├── Dockerfile
│   ├── pyproject.toml
│   ├── alembic.ini
│   ├── alembic/
│   │   ├── env.py
│   │   └── versions/
│   ├── app/
│   │   ├── main.py                 # FastAPI app factory
│   │   ├── worker.py               # запуск обработчика уведомлений
│   │   ├── cli.py                  # create-tenant, seed-demo, reset-password
│   │   ├── core/                   # config, db, security, errors, logging, time, money, pagination
│   │   ├── api/
│   │   │   ├── deps.py             # get_session, get_tenant_context, require_role
│   │   │   └── v1/router.py        # сборка роутеров модулей
│   │   ├── modules/
│   │   │   ├── iam/                # models, schemas, service, router
│   │   │   ├── tenants/
│   │   │   ├── customers/
│   │   │   ├── employees/
│   │   │   ├── catalog/
│   │   │   ├── scheduling/
│   │   │   ├── appointments/
│   │   │   ├── payments/
│   │   │   ├── notifications/
│   │   │   ├── analytics/          # read-only queries + service + router
│   │   │   └── audit/
│   │   └── integrations/
│   │       └── notifications/      # base.py, in_app.py, email.py, sms.py, telegram.py, push.py
│   └── tests/
│       ├── conftest.py
│       ├── unit/                   # слоты, цены, статусы, права
│       ├── api/                    # HTTP-сценарии, RBAC, tenant isolation
│       ├── integration/            # сервисы на реальном PostgreSQL
│       └── concurrency/            # параллельные бронирования/возвраты
└── frontend/
    ├── Dockerfile                  # multi-stage: build → nginx
    ├── package.json
    ├── vite.config.ts
    ├── src/
    │   ├── main.tsx
    │   ├── app/                    # router, providers, queryClient, guards
    │   ├── components/             # ui/ (Radix+Tailwind), layout/, data-table/, calendar/
    │   ├── features/
    │   │   ├── auth/ dashboard/ calendar/ appointments/ customers/ employees/
    │   │   ├── services/ schedule/ payments/ analytics/ notifications/
    │   │   └── settings/ audit/ portal/
    │   ├── lib/                    # api, dates, money, errors, permissions
    │   ├── stores/                 # auth (Zustand), ui
    │   ├── styles/
    │   └── types/api.d.ts          # генерируется из OpenAPI
    └── e2e/                        # Playwright
```

Внутри модуля backend — только необходимые файлы: `models.py`, `schemas.py`, `service.py`, `router.py` (+ `queries.py` для сложного чтения). Обобщённые `BaseRepository` и генераторы CRUD не вводятся.

## 5. Ключевые архитектурные решения

| # | Решение | Обоснование |
| --- | --- | --- |
| A1 | Модульный монолит + worker на том же коде | Малая команда, простой деплой; границы доменов позволяют выделить сервис позже |
| A2 | Shared DB, shared schema, `tenant_id` везде + составные FK | Экономично для SaaS; изоляция проверяется на уровне приложения и БД. RLS — возможное усиление позже |
| A3 | Tenant только из access token (claim `tid`) и активного membership | Исключает mass assignment чужого `tenant_id`; все write-схемы `extra="forbid"` |
| A4 | Access JWT 15 мин в памяти + rotating refresh token в HttpOnly cookie | XSS-устойчивость refresh-токена, отзыв сессий, обнаружение повторного использования |
| A5 | Argon2id для паролей | Современный стандарт хеширования |
| A6 | Запрет пересечений записей exclusion constraint в PostgreSQL | Единственная надёжная защита от гонок при параллельных запросах |
| A7 | Время в `timestamptz` (UTC), расписание в локальном времени организации (IANA tz) | Корректные часовые пояса, отпуска и рабочие дни считаются в зоне организации |
| A8 | Деньги — целые минорные единицы (`price_minor`, `amount_minor`), валюта снимка | Нет ошибок округления; историческая цена не зависит от текущего прайса |
| A9 | Снимок услуги в записи + append-only платежи, статус оплаты вычисляется | HISTORICAL integrity: изменение прайса/удаление услуги не меняет прошлое |
| A10 | Уведомления через таблицу-очередь, `dedupe_key`, `SKIP LOCKED` | Надёжность без брокера; идемпотентность и повторные попытки |
| A11 | Аудит в той же транзакции, что и действие; append-only | Полнота и юридическая значимость журнала |
| A12 | OpenAPI → генерация TypeScript-типов | Контракт не расходится между frontend и backend |
| A13 | Собственный календарь на CSS Grid вместо тяжёлой внешней библиотеки | Полный контроль над mobile-сценариями и статусной раскраской, отсутствие лицензионных ограничений |
| A14 | Деактивация вместо удаления справочников, участвующих в истории | Сохранность истории и ссылочной целостности |
| A15 | Статусы хранятся как VARCHAR + CHECK (SQLAlchemy `native_enum=False`) | Безболезненное добавление значений в миграциях |
| A16 | Клиент без учётной записи — основной случай; `Customer` и `User` разделены | Бизнес-сущность не зависит от наличия ЛК |

## 6. Безопасность и multi-tenancy

- **Аутентификация:** email + пароль; access JWT (HS256, 15 минут, claims `sub`, `tid`, `role`, `mid`, `jti`); refresh — случайный opaque-токен (30 дней), в БД только SHA-256 хеш, ротация при каждом обновлении, семейство токенов отзывается при повторном использовании.
- **Cookie:** refresh-cookie `HttpOnly`, `Secure` (в production), `SameSite=Strict`, `Path=/api/v1/auth`. Access-токен хранится только в памяти SPA и передаётся в `Authorization: Bearer`.
- **CSRF:** access-токен не в cookie; для refresh/logout проверяется `Origin`/`Referer` и SameSite=Strict.
- **Авторизация:** проверяется на backend в зависимостях и сервисах. Роль `ADMIN` действует в пределах своего tenant; `EMPLOYEE` ограничен своими записями и базовыми данными клиентов; `CUSTOMER` — только портальные эндпоинты. Интерфейс скрывает недоступные действия, но не является средством защиты.
- **Изоляция tenant:** каждый запрос к БД в tenant-области включает `tenant_id`; чужие идентификаторы возвращают `404`, чтобы не раскрывать существование. Составные FK не дают связать сущности разных организаций. Отдельный набор тестов проверяет каждый эндпоинт от имени второй организации.
- **Пароли и секреты:** только Argon2id-хеши; секреты (JWT secret, SMTP, БД) — в переменных окружения; в логи, audit и ответы не попадают пароли, токены, содержимое cookie, платёжные секреты.
- **Валидация:** Pydantic v2, `extra="forbid"` на входных схемах, ограничения длины строк, диапазоны сумм/скидок, проверка IANA timezone, ISO 4217 валюты.
- **Rate limiting:** ограничение попыток входа по IP+email (in-memory для MVP, с оговоркой о нескольких worker-процессах); при масштабировании — на уровне reverse proxy.
- **Заголовки:** security headers (X-Content-Type-Options, X-Frame-Options/frame-ancestors, Referrer-Policy, CSP для SPA), HTTPS в production.
- **Персональные данные:** минимизация (не храним паспорта, адреса клиентов и т.п.), audit хранит только изменённые поля, логи не содержат ПДн и тел уведомлений.

## 7. Конфигурация и развёртывание

**Backend env (основное):** `APP_ENV`, `APP_NAME`, `DATABASE_URL`, `JWT_SECRET`, `ACCESS_TOKEN_TTL_MINUTES`, `REFRESH_TOKEN_TTL_DAYS`, `CORS_ORIGINS`, `COOKIE_SECURE`, `SMTP_HOST/PORT/USER/PASSWORD/FROM`, `NOTIFICATION_POLL_INTERVAL_SECONDS`, `LOG_LEVEL`.

**Frontend env:** `VITE_API_BASE_URL` (в production `/api/v1`).

- **Development:** `docker compose up` поднимает PostgreSQL, API с `--reload`, worker и Vite dev server; миграции применяются entrypoint-командой. `.env.development.example` без секретов.
- **Production:** multi-stage сборка frontend в Nginx (статика + proxy `/api`), backend на Uvicorn workers, отдельный worker-контейнер, PostgreSQL (в single-server compose с volume; для масштаба — managed PostgreSQL). Секреты не коммитятся. Swagger/OpenAPI доступен по настройке (в production можно ограничить).
- **Миграции:** Alembic, naming convention, `alembic upgrade head` перед стартом; расширения `btree_gist` и `pg_trgm` создаются миграцией.
- **Health:** `GET /health/live` (процесс жив) и `GET /health/ready` (БД доступна).
- **CLI:** `python -m app.cli create-tenant --name ... --slug ... --admin-email ... --admin-password ...` (или пароль из env) — создаёт организацию, администратора, membership и дефолтные шаблоны уведомлений. `seed-demo` — только для dev/demo.

## 8. Frontend

### Маршруты

| Маршрут | Назначение | Доступ |
| --- | --- | --- |
| `/login` | Вход | публичный |
| `/` | Dashboard | ADMIN |
| `/calendar` | Календарь: `?view=day\|week\|month&date=YYYY-MM-DD&employee_id=...` | ADMIN, EMPLOYEE (только свои записи) |
| `/appointments` | Таблица всех записей с фильтрами | ADMIN, EMPLOYEE (свои) |
| `/appointments/new` | Пошаговый мастер записи (deep-link с параметрами из календаря) | ADMIN, EMPLOYEE |
| `/customers`, `/customers/:id` | Клиенты и карточка клиента | ADMIN, EMPLOYEE |
| `/employees`, `/employees/:id` | Сотрудники и профиль | ADMIN; EMPLOYEE — только свой профиль |
| `/services` | Каталог услуг и категории | ADMIN; EMPLOYEE — read-only |
| `/schedule` | Расписание специалистов: неделя, перерывы, исключения, отпуска | ADMIN; EMPLOYEE — своё (просмотр) |
| `/payments` | Реестр оплат, возвраты | ADMIN |
| `/analytics` | Аналитика | ADMIN |
| `/notifications` | Журнал уведомлений и шаблоны | ADMIN |
| `/settings` | Организация, правила записи, пользователи и доступы, аудит | ADMIN |
| `/portal` | Кабинет клиента: свои записи, отмена | CUSTOMER |

После логина пользователь попадает на `/` для ADMIN, на `/calendar` для EMPLOYEE, на `/portal` для CUSTOMER.

### Состояние и данные

- **TanStack Query** — всё серверное состояние: кэш, инвалидация по ключам домена (`appointments`, `availability`, `customers`, ...), оптимистичных обновлений нет для критичных операций (запись, оплата) — только инвалидация после ответа сервера.
- **Zustand** — сессия (access-токен в памяти, профиль, tenant, роль) и UI-состояние (сайдбар, мобильное меню).
- **URL search params** — фильтры, пагинация, дата и режим календаря (состояние переживает перезагрузку и шарится ссылкой).
- **React Hook Form + Zod** — формы; серверные ошибки `422` раскладываются по полям, общие ошибки показываются toast/alert с понятным текстом.
- **API-клиент:** тонкая обёртка над `fetch` с `Authorization`, single-flight refresh при `401`, повтором исходного запроса, обработкой `request_id`; типы из `openapi-typescript`.
- **Даты:** все даты и время отображаются в часовом поясе организации (`tenant.timezone`), а не браузера; утилиты `lib/dates.ts` на `date-fns` + `date-fns-tz` (или `@date-fns/tz`). Деньги — целые минорные единицы, форматирование через `Intl.NumberFormat('ru-RU', { style: 'currency', currency })`.

### Дизайн-система и адаптивность

- Визуальный стиль: спокойный премиальный SaaS. Тёплый нейтральный фон, белые поверхности, глубокий зелёно-графитовый primary, терракотовый акцент; один шрифт (Inter/Onest с кириллицей), табличные цифры для сумм.
- Компоненты: Radix UI primitives (Dialog, Popover, Select, Tabs, Dropdown, Toast) + Tailwind-токены; Lucide иконки; Recharts для графиков.
- Статусы в календаре и бейджах: `BOOKED` — янтарный, `CONFIRMED` — синий, `COMPLETED` — зелёный, `CANCELLED` — серый (приглушённый), `NO_SHOW` — красный. Статус всегда дублируется текстом/иконкой, не только цветом.
- **Desktop:** фиксированный сайдбар 240 px, верхняя панель с глобальным поиском и кнопкой «Новая запись», многоколоночный календарь, таблицы с сортировкой и пагинацией, правая панель деталей записи.
- **Mobile (< 768 px):** верхняя панель с заголовком и основным действием, нижняя навигация (Сегодня, Календарь, Клиенты, Ещё); разделы «Услуги, Сотрудники, Расписание, Оплаты, Аналитика, Настройки» — в листе «Ещё». Таблицы превращаются в карточки, фильтры — в bottom sheet. Календарь: день — вертикальная лента времени, неделя — список дней с компактными карточками, месяц — сетка с точками-индикаторами и повесткой выбранного дня. Мастер записи — полноэкранный, с крупными зонами нажатия; перенос и отмена — из bottom sheet записи.
- **Состояния:** skeleton-загрузка, пустые состояния с действием, ошибки с кнопкой «Повторить», подтверждение отмены/возврата/удаления категории, блокировка кнопок во время мутации.
- **Доступность:** фокус-ловушки Radix, подписи полей, контраст AA, управление с клавиатуры, `aria-live` для toast.
