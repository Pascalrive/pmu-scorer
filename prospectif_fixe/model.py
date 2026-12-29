"""Pure decisions and settlement. No network, retrospectively selected tips or bets."""
from datetime import datetime, timezone
from decimal import Decimal, ROUND_HALF_UP
from pathlib import Path
from zoneinfo import ZoneInfo
import hashlib
import json
import math
import unicodedata
import re

TZ = ZoneInfo('Europe/Paris')
POLICY = json.loads((Path(__file__).with_name('protocol.json')).read_text())

def instant(s):
    value = datetime.fromisoformat(s.replace('Z', '+00:00'))
    if value.tzinfo is None:
        raise ValueError('Horodatage sans fuseau')
    return value

def identity(name):
    return re.sub('[^A-Z0-9]', '', unicodedata.normalize('NFKD', name).encode('ascii', 'ignore').decode().upper())

def cents(stake, dividend):
    return int((Decimal(stake) * Decimal(str(dividend)) / 100).quantize(Decimal('1'), rounding=ROUND_HALF_UP))

def quality(horse):
    """Unknown aptitude is null, never a fabricated 50 or win probability."""
    return {'music': horse.get('musique'), 'deferrage': horse.get('deferre'),
            'draw': horse.get('placeCorde'), 'age': horse.get('age'),
            'driver_or_jockey': horse.get('driver', horse.get('jockey')),
            'trainer': horse.get('entraineur'), 'score': None,
            'win_probability': None, 'probability_status': 'NON_CALIBREE',
            'terrain_aptitude': None, 'distance_aptitude': None,
            'hippodrome_aptitude': None, 'jockey_hippodrome_score': None,
            'aptitude_status': 'HISTORIQUE_DETAILLE_NON_COLLECTE',
            'editorial_citations': None, 'editorial_source_count': 0,
            'citations_status': 'NON_UTILISEES_DANS_CE_PROTOCOLE'}

def select(course, payload, started, finished, policy=POLICY):
    departure = datetime.fromtimestamp(course['heureDepart']/1000, timezone.utc)
    early = departure.timestamp() - policy['target_seconds']
    late = early + policy['tolerance_seconds']
    if not early <= started.timestamp() <= finished.timestamp() <= late:
        return None, 'FENETRE_H10_MANQUEE'
    if course.get('arriveeDefinitive') or course.get('ordreArrivee'):
        return None, 'ARRIVEE_DEJA_PRESENTE'
    markets = {p['typePari']: p for p in course.get('paris', [])}
    for market in ('E_SIMPLE_GAGNANT', 'E_SIMPLE_PLACE'):
        if market not in markets or markets[market].get('enVente') is not True:
            return None, 'SG_OU_SP_INDISPONIBLE'
    horses = payload.get('participants', [])
    if not horses or any('ordreArrivee' in h for h in horses):
        return None, 'PARTICIPANTS_ABSENTS_OU_APRES_COURSE'
    if len(horses) != course.get('nombreDeclaresPartants'):
        return None, 'LISTE_PARTICIPANTS_INCOMPLETE'
    numbers = [h.get('numPmu') for h in horses]
    if None in numbers or len(set(numbers)) != len(numbers):
        return None, 'IDENTITE_PARTICIPANTS_INVALIDE'
    candidates = []
    for horse in horses:
        if horse.get('statut') == 'NON_PARTANT':
            continue
        if horse.get('statut') != 'PARTANT' or not horse.get('nom'):
            return None, 'STATUT_OU_NOM_INDISPONIBLE'
        odds = horse.get('dernierRapportDirect', {})
        value = odds.get('rapport')
        if (not isinstance(value, (int,float)) or not math.isfinite(value) or value < 1
                or odds.get('typeRapport') != 'DIRECT' or odds.get('typePari') not in ('SIMPLE_GAGNANT','E_SIMPLE_GAGNANT')
                or odds.get('numPmu1') != horse['numPmu']):
            return None, 'COTES_DIRECTES_INCOMPLETES'
        age = finished.timestamp() - odds.get('dateRapport', 0)/1000
        if not 0 <= age <= policy['max_odds_age_seconds']:
            return None, 'COTES_TROP_ANCIENNES_OU_FUTURES'
        candidates.append(horse)
    if len(candidates) < 4:
        return None, 'MOINS_DE_QUATRE_PARTANTS'
    candidates.sort(key=lambda h:(h['dernierRapportDirect']['rapport'], h['numPmu']))
    chosen = candidates[0]
    return {'number': chosen['numPmu'], 'name': chosen['nom'],
            'odds': chosen['dernierRapportDirect'], 'quality': quality(chosen),
            'tie_rule': 'NUMERO_CROISSANT', 'starter_count': len(candidates)}, None

def confirmed(record):
    receipt = record.get('receipt', {})
    try:
        return (record.get('delivery') == 'SENT' and isinstance(receipt.get('message_id'), int)
                and isinstance(receipt.get('date'), int)
                and instant(record['frozen_at']).timestamp()-1 <= receipt['date']
                < instant(record['departure']).timestamp())
    except (ValueError, KeyError, TypeError):
        return False

