import os
import re
from datetime import datetime, timezone
from pathlib import Path
from zoneinfo import ZoneInfo


class Refused(Exception):
    """Operator-safe diagnostic."""


def now():
    return datetime.now(timezone.utc)


def setting(name, default=""):
    return os.getenv("RECOVERY_" + name, default)


def number(name, default, low, high):
    value = setting(name, str(default))
    if not value.isdigit() or not low <= int(value) <= high:
        raise Refused(f"Check RECOVERY_{name} ({low}..{high})")
    return int(value)


def secret(name):
    try:
        value = Path("/run/secrets", name).read_text().strip()
        if value:
            return value
    except OSError:
        pass
    raise Refused(f"Check mounted {name} file and UID 65534 access")


class Settings:
    def __init__(self):
        self.build = setting("REVISION", "local")
        if not re.fullmatch(r"local|[a-f0-9]{40}", self.build):
            raise Refused("Invalid image revision")
        self.initial = setting("MODE", "observe")
        self.interval = number("SCAN_INTERVAL_SECONDS", 900, 10, 86400)
        self.hours = number("LOOKBACK_HOURS", 24, 1, 72)
        self.settle = number("SETTLE_MINUTES", 10, 1, 1440)
        self.limit = number("MAX_AUTO_RECORDS", 20, 1, 100)
        self.alert = number("ALERT_AFTER_MINUTES", 30, 1, 1440)
        self.zone = ZoneInfo(setting("DISPLAY_TIMEZONE", "Europe/Istanbul"))
        days = "MONDAY TUESDAY WEDNESDAY THURSDAY FRIDAY SATURDAY SUNDAY".split()
        self.day = days.index(setting("WEEKLY_DAY", "MONDAY"))
        clock = setting("WEEKLY_TIME", "09:00")
        if not re.fullmatch(r"(?:[01]\d|2[0-3]):[0-5]\d", clock):
            raise Refused("Check RECOVERY_WEEKLY_TIME (HH:MM)")
        self.clock = datetime.strptime(clock, "%H:%M").time()
        self.provider = setting("EMAIL_PROVIDER") or "000form"
        if self.provider not in ("000form", "000form-smtp", "smtp"):
            raise Refused("Set RECOVERY_EMAIL_PROVIDER to 000form, 000form-smtp or smtp")
        self.use_smtp = self.provider != "000form"
        self.host = setting("SMTP_HOST")
        self.port = number("SMTP_PORT", 587, 1, 65535) if self.use_smtp else None
        self.sender, self.to = setting("EMAIL_FROM"), setting("EMAIL_TO")
        self.user = setting("SMTP_USER", self.sender)

    def credentials(self):
        addresses = (self.to, self.sender) if self.use_smtp else (self.to,)
        for address in addresses:
            if len(address) > 254 or not re.fullmatch(
                r"[a-zA-Z0-9_+.-]+@[a-zA-Z0-9.-]+\.[A-Za-z]{2,}", address
            ):
                raise Refused("Check RECOVERY_EMAIL_TO and the sender if using SMTP")
        if not self.use_smtp:
            return None
        if not self.user or not re.fullmatch(r"[a-zA-Z0-9.-]+", self.host):
            raise Refused("Check RECOVERY_SMTP_HOST and RECOVERY_SMTP_USER")
        return secret("smtp_password")
