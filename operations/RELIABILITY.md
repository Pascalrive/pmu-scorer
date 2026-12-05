# Contrôles et bilans — correctifs du 5 décembre 2026

Les règles de pari, plafonds, périodes d'essai et comptes restent inchangés.

## Fréquence et relais

`live_relay.yml` utilise exclusivement un dépôt public et `ubuntu-latest`.
Une session dure environ huit minutes, avec une limite de douze minutes, puis
demande une nouvelle session. Le cron toutes les trente minutes reste un secours.
Le relais vérifie le programme PMU chaque minute et ne déclenche que les contrôles
utiles : Tony classique, scorer, Tiercé, Consensus. Un workflow déjà actif ou
en attente n'est pas doublé. Les essais Tony 2 et 3/5 terminés ne sont pas relancés.

Les contrôles ont des intervalles minimaux de deux minutes pour Tony/scorer,
trois minutes pour Tiercé et dix minutes pour Consensus, auxquels s'ajoutent
la durée du contrôle et l'attente éventuelle chez GitHub. Ces intervalles sont
des demandes de lancement, pas une garantie de délai du service GitHub.
Chaque programme conserve son verrou de concurrence, sa validation pré-départ,
sa vérification des sources et sa comptabilisation uniquement avec reçu.
Le relais s'arrête après la dernière fenêtre utile, au plus tard à minuit Paris.
Il ne contient aucun secret Telegram, ne choisit aucun cheval et ne crée aucun pari.

Si l'API PMU est momentanément indisponible, le relais attend le prochain passage
sans inventer de programme. Les erreurs de dispatch restent visibles dans les logs.
Un dispatch accepté signifie que GitHub a accepté la demande, pas que les
pronostics ont été envoyés : contrôler le run enfant et son journal de reçus.

## Reçus et bilans

- Consensus compare les horodatages à la seconde, précision fournie par Telegram.
  Une capture avec microsecondes et un reçu dans la même seconde restent valides.
  Un reçu absent, incertain, antérieur à cette seconde ou au départ/après est exclu.
  Les anciens 2sur4 exigent aussi les reçus, et non le seul champ `SENT`.
- Tiercé régénère les bilans quotidiens antérieurs après règlement tardif et
  répare les textes périmés à partir des journaux, sans modifier les envois.
- Le bilan scorer du soir utilise la date de l'occurrence de 20h30 UTC précédant
  la création du run. Un lancement retardé après minuit conserve la bonne journée.
  Une relance du même run garde cet ancrage ; une date manuelle explicite prime.

Aucune mise manquée n'est reconstituée. Les rapports manquants restent en attente.
Les envois Telegram incertains ne sont pas retentés automatiquement.
