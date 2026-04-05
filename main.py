from fastapi import FastAPI, Depends, HTTPException, status, Query
from fastapi.security import HTTPBearer, HTTPAuthorizationCredentials
from sqlalchemy import create_engine, Column, Integer, String, DateTime, ForeignKey, Table
from sqlalchemy.ext.declarative import declarative_base
from sqlalchemy.orm import sessionmaker, Session, relationship
from sqlalchemy.orm import joinedload
from pydantic import BaseModel, EmailStr
from datetime import datetime, timedelta
from typing import List, Optional, Any
from passlib.context import CryptContext
from jose import jwt, JWTError
from cachetools import TTLCache, cached
import re

SECRET_KEY = "your-secret-key-change-in-production"
ALGORITHM = "HS256"
ACCESS_TOKEN_EXPIRE_MINUTES = 30

SQLALCHEMY_DATABASE_URL = "sqlite:///./customers.db"

engine = create_engine(
    SQLALCHEMY_DATABASE_URL,
    connect_args={"check_same_thread": False}
)

SessionLocal = sessionmaker(autocommit=False, autoflush=False, bind=engine)
Base = declarative_base()

user_roles = Table(
    'user_roles',
    Base.metadata,
    Column('user_id', Integer, ForeignKey('users.id')),
    Column('role_id', Integer, ForeignKey('roles.id'))
)


class Role(Base):
    __tablename__ = "roles"

    id = Column(Integer, primary_key=True, index=True)
    name = Column(String(50), unique=True, nullable=False)


class User(Base):
    __tablename__ = "users"

    id = Column(Integer, primary_key=True, index=True)
    username = Column(String(50), unique=True, nullable=False, index=True)
    password_hash = Column(String(255), nullable=False)
    roles = relationship("Role", secondary=user_roles, lazy="joined")


class Customer(Base):
    __tablename__ = "customers"

    id = Column(Integer, primary_key=True, index=True)
    first_name = Column(String(50), nullable=False)
    last_name = Column(String(50), nullable=False)
    email = Column(String(100), unique=True, nullable=False, index=True)
    created_at = Column(DateTime, default=datetime.now)


Base.metadata.create_all(bind=engine)

pwd_context = CryptContext(schemes=["bcrypt"], deprecated="auto")
security = HTTPBearer()

customer_cache = TTLCache(maxsize=1000, ttl=600)


def verify_password(plain_password, hashed_password):
    return pwd_context.verify(plain_password, hashed_password)


def get_password_hash(password):
    return pwd_context.hash(password)


def create_access_token(data: dict, expires_delta: Optional[timedelta] = None):
    to_encode = data.copy()
    expire = datetime.utcnow() + (expires_delta or timedelta(minutes=15))
    to_encode.update({"exp": expire})
    return jwt.encode(to_encode, SECRET_KEY, algorithm=ALGORITHM)


class Token(BaseModel):
    access_token: str
    token_type: str


class UserCreate(BaseModel):
    username: str
    password: str
    roles: List[str] = ["ROLE_USER"]


class UserLogin(BaseModel):
    username: str
    password: str


class RoleSchema(BaseModel):
    id: int
    name: str

    class Config:
        from_attributes = True


class UserResponse(BaseModel):
    id: int
    username: str
    roles: List[RoleSchema]

    class Config:
        from_attributes = True


class CustomerCreate(BaseModel):
    first_name: str
    last_name: str
    email: EmailStr


class CustomerUpdate(BaseModel):
    first_name: Optional[str] = None
    last_name: Optional[str] = None
    email: Optional[EmailStr] = None


class CustomerResponse(BaseModel):
    id: int
    first_name: str
    last_name: str
    email: str
    created_at: datetime

    class Config:
        from_attributes = True


class PaginatedResponse(BaseModel):
    items: List[CustomerResponse]
    total: int
    page: int
    size: int
    pages: int

    class Config:
        from_attributes = True


class ErrorResponse(BaseModel):
    detail: str


