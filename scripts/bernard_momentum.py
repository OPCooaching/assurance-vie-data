"""Value the three equal-weight selections supplied by Bernard."""
from pathlib import Path
import json

import pandas as pd

from portfolio_accounting import simulate

SELECTION = Path("config/bernard_momentum.json")
PRICES = Path("data/prices/daily.csv")
SYMBOLS = Path("config/symbol_map.csv")


def project(selection, raw, symbols, dates):
    signal = pd.Timestamp(selection["signal_date"])
    dates = pd.DatetimeIndex(dates).sort_values().unique()
    # The published base date is the observation date. No returns precede it.
    days = dates[dates > signal].union(pd.DatetimeIndex([signal]))
    categories = selection["categories"]
    if len(categories) != 3 or {item["category"] for item in categories} != {"ETF", "OPCVM", "Actions"}:
        raise ValueError("Bernard's selection must contain one list per category")

    raw = raw.loc[raw["close_eur"].gt(0)].copy()
    raw["date"] = pd.to_datetime(raw["date"])
    price_types = symbols.set_index("asset_id")["notes"].to_dict()
    result = []
    for item in selection["categories"]:
        category = item["category"]
        holdings = item["holdings"]
        ids = [row["asset_id"] for row in holdings]
        if len(ids) != 6 or len(set(ids)) != 6 or any(row["score_pct"] <= 0 for row in holdings):
            raise ValueError(f"{category}: expected six distinct positive scores")

        # An exchange-traded proxy does not establish a fund share class's NAV.
        usable = [asset for asset in ids if category != "OPCVM" or price_types.get(asset) == "MUTUALFUND"]
        quotes = raw.loc[raw["asset_id"].isin(usable) & raw["date"].le(days[-1])]
        px = quotes.pivot_table(index="date", columns="asset_id", values="close_eur", aggfunc="last")
        missing = [row["name"] for row in holdings if row["asset_id"] not in px]
        values = [None] * len(days)
        stale = []
        if not missing:
            # Opening indicative marks are the latest known at the signal date;
            # otherwise wait for all six marks before starting the index.
            aligned = px.reindex(px.index.union(days)).sort_index().ffill().reindex(days)
            first = aligned.dropna(subset=ids).first_valid_index()
            if first is not None:
                weights = dict.fromkeys(ids, 1 / 6)
                curve, _ = simulate(px, days[days >= first], [{"date": first, "weights": weights}])
                values = [round(float(curve[day]), 6) if day in curve.index else None for day in days]
                last_quotes = quotes.groupby("asset_id")["date"].max()
                stale = [{"name": row["name"], "date": str(last_quotes[row["asset_id"]].date())}
                         for row in holdings if last_quotes[row["asset_id"]] < days[-1]]
        result.append({
            "label": f"Variante Momentum · {category}",
            "category": category,
            "holdings": holdings,
            "missing": missing,
            "stale": stale,
            "values": values,
        })
    return {
        "signal_date": str(signal.date()),
        "dates": [str(day.date()) for day in days],
        "series": result,
    }


def build_bernard_momentum(dates):
    if not SELECTION.exists():
        return {}
    selection = json.loads(SELECTION.read_text(encoding="utf-8"))
    symbols = pd.read_csv(SYMBOLS)
    prices = pd.read_csv(PRICES, usecols=["date", "asset_id", "close_eur"])
    return project(selection, prices, symbols, dates)
