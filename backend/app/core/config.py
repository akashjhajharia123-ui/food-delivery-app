from pydantic_settings import BaseSettings, SettingsConfigDict


class Settings(BaseSettings):
    mongo_url: str
    db_name: str = "food_delivery"
    jwt_secret: str
    demo_sms_enabled: bool = False
    otp_secret: str = ""
    jwt_expire_minutes: int = 60 * 24 * 7
    cookie_secure: bool = False
    order_timeout_worker_enabled: bool = True
    admin_email: str = ""
    admin_password: str = ""
    seed_demo_users: bool = True
    frontend_url: str = "http://127.0.0.1:3000"   # used in demo tracking links
    cors_origins: str = "http://127.0.0.1:3000,http://localhost:3000"

    @property
    def cors_origin_list(self) -> list[str]:
        return [origin.strip() for origin in self.cors_origins.split(",") if origin.strip()]

    model_config = SettingsConfigDict(env_file=".env", env_file_encoding="utf-8", extra="ignore")


settings = Settings()
