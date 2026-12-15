import os
from decimal import Decimal
from uuid import UUID, uuid4
import jwt, httpx
from jwt.exceptions import InvalidTokenError
from fastapi import FastAPI, Depends, HTTPException, Header
from fastapi.security import HTTPBearer, HTTPAuthorizationCredentials
from pydantic import BaseModel, Field
from sqlalchemy import create_engine, Column, String, Integer, Numeric, UniqueConstraint
from sqlalchemy.orm import declarative_base, sessionmaker, Session
JWT_SECRET_KEY=os.getenv('JWT_SECRET_KEY')
if not JWT_SECRET_KEY: raise RuntimeError('JWT_SECRET_KEY environment variable is required')
DATABASE_URL=os.getenv('DATABASE_URL','sqlite:///./cart.db')
PRODUCT_SERVICE_URL=os.getenv('PRODUCT_SERVICE_URL','http://localhost:8000')
ORDER_SERVICE_URL=os.getenv('ORDER_SERVICE_URL','http://localhost:8001')
PAYMENT_SERVICE_URL=os.getenv('PAYMENT_SERVICE_URL','http://localhost:8002')
NOTIFICATION_SERVICE_URL=os.getenv('NOTIFICATION_SERVICE_URL','http://localhost:8003')
INTERNAL_SERVICE_TOKEN=os.getenv('INTERNAL_SERVICE_TOKEN','')
engine=create_engine(DATABASE_URL,connect_args={'check_same_thread':False} if DATABASE_URL.startswith('sqlite') else {},pool_pre_ping=True)
SessionLocal=sessionmaker(bind=engine,autoflush=False,expire_on_commit=False)
Base=declarative_base()
class CartItem(Base):
    __tablename__='cart_items'
    __table_args__=(UniqueConstraint('user_id','product_id',name='uq_cart_user_product'),)
    id=Column(String(36),primary_key=True,default=lambda:str(uuid4()))
    user_id=Column(String(36),nullable=False,index=True)
    product_id=Column(String(36),nullable=False)
    product_name=Column(String(150),nullable=False)
    image_url=Column(String(1000),nullable=True)
    unit_price=Column(Numeric(10,2),nullable=False)
    quantity=Column(Integer,nullable=False,default=1)
Base.metadata.create_all(engine)
app=FastAPI(title='Cart and Checkout Service',version='1.0.0')
security=HTTPBearer(auto_error=False)
def get_db():
    db=SessionLocal()
    try: yield db
    finally: db.close()
def current_user(credentials:HTTPAuthorizationCredentials|None=Depends(security)):
    if credentials is None: raise HTTPException(401,'Authentication required')
    try:
        payload=jwt.decode(credentials.credentials,JWT_SECRET_KEY,algorithms=['HS256'],options={'require':['exp','sub']})
        user_id=str(UUID(payload['sub']))
        return {'user_id':user_id,'token':credentials.credentials}
    except (InvalidTokenError,ValueError,KeyError,TypeError): raise HTTPException(401,'Invalid or expired token')
class CartItemInput(BaseModel): product_id:UUID; quantity:int=Field(default=1,ge=1,le=100)
class QuantityUpdate(BaseModel): quantity:int=Field(ge=1,le=100)
class CheckoutRequest(BaseModel): simulate_result:str=Field(default='success',pattern='^(success|failed)$')
def call_product(product_id):
    try: r=httpx.get(f'{PRODUCT_SERVICE_URL}/products/{product_id}',timeout=8)
    except httpx.RequestError: raise HTTPException(503,'Product Service unavailable')
    if r.status_code==404: raise HTTPException(404,'Product not found')
    if r.status_code!=200: raise HTTPException(502,'Could not validate product')
    return r.json()
def cart_payload(db,user_id):
    rows=db.query(CartItem).filter(CartItem.user_id==user_id).all()
    items=[]; total=Decimal('0.00'); count=0
    for row in rows:
        sub=Decimal(str(row.unit_price))*row.quantity; total+=sub; count+=row.quantity
        items.append({'product_id':row.product_id,'name':row.product_name,'image_url':row.image_url,'unit_price':float(row.unit_price),'quantity':row.quantity,'subtotal':float(sub)})
    return {'items':items,'total_items':count,'total_amount':float(total),'currency':'INR'}
@app.get('/health')
def health(): return {'status':'healthy','service':'cart-service'}
@app.get('/cart')
def get_cart(user=Depends(current_user),db:Session=Depends(get_db)): return cart_payload(db,user['user_id'])
@app.post('/cart/items')
def add_item(data:CartItemInput,user=Depends(current_user),db:Session=Depends(get_db)):
    p=call_product(data.product_id)
    if data.quantity>p['stock']: raise HTTPException(409,'Requested quantity exceeds available stock')
    row=db.query(CartItem).filter_by(user_id=user['user_id'],product_id=str(data.product_id)).first()
    if row:
        if row.quantity+data.quantity>p['stock']: raise HTTPException(409,'Requested quantity exceeds available stock')
        row.quantity+=data.quantity; row.unit_price=Decimal(str(p['price'])); row.product_name=p['name']; row.image_url=p.get('image_url')
    else:
        row=CartItem(user_id=user['user_id'],product_id=str(data.product_id),product_name=p['name'],image_url=p.get('image_url'),unit_price=Decimal(str(p['price'])),quantity=data.quantity); db.add(row)
    db.commit(); return cart_payload(db,user['user_id'])
@app.patch('/cart/items/{product_id}')
def update_item(product_id:UUID,data:QuantityUpdate,user=Depends(current_user),db:Session=Depends(get_db)):
    p=call_product(product_id)
    if data.quantity>p['stock']: raise HTTPException(409,'Requested quantity exceeds available stock')
    row=db.query(CartItem).filter_by(user_id=user['user_id'],product_id=str(product_id)).first()
    if not row: raise HTTPException(404,'Cart item not found')
    row.quantity=data.quantity; row.unit_price=Decimal(str(p['price'])); db.commit(); return cart_payload(db,user['user_id'])
