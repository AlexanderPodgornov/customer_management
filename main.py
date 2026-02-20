from fastapi import FastAPI, Depends, HTTPException, status
from sqlalchemy import create_engine, Column, Integer, String, DateTime
from sqlalchemy.ext.declarative import declarative_base
from sqlalchemy.orm import sessionmaker, Session
from pydantic import BaseModel, EmailStr
from datetime import datetime
from typing import List, Optional


SQLALCHEMY_DATABASE_URL = "sqlite:///./customers.db"


engine = create_engine(
    SQLALCHEMY_DATABASE_URL,
    connect_args={"check_same_thread": False}
)

SessionLocal = sessionmaker(autocommit=False, autoflush=False, bind=engine)
Base = declarative_base()



class Customer(Base):
    __tablename__ = "customers"

    id = Column(Integer, primary_key=True, index=True)
    first_name = Column(String(50), nullable=False)
    last_name = Column(String(50), nullable=False)
    email = Column(String(100), unique=True, nullable=False, index=True)
    created_at = Column(DateTime, default=datetime.now)



Base.metadata.create_all(bind=engine)
print("База данных SQLite создана: customers.db")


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

class CustomerRepository:
    def __init__(self, db: Session):
        self.db = db

    def get_by_id(self, customer_id: int):
        return self.db.query(Customer).filter(Customer.id == customer_id).first()

    def get_by_email(self, email: str):
        return self.db.query(Customer).filter(Customer.email == email).first()

    def get_all(self):
        return self.db.query(Customer).all()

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


class CustomerService:
    def __init__(self, db: Session):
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

    def get_customer(self, customer_id: int):
        return self._get_customer_or_404(customer_id)

    def get_all_customers(self):
        return self.repo.get_all()

    def create_customer(self, customer_data: CustomerCreate):
        self._check_email_unique(customer_data.email)
        return self.repo.create(customer_data)

    def update_customer(self, customer_id: int, update_data: CustomerUpdate):
        customer = self._get_customer_or_404(customer_id)
        if update_data.email and update_data.email != customer.email:
            self._check_email_unique(update_data.email, customer_id)
        return self.repo.update(customer, update_data)

    def delete_customer(self, customer_id: int):
        customer = self._get_customer_or_404(customer_id)
        self.repo.delete(customer)
        return {"message": "Customer deleted"}


def get_db():
    db = SessionLocal()
    try:
        yield db
    finally:
        db.close()


def get_service(db: Session = Depends(get_db)):
    return CustomerService(db)


app = FastAPI(title="Customer Management API")


@app.post("/customers", response_model=CustomerResponse, status_code=201)
def create_customer(customer: CustomerCreate, service: CustomerService = Depends(get_service)):
    return service.create_customer(customer)


@app.get("/customers", response_model=List[CustomerResponse])
def get_customers(service: CustomerService = Depends(get_service)):
    return service.get_all_customers()


@app.get("/customers/{customer_id}", response_model=CustomerResponse)
def get_customer(customer_id: int, service: CustomerService = Depends(get_service)):
    return service.get_customer(customer_id)


@app.put("/customers/{customer_id}", response_model=CustomerResponse)
def update_customer(customer_id: int, customer: CustomerUpdate, service: CustomerService = Depends(get_service)):
    return service.update_customer(customer_id, customer)


@app.delete("/customers/{customer_id}")
def delete_customer(customer_id: int, service: CustomerService = Depends(get_service)):
    return service.delete_customer(customer_id)


@app.get("/")
def root():
    return {
        "message": "Customer Management API",
        "database": "SQLite (файл customers.db)",
        "status": "работает!",
        "docs": "/docs"
    }


if __name__ == "__main__":
    import uvicorn

    print("=" * 50)
    print("Запуск сервера...")
    print("База данных: customers.db (создастся автоматически)")
    print("Документация: http://localhost:8000/docs")
    print("=" * 50)
    uvicorn.run(app, host="0.0.0.0", port=8000)