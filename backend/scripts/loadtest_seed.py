"""Prepare a copy of the database for load tests (NF-02, NF-07; report 7.2).

Refuses to run unless the database name ends with "_loadtest", so the dev or production data
is never touched. Run inside the backend container started with the load-test override:

    docker compose -f infra/docker-compose.yml -f infra/docker-compose.loadtest.yml \
        exec -T backend python scripts/loadtest_seed.py --buyers 200

Creates buyer accounts load001..loadNNN@loadtest.aspectra.vn and one category manager
(loadmgr@...), all with the same password, and raises the stock of every active product so
that ordering in the NF-02 scenario never runs out (NF-07 sets its own stock through the API).
"""

import argparse
import asyncio

from sqlalchemy import select, update
from sqlalchemy.engine import make_url

from app.core.config import get_settings
from app.core.db import get_engine, get_sessionmaker
from app.core.security import hash_password
from app.models import Product, User
from app.models.enums import ProductStatus, UserRole

DOMAIN = "loadtest.aspectra.vn"
PASSWORD = "LoadTest#2026"
STOCK = 1_000_000


def buyer_email(i: int) -> str:
    return f"load{i:03d}@{DOMAIN}"


async def seed(buyers: int) -> None:
    database = make_url(get_settings().database_url).database or ""
    if not database.endswith("_loadtest"):
        raise SystemExit(f"Refusing to seed '{database}': only *_loadtest databases.")
    password_hash = hash_password(PASSWORD)  # same password: hash once
    wanted = [
        (buyer_email(i), f"Khách thử tải {i:03d}", UserRole.BUYER) for i in range(1, buyers + 1)
    ]
    wanted.append((f"loadmgr@{DOMAIN}", "Quản lý ngành hàng (thử tải)", UserRole.CATEGORY_MANAGER))
    async with get_sessionmaker()() as db:
        existing = set(await db.scalars(select(User.email).where(User.email.like(f"%@{DOMAIN}"))))
        for email, name, role in wanted:
            if email not in existing:
                db.add(User(email=email, password_hash=password_hash, full_name=name, role=role))
        await db.execute(
            update(Product).where(Product.status == ProductStatus.ACTIVE).values(stock=STOCK)
        )
        await db.commit()
        created = len([w for w in wanted if w[0] not in existing])
    await get_engine().dispose()
    print(f"{database}: {created} accounts created, {len(existing)} already there; stock={STOCK}")


if __name__ == "__main__":
    parser = argparse.ArgumentParser()
    parser.add_argument("--buyers", type=int, default=200)
    asyncio.run(seed(parser.parse_args().buyers))
