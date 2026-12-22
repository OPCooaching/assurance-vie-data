"""Value the three equal-weight selections supplied by Bernard."""
from pathlib import Path
import json

import pandas as pd

from portfolio_accounting import simulate

SELECTION = Path("config/bernard_momentum.json")
PRICES = Path("data/prices/daily.csv")
SYMBOLS = Path("config/symbol_map.csv")
SUPPLEMENT = Path("config/bernard_momentum_nav.csv")


def supplemental_prices(nav):
    """Use published share-class NAVs and same-date rates for USD observations."""
    valid_currency = nav["quote_currency"].isin(["EUR", "USD"])
    usd = nav["quote_currency"].eq("USD")
    if (not valid_currency.all() or not nav["nav"].gt(0).all()
        or not nav.loc[usd, "usd_per_eur"].gt(0).all()
        or nav.duplicated(["asset_id", "date"]).any()):
        raise ValueError("Invalid supplemental NAV observations")
    return nav.assign(close_eur=nav["nav"] / nav["usd_per_eur"].where(usd, 1.0))[
        ["asset_id", "date", "close_eur"]
    ]


def project(selection, raw, symbols, dates, nav=None):
    signal = pd.Timestamp(selection["signal_date"])
    dates = pd.DatetimeIndex(dates).sort_values().unique()
    # The published base date is the observation date. No returns precede it.
    days = dates[dates > signal].union(pd.DatetimeIndex([signal]))
    categories = selection["categories"]
    if len(categories) != 3 or {item["category"] for item in categories} != {"ETF", "OPCVM", "Actions"}:
        raise ValueError("Bernard's selection must contain one list per category")

    raw = raw.loc[raw["close_eur"].gt(0)].copy()
    raw["date"] = pd.to_datetime(raw["date"])
    if nav is not None:
        nav = supplemental_prices(nav)
        nav["date"] = pd.to_datetime(nav["date"])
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
        if category == "OPCVM" and nav is not None:
            reported = nav.loc[nav["asset_id"].isin(ids) & nav["date"].le(days[-1])]
            quotes = pd.concat([quotes, reported], ignore_index=True).drop_duplicates(
                ["asset_id", "date"], keep="last"
            )
        px = quotes.pivot_table(index="date", columns="asset_id", values="close_eur", aggfunc="last")
        missing = [row["name"] for row in holdings if row["asset_id"] not in px]
        values = [None] * len(days)
        stale = []
        awaiting_nav = []
        if not missing:
            # Opening indicative marks are the latest known at the signal date;
            # otherwise wait for all six marks before starting the index.
            aligned = px.reindex(px.index.union(days)).sort_index().ffill().reindex(days)
            first = aligned.dropna(subset=ids).first_valid_index()
            if first is not None:
                weights = dict.fromkeys(ids, 1 / 6)
                curve, _ = simulate(px, days[days >= first], [{"date": first, "weights": weights}])
                first_new_nav = quotes.loc[quotes["date"] > first].groupby("asset_id")["date"].min()
                if category == "OPCVM":
                    awaiting_nav = [row["name"] for row in holdings if row["asset_id"] not in first_new_nav]
                    valuations_from = days[-1] + pd.Timedelta(days=1) if awaiting_nav else first_new_nav.max()
                    curve = curve.loc[(curve.index == first) | (curve.index >= valuations_from)]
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
            "awaiting_nav": awaiting_nav,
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
    nav = pd.read_csv(SUPPLEMENT) if SUPPLEMENT.exists() else None
    return project(selection, prices, symbols, dates, nav)
