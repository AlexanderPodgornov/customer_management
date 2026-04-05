from fastapi import FastAPI, Depends, HTTPException, status, Query
from sqlalchemy import create_engine, Column, Integer, String, DateTime, func
from sqlalchemy.ext.declarative import declarative_base
from sqlalchemy.orm import sessionmaker, Session, relationship
from pydantic import BaseModel, EmailStr
from datetime import datetime, timedelta
from typing import List, Optional, Dict, Any
from passlib.context import CryptContext
from jose import JWTError, jwt
from fastapi.security import HTTPBearer, HTTPAuthorizationCredentials
from enum import Enum
import time

# --- Конфигурация ---
SQLALCHEMY_DATABASE_URL = "sqlite:///./customers.db"
SECRET_KEY = "your-secret-key-change-in-production-lab2"
ALGORITHM = "HS256"
ACCESS_TOKEN_EXPIRE_MINUTES = 90

# --- Инициализация базы данных ---
engine = create_engine(
    SQLALCHEMY_DATABASE_URL,
    connect_args={"check_same_thread": False}
)
SessionLocal = sessionmaker(autocommit=False, autoflush=False, bind=engine)
Base = declarative_base()

# --- Модели (Entity Layer) ---
class RoleEnum(str, Enum):
    USER = "ROLE_USER"
    ADMIN = "ROLE_ADMIN"

class User(Base):
    __tablename__ = "users"
    
    id = Column(Integer, primary_key=True, index=True)
    username = Column(String(50), unique=True, nullable=False, index=True)
    password_hash = Column(String(255), nullable=False)
    
    roles = relationship("Role", secondary="user_roles", back_populates="users")

class Role(Base):
    __tablename__ = "roles"
    
    id = Column(Integer, primary_key=True, index=True)
    name = Column(String(50), unique=True, nullable=False)
    
    users = relationship("User", secondary="user_roles", back_populates="roles")

class UserRole(Base):
    __tablename__ = "user_roles"
    
    user_id = Column(Integer, Column("users.id"), primary_key=True)
    role_id = Column(Integer, Column("roles.id"), primary_key=True)

class Customer(Base):
    __tablename__ = "customers"

    id = Column(Integer, primary_key=True, index=True)
    first_name = Column(String(50), nullable=False)
    last_name = Column(String(50), nullable=False)
    email = Column(String(100), unique=True, nullable=False, index=True)
    created_at = Column(DateTime, default=datetime.now)

Base.metadata.create_all(bind=engine)

# --- Кэш (Caching Layer) ---
class TTLCache:
    def __init__(self, max_size: int = 1000, ttl: int = 600):
        self.cache: Dict[str, tuple] = {}
        self.max_size = max_size
        self.ttl = ttl

    def _is_expired(self, timestamp: datetime) -> bool:
        return datetime.now() > timestamp

    def get(self, key: str):
        if key in self.cache:
            value, expiry_time = self.cache[key]
            if not self._is_expired(expiry_time):
                return value
            else:
                del self.cache[key]
        return None

    def set(self, key: str, value: Any):
        if len(self.cache) >= self.max_size:
            oldest_key = next(iter(self.cache))
            del self.cache[oldest_key]
        self.cache[key] = (value, datetime.now() + timedelta(seconds=self.ttl))

    def clear(self):
        self.cache.clear()

customer_cache = TTLCache(max_size=1000, ttl=600)

# --- DTO (Data Transfer Objects) ---
class UserCreate(BaseModel):
    username: str
    password: str
    roles: List[RoleEnum] = [RoleEnum.USER]

class UserLogin(BaseModel):
    username: str
    password: str

class Token(BaseModel):
    access_token: str
    token_type: str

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

