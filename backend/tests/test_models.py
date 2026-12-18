"""ORM models must match the migrated database exactly (columns, types, nullability, keys,
unique constraints, indexes). If this fails, a model and a migration disagree."""

import asyncio
import uuid

import pytest
from alembic import command
from alembic.autogenerate import compare_metadata
from alembic.migration import MigrationContext
from sqlalchemy import create_engine, select
from sqlalchemy.ext.asyncio import async_sessionmaker, create_async_engine

from app.models import Base, Brand, Order, Product, User
from app.models.enums import OrderStatus, PaymentMethod, ProductStatus, UserRole
from tests.conftest import alembic_config


def test_all_25_tables_are_mapped():
    assert len(Base.metadata.tables) == 25


@pytest.fixture
def migrated_url(temp_db_url):
    command.upgrade(alembic_config(temp_db_url), "head")
    return temp_db_url


def test_models_match_migrated_schema(migrated_url):
    engine = create_engine(migrated_url)
    try:
        with engine.connect() as conn:
            ctx = MigrationContext.configure(
                conn,
                opts={
                    "compare_type": True,
                    "include_name": lambda name, type_, _: (
                        not (type_ == "table" and name == "alembic_version")
                    ),
                },
            )
            diff = compare_metadata(ctx, Base.metadata)
    finally:
        engine.dispose()
    assert diff == [], "\n".join(map(str, diff))


def test_roundtrip_money_and_enums(migrated_url):
    """Write and read through the async engine used by the app: Money -> int, enums -> StrEnum."""

    async def run() -> None:
        engine = create_async_engine(migrated_url)
        try:
            async with async_sessionmaker(engine)() as s:
                brand = Brand(name="Samsung")
                user = User(email="a@x.vn", password_hash="h", full_name="A", role=UserRole.BUYER)
                s.add_all([brand, user])
                await s.flush()
                s.add(
                    Product(
                        brand_id=brand.id,
                        sku="A03",
                        name="Galaxy A51",
                        price=6_990_000,
                        data_group="A",
                    )
                )
                s.add(
                    Order(
                        code="DH0001",
                        user_id=user.id,
                        idempotency_key=uuid.uuid4(),
                        status=OrderStatus.PENDING_CONFIRMATION,
                        payment_method=PaymentMethod.COD,
                        subtotal=6_990_000,
                        shipping_fee=30_000,
                        total=7_020_000,
                        recipient_name="A",
                        phone="090",
                        address="HCM",
                    )
                )
                await s.commit()

            async with async_sessionmaker(engine)() as s:
                product = (await s.execute(select(Product))).scalar_one()
                order = (await s.execute(select(Order))).scalar_one()
        finally:
            await engine.dispose()

        assert product.price == 6_990_000 and type(product.price) is int
        assert product.status is ProductStatus.ACTIVE  # server default, read back as enum
        assert product.specs == {} and product.stock == 0
        assert order.total == 7_020_000 and type(order.total) is int
        assert order.payment_method is PaymentMethod.COD

    asyncio.run(run())
