# 02. Модель данных

Все идентификаторы — UUID. Время — `timestamptz` (UTC). Деньги — целые минорные единицы (`bigint`). Строковые статусы — `VARCHAR + CHECK` (без native PostgreSQL enum). У всех таблиц tenant-области есть `tenant_id`, у изменяемых — `created_at`/`updated_at`.

## 1. ER-диаграммы

### 1.1. Организации, доступ и клиенты

```mermaid
erDiagram
    TENANTS ||--o{ TENANT_MEMBERSHIPS : has
    USERS ||--o{ TENANT_MEMBERSHIPS : joins
    USERS ||--o{ REFRESH_TOKENS : owns
    TENANTS ||--o{ REFRESH_TOKENS : scopes
    TENANTS ||--o{ CUSTOMERS : owns
    TENANTS ||--o{ TAGS : owns
    CUSTOMERS ||--o{ CUSTOMER_TAGS : has
    TAGS ||--o{ CUSTOMER_TAGS : labels
    CUSTOMERS ||--o{ CUSTOMER_INTERACTIONS : has
    USERS |o--o{ CUSTOMER_INTERACTIONS : authors
    CUSTOMERS |o--o{ TENANT_MEMBERSHIPS : "portal link"

    TENANTS {
        uuid id PK
        string name
        string slug UK
        string timezone
        string currency
        int slot_step_minutes
        int min_lead_minutes
        int max_advance_days
        int reminder_hours_before
        int cancellation_cutoff_hours
    }
    USERS {
        uuid id PK
        string email UK
        string password_hash
        string full_name
        bool is_active
    }
    TENANT_MEMBERSHIPS {
        uuid id PK
        uuid tenant_id FK
        uuid user_id FK
        string role
        uuid employee_id FK "nullable"
        uuid customer_id FK "nullable"
        bool is_active
    }
    REFRESH_TOKENS {
        uuid id PK
        uuid user_id FK
        uuid tenant_id FK
        uuid membership_id FK
        uuid family_id
        string token_hash UK
        timestamptz expires_at
        timestamptz revoked_at
    }
    CUSTOMERS {
        uuid id PK
        uuid tenant_id FK
        string last_name
        string first_name
        string middle_name "nullable"
        string phone "nullable"
        string phone_normalized "nullable"
        string email "nullable"
        date birth_date "nullable"
        string status
        text notes
    }
    TAGS {
        uuid id PK
        uuid tenant_id FK
        string name
        string color
    }
    CUSTOMER_TAGS {
        uuid customer_id PK,FK
        uuid tag_id PK,FK
    }
    CUSTOMER_INTERACTIONS {
        uuid id PK
        uuid tenant_id FK
        uuid customer_id FK
        uuid author_user_id FK "nullable"
        string type
        text content
        timestamptz created_at
    }
```

`tenant_memberships.employee_id` ссылается на `employees.id` (диаграмма 1.2), `tenant_memberships.customer_id` — на `customers.id`. У одного пользователя не более одного membership в организации; один профиль сотрудника/клиента привязывается не более чем к одному membership в рамках организации (частичные unique-индексы).

### 1.2. Сотрудники, каталог и расписание