class CustomerRepository:
    def __init__(self, db: Session):
        self.db = db

    def get_by_id(self, customer_id: int):
        return self.db.query(Customer).filter(Customer.id == customer_id).first()

    def get_by_email(self, email: str):
        return self.db.query(Customer).filter(Customer.email == email).first()

    def get_all_paginated_filtered_sorted(
        self,
        page: int = 0,
        size: int = 10,
        sort_by: str = "id",
        sort_order: str = "asc",
        first_name: Optional[str] = None,
        last_name: Optional[str] = None,
        email: Optional[str] = None
    ):
        query = self.db.query(Customer)

        if first_name:
            query = query.filter(Customer.first_name.ilike(f"%{first_name}%"))
        if last_name:
            query = query.filter(Customer.last_name.ilike(f"%{last_name}%"))
        if email:
            query = query.filter(Customer.email.ilike(f"%{email}%"))

        if sort_order == "desc":
            query = query.order_by(getattr(Customer, sort_by, Customer.id).desc())
        else:
            query = query.order_by(getattr(Customer, sort_by, Customer.id).asc())

        total = query.count()
        items = query.offset(page * size).limit(size).all()

        return items, total

    def create(self, customer_data: CustomerCreate):
        customer = Customer(**customer_data.model_dump())
        self.db.add(customer)
        self.db.commit()
        self.db.refresh(customer)
        return customer

    def update(self, customer: Customer, update_data: CustomerUpdate):
        for key, value in update_data.model_dump(exclude_unset=True).items():
            setattr(customer, key, value)
        self.db.commit()
        self.db.refresh(customer)
        return customer

    def delete(self, customer: Customer):
        self.db.delete(customer)
        self.db.commit()


class UserRepository:
    def __init__(self, db: Session):
        self.db = db

    def get_by_username(self, username: str):
        return self.db.query(User).filter(User.username == username).first()

    def create(self, user_data: UserCreate, password_hash: str):
        user = User(username=user_data.username, password_hash=password_hash)
        for role_name in user_data.roles:
            role = self.db.query(Role).filter(Role.name == role_name).first()
            if not role:
                role = Role(name=role_name)
                self.db.add(role)
                self.db.flush()
            user.roles.append(role)
        self.db.add(user)
        self.db.commit()
        self.db.refresh(user)
        return user


class CustomerService:
    def __init__(self, db: Session):
        self.db = db
        self.repo = CustomerRepository(db)

    def _get_customer_or_404(self, customer_id: int):
        customer = self.repo.get_by_id(customer_id)
        if not customer:
            raise HTTPException(status_code=404, detail="Customer not found")
        return customer

    def _check_email_unique(self, email: str, exclude_id: Optional[int] = None):
        existing = self.repo.get_by_email(email)
        if existing and (exclude_id is None or existing.id != exclude_id):
            raise HTTPException(status_code=400, detail="Email already exists")

    @cached(cache=customer_cache, key=lambda self, customer_id: customer_id)
    def get_customer(self, customer_id: int):
        return self._get_customer_or_404(customer_id)

    def get_all_customers_paginated(
        self,
        page: int = 0,
        size: int = 10,
        sort_by: str = "id",
        sort_order: str = "asc",
        first_name: Optional[str] = None,
        last_name: Optional[str] = None,
        email: Optional[str] = None
    ):
        items, total = self.repo.get_all_paginated_filtered_sorted(
            page=page, size=size, sort_by=sort_by, sort_order=sort_order,
            first_name=first_name, last_name=last_name, email=email
        )
        pages = (total + size - 1) // size
        return PaginatedResponse(
            items=items,
            total=total,
            page=page,
            size=size,
            pages=pages
        )

    def create_customer(self, customer_data: CustomerCreate):
        self._check_email_unique(customer_data.email)
        customer_cache.clear()
        return self.repo.create(customer_data)

    def update_customer(self, customer_id: int, update_data: CustomerUpdate):
        customer = self._get_customer_or_404(customer_id)
        if update_data.email and update_data.email != customer.email:
            self._check_email_unique(update_data.email, customer_id)
        customer_cache.clear()
        return self.repo.update(customer, update_data)

    def delete_customer(self, customer_id: int):
        customer = self._get_customer_or_404(customer_id)
        customer_cache.clear()
        self.repo.delete(customer)
        return {"message": "Customer deleted"}


class UserService:
    def __init__(self, db: Session):
        self.db = db
        self.repo = UserRepository(db)

    def register_user(self, user_data: UserCreate):
        existing = self.repo.get_by_username(user_data.username)
        if existing:
            raise HTTPException(status_code=400, detail="Username already exists")
        password_hash = get_password_hash(user_data.password)
        return self.repo.create(user_data, password_hash)

    def authenticate_user(self, username: str, password: str):
        user = self.repo.get_by_username(username)
        if not user or not verify_password(password, user.password_hash):
            return None
        return user


class AuthController:
    def __init__(self, user_service: UserService):
        self.user_service = user_service

    def register(self, user_data: UserCreate):
        return self.user_service.register_user(user_data)

    def login(self, login_data: UserLogin):
        user = self.user_service.authenticate_user(login_data.username, login_data.password)
        if not user:
            raise HTTPException(
                status_code=status.HTTP_401_UNAUTHORIZED,
                detail="Incorrect username or password",
                headers={"WWW-Authenticate": "Bearer"},
            )
        roles = [role.name for role in user.roles]
        access_token = create_access_token(
            data={"sub": user.username, "roles": roles},
            expires_delta=timedelta(minutes=ACCESS_TOKEN_EXPIRE_MINUTES)
        )
        return Token(access_token=access_token, token_type="bearer")


