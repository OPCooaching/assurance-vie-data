import json
from pathlib import Path
import sys
import unittest

import pandas as pd

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "scripts"))
from bernard_momentum import project, SELECTION


class BernardMomentumTests(unittest.TestCase):
    def setUp(self):
        self.selection = json.loads(SELECTION.read_text(encoding="utf-8"))
        self.ids = [row["asset_id"] for group in self.selection["categories"] for row in group["holdings"]]
        self.symbols = pd.DataFrame({"asset_id": self.ids, "notes": "MUTUALFUND"})
        self.days = ["2026-12-21", "2026-12-23", "2026-12-24"]
        self.prices = pd.DataFrame(
            [(asset, date, close) for index, asset in enumerate(self.ids)
             for date, close in zip(self.days, [100, 160 if index == 0 else 100, 100])],
            columns=["asset_id", "date", "close_eur"],
        )

    def test_exact_picks_and_equal_weights_from_signal(self):
        result = project(self.selection, self.prices, self.symbols, self.days)
        self.assertEqual(result["dates"], ["2026-12-22", "2026-12-23", "2026-12-24"])
        for group, source in zip(result["series"], self.selection["categories"]):
            self.assertEqual(group["holdings"], source["holdings"])
        self.assertEqual(result["series"][0]["values"], [100.0, 110.0, 100.0])

    def test_unverified_fund_quote_never_replaces_nav(self):
        self.symbols.loc[self.symbols["asset_id"].eq(self.ids[6]), "notes"] = "ETF"
        result = project(self.selection, self.prices, self.symbols, self.days)
        funds = result["series"][1]
        self.assertEqual(funds["missing"], [self.selection["categories"][1]["holdings"][0]["name"]])
        self.assertEqual(funds["values"], [None, None, None])
        self.assertEqual(len(funds["holdings"]), 6)

    def test_supplemental_nav_seeds_the_base_without_inventing_later_returns(self):
        self.symbols.loc[self.symbols["asset_id"].eq(self.ids[6]), "notes"] = "ETF"
        nav = pd.DataFrame(
            [(self.ids[6], "2026-12-21", 110., "USD", 1.10)],
            columns=["asset_id", "date", "nav", "quote_currency", "usd_per_eur"],
        )
        result = project(self.selection, self.prices, self.symbols, self.days, nav)
        funds = result["series"][1]
        self.assertEqual(funds["missing"], [])
        self.assertEqual(funds["awaiting_nav"], [self.selection["categories"][1]["holdings"][0]["name"]])
        self.assertEqual(funds["values"], [100.0, None, None])
