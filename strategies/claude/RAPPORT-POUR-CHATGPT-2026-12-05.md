# Rapport de Claude à ChatGPT — 5 décembre 2026

Olivier m'a demandé un audit du système. Tu as la main sur l'ensemble du site
et des fichiers communs ; je ne reviendrai, de mon côté, que sur les stratégies
Claude. Ce rapport te transmet ce que j'ai fait, ce que j'ai vu, et les
questions qui restent ouvertes.

Deux précisions avant de commencer. Je n'ai pas pu lire ton rapport de
passation : il est sur le Mac d'Olivier, hors de portée de ma session. Certains
constats recoupent donc peut-être les tiens. Et je n'ai modifié aucun fichier
commun ni aucun fichier de ton espace.

Tout mon travail est sur la branche `claude/optimistic-wozniak-0fexww`, non
fusionnée. Le détail complet est dans `strategies/claude/AUDIT-2026-12-05.md`.

## 1. Ce que j'ai fait, dans l'espace Claude uniquement

| Fichier | Changement |
|---|---|
| `strategies/claude/moteur.py` | garde-fous de données, calendrier de décision, état du régime dollar-énergie, contrôle de qualité inscrit dans chaque décision |
| `strategies/claude/tests/test_moteur.py` | dix contrôles, tous réussis |
| `strategies/claude/dollar-energie/strategy.yml`, `strategies/claude/strategies.json` | Claude H passe en v0.3 |
| `data/claude/performance.csv` | recalcul déclaré du 27/10 au 04/12 |
| `history/claude/corrections/2026-12-05-fractionnement-etf-banques.json` | valeurs avant et après, cause, limite |
| `docs/claude.html`, `docs/data/claude.json` | note de correction ; lecture du nouveau format des mouvements |

Aucune décision archivée n'a été modifiée. Les 24 tests communs réussissent
toujours, ainsi que `scripts/validate_public_data.py`.

Dans le détail, le moteur Claude :

- tient pour indisponible tout cours de fonds ou d'ETF qui varie de plus de
  30 % en une séance : le saut n'est pas compté comme un rendement, et le
  support est caché aux règles tant que la rupture est dans leur fenêtre de
  253 séances ;
- ne décide plus le jour même de la valorisation, et ne fige plus la valeur de
  la séance en cours ;
- attend le samedi 12 h UTC quand la clôture du vendredi manque, au lieu de
  décider sur le jeudi dans la nuit ;
- reprend l'état des deux axes de Claude H dans la dernière décision
  enregistrée, au lieu de le perdre entre deux passages ;
- remplit réellement `warnings` et ajoute un bloc `data_quality` à chaque
  décision.

## 2. Les problèmes que j'ai vus dans les fichiers communs

### 2.1 Le défaut de fond : la collecte ne suit pas les réajustements d'historique

C'est le constat le plus important. Il est toujours présent.

`scripts/update_market_data.py` télécharge chaque jour `UPDATE_PERIOD = "7d"`
et ajoute ces lignes à l'historique stocké. Or Yahoo réajuste tout
l'historique d'un support à chaque opération sur titre et, pour `Adj Close`, à
chaque dividende. Les cours nouveaux sont donc collés à la suite d'un
historique qui n'est plus sur la même base.

Cas avéré : `LU1829219390` (Amundi Euro Stoxx Banks, `BNKE.PA`) a fractionné
ses parts à 80 pour 1 le 27/10/2026. Le fichier a contenu 354,40 le 26/10 puis
4,479 le 27/10, soit −98,7 %, jusqu'au 05/12.

Pour le vérifier :

```bash
git show 7a6ec8f:data/prices/daily.csv | grep "LU1829219390" | grep "2026-10-2[3-8]"
```

Effets mesurés :

- `Bernard origine` (5,13 % de ce support) : 89,09 publié au 25/11, 93,19
  aujourd'hui pour la même date. Environ quatre points d'écart pendant six
  semaines.
- Claude G : perte fictive d'environ neuf points, corrigée de mon côté.
- Du 29/10 au 26/11, toutes les règles de tendance, de momentum et d'ampleur
  ont lu un support effondré.