```mermaid
erDiagram
    TENANTS ||--o{ EMPLOYEES : owns
    TENANTS ||--o{ SERVICES : owns
    TENANTS ||--o{ SERVICE_CATEGORIES : owns
    SERVICE_CATEGORIES |o--o{ SERVICES : groups
    EMPLOYEES ||--o{ EMPLOYEE_SERVICES : provides
    SERVICES ||--o{ EMPLOYEE_SERVICES : "assigned to"
    EMPLOYEES ||--o{ WEEKLY_SCHEDULE_RULES : has
    EMPLOYEES ||--o{ SCHEDULE_OVERRIDES : has
    SCHEDULE_OVERRIDES ||--o{ SCHEDULE_OVERRIDE_INTERVALS : contains
    EMPLOYEES ||--o{ TIME_OFF : has

    EMPLOYEES {
        uuid id PK
        uuid tenant_id FK
        string last_name
        string first_name
        string middle_name "nullable"
        string phone "nullable"
        string email "nullable"
        string_array specializations
        text bio
        string color
        string status
    }
    SERVICE_CATEGORIES {
        uuid id PK
        uuid tenant_id FK
        string name
        text description "nullable"
        int sort_order
    }
    SERVICES {
        uuid id PK
        uuid tenant_id FK
        uuid category_id FK "nullable"
        string name
        text description "nullable"
        bigint price_minor
        string currency
        int duration_minutes
        int buffer_before_minutes
        int buffer_after_minutes
        bool is_active
    }
    EMPLOYEE_SERVICES {
        uuid tenant_id PK
        uuid employee_id PK,FK
        uuid service_id PK,FK
    }
    WEEKLY_SCHEDULE_RULES {
        uuid id PK
        uuid tenant_id FK
        uuid employee_id FK
        int weekday
        time start_time
        time end_time
        string kind
    }
    SCHEDULE_OVERRIDES {
        uuid id PK
        uuid tenant_id FK
        uuid employee_id FK
        date date
        string kind
        text note "nullable"
    }
    SCHEDULE_OVERRIDE_INTERVALS {
        uuid id PK
        uuid override_id FK
        time start_time
        time end_time
        string kind
    }
    TIME_OFF {
        uuid id PK
        uuid tenant_id FK
        uuid employee_id FK
        date start_date
        date end_date
        text reason "nullable"
        uuid created_by_user_id FK
    }
```

`weekday`: `0 = понедельник … 6 = воскресенье`. `kind` в правилах/интервалах — `WORK | BREAK`. `SCHEDULE_OVERRIDES.kind` — `CUSTOM_HOURS | DAY_OFF`. Все времена расписания — локальное время организации (без хранения смещения).

### 1.3. Записи, оплаты, уведомления, аудит

```mermaid
erDiagram
    CUSTOMERS ||--o{ APPOINTMENTS : books
    EMPLOYEES ||--o{ APPOINTMENTS : serves
    SERVICES ||--o{ APPOINTMENTS : "booked as"
    APPOINTMENTS ||--o{ APPOINTMENT_EVENTS : logs
    APPOINTMENTS ||--o{ PAYMENTS : "paid by"
    APPOINTMENTS |o--o{ NOTIFICATIONS : triggers
    CUSTOMERS |o--o{ NOTIFICATIONS : receives
    USERS |o--o{ NOTIFICATIONS : receives
    NOTIFICATION_TEMPLATES |o--o{ NOTIFICATIONS : renders
    NOTIFICATION_TEMPLATES }o--|| TENANTS : "belongs to"
    USERS |o--o{ APPOINTMENT_EVENTS : acts
    USERS |o--o{ PAYMENTS : records
    USERS |o--o{ AUDIT_LOGS : acts
    TENANTS ||--o{ AUDIT_LOGS : records

    APPOINTMENTS {
        uuid id PK
        uuid tenant_id FK
        uuid customer_id FK
        uuid employee_id FK
        uuid service_id FK
        string status
        timestamptz starts_at
        timestamptz ends_at
        timestamptz blocked_start_at
        timestamptz blocked_end_at
        string service_name
        int duration_minutes
        int buffer_before_minutes
        int buffer_after_minutes
        bigint base_price_minor
        string currency
        string discount_type
        int discount_value
        bigint discount_amount_minor
        bigint total_due_minor
        text client_comment "nullable"
        text internal_note "nullable"
        text cancellation_reason "nullable"
    }
    APPOINTMENT_EVENTS {
        uuid id PK
        uuid tenant_id FK
        uuid appointment_id FK
        uuid actor_user_id FK "nullable"
        string type
        string from_status "nullable"
        string to_status "nullable"
        jsonb changes "nullable"
        timestamptz created_at
    }
    PAYMENTS {
        uuid id PK
        uuid tenant_id FK
        uuid appointment_id FK
        string kind
        bigint amount_minor
        string method
        timestamptz paid_at
        text note "nullable"
        uuid created_by_user_id FK
    }
    NOTIFICATION_TEMPLATES {
        uuid id PK
        uuid tenant_id FK
        string code
        string channel
        string subject
        text body
        bool is_active
    }
    NOTIFICATIONS {
        uuid id PK
        uuid tenant_id FK
        uuid template_id FK "nullable"
        uuid appointment_id FK "nullable"
        uuid recipient_user_id FK "nullable"
        uuid recipient_customer_id FK "nullable"
        string channel
        string event_type
        string recipient_address "nullable"
        string subject
        text body
        jsonb payload
        timestamptz scheduled_for
        string status
        int attempts
        string dedupe_key "nullable"
        timestamptz sent_at "nullable"
        timestamptz read_at "nullable"
    }
    AUDIT_LOGS {
        uuid id PK
        uuid tenant_id FK
        uuid actor_user_id FK "nullable"
        string action
        string entity_type
        uuid entity_id
        string summary
        jsonb changes "nullable"
        string request_id
        timestamptz created_at
    }
```

