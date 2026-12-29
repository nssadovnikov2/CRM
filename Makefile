.PHONY: up down build logs ps migrate revision test lint format types openapi create-tenant shell

DC = docker compose

up:
	$(DC) up -d --build

down:
	$(DC) down

build:
	$(DC) build

logs:
	$(DC) logs -f api worker

ps:
	$(DC) ps

migrate:
	$(DC) exec api alembic upgrade head

revision:
	$(DC) exec api alembic revision --autogenerate -m "$(m)"

test:
	$(DC) exec -e APP_ENV=test -e DATABASE_URL=postgresql+asyncpg://crm:crm@db:5432/crm_test api pytest -q

lint:
	$(DC) exec api ruff check app tests
	$(DC) exec api mypy app

format:
	$(DC) exec api ruff format app tests
	$(DC) exec api ruff check --fix app tests

create-tenant:
	$(DC) exec api python -m app.cli create-tenant $(ARGS)

shell:
	$(DC) exec api python
