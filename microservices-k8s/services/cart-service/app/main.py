import os
from uuid import UUID, uuid4
from decimal import Decimal

import httpx
import jwt
from jwt.exceptions import InvalidTokenError
from fastapi import FastAPI, Depends, HTTPException
from fastapi.security import HTTPBearer, HTTPAuthorizationCredentials
from pydantic import BaseModel, Field
from sqlalchemy import (
    create_engine, Column, String, Integer, Numeric,
    UniqueConstraint, select
)
from sqlalchemy.orm import declarative_base, sessionmaker, Session

JWT_SECRET_KEY = os.getenv("JWT_SECRET_KEY")
if not JWT_SECRET_KEY:
    raise RuntimeError("JWT_SECRET_KEY is required")

PRODUCT_SERVICE_URL = os.getenv("PRODUCT_SERVICE_URL", "http://product-service:8000")
ORDER_SERVICE_URL = os.getenv("ORDER_SERVICE_URL", "http://order-service:8000")
PAYMENT_SERVICE_URL = os.getenv("PAYMENT_SERVICE_URL", "http://payment-service:8000")
NOTIFICATION_SERVICE_URL = os.getenv(
    "NOTIFICATION_SERVICE_URL", "http://notification-service:8000"
)
DATABASE_URL = os.getenv("DATABASE_URL", "sqlite:///./cart.db")

engine = create_engine(
    DATABASE_URL,
    connect_args={"check_same_thread": False}
    if DATABASE_URL.startswith("sqlite") else {}
)
SessionLocal = sessionmaker(bind=engine, autoflush=False, autocommit=False)
Base = declarative_base()
security = HTTPBearer(auto_error=False)


class CartItem(Base):
    __tablename__ = "cart_items"
    __table_args__ = (UniqueConstraint("user_id", "product_id"),)

    id = Column(String(36), primary_key=True, default=lambda: str(uuid4()))
    user_id = Column(String(36), nullable=False, index=True)
    product_id = Column(String(36), nullable=False)
    product_name = Column(String(150), nullable=False)
    image_url = Column(String, nullable=True)
    unit_price = Column(Numeric(10, 2), nullable=False)
    quantity = Column(Integer, nullable=False)


class CartItemInput(BaseModel):
    product_id: str
    quantity: int = Field(default=1, ge=1, le=100)


class QuantityUpdate(BaseModel):
    quantity: int = Field(ge=1, le=100)


class CheckoutInput(BaseModel):
    simulate_result: str = Field(default="success", pattern="^(success|failed)$")


def get_db():
    db = SessionLocal()
    try:
        yield db
    finally:
        db.close()


def get_current_user(
    credentials: HTTPAuthorizationCredentials = Depends(security)
):
    if credentials is None:
        raise HTTPException(status_code=401, detail="Authentication required")

    try:
        payload = jwt.decode(
            credentials.credentials,
            JWT_SECRET_KEY,
            algorithms=["HS256"],
            options={"require": ["exp", "sub"]},
        )
        user_id = str(UUID(payload["sub"]))
        return {
            "user_id": user_id,
            "token": credentials.credentials,
        }
    except (InvalidTokenError, ValueError, TypeError, KeyError):
        raise HTTPException(status_code=401, detail="Invalid or expired token")


def service_request(method, url, token, **kwargs):
    try:
        response = httpx.request(
            method,
            url,
            headers={"Authorization": f"Bearer {token}"},
            timeout=10,
            **kwargs,
        )
        if response.status_code >= 400:
            try:
                detail = response.json().get("detail", "Service request failed")
            except Exception:
                detail = "Service request failed"
            raise HTTPException(status_code=response.status_code, detail=detail)
        return response.json()
    except httpx.RequestError:
        raise HTTPException(status_code=503, detail=f"Service unavailable: {url}")


def fetch_product(product_id: str):
    try:
        response = httpx.get(
            f"{PRODUCT_SERVICE_URL}/products/{product_id}", timeout=5
        )
        if response.status_code == 404:
            raise HTTPException(status_code=404, detail="Product not found")
        response.raise_for_status()
        return response.json()
    except httpx.HTTPStatusError:
        raise HTTPException(status_code=503, detail="Product service error")
    except httpx.RequestError:
        raise HTTPException(status_code=503, detail="Product service unavailable")


def cart_result(db: Session, user_id: str):
    items = list(db.scalars(
        select(CartItem).where(CartItem.user_id == user_id)
    ).all())

    result = [
        {
            "product_id": item.product_id,
            "name": item.product_name,
            "image_url": item.image_url,
            "unit_price": item.unit_price,
            "quantity": item.quantity,
            "subtotal": item.unit_price * item.quantity,
        }
        for item in items
    ]

    return {
        "items": result,
        "total_items": sum(item.quantity for item in items),
        "total_amount": sum(
            (item.unit_price * item.quantity for item in items),
            Decimal("0.00"),
        ),
    }


app = FastAPI(title="ShopSphere Cart Service", version="1.1.0")
Base.metadata.create_all(bind=engine)


@app.get("/health")
def health():
    return {"status": "healthy", "service": "cart-service"}


@app.get("/cart")
def get_cart(user=Depends(get_current_user), db=Depends(get_db)):
    return cart_result(db, user["user_id"])


