import copy
import os
import io
import json
from datetime import datetime, timedelta, timezone
from pathlib import Path
from tempfile import TemporaryDirectory
import unittest
from unittest.mock import patch
from prospectif_fixe.model import POLICY, confirmed, readiness, select, settle, totals
from prospectif_fixe import run
from pmu_data_quality import citation_counts, label_scores, mask_unknown_aptitudes

T=datetime(2026,12,19,12,0,tzinfo=timezone.utc)

def fixture():
    course={'heureDepart':int((T+timedelta(minutes=10)).timestamp()*1000),'numOrdre':1,'libelle':'TEST',
            'nombreDeclaresPartants':4,'paris':[{'typePari':m,'enVente':True} for m in ['E_SIMPLE_GAGNANT','E_SIMPLE_PLACE']]}
    horses=[{'numPmu':n,'nom':'CHEVAL '+str(n),'statut':'PARTANT','musique':'1a2a3a',
             'dernierRapportDirect':{'numPmu1':n,'typePari':'SIMPLE_GAGNANT','typeRapport':'DIRECT','rapport':float(n+1), 'dateRapport':int(T.timestamp()*1000)}} for n in range(1,5)]
    return course,{'participants':horses}

def record():
    c,p=fixture();s,_=select(c,p,T,T+timedelta(seconds=5))
    return {'date':'2026-12-19','id':'R1C1','title':'TEST','departure':(T+timedelta(minutes=10)).isoformat(),
            'frozen_at':(T+timedelta(seconds=5)).isoformat(),'selection':s,'arms':copy.deepcopy(POLICY['arms']),
            'delivery':'SENT','receipt':{'message_id':1,'date':int(T.timestamp()+10)}}

def result_fixture():
    c,p=fixture();c.update(arriveeDefinitive=True,ordreArrivee=[[1],[2],[3],[4]])
    for i,h in enumerate(p['participants'],1):h['ordreArrivee']=i
    reports=[{'typePari':'E_SIMPLE_GAGNANT','rapports':[{'combinaison':'1','dividendePourUnEuro':250}]},
             {'typePari':'E_SIMPLE_PLACE','rapports':[{'combinaison':'1','dividendePourUnEuro':150},{'combinaison':'2','dividendePourUnEuro':130}]}]
    return c,p,reports

class SelectionTests(unittest.TestCase):
    def test_choice_is_market_favorite(self):
        c,p=fixture();s,e=select(c,p,T,T+timedelta(seconds=10));self.assertIsNone(e);self.assertEqual(s['number'],1)
    def test_equal_odds_use_number(self):
        c,p=fixture();p['participants'][1]['dernierRapportDirect']['rapport']=2
        p['participants'].reverse();self.assertEqual(select(c,p,T,T)[0]['number'],1)
    def test_window_no_early_late_or_long_capture(self):
        for start,end in [(-1,0),(0,31),(40,41)]:
            c,p=fixture();self.assertEqual(select(c,p,T+timedelta(seconds=start),T+timedelta(seconds=end))[1],'FENETRE_H10_MANQUEE')
    def test_incomplete_runners_abstain(self):
        c,p=fixture();p['participants'].pop();self.assertEqual(select(c,p,T,T)[1],'LISTE_PARTICIPANTS_INCOMPLETE')
    def test_stale_or_future_quote_abstain(self):
        for offset in [-121,1]:
            c,p=fixture();p['participants'][1]['dernierRapportDirect']['dateRapport']=int((T+timedelta(seconds=offset)).timestamp()*1000)
            self.assertEqual(select(c,p,T,T)[1],'COTES_TROP_ANCIENNES_OU_FUTURES')
    def test_missing_quote_any_horse_abstains(self):
        c,p=fixture();p['participants'][-1].pop('dernierRapportDirect');self.assertEqual(select(c,p,T,T)[1],'COTES_DIRECTES_INCOMPLETES')
    def test_quote_identity_checked(self):
        c,p=fixture();p['participants'][0]['dernierRapportDirect']['numPmu1']=99;self.assertIsNone(select(c,p,T,T)[0])
    def test_past_result_never_selected(self):
        c,p=fixture();p['participants'][0]['ordreArrivee']=1;self.assertIsNone(select(c,p,T,T)[0])
    def test_both_markets_required(self):
        c,p=fixture();c['paris'][1]['enVente']=False;self.assertEqual(select(c,p,T,T)[1],'SG_OU_SP_INDISPONIBLE')
    def test_unknown_aptitudes_and_probability_stay_null(self):
        c,p=fixture();q=select(c,p,T,T)[0]['quality'];self.assertIsNone(q['win_probability']);self.assertIsNone(q['terrain_aptitude'])

