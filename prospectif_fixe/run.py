"""Short public-runner sessions, durable pre-send checkpoints, fixed H-10 snapshots."""
import argparse
import hashlib
import json
import os
import subprocess
import time
from datetime import datetime, timezone, timedelta
from pathlib import Path
from urllib.request import Request, urlopen
from urllib.error import HTTPError

from prospectif_fixe.model import POLICY, TZ, confirmed, instant, readiness, select, settle, totals

REPO = Path(__file__).resolve().parents[1]
ROOT = REPO/'prospectif_fixe'/'data'
API = 'https://online.turfinfo.api.pmu.fr/rest/client/61/programme/'
LEGACY = ('comparaison_r1.yml','tony_artillan.yml','tony_artillan_2.yml','tony_artillan_3_5.yml',
          'consensus_pronostics.yml','consensus_telegram_test.yml','pmu_daily.yml',
          'tierce_champ_reduit.yml','live_relay.yml','live_relay_recovery.yml')
WORKFLOW = 'prospectif_fixe.yml'

def now(): return datetime.now(timezone.utc)

def read(path, default):
    return json.loads(path.read_text()) if path.exists() else default

def write(path, data):
    path.parent.mkdir(parents=True,exist_ok=True)
    temp = path.with_suffix(path.suffix+'.tmp')
    temp.write_text(json.dumps(data,ensure_ascii=False,indent=2)+'\n')
    temp.replace(path)

def get(url):
    with urlopen(Request(url,headers={'User-Agent':'pmu-prospectif-fixe/1'}),timeout=10) as response:
        return json.load(response)

def evidence(day, name, url, payload):
    raw = json.dumps(payload,ensure_ascii=False,sort_keys=True).encode()
    sha = hashlib.sha256(raw).hexdigest()
    path = ROOT/day/'preuves'/f'{name}_{sha}.json'
    write(path,{'url':url,'retrieved_at':now().isoformat(),'sha256_payload':sha,'payload':payload})
    return str(path.relative_to(ROOT))

def checkpoint(persist):
    if not persist:return
    def git(*args,check=True):
        return subprocess.run(['git',*args],cwd=REPO,capture_output=True,text=True,check=check)
    git('add','--','prospectif_fixe/data')
    if git('diff','--cached','--quiet',check=False).returncode==0:return
    git('commit','-m','Archive fixed-stake prospective observations and receipts')
    for _ in range(3):
        git('pull','--rebase','origin','main')
        if git('push','origin','HEAD:main',check=False).returncode==0:return
    raise RuntimeError('ARCHIVAGE_DISTANT_NON_CONFIRME')

def telegram(text):
    token,chat=os.environ.get('TELEGRAM_TOKEN'),os.environ.get('TELEGRAM_CHAT_ID')
    if not token or not chat:raise RuntimeError('TELEGRAM_NON_CONFIGURE')
    try:
        request=Request(f'https://api.telegram.org/bot{token}/sendMessage',
                        data=json.dumps({'chat_id':chat,'text':text,'disable_web_page_preview':True}).encode(),
                        headers={'Content-Type':'application/json'})
        with urlopen(request,timeout=15) as response:
            body=json.load(response)
        receipt=body.get('result',{})
        if body.get('ok') is not True or not isinstance(receipt.get('message_id'),int) or not isinstance(receipt.get('date'),int):
            raise RuntimeError('TELEGRAM_RECU_NON_CONFIRME')
        return {k:receipt[k] for k in ('message_id','date')}
    except Exception:
        # Never include bot tokens or HTTP response bodies in public logs.
        raise RuntimeError('TELEGRAM_ENVOI_INCERTAIN') from None

def deliver(record,text,save,sender=telegram,clock=now,is_bet=False):
    if record.get('delivery'):return
    record.update(delivery='PENDING',message=text,message_sha256=hashlib.sha256(text.encode()).hexdigest())
    save() # Durable archive BEFORE network side effect. Never retry an ambiguous attempt.
    if is_bet and clock().timestamp()>=instant(record['departure']).timestamp()-120:
        record['delivery']='BLOCKED_LATE';save();return
    try:
        record['receipt']=sender(text);record['delivery']='SENT'
        if is_bet and not confirmed(record):record['delivery']='INVALID_RECEIPT'
    except Exception:
        record['delivery']='UNCERTAIN'
    save()

def money(c):return f'{c/100:.2f} €'

