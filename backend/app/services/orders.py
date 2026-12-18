"""OrderService (report 5.3.4, Hình 5.13, Hình 5.23): the only place that changes order status.
UC25 (checkout), UC26 (payment result), UC27 (buyer's orders and cancellation), UC28 (staff).

NF-07: checkout runs in one transaction that locks the product rows (InventoryService), so the
last unit is sold once; Idempotency-Key (UNIQUE user_id, idempotency_key) returns the existing
order on a resend; the payment row is locked when its result is recorded, and only a pending
payment can succeed, so an order has at most one successful payment.
"""

import secrets
import uuid
from collections.abc import Callable
from datetime import UTC, datetime
from zoneinfo import ZoneInfo

from sqlalchemy import delete, func, select, text
from sqlalchemy.exc import IntegrityError
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.config import Settings
from app.core.errors import AppError
from app.models import (
    CartItem,
    Order,
    OrderItem,
    OrderStatusHistory,
    Payment,
    Product,
    Review,
    User,
)
from app.models.enums import OrderStatus, PaymentMethod, PaymentStatus
from app.payments.providers import provider_for
from app.schemas.common import SortOrder
from app.schemas.orders import (
    CheckoutIn,
    CheckoutOut,
    MockPayOut,
    MockPayPage,
    OrderDetail,
    OrderItemOut,
    OrderSummary,
    RefundOut,
    StaffOrderColumn,
    StaffOrderCounts,
    StaffOrderSort,
    StaffOrderSummary,
    StatusChange,
)
from app.services.inventory import InventoryService

