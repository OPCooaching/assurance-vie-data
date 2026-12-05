from __future__ import annotations

"""Validate the context file structure and report freshness for each series."""

from pathlib import Path

import numpy as np
import pandas as pd
import yaml


CONFIG = Path("config/context_series.yml")
CONTEXT = Path("data/context/daily.csv")
# Some daily FRED series arrive with a multi-day publisher delay. Ten calendar
# days detects a prolonged outage without treating a documented publication lag
# as a fabricated missing value.
MAX_AGE_DAYS = {"daily": 10, "daily_business": 10, "daily_7d": 10, "weekly": 14}


def observations(today=None) -> list[dict]:
    if not CONFIG.exists() or not CONTEXT.exists():
        raise SystemExit("Context-data quality gate: configuration or data file is missing.")

    config = yaml.safe_load(CONFIG.read_text(encoding="utf-8")) or {}
    series = config.get("series") or []
    if not series:
        raise SystemExit("Context-data quality gate: no configured series.")

    frame = pd.read_csv(CONTEXT)
    if "date" not in frame.columns or frame.empty:
        raise SystemExit("Context-data quality gate: missing or empty date column.")
    frame["date"] = pd.to_datetime(frame["date"], errors="coerce")
    if frame["date"].isna().any() or frame["date"].duplicated().any():
        raise SystemExit("Context-data quality gate: invalid or duplicate dates.")

    if today is None:
        today = pd.Timestamp.now(tz="UTC").normalize().tz_localize(None)
    if (frame["date"] > today).any():
        raise SystemExit("Context-data quality gate: future observation dates.")

    report = []
    for item in series:
        identifier = item["id"]
        column = item["column"]
        frequency = item["frequency"]
        if frequency not in MAX_AGE_DAYS:
            raise SystemExit(f"Context-data quality gate: {identifier} has invalid frequency.")

        values = pd.to_numeric(frame.get(column, pd.Series(index=frame.index, dtype=float)), errors="coerce")
        valid = values[np.isfinite(values)]
        if identifier == "DEXUSEU":
            valid = valid[valid > 0]
        latest = valid.loc[frame.loc[valid.index, "date"].sort_values().index]
        allowed = MAX_AGE_DAYS[frequency]
        date = frame.loc[latest.index[-1], "date"] if not latest.empty else None
        age = int((today - date).days) if date is not None else None
        quality = "unavailable" if age is None else "stale" if age > allowed else "fresh"
        report.append({
            "id": identifier,
            "label": item["label"],
            "purpose": item["purpose"],
            "frequency": frequency,
            "source": item["source"],
            "source_url": item["url"],
            "last_observation_date": date.date().isoformat() if date is not None else None,
            "value": round(float(latest.iloc[-1]), 6) if not latest.empty else None,
            "age_days": age,
            "max_age_days": allowed,
            "quality": quality,
            "kind": "raw_external",
        })
    return report


def main() -> None:
    for item in observations():
        print(f"{item['id']}: {item['quality']} · {item['last_observation_date']} "
              f"({item['age_days']}d, maximum {item['max_age_days']}d)")


if __name__ == "__main__":
    main()