## 2. Состав таблиц

### 2.1. Tenants

`tenants`

| Поле | Тип / правило |
| --- | --- |
| `id` | UUID PK |
| `name`, `description` | `varchar(160)`, `text` |
| `slug` | `varchar(63)` unique, `[a-z0-9-]` |
| `contact_email`, `contact_phone`, `address` | nullable |
| `timezone` | IANA tz, default `Europe/Moscow`, валидируется через `zoneinfo` |
| `currency` | ISO 4217, default `RUB` |
| `slot_step_minutes` | 15, CHECK 5…240 |
| `min_lead_minutes` | 0, CHECK 0…10080 — минимальное время до начала для новых записей и слотов |
| `max_advance_days` | 90, CHECK 1…365 |
| `reminder_hours_before` | 24, CHECK 1…168 |
| `cancellation_cutoff_hours` | 3, CHECK 0…168 — дедлайн отмены клиентом в портале |
| `is_active` | bool |
| `created_at`, `updated_at` | timestamptz |

Изменение `timezone` запрещено, пока есть активные будущие записи (`409 TENANT_TIMEZONE_LOCKED`). Изменение `currency` запрещено, если в организации уже есть записи или платежи (`409 TENANT_CURRENCY_LOCKED`). Это защищает исторические данные и расписание от сдвига.

### 2.2. Identity & Access

- **`users`** — глобальная учётная запись: `id`, `email` (нормализованный lower, unique), `password_hash` (Argon2id), `full_name`, `is_active`, `last_login_at`, timestamps. Не содержит `tenant_id`.
- **`tenant_memberships`** — связь пользователя с организацией: `tenant_id`, `user_id`, `role` (`ADMIN | EMPLOYEE | CUSTOMER`), `employee_id` nullable, `customer_id` nullable, `is_active`. Unique `(tenant_id, user_id)`; частичные unique `(tenant_id, employee_id)` и `(tenant_id, customer_id)`. Правила: `EMPLOYEE` требует `employee_id`; `CUSTOMER` требует `customer_id`; `ADMIN` может быть дополнительно привязан к `employee_id` (владелец сам оказывает услуги).
- **`refresh_tokens`** — `user_id`, `tenant_id`, `membership_id`, `family_id`, `token_hash` (SHA-256, unique), `expires_at`, `revoked_at`, `replaced_by_id`, `user_agent`, `ip`, `created_at`. При ротации старый токен помечается revoked и ссылается на новый; повторное использование revoked-токена отзывает всё семейство.

### 2.3. Customers

- **`customers`**: `last_name`, `first_name`, `middle_name` nullable, `phone` nullable, `phone_normalized` nullable (только цифры, для поиска и уникальности), `email` nullable (lower), `birth_date` nullable, `notes`, `status` (`ACTIVE | INACTIVE | ARCHIVED`), timestamps, `created_by_user_id`, `updated_by_user_id`. Проверка: заполнен хотя бы телефон или email (на уровне сервиса). Частичный unique `(tenant_id, phone_normalized) WHERE phone_normalized IS NOT NULL`.
- **`tags`**: `tenant_id`, `name`, `color`; unique `(tenant_id, lower(name))`.
- **`customer_tags`**: `customer_id`, `tag_id`; PK `(customer_id, tag_id)`, обе связи с контролем tenant.
- **`customer_interactions`**: `customer_id`, `author_user_id`, `type` (`NOTE | CALL | MESSAGE | OTHER`), `content`, `created_at`. Append-only; автоматические события (запись, оплата) в эту таблицу не дублируются, а собираются в таймлайн из `appointment_events` и `payments`.
- Поиск: `pg_trgm` GIN-индексы по ФИО/телефону/email + `ILIKE`; фильтры по статусу и тегу.
- Удаление клиента не выполняется; используется `ARCHIVED` (доступно только ADMIN).

