"""Short, public-runner watchdog. Dispatch controls, never selections or bets.

Cron remains a fallback. Each bounded session hands off to the next until the
last useful race window, with a hard Paris midnight boundary. Existing workflow
concurrency and predeparture receipt guards remain authoritative.
"""
from datetime import datetime
import json
import os
import time
from urllib.request import Request, urlopen

from operations.live_window import API, TZ, experiment_open, useful

SELF = 'live_relay.yml'
ACTIVE = {'queued', 'in_progress', 'waiting', 'pending', 'requested'}


def github(path, payload=None):
    url = 'https://api.github.com/repos/' + os.environ['GITHUB_REPOSITORY']
    if path:
        url += '/' + path
    request = Request(url,
        data=json.dumps(payload).encode() if payload is not None else None,
        headers={'Authorization': 'Bearer ' + os.environ['GH_TOKEN'],
                 'Accept': 'application/vnd.github+json', 'Content-Type': 'application/json'})
    with urlopen(request, timeout=20) as response:
        if payload is not None:
            if response.status != 204:
                raise RuntimeError('Dispatch not acknowledged')
            return None
        return json.load(response)


def french_races(programme):
    return [race for meeting in programme['programme']['reunions']
            if meeting.get('pays', {}).get('code') in ('FRA', 'FRANCE')
            for race in meeting.get('courses', [])]


def session_open(now, programme=None):
    if not 8 <= now.astimezone(TZ).hour < 24:
        return False
    if programme is None:
        return True  # API failure is not proof that the meeting has ended.
    races = french_races(programme)
    return bool(races) and now.timestamp() <= max(r['heureDepart']/1000 for r in races) + 3600


def market_window(programme, now, market):
    return any(-45 <= (r['heureDepart']/1000 - now.timestamp())/60 <= 70
               and any(p.get('typePari') == market for p in r.get('paris', []))
               for r in french_races(programme))


def targets(programme, now):
    out = []
    if experiment_open('comparaison_r1', now.astimezone(TZ).date().isoformat()) and useful('comparaison_r1', programme, now)[0]:
        out.append(('comparaison_r1.yml', {}, 120))
    if useful('scorer', programme, now)[0]:
        out.append(('pmu_daily.yml', {'job': 'notifier'}, 120))
    if market_window(programme, now, 'E_TIERCE'):
        out.append(('tierce_champ_reduit.yml', {}, 180))
    if market_window(programme, now, 'E_QUINTE_PLUS'):
        out.append(('consensus_pronostics.yml', {}, 600))
    # Finished secondary Tony experiments are deliberately not relaunched.
    return out


def ready(runs, now, cooldown=0, ignore_id=None):
    runs = [r for r in runs if str(r['id']) != str(ignore_id)]
    if any(r.get('status') in ACTIVE for r in runs):
        return False
    recent = [datetime.fromisoformat(r['created_at']) for r in runs if r.get('created_at')]
    return not recent or (now - max(recent)).total_seconds() >= cooldown


def dispatch_if_ready(workflow, inputs, now, cooldown=0, ignore_id=None, api=github):
    runs = api(f'actions/workflows/{workflow}/runs?per_page=30')['workflow_runs']
    if not ready(runs, now, cooldown, ignore_id):
        print('ALREADY_ACTIVE_OR_RECENT', workflow, flush=True)
        return False
    api(f'actions/workflows/{workflow}/dispatches', {'ref': 'main', 'inputs': inputs})
    print('DISPATCH_ACCEPTED', workflow, now.isoformat(), flush=True)
    return True


def tick(programme, now, api=github):
    failures = []
    for workflow, inputs, cooldown in targets(programme, now):
        try:
            dispatch_if_ready(workflow, inputs, now, cooldown, api=api)
        except Exception as error:
            # One failing programme must not block other independent accounts.
            failures.append(workflow)
            print('::warning::Dispatch unavailable: ' + workflow + ' (' + type(error).__name__ + ')', flush=True)
    return failures


def main(duration=480, interval=60):
    if github('')['private'] is not False:
        raise RuntimeError('Public repository required; no paid private execution')
    started = time.monotonic()
    day = datetime.now(TZ).date()
    programme = None
    while True:
        now = datetime.now(TZ)
        if now.date() != day or not session_open(now):
            return
        try:
            with urlopen(API + now.strftime('%d%m%Y'), timeout=20) as response:
                programme = json.load(response)
        except Exception as error:
            programme = None
            print('::warning::Programme unavailable (' + type(error).__name__ + '); no speculative dispatch', flush=True)
        if not session_open(now, programme):
            print('All useful windows closed', flush=True)
            return
        if programme is not None:
            tick(programme, now)
        if time.monotonic() - started >= duration - interval:
            # If cron already queued a successor, do not replace it. A failed or
            # uncertain dispatch stays visible; the independent cron can recover.
            dispatch_if_ready(SELF, {}, datetime.now(TZ), ignore_id=os.environ.get('GITHUB_RUN_ID'))
            return
        time.sleep(interval)


if __name__ == '__main__':
    main()