@app.delete('/cart/items/{product_id}')
def remove_item(product_id:UUID,user=Depends(current_user),db:Session=Depends(get_db)):
    row=db.query(CartItem).filter_by(user_id=user['user_id'],product_id=str(product_id)).first()
    if not row: raise HTTPException(404,'Cart item not found')
    db.delete(row); db.commit(); return cart_payload(db,user['user_id'])
@app.delete('/cart')
def clear_cart(user=Depends(current_user),db:Session=Depends(get_db)):
    db.query(CartItem).filter_by(user_id=user['user_id']).delete(); db.commit(); return {'message':'Cart cleared'}
def downstream(method,url,token,**kwargs):
    try: r=httpx.request(method,url,headers={'Authorization':f'Bearer {token}'},timeout=12,**kwargs)
    except httpx.RequestError: raise HTTPException(503,f'Downstream service unavailable: {url}')
    if r.status_code>=400:
        try: detail=r.json().get('detail',r.text)
        except Exception: detail=r.text
        raise HTTPException(r.status_code if r.status_code<500 else 502,str(detail))
    return r.json()
def internal_post(url,quantity):
    try: r=httpx.post(url,headers={'X-Internal-Token':INTERNAL_SERVICE_TOKEN},json={'quantity':quantity},timeout=8)
    except httpx.RequestError: raise HTTPException(503,'Product inventory service unavailable')
    if r.status_code>=400: raise HTTPException(r.status_code,'Inventory reservation failed: '+r.text[:300])
    return r.json()
@app.post('/cart/checkout')
def checkout(data:CheckoutRequest,user=Depends(current_user),db:Session=Depends(get_db)):
    if not INTERNAL_SERVICE_TOKEN: raise HTTPException(503,'INTERNAL_SERVICE_TOKEN is not configured')
    rows=db.query(CartItem).filter_by(user_id=user['user_id']).all()
    if not rows: raise HTTPException(400,'Your cart is empty')
    # Refresh catalog prices and validate stock before reserving any inventory.
    products=[]
    for row in rows:
        p=call_product(row.product_id)
        if row.quantity>p['stock']: raise HTTPException(409,f'Insufficient stock for {p["name"]}')
        products.append((row,p))
    reserved=[]; created_orders=[]; created_payments=[]
    try:
        for row,p in products:
            internal_post(f'{PRODUCT_SERVICE_URL}/internal/products/{row.product_id}/reserve',row.quantity)
            reserved.append((row.product_id,row.quantity))
        for row,p in products:
            order=downstream('POST',f'{ORDER_SERVICE_URL}/orders',user['token'],json={'item_name':p['name'],'quantity':row.quantity,'unit_price':p['price']})
            created_orders.append(order)
            payment=downstream('POST',f'{PAYMENT_SERVICE_URL}/payments',user['token'],json={'order_id':order['id'],'simulate_result':data.simulate_result})
            created_payments.append(payment)
            if payment['status']!='success':
                downstream('PATCH',f'{ORDER_SERVICE_URL}/orders/{order["id"]}/status',user['token'],json={'status':'cancelled'})
                for oid in [o['id'] for o in created_orders[:-1]]:
                    # Successful earlier payments are not reversible; this branch is only expected for a failed simulated payment.
                    pass
                for pid,qty in reserved: internal_post(f'{PRODUCT_SERVICE_URL}/internal/products/{pid}/release',qty)
                return {'status':'payment_failed','message':'Payment failed. Your cart has been retained; reserved stock was released.','orders':created_orders,'payments':created_payments,'currency':'INR'}
            # Secure internal transition from pending to confirmed after successful payment.
            try:
                rr=httpx.post(f'{ORDER_SERVICE_URL}/internal/orders/{order["id"]}/confirm',headers={'X-Internal-Token':INTERNAL_SERVICE_TOKEN},timeout=8)
                rr.raise_for_status()
            except Exception as exc: raise HTTPException(502,'Payment succeeded but order confirmation failed; contact support with order '+order['id']) from exc
        # Notifications are best-effort after the financial/order state is committed.
        notification_errors=[]
        for order,payment in zip(created_orders,created_payments):
            for payload in [
                {'title':'Order confirmed','message':f'Order {order["id"]} for {order["item_name"]} is confirmed.','notification_type':'order'},
                {'title':'Payment successful','message':f'Payment for order {order["id"]} was successful.','notification_type':'payment'}]:
                try: downstream('POST',f'{NOTIFICATION_SERVICE_URL}/notifications',user['token'],json=payload)
                except Exception as exc: notification_errors.append(str(exc))
        db.query(CartItem).filter_by(user_id=user['user_id']).delete(); db.commit()
        total=sum((Decimal(str(o['total_amount'])) for o in created_orders),Decimal('0.00'))
        return {'status':'success','message':'Checkout completed successfully','orders':created_orders,'payments':created_payments,'total_amount':float(total),'currency':'INR','notifications':'partial' if notification_errors else 'sent'}
    except HTTPException:
        # Compensate only when no payment has succeeded. Never restore stock for paid orders.
        if not any(p.get('status')=='success' for p in created_payments):
            for order in created_orders:
                try: downstream('PATCH',f'{ORDER_SERVICE_URL}/orders/{order["id"]}/status',user['token'],json={'status':'cancelled'})
                except Exception: pass
            for pid,qty in reserved:
                try: internal_post(f'{PRODUCT_SERVICE_URL}/internal/products/{pid}/release',qty)
                except Exception: pass
        raise
