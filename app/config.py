import os
from pydantic_settings import BaseSettings

class Settings(BaseSettings):

    WEBHOOK_SECRET: str = None
    DATABASE_URL: str = None
    LOG_LEVEL: str = "INFO"

settings = Settings()