# Contrôles et bilans — correctifs des 5, 7 et 11 décembre 2026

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
Après la dernière fenêtre utile, le relais reste en veille sans lancer les
programmes de pari. Les sessions continuent pendant la nuit : aucune collecte
PMU avant 08h00 Paris, mais passage de relais conservé pour le lendemain. À chaque
changement de date, le programme de la veille est effacé de la mémoire du relais.
Entre 08h00 et 10h00, l'initialisation scorer et les aperçus Tony/Consensus sont
relancés si nécessaire, avec au moins une heure entre deux demandes et aucun
double lancement d'un workflow déjà actif. Les contrôles proches des courses
priment sur cette initialisation.
Il ne contient aucun secret Telegram, ne choisit aucun cheval et ne crée aucun pari.

`live_relay_recovery.yml` contrôle la fin de chaque session : si aucun successeur
ne tourne ou n'attend, il relance le relais, y compris après échec, annulation
ou interruption. Il vérifie que le dépôt est public et respecte la désactivation
manuelle du workflow de relais. Son propre cron constitue un secours supplémentaire.
Il n'écoute pas ses propres fins d'exécution. Les deux workflows restent sur
`ubuntu-latest`, sans service externe payant ni nouveaux paris nocturnes.

Une publication de code utilise une première session de deux minutes pour
vérifier rapidement la transmission ; les suivantes durent environ huit minutes.
Chaque passage journalise `RELAY_HEARTBEAT` avec la date et l'état effectif
(veille, contrôles ou erreur), afin qu'un run vert ne soit pas confondu avec
un pronostic effectivement envoyé.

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

## File bloquée : correctif du 11 décembre

Une session de relais `queued` depuis au moins quinze minutes est vérifiée à
nouveau dans l'API, puis annulée uniquement si elle est toujours en attente.
L'annulation doit être confirmée (`completed`) avant tout remplacement. Si elle
ne l'est pas, la récupération échoue explicitement et sera retentée. Aucun run
en cours, collecteur, programme de pari ou en attente sans horodatage vérifiable
n'est annulé. Le run courant est exclu uniquement au passage de relais.

La recherche des relais en attente est paginée séparément de la liste récente :
un ancien blocage ne peut plus être masqué par trente nouveaux runs terminés.
Le workflow de récupération démarre aussi lors des changements du code du relais.
Il conserve la vérification du dépôt public et de la désactivation manuelle.
Un run vert ne prouve toujours pas un envoi : vérifier les reçus avant départ.

### État incohérent côté GitHub (HTTP 409)

Si l'annulation normale répond 409, le relais relit l'état et tente `force-cancel`.
Si les deux annulations répondent 409, que l'état relu reste queued depuis au
moins une heure, et que l'API jobs confirme `total_count=0` et `jobs=[]`, ce seul
relais orphelin est exclu du blocage et signalé par un avertissement explicite.
Son statut GitHub n'est pas présenté comme annulé. Toute présence de job, erreur
d'autorisation ou preuve incomplète bloque cette exception. Les autres workflows
et les runs en cours restent protégés. Le verrou du relais est passé à
`pmu-live-relay-v2` pour isoler l'ancien verrou potentiellement bloqué. Les verrous
des collecteurs et leurs reçus pré-départ ne changent pas.

Référence GitHub : https://docs.github.com/en/actions/how-tos/troubleshoot-workflows
Un nettoyage définitif de l'enregistrement orphelin peut nécessiter GitHub Support.