### 2.4. Employees

- **`employees`**: ФИО, `phone`, `email`, `specializations text[]` (по умолчанию `{}`), `bio`, `color` (`#RRGGBB` для календаря), `status` (`ACTIVE | INACTIVE`), timestamps.
- **`employee_services`**: `tenant_id`, `employee_id`, `service_id`, `created_at`; PK `(employee_id, service_id)`. Услуга доступна для записи только если активны и сотрудник, и услуга, и есть связь.
- `CUSTOMER`/`EMPLOYEE` не хранятся в `employees`; доступ к системе — через `tenant_memberships`.

### 2.5. Service Catalog

- **`service_categories`**: `tenant_id`, `name`, `description`, `sort_order`; unique `(tenant_id, name)`. Удаление категории допустимо только если в ней нет услуг, иначе `409`.
- **`services`**: `category_id` nullable, `name`, `description`, `price_minor >= 0`, `currency` (совпадает с валютой организации), `duration_minutes` CHECK 5…1440, `buffer_before_minutes` / `buffer_after_minutes` CHECK 0…240, `is_active`, timestamps. Услуги не удаляются физически при наличии записей — только `is_active = false`. Изменение цены/длительности/буферов не влияет на существующие записи и фиксируется в аудите (`SERVICE_PRICE_CHANGED`, `SERVICE_UPDATED`).

### 2.6. Scheduling

- **`weekly_schedule_rules`**: `employee_id`, `weekday` 0…6, `start_time < end_time`, `kind` (`WORK | BREAK`). Правило описывает локальный интервал дня. Рабочий день может состоять из нескольких `WORK`-интервалов; перерывы вычитаются из объединения `WORK`.
- **`schedule_overrides`**: `employee_id`, `date`, `kind` (`CUSTOM_HOURS | DAY_OFF`), `note`; unique `(employee_id, date)`. Индивидуальное расписание на конкретную дату.
- **`schedule_override_intervals`**: `override_id` ON DELETE CASCADE, `start_time < end_time`, `kind` (`WORK | BREAK`). Используется только для `CUSTOM_HOURS`.
- **`time_off`**: `employee_id`, `start_date <= end_date` (включительно, локальные даты), `reason`, `created_by_user_id`, `created_at`. Отпуск/выходной на целые дни.

**Приоритет источников расписания на дату:** `time_off` (день недоступен полностью) → `schedule_override` (`DAY_OFF` — недоступен; `CUSTOM_HOURS` — только его интервалы) → `weekly_schedule_rules` соответствующего weekday (если правил нет — выходной).

**Валидация изменений расписания:** перед сохранением недельных правил, override или time-off сервис проверяет все будущие активные записи сотрудника (`BOOKED`, `CONFIRMED`). Если запись перестаёт помещаться в рабочее время (с учётом буферов) или попадает на отпуск — `409 SCHEDULE_CONFLICTS_WITH_APPOINTMENTS` со списком конфликтных записей. Отпуск можно оформить только после переноса/отмены затронутых записей (либо администратор делает это в два шага в UI).

### 2.7. Appointments

**`appointments`**

| Поле | Назначение |
| --- | --- |
| `id`, `tenant_id` | PK, tenant |
| `customer_id`, `employee_id`, `service_id` | ссылки (RESTRICT), составные FK с `tenant_id` |
| `status` | `BOOKED`, `CONFIRMED`, `COMPLETED`, `CANCELLED`, `NO_SHOW` |
| `starts_at`, `ends_at` | время услуги (UTC); `ends_at = starts_at + duration_minutes` |
| `blocked_start_at`, `blocked_end_at` | занимаемый интервал: `starts_at - buffer_before`, `ends_at + buffer_after` |
| `service_name` | снимок названия услуги на момент бронирования |
| `duration_minutes` | снимок длительности |
| `buffer_before_minutes`, `buffer_after_minutes` | снимки буферов |
| `base_price_minor`, `currency` | снимок цены и валюты |
| `discount_type`, `discount_value`, `discount_amount_minor` | `NONE`, `PERCENT` или `FIXED`; для `PERCENT` value 0…100, для `FIXED` — минорные единицы |
| `total_due_minor` | `base_price_minor - discount_amount_minor`, CHECK `>= 0` |
| `client_comment`, `internal_note` | комментарии |
| `cancellation_reason`, `cancelled_at`, `cancelled_by_user_id` | отмена |
| `created_by_user_id`, `updated_by_user_id` | авторство |
| `created_at`, `updated_at` | timestamps |

