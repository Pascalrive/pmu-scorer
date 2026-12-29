# Test prospectif R1 — SG et MIXTE à mises fixes

Protocole v2 du 29 décembre 2026. **Simulation uniquement. Aucun pari réel.**
Remplace les anciens programmes actifs ; leurs fichiers et comptes sont conservés sans recalcul.

## Formules retenues le 29 décembre
À la demande de Pascal de conserver au maximum les deux meilleurs algorithmes,
seuls **SG** et **MIXTE** restent actifs. Le compte **SP autonome est retiré** des
nouvelles sélections et des nouveaux messages. La composante placée du MIXTE reste nécessaire.

Décision fondée sur les 43 courses réglées du 18 au 23 décembre : SG +110 €
(+2,56 %), MIXTE −275 € (−6,40 %), SP −660 € (−15,35 %), pour 4 300 € simulés
par compte. Le MIXTE est le deuxième résultat de cet échantillon et reste déficitaire.
Ce classement ne prouve pas une supériorité durable.

Le cumul historique SG/MIXTE est conservé. Une phase courante distincte commence
le **29 décembre 2026**, sans réinitialiser ce cumul. Les résultats ayant servi au
choix des formules ne comptent pas dans les minimums de cette nouvelle phase.
Le bilan JSON distingue `arms` (historique) et `current_cohort.arms` (phase courante).

Le protocole, le contrôle et le bilan v1 sont conservés dans
`data/archives/2026-12-18-v1/`. La décision et sa base chiffrée sont consignées dans
`data/changes/2026-12-29-retained-arms.json`. Les journaux, mises, règlements et reçus
Telegram historiques restent inchangés. Aucun ancien envoi n'est réessayé.

## Sélection figée
- Réunion R1 française du jour, toutes ses courses, pas uniquement le Quinté.
- Premier passage à H−10, avec une tolérance maximale de 30 secondes après l'heure cible.
- La collecte doit commencer et finir dans cette fenêtre. Aucun rattrapage.
- Favori = plus petite cote **directe SG PMU Internet**, départage par numéro croissant.
- Liste complète des participants, identité et statut connus ; au moins 4 partants.
- Cotes directes datées de moins de 120 secondes pour tous les partants, aucun classement après course.
- SG et SP doivent être ouverts. Sinon abstention, avec motif et données disponibles archivés.
- Les pronostiqueurs ne votent pas dans ce test. Musique, déferrage, corde, jockey et entraîneur sont descriptifs.
- Aucune « probabilité » issue d'un score normalisé. Les aptitudes non documentées restent nulles.

## Deux comptes indépendants
SG : 100 € gagnant. MIXTE : 50 € gagnant + 50 € placé.
Même cheval, même course, même engagement total de 100 € dans chaque compte.
Aucune progression ni arrêt au gain. Plafond conservatoire de 1 200 € par jour et par compte.
Le budget réserve aussi les envois incertains ; les mises financières exigent un reçu pré-départ.
Aucun total additionnant ces expériences qui se chevauchent.

## Preuves et résultats
Chaque snapshot et chaque rapport est conservé avec URL, horodatage et empreinte.
Le choix est enregistré sur GitHub **avant** l'envoi Telegram. Un envoi ambigu n'est pas réessayé.
Les comptes actifs sont engagés seulement avec un reçu Telegram valide avant départ.
Les rapports définitifs SG et SP sont requis pour régler ensemble les comptes, y compris le MIXTE.
Un rapport absent n'est jamais une perte. Un non-partant tardif est remboursé, sans remplacement.
Les composantes du MIXTE sont détaillées dans les notifications et le journal.

## Contrôle
Minimum **300 courses réglées ET 60 journées actives complètes dans la phase courante**.
Une journée avec une collecte H−10 manquée n'est pas complète ; ses paris valides restent dans les comptes.
Bilan quotidien et cumulé : engagements, mises réglées, retours, net, ROI, G/P/R,
abstentions, envois incertains, résultats manquants, recul maximal et net sans les trois meilleures journées.
Le franchissement des minimums signale une comparaison à examiner, sans ajustement automatique.
Le démarrage refuse une configuration de plus de deux comptes actifs. Les soldes des comptes ne sont jamais additionnés.

## Exploitation
`.github/workflows/prospectif_fixe.yml` : sessions d'environ 7 minutes, timeout 12 minutes,
relais automatique, reprise après interruption et cron de secours. Runner standard, dépôt public requis.
GitHub peut retarder un job : cette limite reste visible sous forme d'abstention, jamais d'un pari reconstruit.
Secrets existants `TELEGRAM_TOKEN` et `TELEGRAM_CHAT_ID`, jamais enregistrés dans le dépôt.
Aucune dépendance externe nécessaire au nouveau programme.

Tests : `python -m unittest discover -s prospectif_fixe/tests -v`.
La commande de production `python -m prospectif_fixe.run --transition --send --persist`
réserve les écritures à `prospectif_fixe/data`, désactive les anciens workflows et annonce le remplacement sur Telegram.
Ne pas utiliser le dossier de production pour un essai à blanc : les tests utilisent des répertoires temporaires.
