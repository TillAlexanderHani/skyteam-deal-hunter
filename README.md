# SkyTeam Deal Hunter

Un chasseur de deals pour un membre **Flying Blue Platinum** basé à **Londres**, 100 % gratuit.
Il tourne seul sur GitHub Actions et envoie sur **Telegram** un message court, avec seulement
les deals qui sortent vraiment de l'ordinaire.

## Ce que tu reçois

Trois rubriques, 3 deals maximum chacune, et uniquement des nouveautés : un deal déjà envoyé ne revient
que s'il baisse d'au moins 10 % ou au bout de 10 jours.

**1. Anomalies Flying Blue (miles)** — long-courrier, économie et business, au départ de Londres,
Paris ou Amsterdam (Eurostar), dans les deux sens.
- *Anomalie* : prix très en dessous du plancher habituel pour cette distance et cette cabine
  (ex. Tahiti en business à 60 000 miles, soit 0,47 fois le plancher), ou très en dessous de
  l'historique de la route.
- *Bon plan* (business seulement) : au moins 2 fois moins cher que les autres dates de la même route.
- Les dates disponibles sont regroupées, avec le prix de l'aller-retour et le meilleur point de départ.

**2. Prix cassés SkyTeam (cash)** — *remplacé par MAYDAY ci-dessous (`skyteam_cash.enabled = false`)*. — allers-retours Londres/Paris uniquement sur des compagnies
SkyTeam, jusqu'à 10 mois à l'avance, en économie et en business. Signalés quand ils sont au moins
40 % sous le prix habituel de la route (« erreur de prix probable » à −60 %). Les **XP et UXP Flying Blue**
gagnés sont estimés, avec le coût par XP.

**3. Week-ends depuis Londres** — 2 ou 3 nuits, départ jeudi ou vendredi, retour dimanche ou lundi,
jusqu'à 4 mois. Cash ou miles, signalés quand ils sont au moins 30 % sous le prix habituel
de la destination.

Exemple :

```
ANOMALIES FLYING BLUE · MILES

Amsterdam ⇄ Mexico · Business · Air France
60 000 miles + 472 € l'aller (habituellement ~133 500, −55 %)
Aller 26 nov. · 3, 8 déc. — Retour 30 nov. · 2, 3, 7, 9, 31 déc.
A/R dès 120 000 miles + 837 € · Eurostar jusqu'à Amsterdam (depuis Londres : 95 500 miles + 669 €)
Aller · Retour
```

**MAYDAY (messages séparés, la seule alerte cash)** — allers-retours Flying Blue (compagnies SkyTeam) long-courrier
au départ de Londres ou Bordeaux, en éco, premium economy et business, jusqu'à 10 mois. Chaque prix est comparé au
**marché de sa ligne** : son prix habituel (autres mois du même scan + 30 derniers jours) et, pour les cabines premium,
le prix habituel de l'éco sur la même ligne.
- Éco : 35 % sous le prix habituel.
- Premium : 30 % sous son prix habituel (et au plus 2 × l'éco), ou au prix d'un éco (au plus 1,3 × l'éco).
- Business : 40 % sous son prix habituel (et au plus 3 × l'éco), ou au plus 1,6 × l'éco.

Chaque destination est vérifiée une fois par jour (un tiers par scan). Le dimanche soir, un message « Repères du
marché » donne les prix habituels par destination. Réglages : `[mayday]` et `[mayday.rules]` dans `config.toml`.

## Comment ça marche

| Rubrique | Source gratuite | Horizon |
|---|---|---|
| Miles Flying Blue | serveur MCP public de [seats.aero](https://seats.aero/mcp) (anonyme). Le réseau Flying Blue (≈ 260 aéroports) est redécouvert chaque semaine. | **60 jours** (limite de l'accès gratuit) |
| Cash SkyTeam | serveur MCP de [Kiwi.com](https://mcp.kiwi.com), filtré sur les compagnies SkyTeam | 10 mois |
| Week-ends | serveur MCP de [Skiplagged](https://mcp.skiplagged.com/mcp) (prix le plus bas de chaque jour) | 4 mois |

**Comment on reconnaît une anomalie.** Flying Blue fait varier ses prix : la médiane d'une route est gonflée
par les dates chères. Le programme calcule donc, à chaque scan, le *prix plancher habituel* (tarif saver)
en fonction de la distance et de la cabine, à partir de toutes les routes du réseau. En business, ça donne
~80 000 miles pour 6 000 km et ~128 000 pour 15 000 km. Un prix est signalé quand il est très en dessous
de ce plancher, ou de l'historique de la route (dès 7 jours d'historique). Flying Blue fixe ses prix
par zone : l'Amérique du Nord, par exemple, est toujours bon marché (18 750 miles en économie). Les seuils
sont donc assez stricts pour ne pas signaler ces prix normaux.

**Planning** (heures UTC) : scan complet à 5h17 (miles + cash, ~16 min), scans rapides à 12h17 et 19h17
(miles seulement, le cash du matin est réutilisé).

## Les limites, honnêtement

- **Miles : 60 jours maximum.** seats.aero et Skiplagged ne donnent rien au-delà gratuitement. Pour voir
  un an à l'avance, il faut seats.aero Pro (~110 $/an, non branché ici).
- **Toujours vérifier avant de transférer des points.** Les places sont en cache : vérifie sur
  airfrance.fr ou klm.com, mets en attente si possible, *puis* transfère (Amex France → Flying Blue = 5:4).
- **Kiwi** ne connaît pas tous les tarifs Air France et bloque les serveurs GitHub après quelques centaines
  de requêtes. Les destinations SkyTeam sont donc réparties sur 2 jours, et la source est coupée
  automatiquement si elle bloque.
- **XP** : barème Flying Blue par trajet dans `config.toml` (à vérifier sur flyingblue.com).
- **Week-ends** : prix low-cost sans bagage cabine garanti, et sans horaires (Skiplagged donne seulement le prix du jour).

## Mise en route

1. Bot Telegram : écris à **@BotFather**, envoie `/newbot`, puis envoie un message à ton bot.
   Ton identifiant de conversation est le nombre après `"chat":{"id":` sur
   `https://api.telegram.org/bot<TOKEN>/getUpdates`.
2. Dans le dépôt (privé), **Settings → Secrets and variables → Actions** : `TELEGRAM_BOT_TOKEN`
   et `TELEGRAM_CHAT_ID` (optionnel : `SMTP_HOST`, `SMTP_USER`, `SMTP_PASSWORD`, `ALERT_EMAIL_TO`).
3. **Actions → Deal scan → Run workflow** : coche d'abord « Tester Telegram seulement », puis lance un scan
   `deep` avec « Renvoyer tous les deals ».

## Réglages (`config.toml`)

- `general.nearby` : départs alternatifs pour les miles (Paris, Amsterdam).
- `awards.anomaly` : sensibilité des anomalies (`max_ratio` par cabine, niveau « bon plan »).
- `skyteam_cash.destinations`, `deal_ratio`, `error_ratio`.
- `weekend` : destinations, jours, nombre de nuits, prix maximum, réduction minimale.
- `digest` : nombre de deals par rubrique, anti-doublon.

## En local

```bash
pip install -r requirements.txt
python -m dealhunter --mode quick --dry-run    # miles seulement, affiche le message sans l'envoyer
python -m dealhunter --mode deep --dry-run     # tout (~16 min)
python -m unittest discover -s tests
```

Inspiré de [borski/travel-hacking-toolkit](https://github.com/borski/travel-hacking-toolkit) (MIT).
Coordonnées des aéroports : OpenFlights.
