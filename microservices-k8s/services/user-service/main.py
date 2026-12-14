
from fastapi import FastAPI, HTTPException
from pydantic import BaseModel, EmailStr
from uuid import uuid4

app = FastAPI(title="User Service")

# Temporary in-memory storage
users = {}


# Request data validation
class UserCreate(BaseModel):
    name: str
    email: EmailStr


# Health check
@app.get("/health")
def health_check():
    return {"status": "healthy", "service": "user-service"}


# Register a new user
@app.post("/users", status_code=201)
def create_user(user: UserCreate):

    # Check duplicate email
    for existing_user in users.values():
        if existing_user["email"] == user.email:
            raise HTTPException(
                status_code=409,
                detail="Email already exists"
            )

    user_id = str(uuid4())

    new_user = {
        "id": user_id,
        "name": user.name,
        "email": str(user.email)
    }

    users[user_id] = new_user

    return new_user


# Get all users
@app.get("/users")
def get_users():
    return list(users.values())


# Get user by ID
@app.get("/users/{user_id}")
def get_user(user_id: str):

    if user_id not in users:
        raise HTTPException(
            status_code=404,
            detail="User not found"
        )

    return users[user_id]