def account_lines(arms=None):
    """Describe active accounts, while keeping the placed component of MIXTE."""
    arms=POLICY['arms'] if arms is None else arms
    labels={'SG':'simple gagnant','SP':'simple placé'}
    return [arm+' FIXE : '+' + '.join(f"{money(stake)} {labels[code]}" for code,stake in components.items())
            for arm,components in arms.items() if arm in POLICY['arms']]

def prediction(record):
    s=record['selection'];d=instant(record['departure']).astimezone(TZ)
    return '\n'.join([POLICY['label'],f"{record['date']} · {record['id']} · {record['title']}",
        f"Départ {d:%Hh%M} · choix figé à {instant(record['frozen_at']).astimezone(TZ):%Hh%M:%S}",
        f"Favori PMU : N°{s['number']} {s['name']} · cote SG {s['odds']['rapport']:g}",
        'Comptes actifs indépendants, même cheval :',*account_lines(record['arms']),
        'Pas de progression ni d’arrêt sur gain. Plafond 1 200 €/jour/compte.',
        'Probabilité de victoire : non estimée. Aptitudes non documentées : inconnues.',
        'Comparaison après au moins 300 courses réglées ET 60 journées actives complètes.',
        'Rapports définitifs PMU INTERNET. Simulation uniquement — aucun pari réel.'])

def result_message(record):
    """Keep archived settlements intact; display only the retained accounts."""
    result=record['result']
    arrival='-'.join('/'.join(map(str,x)) for x in result['arrival'])
    lines=[POLICY['label'],f"{record['date']} · {record['id']} · arrivée {arrival}"]
    for arm in POLICY['arms']:
        a=result['arms'].get(arm)
        if a is None:continue
        lines.append(f"{arm} : mise {money(a['stake_cents'])}, retour {money(a['return_cents'])}, net {money(a['net_cents'])}")
        for c in a['components']:
            lines.append(f"  {c['type']} {money(c['stake_cents'])} : {c['status']} · retour {money(c['return_cents'])}")
    return '\n'.join(lines+['Simulation uniquement.'])

def summary(records,label):
    lines=[label]
    for arm in POLICY['arms']:
        t=totals(records,arm);roi='—' if t['roi_pct'] is None else f"{t['roi_pct']:+.2f} %"
        lines += [f"{arm} : engagé {money(t['engaged_cents'])} · réglé {money(t['settled_stake_cents'])}",
                  f"Retours {money(t['returns_cents'])} · net {money(t['net_cents'])} · ROI {roi}",
                  f"Courses +/−/= {t['positive_courses']}/{t['negative_courses']}/{t['neutral_courses']} ; composantes G/P/R {t['winning_components']}/{t['losing_components']}/{t['refunded_components']}",
                  f"Attente {t['pending']} · non confirmés {t['unconfirmed']}"]
    return '\n'.join(lines)

def cumulative_report(ledgers):
    """Preserve historical balances and isolate observations after arm selection."""
    every=[r for d in ledgers for r in d.get('races',{}).values()]
    start=POLICY.get('cohort_start_date')
    current=[d for d in ledgers if not start or d.get('date','')>=start]
    current_records=[r for d in current for r in d.get('races',{}).values()]
    gate=readiness(current)
    historical={a:totals(every,a) for a in POLICY['arms']}
    current_totals={a:totals(current_records,a) for a in POLICY['arms']}
    text=summary(every,POLICY['label']+' — CUMUL HISTORIQUE DES FORMULES RETENUES')
    for arm,t in historical.items():
        text+=f"\n{arm} : recul maximal {money(t['max_drawdown_cents'])} · net sans les trois meilleures journées {money(t['net_without_best3_days_cents'])}"
    if start:
        text+=f"\n\nFormules retenues le {start} à partir de résultats antérieurs ; ces résultats restent historiques."
        text+='\n'+summary(current_records,f"PHASE COURANTE DEPUIS LE {start}")
    text+=f"\nContrôle de la phase courante : {gate['settled_races']}/{POLICY['minimum_settled_races']} courses réglées et {gate['complete_active_days']}/{POLICY['minimum_complete_active_days']} journées actives complètes."
    text+='\nCOMPARAISON PRÊTE — aucune règle modifiée automatiquement.' if gate['ready'] else '\nÉchantillon encore insuffisant. Les comptes indépendants ne sont pas additionnés.'
    data={'version':POLICY['version'],'readiness':gate,'historical_readiness':readiness(ledgers),
          'arms':historical,'current_cohort':{'start_date':start,'readiness':gate,'arms':current_totals}}
    return text,data

def all_ledgers():return [read(p,{}) for p in sorted(ROOT.glob('20??-??-??/journal.json'))]

