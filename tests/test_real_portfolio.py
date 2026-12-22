import sys
import unittest
from pathlib import Path

import pandas as pd

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / 'scripts'))
from compute_real_portfolio import project, comparisons, public_portfolio, add_account_changes


class RealPortfolioTests(unittest.TestCase):
    def setUp(self):
        self.snapshot = {'as_of_date':'2026-11-21', 'total_eur':1000., 'holdings':[
            {'asset_id':'euro','value_eur':700.},
            {'asset_id':'a','value_eur':200.,'reference_price':100.,'price_date':'2026-11-20'},
            {'asset_id':'b','value_eur':100.,'reference_price':50.,'price_date':'2026-11-19'}]}
        self.prices = pd.DataFrame([
            ('2026-11-20','a',100.),('2026-11-23','a',110.),('2026-11-24','a',100.),
            ('2026-11-24','b',55.)],columns=['date','asset_id','close_eur'])

    def test_observation_and_buy_hold_no_double_compounding(self):
        rows = project(self.snapshot,self.prices)
        self.assertEqual([r['value_eur'] for r in rows],[1000.,1020.,1010.])
        self.assertEqual([r['index'] for r in rows],[100.,102.,101.])
        self.assertEqual(rows[0]['status'],'observed')

    def test_weight_snapshot_matches_legacy_index_and_has_no_euro_value(self):
        holdings = [{key: value for key, value in h.items() if key != 'value_eur'}
                    | {'weight_pct': h['value_eur'] / 10.} for h in self.snapshot['holdings']]
        snapshot = {'as_of_date': self.snapshot['as_of_date'], 'holdings': holdings}
        rows = project(snapshot, self.prices)
        self.assertEqual([r['index'] for r in rows], [r['index'] for r in project(self.snapshot, self.prices)])
        self.assertTrue(all('value_eur' not in row for row in rows))
        for holding in holdings:
            holding['support_name'] = holding['asset_id']
        exposed = public_portfolio({'latest_snapshot': snapshot, 'segments': [{'valuations': rows}]})
        self.assertEqual([h['weight_pct'] for h in exposed['latest_snapshot']['holdings']], [70., 20., 10.])
        holdings[0]['weight_pct'] += 0.001
        with self.assertRaises(ValueError):
            project(snapshot, self.prices)

    def test_weight_snapshot_uses_dated_account_change_without_reset(self):
        rows = [{'index': 100.}, {'index': 99.89}]
        snapshot = {'as_of_date': '2026-12-10', 'account_change_pct_from_first': 1.17,
                    'account_change_reference_date': self.snapshot['as_of_date']}
        add_account_changes(rows, snapshot, self.snapshot)
        self.assertEqual([row['account_change_pct'] for row in rows], [1.17, 1.06])

    def test_future_price_never_used_to_fill_missing_past(self):
        rows = project(self.snapshot,self.prices)
        self.assertEqual(rows[1]['pending_supports'],[{'asset_id':'b','price_date':'2026-11-19'}])

    def test_rebased_provider_anchor_uses_same_price_basis_after_split(self):
        snapshot = {'as_of_date': '2026-11-21', 'total_eur': 200., 'holdings': [
            {'asset_id':'a', 'value_eur':200., 'reference_price':100., 'price_date':'2026-11-20'}]}
        prices = pd.DataFrame([
            {'asset_id':'a', 'date':'2026-11-20', 'close_eur':5.},
            {'asset_id':'a', 'date':'2026-11-23', 'close_eur':5.5}])
        self.assertEqual([row['value_eur'] for row in project(snapshot, prices)], [200., 220.])

    def test_bad_total_rejected(self):
        self.snapshot['total_eur']=999.
        with self.assertRaises(ValueError): project(self.snapshot,self.prices)

    def test_comparisons_use_pre_observation_anchor_not_future(self):
        rows=project(self.snapshot,self.prices)
        dates, curves=comparisons(self.snapshot,rows,[{'dates':['2026-11-20','2026-11-23'],
            'series':[{'label':'theory','values':[80.,88.]}]}])
        self.assertEqual(dates,['2026-11-21','2026-11-23','2026-11-24'])
        self.assertEqual(curves[1]['values'],[100.,110.,None])


if __name__ == '__main__': unittest.main()