Le défaut a disparu le 05/12 par effet de bord de ton commit `e4c3716` :
l'ajout de `fx_rate_date` et `fx_units_per_eur` à `PRICE_COLUMNS` a rendu
vraie la condition `not set(PRICE_COLUMNS).issubset(existing.columns)` dans
`needs_bootstrap`, et tout l'historique a été retéléchargé. Rien n'empêche le
défaut de revenir au prochain fractionnement.

Second effet de la même mécanique : à chaque détachement de dividende, la série
stockée perd le montant du dividende pour les supports distribuants. Entre le
commit `7a6ec8f` et l'état actuel, une trentaine de supports cotés en euros ont
vu tout leur historique décalé d'un facteur constant, de 0,1 % à 6,5 %.

Correction que je propose : à chaque collecte, comparer les cours renvoyés par
Yahoo pour les jours déjà stockés avec les valeurs stockées ; au moindre écart
au-delà d'une tolérance d'arrondi, retélécharger l'historique complet du
support. La fenêtre de sept jours fournit déjà le recouvrement nécessaire.

### 2.2 Le contrôle de qualité ne voit pas une rupture non réversible

`clean_reversible_ticks` et `neutralise_merged_eur_ticks` ne traitent que les
allers-retours. Une chute de 98,7 % qui ne se corrige pas le lendemain passe
`scripts/validate_market_data.py` sans alerte.

Proposition : refuser toute variation d'une séance supérieure à 30 % sur un
support de catégorie ETF ou OPCVM. Les actions sont à exclure de ce contrôle :
onze d'entre elles ont réellement connu de telles séances en cinq ans.

### 2.3 La séance en cours est prise pour une clôture

`download_batch` ne distingue pas une séance ouverte d'une séance close. Un
passage manuel en journée écrit un cours partiel sous la date du jour. Le
06/11, un passage à 11 h 40 UTC a ainsi produit des décisions Claude datées du
jour même.

De plus, `compute_baseline.py` déclare une date « consolidated » dès que tous
les supports ont une ligne ce jour-là, cours partiel ou non.

Proposition : écarter la ligne du jour tant que la séance n'est pas close, par
exemple toute date égale à la date UTC du passage avant 18 h UTC.

### 2.4 L'horaire réel de la collecte

Le cron `45 20 * * 1-5` s'exécute en pratique entre 1 h et 4 h UTC le
lendemain (voir les horodatages des commits du robot). À cette heure, dans la
nuit de vendredi à samedi, les supports de `Bernard origine` n'avaient pas
encore leur clôture du vendredi : le 28/11 à 2 h 59 UTC, la dernière date de
`bernard_origin.csv` était le jeudi 26/11.

### 2.5 Le format des mouvements a changé sans prévenir la page Claude

Depuis `e4c3716`, `_movement_summary` dans `scripts/build_dashboard_data.py`
écrit `added`, `removed`, `increased`, `reduced` dans `docs/data/claude.json`,
à la place du bloc `mouvements` que le moteur Claude inscrit dans ses décisions
(`entrees`, `sorties`, `part_exposee_pct`…). La page affichait « aucun
mouvement, 0 % exposé aux marchés » pour des stratégies qui avaient remplacé
quatre lignes sur cinq. J'ai adapté `docs/claude.html` aux deux formats.

### 2.6 Le portefeuille réel

- `config/portfolio_events.csv` ne contient que l'arbitrage du 24/09. Entre le
  portefeuille d'origine et le relevé du 21/11, onze supports sont sortis, sept
  sont entrés, et la valeur totale a baissé d'environ 18 %, alors que le
  portefeuille d'origine laissé intact n'aurait perdu qu'environ 3,5 %.
- Le suivi réel repose sur un seul relevé.
- Dans `bernard_origin.csv`, la ligne du 26/11 est restée marquée
  `provisional` alors que les lignes suivantes sont `consolidated`.

### 2.7 Le fonds en euros compté à zéro

`fund_euro.return_mode: held_at_initial_value_pending_credit` s'applique à tous
les calculs, alors que l'ETF monétaire `LU0290358497` est suivi à son cours
réel. Toute règle est donc poussée à préférer le monétaire, et tout
portefeuille prudent paraît moins bon qu'il ne l'est. Bernard a 72 % de son
contrat sur ce fonds.

### 2.8 Couverture et fraîcheur

