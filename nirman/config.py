import os
from functools import lru_cache
from pathlib import Path

from dotenv import load_dotenv
from pydantic_settings import BaseSettings, SettingsConfigDict

# Look for .env in current directory, parent directory, or system environment
_CURRENT_DIR = Path(__file__).resolve().parent
_PROJECT_ROOT = _CURRENT_DIR.parent
_ENV_FILE = _PROJECT_ROOT / ".env"

if _ENV_FILE.exists():
    load_dotenv(dotenv_path=_ENV_FILE)
else:
    load_dotenv()


def _clean(val: str | None) -> str:
    if not val:
        return ""
    val = val.strip()
    if (val.startswith('"') and val.endswith('"')) or (val.startswith("'") and val.endswith("'")):
        val = val[1:-1].strip()
    return val


class NirmanSettings(BaseSettings):
    """Configuration settings for Nirman Mobile Cloud Backend.
    
    Reads from environment variables (Render / Railway / Docker / Kubernetes)
    or local .env file.
    """

    model_config = SettingsConfigDict(
        env_file=str(_ENV_FILE) if _ENV_FILE.exists() else None,
        extra="ignore",
        case_sensitive=False,
    )

    supabase_url: str = ""
    supabase_service_role_key: str = ""
    groq_api_key: str = ""
    groq_vision_model: str = "qwen/qwen3.6-27b"
    port: int = 8000

    def model_post_init(self, __context):
        # Fallback to direct os.environ if Pydantic didn't populate them
        if not self.supabase_url:
            self.supabase_url = os.getenv("SUPABASE_URL", "")
        if not self.supabase_service_role_key:
            self.supabase_service_role_key = os.getenv("SUPABASE_SERVICE_ROLE_KEY", "")
        if not self.groq_api_key:
            self.groq_api_key = os.getenv("GROQ_API_KEY", "")

        self.supabase_url = _clean(self.supabase_url)
        self.supabase_service_role_key = _clean(self.supabase_service_role_key)
        self.groq_api_key = _clean(self.groq_api_key)
        self.groq_vision_model = _clean(self.groq_vision_model) or "qwen/qwen3.6-27b"


@lru_cache
def get_settings() -> NirmanSettings:
    return NirmanSettings()
