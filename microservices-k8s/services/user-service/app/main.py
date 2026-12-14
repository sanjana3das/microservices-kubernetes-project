
import os
from datetime import datetime, timezone
from uuid import UUID, uuid4

from fastapi import FastAPI, HTTPException, Depends, status
from pydantic import BaseModel, EmailStr, Field, ConfigDict, model_validator
from pwdlib import PasswordHash

from sqlalchemy import (
    create_engine,
    String,
    Boolean,
    DateTime,
    select,
    text
)
from sqlalchemy.orm import (
    DeclarativeBase,
    Mapped,
    mapped_column,
    sessionmaker,
    Session
)
from sqlalchemy.exc import IntegrityError


# --------------------------------------------------
# APPLICATION CONFIGURATION
# --------------------------------------------------

DATABASE_URL = os.getenv(
    "DATABASE_URL",
    "sqlite:///./users.db"
)

connect_args = (
    {"check_same_thread": False}
    if DATABASE_URL.startswith("sqlite")
    else {}
)

engine = create_engine(
    DATABASE_URL,
    connect_args=connect_args,
    pool_pre_ping=True
)

SessionLocal = sessionmaker(
    bind=engine,
    autoflush=False,
    expire_on_commit=False
)

password_hash = PasswordHash.recommended()

app = FastAPI(
    title="User Service",
    description="User registration and account management API",
    version="1.0.0"
)


# --------------------------------------------------
# DATABASE MODEL
# --------------------------------------------------

class Base(DeclarativeBase):
    pass


class User(Base):

    __tablename__ = "users"

    id: Mapped[UUID] = mapped_column(
        primary_key=True,
        default=uuid4
    )

    full_name: Mapped[str] = mapped_column(
        String(100),
        nullable=False
    )

    username: Mapped[str] = mapped_column(
        String(30),
        unique=True,
        index=True,
        nullable=False
    )

    email: Mapped[str] = mapped_column(
        String(255),
        unique=True,
        index=True,
        nullable=False
    )

    phone_number: Mapped[str | None] = mapped_column(
        String(20),
        nullable=True
    )

    password_hash: Mapped[str] = mapped_column(
        String(255),
        nullable=False
    )

    is_active: Mapped[bool] = mapped_column(
        Boolean,
        default=True,
        nullable=False
    )

    is_email_verified: Mapped[bool] = mapped_column(
        Boolean,
        default=False,
        nullable=False
    )

    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True),
        default=lambda: datetime.now(timezone.utc),
        nullable=False
    )

    updated_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True),
        default=lambda: datetime.now(timezone.utc),
        onupdate=lambda: datetime.now(timezone.utc),
        nullable=False
    )


# --------------------------------------------------
# REQUEST SCHEMA
# --------------------------------------------------

class UserRegister(BaseModel):

    full_name: str = Field(min_length=2, max_length=100)

    username: str = Field(
        min_length=3,
        max_length=30,
        pattern=r"^[a-zA-Z0-9_]+$"
    )

    email: EmailStr

    phone_number: str | None = Field(
        default=None,
        pattern=r"^\+[1-9]\d{7,14}$"
    )

    password: str = Field(min_length=12, max_length=128)

    confirm_password: str = Field(min_length=12, max_length=128)

    terms_accepted: bool

    @model_validator(mode="after")
    def validate_registration(self):

        if self.password != self.confirm_password:
            raise ValueError("Passwords do not match")

        if not self.terms_accepted:
            raise ValueError("Terms and conditions must be accepted")

        return self

    def normalize(self):

        self.full_name = self.full_name.strip()
        self.username = self.username.lower()
        self.email = str(self.email).lower()

        return self


# --------------------------------------------------
# RESPONSE SCHEMA
# --------------------------------------------------

class UserResponse(BaseModel):

    model_config = ConfigDict(from_attributes=True)

    id: UUID
    full_name: str
    username: str
    email: EmailStr
    phone_number: str | None
    is_active: bool
    is_email_verified: bool
    created_at: datetime
    updated_at: datetime


# --------------------------------------------------
# DATABASE DEPENDENCY
# --------------------------------------------------

def get_db():

    db = SessionLocal()

    try:
        yield db

    finally:
        db.close()


# --------------------------------------------------
# DATABASE INITIALIZATION
# --------------------------------------------------

@app.on_event("startup")
def initialize_database():

    Base.metadata.create_all(bind=engine)


# --------------------------------------------------
# HEALTH CHECK
# --------------------------------------------------

@app.get("/health")
def health_check(db: Session = Depends(get_db)):

    try:

        db.execute(text("SELECT 1"))

        return {
            "status": "healthy",
            "service": "user-service",
            "database": "connected"
        }

    except Exception:

        raise HTTPException(
            status_code=503,
            detail="Database unavailable"
        )


# --------------------------------------------------
# USER REGISTRATION
# --------------------------------------------------

@app.post(
    "/users/register",
    response_model=UserResponse,
    status_code=status.HTTP_201_CREATED
)
def register_user(
    user_data: UserRegister,
    db: Session = Depends(get_db)
):

    user_data.normalize()

    # Check existing email
    existing_email = db.scalar(
        select(User).where(User.email == user_data.email)
    )

    if existing_email:

        raise HTTPException(
            status_code=409,
            detail="Email already registered"
        )

    # Check existing username
    existing_username = db.scalar(
        select(User).where(User.username == user_data.username)
    )

    if existing_username:

        raise HTTPException(
            status_code=409,
            detail="Username already taken"
        )

    # Hash password before storage
    hashed_password = password_hash.hash(
        user_data.password
    )

    new_user = User(
        full_name=user_data.full_name,
        username=user_data.username,
        email=user_data.email,
        phone_number=user_data.phone_number,
        password_hash=hashed_password
    )

    try:

        db.add(new_user)
        db.commit()
        db.refresh(new_user)

        return new_user

    except IntegrityError:

        db.rollback()

        raise HTTPException(
            status_code=409,
            detail="Email or username already registered"
        )

    except Exception:

        db.rollback()

        raise HTTPException(
            status_code=500,
            detail="Unable to register user"
        )


# --------------------------------------------------
# GET USER PROFILE
# --------------------------------------------------

@app.get(
    "/users/{user_id}",
    response_model=UserResponse
)
def get_user(
    user_id: UUID,
    db: Session = Depends(get_db)
):

    user = db.get(User, user_id)

    if user is None:

        raise HTTPException(
            status_code=404,
            detail="User not found"
        )

    return user

