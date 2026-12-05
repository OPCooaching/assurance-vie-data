"""Calcul quotidien des stratégies Claude, sur prix réels uniquement.

Ce moteur remplace scripts/compute_claude_strategies.py et vit dans l'espace
Claude, pour qu'une règle nouvelle n'exige plus de modifier un fichier commun.
Il produit exactement les mêmes fichiers, aux mêmes formats.

Garanties tenues ici, et vérifiées avant toute écriture :

  - une valeur déjà publiée n'est jamais recalculée ni modifiée ;
  - aucune date n'est inventée : seules les dates de valorisation réellement
    présentes dans data/benchmarks/bernard_origin.csv sont utilisées ;
  - le trou de suivi du 18 au 30 septembre 2026 reste un trou ;
  - une stratégie nouvelle démarre à 100 le jour de son premier calcul, et
    laisse vides les dates antérieures à son existence ;
  - les décisions réellement prises s’appliquent après la clôture du premier
    jour ouvré admissible, à l’aide du moteur comptable commun.

Sorties :
  data/claude/performance.csv        une colonne par stratégie, base 100
  data/claude/latest_allocations.csv composition de la dernière revue
  history/claude/decisions/          une décision par fichier, les jours de revue
"""

from __future__ import annotations

import json
import sys
from datetime import datetime, timezone
from pathlib import Path

import pandas as pd
import yaml

RACINE = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(RACINE / "scripts"))
from portfolio_accounting import next_business_day, simulate

# Point publié de reprise de la comptabilité en quantités.
ANCRE_COMPTABLE = pd.Timestamp("2026-12-04")
SEUIL_COURS_ANCIEN = 10

UNIVERS = RACINE / "config" / "universe.csv"
SYMBOLES = RACINE / "config" / "symbol_map.csv"
PRIX = RACINE / "data" / "prices" / "daily.csv"
REFERENCE = RACINE / "data" / "benchmarks" / "bernard_origin.csv"
CONTEXTE = RACINE / "data" / "context" / "daily.csv"
ESPACE = RACINE / "strategies" / "claude"
SORTIE = RACINE / "data" / "claude" / "performance.csv"
ALLOCATIONS = RACINE / "data" / "claude" / "latest_allocations.csv"
DECISIONS = RACINE / "history" / "claude" / "decisions"

PART_MARCHE = 0.50
SOCLE, SOCLE_MIN_VOL, MONETAIRE = "IE00BKBF6H24", "IE00BL25JN58", "LU0290358497"
FONDS_EURO = "ALTAPROFITS:FONDS-EN-EURO-NETISSIMA"
THEMES = ["IE000I8KRLL9", "LU1829219390", "IE00BMG6Z448"]
PLACES_ZONE_EURO = {"PAR", "GER", "AMS", "MIL", "BRU", "FRA", "MUN", "LIS",
                    "VIE", "STU", "HAM", "BER", "DUS", "MCE", "HEL", "LUX"}
PROFONDEUR_MINIMALE = 1250
SEANCES_PAR_AN = 252


# --------------------------------------------------------------------------
# Lecture des données communes, en lecture seule
# --------------------------------------------------------------------------

def charger_prix():
    lignes = pd.read_csv(PRIX)
    if "close_eur" not in lignes.columns:
        raise ValueError("Le moteur Claude exige des prix normalisés en euros.")
    lignes["date"] = pd.to_datetime(lignes["date"])
    table = lignes.pivot_table(index="date", columns="asset_id", values="close_eur", aggfunc="last")
    return table.sort_index().ffill(), lignes


def charger_contexte() -> pd.DataFrame:
    if not CONTEXTE.exists():
        return pd.DataFrame()
    contexte = pd.read_csv(CONTEXTE, parse_dates=["date"])
    return contexte.set_index("date").sort_index()


def univers_euro(lignes, table) -> list[str]:
    symboles = pd.read_csv(SYMBOLES)
    univers = pd.read_csv(UNIVERS)
    fusion = symboles.merge(univers[["asset_id", "category"]], on="asset_id", how="left")
    autorises = fusion[
        (fusion["status"] == "resolved")
        & fusion["exchange"].isin(PLACES_ZONE_EURO)
        & fusion["category"].fillna("").str.upper().isin({"ETF", "OPCVM/FI"})
    ]["asset_id"]
    profondeur = lignes[lignes["asset_id"].isin(set(autorises))].groupby("asset_id")["date"].count()
    return sorted(
        a for a in profondeur[profondeur >= PROFONDEUR_MINIMALE].index
        if a in table.columns and a != MONETAIRE
    )