CHECK-ограничения: `starts_at < ends_at`, `blocked_start_at <= starts_at`, `blocked_end_at >= ends_at`, `discount_amount_minor BETWEEN 0 AND base_price_minor`, `total_due_minor = base_price_minor - discount_amount_minor`.

**Снимок услуги** создаётся при бронировании и обновляется только при явной смене `service_id` в редактировании активной записи (по текущему прайсу, с событием и аудитом). Перенос, подтверждение и изменение комментариев цену не меняют.

**`appointment_events`** — append-only история записи: `tenant_id`, `appointment_id`, `actor_user_id` nullable (системные события), `type` (`CREATED | UPDATED | RESCHEDULED | CONFIRMED | CANCELLED | COMPLETED | NO_SHOW | PAYMENT_RECORDED | REFUND_RECORDED`), `from_status`, `to_status`, `comment`, `changes jsonb` (например `{starts_at: [old, new]}`), `created_at`. Пишется в той же транзакции, что и изменение.

### 2.8. Payments

**`payments`** — append-only регистр:

- `id`, `tenant_id`, `appointment_id` (составной FK), `kind` (`RECEIVED | REFUND`), `amount_minor > 0`, `method` (`CASH | CARD | TRANSFER | OTHER`), `paid_at`, `note`, `created_by_user_id`, `created_at`.
- Записи не редактируются и не удаляются. Ошибочный платёж исправляется возвратом (полным или частичным).
- Предоплата — обычное поступление `RECEIVED` до визита; отдельного типа не требует.
- `net_paid = SUM(RECEIVED) - SUM(REFUND)`.
- Инварианты: `amount` нового поступления ≤ `total_due_minor - net_paid`; суммарные возвраты ≤ суммарных поступлений. Оба инварианта проверяются под блокировкой строки записи (`SELECT ... FOR UPDATE`), поэтому конкурентные платежи/возвраты не создают переплату.
- **Статус оплаты вычисляется** сервисом и не хранится в `appointments`:
  - `NOT_REQUIRED` — `total_due_minor = 0`;
  - `UNPAID` — `net_paid = 0` и возвратов не было;
  - `REFUNDED` — возвраты были и `net_paid = 0`;
  - `PARTIALLY_PAID` — `0 < net_paid < total_due_minor` (включая случай частичного возврата после полной оплаты);
  - `PAID` — `net_paid = total_due_minor > 0`.
- Новые поступления запрещены для `CANCELLED`; возвраты разрешены для любой записи в пределах оплаченного. Возврат доступен только `ADMIN`.

### 2.9. Notifications