# --- Репозиторий (Repository Layer) ---
class UserRepository:
    def __init__(self, db: Session):
        self.db = db

    def get_by_username(self, username: str):
        return self.db.query(User).filter(User.username == username).first()

    def create(self, user: User, role_ids: List[int]):
        self.db.add(user)
        for role_id in role_ids:
            user_role = UserRole(user_id=user.id, role_id=role_id)
            self.db.add(user_role)
        self.db.commit()
        self.db.refresh(user)
        return user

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
        sort_field: str = "id", 
        sort_dir: str = "asc",
        first_name: Optional[str] = None,
        last_name: Optional[str] = None,
        email: Optional[str] = None
    ):
        query = self.db.query(Customer)
        
        # Фильтрация
        if first_name:
            query = query.filter(Customer.first_name.ilike(f"%{first_name}%"))
        if last_name:
            query = query.filter(Customer.last_name.ilike(f"%{last_name}%"))
        if email:
            query = query.filter(Customer.email.ilike(f"%{email}%"))
        
        # Сортировка
        if sort_field not in ['id', 'first_name', 'last_name', 'email', 'created_at']:
            sort_field = 'id'
        column = getattr(Customer, sort_field)
        if sort_dir.lower() == 'desc':
            column = column.desc()
        else:
            column = column.asc()
        query = query.order_by(column)
        
        # Пагинация
        total = query.count()
        offset = page * size
        items = query.offset(offset).limit(size).all()
        
        return {
            "items": items,
            "total": total,
            "page": page,
            "size": size,
            "pages": (total + size - 1) // size if size > 0 else 0
        }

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

# --- Сервис (Service Layer) ---
pwd_context = CryptContext(schemes=["bcrypt"], deprecated="auto")

def hash_password(password: str) -> str:
    return pwd_context.hash(password)

def verify_password(plain_password: str, hashed_password: str) -> bool:
    try:
        return pwd_context.verify(plain_password, hashed_password)
    except:
        return False

def create_access_token(data: dict, expires_delta: Optional[timedelta] = None):
    to_encode = data.copy()
    if expires_delta:
        expire = datetime.utcnow() + expires_delta
    else:
        expire = datetime.utcnow() + timedelta(minutes=ACCESS_TOKEN_EXPIRE_MINUTES)
    to_encode.update({"exp": expire})
    encoded_jwt = jwt.encode(to_encode, SECRET_KEY, algorithm=ALGORITHM)
    return encoded_jwt

def decode_token(token: str) -> Optional[Dict]:
    try:
        payload = jwt.decode(token, SECRET_KEY, algorithms=[ALGORITHM])
        username: str = payload.get("sub")
        roles: List[str] = payload.get("roles", [])
        if username is None or roles is None:
            return None
        return {"username": username, "roles": roles}
    except JWTError:
        return None

class UserService:
    def __init__(self, db: Session):
        self.repo = UserRepository(db)
        self.db = db

    def register_user(self, user_data: UserCreate):
        existing_user = self.repo.get_by_username(user_data.username)
        if existing_user:
            raise HTTPException(status_code=400, detail="Username already registered")
        
        user = User(username=user_data.username, password_hash=hash_password(user_data.password))
        
        role_ids = []
        for role_enum in user_data.roles:
            role = self.db.query(Role).filter(Role.name == role_enum.value).first()
            if role:
                role_ids.append(role.id)
            else:
                new_role = Role(name=role_enum.value)
                self.db.add(new_role)
                self.db.commit()
                self.db.refresh(new_role)
                role_ids.append(new_role.id)
        
        return self.repo.create(user, role_ids)

    def authenticate_user(self, username: str, password: str):
        user = self.repo.get_by_username(username)
        if not user or not verify_password(password, user.password_hash):
            return None
        
        roles = [role.name for role in user.roles]
        return {"username": user.username, "roles": roles}

security = HTTPBearer()

def get_current_user(credentials: HTTPAuthorizationCredentials = Depends(security)):
    token_data = decode_token(credentials.credentials)
    if token_data is None:
        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED,
            detail="Could not validate credentials",
            headers={"WWW-Authenticate": "Bearer"},
        )
    return token_data

