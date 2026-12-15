import os
from datetime import datetime
from decimal import Decimal
from uuid import uuid4

from fastapi import FastAPI, Depends, HTTPException, Query
from pydantic import BaseModel, ConfigDict
from sqlalchemy import (
    create_engine, Column, String, Text, Integer, Numeric,
    Boolean, DateTime, select, or_
)
from sqlalchemy.orm import declarative_base, sessionmaker, Session

DATABASE_URL = os.getenv("DATABASE_URL", "sqlite:///./products.db")

connect_args = {"check_same_thread": False} if DATABASE_URL.startswith("sqlite") else {}
engine = create_engine(DATABASE_URL, connect_args=connect_args)
SessionLocal = sessionmaker(bind=engine, autoflush=False, autocommit=False)
Base = declarative_base()


class Product(Base):
    __tablename__ = "products"

    id = Column(String(36), primary_key=True, default=lambda: str(uuid4()))
    name = Column(String(150), nullable=False, index=True)
    description = Column(Text, nullable=False)
    category = Column(String(80), nullable=False, index=True)
    price = Column(Numeric(10, 2), nullable=False)
    stock = Column(Integer, nullable=False, default=0)
    image_url = Column(Text, nullable=True)
    is_active = Column(Boolean, default=True, nullable=False)
    created_at = Column(DateTime, default=datetime.utcnow, nullable=False)


class ProductResponse(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: str
    name: str
    description: str
    category: str
    price: Decimal
    stock: int
    image_url: str | None
    is_active: bool
    created_at: datetime


app = FastAPI(
    title="ShopSphere Product Catalog",
    description="Product catalog API for the ShopSphere e-commerce platform",
    version="1.0.0",
)


SEED_PRODUCTS = [
    {
        "name": "Wireless Headphones",
        "description": "Comfortable over-ear wireless headphones with immersive sound and long battery life.",
        "category": "Electronics",
        "price": 2499,
        "stock": 35,
        "image_url": "https://images.unsplash.com/photo-1505740420928-5e560c06d30e?w=700",
    },
    {
        "name": "Smart Watch",
        "description": "Modern smartwatch with activity tracking, notifications and a bright display.",
        "category": "Electronics",
        "price": 3999,
        "stock": 22,
        "image_url": "https://images.unsplash.com/photo-1523275335684-37898b6baf30?w=700",
    },
    {
        "name": "Running Shoes",
        "description": "Lightweight everyday running shoes designed for comfort and support.",
        "category": "Fashion",
        "price": 1899,
        "stock": 40,
        "image_url": "https://images.unsplash.com/photo-1542291026-7eec264c27ff?w=700",
    },
    {
        "name": "Classic Backpack",
        "description": "Durable everyday backpack with a spacious main compartment.",
        "category": "Fashion",
        "price": 1299,
        "stock": 28,
        "image_url": "https://images.unsplash.com/photo-1553062407-98eeb64c6a62?w=700",
    },
    {
        "name": "Coffee Maker",
        "description": "Compact coffee maker for fresh coffee at home.",
        "category": "Home",
        "price": 2799,
        "stock": 15,
        "image_url": "https://images.unsplash.com/photo-1495474472287-4d71bcdd2085?w=700",
    },
    {
        "name": "Desk Lamp",
        "description": "Minimal adjustable desk lamp for workspaces and study tables.",
        "category": "Home",
        "price": 899,
        "stock": 50,
        "image_url": "https://images.unsplash.com/photo-1507473885765-e6ed057f782c?w=700",
    },
    {
        "name": "Travel Water Bottle",
        "description": "Reusable insulated bottle for everyday use and travel.",
        "category": "Lifestyle",
        "price": 599,
        "stock": 60,
        "image_url": "https://images.unsplash.com/photo-1602143407151-7111542de6e8?w=700",
    },
    {
        "name": "Sunglasses",
        "description": "Classic everyday sunglasses with a lightweight frame.",
        "category": "Fashion",
        "price": 999,
        "stock": 32,
        "image_url": "https://images.unsplash.com/photo-1511499767150-a48a237f0083?w=700",
    },
]


def get_db():
    db = SessionLocal()
    try:
        yield db
    finally:
        db.close()


def seed_products():
    with SessionLocal() as db:
        existing = db.scalar(select(Product.id).limit(1))
        if existing:
            return

        for item in SEED_PRODUCTS:
            db.add(Product(**item))
        db.commit()


Base.metadata.create_all(bind=engine)
seed_products()


@app.get("/health")
def health():
    return {"status": "healthy", "service": "product-service"}


@app.get("/categories")
def get_categories(db: Session = Depends(get_db)):
    statement = (
        select(Product.category)
        .where(Product.is_active.is_(True))
        .distinct()
        .order_by(Product.category)
    )
    return {"categories": list(db.scalars(statement).all())}


@app.get("/products", response_model=list[ProductResponse])
def list_products(
    search: str | None = Query(default=None, max_length=100),
    category: str | None = Query(default=None, max_length=80),
    skip: int = Query(default=0, ge=0),
    limit: int = Query(default=20, ge=1, le=100),
    db: Session = Depends(get_db),
):
    statement = select(Product).where(Product.is_active.is_(True))

    if search:
        term = f"%{search.strip()}%"
        statement = statement.where(
            or_(
                Product.name.ilike(term),
                Product.description.ilike(term),
                Product.category.ilike(term),
            )
        )

    if category:
        statement = statement.where(Product.category.ilike(category.strip()))

    statement = statement.order_by(Product.created_at.desc()).offset(skip).limit(limit)
    return list(db.scalars(statement).all())


@app.get("/products/{product_id}", response_model=ProductResponse)
def get_product(product_id: str, db: Session = Depends(get_db)):
    product = db.get(Product, product_id)
    if not product or not product.is_active:
        raise HTTPException(status_code=404, detail="Product not found")
    return product
