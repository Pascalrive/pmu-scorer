"""Short, public-runner watchdog. Dispatch controls, never selections or bets.

Cron remains a fallback. Bounded sessions hand off across nights and dates;
the overnight heartbeat never runs a betting programme. Existing workflow
concurrency and predeparture receipt guards remain authoritative.
"""
from datetime import datetime
import json
import os
import sys
import time
from urllib.request import Request, urlopen
from urllib.error import HTTPError

from operations.live_window import API, TZ, experiment_open, useful

SELF = 'live_relay.yml'
ACTIVE = {'queued', 'in_progress', 'waiting', 'pending', 'requested'}
STALE_RELAY_QUEUE_SECONDS = 15 * 60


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
            expected = 202 if path.endswith(('/cancel', '/force-cancel')) else 204
            if response.status != expected:
                raise RuntimeError('GitHub action not acknowledged')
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


def initial_targets(programme, now):
    """Restore morning initialization independently of the delayed 08:00 cron."""
    local = now.astimezone(TZ)
    if not 8 <= local.hour < 10 or not french_races(programme):
        return []
    out = [('pmu_daily.yml', {'job': 'scorer'}, 3600)]
    if experiment_open('comparaison_r1', local.date().isoformat()) and any(
            m.get('numOfficiel') == 1 and m.get('pays', {}).get('code') in ('FRA', 'FRANCE')
            and any(c['heureDepart']/1000 > now.timestamp() for c in m.get('courses', []))
            for m in programme['programme']['reunions']):
        out.append(('comparaison_r1.yml', {}, 3600))
    if any(r['heureDepart']/1000 > now.timestamp()
           and any(p.get('typePari') == 'E_QUINTE_PLUS' for p in r.get('paris', []))
           for r in french_races(programme)):
        out.append(('consensus_pronostics.yml', {}, 3600))
    return out


def ready(runs, now, cooldown=0, ignore_id=None, ignore_cooldown_events=()):
    runs = [r for r in runs if str(r['id']) != str(ignore_id)]
    if any(r.get('status') in ACTIVE for r in runs):
        return False
    recent = [datetime.fromisoformat(r['created_at']) for r in runs
              if r.get('created_at') and r.get('event') not in ignore_cooldown_events]
    return not recent or (now - max(recent)).total_seconds() >= cooldown


def relay_queue(api):
    """Find old queued relays even when newer cron runs hide them on page one."""
    found = []
    for page in range(1, 11):
        rows = api(f'actions/workflows/{SELF}/runs?status=queued&per_page=100&page={page}')['workflow_runs']
        found.extend(rows)
        if len(rows) < 100:
            return found
    raise RuntimeError('Relay queue exceeds audit limit; no speculative dispatch')


def stale_relay(run, now, ignore_id=None):
    if str(run.get('id')) == str(ignore_id) or run.get('status') != 'queued':
        return False
    try:
        created = datetime.fromisoformat(run['created_at'])
        return created.tzinfo is not None and (now-created).total_seconds() >= STALE_RELAY_QUEUE_SECONDS
    except (KeyError, TypeError, ValueError):
        return False


def clear_stale_relays(runs, now, ignore_id, api):
    """Cancel only queued watchdogs, never a collector or a running session."""
    result = []
    for run in runs:
        if stale_relay(run, now, ignore_id):
            path = f'actions/runs/{run["id"]}'
            run = api(path)  # Recheck immediately before cancelling.
            if stale_relay(run, now, ignore_id):
                try:
                    api(path + '/cancel', {})
                except HTTPError as error:
                    if error.code != 409:
                        raise
                    # GitHub can expose an unscheduled, jobless ghost as queued.
                    # Try the documented fallback before quarantining this record.
                    run = api(path)
                    if not stale_relay(run, now, ignore_id):
                        result.append(run)
                        continue
                    try:
                        api(path + '/force-cancel', {})
                    except HTTPError as forced:
                        if forced.code != 409:
                            raise
                        run = api(path)
                        jobs = api(path + '/jobs?per_page=100')
                        if (stale_relay(run, now, ignore_id)
                                and (now-datetime.fromisoformat(run['created_at'])).total_seconds() >= 3600
                                and jobs.get('total_count') == 0 and jobs.get('jobs') == []):
                            # No job can write selections or send Telegram here.
                            # Leave the actual GitHub record untouched and visible.
                            print('::warning::GITHUB_ORPHAN_RELAY_QUARANTINED ' + str(run['id'])
                                  + ' queued, zero jobs, cancel/force-cancel HTTP 409', flush=True)
                            continue
                        raise RuntimeError('Conflicting cancellation without proof of a jobless orphan') from forced
                print('STALE_RELAY_CANCEL_REQUESTED', run['id'], flush=True)
                for attempt in range(4):
                    run = api(path)
                    if run.get('status') == 'completed':
                        print('STALE_RELAY_CANCEL_CONFIRMED', run['id'], flush=True)
                        break
                    if attempt < 3:
                        time.sleep(2)
                else:
                    raise RuntimeError('Stale relay cancellation not confirmed; retry recovery')
        result.append(run)
    return result