def require_role(required_role: RoleEnum):
    def role_checker(current_user: dict = Depends(get_current_user)):
        if required_role.value not in current_user["roles"]:
            raise HTTPException(
                status_code=status.HTTP_403_FORBIDDEN,
                detail="Operation not permitted"
            )
        return current_user
    return role_checker

class CustomerService:
    def __init__(self, db: Session):
        self.repo = CustomerRepository(db)
        self.db = db

    def _get_customer_or_404(self, customer_id: int):
        # Проверка кэша
        cached = customer_cache.get(f"customer_{customer_id}")
        if cached:
            return Customer(**cached)
        
        customer = self.repo.get_by_id(customer_id)
        if not customer:
            raise HTTPException(status_code=404, detail="Customer not found")
        
        # Сохранение в кэш
        customer_cache.set(f"customer_{customer_id}", {
            "id": customer.id,
            "first_name": customer.first_name,
            "last_name": customer.last_name,
            "email": customer.email,
            "created_at": customer.created_at
        })
        
        return customer

    def get_all_customers(
        self, 
        page: int = 0, 
        size: int = 10, 
        sort: str = "id,asc",
        first_name: Optional[str] = None,
        last_name: Optional[str] = None,
        email: Optional[str] = None
    ):
        sort_parts = sort.split(',')
        sort_field = sort_parts[0] if len(sort_parts) > 0 else "id"
        sort_dir = sort_parts[1] if len(sort_parts) > 1 else "asc"
        
        result = self.repo.get_all_paginated_filtered_sorted(
            page=page, 
            size=size, 
            sort_field=sort_field, 
            sort_dir=sort_dir,
            first_name=first_name,
            last_name=last_name,
            email=email
        )
        
        return {
            "items": [CustomerResponse.model_validate(item) for item in result["items"]],
            "total": result["total"],
            "page": result["page"],
            "size": result["size"],
            "pages": result["pages"]
        }

    def get_customer(self, customer_id: int):
        return self._get_customer_or_404(customer_id)

    def create_customer(self, customer_data: CustomerCreate):
        existing = self.repo.get_by_email(customer_data.email)
        if existing:
            raise HTTPException(status_code=400, detail="Email already exists")
        
        customer = self.repo.create(customer_data)
        
        # Инвалидация кэша
        customer_cache.clear()
        
        return CustomerResponse.model_validate(customer)

    def update_customer(self, customer_id: int, update_data: CustomerUpdate):
        customer = self._get_customer_or_404(customer_id)
        
        if update_data.email and update_data.email != customer.email:
            existing = self.repo.get_by_email(update_data.email)
            if existing:
                raise HTTPException(status_code=400, detail="Email already exists")
        
        updated = self.repo.update(customer, update_data)
        
        # Инвалидация кэша
        customer_cache.clear()
        
        return CustomerResponse.model_validate(updated)

    def delete_customer(self, customer_id: int):
        customer = self._get_customer_or_404(customer_id)
        self.repo.delete(customer)
        
        # Инвалидация кэша
        customer_cache.clear()
        
        return {"message": "Customer deleted"}

# --- Контроллер (Controller Layer) ---
def get_db():
    db = SessionLocal()
    try:
        yield db
    finally:
        db.close()

def get_user_service(db: Session = Depends(get_db)):
    return UserService(db)

def get_customer_service(db: Session = Depends(get_db)):
    return CustomerService(db)

app = FastAPI(title="Customer Management API v1", version="1.0.0")