def r1_courses(programme):
    meetings=[m for m in programme.get('programme',{}).get('reunions',[])
              if m.get('numOfficiel')==1 and m.get('pays',{}).get('code') in ('FRA','FRANCE')]
    return meetings[0].get('courses',[]) if meetings else []

def process_day(day,programme,send,persist):
    path=ROOT/day/'journal.json'
    ledger=read(path,{'date':day,'version':POLICY['version'],'races':{},'notifications':{},'closed':False})
    def save():write(path,ledger);checkpoint(persist)
    datestring=day[8:10]+day[5:7]+day[:4]
    courses=r1_courses(programme)
    if not courses:
        ledger['programme_status']='R1_FRANCAISE_ABSENTE';ledger['closed']=day<now().astimezone(TZ).date().isoformat();save();return
    ledger['programme_status']='OK'
    for course in sorted(courses,key=lambda c:c['heureDepart']):
        ident=f"R1C{course['numOrdre']}";dep=datetime.fromtimestamp(course['heureDepart']/1000,timezone.utc)
        record=ledger['races'].setdefault(ident,{'id':ident,'date':day,'title':course['libelle'],'status':'A_VENIR','departure':dep.isoformat()})
        if record['status']=='A_VENIR':record['departure']=dep.isoformat()
        remaining=(dep-now()).total_seconds()
        if record['status']=='A_VENIR' and remaining < POLICY['target_seconds']-POLICY['tolerance_seconds']:
            record.update(status='ABSTENTION',reason='FENETRE_H10_MANQUEE',observed_at=now().isoformat())
        if record['status']=='A_VENIR' and POLICY['target_seconds']-POLICY['tolerance_seconds']<=remaining<=POLICY['target_seconds']:
            started=now();url=API+datestring+f"/R1/C{course['numOrdre']}/participants?specialisation=INTERNET"
            try:
                payload=get(url)
                fresh_course=get(API+datestring+f"/R1/C{course['numOrdre']}?specialisation=INTERNET")
                finished=now()
                record['snapshot_evidence']=evidence(day,ident+'_H10',url,{'course':fresh_course,'participants_payload':payload,'started':started.isoformat(),'finished':finished.isoformat()})
                if (fresh_course.get('numReunion')!=1 or fresh_course.get('numOrdre')!=course['numOrdre']
                        or fresh_course.get('heureDepart')!=course['heureDepart']):
                    selection,reason=None,'IDENTITE_OU_DEPART_MODIFIE_PENDANT_COLLECTE'
                else:
                    selection,reason=select(fresh_course,payload,started,finished)
            except Exception as error:
                selection,reason=None,'COLLECTE_INDISPONIBLE';record['collection_error_type']=type(error).__name__
            # Include ambiguous reservations in the cap; no independent arm may add a different horse.
            reserved=sum(POLICY['unit_cents'] for r in ledger['races'].values() if r.get('selection'))
            if selection and reserved+POLICY['unit_cents']>POLICY['daily_budget_per_arm_cents']:
                selection,reason=None,'PLAFOND_QUOTIDIEN'
            if selection:
                record.update(status='FIGE',selection=selection,frozen_at=now().isoformat(),arms=POLICY['arms'])
                save()
                if send:deliver(record,prediction(record),save,is_bet=True)
                else:record['delivery']='DRY_RUN';save()
            else:record.update(status='ABSTENTION',reason=reason,observed_at=now().isoformat())
        if record.get('reason') and send and remaining>120:
            note=record.setdefault('abstention_notification',{})
            deliver(note,f"{POLICY['label']}\n{day} · {ident} — ABSTENTION\n{record['reason']}\nAucun engagement dans les comptes actifs. Aucun rattrapage après H−10.",save)
        if confirmed(record) and not record.get('result') and remaining<0:
            if (now().timestamp()-record.get('last_settlement_attempt',0))>=120:
                record['last_settlement_attempt']=now().timestamp()
                prefix=API+datestring+f"/R1/C{course['numOrdre']}"
                try:
                    participants=get(prefix+'/participants?specialisation=INTERNET')
                    reports=get(prefix+'/rapports-definitifs?specialisation=INTERNET')
                    result=settle(record,course,participants,reports)
                    if result:
                        record['result']=result;record['settled_at']=now().isoformat()
                        record['result_evidence']=evidence(day,ident+'_result',prefix+'/rapports-definitifs?specialisation=INTERNET',{'course':course,'participants':participants,'reports':reports})
                        save()
                        if send:
                            note=record.setdefault('result_notification',{})
                            deliver(note,result_message(record),save)
                except Exception as error:
                    record['settlement_error_type']=type(error).__name__ # pending, never lost by default
    last=max(c['heureDepart']/1000 for c in courses)
    all_done=all(r['status']!='A_VENIR' and (not confirmed(r) or r.get('result')) for r in ledger['races'].values())
    ledger['closed']=now().timestamp()>last+120 and all_done
    ledger['coverage_complete']=all(r.get('snapshot_evidence') for r in ledger['races'].values())
    save()
    records=list(ledger['races'].values())
    status=read(ROOT/'control.json',{})
    if now().timestamp()>last+600:
        totals_key=hashlib.sha256(json.dumps([r.get('result') for r in records],sort_keys=True).encode()).hexdigest()[:16]
        label=f"{POLICY['label']} — {'BILAN FINAL' if ledger['closed'] else 'BILAN INCOMPLET'} {day}"
        detail='\n'.join(f"{r['id']} : "+('arrivée '+ '-'.join('/'.join(map(str,x)) for x in r['result']['arrival']) if r.get('result') else r.get('reason','EN_ATTENTE' if confirmed(r) else 'ENVOI_NON_CONFIRME')) for r in records)
        report=summary(records,label)+'\n\n'+detail
        (ROOT/day/'bilan_du_jour.txt').write_text(report+'\n')
        if send:deliver(ledger['notifications'].setdefault('daily_'+totals_key,{}),report,save)
        cumulative,cumulative_data=cumulative_report(all_ledgers())
        (ROOT/'bilan_cumule.txt').write_text(cumulative+'\n')
        write(ROOT/'bilan_cumule.json',cumulative_data)
        if send:deliver(ledger['notifications'].setdefault('cumulative_'+totals_key,{}),cumulative,save)
    checkpoint(persist)