def settle(record, course, participants, reports):
    """Settle the accounts frozen in this record; one missing report blocks them all."""
    required = ('E_SIMPLE_GAGNANT','E_SIMPLE_PLACE')
    cancelled = isinstance(reports,list) and all(any(m.get('typePari')==code and m.get('rembourse') for m in reports) for code in required)
    if not confirmed(record) or (not cancelled and (not course.get('arriveeDefinitive') or not course.get('ordreArrivee'))):
        return None
    horse = next((h for h in participants.get('participants', [])
                  if h.get('numPmu') == record['selection']['number']), None)
    if horse is None or identity(horse.get('nom','')) != identity(record['selection']['name']):
        return None
    if not isinstance(reports, list):
        return None
    returns = {}; statuses = {}; dividends = {}
    for code in ('SG','SP'):
        market = next((m for m in reports if m.get('typePari') == ('E_SIMPLE_GAGNANT' if code=='SG' else 'E_SIMPLE_PLACE')), None)
        if market is None or (not market.get('rapports') and not market.get('rembourse')):
            return None
        if horse.get('statut') == 'NON_PARTANT' or market.get('rembourse'):
            dividend = 100; status = 'REMBOURSE'
        else:
            combos = [p for p in market['rapports'] if str(p.get('combinaison')) == str(horse['numPmu'])]
            if combos:
                paid = combos[0]
                dividend = paid.get('dividendePourUnEuro')
                if dividend is None and paid.get('dividendeUnite',market.get('dividendeUnite'))=='PourUnEuro':
                    dividend = paid.get('dividende')
                if dividend is None or dividend < 100:
                    return None
                status = 'GAGNE'
            else:
                # A nonempty definitive report is necessary evidence of a loss.
                if not any(p.get('dividendePourUnEuro',0) >= 100 for p in market['rapports']):
                    return None
                dividend = 0; status = 'PERDU'
        dividends[code] = dividend; statuses[code] = status
    arms = record['arms']
    for arm, components in arms.items():
        lines = [{'type': code, 'stake_cents': stake, 'return_cents': cents(stake,dividends[code]),
                  'status': statuses[code], 'dividend_cents_per_euro': dividends[code]}
                 for code,stake in components.items()]
        stake = sum(p['stake_cents'] for p in lines); ret = sum(p['return_cents'] for p in lines)
        returns[arm] = {'stake_cents':stake, 'return_cents':ret, 'net_cents':ret-stake, 'components':lines}
    return {'arms':returns, 'rank':horse.get('ordreArrivee'), 'incident':horse.get('incident'),
            'arrival':course.get('ordreArrivee',[])}

def totals(records, arm):
    committed = [r for r in records if confirmed(r) and arm in r.get('arms', {})]
    settled = [r for r in committed if arm in (r.get('result') or {}).get('arms', {})]
    stake = sum(r['result']['arms'][arm]['stake_cents'] for r in settled)
    ret = sum(r['result']['arms'][arm]['return_cents'] for r in settled)
    daily = {}; path = peak = drawdown = 0; pos = neg = neutral = 0; won = lost = refund = 0
    for r in sorted(settled,key=lambda r:(r['departure'],r['id'])):
        a = r['result']['arms'][arm]; net = a['net_cents']; day = r['date']
        daily[day] = daily.get(day,0)+net
        path += net; peak = max(peak,path); drawdown = max(drawdown,peak-path)
        pos += net>0; neg += net<0; neutral += net==0
        for line in a['components']:
            won += line['status']=='GAGNE'; lost += line['status']=='PERDU'; refund += line['status']=='REMBOURSE'
    best = sorted(daily.values(),reverse=True)[:3]
    return {'engaged_cents':sum(sum(r['arms'][arm].values()) for r in committed),
            'settled_stake_cents':stake, 'returns_cents':ret, 'net_cents':ret-stake,
            'roi_pct':round(100*(ret-stake)/stake,2) if stake else None,
            'settled_races':len(settled), 'pending':len(committed)-len(settled),
            'positive_courses':pos, 'negative_courses':neg, 'neutral_courses':neutral,
            'winning_components':won, 'losing_components':lost, 'refunded_components':refund,
            'max_drawdown_cents':drawdown, 'net_without_best3_days_cents':ret-stake-sum(best),
            'active_days':len(daily), 'daily_net_cents':daily,
            'unconfirmed':sum(bool(r.get('selection')) and arm in r.get('arms', {}) and not confirmed(r) for r in records)}

def readiness(ledgers, policy=POLICY):
    records = [r for d in ledgers for r in d.get('races',{}).values()]
    complete_active = [d for d in ledgers if d.get('closed') and d.get('coverage_complete') and any(confirmed(r) for r in d['races'].values())
                       and all(not confirmed(r) or r.get('result') for r in d['races'].values())]
    n = sum(confirmed(r) and bool(r.get('result')) for r in records)
    return {'settled_races':n,'complete_active_days':len(complete_active),
            'ready':n>=policy['minimum_settled_races'] and len(complete_active)>=policy['minimum_complete_active_days']}