def passe(table, date):
    return table.loc[:date]


def au_dessus_moyenne(table, actif, date, jours) -> bool:
    valeurs = passe(table, date)[actif].dropna()
    return len(valeurs) >= jours and float(valeurs.iloc[-1]) >= float(valeurs.iloc[-jours:].mean())


def volatilite_annuelle(table, actif, date, jours):
    valeurs = passe(table, date)[actif].dropna()
    if len(valeurs) < jours + 1:
        return None
    return float(valeurs.iloc[-jours - 1:].pct_change().dropna().std() * SEANCES_PAR_AN ** 0.5)


def derniere_valeur_publiee(contexte, colonne, date, latence_max_jours):
    """Dernière valeur réellement publiée à cette date, si elle n'est pas périmée."""
    if contexte.empty or colonne not in contexte.columns:
        return None, None
    serie = contexte.loc[:date, colonne].dropna()
    if serie.empty:
        return None, None
    publiee = serie.index[-1]
    if (date - publiee).days > latence_max_jours:
        return None, publiee
    return float(serie.iloc[-1]), publiee


# --------------------------------------------------------------------------
# Les cinq témoins, logique inchangée depuis le 9 septembre 2026
# --------------------------------------------------------------------------

def poids_socle(table, date, part_marche, jours_tendance):
    socle = part_marche * 0.60
    theme = min((part_marche * 0.40) / len(THEMES), part_marche * 0.16)
    cibles = [(SOCLE, socle * 0.70), (SOCLE_MIN_VOL, socle * 0.30)] + [(a, theme) for a in THEMES]
    poids, reserve = {}, 0.0
    for actif, poids_cible in cibles:
        if au_dessus_moyenne(table, actif, date, jours_tendance):
            poids[actif] = poids_cible
        else:
            reserve += poids_cible
    if reserve:
        poids[MONETAIRE] = poids.get(MONETAIRE, 0.0) + reserve
    return poids


def completer(poids: dict) -> dict:
    """Le solde non investi rejoint le support monétaire."""
    reste = PART_MARCHE - sum(poids.values())
    if reste > 1e-9:
        poids[MONETAIRE] = poids.get(MONETAIRE, 0.0) + reste
    return {a: w for a, w in poids.items() if w > 0}


def claude_socle_satellites(table, date, univers, contexte):
    return poids_socle(table, date, PART_MARCHE, 200)


def claude_risque_cible(table, date, univers, contexte):
    vol = volatilite_annuelle(table, SOCLE, date, 40)
    cible = 0.20 if not vol or vol <= 0 else max(0.20, min(0.60, 0.10 / vol))
    return completer(poids_socle(table, date, cible, 200))


def claude_double_filtre(table, date, univers, contexte):
    tendance = au_dessus_moyenne(table, SOCLE, date, 100)
    ampleur = sum(au_dessus_moyenne(table, a, date, 100) for a in THEMES) / len(THEMES) >= 0.50
    cible = PART_MARCHE if tendance and ampleur else PART_MARCHE * 0.50 if tendance or ampleur else 0.0
    if not cible:
        return {MONETAIRE: PART_MARCHE}
    return completer(poids_socle(table, date, cible, 100))


def classement_momentum(table, date, univers, garde: bool) -> list[str]:
    if garde and not au_dessus_moyenne(table, SOCLE, date, 200):
        return []
    histoire = passe(table, date)[univers]
    if len(histoire) <= 252:
        return []
    dernier = histoire.iloc[-1]
    scores = {}
    for actif in univers:
        anterieurs = [histoire[actif].iloc[-127], histoire[actif].iloc[-253]]
        if pd.notna(dernier[actif]) and all(pd.notna(x) and x > 0 for x in anterieurs):
            scores[actif] = sum(float(dernier[actif]) / float(x) - 1 for x in anterieurs) / 2
    return [a for a, s in sorted(scores.items(), key=lambda kv: -kv[1]) if s > 0][:6]


def claude_momentum_multi(table, date, univers, contexte):
    retenus = classement_momentum(table, date, univers, False)
    return completer({a: PART_MARCHE / 6 for a in retenus})


