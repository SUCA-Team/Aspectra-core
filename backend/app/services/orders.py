"""OrderService (report 5.3.4, Hình 5.13, Hình 5.23): the only place that changes order status.
UC25 (checkout), UC26 (payment result), UC27 (buyer's orders and cancellation).

NF-07: checkout runs in one transaction that locks the product rows (InventoryService), so the
last unit is sold once; Idempotency-Key (UNIQUE user_id, idempotency_key) returns the existing
order on a resend; the payment row is locked when its result is recorded, and only a pending
payment can succeed, so an order has at most one successful payment.
"""

import secrets
import uuid
from datetime import datetime
from zoneinfo import ZoneInfo

from sqlalchemy import delete, func, select, text
from sqlalchemy.exc import IntegrityError
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.config import Settings
from app.core.errors import AppError
from app.models import CartItem, Order, OrderItem, OrderStatusHistory, Payment, Review, User
from app.models.enums import OrderStatus, PaymentMethod, PaymentStatus
from app.payments.providers import provider_for
from app.schemas.orders import (
    CheckoutIn,
    CheckoutOut,
    MockPayOut,
    MockPayPage,
    OrderDetail,
    OrderItemOut,
    OrderSummary,
    StatusChange,
)
from app.services.inventory import InventoryService

CHECKOUT_LOCK_NS = 0x4F52  # "OR": advisory-lock namespace for checkouts
BUYER_CANCELLABLE = (OrderStatus.PENDING_PAYMENT, OrderStatus.PENDING_CONFIRMATION)


def order_not_found() -> AppError:
    # Another buyer's order also gives 404, so order ids are not revealed (5.3.7, TC-40).
    return AppError(404, "NOT_FOUND", "Không tìm thấy đơn hàng.")


def invalid_transition(message: str) -> AppError:
    return AppError(409, "INVALID_TRANSITION", message)


