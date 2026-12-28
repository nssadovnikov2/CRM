# 03. Контракты API

Базовый путь: `/api/v1`. Формат — JSON, имена полей `snake_case`. Документация OpenAPI 3.1 генерируется FastAPI: `/api/docs`, `/api/openapi.json`. TypeScript-типы frontend генерируются из OpenAPI (`openapi-typescript`), чтобы контракт не расходился.

## 1. Общие соглашения

- **Время:** `timestamptz` в ISO 8601 UTC (`2026-01-15T07:00:00Z`). В запросах принимается ISO 8601 со смещением, сервер приводит к UTC. Даты без времени (`date_from`, `date_to`, `birth_date`, даты расписания) — `YYYY-MM-DD` в часовом поясе организации.
- **Фильтры периода** `date_from`/`date_to` трактуются как локальные даты организации включительно: `[date_from 00:00, date_to + 1 день 00:00)` в tz организации. Максимальный диапазон для календаря/аналитики — 366 дней; для доступности — 31 день.
- **Пагинация:** `page` (с 1), `page_size` (по умолчанию 20, максимум 100). Ответ списка: `{ "items": [...], "total": 123, "page": 1, "page_size": 20 }`.
- **Сортировка:** `sort` — фиксированный набор значений на эндпоинт (например `starts_at`, `-starts_at`, `-created_at`); произвольные SQL-поля не принимаются.
- **Валидация:** Pydantic v2, `extra="forbid"` на всех входных схемах. Попытка передать `tenant_id`, `total_due_minor`, `role` там, где это не разрешено, возвращает `422 VALIDATION_ERROR`.
- **Идемпотентность:** создание записи защищено exclusion constraint (повторное бронирование того же слота вернёт `409`). Повторное выполнение статусных действий возвращает `409 INVALID_STATUS_TRANSITION`. Для платежей защита — блокировка записи и запрет переплаты.
- **Безопасность:** `Authorization: Bearer <access_token>` для всех эндпоинтов, кроме `/auth/login`, `/auth/refresh` и health. Refresh-токен передаётся только в HttpOnly cookie.

## 2. Формат ошибок

```json
{
  "error": {
    "code": "APPOINTMENT_SLOT_CONFLICT",
    "message": "Выбранное время уже занято",
    "details": { "employee_id": "…", "starts_at": "2026-01-15T07:00:00Z" },
    "request_id": "01J…"
  }
}
```

| HTTP | Код | Когда |
| --- | --- | --- |
| 400 | `BAD_REQUEST` | некорректный запрос вне полей DTO |
| 401 | `UNAUTHENTICATED`, `INVALID_CREDENTIALS`, `TOKEN_EXPIRED`, `TOKEN_REUSE_DETECTED` | нет/неверная сессия |
| 403 | `FORBIDDEN`, `USER_DISABLED`, `TENANT_ACCESS_DENIED`, `CANCELLATION_CUTOFF_PASSED` | нет прав/доступа |
| 404 | `NOT_FOUND` | сущность не найдена **в пределах своего tenant** |
| 409 | `APPOINTMENT_SLOT_CONFLICT`, `INVALID_STATUS_TRANSITION`, `APPOINTMENT_HAS_PAYMENTS`, `SCHEDULE_CONFLICTS_WITH_APPOINTMENTS`, `DUPLICATE_PHONE`, `DUPLICATE_EMAIL`, `DEPENDENT_ENTITIES_EXIST`, `TENANT_TIMEZONE_LOCKED`, `TENANT_CURRENCY_LOCKED`, `TENANT_SELECTION_REQUIRED`, `INVALID_TIMEZONE` | конфликт состояния/бизнес-правило |
| 422 | `VALIDATION_ERROR` | ошибки полей; `details.fields: [{path, message}]` |
| 429 | `RATE_LIMITED` | превышен лимит попыток входа |
| 500 | `INTERNAL_ERROR` | необработанная ошибка; детали только в логах по `request_id` |

Доменные коды, которые frontend обрабатывает специально: `APPOINTMENT_SLOT_CONFLICT` (обновить слоты и показать сообщение), `SCHEDULE_CONFLICTS_WITH_APPOINTMENTS` (показать список конфликтных записей), `INVALID_STATUS_TRANSITION` (обновить карточку), `CANCELLATION_CUTOFF_PASSED`.