class ReceiptTests(unittest.TestCase):
    def test_checkpoint_precedes_send_and_post_receipt(self):
        r=record();r.pop('delivery');r.pop('receipt');events=[]
        def save():events.append(('save',r['delivery']))
        def sender(text):events.append(('send',r['delivery']));return {'message_id':2,'date':int(T.timestamp()+10)}
        run.deliver(r,'test',save,sender=sender,clock=lambda:T+timedelta(seconds=8),is_bet=True)
        self.assertEqual(events,[('save','PENDING'),('send','PENDING'),('save','SENT')]);self.assertTrue(confirmed(r))
    def test_no_send_after_failed_archive(self):
        r=record();r.pop('delivery');sender=[]
        with self.assertRaises(RuntimeError):run.deliver(r,'x',lambda:(_ for _ in ()).throw(RuntimeError()),sender=lambda x:sender.append(x))
        self.assertFalse(sender)
    def test_ambiguous_never_retried(self):
        r=record();r.pop('delivery');n=[]
        def sender(text):n.append(1);raise TimeoutError()
        for _ in range(2):run.deliver(r,'x',lambda:None,sender=sender)
        self.assertEqual(len(n),1);self.assertEqual(r['delivery'],'UNCERTAIN');self.assertFalse(confirmed(r))
    def test_late_receipt_excluded(self):
        r=record();r['receipt']['date']=int((T+timedelta(minutes=10)).timestamp());self.assertFalse(confirmed(r));self.assertEqual(totals([r],'SG')['engaged_cents'],0)
    def test_no_receipt_means_no_commitment(self):
        r=record();r.pop('receipt');self.assertEqual(totals([r],'SP')['engaged_cents'],0)

class SettlementTests(unittest.TestCase):
    def test_same_total_stake_all_arms_and_correct_mixed(self):
        c,p,reports=result_fixture();result=settle(record(),c,p,reports)
        self.assertEqual({a:v['stake_cents'] for a,v in result['arms'].items()},{'SG':10000,'SP':10000,'MIXTE':10000})
        self.assertEqual(result['arms']['SG']['return_cents'],25000);self.assertEqual(result['arms']['SP']['return_cents'],15000);self.assertEqual(result['arms']['MIXTE']['return_cents'],20000)
    def test_missing_one_report_blocks_all(self):
        c,p,reports=result_fixture();self.assertIsNone(settle(record(),c,p,reports[:1]))
    def test_empty_report_not_loss(self):
        c,p,reports=result_fixture();reports[0]['rapports']=[];self.assertIsNone(settle(record(),c,p,reports))
    def test_provisional_arrival_not_settled(self):
        c,p,reports=result_fixture();c['arriveeDefinitive']=False;self.assertIsNone(settle(record(),c,p,reports))
    def test_nonstarter_refund_without_replacement(self):
        c,p,reports=result_fixture();p['participants'][0]['statut']='NON_PARTANT';result=settle(record(),c,p,reports)
        self.assertTrue(all(v['return_cents']==10000 for v in result['arms'].values()))
    def test_cancelled_market_refund_without_arrival(self):
        c,p,reports=result_fixture();c.pop('ordreArrivee');c['arriveeDefinitive']=False
        for m in reports:m.update(rembourse=True,rapports=[])
        result=settle(record(),c,p,reports);self.assertEqual(result['arms']['MIXTE']['net_cents'],0)
    def test_name_mismatch_pending(self):
        c,p,reports=result_fixture();p['participants'][0]['nom']='AUTRE';self.assertIsNone(settle(record(),c,p,reports))
    def test_settlement_uses_SP_report_not_three_places(self):
        c,p,reports=result_fixture();r=record();r['selection'].update(number=3,name='CHEVAL 3');a=settle(r,c,p,reports);self.assertEqual(a['arms']['SP']['return_cents'],0)
    def test_drawdown_pending_and_no_sum_of_arms(self):
        r=record();c,p,rep=result_fixture();r['result']=settle(r,c,p,rep)
        loser=copy.deepcopy(r);loser['id']='R1C2';loser['departure']=(T+timedelta(minutes=40)).isoformat()
        for a in loser['result']['arms'].values():a['return_cents']=0;a['net_cents']=-a['stake_cents']
        pending=record();pending['id']='R1C3';t=totals([r,loser,pending],'SG')
        self.assertEqual(t['engaged_cents'],30000);self.assertEqual(t['settled_stake_cents'],20000);self.assertEqual(t['net_cents'],5000);self.assertEqual(t['max_drawdown_cents'],10000);self.assertEqual(t['pending'],1)
    def test_readiness_both_thresholds_and_full_coverage(self):
        policy={**POLICY,'minimum_settled_races':2,'minimum_complete_active_days':2};r=record();r['result']=settle(r,*result_fixture())
        one={'closed':True,'coverage_complete':True,'races':{'1':r,'2':r}}
        self.assertFalse(readiness([one],policy)['ready'])
        other=copy.deepcopy(one);other['coverage_complete']=False;self.assertFalse(readiness([one,other],policy)['ready'])
        other['coverage_complete']=True;self.assertTrue(readiness([one,other],policy)['ready'])

