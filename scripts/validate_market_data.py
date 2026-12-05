from __future__ import annotations

"""Quality gate for shared market data before any strategy is recomputed."""

import json
from pathlib import Path

import numpy as np
import pandas as pd

from update_market_data import MAX_FX_AGE_DAYS, FX_AUDIT_COLUMNS, PRICE_STALE_DAYS


PRICES = Path("data/prices/daily.csv")
ANOMALIES = Path("data/quality/reversible_raw_ticks.csv")
UNIVERSE = Path("config/universe.csv")
FRESHNESS = Path("data/quality/price_freshness.json")
REQUIRED = {
    "date", "asset_id", "symbol", "close_raw", "close_native", "close_eur",
    "close", "volume", "provider", "quote_currency", "exchange",
    "quality_status",
}


def reversible_ticks(frame: pd.DataFrame, column: str, suspicious_only: bool = False) -> pd.DataFrame:
    rows = []
    for asset_id, group in frame.groupby("asset_id", sort=True):
        group = group.sort_values("date").copy()
        prev = group[column].shift(1)
        current = group[column]
        following = group[column].shift(-1)
        up = current / prev - 1.0
        down = following / current - 1.0
        round_trip = following / prev - 1.0
        mask = (up.abs() >= 0.12) & (down.abs() >= 0.10) & (round_trip.abs() <= 0.02)
        if suspicious_only:
            volume = pd.to_numeric(group["volume"], errors="coerce").fillna(0.0)
            mask &= (volume == 0) | (up.abs() >= 0.50) | (down.abs() >= 0.50)
        for _, row in group.loc[mask].iterrows():
            index = row.name
            rows.append({
                "asset_id": asset_id,
                "symbol": row["symbol"],
                "date": row["date"],
                "price_column": column,
                "one_day_return_pct": round(float(up.loc[index]) * 100, 6),
                "next_day_return_pct": round(float(down.loc[index]) * 100, 6),
                "two_day_return_pct": round(float(round_trip.loc[index]) * 100, 6),
            })
    return pd.DataFrame(rows)


def abrupt_fund_moves(prices, categories):
    """Flag non-reconciled unit changes for fund and ETF histories."""
    funds = categories[categories.str.upper().isin({"ETF", "OPCVM/FI"})].index
    subset = prices.loc[prices["asset_id"].isin(funds)].sort_values(["asset_id", "date"]).copy()
    returns = subset.groupby("asset_id")["close_native"].pct_change(fill_method=None)
    flags = returns.abs().ge(0.30)
    return subset.loc[flags, ["asset_id", "date"]].assign(return_pct=returns.loc[flags] * 100)


def write_price_freshness(prices, universe, today):
    latest = pd.to_datetime(prices["date"]).groupby(prices["asset_id"]).max()
    result = []
    for row in universe.itertuples():
        last = latest.get(row.asset_id)
        if last is None:
            result.append({"asset_id": row.asset_id, "status": "unavailable", "last_date": None, "age_days": None})
            continue
        age = (today - last).days
        result.append({"asset_id": row.asset_id, "status": "stale" if age > PRICE_STALE_DAYS else "available",
                       "last_date": last.date().isoformat(), "age_days": age})
    FRESHNESS.parent.mkdir(parents=True, exist_ok=True)
    FRESHNESS.write_text(json.dumps({"as_of_date": today.date().isoformat(), "supports": result}, indent=2) + "\n",
                         encoding="utf-8")
    print(f"Price coverage: {sum(item['status'] == 'stale' for item in result)} stale, "
          f"{sum(item['status'] == 'unavailable' for item in result)} without a market series.")