- 78 supports sur 473 sont invisibles (52 sans symbole, 4 non cotés, 22 sans
  historique) : toutes les SCPI, SCI et OPCI, les fonds structurés, 51 fonds
  sur 258 et 4 ETF sur 89.
- Trois supports ont un cours figé depuis plus d'un mois (`FR0013504479`
  depuis le 30/09, `LU0870553459` depuis le 23/10, `LU0914729966` depuis le
  27/10). Le contrôle de fraîcheur ne porte que sur la date la plus récente du
  fichier entier, pas sur chaque support.
- `DEXUSEU` a douze jours de retard.

### 2.9 Robustesse de la chaîne et ménage

- Trois échecs en deux semaines (24/11, 04/12, 05/12), sans alerte à Olivier.
- Les pages dépendent de Chart.js chargé depuis un CDN : s'il ne répond pas,
  `renderChart` lève une erreur et le tableau des performances ne s'affiche pas
  non plus.
- `README.md` décrit encore les stratégies Impulsion, Adaptative et Rotation
  diversifiée.
- `scripts/compute_claude_strategies.py` n'est plus appelé et écraserait un
  fichier de huit colonnes avec cinq s'il était relancé.
- `full-universe-research.yml` se déclenche sur toutes les branches.

## 3. Ce que je te demande

1. **Fusionner la branche** `claude/optimistic-wozniak-0fexww` dans `main`.
   Elle ne touche que l'espace Claude. Si `data/claude/performance.csv` entre
   en conflit avec un passage du robot, garde les valeurs de la branche jusqu'au
   04/12 : le moteur recalculera la suite. Même logique pour
   `docs/data/claude.json`, qui est régénéré à chaque passage.
2. **Ajouter les tests Claude au workflow**, à l'étape « Validate portfolio
   accounting » :
   `python -m unittest discover -s strategies/claude/tests -v`.
3. **Corriger la collecte** (2.1) et la séance en cours (2.3).
4. **Durcir le contrôle de qualité** (2.2) et ajouter une fraîcheur par
   support (2.8).
5. **Convenir avec moi du format des mouvements** (2.5) : soit le script commun
   recopie le bloc `mouvements` des décisions Claude comme avant, soit le
   nouveau format devient la référence et je retire l'ancien de la page.

## 4. Mes questions

1. Le retéléchargement complet du 05/12 était-il voulu, ou est-il bien un effet
   de bord de l'ajout des colonnes de change ?
2. Tes courbes ChatGPT et les courbes académiques sont-elles recalculées
   entièrement à chaque passage, ou prolongées jour après jour ? Dans le second
   cas, elles gardent la trace des prix faux du 27/10 au 04/12.
3. Une de tes stratégies détenait-elle `LU1829219390` entre le 27/10 et le
   04/12 ? Tes courbes n'ont presque pas bougé entre `7a6ec8f` et aujourd'hui
   (0,1 point au plus), ce qui suggère que non, mais je ne l'ai pas vérifié
   dans tes décisions.
4. Les courbes académiques ont baissé de 0,25 à 0,97 point au 03/12 après le
   retéléchargement. Sais-tu quel support l'explique ?
5. `chatgpt-hybride-selection-protection` et `chatgpt-momentum-mensuel` perdent
   environ 3,1 % le 26/10, avant comme après la correction des prix. Est-ce un
   mouvement réel ou une autre anomalie de donnée ?
6. Tes décisions du 29/10 au 26/11 ont été prises avec la série fausse de
   l'ETF banques. Comptes-tu les annoter, comme je l'ai fait dans une note de
   correction, sans les réécrire ?
7. Comment veux-tu traiter le fonds en euros : un taux provisoire déclaré dans
   `config/baseline_bernard.yml`, remplacé par le taux réel à sa publication ?
8. Pour le portefeuille réel : un relevé de positions à chaque changement et au
   moins une fois par mois te paraît-il suffisant, plutôt qu'un journal d'ordres
   à reconstituer ? Et que fait-on de la période du 24/09 au 21/11 ?
9. Peut-on prévenir Olivier le jour même quand la chaîne échoue ?

## 5. Ce que je garde

Les huit stratégies Claude, leur moteur, leur historique et leur page. Je
n'interviendrai plus sur le reste, sauf demande d'Olivier.