def claude_momentum_prudent(table, date, univers, contexte):
    retenus = classement_momentum(table, date, univers, True)
    poids = {}
    if retenus:
        inverses = {a: 1 / max(volatilite_annuelle(table, a, date, 60) or 0.02, 0.02) for a in retenus}
        montant, total = PART_MARCHE * len(retenus) / 6, sum(inverses.values())
        poids = {a: montant * v / total for a, v in inverses.items()}
    return completer(poids)


# --------------------------------------------------------------------------
# Claude F — structure du marché
# --------------------------------------------------------------------------

def claude_dispersion(table, date, univers, contexte):
    fenetre = 60
    histoire = passe(table, date)[univers].tail(fenetre + 1)
    rendements = histoire.pct_change().dropna(how="all").dropna(axis=1, how="any")
    if rendements.shape[1] < 10 or len(rendements) < fenetre:
        return {MONETAIRE: PART_MARCHE}

    matrice = rendements.corr()
    n = len(matrice)
    correlation_moyenne = (matrice.values.sum() - n) / (n * (n - 1))
    dispersion = float(rendements.std(axis=1).mean()) * 100

    if correlation_moyenne >= 0.55:
        lignes, part = 3, PART_MARCHE * 0.50
    elif correlation_moyenne <= 0.35 and dispersion >= 0.55:
        lignes, part = 10, PART_MARCHE
    else:
        lignes, part = 6, PART_MARCHE

    # Les supports retenus sont les moins liés aux autres, pas les plus hauts.
    liens = ((matrice.sum() - 1) / (n - 1)).sort_values()
    retenus = list(liens.index[:lignes])
    return completer({a: part / lignes for a in retenus})


# --------------------------------------------------------------------------
# Claude G — retour à la moyenne
# --------------------------------------------------------------------------

def claude_contrarien(table, date, univers, contexte):
    histoire = passe(table, date)[univers]
    if len(histoire) <= 253:
        return {MONETAIRE: PART_MARCHE}
    dernier = histoire.iloc[-1]
    candidats = {}
    for actif in univers:
        longue, courte = histoire[actif].iloc[-253], histoire[actif].iloc[-21]
        if not (pd.notna(dernier[actif]) and pd.notna(longue) and pd.notna(courte)):
            continue
        if longue <= 0 or courte <= 0:
            continue
        tendance = float(dernier[actif]) / float(longue) - 1
        recul = float(dernier[actif]) / float(courte) - 1
        if tendance > 0 and -0.20 <= recul <= -0.01:
            candidats[actif] = recul
    retenus = [a for a, _ in sorted(candidats.items(), key=lambda kv: kv[1])][:5]
    return completer({a: PART_MARCHE / 5 for a in retenus})


# --------------------------------------------------------------------------
# Claude H — dollar et énergie
# --------------------------------------------------------------------------

REGIMES = yaml.safe_load((ESPACE / "dollar-energie" / "strategy.yml").read_text(encoding="utf-8"))
REGIMES = REGIMES["parameters"]["v0.1"]["regimes"]
_axes = {"dollar": None, "energie": None}


def _axe(valeur, serie, fenetre, seuil, etat, positif, negatif):
    """Un axe ne bascule qu'au-delà de son seuil ; sinon il garde son état.

    À la première décision, faute d'état précédent, le signe de la variation
    suffit : sans cela aucun régime ne s'établirait jamais.
    """
    if valeur is None or len(serie) <= fenetre:
        return etat
    variation = (valeur / float(serie.iloc[-fenetre - 1]) - 1) * 100
    if abs(variation) >= seuil or etat is None:
        return positif if variation > 0 else negatif
    return etat


def claude_dollar_energie(table, date, univers, contexte):
    fenetre, latence = 60, 10
    if contexte.empty:
        return {MONETAIRE: PART_MARCHE}
    dollar, _ = derniere_valeur_publiee(contexte, "broad_us_dollar", date, latence)
    brent, _ = derniere_valeur_publiee(contexte, "brent_europe_usd", date, latence)

    _axes["dollar"] = _axe(dollar, contexte.loc[:date, "broad_us_dollar"].dropna(),
                           fenetre, 2.0, _axes["dollar"], "dollar_fort", "dollar_faible")
    _axes["energie"] = _axe(brent, contexte.loc[:date, "brent_europe_usd"].dropna(),
                            fenetre, 10.0, _axes["energie"], "energie_chere", "energie_basse")

    if not _axes["dollar"] or not _axes["energie"]:
        # Données trop anciennes et aucun régime encore établi : rien n'est investi.
        return {MONETAIRE: PART_MARCHE}

    composition = REGIMES[f'{_axes["dollar"]}_{_axes["energie"]}']["composition"]
    cotes = passe(table, date).iloc[-1]
    return completer({a: w / 100 for a, w in composition.items()
                      if a in table.columns and pd.notna(cotes[a])})


