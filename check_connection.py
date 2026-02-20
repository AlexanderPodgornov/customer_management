# check_connection.py
from sqlalchemy import create_engine, text

# ВАШИ ДАННЫЕ ИЗ DBEAVER:
DB_USER = "myuser12345"
DB_PASSWORD = "12345"
DB_NAME = "mycustomer_db"
DB_HOST = "localhost"
DB_PORT = "5432"

DATABASE_URL = f"postgresql://{DB_USER}:{DB_PASSWORD}@{DB_HOST}:{DB_PORT}/{DB_NAME}"

print(f"Подключение к: postgresql://{DB_USER}:****@{DB_HOST}:{DB_PORT}/{DB_NAME}")
print("-" * 50)

try:
    # Создаем подключение
    engine = create_engine(DATABASE_URL)

    # Пробуем подключиться
    with engine.connect() as conn:
        # Получаем информацию о подключении
        result = conn.execute(text("SELECT current_user, current_database(), version();"))
        user, db, version = result.fetchone()

        print("ПОДКЛЮЧЕНИЕ УСПЕШНО!")
        print(f"Пользователь: {user}")
        print(f"База данных: {db}")
        print(f"Версия PostgreSQL: {version[:50]}...")

        # Проверяем права на создание таблицы
        print("\nПроверка прав...")
        conn.execute(text("""
            CREATE TABLE IF NOT EXISTS test_connection (
                id SERIAL PRIMARY KEY,
                test_text VARCHAR(100)
            );
        """))
        conn.commit()
        print("Права на создание таблицы есть")

        # Удаляем тестовую таблицу
        conn.execute(text("DROP TABLE test_connection;"))
        conn.commit()
        print("Права на удаление таблицы есть")

        print("\nВСЕ ХОРОШО! Можно запускать основное приложение.")

except Exception as e:
    print(f"ОШИБКА: {e}")
    print("\nВозможные причины:")
    print("1. Неправильный пароль")
    print("2. PostgreSQL не запущен")
    print("3. База данных mycustomer_db не создана")
    print("4. Пользователь myuser12345 не имеет прав")