# app/database.py
from dotenv import load_dotenv
from sqlalchemy.ext.asyncio import AsyncSession, create_async_engine
from sqlalchemy.orm import sessionmaker

from app.config import settings
from app.db_url import async_url

# Loads .env into os.environ for the settings read with os.getenv.
load_dotenv()

# SSL is required for remote hosts and disabled for local ones.
engine = create_async_engine(async_url(settings.neon_db_url), echo=True, future=True)

async_session = sessionmaker(engine, expire_on_commit=False, class_=AsyncSession)


async def get_session() -> AsyncSession:
    async with async_session() as session:
        yield session