- **`notification_templates`**: `tenant_id`, `code`, `channel` (`IN_APP | EMAIL | SMS | TELEGRAM | PUSH`), `subject`, `body`, `is_active`; unique `(tenant_id, code, channel)`. Коды: `appointment_booked`, `appointment_confirmed`, `appointment_cancelled`, `appointment_rescheduled`, `appointment_reminder`, `appointment_completed`, `staff_new_appointment`. Плейсхолдеры вида `{{customer_name}}`, `{{service_name}}`, `{{starts_at_local}}`, `{{organization_name}}`, `{{employee_name}}`; подстановка — безопасная замена строк, без шаблонизатора с исполнением кода.
- **`notifications`** — одновременно журнал и очередь доставки: `tenant_id`, `template_id` nullable, `appointment_id` nullable, `channel`, `event_type`, `recipient_type` (`USER | CUSTOMER`), `recipient_user_id` nullable, `recipient_customer_id` nullable, `recipient_address` (снимок email/телефона/чата), `subject`, `body`, `payload jsonb`, `scheduled_for`, `status` (`PENDING | PROCESSING | SENT | FAILED | SKIPPED | CANCELLED`), `attempts`, `next_attempt_at`, `locked_at`, `locked_by`, `last_error`, `dedupe_key`, `sent_at`, `read_at`, `created_at`.
- Unique `(tenant_id, dedupe_key)` (при `dedupe_key IS NOT NULL`) обеспечивает идемпотентность: например `appointment:{id}:reminder:{hours}` или `appointment:{id}:booked:admin:{user_id}`.
- При переносе/отмене записи все `PENDING`-уведомления по ней переводятся в `CANCELLED`, затем создаются новые. Шаблоны не удаляются (только `is_active`).
- **Worker:** выбирает пачку `PENDING` с `scheduled_for <= now()` (и «зависшие» `PROCESSING` с истёкшим lease) через `FOR UPDATE SKIP LOCKED`, помечает `PROCESSING`, коммитит, вызывает адаптер вне транзакции, обновляет статус. Ошибка → `FAILED` с `next_attempt_at` (экспоненциальная задержка, до 5 попыток). Канал не настроен → `SKIPPED` с причиной `channel_not_configured`. Ручной retry из UI переводит `FAILED → PENDING`.
- **MVP-маршрутизация:** сотрудникам — `IN_APP` (колокольчик + журнал); клиенту — `EMAIL`, если email заполнен и SMTP настроен, и/или `IN_APP`, если у клиента есть учётная запись. SMS/Telegram/Push adapters возвращают `channel_not_configured`, пока не подключены.

### 2.10. Audit Log

**`audit_logs`** — append-only, только чтение через API (ADMIN): `tenant_id`, `actor_user_id` nullable, `action`, `entity_type`, `entity_id`, `summary`, `changes jsonb` (санитизированные old/new), `request_id`, `ip_address`, `created_at`.

Обязательные действия: `APPOINTMENT_CREATED`, `APPOINTMENT_UPDATED`, `APPOINTMENT_RESCHEDULED`, `APPOINTMENT_CONFIRMED`, `APPOINTMENT_CANCELLED`, `APPOINTMENT_COMPLETED`, `APPOINTMENT_NO_SHOW`, `PAYMENT_RECORDED`, `REFUND_RECORDED`, `CUSTOMER_CREATED`, `CUSTOMER_UPDATED`, `CUSTOMER_ARCHIVED`, `SERVICE_CREATED`, `SERVICE_UPDATED`, `SERVICE_PRICE_CHANGED`, `SERVICE_DEACTIVATED`, `EMPLOYEE_CREATED`, `EMPLOYEE_UPDATED`, `SCHEDULE_UPDATED`, `TIME_OFF_CREATED`, `TIME_OFF_DELETED`, `USER_CREATED`, `USER_UPDATED`, `TENANT_SETTINGS_UPDATED`, `NOTIFICATION_TEMPLATE_UPDATED`. Пароли, токены, секреты и полные ПДн в `changes` не пишутся.

## 3. Критичные инварианты и конкурентность

### 3.1. Запрет двойного бронирования

На `appointments` создаётся exclusion constraint PostgreSQL:

```sql
CREATE EXTENSION IF NOT EXISTS btree_gist;

ALTER TABLE appointments
ADD CONSTRAINT appointments_no_overlap
EXCLUDE USING gist (
    tenant_id WITH =,
    employee_id WITH =,
    tstzrange(blocked_start_at, blocked_end_at, '[)') WITH &&
)
WHERE (status IN ('BOOKED', 'CONFIRMED'));
```

- Интервал полуоткрытый `[)` — запись, заканчивающаяся в 11:00, и следующая с 11:00 допустимы; буферы уже включены в `blocked_*`.
- В индексе только активные статусы: `CANCELLED` освобождает слот, `COMPLETED`/`NO_SHOW` в прошлом не мешают (завершить/неявиться можно только после `starts_at`).
- Проверка доступности перед вставкой — только оптимизация для UX. Источник истины — ограничение БД. Сервис выполняет `INSERT/UPDATE ... RETURNING` (flush) и перехватывает `ExclusionViolation` → `409 APPOINTMENT_SLOT_CONFLICT`.
- Тот же механизм работает при переносе, смене специалиста, смене услуги и изменении длительности/буферов.
- Никаких блокировок «на слот» и распределённых локов не требуется.

