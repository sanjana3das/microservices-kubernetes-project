import os
from decimal import Decimal
from uuid import uuid4
from fastapi import FastAPI, Depends, HTTPException, Header
from pydantic import BaseModel, Field
from sqlalchemy import create_engine, Column, String, Text, Numeric, Integer, Boolean, update
from sqlalchemy.orm import declarative_base, sessionmaker, Session

DATABASE_URL=os.getenv('DATABASE_URL','sqlite:///./products.db')
INTERNAL_SERVICE_TOKEN=os.getenv('INTERNAL_SERVICE_TOKEN','')
engine=create_engine(DATABASE_URL,connect_args={'check_same_thread':False} if DATABASE_URL.startswith('sqlite') else {},pool_pre_ping=True)
SessionLocal=sessionmaker(bind=engine,autoflush=False,expire_on_commit=False)
Base=declarative_base()
class Product(Base):
    __tablename__='products'
    id=Column(String(36),primary_key=True,default=lambda:str(uuid4()))
    name=Column(String(150),nullable=False)
    description=Column(Text,nullable=False,default='')
    category=Column(String(80),nullable=False,index=True)
    price=Column(Numeric(10,2),nullable=False)
    stock=Column(Integer,nullable=False,default=0)
    image_url=Column(String(1000),nullable=True)
    is_active=Column(Boolean,nullable=False,default=True)
Base.metadata.create_all(engine)
app=FastAPI(title='Product Catalog Service',version='1.0.0')
def get_db():
    db=SessionLocal()
    try: yield db
    finally: db.close()
class StockChange(BaseModel): quantity:int=Field(gt=0,le=1000)
def seed(db):
    if db.query(Product).count(): return
    rows=[
      ('Wireless Headphones','Bluetooth headphones with clear sound and comfortable ear cushions','Electronics','2499.00',25,'https://images.unsplash.com/photo-1505740420928-5e560c06d30e?w=700'),
      ('Smart Watch','Fitness tracking and everyday notifications','Electronics','3999.00',20,'https://images.unsplash.com/photo-1523275335684-37898b6baf30?w=700'),
      ('Running Shoes','Lightweight shoes for daily running','Fashion','1899.00',30,'https://images.unsplash.com/photo-1542291026-7eec264c27ff?w=700'),
      ('Classic Backpack','Everyday backpack with laptop compartment','Fashion','1299.00',18,'https://images.unsplash.com/photo-1553062407-98eeb64c6a62?w=700'),
      ('Coffee Maker','Compact drip coffee maker for home','Home','2799.00',12,'https://images.unsplash.com/photo-1495474472287-4d71bcdd2085?w=700'),
      ('Desk Lamp','Minimal LED desk lamp','Home','899.00',35,'https://images.unsplash.com/photo-1503602642458-232111445657?w=700'),
      ('Travel Water Bottle','Reusable insulated water bottle','Lifestyle','599.00',40,'https://images.unsplash.com/photo-1602143407151-7111542de6e8?w=700'),
      ('Sunglasses','Classic UV protective sunglasses','Lifestyle','999.00',22,'https://images.unsplash.com/photo-1511499767150-a48a237f0083?w=700')]
    for name,desc,cat,price,stock,img in rows: db.add(Product(name=name,description=desc,category=cat,price=Decimal(price),stock=stock,image_url=img,is_active=True))
    db.commit()
@app.on_event('startup')
def startup():
    db=SessionLocal()
    try: seed(db)
    finally: db.close()
def serialize(p): return {'id':p.id,'name':p.name,'description':p.description,'category':p.category,'price':float(p.price),'stock':p.stock,'image_url':p.image_url,'is_active':p.is_active}
@app.get('/health')
def health(): return {'status':'healthy','service':'product-service'}
@app.get('/categories')
def categories(db:Session=Depends(get_db)): return sorted({r[0] for r in db.query(Product.category).filter(Product.is_active.is_(True)).distinct().all()})
@app.get('/products')
def products(search:str|None=None,category:str|None=None,skip:int=0,limit:int=100,db:Session=Depends(get_db)):
    q=db.query(Product).filter(Product.is_active.is_(True))
    if search: q=q.filter((Product.name.ilike(f'%{search}%'))|(Product.description.ilike(f'%{search}%')))
    if category and category.lower()!='all': q=q.filter(Product.category==category)
    return [serialize(p) for p in q.order_by(Product.name).offset(max(skip,0)).limit(min(max(limit,1),100)).all()]
@app.get('/products/{product_id}')
def product(product_id:str,db:Session=Depends(get_db)):
    p=db.get(Product,product_id)
    if not p or not p.is_active: raise HTTPException(404,'Product not found')
    return serialize(p)
def authorize_internal(x_internal_token:str|None):
    if not INTERNAL_SERVICE_TOKEN or x_internal_token!=INTERNAL_SERVICE_TOKEN: raise HTTPException(403,'Internal service authentication failed')
@app.post('/internal/products/{product_id}/reserve')
def reserve_stock(product_id:str,data:StockChange,x_internal_token:str|None=Header(default=None),db:Session=Depends(get_db)):
    authorize_internal(x_internal_token)
    result=db.execute(update(Product).where(Product.id==product_id,Product.is_active.is_(True),Product.stock>=data.quantity).values(stock=Product.stock-data.quantity))
    if result.rowcount!=1: db.rollback(); raise HTTPException(409,'Product unavailable or insufficient stock')
    db.commit(); return serialize(db.get(Product,product_id))
@app.post('/internal/products/{product_id}/release')
def release_stock(product_id:str,data:StockChange,x_internal_token:str|None=Header(default=None),db:Session=Depends(get_db)):
    authorize_internal(x_internal_token)
    result=db.execute(update(Product).where(Product.id==product_id).values(stock=Product.stock+data.quantity))
    if result.rowcount!=1: db.rollback(); raise HTTPException(404,'Product not found')
    db.commit(); return serialize(db.get(Product,product_id))
