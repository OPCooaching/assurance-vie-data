"""Download ChatGPT's external context series without inventing observations.

This is deliberately separate from data/macro/, which is reserved for Claude's
series.  The output keeps every publisher observation on its release date.
Weekly data stay blank on other dates: strategies must decide explicitly how
and when a released value may be used.
"""
from __future__ import annotations

from datetime import date
from io import StringIO
from pathlib import Path

import numpy as np
import pandas as pd
import requests
import yaml

CONFIG = Path("config/context_series.yml")
OUT = Path("data/context/daily.csv")
SNAPSHOTS = Path("data/context/snapshots")
SNAPSHOT_RETENTION_DAYS = 14
WINDOW_YEARS = 5
FRED_CSV = "https://fred.stlouisfed.org/graph/fredgraph.csv"


def load_series() -> list[dict]:
    with CONFIG.open(encoding="utf-8") as handle:
        configured = yaml.safe_load(handle) or {}
    series = configured.get("series", [])
    if not series:
        raise ValueError("No external context series configured.")
    required = {"id", "column", "frequency", "source", "url"}
    for item in series:
        missing = required - item.keys()
        if missing:
            raise ValueError(f"Context series is incomplete: missing {sorted(missing)}")
        if item["frequency"] not in {"daily", "weekly"}:
            raise ValueError(f"Unsupported frequency for {item['id']}: {item['frequency']}")
    return series


def download(item: dict, start: pd.Timestamp) -> pd.Series:
    response = requests.get(
        FRED_CSV,
        params={"id": item["id"], "cosd": start.date().isoformat()},
        timeout=30,
    )
    response.raise_for_status()
    raw = pd.read_csv(StringIO(response.text))
    if "observation_date" not in raw.columns or item["id"] not in raw.columns:
        raise ValueError(f"Unexpected FRED response for {item['id']}.")
    result = raw.rename(columns={"observation_date": "date", item["id"]: item["column"]})
    result["date"] = pd.to_datetime(result["date"], errors="coerce")
    result[item["column"]] = pd.to_numeric(result[item["column"]], errors="coerce")
    if (result["date"].isna().any() or result["date"].duplicated().any()
            or (result["date"] > pd.Timestamp(date.today())).any()):
        raise ValueError(f"Invalid observation dates returned for {item['id']}.")
    result = result.loc[np.isfinite(result[item["column"]])]
    if item["id"] == "DEXUSEU":
        result = result.loc[result[item["column"]] > 0]
    result = result.loc[result["date"] >= start, ["date", item["column"]]]
    if result.empty:
        raise ValueError(f"No usable observations returned for {item['id']}.")
    return result.set_index("date")[item["column"]]


def main() -> None:
    series = load_series()
    start = pd.Timestamp(date.today()) - pd.DateOffset(years=WINDOW_YEARS)
    observations = []
    previous = (
        pd.read_csv(OUT, parse_dates=["date"]).set_index("date").loc[lambda data: data.index >= start]
        if OUT.exists() else pd.DataFrame()
    )
    for item in series:
        column = item["column"]
        stored = previous[column] if column in previous else pd.Series(dtype=float, name=column)
        try:
            print(f"Downloading {item['id']} ({item['frequency']}).")
            fresh = download(item, start)
        except (requests.RequestException, ValueError) as error:
            print(f"::warning::{item['id']}: {error}. Keeping previously published observations.")
            observations.append(stored.dropna())
            continue
        observations.append(fresh.combine_first(stored).rename(column))

    # Outer join preserves every date genuinely published by at least one source.
    # No calendar is created and no weekly observation is carried into weekdays.
    output = pd.concat(observations, axis=1, join="outer").sort_index()
    if output.empty:
        raise SystemExit("No published context observations available.")
    output.index.name = "date"
    output = output.reset_index()
    output["date"] = output["date"].dt.date.astype(str)
    OUT.parent.mkdir(parents=True, exist_ok=True)
    SNAPSHOTS.mkdir(parents=True, exist_ok=True)
    output.to_csv(OUT, index=False, float_format="%.10g")

    # The current file is overwritten on each daily refresh.  Keep the last
    # fourteen dated copies so the weekly review can be checked afterwards.
    today = date.today()
    snapshot = SNAPSHOTS / f"{today.isoformat()}.csv"
    output.to_csv(snapshot, index=False, float_format="%.10g")
    for old_snapshot in SNAPSHOTS.glob("*.csv"):
        try:
            snapshot_date = date.fromisoformat(old_snapshot.stem)
        except ValueError:
            continue
        if (today - snapshot_date).days > SNAPSHOT_RETENTION_DAYS:
            old_snapshot.unlink()

    print(f"Saved {len(output)} published dates and {len(series)} context series.")


if __name__ == "__main__":
    main()
