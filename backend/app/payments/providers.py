"""PaymentProvider (report 5.3.4, Hình 5.13): no real payment gateway is ever called.
CodProvider: pay on delivery. MockOnlineProvider: server-side simulated online payment whose
page shows the amount, a QR code and two buttons (confirm / cancel). A real provider can replace
MockOnlineProvider without touching OrderService."""

import secrets
from dataclasses import dataclass
from typing import Protocol

from sqlalchemy.ext.asyncio import AsyncSession

from app.models import Order, Payment
from app.models.enums import OrderStatus, PaymentMethod, PaymentStatus


@dataclass(frozen=True)
class PaymentStart:
    payment: Payment
    initial_status: OrderStatus
    redirect_url: str | None


class PaymentProvider(Protocol):
    initial_status: OrderStatus  # order status right after checkout (Hình 5.23)

    async def start(self, db: AsyncSession, order: Order) -> PaymentStart: ...


class CodProvider:
    initial_status = OrderStatus.PENDING_CONFIRMATION

    async def start(self, db: AsyncSession, order: Order) -> PaymentStart:
        payment = Payment(order_id=order.id, amount=order.total, status=PaymentStatus.PENDING)
        db.add(payment)
        await db.flush()
        return PaymentStart(payment, self.initial_status, None)


class MockOnlineProvider:
    initial_status = OrderStatus.PENDING_PAYMENT

    def __init__(self, page_prefix: str) -> None:
        self.page_prefix = page_prefix.rstrip("/")

    async def start(self, db: AsyncSession, order: Order) -> PaymentStart:
        payment = Payment(
            order_id=order.id,
            amount=order.total,
            status=PaymentStatus.PENDING,
            mock_ref=f"MP{secrets.token_hex(8).upper()}",
        )
        db.add(payment)
        await db.flush()
        return PaymentStart(payment, self.initial_status, f"{self.page_prefix}/{payment.id}")


def provider_for(method: PaymentMethod, page_prefix: str) -> PaymentProvider:
    if method == PaymentMethod.COD:
        return CodProvider()
    return MockOnlineProvider(page_prefix)