### 3.2. Расчёт доступности

`SchedulingService.get_slots(tenant, service, employee, date_from, date_to)`:

1. Проверяет, что услуга и сотрудник активны и связаны.
2. Для каждого дня диапазона (в часовом поясе организации, максимум 31 день) получает эффективные интервалы: `WORK` из override/weekly минус `BREAK`; `time_off` исключает день.
3. Отбрасывает даты вне `[сегодня, сегодня + max_advance_days]` и слоты, начинающиеся раньше `now + min_lead_minutes`.
4. Для каждого эффективного интервала генерирует старты с шагом `slot_step_minutes` от начала интервала.
5. Слот допустим, если:
   - `ends_at = start + duration_minutes`, `blocked_start = start - buffer_before`, `blocked_end = ends_at + buffer_after`;
   - `[blocked_start, blocked_end)` целиком помещается в один эффективный рабочий интервал (буферы не выходят за смену и не пересекают перерыв);
   - не пересекается ни с одним активным `appointments` этого сотрудника (`tstzrange &&`).
6. Возвращает сгруппированные по датам слоты (в UTC ISO; UI показывает в tz организации).

Запросы к расписанию и занятым интервалам выполняются пакетно на весь диапазон (без N+1). Конвертация локальных границ в UTC выполняется через `zoneinfo`; несуществующее локальное время при переходе на летнее время пропускается.

### 3.3. Финансовые инварианты

- После создания записи `base_price_minor`, длительность и буферы меняются только явной сменой услуги до начала визита. Изменение каталога на них не влияет.
- При изменении скидки/услуги активной записи: новый `total_due_minor` не может быть меньше уже оплаченного `net_paid` (`409 APPOINTMENT_HAS_PAYMENTS`).
- Платёж и возврат выполняются в транзакции с `SELECT ... FOR UPDATE` по строке записи; затем пересчёт `net_paid`, проверка границ, вставка `payments`, `appointment_events`, `audit_logs`, commit.
- Записи и платежи не удаляются физически. Услуги, сотрудники, клиенты и категории деактивируются/архивируются.

### 3.4. Tenant-изоляция на уровне БД

Для всех дочерних таблиц применяется шаблон составного внешнего ключа:

```sql
-- у родителя: UNIQUE (tenant_id, id)
-- у потомка:
FOREIGN KEY (tenant_id, customer_id) REFERENCES customers (tenant_id, id)
```

Это гарантирует, что запись организации A не сможет ссылаться на клиента, сотрудника, услугу, запись или шаблон организации B даже при ошибке в коде. Для «глубоких» потомков (например, `schedule_override_intervals`) tenant определяется через родителя, и доступ идёт только через проверенный родительский объект.

### 3.5. Индексы (основные)

- `appointments`: `(tenant_id, starts_at)`, `(tenant_id, employee_id, starts_at)`, `(tenant_id, customer_id, starts_at)`, `(tenant_id, status)`, exclusion-индекс.
- `customers`: `(tenant_id, status)`, `(tenant_id, phone_normalized)`, trigram GIN по ФИО/email/телефону.
- `payments`: `(tenant_id, paid_at)`, `(tenant_id, appointment_id)`.
- `notifications`: `(tenant_id, status, scheduled_for)`, `(tenant_id, created_at DESC)`, `(tenant_id, recipient_user_id, read_at)`.
- `audit_logs`: `(tenant_id, created_at DESC)`, `(tenant_id, entity_type, entity_id)`.
- `customer_interactions`: `(tenant_id, customer_id, created_at DESC)`.

## 4. Переход к нескольким услугам в записи (за пределами MVP)

Если появится требование «несколько услуг за один визит», вводится `appointment_items` (услуга, сотрудник, снимок цены/длительности/буферов) и агрегаты в `appointments`; `blocked_start_at/blocked_end_at` считаются по совокупности позиций. Календарь, платежи и уведомления уже работают с агрегатами `starts_at/ends_at/total_due_minor`, поэтому изменение локализовано в `Appointments` и `Scheduling`.
