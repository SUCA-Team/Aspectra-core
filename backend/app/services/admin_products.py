"""UC15: product catalogue and manual stock adjustments (category manager).

Every stock change goes through InventoryService and leaves an inventory_movements row, so the
current stock always matches its history (report 5.3.5). Orders adjust stock on their own (C9, B7).
"""

from sqlalchemy import exists, select
from sqlalchemy.exc import IntegrityError
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.errors import AppError
from app.models import Brand, InventoryMovement, Order, Product, User
from app.models.enums import ProductStatus
from app.repositories.catalog import CatalogRepository
from app.schemas.admin_products import (
    ProductColumn,
    ProductIn,
    StockMovementCreated,
    StockMovementIn,
    StockMovementOut,
    StockState,
)
from app.schemas.catalog import ProductDetail
from app.schemas.common import SortOrder
from app.services.catalog import CatalogService, not_found
from app.services.inventory import InventoryService

# New products have no UIT-ViSFD reviews; they join the simulated catalogue group (5.2.6).
NEW_PRODUCT_GROUP = "B"


def sku_exists() -> AppError:
    message = "Mã sản phẩm đã tồn tại."
    return AppError(409, "SKU_EXISTS", message, fields={"sku": message})


class ProductAdminService:
    def __init__(self, db: AsyncSession) -> None:
        self.db = db
        self.repo = CatalogRepository(db)
        self.catalog = CatalogService(db)
        self.inventory = InventoryService(db)

    async def search(
        self,
        *,
        q: str | None,
        brand_id: int | None,
        stock_state: StockState | None,
        status: ProductStatus | None,
        sort_by: ProductColumn | None,
        order: SortOrder,
        offset: int,
        limit: int,
    ) -> tuple[list[ProductDetail], int]:
        rows, total = await self.repo.admin_search(
            q=q.strip() if q else None,
            brand_id=brand_id,
            stock_state=stock_state,
            status=status,
            sort_by=sort_by,
            descending=order == "desc",
            offset=offset,
            limit=limit,
        )
        return await self.catalog.details(rows), total

    async def get(self, product_id: int) -> ProductDetail:
        return await self.catalog.detail(product_id)

    async def _check(self, data: ProductIn, product_id: int | None) -> None:
        if await self.db.get(Brand, data.brand_id) is None:
            message = "Hãng không tồn tại."
            raise AppError(422, "VALIDATION_ERROR", message, fields={"brand_id": message})
        clash = select(exists().where(Product.sku == data.sku, Product.id != (product_id or 0)))
        if await self.db.scalar(clash):  # 3a
            raise sku_exists()

    async def _save(self) -> None:
        try:
            await self.db.commit()
        except IntegrityError:  # same SKU saved by someone else in the meantime
            await self.db.rollback()
            raise sku_exists() from None

    async def create(self, data: ProductIn) -> ProductDetail:
        await self._check(data, None)
        images = data.images or []
        product = Product(
            brand_id=data.brand_id,
            sku=data.sku,
            name=data.name,
            price=data.price,
            description=data.description,
            specs=data.specs or {},
            images=images,
            image_url=images[0] if images else None,
            data_group=NEW_PRODUCT_GROUP,
            stock=0,  # stock only enters through a restock movement
        )
        self.db.add(product)
        await self._save()
        return await self.get(product.id)

    async def update(self, product_id: int, data: ProductIn) -> ProductDetail:
        product = await self.db.get(Product, product_id, with_for_update=True)
        if product is None:
            raise not_found()
        await self._check(data, product_id)
        product.brand_id, product.sku = data.brand_id, data.sku
        product.name, product.price = data.name, data.price
        if "description" in data.model_fields_set:
            product.description = data.description
        if data.specs is not None:
            product.specs = data.specs
        if data.images is not None:
            product.images = data.images
            product.image_url = data.images[0] if data.images else None
        await self._save()
        return await self.get(product_id)

    async def set_status(self, product_id: int, status: ProductStatus) -> ProductDetail:
        """2a, TC-51: a discontinued product leaves the shop and cannot be added to a cart; cart
        lines show it as discontinued; orders and reviews keep pointing to it."""
        product = await self.db.get(Product, product_id, with_for_update=True)
        if product is None:
            raise not_found()
        product.status = status
        await self.db.commit()
        return await self.get(product_id)

    # ---- stock -----------------------------------------------------------------------------

    async def movements(self, product_id: int) -> list[StockMovementOut]:
        if await self.db.get(Product, product_id) is None:
            raise not_found()
        rows = await self.db.execute(
            select(InventoryMovement, User.full_name, Order.code)
            .outerjoin(User, User.id == InventoryMovement.actor_id)
            .outerjoin(Order, Order.id == InventoryMovement.order_id)
            .where(InventoryMovement.product_id == product_id)
            .order_by(InventoryMovement.created_at.desc(), InventoryMovement.id.desc())
        )
        return [_movement_out(m, actor, code) for m, actor, code in rows.all()]

    async def adjust(
        self, user: User, product_id: int, data: StockMovementIn
    ) -> StockMovementCreated:
        products = await self.inventory.lock([product_id])  # serialised with checkouts
        product = products.get(product_id)
        if product is None:
            raise not_found()
        movement = await self.inventory.adjust(
            product, data.reason, data.quantity, user.id, data.note
        )
        await self.db.commit()
        return StockMovementCreated(
            stock=product.stock, movement=_movement_out(movement, user.full_name, None)
        )


def _movement_out(
    m: InventoryMovement, actor: str | None, order_code: str | None
) -> StockMovementOut:
    return StockMovementOut(
        id=m.id,
        reason=m.reason,
        quantity=m.quantity,
        note=m.note,
        actor=actor,
        order_code=order_code,
        created_at=m.created_at,
    )
