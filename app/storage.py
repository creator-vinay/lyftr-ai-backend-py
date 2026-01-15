from sqlalchemy.ext.asyncio import create_async_engine, AsyncSession
from sqlalchemy.orm import sessionmaker, declarative_base
from sqlalchemy import Column, String, Text
from app.config import settings

Base = declarative_base()

# Database Table Design
class Message(Base):
    __tablename__ = "messages"
    
    message_id = Column(String, primary_key=True)
    from_msisdn = Column(String, nullable=False)
    to_msisdn = Column(String, nullable=False)
    ts = Column(String, nullable=False)
    text = Column(Text, nullable=True)
    created_at = Column(String, nullable=False)

# Async Engine Setup
engine = create_async_engine(settings.DATABASE_URL, echo=False)
AsyncSessionLocal = sessionmaker(engine, class_=AsyncSession, expire_on_commit=False)

async def init_db():
    async with engine.begin() as conn:
        await conn.run_sync(Base.metadata.create_all)

# Database session dependency
async def get_db():
    async with AsyncSessionLocal() as session:
        yield session