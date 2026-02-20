# Лабораторная работа №1
## Монолит с четкой слоистой архитектурой

### Стек технологий:
- Python + FastAPI
- SQLAlchemy (ORM)
- SQLite

### Архитектура:
- Controller → Service → Repository → Entity

### Запуск:
```bash
pip install -r requirements.txt
uvicorn main:app --reload