def get_db():
    db = SessionLocal()
    try:
        yield db
    finally:
        db.close()


def get_current_user(credentials: HTTPAuthorizationCredentials = Depends(security), db: Session = Depends(get_db)):
    try:
        token = credentials.credentials
        payload = jwt.decode(token, SECRET_KEY, algorithms=[ALGORITHM])
        username: str = payload.get("sub")
        roles: List[str] = payload.get("roles", [])
        if username is None:
            raise HTTPException(status_code=401, detail="Invalid token")
        return {"username": username, "roles": roles}
    except JWTError:
        raise HTTPException(status_code=401, detail="Invalid token")


def require_role(required_role: str):
    def checker(current_user: dict = Depends(get_current_user)):
        user_roles_list = current_user.get("roles", [])
        if required_role not in user_roles_list:
            raise HTTPException(
                status_code=status.HTTP_403_FORBIDDEN,
                detail="Not enough permissions"
            )
        return current_user
    return checker


def get_customer_service(db: Session = Depends(get_db)):
    return CustomerService(db)


def get_user_service(db: Session = Depends(get_db)):
    return UserService(db)


app = FastAPI(title="Customer Management API v2")


@app.exception_handler(HTTPException)
async def http_exception_handler(request, exc):
    return ErrorResponse(detail=exc.detail)


@app.exception_handler(Exception)
async def general_exception_handler(request, exc):
    return ErrorResponse(detail="Internal server error")


@app.post("/api/auth/register", response_model=UserResponse, status_code=201)
def register(user: UserCreate, user_service: UserService = Depends(get_user_service)):
    return user_service.register_user(user)


@app.post("/api/auth/login", response_model=Token)
def login(login_data: UserLogin, user_service: UserService = Depends(get_user_service)):
    auth_controller = AuthController(user_service)
    return auth_controller.login(login_data)


@app.post("/api/v1/customers", response_model=CustomerResponse, status_code=201)
def create_customer(
    customer: CustomerCreate,
    service: CustomerService = Depends(get_customer_service),
    current_user: dict = Depends(require_role("ROLE_ADMIN"))
):
    return service.create_customer(customer)


@app.get("/api/v1/customers", response_model=PaginatedResponse)
def get_customers(
    page: int = Query(0, ge=0),
    size: int = Query(10, ge=1, le=100),
    sort: str = Query("id,asc"),
    first_name: Optional[str] = Query(None),
    last_name: Optional[str] = Query(None),
    email: Optional[str] = Query(None),
    service: CustomerService = Depends(get_customer_service),
    current_user: dict = Depends(require_role("ROLE_USER"))
):
    sort_parts = sort.split(",")
    sort_by = sort_parts[0] if sort_parts else "id"
    sort_order = sort_parts[1] if len(sort_parts) > 1 else "asc"
    
    if sort_by not in ["id", "first_name", "last_name", "email", "created_at"]:
        sort_by = "id"
    if sort_order not in ["asc", "desc"]:
        sort_order = "asc"
    
    return service.get_all_customers_paginated(
        page=page,
        size=size,
        sort_by=sort_by,
        sort_order=sort_order,
        first_name=first_name,
        last_name=last_name,
        email=email
    )


@app.get("/api/v1/customers/{customer_id}", response_model=CustomerResponse)
def get_customer(
    customer_id: int,
    service: CustomerService = Depends(get_customer_service),
    current_user: dict = Depends(require_role("ROLE_USER"))
):
    return service.get_customer(customer_id)


@app.put("/api/v1/customers/{customer_id}", response_model=CustomerResponse)
def update_customer(
    customer_id: int,
    customer: CustomerUpdate,
    service: CustomerService = Depends(get_customer_service),
    current_user: dict = Depends(require_role("ROLE_ADMIN"))
):
    return service.update_customer(customer_id, customer)


@app.delete("/api/v1/customers/{customer_id}")
def delete_customer(
    customer_id: int,
    service: CustomerService = Depends(get_customer_service),
    current_user: dict = Depends(require_role("ROLE_ADMIN"))
):
    return service.delete_customer(customer_id)


@app.get("/")
def root():
    return {
        "message": "Customer Management API v2",
        "version": "2.0",
        "features": ["JWT Authentication", "Role-based Authorization", "Caching", "Pagination", "Filtering", "Sorting", "API Versioning"],
        "endpoints": {
            "auth": "/api/auth/register, /api/auth/login",
            "customers_v1": "/api/v1/customers"
        },
        "docs": "/docs"
    }


if __name__ == "__main__":
    import uvicorn

    print("=" * 50)
    print("Запуск сервера...")
    print("База данных: customers.db")
    print("Документация: http://localhost:8000/docs")
    print("=" * 50)
    uvicorn.run(app, host="0.0.0.0", port=8000)