## 3. Аутентификация и сессии

- Access JWT: 15 минут, HS256, claims `sub` (user_id), `tid` (tenant_id), `mid` (membership_id), `role`, `jti`, `exp`, `iat`. При каждом запросе проверяется, что membership активен, пользователь активен, tenant активен.
- Refresh: opaque 256-бит токен в cookie `refresh_token` (`HttpOnly; Secure; SameSite=Strict; Path=/api/v1/auth`), срок 30 дней, в БД — SHA-256 хеш. Каждый `/auth/refresh` ротирует токен. Повторное использование старого токена отзывает всё семейство и возвращает `401 TOKEN_REUSE_DETECTED`.
- Проверка Origin для `POST /auth/refresh`, `/auth/logout`, `/auth/switch-tenant`.

| Метод | Путь | Назначение |
| --- | --- | --- |
| POST | `/auth/login` | Вход `{email, password, tenant_slug?}`. Если у пользователя несколько активных membership и `tenant_slug` не указан — `409 TENANT_SELECTION_REQUIRED` с `details.memberships: [{tenant_name, tenant_slug}]`. Успех: `{access_token, token_type, expires_in, user, tenant, membership}` + Set-Cookie refresh |
| POST | `/auth/refresh` | Обновить access-токен по cookie, ротация refresh |
| POST | `/auth/logout` | Отозвать текущий refresh, очистить cookie |
| GET | `/auth/me` | Текущий пользователь, организация, роль, `employee_id`, `customer_id` |
| POST | `/auth/switch-tenant` | `{tenant_slug}` — переключиться на другую организацию (по refresh cookie), новая пара токенов |
| POST | `/auth/change-password` | `{current_password, new_password}`; отзывает все refresh-сессии, требует повторного входа |

## 4. Матрица прав

`own` для сотрудника означает `appointment.employee_id == membership.employee_id`.

| Ресурс | ADMIN | EMPLOYEE | CUSTOMER |
| --- | --- | --- | --- |
| Клиенты | чтение, создание, изменение, архив, теги | чтение, создание, изменение контактов/заметок/тегов; без смены статуса | только свой профиль через `/portal` |
| Сотрудники | полностью | только свой профиль (чтение) | — |
| Услуги и категории | полностью | чтение (активные и неактивные) | — |
| Расписание | полностью | чтение своего | — |
| Записи | все | только `own`: чтение, создание, изменение, статусы, оплата; без скидок | только свои через `/portal`, отмена до дедлайна |
| Оплаты | все, включая возвраты | просмотр и фиксация поступления по `own`; возвраты запрещены | только свои через `/portal` (read-only) |
| Аналитика, аудит, настройки, пользователи | полностью | — | — |
| Уведомления | журнал, шаблоны, retry | только свой inbox `/me/notifications` | — |
| `/portal/*` | — | — | только свои данные |

## 5. Организация и пользователи

| Метод | Путь | Доступ | Описание |
| --- | --- | --- | --- |
| GET | `/tenant` | staff | Профиль и настройки организации |
| PATCH | `/tenant` | ADMIN | Название, описание, контакты, адрес, `timezone`, `currency`, `slot_step_minutes`, `min_lead_minutes`, `max_advance_days`, `reminder_hours_before`, `cancellation_cutoff_hours` |
| GET | `/users` | ADMIN | Пользователи организации (memberships + user + привязки) |
| POST | `/users` | ADMIN | Создать пользователя и membership: `{email, full_name, password, role, employee_id?, customer_id?}` |
| GET | `/users/{user_id}` | ADMIN | Карточка доступа |
| PATCH | `/users/{user_id}` | ADMIN | `full_name`, `role`, `employee_id`, `customer_id`, `is_active` |
| POST | `/users/{user_id}/reset-password` | ADMIN | `{new_password}`; отзывает refresh-сессии пользователя |

Пароль при создании/сбросе — от 10 символов; администратор передаёт его сотруднику вне системы.

## 6. Клиенты

