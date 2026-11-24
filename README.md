# ✈️ SkyTeam Deal Hunter

Chasseur de bons plans pour un membre **Flying Blue** basé à **Londres**, 100 % gratuit.
Il tourne tout seul 3 fois par jour sur GitHub Actions et t'envoie sur **Telegram** (ou par e-mail)
les meilleurs aller-retours en miles ou en cash, les grosses baisses de prix et les erreurs de prix probables.

Inspiré de [borski/travel-hacking-toolkit](https://github.com/borski/travel-hacking-toolkit) (MIT), qui est un
assistant conversationnel. Ce projet, lui, **scanne en continu** et règle le problème « n'importe où → Londres »
(la recherche inversée que Google Flights ne sait pas faire).

## Ce qu'il fait à chaque passage

| Module | Source (gratuite) | Ce que ça donne |
|---|---|---|
| **Scanner miles** | serveur MCP public de [seats.aero](https://seats.aero/mcp) (anonyme) | Places en miles **dans les deux sens** (Londres → 67 villes et 67 villes → Londres) pour Flying Blue, plus Delta, SAS, Virgin Atlantic et Aeroméxico comme « signaux ». Jusqu'à 100 aéroports par requête. |
| **Scanner cash** | serveurs MCP de [Skiplagged](https://mcp.skiplagged.com/mcp) (principal) et [Kiwi.com](https://mcp.kiwi.com) (secours) | Prix cash aller simple le plus bas **pour chaque jour**, ville par ville, dans les deux sens. Kiwi bloque souvent les serveurs GitHub : il est alors coupé automatiquement. |
| **Positionnement** | les deux | Billet cash Londres → Amsterdam/Paris/Bruxelles/Düsseldorf, puis miles depuis le hub. Ça évite la taxe britannique APD : Londres → New York coûte ~320 € de taxes en Flying Blue, contre ~210 € depuis Bruxelles. |
| **Optimiseur aller-retour** | — | Combine aller et retour selon tes contraintes (ex. aller jeudi/vendredi, retour dimanche/lundi, 2 à 4 nuits), en mixant cash et miles et en autorisant l'open-jaw (retour depuis une ville proche). Deux classements : **100 % miles Flying Blue** et **meilleur mix cash + miles**. |
| **Détecteur d'anomalies** | historique local (SQLite) | Compare chaque prix à la médiane de la route : « Promo Reward probable » (Flying Blue −40 %), « grosse baisse », « erreur de prix probable » (−65 %), plus des seuils absolus. |
| **Flux RSS** | [fly4free](https://www.fly4free.com/feed/) | Bons plans au départ de Londres et erreurs de prix. |
| **Alertes** | Telegram / e-mail | Seulement ce qui est **nouveau** ou **au moins 10 % moins cher** qu'à la dernière alerte. Chaque alerte donne le lien seats.aero ou Kiwi et la marche à suivre pour réserver. |

Le **score** d'un voyage = cash payé + miles × valeur du mile (1,1 c€ par défaut pour Flying Blue, réglable).
Le rapport indique aussi la valeur obtenue pour chaque mile par rapport au billet cash du même jour.

## Les limites, honnêtement

- **60 jours d'horizon.** seats.aero gratuit ne montre que les départs dans les 60 prochains jours, sur des données en cache (quelques heures). Pour un an d'horizon : seats.aero Pro (~110 $/an), non branché ici.
- **Toujours vérifier avant de transférer des points.** Une place affichée peut avoir disparu (« phantom availability »). Vérifie sur airfrance.fr/klm.com, mets en attente (Flying Blue : jusqu'à 3 jours par téléphone), *puis* transfère. Avec une Amex française le ratio est **5:4** (déjà pris en compte).
- **Promo Rewards** : la page Flying Blue bloque les robots. Elles sont donc détectées *indirectement*, par la chute du prix en miles d'une route par rapport à son historique. Il faut ~4 jours d'historique avant les premières détections.
- **Secret Flying** est derrière Cloudflare : non utilisé.
- **Cash** : Skiplagged donne le prix le plus bas de chaque jour mais sans horaires (le positionnement se fait alors la veille). Il limite à ~12 requêtes/minute, d'où ~11 minutes de scan. Prix low-cost sans bagage cabine garanti.
- **Positionnement / open-jaw** = billets séparés : aucune protection en cas de retard. Une marge de 4 h minimum est imposée.

## Mise en route (10 minutes)

### 1. Créer le bot Telegram
1. Dans Telegram, écris à **@BotFather** → `/newbot` → choisis un nom. Il te donne un **token**.
2. Envoie n'importe quel message à ton nouveau bot.
3. Ouvre `https://api.telegram.org/bot<TOKEN>/getUpdates` dans ton navigateur : ton **chat id** est dans `"chat":{"id":...}`.

### 2. Mettre le projet sur GitHub
Crée un dépôt **privé** (les minutes GitHub Actions gratuites suffisent : ~3 × 15 min par jour), pousse ce dossier, puis dans
**Settings → Secrets and variables → Actions** ajoute :

| Secret | Obligatoire | Valeur |
|---|---|---|
| `TELEGRAM_BOT_TOKEN` | oui (ou l'e-mail) | le token de @BotFather |
| `TELEGRAM_CHAT_ID` | oui (ou l'e-mail) | ton chat id |
| `SMTP_HOST`, `SMTP_USER`, `SMTP_PASSWORD`, `ALERT_EMAIL_TO` | non | pour l'e-mail, ex. `smtp.gmail.com` + un mot de passe d'application Gmail |

### 3. Lancer
Onglet **Actions → Deal scan → Run workflow**. Ensuite il tourne seul à 6h23, 13h23 et 20h23 UTC.
Le dernier rapport complet est dans [`reports/latest.md`](reports/latest.md) et dans le résumé de chaque exécution.

## Personnaliser : `config.toml`

- `[[trip]]` : un bloc par type de voyage (destinations, jours d'aller et de retour, nuits, open-jaw, hubs de positionnement). Deux sont fournis : *Week-end Europe* et *Long-courrier (positionnement)*.
- `[miles]` : programmes utilisés, valeur du mile, ratio de transfert.
- `[alerts]` : seuils (ex. `award_max_miles = { flyingblue = 6000 }`), sensibilité des anomalies, anti-doublon.
- `general.cabin` : passe à `business` pour chasser la classe affaires.

## En local

```bash
pip install -r requirements.txt
python -m dealhunter --dry-run          # affiche les alertes sans les envoyer
python -m dealhunter --dry-run --no-cash   # miles seulement (plus rapide)
python -m unittest discover -s tests
```