class OrderService:
    def __init__(self, db: AsyncSession, settings: Settings) -> None:
        self.db = db
        self.s = settings
        self.inventory = InventoryService(db)

    # ---- status changes ----------------------------------------------------------------------

    async def _transition(
        self, order: Order, to: OrderStatus, actor_id: int | None, note: str | None
    ) -> None:
        self.db.add(
            OrderStatusHistory(
                order_id=order.id,
                from_status=order.status,
                to_status=to,
                actor_id=actor_id,
                note=note,
            )
        )
        order.status = to

    async def _quantities(self, order_id: int) -> dict[int, int]:
        rows = await self.db.execute(
            select(OrderItem.product_id, OrderItem.quantity).where(OrderItem.order_id == order_id)
        )
        return dict(rows.all())

    # ---- UC25: checkout ----------------------------------------------------------------------

    async def checkout(self, user: User, data: CheckoutIn, key: uuid.UUID) -> CheckoutOut:
        existing = await self._by_key(user.id, key)
        if existing is not None:  # UC25 3c, TC-34
            return await self._checkout_out(existing)
        for _ in range(3):
            try:
                return await self._place(user, data, key)
            except IntegrityError:
                # Same key sent concurrently (or, rarely, an order-code clash): the other
                # request won; return its order, otherwise retry with a new code.
                await self.db.rollback()
                existing = await self._by_key(user.id, key)
                if existing is not None:
                    return await self._checkout_out(existing)
        raise AppError(503, "CHECKOUT_RETRY", "Không tạo được đơn hàng, vui lòng thử lại.")

    async def _by_key(self, user_id: int, key: uuid.UUID) -> Order | None:
        return await self.db.scalar(
            select(Order).where(Order.user_id == user_id, Order.idempotency_key == key)
        )

    def _new_code(self) -> str:
        day = datetime.now(ZoneInfo(self.s.batch_timezone)).strftime("%y%m%d")
        return f"DH{day}{secrets.token_hex(3).upper()}"

    async def _place(self, user: User, data: CheckoutIn, key: uuid.UUID) -> CheckoutOut:
        # Serialise checkouts of the same buyer, then re-check the key: a resend that arrives
        # while the first request is still running waits here and gets the first order back,
        # instead of failing on the stock the first request has just taken (TC-34).
        await self.db.execute(
            text("SELECT pg_advisory_xact_lock(:ns, :uid)"),
            {"ns": CHECKOUT_LOCK_NS, "uid": user.id % 2**31},
        )
        existing = await self._by_key(user.id, key)
        if existing is not None:  # lock is released when the request's transaction ends
            return await self._checkout_out(existing)
        cart = dict(
            (
                await self.db.execute(
                    select(CartItem.product_id, CartItem.quantity).where(
                        CartItem.user_id == user.id
                    )
                )
            ).all()
        )
        if not cart:  # TC-32
            raise AppError(409, "CART_EMPTY", "Giỏ hàng đang trống.")

        products = await self.inventory.lock(sorted(cart))  # SELECT ... FOR UPDATE
        self.inventory.check(products, cart)  # 409 OUT_OF_STOCK, nothing written (3b)
        subtotal = sum(products[pid].price * qty for pid, qty in cart.items())
        provider = provider_for(data.payment_method, self.s.mock_pay_page_prefix)

        order = Order(
            code=self._new_code(),
            user_id=user.id,
            idempotency_key=key,
            status=provider.initial_status,
            payment_method=data.payment_method,
            subtotal=subtotal,
            shipping_fee=self.s.shipping_fee,
            total=subtotal + self.s.shipping_fee,
            recipient_name=data.recipient_name,
            phone=data.phone,
            address=data.address,
            note=data.note or None,
        )
        self.db.add(order)
        await self.db.flush()  # UNIQUE (user_id, idempotency_key) checked here
        for pid, qty in cart.items():  # name and unit price are snapshots
            self.db.add(
                OrderItem(
                    order_id=order.id,
                    product_id=pid,
                    product_name=products[pid].name,
                    unit_price=products[pid].price,
                    quantity=qty,
                )
            )
        await self.inventory.subtract(order.id, products, cart)
        self.db.add(
            OrderStatusHistory(
                order_id=order.id,
                from_status=None,
                to_status=order.status,
                actor_id=user.id,
                note="Đặt hàng",
            )
        )
        await self.db.execute(delete(CartItem).where(CartItem.user_id == user.id))
        started = await provider.start(self.db, order)
        await self.db.commit()
        return self._out(order, started.payment.id, started.redirect_url)

    async def _checkout_out(self, order: Order) -> CheckoutOut:
        payment = await self._latest_payment(order.id)
        redirect = None
        if order.payment_method == PaymentMethod.MOCK_ONLINE and payment is not None:
            redirect = f"{self.s.mock_pay_page_prefix.rstrip('/')}/{payment.id}"
        return self._out(order, payment.id if payment else None, redirect)

    @staticmethod
    def _out(order: Order, payment_id: int | None, redirect: str | None) -> CheckoutOut:
        return CheckoutOut(
            id=order.id,
            code=order.code,
            status=order.status,
            payment_method=order.payment_method,
            subtotal=order.subtotal,
            shipping_fee=order.shipping_fee,
            total=order.total,
            payment_id=payment_id,
            redirect_url=redirect,
        )

    async def _latest_payment(self, order_id: int) -> Payment | None:
        return await self.db.scalar(
            select(Payment).where(Payment.order_id == order_id).order_by(Payment.id.desc()).limit(1)
        )

    # ---- UC26: online payment page ----------------------------------------------------------

    async def _owned_mock_payment(
        self, user: User, payment_id: int, lock: bool
    ) -> tuple[Payment, Order]:
        query = (
            select(Payment, Order)
            .join(Order, Order.id == Payment.order_id)
            .where(
                Payment.id == payment_id,
                Order.user_id == user.id,
                Order.payment_method == PaymentMethod.MOCK_ONLINE,
            )
        )
        if lock:
            query = query.with_for_update()
        row = (await self.db.execute(query)).first()
        if row is None:
            raise AppError(404, "NOT_FOUND", "Không tìm thấy giao dịch thanh toán.")
        return row[0], row[1]

    async def payment_page(self, user: User, payment_id: int) -> MockPayPage:
        payment, order = await self._owned_mock_payment(user, payment_id, lock=False)
        return MockPayPage(
            payment_id=payment.id,
            order_id=order.id,
            order_code=order.code,
            amount=payment.amount,
            payment_status=payment.status,
            order_status=order.status,
            qr_content=f"ASPECTRA|{payment.mock_ref}|{order.code}|{payment.amount}",
        )

    async def payment_result(self, user: User, payment_id: int, success: bool) -> MockPayOut:
        payment, order = await self._owned_mock_payment(user, payment_id, lock=True)
        if payment.status != PaymentStatus.PENDING or order.status != OrderStatus.PENDING_PAYMENT:
            raise AppError(  # TC-37
                409, "PAYMENT_ALREADY_PROCESSED", "Giao dịch này đã được xử lý trước đó."
            )
        now = datetime.now(ZoneInfo("UTC"))
        payment.completed_at = now
        if success:  # TC-35
            payment.status = PaymentStatus.SUCCEEDED
            await self._transition(
                order, OrderStatus.PENDING_CONFIRMATION, user.id, "Đã thanh toán"
            )
        else:  # UC26 7a, TC-36
            payment.status = PaymentStatus.FAILED
            await self.inventory.release(order.id, await self._quantities(order.id))
            order.cancel_reason = "Hủy giao dịch thanh toán"
            await self._transition(
                order, OrderStatus.CANCELLED, user.id, "Hủy giao dịch thanh toán"
            )
        await self.db.commit()
        return MockPayOut(
            order_id=order.id,
            order_code=order.code,
            order_status=order.status,
            payment_status=payment.status,
        )

    # ---- UC27: my orders --------------------------------------------------------------------

    async def my_orders(
        self, user: User, status: OrderStatus | None, offset: int, limit: int
    ) -> tuple[list[OrderSummary], int]:
        query = select(Order).where(Order.user_id == user.id)
        if status is not None:
            query = query.where(Order.status == status)
        total = await self.db.scalar(select(func.count()).select_from(query.subquery()))
        orders = list(
            await self.db.scalars(
                query.order_by(Order.created_at.desc(), Order.id.desc()).offset(offset).limit(limit)
            )
        )
        return [await self._summary(o) for o in orders], total or 0

    async def _summary(self, o: Order) -> OrderSummary:
        payment = await self._latest_payment(o.id)
        count = await self.db.scalar(
            select(func.coalesce(func.sum(OrderItem.quantity), 0)).where(OrderItem.order_id == o.id)
        )
        return OrderSummary(
            id=o.id,
            code=o.code,
            created_at=o.created_at,
            total=o.total,
            status=o.status,
            payment_method=o.payment_method,
            payment_status=payment.status if payment else None,
            item_count=count or 0,
        )

    async def _owned(self, user: User, order_id: int, lock: bool = False) -> Order:
        query = select(Order).where(Order.id == order_id, Order.user_id == user.id)
        if lock:
            query = query.with_for_update()
        order = await self.db.scalar(query)
        if order is None:
            raise order_not_found()
        return order

    async def my_order(self, user: User, order_id: int) -> OrderDetail:
        o = await self._owned(user, order_id)
        items = list(
            await self.db.scalars(
                select(OrderItem).where(OrderItem.order_id == o.id).order_by(OrderItem.id)
            )
        )
        reviewed = set(
            await self.db.scalars(
                select(Review.order_item_id).where(Review.order_item_id.in_([i.id for i in items]))
            )
        )
        history = list(
            await self.db.scalars(
                select(OrderStatusHistory)
                .where(OrderStatusHistory.order_id == o.id)
                .order_by(OrderStatusHistory.created_at, OrderStatusHistory.id)
            )
        )
        payment = await self._latest_payment(o.id)
        delivered = o.status == OrderStatus.DELIVERED
        return OrderDetail(
            **(await self._summary(o)).model_dump(),
            subtotal=o.subtotal,
            shipping_fee=o.shipping_fee,
            recipient_name=o.recipient_name,
            phone=o.phone,
            address=o.address,
            note=o.note,
            cancel_reason=o.cancel_reason,
            payment_id=payment.id if payment else None,
            items=[
                OrderItemOut(
                    id=i.id,
                    product_id=i.product_id,
                    product_name=i.product_name,
                    unit_price=i.unit_price,
                    quantity=i.quantity,
                    line_total=i.unit_price * i.quantity,
                    reviewed=i.id in reviewed,
                    can_review=delivered and i.id not in reviewed,
                )
                for i in items
            ],
            history=[
                StatusChange(
                    from_status=h.from_status,
                    to_status=h.to_status,
                    note=h.note,
                    created_at=h.created_at,
                )
                for h in history
            ],
        )

    async def cancel_by_buyer(self, user: User, order_id: int, reason: str) -> OrderDetail:
        order = await self._owned(user, order_id, lock=True)
        if order.status not in BUYER_CANCELLABLE:  # UC27 5a, TC-39
            raise invalid_transition("Đơn hàng đã được xác nhận, không thể hủy.")
        await self.inventory.release(order.id, await self._quantities(order.id))  # TC-38
        now = datetime.now(ZoneInfo("UTC"))
        for p in await self.db.scalars(
            select(Payment).where(Payment.order_id == order.id).with_for_update()
        ):
            if p.status == PaymentStatus.PENDING:
                p.status, p.completed_at = PaymentStatus.FAILED, now
            elif p.status == PaymentStatus.SUCCEEDED:  # UC27 step 6: needs a refund
                p.status = PaymentStatus.REFUND_PENDING
        order.cancel_reason = reason
        await self._transition(order, OrderStatus.CANCELLED, user.id, reason)
        await self.db.commit()
        return await self.my_order(user, order_id)
