import argparse
import asyncio
import getpass
import sys
from collections.abc import Sequence

from pydantic import ValidationError

from app.core.db import SessionLocal
from app.core.errors import AppError
from app.modules.tenants.schemas import TenantBootstrap
from app.modules.tenants.service import bootstrap_tenant


async def _create_tenant(args: argparse.Namespace) -> int:
    password = args.admin_password
    if not password:
        if not sys.stdin.isatty():
            print(
                "Ошибка: укажите --admin-password или запустите команду в интерактивном терминале",
                file=sys.stderr,
            )
            return 2
        password = getpass.getpass("Пароль администратора (мин. 10 символов): ")
        repeated = getpass.getpass("Повторите пароль: ")
        if password != repeated:
            print("Ошибка: пароли не совпадают", file=sys.stderr)
            return 2

    try:
        data = TenantBootstrap(
            name=args.name,
            slug=args.slug,
            admin_email=args.admin_email,
            admin_password=password,
            admin_full_name=args.admin_full_name,
            timezone=args.timezone,
            currency=args.currency,
        )
    except ValidationError as exc:
        for error in exc.errors():
            location = ".".join(str(part) for part in error.get("loc", ()))
            print(f"Ошибка валидации {location}: {error.get('msg')}", file=sys.stderr)
        return 2

    async with SessionLocal() as session:
        try:
            result = await bootstrap_tenant(session, data)
        except AppError as exc:
            print(f"Ошибка: {exc.message} ({exc.code})", file=sys.stderr)
            return 1

    print(f"Организация создана: {result.tenant.name} (slug: {result.tenant.slug})")
    print(f"Администратор: {result.admin.email}")
    return 0


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(prog="python -m app.cli", description="CRM management CLI")
    subparsers = parser.add_subparsers(dest="command", required=True)

    create = subparsers.add_parser("create-tenant", help="Создать организацию и администратора")
    create.add_argument("--name", required=True, help="Название организации")
    create.add_argument("--slug", required=True, help="Уникальный slug (латиница, цифры, дефис)")
    create.add_argument("--admin-email", required=True)
    create.add_argument("--admin-password", default="")
    create.add_argument("--admin-full-name", default="Администратор")
    create.add_argument("--timezone", default="Europe/Moscow")
    create.add_argument("--currency", default="RUB")
    create.set_defaults(func=_create_tenant)
    return parser


def main(argv: Sequence[str] | None = None) -> int:
    parser = build_parser()
    args = parser.parse_args(argv)
    return asyncio.run(args.func(args))


if __name__ == "__main__":
    raise SystemExit(main())
