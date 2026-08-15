from datetime import date, datetime
from zoneinfo import ZoneInfo


BUSINESS_TIMEZONE = "Asia/Shanghai"


def current_business_date() -> date:
    """Resolve the business date once at an API or Agent boundary."""

    return datetime.now(ZoneInfo(BUSINESS_TIMEZONE)).date()
