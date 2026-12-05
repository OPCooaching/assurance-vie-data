"""Contrôles du moteur Claude. Lancer : python -m unittest discover -s strategies/claude/tests"""
import sys
import unittest
from datetime import datetime, timezone
from pathlib import Path

import pandas as pd

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
import moteur as m  # noqa: E402


def utc(annee, mois, jour, heure=0):
    return datetime(annee, mois, jour, heure, tzinfo=timezone.utc)


class Calendrier(unittest.TestCase):
    vendredi, jeudi = pd.Timestamp("2026-12-04"), pd.Timestamp("2026-12-03")

    def test_jamais_le_jour_meme(self):
        self.assertFalse(m.jour_de_revue(self.vendredi, utc(2026, 12, 4, 21)))

    def test_vendredi_clos(self):
        self.assertTrue(m.jour_de_revue(self.vendredi, utc(2026, 12, 5, 3)))
        self.assertTrue(m.jour_de_revue(self.vendredi, utc(2026, 12, 8, 3)))

    def test_jeudi_attend_le_samedi_midi(self):
        self.assertFalse(m.jour_de_revue(self.jeudi, utc(2026, 12, 5, 3)))
        self.assertTrue(m.jour_de_revue(self.jeudi, utc(2026, 12, 5, 12)))
        self.assertTrue(m.jour_de_revue(self.jeudi, utc(2026, 12, 6, 1)))

    def test_pas_de_rattrapage_en_semaine_ni_sur_donnee_ancienne(self):
        self.assertFalse(m.jour_de_revue(self.jeudi, utc(2026, 12, 4, 3)))
        self.assertFalse(m.jour_de_revue(pd.Timestamp("2026-11-26"), utc(2026, 12, 5, 13)))


class Ruptures(unittest.TestCase):
    def setUp(self):
        jours = pd.bdate_range("2026-10-21", periods=6)
        self.table = pd.DataFrame({"BANQUES": [350.0, 351.0, 354.4, 4.479, 4.455, 4.50],
                                   "MONDE": [100.0, 101.0, 100.0, 101.0, 102.0, 101.0]}, index=jours)
        self.ruptures = m.ruptures_de_cours(self.table)

    def test_fractionnement_detecte_et_mouvement_normal_ignore(self):
        self.assertEqual(self.ruptures, {"BANQUES": [pd.Timestamp("2026-10-26")]})

    def test_le_saut_n_est_pas_un_rendement(self):
        fixe = lambda *_: {"BANQUES": 0.10}
        serie, _ = m.courbe(self.table, list(self.table.index), fixe, [], None, 100.0,
                            ruptures=self.ruptures)
        attendu = 100 * (1 + .1 * (351 / 350 - 1)) * (1 + .1 * (354.4 / 351 - 1)) \
            * (1 + .1 * (4.455 / 4.479 - 1)) * (1 + .1 * (4.50 / 4.455 - 1))
        self.assertAlmostEqual(serie.iloc[-1], attendu, places=9)

    def test_support_rompu_cache_aux_regles(self):
        vus = {}
        def regle(table, date, univers, contexte):
            vus["univers"], vus["cours"] = univers, table.loc[date, "BANQUES"]
            return {}
        m.evaluer(regle, self.table, self.table.index[-1], ["BANQUES", "MONDE"], None, self.ruptures)
        self.assertEqual(vus["univers"], ["MONDE"])
        self.assertTrue(pd.isna(vus["cours"]))


class RegimeDollarEnergie(unittest.TestCase):
    def test_regime_retrouve_depuis_une_allocation(self):
        for nom, regime in m.REGIMES.items():
            cible = {**regime["composition"], m.FONDS_EURO: 50.0}
            self.assertEqual(m.regime_de(cible), nom)
        self.assertIsNone(m.regime_de({m.MONETAIRE: 50.0, m.FONDS_EURO: 50.0}))

    def test_sous_le_seuil_l_axe_garde_son_etat(self):
        serie = pd.Series([100.0] * 61 + [93.0])
        self.assertEqual(m._axe(93.0, serie, 60, 10.0, "energie_chere", "energie_chere", "energie_basse"),
                         "energie_chere")
        self.assertEqual(m._axe(88.0, pd.Series([100.0] * 61 + [88.0]), 60, 10.0, "energie_chere",
                                "energie_chere", "energie_basse"), "energie_basse")


class DecisionsArchivees(unittest.TestCase):
    def test_chaque_decision_totalise_cent(self):
        import json
        for fichier in m.DECISIONS.glob("*--claude-*.json"):
            cible = json.loads(fichier.read_text(encoding="utf-8"))["target_allocation_percent"]
            self.assertAlmostEqual(sum(cible.values()), 100.0, places=2, msg=fichier.name)


if __name__ == "__main__":
    unittest.main()