def dispatch_if_ready(workflow, inputs, now, cooldown=0, ignore_id=None, api=github):
    runs = api(f'actions/workflows/{workflow}/runs?per_page=30')['workflow_runs']
    if workflow == SELF:
        # Merge a separate queue query so an old blocker cannot disappear behind
        # thirty completed cron sessions. Current run is excluded only at handoff.
        runs = list({r['id']: r for r in runs + relay_queue(api)}.values())
        runs = clear_stale_relays(runs, now, ignore_id, api)
    ignored_events = ('push',) if workflow == 'pmu_daily.yml' else ()
    if not ready(runs, now, cooldown, ignore_id, ignored_events):
        print('ALREADY_ACTIVE_OR_RECENT', workflow, flush=True)
        return False
    api(f'actions/workflows/{workflow}/dispatches', {'ref': 'main', 'inputs': inputs})
    print('DISPATCH_ACCEPTED', workflow, now.isoformat(), flush=True)
    return True


def tick(programme, now, api=github):
    failures = []
    # Live controls take priority over morning initialization of the same workflow.
    planned = {w: (inputs, delay) for w, inputs, delay in initial_targets(programme, now)}
    planned.update({w: (inputs, delay) for w, inputs, delay in targets(programme, now)})
    for workflow, (inputs, cooldown) in planned.items():
        try:
            dispatch_if_ready(workflow, inputs, now, cooldown, api=api)
        except Exception as error:
            # One failing programme must not block other independent accounts.
            failures.append(workflow)
            print('::warning::Dispatch unavailable: ' + workflow + ' (' + type(error).__name__ + ')', flush=True)
    return failures


def recover(api=github, now=None):
    """Independent workflow_run/cron fallback, including cancelled sessions."""
    if api('')['private'] is not False:
        raise RuntimeError('Public repository required; no paid private execution')
    workflow = api(f'actions/workflows/{SELF}')
    if workflow.get('state') != 'active':
        print('RELAY_DISABLED: explicit pause respected', flush=True)
        return False
    return dispatch_if_ready(SELF, {}, now or datetime.now(TZ), api=api)


def main(duration=480, interval=60):
    if github('')['private'] is not False:
        raise RuntimeError('Public repository required; no paid private execution')
    started = time.monotonic()
    day = datetime.now(TZ).date()
    programme = None
    while True:
        now = datetime.now(TZ)
        if now.date() != day:
            day, programme = now.date(), None
        phase = 'VEILLE_NOCTURNE'
        if session_open(now):
            # Once the last window has closed, avoid repeating PMU requests
            # for the rest of this short session. Recheck at the next session.
            if programme is None or session_open(now, programme):
                try:
                    with urlopen(API + now.strftime('%d%m%Y'), timeout=20) as response:
                        programme = json.load(response)
                except Exception as error:
                    programme = None
                    print('::warning::Programme unavailable (' + type(error).__name__ + '); no speculative dispatch', flush=True)
            phase = 'PROGRAMME_INDISPONIBLE' if programme is None else 'VEILLE_APRES_COURSES'
            if programme is not None and session_open(now, programme):
                failures = tick(programme, now)
                phase = 'CONTROLES_ERREUR' if failures else 'CONTROLES_OK'
        print('RELAY_HEARTBEAT', now.isoformat(), phase, flush=True)
        if time.monotonic() - started >= duration - interval:
            # Keep a recent queued successor; cancel and verify a stale queued
            # watchdog before replacement. Uncertain cancellation fails visibly.
            dispatch_if_ready(SELF, {}, datetime.now(TZ), ignore_id=os.environ.get('GITHUB_RUN_ID'))
            return
        time.sleep(interval)


if __name__ == '__main__':
    if '--recover' in sys.argv:
        recover()
    else:
        # A deployment proves handoff quickly; normal sessions keep the 8m bound.
        main(duration=120 if os.environ.get('GITHUB_EVENT_NAME') == 'push' else 480)