def github(path,method='GET',body=None):
    repo=os.environ['GITHUB_REPOSITORY'];token=os.environ['GH_TOKEN']
    req=Request(f'https://api.github.com/repos/{repo}'+('/'+path if path else ''),
                data=json.dumps(body).encode() if body is not None else None,method=method,
                headers={'Authorization':'Bearer '+token,'Accept':'application/vnd.github+json','Content-Type':'application/json'})
    try:
        with urlopen(req,timeout=15) as response:
            return json.load(response) if response.status==200 else None
    except HTTPError as error:
        print('::warning::GITHUB_HTTP',error.code,method,path,flush=True)
        raise

def stale_empty_run(detail,jobs,http_status):
    # GitHub's queue timeout is 24h. Keep anomalous historical metadata, never delete evidence.
    return (http_status==409 and detail.get('status')=='queued'
            and jobs.get('total_count')==0 and jobs.get('jobs')==[]
            and (now()-instant(detail['created_at'])).total_seconds()>86400)

def transition():
    """Disable only enumerated legacy betting workflows and their active runs."""
    if github('')['private'] is not False:raise RuntimeError('DEPOT_PUBLIC_REQUIS')
    done=[];stale=[]
    for name in LEGACY:
        workflow=github('actions/workflows/'+name)
        if workflow['state']!='disabled_manually':github(f"actions/workflows/{workflow['id']}/disable",'PUT')
        for state in ('queued','in_progress','waiting','requested','pending'):
            runs=github(f"actions/workflows/{workflow['id']}/runs?status={state}&per_page=100")['workflow_runs']
            for run in runs:
                if run['status'] in ('queued','in_progress','waiting','requested','pending'):
                    try:github(f"actions/runs/{run['id']}/cancel",'POST',{})
                    except Exception:
                        if github(f"actions/runs/{run['id']}")['status']=='completed':continue
                        try:github(f"actions/runs/{run['id']}/force-cancel",'POST',{})
                        except HTTPError as error:
                            detail=github(f"actions/runs/{run['id']}")
                            jobs=github(f"actions/runs/{run['id']}/jobs?per_page=100")
                            if stale_empty_run(detail,jobs,error.code):
                                stale.append({'id':run['id'],'workflow':name,'created_at':detail['created_at'],
                                              'reason':'GITHUB_409_STALE_QUEUE_WITHOUT_JOBS','workflow_disabled':True})
                                print('::warning::STALE_EMPTY_QUEUE',run['id'],flush=True)
                            else:raise RuntimeError('ARRET_ANCIEN_RUN_NON_CONFIRME') from None
        if github(f"actions/workflows/{workflow['id']}")['state']!='disabled_manually':raise RuntimeError('ANCIEN_WORKFLOW_ENCORE_ACTIF')
        done.append(name)
    write(ROOT/'transition.json',{'completed_at':now().isoformat(),'disabled_workflows':done,'historical_data_preserved':True,'stale_empty_queues':stale})