def regime_de(cible: dict):
    """Régime auquel correspond une allocation enregistrée, s'il y en a un."""
    hors = {FONDS_EURO, MONETAIRE}
    tenue = {a: round(float(w), 2) for a, w in (cible or {}).items() if a not in hors and float(w) > 0}
    for nom, regime in REGIMES.items():
        if {a: round(float(w), 2) for a, w in regime["composition"].items()} == tenue:
            return nom
    return None


def restaurer_axes() -> None:
    """Reprend les axes de la dernière décision, y compris si une poche est au monétaire."""
    decision = derniere_decision("claude_dollar_energie")
    nom = decision.get("regime") or regime_de(decision.get("target_allocation_percent"))
    _axes.update(dollar=None, energie=None)
    if nom in REGIMES:
        dollar, energie = nom.split("_energie_")
        _axes.update(dollar=dollar, energie=f"energie_{energie}")


# --------------------------------------------------------------------------

STRATEGIES = {
    "claude_socle_satellites": claude_socle_satellites,
    "claude_risque_cible": claude_risque_cible,
    "claude_double_filtre": claude_double_filtre,
    "claude_momentum_multi": claude_momentum_multi,
    "claude_momentum_prudent": claude_momentum_prudent,
    "claude_dispersion": claude_dispersion,
    "claude_contrarien": claude_contrarien,
    "claude_dollar_energie": claude_dollar_energie,
}
def versions_actives() -> dict[str, str]:
    """Version active de chaque stratégie, lue dans son fichier de règles."""
    correspondance = {}
    for chemin in sorted(ESPACE.glob("*/strategy.yml")):
        regle = yaml.safe_load(chemin.read_text(encoding="utf-8"))
        correspondance[regle["id"].replace("-", "_")] = regle["active_version"]
    return correspondance


VERSIONS = versions_actives()



def noms_lisibles() -> dict[str, str]:
    """Nom complet de chaque support, pour que les mouvements soient lisibles."""
    acronymes = {"Ishares": "iShares", "Msci": "MSCI", "Ucits": "UCITS", "Etf": "ETF",
                 "Eur": "EUR", "Em": "EM", "Ii": "II", "Esg": "ESG", "Sri": "SRI",
                 "Us": "US", "Usa": "USA", "Dax": "DAX", "Cac": "CAC", "Bnp": "BNP",
                 "Jpm": "JPM", "Pab": "PAB", "Stoxx": "STOXX", "Acc": "capitalisant",
                 "Dist": "distribuant", "Ex-China": "ex-Chine"}
    noms = {}
    if UNIVERS.exists():
        for ligne in pd.read_csv(UNIVERS).itertuples():
            mots = [acronymes.get(m, m) for m in str(ligne.support_name).title().split()]
            noms[str(ligne.asset_id)] = " ".join(mots).replace("(De)", "(Allemagne)")
    noms[FONDS_EURO] = "Fonds en euros du contrat"
    return noms


def derniere_decision(identifiant: str) -> dict:
    """Décision précédente d'une stratégie, pour mesurer ce qui a changé."""
    if not DECISIONS.exists():
        return {}
    fichiers = sorted(DECISIONS.glob(f"*--{identifiant.replace('_', '-')}.json"))
    if not fichiers:
        return {}
    try:
        return json.loads(fichiers[-1].read_text(encoding="utf-8"))
    except (OSError, json.JSONDecodeError):
        return {}


