"""
Usage:
    python ibkr_tns.py --tickers=mod,thc,spy

Fetches the last hour of the most recent trading session (handles weekends & after hours).
Outputs two CSVs per ticker: {ticker}_tns.csv and {ticker}_volume.csv
"""

import argparse
import csv
import time
from datetime import datetime, timedelta, date
import pytz

from ib_insync import IB, Stock

PORT = 4002  # IB Gateway paper | 4001 live | 7497 TWS paper

MARKET_OPEN  = (9, 30)   # 9:30 ET
MARKET_CLOSE = (16, 0)   # 16:00 ET
ET = pytz.timezone("America/New_York")


def last_session_end() -> datetime:
    """Return 16:00 ET of the most recent completed trading day."""
    now_et = datetime.now(ET)
    d = now_et.date()

    # If before market open today, go back one day
    if now_et.hour < MARKET_OPEN[0] or (now_et.hour == MARKET_OPEN[0] and now_et.minute < MARKET_OPEN[1]):
        d -= timedelta(days=1)

    # Roll back over weekends
    while d.weekday() >= 5:  # 5=Sat, 6=Sun
        d -= timedelta(days=1)

    session_end = ET.localize(datetime(d.year, d.month, d.day, *MARKET_CLOSE))

    # If we're currently inside today's session, last hour = now
    now_naive = now_et.replace(tzinfo=None)
    session_end_naive = session_end.replace(tzinfo=None)
    if d == now_et.date() and now_naive < session_end_naive:
        return now_et

    return session_end


def fetch_ticker(ib: IB, ticker: str):
    contract = Stock(ticker.upper(), "SMART", "USD")
    ib.qualifyContracts(contract)

    end_dt   = last_session_end()
    start_dt = end_dt - timedelta(hours=1)

    end_str   = end_dt.astimezone(ET).strftime("%Y%m%d %H:%M:%S")
    start_str = start_dt.astimezone(ET).strftime("%Y%m%d %H:%M:%S")

    print(f"\n[{ticker.upper()}] Session window: {start_str} → {end_str} ET")

    # ── Times & Sales ───────────────────────────────────────────────────────
    tns_rows = []
    page_end = end_str

    while True:
        ticks = ib.reqHistoricalTicks(
            contract,
            startDateTime="",
            endDateTime=page_end,
            numberOfTicks=1000,
            whatToShow="TRADES",
            useRth=True,
        )
        if not ticks:
            break

        for t in ticks:
            ts = t.time if t.time.tzinfo else ET.localize(t.time)
            if ts < start_dt:
                continue
            tns_rows.append({
                "ticker": ticker.upper(),
                "time":   ts.astimezone(ET).strftime("%Y-%m-%d %H:%M:%S"),
                "price":  t.price,
                "size":   t.size,
            })

        earliest = ticks[0].time if ticks[0].time.tzinfo else ET.localize(ticks[0].time)
        if earliest <= start_dt:
            break

        page_end = earliest.astimezone(ET).strftime("%Y%m%d %H:%M:%S")
        time.sleep(15)

    tns_rows.sort(key=lambda r: r["time"])
    print(f"[{ticker.upper()}] Trades fetched: {len(tns_rows)}")

    # ── Minutely Volume ─────────────────────────────────────────────────────
    bars = ib.reqHistoricalData(
        contract,
        endDateTime=end_str,
        durationStr="3600 S",
        barSizeSetting="1 min",
        whatToShow="TRADES",
        useRTH=True,
    )

    vol_rows = [{
        "ticker": ticker.upper(),
        "time":   str(b.date),
        "open":   b.open,
        "high":   b.high,
        "low":    b.low,
        "close":  b.close,
        "volume": b.volume,
    } for b in bars]

    print(f"[{ticker.upper()}] Minute bars fetched: {len(vol_rows)}")
    return tns_rows, vol_rows


def write_csv(rows, path, fieldnames):
    with open(path, "w", newline="") as f:
        writer = csv.DictWriter(f, fieldnames=fieldnames)
        writer.writeheader()
        writer.writerows(rows)
    print(f"  → Saved {path}")


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("--tickers", required=True, help="Comma-separated tickers, e.g. mod,thc,spy")
    args = parser.parse_args()
    tickers = [t.strip() for t in args.tickers.split(",")]

    ib = IB()
    ib.connect("127.0.0.1", PORT, clientId=1)
    print(f"Connected | port {PORT}")

    try:
        for i, ticker in enumerate(tickers):
            if i > 0:
                time.sleep(15)  # pace between tickers
            tns_rows, vol_rows = fetch_ticker(ib, ticker)

            write_csv(tns_rows, f"{ticker.lower()}_tns.csv",
                      ["ticker", "time", "price", "size"])
            write_csv(vol_rows, f"{ticker.lower()}_volume.csv",
                      ["ticker", "time", "open", "high", "low", "close", "volume"])
    finally:
        ib.disconnect()
        print("\nDisconnected.")


if __name__ == "__main__":
    main()
