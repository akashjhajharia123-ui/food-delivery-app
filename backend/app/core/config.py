from pydantic_settings import BaseSettings, SettingsConfigDict


class Settings(BaseSettings):
    mongo_url: str
    db_name: str = "food_delivery"
    jwt_secret: str
    jwt_expire_minutes: int = 60 * 24 * 7
    cookie_secure: bool = False
    admin_email: str = ""
    admin_password: str = ""
    seed_demo_users: bool = True

    model_config = SettingsConfigDict(env_file=".env", env_file_encoding="utf-8", extra="ignore")


settings = Settings()