CHECKOUT_LOCK_NS = 0x4F52  # "OR": advisory-lock namespace for checkouts
BUYER_CANCELLABLE = (OrderStatus.PENDING_PAYMENT, OrderStatus.PENDING_CONFIRMATION)
# Hình 5.23, staff side. Orders waiting for payment belong to the buyer and the payment page.
STAFF_TRANSITIONS: dict[OrderStatus, tuple[OrderStatus, ...]] = {
    OrderStatus.PENDING_CONFIRMATION: (OrderStatus.CONFIRMED, OrderStatus.CANCELLED),
    OrderStatus.CONFIRMED: (OrderStatus.SHIPPING, OrderStatus.CANCELLED),
    OrderStatus.SHIPPING: (OrderStatus.DELIVERED, OrderStatus.CANCELLED),
}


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
        if data.items is not None:  # "Mua ngay" (UC25 1a, TC-64)
            lines = {i.product_id: i.quantity for i in data.items}
        else:
            rows = await self.db.execute(
                select(CartItem.product_id, CartItem.quantity).where(CartItem.user_id == user.id)
            )
            lines = dict(rows.all())
            if not lines:  # TC-32
                raise AppError(409, "CART_EMPTY", "Giỏ hàng đang trống.")

        products = await self.inventory.lock(sorted(lines))  # SELECT ... FOR UPDATE
        unknown = [pid for pid in lines if pid not in products]
        if unknown:  # only possible with `items`: cart lines have a foreign key
            raise AppError(
                422,
                "VALIDATION_ERROR",
                "Dữ liệu không hợp lệ.",
                fields={"items": f"Không tìm thấy sản phẩm có mã {unknown[0]}."},
            )
        self.inventory.check(products, lines)  # 409 OUT_OF_STOCK, nothing written (3b)
        subtotal = sum(products[pid].price * qty for pid, qty in lines.items())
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
        for pid, qty in lines.items():  # name and unit price are snapshots
            self.db.add(
                OrderItem(
                    order_id=order.id,
                    product_id=pid,
                    product_name=products[pid].name,
                    unit_price=products[pid].price,
                    quantity=qty,
                )
            )
        await self.inventory.subtract(order.id, products, lines)
        self.db.add(
            OrderStatusHistory(
                order_id=order.id,
                from_status=None,
                to_status=order.status,
                actor_id=user.id,
                note="Đặt hàng",
            )
        )
        if data.items is None:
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
        now = datetime.now(UTC)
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
        return await self._summaries(orders), total or 0

    async def _summaries(self, orders: list[Order]) -> list[OrderSummary]:
        """Two queries for the whole page (lines and payments), not two per order."""
        ids = [o.id for o in orders]
        lines: dict[int, list[OrderItem]] = {i: [] for i in ids}
        for item in await self.db.scalars(
            select(OrderItem).where(OrderItem.order_id.in_(ids)).order_by(OrderItem.id)
        ):
            lines[item.order_id].append(item)
        payments = {  # later rows win: the latest payment of each order
            p.order_id: p
            for p in await self.db.scalars(
                select(Payment).where(Payment.order_id.in_(ids)).order_by(Payment.id)
            )
        }
        return [
            OrderSummary(
                id=o.id,
                code=o.code,
                created_at=o.created_at,
                total=o.total,
                status=o.status,
                payment_method=o.payment_method,
                payment_status=payments[o.id].status if o.id in payments else None,
                item_count=sum(i.quantity for i in lines[o.id]),
                line_count=len(lines[o.id]),
                first_item_name=lines[o.id][0].product_name if lines[o.id] else "",
            )
            for o in orders
        ]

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

        def actor_name(actor_id: int | None) -> str:
            return "Bạn" if actor_id == user.id else "Cửa hàng"

        return await self._detail(o, actor_name)

    async def _detail(self, o: Order, actor_name: Callable[[int | None], str]) -> OrderDetail:
        items = (
            await self.db.execute(
                select(OrderItem, Product.image_url, Review.id)
                .join(Product, Product.id == OrderItem.product_id)
                .outerjoin(Review, Review.order_item_id == OrderItem.id)
                .where(OrderItem.order_id == o.id)
                .order_by(OrderItem.id)
            )
        ).all()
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
            **(await self._summaries([o]))[0].model_dump(),
            subtotal=o.subtotal,
            shipping_fee=o.shipping_fee,
            recipient_name=o.recipient_name,
            phone=o.phone,
            address=o.address,
            note=o.note,
            cancel_reason=o.cancel_reason,
            payment_id=payment.id if payment else None,
            refund=RefundOut(
                actor_name=actor_name(payment.refunded_by),
                note=payment.refund_note,
                refunded_at=payment.refunded_at,
            )
            if payment is not None and payment.status == PaymentStatus.REFUNDED
            else None,
            items=[
                OrderItemOut(
                    id=i.id,
                    product_id=i.product_id,
                    product_name=i.product_name,
                    unit_price=i.unit_price,
                    quantity=i.quantity,
                    line_total=i.unit_price * i.quantity,
                    image_url=image_url,
                    reviewed=review_id is not None,
                    review_id=review_id,
                    can_review=delivered and review_id is None,
                )
                for i, image_url, review_id in items
            ],
            history=[
                StatusChange(
                    from_status=h.from_status,
                    to_status=h.to_status,
                    note=h.note,
                    actor_name=actor_name(h.actor_id),
                    created_at=h.created_at,
                )
                for h in history
            ],
        )

    async def cancel_by_buyer(self, user: User, order_id: int, reason: str) -> OrderDetail:
        order = await self._owned(user, order_id, lock=True)
        if order.status not in BUYER_CANCELLABLE:  # UC27 5a, TC-39
            raise invalid_transition("Đơn hàng đã được xác nhận, không thể hủy.")
        await self._cancel(order, user.id, reason)
        await self.db.commit()
        return await self.my_order(user, order_id)

    async def _cancel(self, order: Order, actor_id: int, reason: str) -> None:
        """Every way into `cancelled` gives the stock back (Hình 5.23, TC-38)."""
        await self.inventory.release(order.id, await self._quantities(order.id))
        now = datetime.now(UTC)
        for p in await self.db.scalars(
            select(Payment).where(Payment.order_id == order.id).with_for_update()
        ):
            if p.status == PaymentStatus.PENDING:
                p.status, p.completed_at = PaymentStatus.FAILED, now
            elif p.status == PaymentStatus.SUCCEEDED:  # UC27 step 6, UC28 3a: needs a refund
                p.status = PaymentStatus.REFUND_PENDING
        order.cancel_reason = reason
        await self._transition(order, OrderStatus.CANCELLED, actor_id, reason)

    # ---- UC28: staff ------------------------------------------------------------------------

    async def staff_orders(
        self,
        *,
        status: OrderStatus | None,
        q: str | None,
        sort: StaffOrderSort,
        sort_by: StaffOrderColumn | None,
        order: SortOrder,
        offset: int,
        limit: int,
    ) -> tuple[list[StaffOrderSummary], int, StaffOrderCounts]:
        visible = Order.status != OrderStatus.PENDING_PAYMENT
        query = select(Order).where(visible)
        if status is not None:
            query = query.where(Order.status == status)
        if q and q.strip():
            query = query.where(Order.code.icontains(q.strip(), autoescape=True))
        total = await self.db.scalar(select(func.count()).select_from(query.subquery()))

        newest_first = sort == "newest" if sort_by is None else order == "desc"
        column = {
            None: Order.created_at,
            "code": Order.code,
            "created_at": Order.created_at,
            "customer_name": Order.recipient_name,
            "total": Order.total,
            "status": Order.status,  # enum order = processing order, not alphabetical
            "payment": select(Payment.status)
            .where(Payment.order_id == Order.id)
            .order_by(Payment.id.desc())
            .limit(1)
            .scalar_subquery(),
        }[sort_by]
        keys = [c.desc() if newest_first else c.asc() for c in (column, Order.id)]
        keys[0] = keys[0].nulls_last()
        orders = list(await self.db.scalars(query.order_by(*keys).offset(offset).limit(limit)))
        items = [
            StaffOrderSummary(
                **summary.model_dump(),
                customer_name=o.recipient_name,
                refund_pending=summary.payment_status == PaymentStatus.REFUND_PENDING,
            )
            for o, summary in zip(orders, await self._summaries(orders), strict=True)
        ]

        by_status = await self.db.execute(
            select(Order.status, func.count()).where(visible).group_by(Order.status)
        )
        refunds = await self.db.scalar(
            select(func.count())
            .select_from(Payment)
            .where(Payment.status == PaymentStatus.REFUND_PENDING)
        )
        counts = StaffOrderCounts(
            **{s.value: n for s, n in by_status.all()}, refund_pending=refunds or 0
        )
        return items, total or 0, counts

    async def staff_order(self, order_id: int) -> OrderDetail:
        order = await self.db.get(Order, order_id)
        if order is None:
            raise order_not_found()
        actors = select(OrderStatusHistory.actor_id).where(OrderStatusHistory.order_id == order_id)
        refunders = select(Payment.refunded_by).where(Payment.order_id == order_id)
        rows = await self.db.execute(
            select(User.id, User.full_name).where(User.id.in_(actors.union(refunders)))
        )
        names = dict(rows.all())
        return await self._detail(order, lambda actor_id: names.get(actor_id, "Hệ thống"))

    async def _locked(self, order_id: int) -> Order:
        """UC28 4b: the second of two staff members is checked against the new status."""
        order = await self.db.get(Order, order_id, with_for_update=True, populate_existing=True)
        if order is None:
            raise order_not_found()
        return order

    async def staff_change_status(
        self, staff: User, order_id: int, to: OrderStatus, note: str | None
    ) -> OrderDetail:
        order = await self._locked(order_id)
        if to not in STAFF_TRANSITIONS.get(order.status, ()):  # 4a, TC-41
            raise invalid_transition(
                "Không thể chuyển đơn sang trạng thái này. Đơn có thể vừa được người khác cập nhật."
            )
        if to == OrderStatus.CANCELLED:  # 3a
            if not note:
                message = "Vui lòng nhập lý do hủy."
                raise AppError(422, "VALIDATION_ERROR", message, fields={"note": message})
            await self._cancel(order, staff.id, note)
        else:
            if to == OrderStatus.DELIVERED and order.payment_method == PaymentMethod.COD:
                payment = await self._latest_payment(order.id)  # cash collected (step 5, TC-42)
                if payment is not None and payment.status == PaymentStatus.PENDING:
                    payment.status, payment.completed_at = (
                        PaymentStatus.SUCCEEDED,
                        datetime.now(UTC),
                    )
            await self._transition(order, to, staff.id, note or None)
        await self.db.commit()
        return await self.staff_order(order_id)

    async def mark_refunded(self, staff: User, order_id: int, note: str | None) -> OrderDetail:
        """UC28 3b, TC-65. Staff pay the buyer back outside the system; this only records it.
        The order status does not change, so nothing is added to order_status_history."""
        order = await self._locked(order_id)
        payment = await self.db.scalar(
            select(Payment)
            .where(Payment.order_id == order.id, Payment.status == PaymentStatus.REFUND_PENDING)
            .with_for_update()
        )
        if payment is None:
            raise invalid_transition("Đơn này không có khoản thanh toán cần hoàn tiền.")
        payment.status = PaymentStatus.REFUNDED
        payment.refunded_at = datetime.now(UTC)
        payment.refunded_by = staff.id
        payment.refund_note = note or None
        await self.db.commit()
        return await self.staff_order(order_id)
