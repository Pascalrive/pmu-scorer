from datetime import datetime, timedelta
import os
import unittest
from unittest.mock import Mock, patch

from operations import live_relay as relay
from pmu_runtime import date_bilan


class RelayTests(unittest.TestCase):
    now = datetime.fromisoformat('2026-12-05T14:00:00+01:00')

    def programme(self, minutes=20, country='FRA'):
        return {'programme': {'reunions': [{'numOfficiel': 1, 'pays': {'code': country}, 'courses': [{
            'heureDepart': (self.now + timedelta(minutes=minutes)).timestamp()*1000,
            'paris': [{'typePari': m} for m in ('E_TIERCE', 'E_QUINTE_PLUS', 'E_COUPLE_ORDRE')]}]}]}}

    def test_repository_url_has_no_trailing_slash(self):
        response = Mock()
        response.__enter__ = Mock(return_value=response)
        response.__exit__ = Mock(return_value=False)
        with patch.dict(os.environ, {'GITHUB_REPOSITORY': 'owner/repo', 'GH_TOKEN': 'test-token'}), \
             patch.object(relay, 'urlopen', return_value=response) as fetch, \
             patch.object(relay.json, 'load', return_value={'private': False}):
            relay.github('')
            self.assertEqual(fetch.call_args.args[0].full_url, 'https://api.github.com/repos/owner/repo')
            relay.github('actions/workflows/x.yml/runs')
            self.assertEqual(fetch.call_args.args[0].full_url, 'https://api.github.com/repos/owner/repo/actions/workflows/x.yml/runs')

    def test_only_active_accounts_and_useful_windows(self):
        workflows = {w for w, _, _ in relay.targets(self.programme(), self.now)}
        self.assertEqual(workflows, {'comparaison_r1.yml', 'pmu_daily.yml', 'tierce_champ_reduit.yml', 'consensus_pronostics.yml'})
        self.assertEqual(relay.targets(self.programme(120), self.now), [])
        self.assertEqual(relay.targets(self.programme(country='BEL'), self.now), [])

    def test_tony_experiment_end_respected(self):
        with patch.object(relay, 'experiment_open', return_value=False):
            self.assertNotIn('comparaison_r1.yml', [x[0] for x in relay.targets(self.programme(), self.now)])

    def test_postdeparture_only_settlement_targets(self):
        targets = {w for w, _, _ in relay.targets(self.programme(-10), self.now)}
        self.assertNotIn('pmu_daily.yml', targets)
        self.assertIn('tierce_champ_reduit.yml', targets)

    def test_queued_or_running_prevents_dispatch(self):
        for status in relay.ACTIVE:
            api = Mock(return_value={'workflow_runs': [{'id': 42, 'status': status}]})
            self.assertFalse(relay.dispatch_if_ready('x.yml', {}, self.now, api=api))
            self.assertEqual(api.call_count, 1)

    def test_cooldown_and_failed_run_recovery(self):
        runs = [{'id': 42, 'status': 'completed', 'conclusion': 'failure',
                 'created_at': (self.now-timedelta(seconds=60)).isoformat()}]
        self.assertFalse(relay.ready(runs, self.now, 120))
        self.assertTrue(relay.ready(runs, self.now+timedelta(seconds=61), 120))

    def test_self_relay_ignores_only_current_run(self):
        running = {'id': 42, 'status': 'in_progress'}
        api = Mock(return_value={'workflow_runs': [running]})
        self.assertTrue(relay.dispatch_if_ready(relay.SELF, {}, self.now, ignore_id='42', api=api))
        self.assertEqual(api.call_args.args[1], {'ref': 'main', 'inputs': {}})
        api.reset_mock(); api.return_value = {'workflow_runs': [running, {'id': 43, 'status': 'queued'}]}
        self.assertFalse(relay.dispatch_if_ready(relay.SELF, {}, self.now, ignore_id='42', api=api))
        self.assertEqual(api.call_count, 2)

    def test_one_failed_account_does_not_block_others(self):
        with patch.object(relay, 'dispatch_if_ready', side_effect=[RuntimeError('API'), True, True, True]) as dispatch:
            self.assertEqual(relay.tick(self.programme(), self.now), ['comparaison_r1.yml'])
            self.assertEqual(dispatch.call_count, 4)

    def test_window_keeps_future_races_and_stops_after_last(self):
        self.assertTrue(relay.session_open(self.now, self.programme(120)))
        self.assertFalse(relay.session_open(self.now, self.programme(-61)))
        self.assertFalse(relay.session_open(self.now.replace(hour=1)))
        self.assertTrue(relay.session_open(self.now))

    def test_private_repository_refuses_execution(self):
        with patch.object(relay, 'github', return_value={'private': True}), patch.object(relay, 'tick') as tick:
            with self.assertRaisesRegex(RuntimeError, 'Public repository'):
                relay.main()
            tick.assert_not_called()

    def test_bounded_session_hands_off_once(self):
        response = Mock()
        response.__enter__ = Mock(return_value=response)
        response.__exit__ = Mock(return_value=False)
        with patch.object(relay, 'github', return_value={'private': False}), \
             patch.object(relay, 'datetime') as clock, \
             patch.object(relay, 'urlopen', return_value=response), \
             patch.object(relay.json, 'load', return_value=self.programme()), \
             patch.object(relay.time, 'monotonic', side_effect=[0, 0, 480]), \
             patch.object(relay.time, 'sleep') as sleep, \
             patch.object(relay, 'tick') as tick, \
             patch.object(relay, 'dispatch_if_ready') as dispatch:
            clock.now.return_value = self.now
            relay.main()
            self.assertEqual(tick.call_count, 2)
            sleep.assert_called_once_with(60)
            dispatch.assert_called_once()
            self.assertEqual(dispatch.call_args.args[0], relay.SELF)

    def test_morning_initializes_without_a_nearby_race(self):
        now = self.now.replace(hour=9)
        choices = relay.initial_targets(self.programme(120), now)
        self.assertIn(('pmu_daily.yml', {'job': 'scorer'}, 3600), choices)
        self.assertIn(('comparaison_r1.yml', {}, 3600), choices)
        self.assertIn(('consensus_pronostics.yml', {}, 3600), choices)
        self.assertFalse(any('tony_artillan_' in w for w, _, _ in choices))
        self.assertEqual(relay.initial_targets(self.programme(), now.replace(hour=3)), [])

    def test_morning_and_live_control_do_not_dispatch_same_workflow_twice(self):
        now = self.now.replace(hour=9)
        with patch.object(relay, 'targets', return_value=[('pmu_daily.yml', {'job':'notifier'},120)]), \
             patch.object(relay, 'dispatch_if_ready') as dispatch:
            relay.tick(self.programme(), now)
            pmu = [c for c in dispatch.call_args_list if c.args[0] == 'pmu_daily.yml']
            self.assertEqual(len(pmu), 1)
            self.assertEqual(pmu[0].args[1], {'job':'notifier'})

    def test_verification_push_does_not_replace_morning_collection(self):
        run = {'id':1, 'event':'push', 'status':'completed', 'created_at':self.now.isoformat()}
        api = Mock(return_value={'workflow_runs':[run]})
        self.assertTrue(relay.dispatch_if_ready('pmu_daily.yml', {'job':'scorer'}, self.now, 3600, api=api))
        run['status'] = 'in_progress'
        self.assertFalse(relay.dispatch_if_ready('pmu_daily.yml', {'job':'scorer'}, self.now, 3600, api=api))

    def test_overnight_watch_does_not_collect_or_stop_the_chain(self):
        night = self.now.replace(hour=2)
        with patch.object(relay, 'github', return_value={'private': False}), \
             patch.object(relay, 'datetime') as clock, \
             patch.object(relay, 'urlopen') as fetch, \
             patch.object(relay.time, 'monotonic', side_effect=[0,480]), \
             patch.object(relay, 'tick') as tick, \
             patch.object(relay, 'dispatch_if_ready') as dispatch:
            clock.now.return_value = night
            relay.main()
            fetch.assert_not_called(); tick.assert_not_called()
            dispatch.assert_called_once()

    def test_date_rollover_fetches_the_new_day_programme(self):
        tomorrow = (self.now + timedelta(days=1)).replace(hour=8)
        response = Mock(); response.__enter__ = Mock(return_value=response); response.__exit__ = Mock(return_value=False)
        with patch.object(relay, 'github', return_value={'private': False}), \
             patch.object(relay, 'datetime') as clock, \
             patch.object(relay, 'urlopen', return_value=response) as fetch, \
             patch.object(relay.json, 'load', return_value=self.programme()), \
             patch.object(relay.time, 'monotonic', side_effect=[0,480]), \
             patch.object(relay, 'dispatch_if_ready') as dispatch:
            clock.now.side_effect = [self.now.replace(hour=23), tomorrow, tomorrow]
            relay.main()
            self.assertTrue(fetch.call_args.args[0].endswith('06122026'))
            dispatch.assert_called_once()

    def test_closed_meeting_keeps_the_overnight_handoff(self):
        response = Mock(); response.__enter__ = Mock(return_value=response); response.__exit__ = Mock(return_value=False)
        with patch.object(relay, 'github', return_value={'private': False}), \
             patch.object(relay, 'datetime') as clock, \
             patch.object(relay, 'urlopen', return_value=response), \
             patch.object(relay.json, 'load', return_value=self.programme(-120)), \
             patch.object(relay.time, 'monotonic', side_effect=[0,480]), \
             patch.object(relay, 'tick') as tick, \
             patch.object(relay, 'dispatch_if_ready') as dispatch:
            clock.now.return_value = self.now
            relay.main()
            tick.assert_not_called(); dispatch.assert_called_once()

    def test_recovery_restarts_cancelled_or_failed_session(self):
        for conclusion in ('cancelled', 'failure', 'timed_out', 'success'):
            api = Mock(side_effect=[{'private':False}, {'state':'active'},
                       {'workflow_runs':[{'id':1,'status':'completed','conclusion':conclusion}]}, {'workflow_runs':[]}, None])
            self.assertTrue(relay.recover(api, self.now))
            self.assertEqual(api.call_args.args[1], {'ref':'main','inputs':{}})

    def test_recovery_respects_running_session_and_explicit_disable(self):
        api = Mock(side_effect=[{'private':False}, {'state':'active'},
                   {'workflow_runs':[{'id':1,'status':'queued'}]}, {'workflow_runs':[]}])
        self.assertFalse(relay.recover(api, self.now)); self.assertEqual(api.call_count,4)
        api = Mock(side_effect=[{'private':False}, {'state':'disabled_manually'}])
        self.assertFalse(relay.recover(api, self.now)); self.assertEqual(api.call_count,2)

    def test_recovery_refuses_private_repository(self):
        api = Mock(return_value={'private':True})
        with self.assertRaises(RuntimeError): relay.recover(api, self.now)
        self.assertEqual(api.call_count,1)

    def test_old_queue_hidden_by_recent_runs_is_cancelled_then_replaced(self):
        old = {'id': 7, 'status': 'queued', 'created_at': (self.now-timedelta(days=4)).isoformat()}
        done = dict(old, status='completed', conclusion='cancelled')
        replies = [{'workflow_runs':[{'id':9,'status':'completed'}]},
                   {'workflow_runs':[old]}, old, None, done, None]
        api = Mock(side_effect=replies)
        self.assertTrue(relay.dispatch_if_ready(relay.SELF, {}, self.now, api=api))
        self.assertIn(unittest.mock.call('actions/runs/7/cancel', {}), api.call_args_list)
        self.assertEqual(api.call_args.args[0], f'actions/workflows/{relay.SELF}/dispatches')

    def test_stale_queue_that_started_is_never_cancelled(self):
        old = {'id':7,'status':'queued','created_at':(self.now-timedelta(hours=1)).isoformat()}
        api = Mock(side_effect=[{'workflow_runs':[]},{'workflow_runs':[old]},dict(old,status='in_progress')])
        self.assertFalse(relay.dispatch_if_ready(relay.SELF, {}, self.now, api=api))
        self.assertFalse(any(c.args[0].endswith('/cancel') for c in api.call_args_list))

    def test_unconfirmed_cancel_fails_closed(self):
        old = {'id':7,'status':'queued','created_at':(self.now-timedelta(hours=1)).isoformat()}
        api = Mock(side_effect=[{'workflow_runs':[]},{'workflow_runs':[old]},old,None]+[old]*4)
        with patch.object(relay.time,'sleep'), self.assertRaisesRegex(RuntimeError,'not confirmed'):
            relay.dispatch_if_ready(relay.SELF, {}, self.now, api=api)
        self.assertFalse(any(c.args[0].endswith('/dispatches') for c in api.call_args_list))

    def test_stale_queue_never_cancels_other_programmes(self):
        old = {'id':7,'status':'queued','created_at':(self.now-timedelta(days=4)).isoformat()}
        api = Mock(return_value={'workflow_runs':[old]})
        self.assertFalse(relay.dispatch_if_ready('pmu_daily.yml', {}, self.now, api=api))
        self.assertEqual(api.call_count,1)

    def test_recent_unknown_time_and_current_queue_preserved(self):
        for run in [{'id':7,'status':'queued'},
                    {'id':7,'status':'queued','created_at':self.now.isoformat()},
                    {'id':7,'status':'in_progress','created_at':(self.now-timedelta(days=4)).isoformat()}]:
            self.assertFalse(relay.stale_relay(run,self.now))
        old={'id':7,'status':'queued','created_at':(self.now-timedelta(days=4)).isoformat()}
        self.assertFalse(relay.stale_relay(old,self.now,ignore_id='7'))

    def test_queue_pagination(self):
        page=[{'id':n,'status':'queued'} for n in range(100)]
        api=Mock(side_effect=[{'workflow_runs':page},{'workflow_runs':[{'id':101,'status':'queued'}]}])
        self.assertEqual(len(relay.relay_queue(api)),101)
        self.assertIn('page=2',api.call_args.args[0])

    def test_cancel_http_202_and_dispatch_http_204(self):
        response=Mock();response.__enter__=Mock(return_value=response);response.__exit__=Mock(return_value=False)
        with patch.dict(os.environ,{'GITHUB_REPOSITORY':'owner/repo','GH_TOKEN':'test'}), patch.object(relay,'urlopen',return_value=response):
            response.status=202
            relay.github('actions/runs/7/cancel',{})
            with self.assertRaises(RuntimeError):relay.github('actions/workflows/x.yml/dispatches',{})
            response.status=204
            relay.github('actions/workflows/x.yml/dispatches',{})


    def test_jobless_old_409_ghost_is_quarantined_without_claiming_cancel(self):
        from urllib.error import HTTPError
        old={'id':7,'status':'queued','created_at':(self.now-timedelta(days=4)).isoformat()}
        conflict=lambda: HTTPError('https://api.github.com',409,'Conflict',{},None)
        api=Mock(side_effect=[{'workflow_runs':[]},{'workflow_runs':[old]},old,
                             conflict(),old,conflict(),old,{'total_count':0,'jobs':[]},None])
        self.assertTrue(relay.dispatch_if_ready(relay.SELF, {}, self.now, api=api))
        self.assertIn(unittest.mock.call('actions/runs/7/force-cancel',{}),api.call_args_list)

    def test_cancel_conflict_with_actual_job_does_not_dispatch(self):
        from urllib.error import HTTPError
        old={'id':7,'status':'queued','created_at':(self.now-timedelta(days=4)).isoformat()}
        conflict=lambda: HTTPError('https://api.github.com',409,'Conflict',{},None)
        api=Mock(side_effect=[{'workflow_runs':[]},{'workflow_runs':[old]},old,
                             conflict(),old,conflict(),old,{'total_count':1,'jobs':[{'status':'queued'}]}])
        with self.assertRaisesRegex(RuntimeError,'without proof'):
            relay.dispatch_if_ready(relay.SELF, {}, self.now, api=api)
        self.assertFalse(any(c.args[0].endswith('/dispatches') for c in api.call_args_list))

    def test_force_cancel_is_verified(self):
        from urllib.error import HTTPError
        old={'id':7,'status':'queued','created_at':(self.now-timedelta(hours=2)).isoformat()}
        api=Mock(side_effect=[{'workflow_runs':[]},{'workflow_runs':[old]},old,
                             HTTPError('https://api.github.com',409,'Conflict',{},None),old,None,
                             dict(old,status='completed'),None])
        self.assertTrue(relay.dispatch_if_ready(relay.SELF, {}, self.now, api=api))

    def test_auth_failure_does_not_quarantine(self):
        from urllib.error import HTTPError
        old={'id':7,'status':'queued','created_at':(self.now-timedelta(days=4)).isoformat()}
        api=Mock(side_effect=[{'workflow_runs':[]},{'workflow_runs':[old]},old,
                             HTTPError('https://api.github.com',403,'Forbidden',{},None)])
        with self.assertRaises(HTTPError):relay.dispatch_if_ready(relay.SELF, {}, self.now, api=api)
        self.assertEqual(api.call_count,4)

    def test_conflict_after_job_started_preserves_it(self):
        from urllib.error import HTTPError
        old={'id':7,'status':'queued','created_at':(self.now-timedelta(days=4)).isoformat()}
        api=Mock(side_effect=[{'workflow_runs':[]},{'workflow_runs':[old]},old,
                             HTTPError('https://api.github.com',409,'Conflict',{},None),dict(old,status='in_progress')])
        self.assertFalse(relay.dispatch_if_ready(relay.SELF, {}, self.now, api=api))



class NightlyDateTests(unittest.TestCase):
    def test_midnight_delay_and_same_evening_use_same_date(self):
        for value in ('2026-12-04T20:45:00+00:00', '2026-12-05T02:34:00+00:00'):
            self.assertEqual(date_bilan(datetime.fromisoformat(value), nightly=True), '20261204')

    def test_rerun_uses_original_creation_and_explicit_date_wins(self):
        later = datetime.fromisoformat('2026-12-08T16:00:00+00:00')
        self.assertEqual(date_bilan(later, nightly=True, scheduled_at='2026-12-05T02:34:00Z'), '20261204')
        self.assertEqual(date_bilan(later, '20261201', nightly=True), '20261201')
        self.assertEqual(date_bilan(later), '20261208')

    def test_nightly_dst_and_year_boundary(self):
        for value, expected in [('2027-01-01T03:00:00Z', '20261231'),
                                ('2026-10-25T03:00:00Z', '20261024'),
                                ('2026-03-29T03:00:00Z', '20260328')]:
            self.assertEqual(date_bilan(datetime.fromisoformat(value), nightly=True), expected)
