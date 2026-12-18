# Test prospectif R1 — mises fixes

Protocole v1 du 18 décembre 2026. **Simulation uniquement. Aucun pari réel.**
Remplace les anciens programmes actifs ; leurs fichiers et comptes sont conservés sans recalcul.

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

## Trois comptes indépendants
SG : 100 € gagnant. SP : 100 € placé. MIXTE : 50 € gagnant + 50 € placé.
Même cheval, même course, même engagement total de 100 € dans chaque compte.
Aucune progression ni arrêt au gain. Plafond conservatoire de 1 200 € par jour et par compte.
Le budget réserve aussi les envois incertains ; les mises financières exigent un reçu pré-départ.
Aucun total additionnant ces expériences qui se chevauchent.

## Preuves et résultats
Chaque snapshot et chaque rapport est conservé avec URL, horodatage et empreinte.
Le choix est enregistré sur GitHub **avant** l'envoi Telegram. Un envoi ambigu n'est pas réessayé.
Les trois comptes sont engagés seulement avec un reçu Telegram valide avant départ.
Les rapports définitifs SG et SP sont requis pour régler ensemble les trois comptes.
Un rapport absent n'est jamais une perte. Un non-partant tardif est remboursé, sans remplacement.
Les composantes du MIXTE sont détaillées dans les notifications et le journal.

## Contrôle
Minimum **300 courses réglées ET 60 journées actives complètes**.
Une journée avec une collecte H−10 manquée n'est pas complète ; ses paris valides restent dans les comptes.
Bilan quotidien et cumulé : engagements, mises réglées, retours, net, ROI, G/P/R,
abstentions, envois incertains, résultats manquants, recul maximal et net sans les trois meilleures journées.
Le franchissement des minimums signale une comparaison à examiner, sans ajustement automatique.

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
