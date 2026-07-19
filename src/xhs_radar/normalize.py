from datetime import date, datetime
from hashlib import sha256
from urllib.parse import urlsplit, urlunsplit
from zoneinfo import ZoneInfo


SHANGHAI = ZoneInfo("Asia/Shanghai")


def normalize_url(url: str) -> str:
    """Return a canonical, credential-free HTTPS URL without query or fragment."""
    try:
        parts = urlsplit(url.strip())
        port = parts.port
    except ValueError as error:
        raise ValueError("Only absolute HTTPS URLs are accepted") from error
    if (
        parts.scheme != "https"
        or not parts.hostname
        or parts.username is not None
        or parts.password is not None
        or port not in (None, 443)
    ):
        raise ValueError("Only absolute HTTPS URLs are accepted")
    host = parts.hostname.lower()
    path = parts.path.rstrip("/") or "/"
    return urlunsplit(("https", host, path, "", ""))


def digest(value: str) -> str:
    return sha256(value.encode("utf-8")).hexdigest()


def shanghai_datetime(value: str) -> datetime:
    """Parse one timezone-aware ISO timestamp and convert it to Shanghai time."""
    if not isinstance(value, str) or not value:
        raise ValueError("observed_at must be a timezone-aware ISO timestamp")
    try:
        parsed = datetime.fromisoformat(value.replace("Z", "+00:00"))
    except ValueError as error:
        raise ValueError("observed_at must be a timezone-aware ISO timestamp") from error
    if parsed.tzinfo is None or parsed.utcoffset() is None:
        raise ValueError("observed_at must be a timezone-aware ISO timestamp")
    return parsed.astimezone(SHANGHAI)


def shanghai_day(value: str) -> date:
    """Return the Shanghai calendar date for a strict observation timestamp."""
    return shanghai_datetime(value).date()