class QualityAndIntegration(unittest.TestCase):
    def test_actual_pmu_internet_odds_market_code(self):
        c,p=fixture()
        for h in p['participants']:h['dernierRapportDirect']['typePari']='E_SIMPLE_GAGNANT'
        selection,reason=select(c,p,T,T+timedelta(seconds=5))
        self.assertIsNone(reason);self.assertEqual(selection['number'],1)

    def test_only_old_empty_409_queue_is_nonexecuting(self):
        d={'status':'queued','created_at':(T-timedelta(days=2)).isoformat()};jobs={'total_count':0,'jobs':[]}
        with patch.object(run,'now',lambda:T):
            self.assertTrue(run.stale_empty_run(d,jobs,409))
            self.assertFalse(run.stale_empty_run(d,jobs,403))
            self.assertFalse(run.stale_empty_run({**d,'status':'in_progress'},jobs,409))
            self.assertFalse(run.stale_empty_run(d,{'total_count':1,'jobs':[{}]},409))
            self.assertFalse(run.stale_empty_run({**d,'created_at':T.isoformat()},jobs,409))

    def test_github_repository_url_has_no_trailing_slash(self):
        response=io.BytesIO(b'{"private":false}');response.status=200
        with patch.dict(os.environ,{'GITHUB_REPOSITORY':'Pascalrive/pmu-scorer','GH_TOKEN':'test'}),patch.object(run,'urlopen',return_value=response) as call:
            self.assertFalse(run.github('')['private'])
            self.assertEqual(call.call_args.args[0].full_url,'https://api.github.com/repos/Pascalrive/pmu-scorer')

    def test_citations_deduplicate_and_cannot_exceed_denominator(self):
        mapping,count,cites=citation_counts({'A':['Geny','genybet',' GENY ','Canalturf'],'B':['ZEturf']},1)
        self.assertEqual(cites['A'],2);self.assertEqual(count,3);self.assertTrue(all(n<=count for n in cites.values()))
    def test_score_is_not_probability(self):
        x=label_scores([{'score_total':80},{'score_total':20}]);self.assertEqual(x[0]['part_score_pct'],80);self.assertIsNone(x[0]['probabilite'])
    def test_unknown_data_not_neutral_fact(self):
        x=mask_unknown_aptitudes({'score_terrain':50},[]);self.assertIsNone(x['score_terrain'])
    def test_missed_course_is_abstention_not_bet(self):
        c,p=fixture();c['numReunion']=1;programme={'programme':{'reunions':[{'numOfficiel':1,'pays':{'code':'FRA'},'courses':[c]}]}}
        with TemporaryDirectory() as tmp,patch.object(run,'ROOT',Path(tmp)),patch.object(run,'now',lambda:T+timedelta(seconds=31)):
            run.process_day('2026-12-19',programme,False,False)
            ledger=json.loads((Path(tmp)/'2026-12-19/journal.json').read_text());r=ledger['races']['R1C1'];self.assertEqual(r['reason'],'FENETRE_H10_MANQUEE');self.assertNotIn('selection',r);self.assertFalse(ledger['coverage_complete'])
    def test_shared_daily_budget_blocks_all_arms(self):
        c,p=fixture();c['numReunion']=1
        programme={'programme':{'reunions':[{'numOfficiel':1,'pays':{'code':'FRA'},'courses':[c]}]}}
        with TemporaryDirectory() as tmp,patch.object(run,'ROOT',Path(tmp)),patch.object(run,'now',lambda:T+timedelta(seconds=5)),patch.object(run,'get',side_effect=[p,c]):
            previous={f'R1C{i}':{**record(),'id':f'R1C{i}','status':'FIGE','delivery':'UNCERTAIN'} for i in range(2,14)}
            run.write(Path(tmp)/'2026-12-19/journal.json',{'date':'2026-12-19','races':previous,'notifications':{}})
            run.process_day('2026-12-19',programme,False,False)
            r=json.loads((Path(tmp)/'2026-12-19/journal.json').read_text())['races']['R1C1']
            self.assertEqual(r['reason'],'PLAFOND_QUOTIDIEN');self.assertNotIn('selection',r)

    def test_frozen_selection_never_changes_on_retry(self):
        c,p=fixture();c['numReunion']=1;programme={'programme':{'reunions':[{'numOfficiel':1,'pays':{'code':'FRA'},'courses':[c]}]}}
        with TemporaryDirectory() as tmp,patch.object(run,'ROOT',Path(tmp)),patch.object(run,'now',lambda:T+timedelta(seconds=5)),patch.object(run,'get',side_effect=[p,c]) as getter:
            run.process_day('2026-12-19',programme,False,False);run.process_day('2026-12-19',programme,False,False)
            self.assertEqual(getter.call_count,2)
            r=json.loads((Path(tmp)/'2026-12-19/journal.json').read_text())['races']['R1C1'];self.assertEqual(r['selection']['number'],1);self.assertEqual(r['delivery'],'DRY_RUN');self.assertFalse(confirmed(r))

if __name__=='__main__':unittest.main()