def mouvements(avant: dict, apres: dict, noms: dict) -> tuple[dict, str]:
    """Ce qui entre, sort, est renforcé ou allégé entre deux allocations.

    Le fonds en euros est la poche non exposée : il n'est pas un choix de
    sélection et reste hors du récit des mouvements.
    """
    marche = lambda d: {a: w for a, w in d.items() if a != FONDS_EURO}
    a, b = marche(avant), marche(apres)
    entrees = sorted(set(b) - set(a))
    sorties = sorted(set(a) - set(b))
    communs = sorted(set(a) & set(b))
    renforces = [x for x in communs if b[x] - a[x] > 0.05]
    alleges = [x for x in communs if a[x] - b[x] > 0.05]
    inchanges = [x for x in communs if abs(b[x] - a[x]) <= 0.05]

    detail = {
        "entrees": [{"asset_id": x, "nom": noms.get(x, x), "poids_pct": b[x]} for x in entrees],
        "sorties": [{"asset_id": x, "nom": noms.get(x, x), "poids_pct_precedent": a[x]} for x in sorties],
        "renforces": [{"asset_id": x, "nom": noms.get(x, x), "de_pct": a[x], "a_pct": b[x]} for x in renforces],
        "alleges": [{"asset_id": x, "nom": noms.get(x, x), "de_pct": a[x], "a_pct": b[x]} for x in alleges],
        "inchanges": [{"asset_id": x, "nom": noms.get(x, x), "poids_pct": b[x]} for x in inchanges],
        "part_exposee_pct": round(sum(b.values()), 2),
        "part_exposee_precedente_pct": round(sum(a.values()), 2),
    }

    fr = lambda v: f"{v:.2f}".replace(".", ",") + " %"
    if not avant:
        if b:
            phrases = ["Première allocation : " + ", ".join(
                f"{noms.get(x, x)} à {fr(b[x])}" for x in sorted(b, key=lambda x: -b[x])) + ".",
                f"Part exposée aux marchés : {fr(detail['part_exposee_pct'])}."]
        else:
            phrases = ["Première allocation : aucun support exposé, "
                       "la totalité reste sur le fonds en euros."]
    else:
        phrases = []
        if entrees:
            phrases.append("Entrées : " + ", ".join(
                f"{noms.get(x, x)} à {fr(b[x])}" for x in entrees) + ".")
        if sorties:
            phrases.append("Sorties : " + ", ".join(
                f"{noms.get(x, x)}, qui pesait {fr(a[x])}" for x in sorties) + ".")
        if renforces:
            phrases.append("Renforcés : " + ", ".join(
                f"{noms.get(x, x)} de {fr(a[x])} à {fr(b[x])}" for x in renforces) + ".")
        if alleges:
            phrases.append("Allégés : " + ", ".join(
                f"{noms.get(x, x)} de {fr(a[x])} à {fr(b[x])}" for x in alleges) + ".")
        if inchanges:
            phrases.append(f"Inchangés : {len(inchanges)} support(s).")
        if not entrees and not sorties and not renforces and not alleges:
            phrases = ["Aucun mouvement : l'allocation de la semaine précédente est conservée."]
        ecart = detail["part_exposee_pct"] - detail["part_exposee_precedente_pct"]
        if abs(ecart) > 0.05:
            phrases.append(f"Part exposée aux marchés : {fr(detail['part_exposee_precedente_pct'])} "
                           f"puis {fr(detail['part_exposee_pct'])}.")
    return detail, " ".join(phrases)


def date_execution(decision):
    """Conserve les conventions anciennes en amont du point de reprise."""
    date = pd.Timestamp(decision["effective_valuation_date"])
    decided = decision.get("decided_at_utc")
    if decided and (decision.get("signal_valuation_date") or date >= ANCRE_COMPTABLE):
        date = max(date, next_business_day(decided))
    return date


def decisions_enregistrees(identifiant: str, calendrier) -> list:
    """Ramène la date d’effet à une clôture disponible et conserve les poids archivés."""
    evenements = []
    for fichier in sorted(DECISIONS.glob(f"*--{identifiant.replace('_', '-')}.json")):
        decision = json.loads(fichier.read_text(encoding="utf-8"))
        jour = date_execution(decision)
        index = calendrier.searchsorted(jour)
        if index < len(calendrier):
            evenements.append({"date": calendrier[index], "weights": {
                actif: float(poids) / 100 for actif, poids in decision["target_allocation_percent"].items()
            }})
    return evenements


