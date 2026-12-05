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
        self.assertEqual(api.call_count, 1)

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
