"""UC24: cart. The cart never holds stock; stock only changes when an order is placed."""

from sqlalchemy import delete, select
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.errors import AppError
from app.models import Brand, CartItem, Product
from app.models.enums import ProductStatus
from app.schemas.orders import CartLine, CartOut
from app.services.inventory import stock_message


def not_in_cart() -> AppError:
    return AppError(404, "NOT_FOUND", "Sản phẩm không có trong giỏ hàng.")


def exceeds_stock(product: Product) -> AppError:
    return AppError(
        409,
        "OUT_OF_STOCK",
        f"Không đủ hàng: {product.name} chỉ còn {product.stock} chiếc.",
        fields={"quantity": stock_message(product.stock)},
    )


class CartService:
    def __init__(self, db: AsyncSession) -> None:
        self.db = db

    async def view(self, user_id: int) -> CartOut:
        rows = (
            await self.db.execute(
                select(CartItem, Product, Brand.name)
                .join(Product, Product.id == CartItem.product_id)
                .join(Brand, Brand.id == Product.brand_id)
                .where(CartItem.user_id == user_id)
                .order_by(CartItem.added_at, CartItem.product_id)
            )
        ).all()
        lines = []
        for item, p, brand in rows:
            available = p.status == ProductStatus.ACTIVE and p.stock >= item.quantity
            lines.append(
                CartLine(
                    product_id=p.id,
                    name=p.name,
                    brand=brand,
                    image_url=p.image_url,
                    unit_price=p.price,
                    quantity=item.quantity,
                    line_total=p.price * item.quantity,
                    stock=p.stock,
                    available=available,
                )
            )
        return CartOut(
            lines=lines,
            item_count=sum(line.quantity for line in lines),
            subtotal=sum(line.line_total for line in lines if line.available),
        )

    async def _product(self, product_id: int) -> Product:
        product = await self.db.get(Product, product_id)
        if product is None:
            raise AppError(404, "NOT_FOUND", "Không tìm thấy sản phẩm.")
        if product.status != ProductStatus.ACTIVE:
            raise AppError(409, "PRODUCT_UNAVAILABLE", f"{product.name} đã ngừng kinh doanh.")
        return product

    async def add(self, user_id: int, product_id: int, quantity: int) -> CartOut:
        product = await self._product(product_id)
        item = await self.db.get(CartItem, (user_id, product_id))
        new_quantity = (item.quantity if item else 0) + quantity
        if new_quantity > product.stock:  # UC24 2a, TC-29
            raise exceeds_stock(product)
        if item is None:
            self.db.add(CartItem(user_id=user_id, product_id=product_id, quantity=new_quantity))
        else:
            item.quantity = new_quantity
        await self.db.commit()
        return await self.view(user_id)

    async def set_quantity(self, user_id: int, product_id: int, quantity: int) -> CartOut:
        item = await self.db.get(CartItem, (user_id, product_id))
        if item is None:
            raise not_in_cart()
        product = await self._product(product_id)
        if quantity > product.stock:
            raise exceeds_stock(product)
        item.quantity = quantity
        await self.db.commit()
        return await self.view(user_id)

    async def remove(self, user_id: int, product_id: int) -> None:
        result = await self.db.execute(
            delete(CartItem).where(CartItem.user_id == user_id, CartItem.product_id == product_id)
        )
        if not result.rowcount:
            raise not_in_cart()
        await self.db.commit()
