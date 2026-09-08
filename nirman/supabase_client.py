from functools import lru_cache
import logging

from supabase import Client, create_client
from nirman.config import get_settings

log = logging.getLogger("nirman.supabase")


@lru_cache
def get_supabase() -> Client:
    settings = get_settings()
    if not settings.supabase_url or not settings.supabase_service_role_key:
        error_msg = (
            "Missing SUPABASE_URL or SUPABASE_SERVICE_ROLE_KEY. "
            "Please configure them in your environment variables or .env file."
        )
        log.error(error_msg)
        raise RuntimeError(error_msg)
    return create_client(settings.supabase_url, settings.supabase_service_role_key)
