"""Bank of England official Bank Rate (IUDBEDR), via documented CSV download."""
import csv
import io
from datetime import datetime, timedelta, timezone
from math import isfinite

import httpx

BOE_SERIES = "IUDBEDR"
BOE_CSV_URL = "https://www.bankofengland.co.uk/boeapps/database/_iadb-fromshowcolumns.asp"
BOE_SOURCE_URL = "https://www.bankofengland.co.uk/boeapps/database/FromShowColumns.asp?CategId=6&FromCategoryList=Yes&HighlightCatValueDisplay=Official+Bank+Rate&NewMeaningId=RBASER&Travel=NIxAZxI1x"


def parse_boe_csv(text: str, start: str, end: str) -> list[dict]:
    reader = csv.reader(io.StringIO(text.lstrip("\ufeff")))
    columns = None
    observations = {}
    for row in reader:
        if not row or not any(cell.strip() for cell in row):
            continue
        if columns is None:
            header = [cell.strip().upper() for cell in row]
            if "DATE" in header and BOE_SERIES in header:
                columns = (header.index("DATE"), header.index(BOE_SERIES))
            continue
        date_idx, value_idx = columns
        if len(row) <= max(columns):
            raise ValueError("Malformed Bank of England CSV row")
        raw_date, raw_value = row[date_idx].strip(), row[value_idx].strip()
        if raw_value.lower() in ("", "..", ".", "n/a"):
            continue
        day = None
        for fmt in ("%Y-%m-%d", "%d %b %Y", "%d %b %y", "%d/%b/%Y", "%d/%m/%Y", "%d-%b-%Y"):
            try:
                day = datetime.strptime(raw_date, fmt).date().isoformat()
                break
            except ValueError:
                continue
        if day is None or not start <= day <= end:
            raise ValueError("Invalid Bank of England observation date")
        value = float(raw_value)
        if not isfinite(value):
            raise ValueError("Invalid Bank of England observation value")
        if day in observations and observations[day] != value:
            raise ValueError("Conflicting Bank of England observation")
        observations[day] = value
    if columns is None or not observations:
        raise ValueError("No official Bank Rate observations")
    return [{"date": day, "value": observations[day]} for day in sorted(observations)]


async def fetch_bank_rate(days_back: int = 180) -> list[dict]:
    today = datetime.now(timezone.utc).date()
    start = today - timedelta(days=days_back)
    params = {
        "csv.x": "yes",
        "Datefrom": start.strftime("%d/%b/%Y"),
        "Dateto": today.strftime("%d/%b/%Y"),
        "SeriesCodes": BOE_SERIES,
        "CSVF": "TN",
        "UsingCodes": "Y",
        "VPD": "Y",
        "VFD": "N",
    }
    async with httpx.AsyncClient(timeout=25.0, follow_redirects=True, headers={"User-Agent": "MacroIntelligenceAI/1.0", "Accept": "text/csv,*/*"}) as client:
        try:
            response = await client.get(BOE_CSV_URL, params=params)
        except httpx.HTTPError:
            raise RuntimeError("Bank of England transport unavailable") from None
        if response.is_error:
            raise RuntimeError(f"Bank of England returned HTTP {response.status_code}")
        if len(response.content) > 1024 * 1024:
            raise ValueError("Unexpected Bank of England response size")
        rows = parse_boe_csv(response.text, start.isoformat(), today.isoformat())
    if (today - datetime.fromisoformat(rows[-1]["date"]).date()).days > 7:
        raise ValueError("Stale Bank of England observations")
    return rows
