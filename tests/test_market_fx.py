import sys
import unittest
from pathlib import Path
from unittest.mock import patch

import pandas as pd

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "scripts"))
import update_market_data as market


class EuroConversionTests(unittest.TestCase):
    def convert(self, asset_dates, fx_dates, rates):
        fx = pd.DataFrame({"Close": rates}, index=pd.DatetimeIndex(fx_dates))
        part = pd.DataFrame({"date": asset_dates, "close_native": [120.0] * len(asset_dates),
                             "quote_currency": ["USD"] * len(asset_dates)})
        with patch.object(market, "download_batch", return_value=fx):
            return market.normalise_to_eur([part], "7d")[0]

    def test_string_asset_dates_align_with_timestamp_fx(self):
        result = self.convert(["2026-10-22", "2026-10-23"],
                              ["2026-10-22", "2026-10-23"], [1.2, 1.25])
        self.assertEqual(result.close_eur.tolist(), [100.0, 96.0])
        self.assertEqual(result.close.tolist(), [100.0, 96.0])

    def test_short_refresh_requests_prior_fx_lookback(self):
        fx = pd.DataFrame({"Close": [1.2]}, index=pd.DatetimeIndex(["2026-10-22"]))
        part = pd.DataFrame({"date": ["2026-10-22"], "close_native": [120.0],
                             "quote_currency": ["USD"]})
        with patch.object(market, "download_batch", return_value=fx) as download:
            market.normalise_to_eur([part], "7d")
        self.assertEqual(download.call_args.args[1], "14d")

    def test_uses_previous_fx_without_future_rate(self):
        result = self.convert(["2026-10-23"], ["2026-10-22", "2026-10-26"], [1.2, 2.0])
        self.assertEqual(result.close_eur.iloc[0], 100.0)

    def test_missing_prior_fx_is_rejected(self):
        with self.assertRaisesRegex(RuntimeError, "Invalid EUR conversion"):
            self.convert(["2026-10-22"], ["2026-10-23"], [1.2])

    def test_stale_fx_is_rejected_even_when_nonempty(self):
        with self.assertRaisesRegex(RuntimeError, "Invalid EUR conversion"):
            self.convert(["2026-10-23"], ["2026-10-16"], [1.2])

    def test_nonpositive_fx_is_rejected(self):
        with self.assertRaisesRegex(RuntimeError, "Invalid EUR conversion"):
            self.convert(["2026-10-23"], ["2026-10-23"], [0.0])

    def test_eur_prices_are_unchanged(self):
        part = pd.DataFrame({"date": ["2026-10-23"], "close_native": [42.0], "quote_currency": ["EUR"]})
        with patch.object(market, "download_batch", side_effect=AssertionError("No FX needed")):
            self.assertEqual(market.normalise_to_eur([part], "7d")[0].close_eur.iloc[0], 42.0)


class PriceHistoryTests(unittest.TestCase):
    def series(self, prices, dates=("2026-10-23", "2026-10-26", "2026-10-27")):
        rows = [dict.fromkeys(market.PRICE_COLUMNS) for _ in dates]
        output = pd.DataFrame(rows)
        output["date"] = dates
        output["asset_id"] = "ETF"
        output["symbol"] = "BNKE.PA"
        output["quote_currency"] = "EUR"
        output["close_raw"] = output["close_native"] = output["close_eur"] = prices
        output["quality_status"] = "standard"
        return output

    def test_fractionnement_changes_basis_and_replaces_the_whole_history(self):
        old = self.series([350, 354.40, 4.479])
        revised = self.series([4.375, 4.43, 4.479])
        self.assertTrue(market.requires_history_replacement(old, revised))
        result = market.merge_price_history(old, [], [revised])
        self.assertEqual(result["close_eur"].tolist(), [4.375, 4.43, 4.479])

    def test_adjusted_close_is_compared_even_when_raw_close_is_same(self):
        old = self.series([100, 103, 105])
        new = old.copy()
        new["close_native"] *= 0.99
        self.assertTrue(market.requires_history_replacement(old, new))
        self.assertFalse(market.requires_history_replacement(old, old.copy()))

    def test_current_utc_day_is_excluded_from_daily_closes(self):
        days = pd.to_datetime(["2026-10-26", "2026-10-27"])
        downloaded = pd.DataFrame({"Close": [101, 80], "Volume": [100, 10]}, index=days)
        with patch.object(market, "utc_market_day", return_value="2026-10-27"):
            result = market.extract(downloaded, "BNKE.PA")
        self.assertEqual(result["date"].tolist(), ["2026-10-26"])

    def test_only_large_fund_moves_are_reported(self):
        from validate_market_data import abrupt_fund_moves

        fund = self.series([350, 354, 4.479])
        equity = fund.assign(asset_id="ACTION")
        flags = abrupt_fund_moves(pd.concat([fund, equity], ignore_index=True),
                                  pd.Series({"ETF": "ETF", "ACTION": "Actions"}))
        self.assertEqual(flags[["asset_id", "date"]].values.tolist(), [["ETF", "2026-10-27"]])

    def test_incomplete_replacement_fails_instead_of_truncating_data(self):
        old = self.series([350, 354, 4.479])
        replacement = self.series([4.48, 4.51], dates=("2026-12-03", "2026-12-04"))
        with self.assertRaisesRegex(RuntimeError, "Incomplete replacement"):
            market.merge_price_history(old, [], [replacement])