@app.post("/cart/items")
def add_item(data: CartItemInput, user=Depends(get_current_user), db=Depends(get_db)):
    product = fetch_product(data.product_id)

    if product["stock"] < data.quantity:
        raise HTTPException(status_code=400, detail="Insufficient stock")

    item = db.scalar(select(CartItem).where(
        CartItem.user_id == user["user_id"],
        CartItem.product_id == data.product_id
    ))

    new_quantity = data.quantity + (item.quantity if item else 0)
    if new_quantity > product["stock"]:
        raise HTTPException(status_code=400, detail="Requested quantity exceeds stock")

    if item:
        item.quantity = new_quantity
        item.unit_price = Decimal(str(product["price"]))
        item.product_name = product["name"]
        item.image_url = product.get("image_url")
    else:
        db.add(CartItem(
            user_id=user["user_id"],
            product_id=data.product_id,
            product_name=product["name"],
            image_url=product.get("image_url"),
            unit_price=Decimal(str(product["price"])),
            quantity=data.quantity,
        ))

    db.commit()
    return cart_result(db, user["user_id"])


@app.patch("/cart/items/{product_id}")
def update_item(product_id: str, data: QuantityUpdate,
                user=Depends(get_current_user), db=Depends(get_db)):
    item = db.scalar(select(CartItem).where(
        CartItem.user_id == user["user_id"],
        CartItem.product_id == product_id
    ))
    if not item:
        raise HTTPException(status_code=404, detail="Cart item not found")

    product = fetch_product(product_id)
    if data.quantity > product["stock"]:
        raise HTTPException(status_code=400, detail="Insufficient stock")

    item.quantity = data.quantity
    item.unit_price = Decimal(str(product["price"]))
    item.product_name = product["name"]
    item.image_url = product.get("image_url")
    db.commit()
    return cart_result(db, user["user_id"])


@app.delete("/cart/items/{product_id}")
def remove_item(product_id: str, user=Depends(get_current_user),
                db=Depends(get_db)):
    item = db.scalar(select(CartItem).where(
        CartItem.user_id == user["user_id"],
        CartItem.product_id == product_id
    ))
    if not item:
        raise HTTPException(status_code=404, detail="Cart item not found")

    db.delete(item)
    db.commit()
    return cart_result(db, user["user_id"])


@app.delete("/cart")
def clear_cart(user=Depends(get_current_user), db=Depends(get_db)):
    db.query(CartItem).filter(
        CartItem.user_id == user["user_id"]
    ).delete()
    db.commit()
    return {"message": "Cart cleared"}


@app.post("/cart/checkout")
def checkout(
    data: CheckoutInput,
    user=Depends(get_current_user),
    db: Session = Depends(get_db),
):
    user_id = user["user_id"]
    token = user["token"]

    items = list(db.scalars(
        select(CartItem).where(CartItem.user_id == user_id)
    ).all())

    if not items:
        raise HTTPException(status_code=400, detail="Your cart is empty")

    # Validate every product and refresh its authoritative price.
    validated_items = []
    for item in items:
        product = fetch_product(item.product_id)

        if product["stock"] < item.quantity:
            raise HTTPException(
                status_code=400,
                detail=f"Insufficient stock for {product['name']}",
            )

        validated_items.append({
            "product_id": item.product_id,
            "name": product["name"],
            "quantity": item.quantity,
            "unit_price": Decimal(str(product["price"])),
        })

    created_orders = []
    created_payments = []

    # Existing Order API supports one product per order.
    for item in validated_items:
        order = service_request(
            "POST",
            f"{ORDER_SERVICE_URL}/orders",
            token,
            json={
                "item_name": item["name"],
                "quantity": item["quantity"],
                "unit_price": str(item["unit_price"]),
            },
        )
        created_orders.append(order)

        payment = service_request(
            "POST",
            f"{PAYMENT_SERVICE_URL}/payments",
            token,
            json={
                "order_id": order["id"],
                "simulate_result": data.simulate_result,
            },
        )
        created_payments.append(payment)

        if payment["status"] != "success":
            # Failed mock payment: cancel the unpaid order.
            try:
                service_request(
                    "PATCH",
                    f"{ORDER_SERVICE_URL}/orders/{order['id']}/status",
                    token,
                    json={"status": "cancelled"},
                )
            except HTTPException:
                pass

            raise HTTPException(
                status_code=402,
                detail={
                    "message": "Mock payment failed. Your cart has been retained.",
                    "order_id": order["id"],
                    "payment_id": payment["id"],
                },
            )

    total = sum(
        (item["unit_price"] * item["quantity"] for item in validated_items),
        Decimal("0.00"),
    )

    # Notifications are best-effort: notification failure must not undo paid orders.
    try:
        service_request(
            "POST",
            f"{NOTIFICATION_SERVICE_URL}/notifications",
            token,
            json={
                "title": "Order placed successfully",
                "message": (
                    f"Your checkout contains {len(created_orders)} order(s). "
                    f"Total paid: INR {total}."
                ),
                "notification_type": "order",
            },
        )
        service_request(
            "POST",
            f"{NOTIFICATION_SERVICE_URL}/notifications",
            token,
            json={
                "title": "Payment successful",
                "message": f"Your payment of INR {total} was successful.",
                "notification_type": "payment",
            },
        )
    except HTTPException:
        pass

    # Clear the cart only after all payments succeed.
    db.query(CartItem).filter(CartItem.user_id == user_id).delete()
    db.commit()

    return {
        "message": "Checkout completed successfully",
        "orders": created_orders,
        "payments": created_payments,
        "total_amount": total,
        "currency": "INR",
    }