def main():
    if not PRICES.exists():
        raise SystemExit("Market-data quality gate: data/prices/daily.csv is missing.")

    prices = pd.read_csv(PRICES)
    missing = REQUIRED - set(prices.columns)
    if missing:
        raise SystemExit(f"Market-data quality gate: missing normalised fields: {sorted(missing)}")
    essential = REQUIRED - {"volume", "exchange"}
    if prices.empty or prices[list(essential)].isna().any().any():
        raise SystemExit("Market-data quality gate: incomplete normalised price rows.")
    if not prices["quote_currency"].astype(str).str.fullmatch(r"[A-Z]{3}").all():
        raise SystemExit("Market-data quality gate: invalid quote currency.")
    numbers = prices[["close_native", "close_eur", "close"]]
    if not (np.isfinite(numbers) & numbers.gt(0)).all().all():
        raise SystemExit("Market-data quality gate: non-positive price.")
    if not (prices["close"].round(10) == prices["close_eur"].round(10)).all():
        raise SystemExit("Market-data quality gate: compatibility close is not EUR-normalised.")

    dates = pd.to_datetime(prices["date"], errors="coerce")
    latest_date = dates.max().normalize()
    today = pd.Timestamp.now(tz="UTC").normalize().tz_localize(None)
    if dates.isna().any() or (dates >= today).any() or prices.duplicated(["asset_id", "date"]).any():
        raise SystemExit("Market-data quality gate: invalid dates, an open/current session or duplicate price dates.")
    if (today - latest_date).days > 7:
        raise SystemExit("Market-data quality gate: prices are more than seven days old.")

    eur = prices["quote_currency"].eq("EUR")
    if not np.allclose(prices.loc[eur, "close_native"], prices.loc[eur, "close_eur"], rtol=1e-10):
        raise SystemExit("Market-data quality gate: EUR quotes were converted.")
    if set(FX_AUDIT_COLUMNS).issubset(prices):
        foreign = prices.loc[~eur]
        audited = foreign.loc[foreign[FX_AUDIT_COLUMNS].notna().any(axis=1)]
        ages = (dates.loc[audited.index] - pd.to_datetime(audited["fx_rate_date"], errors="coerce")).dt.days
        rates = pd.to_numeric(audited["fx_units_per_eur"], errors="coerce")
        if not (ages.between(0, MAX_FX_AGE_DAYS) & np.isfinite(rates) & rates.gt(0)).all():
            raise SystemExit("Market-data quality gate: invalid FX observation date or rate.")
        if not np.allclose(audited["close_native"] / rates, audited["close_eur"], rtol=1e-10):
            raise SystemExit("Market-data quality gate: EUR conversion does not match the recorded FX rate.")
        for currency, group in audited.groupby("quote_currency"):
            print(f"FX {currency}: rate through {group['fx_rate_date'].max()}, "
                  f"{len(group)} checked conversions, maximum observed lag {ages.loc[group.index].max()}d.")

    raw = reversible_ticks(prices, "close_raw")
    clean = reversible_ticks(prices, "close_eur", suspicious_only=True)
    ANOMALIES.parent.mkdir(parents=True, exist_ok=True)
    raw.to_csv(ANOMALIES, index=False)

    if not clean.empty:
        # Keep the quality gate closed, but expose enough audit information in
        # the workflow log to correct the provider data without guessing.
        print("Suspect EUR-normalised reversible ticks:")
        print(clean.to_csv(index=False))
        raise SystemExit(
            f"Market-data quality gate: {len(clean)} suspect reversible tick(s) remain in EUR-normalised prices."
        )
    universe = pd.read_csv(UNIVERSE)
    jumps = abrupt_fund_moves(prices, universe.set_index("asset_id")["category"])
    if not jumps.empty:
        print(jumps.to_csv(index=False))
        raise SystemExit("Market-data quality gate: unresolved movement of at least 30% in a fund or ETF.")
    write_price_freshness(prices, universe, today)

    print(
        f"Market-data quality gate passed through {latest_date.date().isoformat()}: {len(prices)} rows, "
        f"{prices.asset_id.nunique()} assets; {len(raw)} raw reversals audited, "
        f"{sum(prices.quality_status.eq('reversible_tick_neutralised'))} suspect tick(s) neutralised."
    )


if __name__ == "__main__":
    main()
