import os
from datetime import datetime, timezone
from decimal import Decimal
from enum import Enum
from uuid import UUID, uuid4

import jwt
from jwt.exceptions import InvalidTokenError
from fastapi import FastAPI, Depends, HTTPException, status, Query, Header
from fastapi.security import HTTPBearer, HTTPAuthorizationCredentials
from pydantic import BaseModel, Field, ConfigDict
from sqlalchemy import create_engine, Column, String, Integer, Numeric, DateTime
from sqlalchemy.orm import declarative_base, sessionmaker, Session


# Configuration
JWT_SECRET_KEY = os.getenv("JWT_SECRET_KEY")

if not JWT_SECRET_KEY:
    raise RuntimeError("JWT_SECRET_KEY environment variable is required")

DATABASE_URL = os.getenv("DATABASE_URL", "sqlite:///./orders.db")

engine = create_engine(
    DATABASE_URL,
    connect_args={"check_same_thread": False} if DATABASE_URL.startswith("sqlite") else {}
)

SessionLocal = sessionmaker(autocommit=False, autoflush=False, bind=engine)
Base = declarative_base()


# Database model
class Order(Base):
    __tablename__ = "orders"

    id = Column(String, primary_key=True, index=True)
    user_id = Column(String, nullable=False, index=True)
    item_name = Column(String(150), nullable=False)
    quantity = Column(Integer, nullable=False)
    unit_price = Column(Numeric(10, 2), nullable=False)
    total_amount = Column(Numeric(12, 2), nullable=False)
    status = Column(String, default="pending", nullable=False)
    created_at = Column(DateTime(timezone=True), default=lambda: datetime.now(timezone.utc))
    updated_at = Column(DateTime(timezone=True), default=lambda: datetime.now(timezone.utc))


Base.metadata.create_all(bind=engine)


# API schemas
class OrderStatus(str, Enum):
    pending = "pending"
    confirmed = "confirmed"
    processing = "processing"
    shipped = "shipped"
    delivered = "delivered"
    cancelled = "cancelled"


class OrderCreate(BaseModel):
    item_name: str = Field(min_length=2, max_length=150)
    quantity: int = Field(gt=0, le=1000)
    unit_price: Decimal = Field(gt=0, max_digits=10, decimal_places=2)


class OrderResponse(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: str
    user_id: str
    item_name: str
    quantity: int
    unit_price: Decimal
    total_amount: Decimal
    status: str
    created_at: datetime
    updated_at: datetime


class OrderStatusUpdate(BaseModel):
    status: OrderStatus


# Database dependency
def get_db():
    db = SessionLocal()
    try:
        yield db
    finally:
        db.close()


# JWT authentication
security = HTTPBearer(auto_error=False)


def get_current_user(
    credentials: HTTPAuthorizationCredentials = Depends(security),
):
    if credentials is None:
        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED,
            detail="Authentication required",
        )

    token = credentials.credentials

    try:
        payload = jwt.decode(
            token,
            JWT_SECRET_KEY,
            algorithms=["HS256"],
            options={"require": ["exp", "sub"]},
        )

        user_id = payload.get("sub")
        if not user_id:
            raise HTTPException(status_code=401, detail="Invalid token")

        UUID(user_id)

        return {"user_id": user_id}

    except (InvalidTokenError, ValueError, TypeError):
        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED,
            detail="Invalid or expired token",
        )


# FastAPI application
app = FastAPI(
    title="Order Service",
    description="JWT authenticated microservice for managing customer orders",
    version="1.0.0",
)


@app.get("/health")
def health_check():
    return {"status": "healthy", "service": "order-service"}


@app.post("/orders", response_model=OrderResponse, status_code=201)
def create_order(
    order_data: OrderCreate,
    current_user: dict = Depends(get_current_user),
    db: Session = Depends(get_db),
):
    total = order_data.quantity * order_data.unit_price

    new_order = Order(
        id=str(uuid4()),
        user_id=current_user["user_id"],
        item_name=order_data.item_name,
        quantity=order_data.quantity,
        unit_price=order_data.unit_price,
        total_amount=total,
        status=OrderStatus.pending.value,
    )

    db.add(new_order)
    db.commit()
    db.refresh(new_order)

    return new_order


@app.get("/orders", response_model=list[OrderResponse])
def list_orders(
    skip: int = Query(0, ge=0),
    limit: int = Query(10, ge=1, le=100),
    current_user: dict = Depends(get_current_user),
    db: Session = Depends(get_db),
):
    return (
        db.query(Order)
        .filter(Order.user_id == current_user["user_id"])
        .offset(skip)
        .limit(limit)
        .all()
    )


@app.get("/orders/{order_id}", response_model=OrderResponse)
def get_order(
    order_id: UUID,
    current_user: dict = Depends(get_current_user),
    db: Session = Depends(get_db),
):
    order = db.query(Order).filter(Order.id == str(order_id)).first()

    if order is None:
        raise HTTPException(status_code=404, detail="Order not found")

    if order.user_id != current_user["user_id"]:
        raise HTTPException(status_code=403, detail="Access denied")

    return order


@app.patch("/orders/{order_id}/status", response_model=OrderResponse)
def update_order_status(
    order_id: UUID,
    update_data: OrderStatusUpdate,
    current_user: dict = Depends(get_current_user),
    db: Session = Depends(get_db),
):
    order = db.query(Order).filter(Order.id == str(order_id)).first()

    if order is None:
        raise HTTPException(status_code=404, detail="Order not found")

    if order.user_id != current_user["user_id"]:
        raise HTTPException(status_code=403, detail="Access denied")

    if update_data.status != OrderStatus.cancelled:
        raise HTTPException(
            status_code=400,
            detail="Customers can only cancel their orders",
        )

    if order.status != OrderStatus.pending.value:
        raise HTTPException(
            status_code=400,
            detail="Only pending orders can be cancelled",
        )

    order.status = OrderStatus.cancelled.value
    order.updated_at = datetime.now(timezone.utc)

    db.commit()
    db.refresh(order)

    return order


# Internal service-to-service transition after a successful payment.
INTERNAL_SERVICE_TOKEN = os.getenv("INTERNAL_SERVICE_TOKEN", "")

@app.post("/internal/orders/{order_id}/confirm", response_model=OrderResponse)
def confirm_order_internal(order_id: UUID, x_internal_token: str | None = Header(default=None), db: Session = Depends(get_db)):
    if not INTERNAL_SERVICE_TOKEN or x_internal_token != INTERNAL_SERVICE_TOKEN:
        raise HTTPException(status_code=403, detail="Internal service authentication failed")
    order = db.query(Order).filter(Order.id == str(order_id)).first()
    if order is None:
        raise HTTPException(status_code=404, detail="Order not found")
    if order.status != OrderStatus.pending.value:
        raise HTTPException(status_code=409, detail="Only pending orders can be confirmed")
    order.status = OrderStatus.confirmed.value
    order.updated_at = datetime.now(timezone.utc)
    db.commit(); db.refresh(order)
    return order
