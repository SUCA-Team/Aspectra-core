"""InventoryService (report 5.3.4): the only place that changes products.stock. Every change
writes an inventory_movements row (DR-02)."""

from dataclasses import dataclass

from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.errors import AppError
from app.models import InventoryMovement, Product
from app.models.enums import ProductStatus, StockReason


@dataclass(frozen=True)
class Shortage:
    product_id: int
    name: str
    requested: int
    available: int


class InventoryService:
    def __init__(self, db: AsyncSession) -> None:
        self.db = db

    async def lock(self, product_ids: list[int]) -> dict[int, Product]:
        """SELECT ... FOR UPDATE, in id order so concurrent checkouts never deadlock (NF-07)."""
        rows = await self.db.scalars(
            select(Product)
            .where(Product.id.in_(product_ids))
            .order_by(Product.id)
            .with_for_update()
        )
        return {p.id: p for p in rows}

    @staticmethod
    def check(products: dict[int, Product], quantities: dict[int, int]) -> None:
        """Raise 409 OUT_OF_STOCK listing every product that is short or discontinued (UC25 3b).
        Call after lock(), before writing anything."""
        shortages = []
        for pid, qty in quantities.items():
            p = products.get(pid)
            available = p.stock if p is not None and p.status == ProductStatus.ACTIVE else 0
            if available < qty:
                shortages.append(Shortage(pid, p.name if p else str(pid), qty, available))
        if shortages:
            raise out_of_stock(shortages)

    async def subtract(
        self, order_id: int, products: dict[int, Product], quantities: dict[int, int]
    ) -> None:
        """Subtract stock of locked, checked products for an order (reason = order)."""
        for pid, qty in quantities.items():
            products[pid].stock -= qty
            self.db.add(
                InventoryMovement(
                    product_id=pid, quantity=-qty, reason=StockReason.ORDER, order_id=order_id
                )
            )
        await self.db.flush()

    async def release(self, order_id: int, quantities: dict[int, int]) -> None:
        """Give stock back when an order is cancelled (UC26 7a, UC27)."""
        products = await self.lock(sorted(quantities))
        for pid, qty in quantities.items():
            products[pid].stock += qty
            self.db.add(
                InventoryMovement(
                    product_id=pid, quantity=qty, reason=StockReason.ORDER_CANCEL, order_id=order_id
                )
            )
        await self.db.flush()


def stock_message(available: int) -> str:
    return f"Chỉ còn {available} chiếc." if available else "Đã hết hàng."


def out_of_stock(shortages: list[Shortage]) -> AppError:
    return AppError(
        409,
        "OUT_OF_STOCK",
        "Một số sản phẩm không đủ hàng: "
        + "; ".join(f"{s.name} (còn {s.available})" for s in shortages)
        + ".",
        fields={str(s.product_id): stock_message(s.available) for s in shortages},
    )
