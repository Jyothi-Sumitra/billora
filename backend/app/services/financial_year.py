import re
from datetime import date

_SHORT_FY_RE = re.compile(r"^(\d{2})-(\d{2})$")
_LONG_FY_RE = re.compile(r"^(\d{4})-(\d{2})$")


def date_to_fy_short(d: date) -> str:
    """Return Indian financial year in short 'YY-YY' format (April 1 to March 31)."""
    start_year = d.year if d.month >= 4 else d.year - 1
    return f"{start_year % 100:02d}-{(start_year + 1) % 100:02d}"


def short_to_long_fy(fy_short: str) -> str:
    s = normalize_fy(fy_short)
    y1, y2 = s.split("-")
    return f"20{y1}-{y2}"


def normalize_fy(fy: str) -> str:
    """Normalize '2026-27' or '26-27' into '26-27'."""
    val = fy.strip()
    m_short = _SHORT_FY_RE.match(val)
    if m_short:
        y1, y2 = int(m_short.group(1)), int(m_short.group(2))
        if (y1 + 1) % 100 != y2:
            raise ValueError(f"Invalid financial year: {fy}")
        return f"{y1:02d}-{y2:02d}"
    m_long = _LONG_FY_RE.match(val)
    if m_long:
        y1 = int(m_long.group(1))
        y2 = int(m_long.group(2))
        if (y1 + 1) % 100 != y2:
            raise ValueError(f"Invalid financial year: {fy}")
        return f"{y1 % 100:02d}-{y2:02d}"
    raise ValueError(f"Invalid financial year format: {fy}. Expected e.g. 26-27 or 2026-27")


def fy_date_range(fy: str) -> tuple[date, date]:
    """Return (April 1 start_date, March 31 end_date) for an Indian financial year."""
    short = normalize_fy(fy)
    start_yy = int(short.split("-")[0])
    start_year = 2000 + start_yy
    return date(start_year, 4, 1), date(start_year + 1, 3, 31)


def available_financial_years(extra_fys: list[str] | None = None, reference_date: date | None = None) -> list[dict]:
    ref = reference_date or date.today()
    current_short = date_to_fy_short(ref)
    cur_start_yy = int(current_short.split("-")[0])
    seen = {f"{(cur_start_yy - i) % 100:02d}-{(cur_start_yy - i + 1) % 100:02d}" for i in range(-1, 5)}
    for fy in extra_fys or []:
        if fy and fy != "ALL":
            try:
                seen.add(normalize_fy(fy))
            except ValueError:
                pass
    result = []
    for short in sorted(seen, reverse=True):
        start_d, end_d = fy_date_range(short)
        result.append(
            {
                "short": short,
                "label": short_to_long_fy(short),
                "start_date": start_d.isoformat(),
                "end_date": end_d.isoformat(),
                "is_current": short == current_short,
            }
        )
    return result
