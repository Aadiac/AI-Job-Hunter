from pathlib import Path
from pydantic_settings import BaseSettings, SettingsConfigDict

BACKEND_DIR = Path(__file__).resolve().parents[1]
ROOT_DIR = BACKEND_DIR.parent

class Settings(BaseSettings):
    database_url: str = "sqlite:///./job_agent.db"
    openai_api_key: str = ""
    openai_base_url: str = "https://api.openai.com/v1"
    openai_model: str = "gpt-4o-mini"
    applicant_name: str = ""
    applicant_email: str = ""
    applicant_phone: str = ""
    applicant_website: str = ""
    scan_interval_minutes: int = 180
    min_match_score: int = 35
    backend_cors_origins: str = "http://localhost:5173"
    model_config = SettingsConfigDict(
        env_file=(ROOT_DIR / ".env", BACKEND_DIR / ".env"),
        extra="ignore",
    )

settings = Settings()