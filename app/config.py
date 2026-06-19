from pydantic_settings import BaseSettings, SettingsConfigDict


class Settings(BaseSettings):
    database_url: str = "postgresql://user:password@postgres:5432/anomaly_db"
    redis_url: str = "redis://redis:6379"

    model_config = SettingsConfigDict(env_file=".env", extra="ignore")


settings = Settings()