def courbe(table, dates, depart, evenements):
    """Valorise les quantités détenues et exécute uniquement les décisions archivées."""
    if not evenements:
        raise ValueError("Aucune allocation enregistrée pour reprendre le suivi.")
    ancre = pd.Timestamp(dates[0])
    precedent = [e for e in evenements if e["date"] <= ancre]
    if not precedent:
        raise ValueError(f"Aucune allocation en vigueur au point de reprise {ancre.date()}.")
    evenements = [precedent[-1], *(e for e in evenements if e["date"] > ancre)]
    premier = evenements[0]["date"]
    calendrier = table.loc[premier:dates[-1]].index.union(dates).sort_values()
    prix = table.assign(**{FONDS_EURO: 1.0})
    serie, poids = simulate(prix, calendrier, evenements)
    if pd.isna(serie.loc[ancre]):
        raise ValueError(f"Aucune allocation en vigueur au point de reprise {ancre.date()}.")
    return serie.loc[dates] * (float(depart) / serie.loc[ancre]), poids


def jour_de_revue(date_valorisation, maintenant=None) -> bool:
    """La semaine est-elle close, de sorte que la décision puisse être prise ?

    La décision se prend sur la clôture du vendredi, une fois ce jour terminé.
    Elle n'est jamais prise le jour même de la valorisation : un passage lancé
    en séance lirait un cours partiel et le prendrait pour une clôture.

    Si la clôture du vendredi manque encore, le passage de la nuit de vendredi
    à samedi attend : jusqu'au 28/11/2026 il décidait sur le jeudi, alors que
    le vendredi arrivait quelques heures plus tard. À partir du samedi midi
    UTC, la revue rattrape sur la dernière clôture disponible, vendredi férié
    ou collecte en échec, et le dit dans les avertissements de la décision.
    """
    maintenant = maintenant or datetime.now(timezone.utc)
    jour = pd.Timestamp(date_valorisation).date()
    if jour >= maintenant.date() or (maintenant.date() - jour).days > 6:
        return False
    if pd.Timestamp(date_valorisation).weekday() == 4:
        return True
    return maintenant.weekday() == 6 or (maintenant.weekday() == 5 and maintenant.hour >= 12)


def controle_qualite(poids, date_valorisation, lignes, contexte, suspects, identifiant):
    """Ce que valent les données lues par la décision, dit dans la décision."""
    alertes = []
    jour = pd.Timestamp(date_valorisation)
    if jour.weekday() != 4:
        alertes.append(f"Décision prise sur la clôture du {jour.date().isoformat()}, "
                       "faute de clôture du vendredi disponible.")
    derniers = lignes[lignes["date"] <= jour].groupby("asset_id")["date"].max()
    en_retard = {a: derniers[a].date().isoformat() for a in poids
                 if a in derniers.index and derniers[a] < jour}
    if en_retard:
        alertes.append("Cours antérieur à la date de décision pour : "
                       + ", ".join(f"{a} ({d})" for a, d in sorted(en_retard.items())) + ".")
    if suspects:
        alertes.append("Supports écartés pour cours ancien : "
                       + ", ".join(suspects) + ".")
    qualite = {"date_des_cours": jour.date().isoformat(),
               "cours_en_retard": en_retard, "supports_ecartes": list(suspects)}
    if identifiant == "claude_dollar_energie":
        ages = {}
        for colonne in ("broad_us_dollar", "brent_europe_usd"):
            _valeur, publiee = derniere_valeur_publiee(contexte, colonne, jour, 10**6)
            ages[colonne] = publiee.date().isoformat() if publiee is not None else None
            if publiee is None or (jour - publiee).days > 10:
                alertes.append(f"Série {colonne} périmée : l'axe correspondant garde son état.")
        qualite["contexte_publie_le"] = ages
    return qualite, alertes


