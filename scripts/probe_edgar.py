"""Save raw SEC EDGAR API responses for one ticker, for manual inspection.

Usage: python scripts/probe_edgar.py [TICKER]   (default: AAPL)

Reads SEC_USER_AGENT from the environment or from .env in the project root and
never prints it. Responses go to data/edgar_samples/ (git-ignored).
"""

import json
import os
import sys
import time
import urllib.request
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
OUT = ROOT / "data" / "edgar_samples"
MIN_INTERVAL = 0.15  # seconds between requests: stays below the SEC limit of 10 per second
_last_request = 0.0


def load_user_agent() -> str:
    value = os.environ.get("SEC_USER_AGENT", "").strip()
    env_file = ROOT / ".env"
    if not value and env_file.exists():
        for line in env_file.read_text(encoding="utf-8").splitlines():
            key, _, raw = line.partition("=")
            if key.strip() == "SEC_USER_AGENT":
                value = raw.strip().strip("\"'")
    if "@" not in value or not value.isascii():
        sys.exit("Set SEC_USER_AGENT in .env as 'Name Surname email' (ASCII only).")
    return value


def get(url: str, user_agent: str) -> bytes:
    global _last_request
    wait = MIN_INTERVAL - (time.monotonic() - _last_request)
    if wait > 0:
        time.sleep(wait)
    request = urllib.request.Request(
        url, headers={"User-Agent": user_agent, "Accept-Encoding": "identity"}
    )
    with urllib.request.urlopen(request, timeout=60) as response:
        body: bytes = response.read()
    _last_request = time.monotonic()
    return body


def main() -> None:
    ticker = (sys.argv[1] if len(sys.argv) > 1 else "AAPL").upper()
    user_agent = load_user_agent()
    OUT.mkdir(parents=True, exist_ok=True)

    tickers_raw = get("https://www.sec.gov/files/company_tickers.json", user_agent)
    (OUT / "company_tickers.json").write_bytes(tickers_raw)
    entry = next(v for v in json.loads(tickers_raw).values() if v["ticker"] == ticker)
    cik = f"{int(entry['cik_str']):010d}"

    for name, url in (
        ("submissions", f"https://data.sec.gov/submissions/CIK{cik}.json"),
        ("companyfacts", f"https://data.sec.gov/api/xbrl/companyfacts/CIK{cik}.json"),
    ):
        body = get(url, user_agent)
        (OUT / f"{ticker.lower()}_{name}.json").write_bytes(body)
        print(f"{name}: {len(body)} bytes")
    print(f"saved to {OUT}")


if __name__ == "__main__":
    main()