| Метод | Путь | Доступ | Описание |
| --- | --- | --- | --- |
| GET | `/customers` | staff | `q`, `status`, `tag_id`, `page`, `page_size`, `sort` (`-created_at`, `last_name`, `-last_visit_at` при наличии) |
| POST | `/customers` | staff | `{last_name, first_name, middle_name?, phone?, email?, birth_date?, notes?, tag_ids?}`; хотя бы один из phone/email |
| GET | `/customers/{id}` | staff | Карточка + теги + `stats` |
| PATCH | `/customers/{id}` | staff* | Контакты, ФИО, дата рождения, заметки, `tag_ids`; `status` — только ADMIN |
| GET | `/customers/{id}/stats` | staff | Всего визитов (COMPLETED), отмен, неявок, суммарно оплачено/возвращено, средний чек, первый/последний визит, ближайшая запись |
| GET | `/customers/{id}/interactions` | staff | История заметок/звонков/сообщений |
| POST | `/customers/{id}/interactions` | staff | `{type, content}` |
| GET | `/tags` | staff | Теги организации |
| POST | `/tags` | ADMIN | `{name, color}` |
| PATCH | `/tags/{id}` | ADMIN | `{name, color}` |
| DELETE | `/tags/{id}` | ADMIN | Удалить тег (связи с клиентами удаляются) |

История записей — `GET /appointments?customer_id=...`, история оплат — `GET /payments?customer_id=...`.

## 7. Сотрудники

| Метод | Путь | Доступ | Описание |
| --- | --- | --- | --- |
| GET | `/employees` | staff | `q`, `status`, `service_id`, `page`, `page_size`; EMPLOYEE видит только себя |
| POST | `/employees` | ADMIN | Профиль специалиста |
| GET | `/employees/{id}` | staff | Профиль + услуги + доступ к системе (если есть) |
| PATCH | `/employees/{id}` | ADMIN | ФИО, контакты, специализации, био, цвет, `status` |
| PUT | `/employees/{id}/services` | ADMIN | `{service_ids: [...]}` — полная замена привязок |
| GET | `/employees/{id}/schedule` | staff (своё — EMPLOYEE) | Недельные правила, overrides и time-off (опционально `date_from/date_to`) |
| PUT | `/employees/{id}/schedule/weekly` | ADMIN | `{rules: [{weekday, start_time, end_time, kind}]}` — полная замена недельных правил с проверкой конфликтов |
| PUT | `/employees/{id}/schedule/overrides/{date}` | ADMIN | `{kind: CUSTOM_HOURS или DAY_OFF, note?, intervals?: [{start_time,end_time,kind}]}` — upsert индивидуального расписания на дату |
| DELETE | `/employees/{id}/schedule/overrides/{date}` | ADMIN | Удалить override (возврат к недельному правилу) |
| GET | `/employees/{id}/time-off` | staff (своё — EMPLOYEE) | `date_from`, `date_to` |
| POST | `/employees/{id}/time-off` | ADMIN | `{start_date, end_date, reason?}`; проверка конфликтов с будущими активными записями |
| DELETE | `/employees/{id}/time-off/{time_off_id}` | ADMIN | Удалить отпуск/выходной |

## 8. Каталог услуг

| Метод | Путь | Доступ | Описание |
| --- | --- | --- | --- |
| GET | `/services` | staff | `q`, `category_id`, `is_active`, `employee_id`, `page`, `page_size` |
| POST | `/services` | ADMIN | `{name, description?, category_id?, price_minor, duration_minutes, buffer_before_minutes?, buffer_after_minutes?}`; валюта = валюта организации |
| GET | `/services/{id}` | staff | Услуга + привязанные сотрудники |
| PATCH | `/services/{id}` | ADMIN | Изменение полей, включая `is_active`; изменение цены фиксируется в аудите как `SERVICE_PRICE_CHANGED` |
| PUT | `/services/{id}/employees` | ADMIN | `{employee_ids: [...]}` — полная замена привязок (та же связь, что в `/employees/{id}/services`) |
| GET | `/service-categories` | staff | Список категорий |
| POST | `/service-categories` | ADMIN | `{name, description?, sort_order?}` |
| PATCH | `/service-categories/{id}` | ADMIN | Изменение категории |
| DELETE | `/service-categories/{id}` | ADMIN | Только если в категории нет услуг |

## 9. Доступность

