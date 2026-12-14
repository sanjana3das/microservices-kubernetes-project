import os
from datetime import datetime, timezone
from enum import Enum
from uuid import uuid4, UUID

import jwt
import httpx

from jwt.exceptions import InvalidTokenError
from fastapi import FastAPI, Depends, HTTPException, status, Query
from fastapi.security import HTTPBearer, HTTPAuthorizationCredentials
from pydantic import BaseModel, ConfigDict
from sqlalchemy import (
    create_engine, Column, String, Numeric, DateTime
)
from sqlalchemy.orm import declarative_base, sessionmaker, Session


# Configuration
JWT_SECRET_KEY = os.getenv("JWT_SECRET_KEY")

if not JWT_SECRET_KEY:
    raise RuntimeError("JWT_SECRET_KEY environment variable is required")

ORDER_SERVICE_URL = os.getenv(
    "ORDER_SERVICE_URL",
    "http://localhost:8081"
)

DATABASE_URL = os.getenv(
    "DATABASE_URL",
    "sqlite:///./payments.db"
)


# Database
engine = create_engine(
    DATABASE_URL,
    connect_args={"check_same_thread": False}
    if DATABASE_URL.startswith("sqlite")
    else {}
)

SessionLocal = sessionmaker(
    autocommit=False,
    autoflush=False,
    bind=engine
)

Base = declarative_base()


class Payment(Base):
    __tablename__ = "payments"

    id = Column(String, primary_key=True, index=True)
    order_id = Column(String, nullable=False, index=True)
    user_id = Column(String, nullable=False, index=True)
    amount = Column(Numeric(12, 2), nullable=False)
    status = Column(String, nullable=False)
    created_at = Column(
        DateTime(timezone=True),
        default=lambda: datetime.now(timezone.utc)
    )


Base.metadata.create_all(bind=engine)


# Enums
class PaymentStatus(str, Enum):
    pending = "pending"
    success = "success"
    failed = "failed"


# Request schemas
class PaymentCreate(BaseModel):
    order_id: UUID
    simulate_result: PaymentStatus


# Response schema
class PaymentResponse(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: str
    order_id: str
    user_id: str
    amount: float
    status: str
    created_at: datetime


# Database dependency
def get_db():
    db = SessionLocal()
    try:
        yield db
    finally:
        db.close()


# Authentication
security = HTTPBearer(auto_error=False)


def get_current_user(
    credentials: HTTPAuthorizationCredentials = Depends(security)
):
    if credentials is None:
        raise HTTPException(
            status_code=401,
            detail="Authentication required"
        )

    try:
        payload = jwt.decode(
            credentials.credentials,
            JWT_SECRET_KEY,
            algorithms=["HS256"],
            options={"require": ["exp", "sub"]}
        )

        user_id = payload.get("sub")
        UUID(user_id)

        return {"user_id": user_id}

    except (InvalidTokenError, ValueError, TypeError):
        raise HTTPException(
            status_code=401,
            detail="Invalid or expired token"
        )


# Application
app = FastAPI(
    title="Payment Service",
    description="Mock payment processing microservice",
    version="1.0.0"
)


@app.get("/health")
def health_check():
    return {
        "status": "healthy",
        "service": "payment-service"
    }


# Order verification
def verify_order(order_id: UUID, token: str, user_id: str):

    try:
        response = httpx.get(
            f"{ORDER_SERVICE_URL}/orders/{order_id}",
            headers={"Authorization": f"Bearer {token}"},
            timeout=5.0
        )

    except httpx.RequestError:
        raise HTTPException(
            status_code=503,
            detail="Order Service unavailable"
        )

    if response.status_code == 404:
        raise HTTPException(
            status_code=404,
            detail="Order not found"
        )

    if response.status_code == 403:
        raise HTTPException(
            status_code=403,
            detail="Order does not belong to current user"
        )

    if response.status_code == 401:
        raise HTTPException(
            status_code=401,
            detail="Order Service rejected authentication"
        )

    if response.status_code != 200:
        raise HTTPException(
            status_code=502,
            detail="Unable to verify order"
        )

    order = response.json()

    if order["user_id"] != user_id:
        raise HTTPException(
            status_code=403,
            detail="Order ownership verification failed"
        )

    if order["status"] == "cancelled":
        raise HTTPException(
            status_code=400,
            detail="Cannot pay for a cancelled order"
        )

    return order


@app.post(
    "/payments",
    response_model=PaymentResponse,
    status_code=status.HTTP_201_CREATED
)
def create_payment(
    payment_data: PaymentCreate,
    credentials: HTTPAuthorizationCredentials = Depends(security),
    current_user: dict = Depends(get_current_user),
    db: Session = Depends(get_db)
):

    # Verify order with Order Service
    order = verify_order(
        payment_data.order_id,
        credentials.credentials,
        current_user["user_id"]
    )

    if order["status"] != "pending":
        raise HTTPException(
            status_code=400,
            detail="Order is not eligible for payment"
        )

    # Prevent multiple payment attempts for same order
    existing_payment = db.query(Payment).filter(
        Payment.order_id == str(payment_data.order_id)
    ).first()

    if existing_payment:
        raise HTTPException(
            status_code=409,
            detail="Payment already exists for this order"
        )

    # Simulated payment result
    new_payment = Payment(
        id=str(uuid4()),
        order_id=str(payment_data.order_id),
        user_id=current_user["user_id"],
        amount=order["total_amount"],
        status=payment_data.simulate_result.value
    )

    db.add(new_payment)
    db.commit()
    db.refresh(new_payment)

    return new_payment


@app.get(
    "/payments",
    response_model=list[PaymentResponse]
)
def list_payments(
    skip: int = Query(0, ge=0),
    limit: int = Query(10, ge=1, le=100),
    current_user: dict = Depends(get_current_user),
    db: Session = Depends(get_db)
):
    return (
        db.query(Payment)
        .filter(Payment.user_id == current_user["user_id"])
        .offset(skip)
        .limit(limit)
        .all()
    )


@app.get(
    "/payments/{payment_id}",
    response_model=PaymentResponse
)
def get_payment(
    payment_id: UUID,
    current_user: dict = Depends(get_current_user),
    db: Session = Depends(get_db)
):

    payment = db.query(Payment).filter(
        Payment.id == str(payment_id)
    ).first()

    if payment is None:
        raise HTTPException(
            status_code=404,
            detail="Payment not found"
        )

    if payment.user_id != current_user["user_id"]:
        raise HTTPException(
            status_code=403,
            detail="Access denied"
        )

    return payment