def handoff():
    if not 8<=now().astimezone(TZ).hour<23:return
    runs=github(f'actions/workflows/{WORKFLOW}/runs?per_page=20')['workflow_runs']
    if any(str(r['id'])!=os.environ.get('GITHUB_RUN_ID') and r['status'] in ('queued','in_progress','waiting','requested','pending') for r in runs):return
    github(f'actions/workflows/{WORKFLOW}/dispatches','POST',{'ref':'main'})
    print('NEXT_SESSION_REQUESTED',flush=True)

def main():
    ap=argparse.ArgumentParser();ap.add_argument('--send',action='store_true');ap.add_argument('--persist',action='store_true');ap.add_argument('--once',action='store_true');ap.add_argument('--transition',action='store_true');args=ap.parse_args()
    if not POLICY['enabled']:return
    if not 1<=len(POLICY['arms'])<=2:raise RuntimeError('NOMBRE_FORMULES_ACTIVES_INVALIDE')
    if args.transition and not (ROOT/'transition.json').exists():transition();checkpoint(args.persist)
    control=read(ROOT/'control.json',{})
    policy_hash=hashlib.sha256(json.dumps(POLICY,sort_keys=True).encode()).hexdigest()
    if control and control['policy_sha256']!=policy_hash:raise RuntimeError('PROTOCOLE_MODIFIE_SANS_NOUVELLE_COHORTE')
    if not control:
        control={'activated_at':now().isoformat(),'policy_sha256':policy_hash,'policy':POLICY,'notifications':{}}
    def save_control():write(ROOT/'control.json',control);checkpoint(args.persist)
    save_control()
    if args.send:
        deliver(control['notifications'].setdefault('activation',{}),
            POLICY['label']+'\nLes anciennes formules sont arrêtées ; historiques conservés.\nFavori PMU à H−10 (tolérance 30 s).\n'+'\n'.join(account_lines())+'\nAucune progression ni arrêt sur gain. Plafond 1 200 €/jour/compte. Données incomplètes ou fenêtre manquée = abstention, sans rattrapage.\nContrôle après 300 courses réglées ET 60 journées actives complètes de la phase courante.\nSIMULATION UNIQUEMENT — aucun pari réel.',save_control)
    duration=90 if os.environ.get('GITHUB_EVENT_NAME')=='push' else 420
    began=time.monotonic();last_programme=0;programme=None;previous_checked=False;last_heartbeat=0
    while True:
        tick=now();day=tick.astimezone(TZ).date().isoformat()
        if time.monotonic()-last_programme>=15:
            try:programme=get(API+tick.astimezone(TZ).strftime('%d%m%Y')+'?specialisation=INTERNET');last_programme=time.monotonic()
            except Exception:
                programme=None;print('::warning::PROGRAMME_INDISPONIBLE',flush=True)
        if programme is not None:process_day(day,programme,args.send,args.persist)
        if not previous_checked:
            # Revisit all days with genuinely pending settlements, not just yesterday.
            for p in sorted(ROOT.glob('20??-??-??/journal.json')):
                ledger=read(p,{})
                if ledger.get('date')!=day and not ledger.get('closed'):
                    try:process_day(ledger['date'],get(API+datetime.fromisoformat(ledger['date']).strftime('%d%m%Y')+'?specialisation=INTERNET'),args.send,args.persist)
                    except Exception:print('::warning::ANCIEN_RESULTAT_EN_ATTENTE',flush=True)
            previous_checked=True
        if time.monotonic()-last_heartbeat>60:
            write(ROOT/'health.json',{'last_tick':now().isoformat(),'programme_available':programme is not None,'version':POLICY['version'],'run_id':os.environ.get('GITHUB_RUN_ID')});checkpoint(args.persist);last_heartbeat=time.monotonic()
            print('HEARTBEAT',now().isoformat(),flush=True)
        if args.once or not 8<=tick.astimezone(TZ).hour<23 or time.monotonic()-began>=duration:break
        time.sleep(10)
    if args.persist:handoff()

if __name__=='__main__':
    try:main()
    except Exception as error:
        print('::error::PROSPECTIVE_FAILURE '+type(error).__name__+(' '+str(error) if isinstance(error,RuntimeError) else ''),flush=True)
        raise SystemExit(1)