| Метод | Путь | Доступ | Описание |
| --- | --- | --- | --- |
| GET | `/availability/slots` | staff (EMPLOYEE — только для себя) | `service_id`, `employee_id`, `date_from`, `date_to` (≤ 31 день). Возвращает `{timezone, service_id, employee_id, days: [{date, slots: [{start_at, end_at}]}]}` |

Правила расчёта описаны в [02-data-model.md, раздел 3.2](02-data-model.md#32-расчёт-доступности). `employee_id` обязателен; если услуга не привязана к сотруднику или кто-то неактивен — `422 SERVICE_NOT_AVAILABLE_FOR_EMPLOYEE`. Слоты возвращаются только для дат в пределах `[сегодня, сегодня + max_advance_days]` и с учётом `min_lead_minutes`.

## 10. Записи

| Метод | Путь | Доступ | Описание |
| --- | --- | --- | --- |
| GET | `/appointments` | staff | `date_from`, `date_to`, `employee_id`, `customer_id`, `service_id`, `status` (можно несколько), `q` (клиент/телефон), `page`, `page_size`, `sort` (`starts_at`, `-starts_at`). EMPLOYEE принудительно ограничен `own` |
| POST | `/appointments` | staff | Создание записи (см. ниже RN-1) |
| GET | `/appointments/{id}` | staff (own — EMPLOYEE) | Запись + снимок услуги + клиент + сотрудник + `payment_summary` + `allowed_actions` |
| PATCH | `/appointments/{id}` | staff (own — EMPLOYEE) | Редактирование/перенос (RN-2) |
| POST | `/appointments/{id}/confirm` | staff (own) | `BOOKED → CONFIRMED` |
| POST | `/appointments/{id}/cancel` | staff (own) | `BOOKED` или `CONFIRMED` → `CANCELLED`, тело `{reason?}` |
| POST | `/appointments/{id}/complete` | staff (own) | `BOOKED` или `CONFIRMED` → `COMPLETED`, только при `now >= starts_at` |
| POST | `/appointments/{id}/no-show` | staff (own) | `BOOKED` или `CONFIRMED` → `NO_SHOW`, только при `now >= starts_at`, тело `{comment?}` |
| GET | `/appointments/{id}/events` | staff (own) | История изменений записи |

### RN-1. Создание записи

```json
POST /appointments
{
  "customer_id": "…",
  "service_id": "…",
  "employee_id": "…",
  "starts_at": "2026-01-15T10:00:00+03:00",
  "client_comment": "…",
  "internal_note": "…",
  "discount": { "type": "PERCENT", "value": 10 }
}
```

Проверки и вычисления (в одной транзакции):

1. Клиент, услуга, сотрудник принадлежат tenant; сотрудник и услуга активны; услуга привязана к сотруднику.
2. `starts_at` — один из допустимых слотов сотрудника для этой услуги (рабочие интервалы, буферы, `min_lead`, `max_advance`, отсутствие пересечений). Для `EMPLOYEE` `employee_id` обязан совпадать с его профилем; скидка запрещена.
3. Сервер вычисляет `ends_at`, `blocked_start_at`, `blocked_end_at`, снимок услуги, `discount_amount_minor`, `total_due_minor`. Клиентские значения цены/итога игнорируются (их нет в DTO).
4. `INSERT` + flush; нарушение exclusion constraint → `409 APPOINTMENT_SLOT_CONFLICT`.
5. В той же транзакции: `appointment_events(CREATED)`, `audit_logs(APPOINTMENT_CREATED)`, уведомления (подтверждение клиенту, in-app сотрудникам, напоминание клиенту на `starts_at - reminder_hours_before`).
6. Ответ `201` — запись с `payment_summary` (`total_due_minor`, `paid_minor`, `refunded_minor`, `balance_minor`, `payment_status`).

### RN-2. Редактирование и перенос

`PATCH /appointments/{id}` принимает любые из полей: `service_id`, `employee_id`, `starts_at`, `discount`, `client_comment`, `internal_note`.

- Для терминальных статусов (`COMPLETED`, `CANCELLED`, `NO_SHOW`) разрешены только `client_comment` и `internal_note`.
- Если меняются `service_id`, `employee_id` или `starts_at` — запись заново валидируется как слот (RN-1, шаги 1–4). При смене `service_id` снимок услуги и `base_price_minor` берутся по текущему прайсу; при изменении только времени/сотрудника снимок цены сохраняется.
- При изменении `discount`/`service_id`: `total_due_minor >= net_paid`, иначе `409 APPOINTMENT_HAS_PAYMENTS`.
- `EMPLOYEE` не может менять `discount` и `employee_id` (только свой); ADMIN может изменить сотрудника на любого подходящего.
- Если изменились `starts_at` или `employee_id` — тип события `RESCHEDULED`, иначе `UPDATED`. Все `PENDING`-уведомления записи отменяются; создаются уведомления о переносе (или об изменении) и новое напоминание.
- Конкурентный перенос в занятый слот → `409 APPOINTMENT_SLOT_CONFLICT`; исходная запись остаётся без изменений (rollback).

### Жизненный цикл

```mermaid
stateDiagram-v2
    [*] --> BOOKED: create
    BOOKED --> CONFIRMED: confirm
    BOOKED --> CANCELLED: cancel
    BOOKED --> COMPLETED: complete (now >= starts_at)
    BOOKED --> NO_SHOW: no-show (now >= starts_at)
    CONFIRMED --> CANCELLED: cancel
    CONFIRMED --> COMPLETED: complete (now >= starts_at)
    CONFIRMED --> NO_SHOW: no-show (now >= starts_at)
    COMPLETED --> [*]
    CANCELLED --> [*]
    NO_SHOW --> [*]
```

- Активные статусы: `BOOKED`, `CONFIRMED` — только они участвуют в exclusion constraint и могут быть перенесены/отредактированы по времени.
- `COMPLETED`, `CANCELLED`, `NO_SHOW` — терминальные. Повторный переход или недопустимое действие → `409 INVALID_STATUS_TRANSITION`.
- Отмена не делает возврат автоматически: если были оплаты, администратор оформляет возврат отдельно.
- Завершение и неявка до `starts_at` → `409 INVALID_STATUS_TRANSITION` (или `APPOINTMENT_NOT_STARTED`).
- Уведомления: создание → подтверждение; confirm → подтверждение; cancel → отмена; перенос → перенос; completion → thank-you (опционально шаблоном); напоминание создаётся при бронировании/переносе.

## 11. Оплаты

| Метод | Путь | Доступ | Описание |
| --- | --- | --- | --- |
| GET | `/payments` | ADMIN; EMPLOYEE — только по своим записям | `date_from`, `date_to` (по `paid_at` в tz организации), `customer_id`, `appointment_id`, `method`, `kind`, `page`, `page_size` |
| POST | `/appointments/{appointment_id}/payments` | staff (own — EMPLOYEE) | `{amount_minor > 0, method, paid_at?, note?}`; поступление (`RECEIVED`). Запрещено для `CANCELLED` и при отсутствии остатка |
| POST | `/payments/{payment_id}/refund` | ADMIN | `{amount_minor > 0, method?, note?}`; создаёт запись `REFUND`. Сумма ≤ `net_paid` записи |

Ответ на создание платежа/возврата — обновлённый `payment_summary` записи и созданная запись. `GET /appointments/{id}` и список записей содержат `payment_summary`.

## 12. Уведомления

| Метод | Путь | Доступ | Описание |
| --- | --- | --- | --- |
| GET | `/notifications` | ADMIN | Журнал: `status`, `channel`, `event_type`, `appointment_id`, `customer_id`, `date_from`, `date_to`, `page`, `page_size` |
| GET | `/notifications/{id}` | ADMIN | Детали: получатель, тело, попытки, ошибка |
| POST | `/notifications/{id}/retry` | ADMIN | `FAILED → PENDING`, сброс `next_attempt_at` |
| GET | `/notification-templates` | ADMIN | Шаблоны с кодами, каналами, доступными плейсхолдерами и признаком настроенного канала |
| PATCH | `/notification-templates/{id}` | ADMIN | `{subject?, body?, is_active?}`; изменение фиксируется в аудите |
| GET | `/me/notifications` | staff | Входящие in-app уведомления текущего пользователя: `unread_only`, `page`, `page_size`; в ответе `unread_count` |
| POST | `/me/notifications/{id}/read` | staff | Отметить прочитанным |
| POST | `/me/notifications/read-all` | staff | Отметить все прочитанными |

## 13. Аналитика

| Метод | Путь | Доступ | Описание |
| --- | --- | --- | --- |
| GET | `/analytics/summary` | ADMIN | `date_from`, `date_to`, `employee_id?`: количество записей, завершённых, отмен, неявок, выручка, новые клиенты, повторные визиты, средний чек, загрузка специалистов |
| GET | `/analytics/revenue` | ADMIN | `date_from`, `date_to`, `group_by` (`day`, `week` или `month`), `employee_id?`: ряд поступлений и возвратов |
| GET | `/analytics/employees` | ADMIN | `date_from`, `date_to`: по специалистам — записи, завершённые, отмены, неявки, выручка, загрузка % |
| GET | `/analytics/services` | ADMIN | `date_from`, `date_to`, `limit?`: популярные услуги — количество, выручка, отмены |
| GET | `/analytics/customers` | ADMIN | `date_from`, `date_to`: новые клиенты, повторные визиты, доля повторных, топ клиентов по выручке |

**Определения метрик (единые для backend и UI):**

- Период анализа — по `appointments.starts_at` в tz организации, если не указано иное.
- `appointments_total` — все записи с `starts_at` в периоде (включая отменённые).
- `completed_count`, `cancelled_count`, `no_show_count` — по соответствующим статусам.
- `new_customers` — клиенты, созданные в периоде (по `customers.created_at` в tz организации).
- `repeat_visits` — `COMPLETED`-записи в периоде, у клиента которых есть хотя бы один `COMPLETED`-визит с `starts_at` раньше начала периода.
- `revenue_received_minor` — `SUM(RECEIVED) - SUM(REFUND)` по `payments.paid_at` в периоде (кассовый метод; основная «Выручка» на Dashboard).
- `revenue_completed_minor` — `SUM(appointments.total_due_minor)` по `COMPLETED`-записям периода (начисленная выручка по визитам).
- `average_check_minor` — `revenue_completed_minor / completed_count` (0, если визитов нет).
- Загрузка специалиста: `booked_minutes / available_minutes * 100`, где `booked_minutes` — сумма `(blocked_end_at - blocked_start_at)` записей в статусах `BOOKED, CONFIRMED, COMPLETED, NO_SHOW` с `starts_at` в периоде; `available_minutes` — суммарная длительность эффективных рабочих интервалов (после вычета перерывов и time-off) в периоде. `CANCELLED` не занимает время. При `available_minutes = 0` загрузка = 0.
- Для `EMPLOYEE` аналитика недоступна; свои показатели он видит в календаре.

## 14. Аудит

| Метод | Путь | Доступ | Описание |
| --- | --- | --- | --- |
| GET | `/audit-logs` | ADMIN | `actor_user_id`, `entity_type`, `entity_id`, `action`, `date_from`, `date_to`, `page`, `page_size`; сортировка по `created_at DESC` |

Журнал только для чтения; API изменения и удаления отсутствуют.

## 15. Кабинет клиента (`/portal`)

| Метод | Путь | Доступ | Описание |
| --- | --- | --- | --- |
| GET | `/portal/appointments` | CUSTOMER | Свои записи: `scope` (`upcoming` или `past`), `page`, `page_size`; только данные своей записи (без `internal_note`) |
| GET | `/portal/appointments/{id}` | CUSTOMER | Своя запись |
| POST | `/portal/appointments/{id}/cancel` | CUSTOMER | Отмена своей активной записи, если до `starts_at` не меньше `cancellation_cutoff_hours`; иначе `403 CANCELLATION_CUTOFF_PASSED`. Уведомляет сотрудников |
| PATCH | `/portal/profile` | CUSTOMER | `{phone?, email?}` — контакты для связи; проверка уникальности телефона |

Онлайн-создание записи клиентом в MVP не входит; клиент может существовать без учётной записи, а его записи создаёт администратор/сотрудник.

## 16. Служебные эндпоинты

| Метод | Путь | Описание |
| --- | --- | --- |
| GET | `/health/live` | `200 {"status":"ok"}` без проверки БД |
| GET | `/health/ready` | `200` если БД доступна, иначе `503` |
