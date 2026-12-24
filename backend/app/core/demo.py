from datetime import datetime, timezone
from app.core.config import settings


def now_utc():
    # Mongo returns naive UTC datetimes with millisecond precision.
    return datetime.now(timezone.utc).replace(tzinfo=None)


def demo_allowed(request):
    return (settings.demo_sms_enabled and request.url.hostname in {"127.0.0.1", "localhost"}
            and request.headers.get("origin") in settings.cors_origin_list)
