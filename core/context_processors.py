# core/context_processors.py
from datetime import date
from functools import lru_cache
from zoneinfo import ZoneInfo

from django.conf import settings
from django.utils import timezone


def _parse_address(address: str) -> tuple[str, str, str, str]:
    """Split 'Street, City, ST ZIP' into (street, city, region, postal)."""
    street, city, region, postal = address, "", "", ""
    if address:
        parts = [p.strip() for p in address.split(",")]
        if len(parts) >= 3:
            street = parts[0]
            city = parts[1]
            tail = parts[2].split()
            if len(tail) >= 2:
                region, postal = tail[0], tail[1]
    return street, city, region, postal


@lru_cache(maxsize=1)
def _branding_values():
    address = getattr(settings, "CONTACT_ADDRESS", "")
    street, city, region, postal = _parse_address(address)
    return {
        "COMPANY_NAME": getattr(settings, "COMPANY_NAME", "Provost Home Design"),
        "CONTACT_EMAIL": getattr(settings, "CONTACT_EMAIL", ""),
        "CONTACT_PHONE": getattr(settings, "CONTACT_PHONE", ""),
        "CONTACT_ADDRESS": address,
        "CONTACT_STREET": street,
        "CONTACT_CITY": city,
        "CONTACT_REGION": region,
        "CONTACT_POSTAL": postal,
        "CONTACT_COUNTRY": "US",
        "BRAND_LOGO_STATIC": getattr(settings, "BRAND_LOGO_STATIC", "images/phdlogo.svg"),
        "TAGLINE": getattr(settings, "TAGLINE", ""),
    }

def phd_holiday_notice_active():
    """Use Eastern business dates, independently of the request or email renderer."""
    today = timezone.localdate(timezone=ZoneInfo("America/New_York"))
    return date(2026, 12, 24) <= today < date(2027, 1, 4)


def branding(request):
    values = dict(_branding_values())
    host = request.get_host().partition(":")[0].lower()
    web_host = getattr(settings, "WEB_DESIGN_HOST", "web.provosthomedesign.com")
    # Calculate on each request, not in the cached branding values.
    values.update({
        "IS_WEB_DESIGN_SITE": host == web_host,
        "PHD_HOLIDAY_NOTICE": host != web_host and phd_holiday_notice_active(),
        "MAIN_SITE_URL": getattr(settings, "MAIN_SITE_URL", "https://www.provosthomedesign.com"),
        "WEB_DESIGN_URL": getattr(settings, "WEB_DESIGN_URL", "https://web.provosthomedesign.com"),
    })
    return values