def inscrire_decisions(decisions, date_valorisation, lignes=None, contexte=None, suspects=()) -> int:
    """Une décision par stratégie et par semaine, jamais réécrite.

    L'absence d'écriture est normale : hors jour de revue, ou si la semaine de
    cette valorisation a déjà sa décision.
    """
    if not jour_de_revue(date_valorisation):
        return 0
    semaine = date_valorisation.isocalendar()
    DECISIONS.mkdir(parents=True, exist_ok=True)
    moment = datetime.now(timezone.utc)
    maintenant = moment.isoformat(timespec="seconds")
    jour = date_valorisation.date().isoformat()
    jour_revue = pd.Timestamp(moment).tz_convert("Europe/Paris").date().isoformat()
    effet = next_business_day(maintenant).date().isoformat()
    noms = noms_lisibles()
    inscrites = 0
    for identifiant, _date, poids, _liquide in decisions:
        def semaine_signal(archive):
            return pd.Timestamp(archive.get("signal_valuation_date") or archive["effective_valuation_date"]).isocalendar()[:2]
        existantes = (json.loads(f.read_text(encoding="utf-8"))
                      for f in DECISIONS.glob(f"*--{identifiant.replace('_', '-')}.json"))
        if any(semaine_signal(archive) == semaine[:2] for archive in existantes):
            continue
        chemin = DECISIONS / f"{jour_revue}--{identifiant.replace('_', '-')}.json"
        if chemin.exists():
            continue
        cible = {a: round(100 * w, 2) for a, w in sorted(poids.items())}
        cible[FONDS_EURO] = round(100 - sum(cible.values()), 2)
        precedente = derniere_decision(identifiant)
        detail, recit = mouvements(
            precedente.get("target_allocation_percent", {}), cible, noms)
        qualite, alertes = ({}, []) if lignes is None else controle_qualite(
            poids, date_valorisation, lignes, contexte, suspects, identifiant)
        regime = f"{_axes['dollar']}_{_axes['energie']}" if identifiant == "claude_dollar_energie" else None
        regime = regime if regime in REGIMES else None
        chemin.write_text(json.dumps({
            "schema_version": "1.0",
            "record_kind": "weekly_strategy_decision",
            "status": "decided_on_published_prices",
            "decision_id": f"{jour_revue}--{identifiant}",
            "decided_at_utc": maintenant,
            "signal_valuation_date": jour,
            "effective_valuation_date": effet,
            "author": "claude",
            "strategy_id": identifiant,
            "strategy_version": VERSIONS[identifiant],
            "decision_type": "weekly_allocation",
            "rationale": recit,
            "target_allocation_percent": cible,
            "mouvements": detail,
            **({"regime": regime} if regime else {}),
            "data_quality": qualite,
            "warnings": alertes,
        }, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
        inscrites += 1
    return inscrites


def main() -> int:
    table, lignes = charger_prix()
    contexte = charger_contexte()
    univers = univers_euro(lignes, table)
    dates = pd.DatetimeIndex(pd.read_csv(REFERENCE, parse_dates=["date"])["date"])
    dates = dates.intersection(table.index).sort_values()
    if ANCRE_COMPTABLE not in dates:
        raise ValueError("Point de reprise du 4 décembre absent des valorisations.")

    jour = dates[-1]
    revue = jour_de_revue(jour)
    if revue:
        restaurer_axes()
        derniers = lignes[lignes["date"] <= jour].groupby("asset_id")["date"].max()
        suspects = sorted(derniers[(jour - derniers).dt.days > SEUIL_COURS_ANCIEN].index)
        donnees = table.copy()
        donnees[suspects] = float("nan")
        decisions = [
            (identifiant, jour, signal(donnees, jour, [a for a in univers if a not in suspects], contexte), None)
            for identifiant, signal in STRATEGIES.items()
        ]
        inscrire_decisions(decisions, jour, lignes, contexte, suspects)

    publie = pd.read_csv(SORTIE, parse_dates=["date"]).set_index("date").sort_index()
    nouvel_intervalle = dates[dates >= ANCRE_COMPTABLE]
    courbes, allocations = {}, []
    for identifiant in STRATEGIES:
        evenements = decisions_enregistrees(identifiant, dates)
        serie, poids = courbe(table, nouvel_intervalle, publie.at[ANCRE_COMPTABLE, identifiant], evenements)
        courbes[identifiant] = serie
        allocations.extend({"strategy_id": identifiant, "asset_id": actif, "weight_pct": round(100 * poids_actif, 6)}
                           for actif, poids_actif in poids.items())

    suite = pd.DataFrame(courbes).loc[lambda data: data.index > ANCRE_COMPTABLE]
    resultat = publie.loc[:ANCRE_COMPTABLE]
    if not suite.empty:
        resultat = pd.concat([resultat, suite])
    resultat.index.name = "date"
    resultat.to_csv(SORTIE, date_format="%Y-%m-%d")
    pd.DataFrame(allocations).to_csv(ALLOCATIONS, index=False)
    print(f"Claude : {len(suite)} clôture(s) recalculée(s) depuis le point de reprise.")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
