"""Environment-configured SQLAlchemy database session."""
import os
from sqlalchemy import create_engine
from sqlalchemy.orm import DeclarativeBase, sessionmaker

DATABASE_URL=os.getenv("DATABASE_URL", "sqlite:///./studentflex.db")
if DATABASE_URL.startswith("postgres://"):
    DATABASE_URL="postgresql+psycopg://"+DATABASE_URL[len("postgres://"):]
elif DATABASE_URL.startswith("postgresql://") and "+" not in DATABASE_URL.split(":",1)[0]:
    DATABASE_URL="postgresql+psycopg://"+DATABASE_URL[len("postgresql://"):]
connect_args={"check_same_thread":False} if DATABASE_URL.startswith("sqlite") else {}
engine=create_engine(DATABASE_URL, pool_pre_ping=True, connect_args=connect_args)
SessionLocal=sessionmaker(bind=engine, autoflush=False, expire_on_commit=False)

class Base(DeclarativeBase): pass

if DATABASE_URL.startswith("sqlite"):
    from sqlalchemy import event
    @event.listens_for(engine,"connect")
    def _sqlite_foreign_keys(connection, _record):
        cursor=connection.cursor(); cursor.execute("PRAGMA foreign_keys=ON"); cursor.close()

def get_db():
    db=SessionLocal()
    try: yield db
    finally: db.close()
