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


class Comptabilite(unittest.TestCase):
    def test_decision_tardive_reportee_a_la_cloture_suivante(self):
        archive = {"decided_at_utc":"2026-12-05T14:20:12+00:00", "effective_valuation_date":"2026-12-04"}
        self.assertEqual(m.date_execution(archive), pd.Timestamp("2026-12-07"))

    def test_poids_derivent_et_ordre_execute_apres_cloture(self):
        dates = pd.to_datetime(["2026-12-04", "2026-12-07", "2026-12-08", "2026-12-09"])
        prix = pd.DataFrame({"A":[100, 200, 200, 200], "B":[100, 100, 200, 100]}, index=dates)
        decisions = [{"date": dates[0], "weights":{"A":0.5, m.FONDS_EURO:0.5}},
                     {"date": dates[1], "weights":{"B":0.5, m.FONDS_EURO:0.5}}]
        courbe, poids = m.courbe(prix, dates, 100, decisions)
        self.assertEqual(courbe.round(8).tolist(), [100, 150, 225, 150])
        self.assertAlmostEqual(poids["B"], 0.5)

    def test_cloture_vendredi_trop_ancienne(self):
        self.assertFalse(m.jour_de_revue(pd.Timestamp("2026-11-27"), utc(2026, 12, 5, 13)))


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
