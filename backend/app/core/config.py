import os

from pydantic import Field, SecretStr, field_validator
from pydantic_settings import BaseSettings


class Settings(BaseSettings):
    DB_USER: str
    DB_PASSWORD: str
    DB_HOST: str
    DB_PORT: int
    DB_NAME: str
    DATABASE_URL: str
    SECRET_KEY: str

    @field_validator("SECRET_KEY")
    @classmethod
    def _secret_key_is_set(cls, value: str) -> str:
        # Fail closed: an empty or short key would make every login fail or tokens guessable.
        if len(value.strip()) < 32:
            raise ValueError(
                "SECRET_KEY must be at least 32 characters. Generate one with: "
                "python -c \"import secrets; print(secrets.token_hex(32))\""
            )
        return value

    # Module 6 calls Module 3 over HTTP on this same process, so the default must
    # follow the port uvicorn actually listens on (PORT), not a fixed 8000.
    MODULE3_API_BASE_URL: str = f"http://127.0.0.1:{os.environ.get('PORT', '8000')}"
    CORS_ORIGINS: str = "http://localhost:8082,http://127.0.0.1:8082"
    DISEASE_CONFIDENCE_THRESHOLD: float = Field(default=0.70, gt=0, le=1)
    DISEASE_MODEL_WEIGHTS_PATH: str | None = None
    EARTHDATA_TOKEN: SecretStr | None = None
    GEMINI_API_KEY: SecretStr | None = None
    GEMINI_MODEL: str = "gemini-3.5-flash"
    GEMINI_TIMEOUT_SECONDS: float = Field(default=20.0, gt=0, le=60)
    CHALLENGE_CLIMATE_ENABLED: bool = False
    CHALLENGE_ADVISORY_ENABLED: bool = False
    CHALLENGE_ROTATION_ENABLED: bool = False
    CHALLENGE_ADAPTIVE_DECISIONS_ENABLED: bool = False
    CHALLENGE_ACTION_CONFIRMATION_ENABLED: bool = False
    CHALLENGE_DISEASE_PROBLEM_SYNC_ENABLED: bool = False
    CHALLENGE_VOICE_ENABLED: bool = False
    OFFLINE_MODE: bool = False
    CLIMATE_CACHE_DIR: str = "data/climate/cache"
    EO_PILOT_DIR: str = "data/earth_observation"

    class Config:
        env_file = ".env"
        env_file_encoding = "utf-8"


settings = Settings()