@app.on_event("startup")
def init_default_admin():
    db = SessionLocal()
    try:
        # Создание ролей если не существуют
        for role_name in ["ROLE_USER", "ROLE_ADMIN"]:
            role = db.query(Role).filter(Role.name == role_name).first()
            if not role:
                db.add(Role(name=role_name))
        
        db.commit()
        
        # Создание админа по умолчанию
        admin_user = db.query(User).filter(User.username == "admin").first()
        if not admin_user:
            hashed_pw = hash_password("admin123")
            admin = User(username="admin", password_hash=hashed_pw)
            db.add(admin)
            db.commit()
            db.refresh(admin)
            
            user_role = db.query(Role).filter(Role.name == "ROLE_USER").first()
            admin_role = db.query(Role).filter(Role.name == "ROLE_ADMIN").first()
            
            if user_role and admin_role:
                db.add(UserRole(user_id=admin.id, role_id=user_role.id))
                db.add(UserRole(user_id=admin.id, role_id=admin_role.id))
                db.commit()
    finally:
        db.close()

# Auth endpoints
@app.post("/api/auth/register", response_model=dict)
def register(user_data: UserCreate, service: UserService = Depends(get_user_service)):
    result = service.register_user(user_data)
    return {"id": result.id, "username": result.username, "roles": [role.name for role in result.roles]}

@app.post("/api/auth/login", response_model=Token)
def login(user_data: UserLogin, service: UserService = Depends(get_user_service)):
    user = service.authenticate_user(user_data.username, user_data.password)
    if not user:
        raise HTTPException(status_code=401, detail="Invalid credentials")
    
    access_token = create_access_token(
        data={"sub": user["username"], "roles": user["roles"]},
        expires_delta=timedelta(minutes=ACCESS_TOKEN_EXPIRE_MINUTES)
    )
    return {"access_token": access_token, "token_type": "bearer"}

# Customer API v1 endpoints
@app.get("/api/v1/customers", response_model=PaginatedResponse)
def get_customers(
    current_user: dict = Depends(require_role(RoleEnum.USER)),
    page: int = Query(0, ge=0),
    size: int = Query(10, ge=1, le=100),
    sort: str = Query("id,asc"),
    first_name: Optional[str] = Query(None),
    last_name: Optional[str] = Query(None),
    email: Optional[str] = Query(None),
    service: CustomerService = Depends(get_customer_service)
):
    return service.get_all_customers(page, size, sort, first_name, last_name, email)

@app.get("/api/v1/customers/{customer_id}", response_model=CustomerResponse)
def get_customer(
    customer_id: int, 
    current_user: dict = Depends(require_role(RoleEnum.USER)),
    service: CustomerService = Depends(get_customer_service)
):
    return service.get_customer(customer_id)

@app.post("/api/v1/customers", response_model=CustomerResponse, status_code=201)
def create_customer(
    customer: CustomerCreate, 
    current_user: dict = Depends(require_role(RoleEnum.ADMIN)),
    service: CustomerService = Depends(get_customer_service)
):
    return service.create_customer(customer)

@app.put("/api/v1/customers/{customer_id}", response_model=CustomerResponse)
def update_customer(
    customer_id: int, 
    customer: CustomerUpdate, 
    current_user: dict = Depends(require_role(RoleEnum.ADMIN)),
    service: CustomerService = Depends(get_customer_service)
):
    return service.update_customer(customer_id, customer)

@app.delete("/api/v1/customers/{customer_id}")
def delete_customer(
    customer_id: int, 
    current_user: dict = Depends(require_role(RoleEnum.ADMIN)),
    service: CustomerService = Depends(get_customer_service)
):
    return service.delete_customer(customer_id)

@app.get("/")
def root():
    return {
        "message": "Customer Management API v1",
        "features": ["Security (JWT)", "Caching (TTL)", "Pagination", "Filtering", "Sorting", "Versioning"],
        "default_admin": "admin / admin123",
        "docs": "/docs"
    }

if __name__ == "__main__":
    import uvicorn
    
    print("=" * 60)
    print("Запуск сервера Lab 2...")
    print("База данных: customers.db")
    print("Админ по умолчанию: admin / admin123")
    print("Документация: http://localhost:8000/docs")
    print("Версия API: v1 (/api/v1/customers)")
    print("=" * 60)
    uvicorn.run(app, host="0.0.0.0", port=8000)
