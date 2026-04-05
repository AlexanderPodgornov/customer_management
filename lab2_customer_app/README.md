# Лабораторная работа №2: Безопасность, кэширование и продвинутое API

## Описание
Модернизированное приложение "Управление клиентами" с реализацией:
- **Безопасность**: JWT-аутентификация, роли (USER/ADMIN)
- **Кэширование**: TTL-кэш для ускорения чтения данных
- **Продвинутое API**: пагинация, фильтрация, сортировка, версионирование

## Структура проекта
```
lab2_customer_app/
├── main.py              # Основной код приложения
├── requirements.txt     # Зависимости
└── README.md           # Документация
```

## Архитектура (Controller → Service → Repository → Entity)

### Entity Layer
- `User` - пользователь с ролями
- `Role` - роли (ROLE_USER, ROLE_ADMIN)
- `UserRole` - связь многие-ко-многим
- `Customer` - клиент

### Repository Layer
- `UserRepository` - операции с пользователями
- `CustomerRepository` - операции с клиентами (CRUD + пагинация/фильтрация/сортировка)

### Service Layer
- `UserService` - регистрация, аутентификация, JWT
- `CustomerService` - бизнес-логика + кэширование

### Controller Layer
- `/api/auth/register` - регистрация
- `/api/auth/login` - получение токена
- `/api/v1/customers` - CRUD операции с пагинацией, фильтрацией, сортировкой

## Установка и запуск

```bash
# Установка зависимостей
pip install -r requirements.txt

# Запуск сервера
python main.py
```

## Использование

### 1. Вход под администратором по умолчанию
```
POST /api/auth/login
{
    "username": "admin",
    "password": "admin123"
}
```

### 2. Получение списка клиентов с пагинацией
```
GET /api/v1/customers?page=0&size=10&sort=last_name,asc&first_name=John
Authorization: Bearer <token>
```

### 3. Создание клиента (только ADMIN)
```
POST /api/v1/customers
Authorization: Bearer <token>
{
    "first_name": "John",
    "last_name": "Doe",
    "email": "john@example.com"
}
```

## Функционал

### Безопасность
- JWT-токены с временем жизни 90 минут
- Роли: ROLE_USER (чтение), ROLE_ADMIN (полный доступ)
- Хеширование паролей через BCrypt

### Кэширование
- TTL-кэш на 10 минут
- Автоматическая инвалидация при изменении данных
- Максимальный размер: 1000 записей

### Продвинутое API
- **Пагинация**: `?page=0&size=10`
- **Сортировка**: `?sort=field,asc|desc`
- **Фильтрация**: `?first_name=X&last_name=Y&email=Z`
- **Версионирование**: `/api/v1/customers`

## Документация
Откройте http://localhost:8000/docs после запуска
