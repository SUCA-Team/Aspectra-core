"""Small catalogue for batch tests: aspects + priors, an active model, products, reviews."""

from datetime import UTC, datetime

from sqlalchemy import insert
from sqlalchemy.ext.asyncio import AsyncSession

from app.batch.reference_data import ASPECTS
from app.models import Aspect, AspectPrior, Brand, ModelVersion, Product, Review
from app.models.enums import ModelStatus, ReviewSource

P_POS, P_NEG = 0.56, 0.30


async def seed_catalog(db: AsyncSession, n_products: int = 3) -> dict:
    for i, (code, name) in enumerate(ASPECTS, start=1):
        db.add(Aspect(code=code, name_vi=name, sort_order=i))
    await db.flush()
    for code, _ in ASPECTS:
        db.add(AspectPrior(aspect_code=code, p_global=P_POS, p_global_neg=P_NEG, c_value=8))
    model = ModelVersion(
        name="test-model",
        encoder="test",
        artifact_path="builtin:test",
        temperature=1.0,
        tau=0.80,
        others_threshold=0.39,
        status=ModelStatus.ACTIVE,
        approved_at=datetime.now(UTC),
    )
    brand = Brand(name="Novaa")
    db.add_all([model, brand])
    await db.flush()
    products = [
        Product(
            brand_id=brand.id,
            sku=f"P{i}",
            name=f"Novaa P{i}",
            price=1_000_000,
            data_group="B",
            stock=5,
        )
        for i in range(n_products)
    ]
    db.add_all(products)
    await db.commit()
    return {"model": model, "products": [p.id for p in products]}


_counter = iter(range(10**9))


async def add_reviews(db: AsyncSession, product_id: int, scripts: list[str]) -> list[int]:
    rows = [
        {
            "product_id": product_id,
            "source": ReviewSource.VISFD,
            "source_ref": f"test:{next(_counter)}",
            "content": s,
            "star": 4,
        }
        for s in scripts
    ]
    ids = (await db.scalars(insert(Review).returning(Review.id), rows)).all()
    await db.commit()
    return list(ids)
