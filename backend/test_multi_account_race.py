"""Offline 0.00-CU unit tests for concurrent multi-account GPU racing and zero-ghost-billing guarantees."""
import asyncio
import json
import os
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

import httpx

if 'DRAWING_DATA' not in os.environ:
    os.environ['DRAWING_DATA'] = tempfile.mkdtemp(prefix='drawing-test-race-')

from . import main
from .auth import Auth
from .cu_accounting import CuLedger
from .database import Database
from .drive import Drive
from .llm_runtime import LlmRuntime
from .oauth_flow import OAuthFlowManager
from .runtime import (
    DUPLICATE_RACE_ACCOUNT_MSG,
    Runtime,
    TunnelRequestError,
    normalize_race_targets,
    normalize_start_policy,
)


def _write_colab_cred(root: Path, account_id: str = 'default', email: str = '') -> Path:
    fname = 'colab.json' if account_id == 'default' else f'colab-{account_id}.json'
    target = root / fname
    target.write_text(
        json.dumps({
            'client_id': f'cid-{account_id}',
            'client_secret': f'sec-{account_id}',
            'refresh_token': f'1//ref-{account_id}',
            'access_token': f'ya29.tok-{account_id}',
            'expires_at': 9999999999,
            'account_email': email or f'{account_id}@example.com',
        }),
        encoding='utf-8',
    )
    return target


class MultiAccountGpuRaceTests(unittest.IsolatedAsyncioTestCase):
    def _setup_runtime(self, root: Path, accounts=('acc1', 'acc2')):
        base_cred = _write_colab_cred(root, 'default')
        for aid in accounts:
            if aid != 'default':
                _write_colab_cred(root, aid)
        ledger = CuLedger(root / 'cu_ledger.json')
        events = []
        settings_fn = lambda: {
            'colab_credentials_file': str(base_cred),
            'mode': 'temporary',
            'active_colab_account': 'default',
            'colab_accounts': [{'id': aid, 'label': f'账号-{aid}'} for aid in accounts],
        }
        rt = Runtime(
            settings_fn,
            lambda ev, payload: events.append((ev, dict(payload))),
            cu_ledger=ledger,
            scope='image',
        )
        rt.path = root / 'runtime.json'
        rt._min_retry_interval = 0.0
        rt._jitter_fn = lambda a, b: 0.0
        sleeps = []

        async def fast_sleep(sec):
            sleeps.append(sec)
            await asyncio.sleep(0)

        rt._sleep = fast_sleep
        return rt, ledger, events, sleeps, settings_fn

    def _wire_comfy_ready(self, rt: Runtime, reported_gpu: str = 'NVIDIA G4'):
        async def fake_execute(code, timeout=120, *, activity=True, interrupt_on_timeout=True, on_line=None):
            if 'DRAWING_READY:' in code:
                return {
                    'stdout': 'DRAWING_READY:' + json.dumps({'comfy': True, 'gpu': reported_gpu}) + '\n',
                    'stderr': '',
                    'executionError': None,
                }
            return {'stdout': 'OK\n', 'stderr': '', 'executionError': None}

        rt.execute = fake_execute

    def test_policy_and_race_target_validation_rejects_duplicate_accounts_and_cpu(self):
        targets = normalize_race_targets(
            [
                {'account_id': 'acc1', 'gpu': 'a100', 'high_ram': True},
                {'account_id': 'acc2', 'gpus': ['g4', 'l4'], 'high_ram': True},
            ]
        )
        self.assertEqual(targets[0], {'account_id': 'acc1', 'gpu': 'A100', 'gpus': ['A100'], 'high_ram': True})
        self.assertEqual(targets[1], {'account_id': 'acc2', 'gpu': 'G4', 'gpus': ['G4', 'L4'], 'high_ram': True})

        # Single fixed-high-ram GPU automatically normalizes high_ram -> False
        fixed = normalize_race_targets([{'account_id': 'acc1', 'gpu': 'G4', 'high_ram': True}])
        self.assertFalse(fixed[0]['high_ram'])

        # Duplicate account_id MUST be rejected to prevent 429 burst throttling
        with self.assertRaises(ValueError) as ctx:
            normalize_start_policy(
                'A100',
                gpu_strategy='race',
                race_targets=[
                    {'account_id': 'acc1', 'gpu': 'A100'},
                    {'account_id': 'acc1', 'gpu': 'G4'},
                ],
            )
        self.assertEqual(str(ctx.exception), DUPLICATE_RACE_ACCOUNT_MSG)

        # CPU mixed into GPU race targets must be rejected
        with self.assertRaises(ValueError):
            normalize_race_targets([{'account_id': 'acc1', 'gpus': ['A100', 'CPU']}])

    async def test_unconfigured_account_rejected_in_reserve_start_before_spawning(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            base_cred = _write_colab_cred(root, 'default')
            _write_colab_cred(root, 'acc1')
            # Note: acc_missing has NO credential file on disk and no test tunnel override!
            rt = Runtime(lambda: {'colab_credentials_file': str(base_cred), 'mode': 'temporary'})
            rt.path = root / 'runtime.json'
            with self.assertRaises(ValueError) as ctx:
                rt.reserve_start(
                    'A100',
                    'temporary',
                    gpu_strategy='race',
                    race_targets=[
                        {'account_id': 'acc1', 'gpu': 'A100'},
                        {'account_id': 'acc_missing', 'gpu': 'G4'},
                    ],
                )
            self.assertIn('acc_missing', str(ctx.exception))
            self.assertEqual(rt.handle.get('state'), 'off')

    async def test_scenario_a_staggered_first_hit_cancels_waiting_sibling_and_boots_winner(self):
        """Scenario A: acc1 (A100) hits NO_RUNTIMES & waits; acc2 (G4) succeeds -> acc1 cancelled immediately."""
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            rt, ledger, _, _, _ = self._setup_runtime(root, accounts=('acc1', 'acc2'))
            self._wire_comfy_ready(rt, 'NVIDIA G4')

            acc1_waiting = asyncio.Event()
            assign_posts = {'acc1': 0, 'acc2': 0}
            live_by_acc = {'acc1': [], 'acc2': []}
            unassigned = []

            async def slow_sleep_for_waiting(_sec):
                acc1_waiting.set()
                await asyncio.sleep(60)

            rt._sleep = slow_sleep_for_waiting

            async def fake_tun(method, path, params=None, headers=None, account_id=None):
                aid = account_id or 'default'
                if path == '/tun/m/ccu-info':
                    return {
                        'currentBalance': 120.0 if aid == 'acc1' else 85.0,
                        'consumptionRateHourly': 0.0,
                        'assignmentsCount': len(live_by_acc[aid]),
                        'eligibleGpus': ['A100', 'G4', 'L4'],
                    }
                if path == '/tun/m/assignments':
                    return list(live_by_acc[aid])
                if path == '/tun/m/assign':
                    if method == 'GET':
                        if aid == 'acc2':
                            # Wait until acc1 has entered waiting_for_capacity after NO_RUNTIMES
                            await asyncio.wait_for(acc1_waiting.wait(), timeout=2.0)
                        return {'token': f'tok-{aid}'}
                    assign_posts[aid] += 1
                    if aid == 'acc1':
                        return {'outcome': 'NO_RUNTIMES'}
                    row = {
                        'endpoint': 'ep-g4-acc2',
                        'runtimeProxyInfo': {
                            'url': 'https://proxy-acc2.example',
                            'token': 'ptok-acc2',
                            'tokenExpiresInSeconds': 3600,
                        },
                    }
                    live_by_acc['acc2'].append(row)
                    return row
                if path.startswith('/tun/m/unassign/'):
                    ep = path.rsplit('/', 1)[-1]
                    if method == 'GET':
                        return {'token': f'unassign-tok-{aid}'}
                    unassigned.append((aid, ep))
                    live_by_acc[aid] = [r for r in live_by_acc[aid] if r['endpoint'] != ep]
                    return {}
                raise AssertionError(f'Unexpected {method} {path} on {aid}')

            rt._tun = fake_tun
            res = await rt.start(
                gpu='A100',
                mode='temporary',
                gpu_strategy='race',
                race_targets=[
                    {'account_id': 'acc1', 'gpu': 'A100', 'high_ram': True},
                    {'account_id': 'acc2', 'gpu': 'G4'},
                ],
                auto_retry=True,
                max_retries=10,
                retry_interval=25.0,
            )

            self.assertEqual(res['state'], 'ready')
            self.assertEqual(res['winning_account'], 'acc2')
            self.assertEqual(res['winning_gpu'], 'G4')
            self.assertEqual(res['colab_account'], 'acc2')
            self.assertEqual(res['gpu'], 'G4')
            self.assertEqual(rt.handle['endpoint'], 'ep-g4-acc2')
            # acc1 tried once, entered waiting, and was immediately cancelled without a 2nd POST!
            self.assertEqual(assign_posts, {'acc1': 1, 'acc2': 1})
            by_acc = {r['account_id']: r for r in res['race_status']}
            self.assertEqual(by_acc['acc2']['state'], 'won')
            self.assertEqual(by_acc['acc1']['state'], 'cancelled')
            # CU Ledger bound to winning account acc2
            self.assertEqual(ledger.data['scopes']['image']['active_session']['account_id'], 'acc2')

            # Stopping runtime later must unassign ep-g4-acc2 specifically on acc2!
            stopped = await rt.stop(reason='测试关机')
            self.assertEqual(stopped['state'], 'off')
            self.assertEqual(unassigned, [('acc2', 'ep-g4-acc2')])
            self.assertEqual(live_by_acc, {'acc1': [], 'acc2': []})

    async def test_scenario_b_simultaneous_assign_hit_automatically_releases_loser_zero_ghost_billing(self):
        """Scenario B: acc1 (A100) and acc2 (G4) both receive assigned endpoints in the same tick -> loser unassigned!"""
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            rt, _, _, _, _ = self._setup_runtime(root, accounts=('acc1', 'acc2'))
            self._wire_comfy_ready(rt, 'NVIDIA GPU')

            both_in_post = asyncio.Event()
            in_post_count = 0
            live_by_acc = {'acc1': [], 'acc2': []}
            unassign_calls = []

            async def fake_tun(method, path, params=None, headers=None, account_id=None):
                nonlocal in_post_count
                aid = account_id or 'default'
                if path == '/tun/m/ccu-info':
                    return {
                        'currentBalance': 200.0,
                        'consumptionRateHourly': 0.0,
                        'assignmentsCount': 0,
                        'eligibleGpus': ['A100', 'G4'],
                    }
                if path == '/tun/m/assignments':
                    return list(live_by_acc[aid])
                if path == '/tun/m/assign':
                    if method == 'GET':
                        return {'token': f'tok-{aid}'}
                    # Barrier: force BOTH acc1 and acc2 to complete POST /tun/m/assign simultaneously!
                    in_post_count += 1
                    if in_post_count >= 2:
                        both_in_post.set()
                    await asyncio.wait_for(both_in_post.wait(), timeout=2.0)
                    ep = 'ep_a100' if aid == 'acc1' else 'ep_g4'
                    row = {
                        'endpoint': ep,
                        'runtimeProxyInfo': {
                            'url': f'https://proxy-{aid}.example',
                            'token': f'ptok-{aid}',
                            'tokenExpiresInSeconds': 3600,
                        },
                    }
                    live_by_acc[aid].append(row)
                    return row
                if path.startswith('/tun/m/unassign/'):
                    ep = path.rsplit('/', 1)[-1]
                    if method == 'GET':
                        return {'token': f'un-tok-{aid}'}
                    unassign_calls.append((aid, ep))
                    live_by_acc[aid] = [r for r in live_by_acc[aid] if r['endpoint'] != ep]
                    return {}
                raise AssertionError(f'Unexpected {method} {path}')

            rt._tun = fake_tun
            res = await rt.start(
                gpu='A100',
                mode='temporary',
                gpu_strategy='race',
                race_targets=[
                    {'account_id': 'acc1', 'gpu': 'A100'},
                    {'account_id': 'acc2', 'gpu': 'G4'},
                ],
                auto_retry=True,
                max_retries=3,
                retry_interval=15.0,
            )

            self.assertEqual(res['state'], 'ready')
            win_aid = res['winning_account']
            lose_aid = 'acc2' if win_aid == 'acc1' else 'acc1'
            expected_win_ep = 'ep_a100' if win_aid == 'acc1' else 'ep_g4'
            expected_lose_ep = 'ep_g4' if win_aid == 'acc1' else 'ep_a100'

            self.assertEqual(rt.handle['endpoint'], expected_win_ep)
            # Losing endpoint MUST have been automatically unassigned on lose_aid!
            self.assertEqual(unassign_calls, [(lose_aid, expected_lose_ep)])
            self.assertEqual(len(live_by_acc[win_aid]), 1)
            self.assertEqual(live_by_acc[lose_aid], [], 'Zero ghost instance allowed on losing account!')

    async def test_scenario_c_cancelled_inflight_post_reconciles_and_cleans_remote_orphan(self):
        """Scenario C: acc1 wins while acc2's POST /tun/m/assign is in-flight & already spawned ep_orphan on Colab."""
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            rt, _, _, _, _ = self._setup_runtime(root, accounts=('acc1', 'acc2'))
            rt.protected_endpoints = lambda: ['ep_protected_llm']
            self._wire_comfy_ready(rt, 'NVIDIA A100')

            acc2_post_started = asyncio.Event()
            # acc2 already had an unrelated baseline notebook + protected sibling LLM endpoint before race started
            live_by_acc = {
                'acc1': [],
                'acc2': [
                    {'endpoint': 'ep_baseline_notebook'},
                    {'endpoint': 'ep_protected_llm'},
                ],
            }
            unassign_calls = []

            async def fake_tun(method, path, params=None, headers=None, account_id=None):
                aid = account_id or 'default'
                if path == '/tun/m/ccu-info':
                    return {
                        'currentBalance': 150.0,
                        'consumptionRateHourly': 0.0,
                        'assignmentsCount': len(live_by_acc[aid]),
                        'eligibleGpus': ['A100', 'G4'],
                    }
                if path == '/tun/m/assignments':
                    return list(live_by_acc[aid])
                if path == '/tun/m/assign':
                    if method == 'GET':
                        if aid == 'acc1':
                            # Wait until acc2's POST is genuinely in-flight
                            await asyncio.wait_for(acc2_post_started.wait(), timeout=2.0)
                        return {'token': f'tok-{aid}'}
                    if aid == 'acc2':
                        # Colab backend allocates ep_orphan right before acc2 hangs awaiting response
                        live_by_acc['acc2'].append({
                            'endpoint': 'ep_orphan',
                            'runtimeProxyInfo': {'url': 'https://orphan.proxy', 'token': 'otok'},
                        })
                        acc2_post_started.set()
                        await asyncio.sleep(60)  # Will be interrupted by CancelledError when acc1 wins!
                    row = {
                        'endpoint': 'ep_win_a100',
                        'runtimeProxyInfo': {
                            'url': 'https://win.proxy',
                            'token': 'wtok',
                            'tokenExpiresInSeconds': 3600,
                        },
                    }
                    live_by_acc['acc1'].append(row)
                    return row
                if path.startswith('/tun/m/unassign/'):
                    ep = path.rsplit('/', 1)[-1]
                    if method == 'GET':
                        return {'token': f'un-tok-{aid}'}
                    unassign_calls.append((aid, ep))
                    live_by_acc[aid] = [r for r in live_by_acc[aid] if r['endpoint'] != ep]
                    return {}
                raise AssertionError(f'Unexpected {method} {path}')

            rt._tun = fake_tun
            res = await rt.start(
                gpu='A100',
                mode='temporary',
                gpu_strategy='race',
                race_targets=[
                    {'account_id': 'acc1', 'gpu': 'A100'},
                    {'account_id': 'acc2', 'gpu': 'G4'},
                ],
                auto_retry=True,
                max_retries=5,
                retry_interval=15.0,
            )

            self.assertEqual(res['state'], 'ready')
            self.assertEqual(res['winning_account'], 'acc1')
            self.assertEqual(rt.handle['endpoint'], 'ep_win_a100')
            # Shielded cancel reconciliation on acc2 MUST unassign ONLY ep_orphan, leaving baseline & sibling intact!
            self.assertEqual(unassign_calls, [('acc2', 'ep_orphan')])
            remaining_acc2 = [r['endpoint'] for r in live_by_acc['acc2']]
            self.assertEqual(remaining_acc2, ['ep_baseline_notebook', 'ep_protected_llm'])

    async def test_scenario_d_single_leg_quota_failure_isolated_and_all_fail_summarizes_cleanly(self):
        """Scenario D: acc1 quota error does NOT kill acc2 (wins on round 2); if all fail -> clean error."""
        # D1: acc1 hits OUTCOME_QUOTA_EXCEEDED_USAGE_TIME, acc2 misses round 1 then grabs G4 on round 2
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            rt, _, _, sleeps, _ = self._setup_runtime(root, accounts=('acc1', 'acc2'))
            self._wire_comfy_ready(rt, 'NVIDIA G4')
            acc2_attempts = 0
            live_by_acc = {'acc1': [], 'acc2': []}

            async def fake_tun(method, path, params=None, headers=None, account_id=None):
                nonlocal acc2_attempts
                aid = account_id or 'default'
                if path == '/tun/m/ccu-info':
                    return {'currentBalance': 50.0, 'consumptionRateHourly': 0.0, 'assignmentsCount': 0, 'eligibleGpus': ['A100', 'G4']}
                if path == '/tun/m/assignments':
                    return list(live_by_acc[aid])
                if path == '/tun/m/assign':
                    if method == 'GET':
                        return {'token': f'tok-{aid}'}
                    if aid == 'acc1':
                        return {'outcome': 'OUTCOME_QUOTA_EXCEEDED_USAGE_TIME'}
                    acc2_attempts += 1
                    if acc2_attempts == 1:
                        raise TunnelRequestError('G4 temporarily full', status_code=503, kind='capacity')
                    row = {
                        'endpoint': 'ep-acc2-round2',
                        'runtimeProxyInfo': {'url': 'https://p2.example', 'token': 'ptok2', 'tokenExpiresInSeconds': 3600},
                    }
                    live_by_acc['acc2'].append(row)
                    return row
                raise AssertionError(f'Unexpected {method} {path}')

            rt._tun = fake_tun
            res = await rt.start(
                gpu='A100',
                gpu_strategy='race',
                race_targets=[
                    {'account_id': 'acc1', 'gpu': 'A100'},
                    {'account_id': 'acc2', 'gpu': 'G4'},
                ],
                auto_retry=True,
                max_retries=3,
                retry_interval=10.0,
            )
            self.assertEqual(res['state'], 'ready')
            self.assertEqual(res['winning_account'], 'acc2')
            self.assertEqual(acc2_attempts, 2)
            self.assertEqual(len(sleeps), 1)
            by_acc = {r['account_id']: r for r in res['race_status']}
            self.assertEqual(by_acc['acc1']['state'], 'failed')
            self.assertEqual(by_acc['acc2']['state'], 'won')

        # D2: Both legs fail -> aggregated TunnelRequestError, state=='error', ledger inactive
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            rt, ledger, _, _, _ = self._setup_runtime(root, accounts=('acc1', 'acc2'))

            async def fake_tun_all_fail(method, path, params=None, headers=None, account_id=None):
                aid = account_id or 'default'
                if path == '/tun/m/ccu-info':
                    return {'currentBalance': 0.0, 'consumptionRateHourly': 0.0, 'assignmentsCount': 0, 'eligibleGpus': ['A100', 'G4']}
                if path == '/tun/m/assignments':
                    return []
                if path == '/tun/m/assign':
                    if method == 'GET':
                        return {'token': f'tok-{aid}'}
                    if aid == 'acc1':
                        return {'outcome': 'OUTCOME_QUOTA_EXCEEDED_USAGE_TIME'}
                    raise TunnelRequestError('G4 full', status_code=503, kind='capacity')
                raise AssertionError(f'Unexpected {method} {path}')

            rt._tun = fake_tun_all_fail
            with self.assertRaises(TunnelRequestError) as err_ctx:
                await rt.start(
                    gpu='A100',
                    gpu_strategy='race',
                    race_targets=[
                        {'account_id': 'acc1', 'gpu': 'A100'},
                        {'account_id': 'acc2', 'gpu': 'G4'},
                    ],
                    auto_retry=True,
                    max_retries=1,
                    retry_interval=1.0,
                )
            self.assertIn('acc1', str(err_ctx.exception))
            self.assertIn('acc2', str(err_ctx.exception))
            self.assertEqual(rt.handle['state'], 'error')
            self.assertFalse(ledger.scope_metrics('image')['active'])

    async def test_manual_stop_and_reset_reconcile_multi_account_race_baselines_and_llm_race_coexistence(self):
        """Verify stop()/reset() multi-account orphan cleanup, LlmRuntime race, and sanitized GET /api/runtime/accounts."""
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            rt, ledger, _, _, settings_fn = self._setup_runtime(root, accounts=('default', 'acc1', 'acc2'))
            # Simulate interrupted race state with race_baselines across acc1 & acc2 and an orphan on acc2
            rt.handle = {
                'state': 'allocation_unknown',
                'gpu_strategy': 'race',
                'colab_account': 'acc1',
                'race_baselines': {'acc1': ['ep_keep_1'], 'acc2': []},
            }
            live_by_acc = {
                'default': [],
                'acc1': [{'endpoint': 'ep_keep_1'}],
                'acc2': [{'endpoint': 'ep_orphan_acc2'}],
            }
            unassigned = []

            async def fake_tun(method, path, params=None, headers=None, account_id=None):
                aid = account_id or 'default'
                if path == '/tun/m/ccu-info':
                    return {'currentBalance': 90.0, 'consumptionRateHourly': 0.0, 'assignmentsCount': 0, 'eligibleGpus': ['L4', 'A100', 'G4']}
                if path == '/tun/m/assignments':
                    return list(live_by_acc[aid])
                if path == '/tun/m/assign':
                    if method == 'GET':
                        return {'token': f'tok-{aid}'}
                    if aid == 'acc1':
                        return {'outcome': 'NO_RUNTIMES'}
                    row = {
                        'endpoint': 'ep_llm_l4_acc2',
                        'runtimeProxyInfo': {'url': 'https://llm-acc2.proxy', 'token': 'ltok', 'tokenExpiresInSeconds': 3600},
                    }
                    live_by_acc[aid].append(row)
                    return row
                if path.startswith('/tun/m/unassign/'):
                    ep = path.rsplit('/', 1)[-1]
                    if method == 'GET':
                        return {'token': f'un-{aid}'}
                    unassigned.append((aid, ep))
                    live_by_acc[aid] = [r for r in live_by_acc[aid] if r['endpoint'] != ep]
                    return {}
                return {}

            rt._tun = fake_tun
            reset_res = await rt.reset()
            self.assertEqual(reset_res['state'], 'off')
            self.assertEqual(unassigned, [('acc2', 'ep_orphan_acc2')])
            self.assertEqual([r['endpoint'] for r in live_by_acc['acc1']], ['ep_keep_1'])

            # Now test LlmRuntime multi-account race + GET /api/runtime/accounts privacy sanitization
            llm_rt = LlmRuntime(settings_fn, cu_ledger=ledger, scope='llm', data_dir=root)
            llm_rt._min_retry_interval = 0.0
            llm_rt._jitter_fn = lambda a, b: 0.0
            llm_rt._sleep = lambda _s: asyncio.sleep(0)
            llm_rt._tun = fake_tun

            async def fake_llm_exec(code, timeout=120, *, activity=True, interrupt_on_timeout=True, on_line=None):
                return {
                    'stdout': 'LLM_READY:' + json.dumps({
                        'gpu': 'NVIDIA L4',
                        'engine': 'llama_cpp',
                        'models': ['qwen3.8-27b-uncensored'],
                        'memory': '18432, 24576',
                    }) + '\n',
                    'stderr': '',
                    'executionError': None,
                }

            llm_rt.execute = fake_llm_exec
            llm_res = await llm_rt.start({
                'preset_id': 'huihui-qwen3.8-27b-ud-q4-k-xl',
                'gpu_strategy': 'race',
                'race_targets': [
                    {'account_id': 'acc1', 'gpu': 'A100'},
                    {'account_id': 'acc2', 'gpu': 'L4'},
                ],
                'auto_retry': True,
                'max_retries': 2,
                'retry_interval': 5.0,
            })
            self.assertEqual(llm_res['state'], 'ready')
            self.assertEqual(llm_res['winning_account'], 'acc2')
            self.assertEqual(llm_res['winning_gpu'], 'L4')
            self.assertEqual(llm_res['colab_account'], 'acc2')

            # Verify GET /api/runtime/accounts returns id/label/configured/active with ZERO email or path_hint!
            db = Database(root / 'studio.sqlite3')
            db.save('settings', {
                'id': 'main',
                'colab_credentials_file': str(root / 'colab.json'),
                'active_colab_account': 'default',
                'colab_accounts': [
                    {'id': 'acc1', 'label': '主力一号'},
                    {'id': 'acc2', 'label': '主力二号'},
                ],
            })
            auth_obj = Auth(db)
            api_key = auth_obj.key('race-test')['key']
            dr = Drive(lambda: db.get('settings', 'main') or {})
            oauth_mgr = OAuthFlowManager(rt, dr)

            with patch.multiple(
                main,
                db=db,
                auth=auth_obj,
                runtime=rt,
                drive=dr,
                llm_runtime=llm_rt,
                oauth_flows=oauth_mgr,
                settings=lambda: db.get('settings', 'main') or {},
            ):
                async with httpx.AsyncClient(
                    transport=httpx.ASGITransport(app=main.app), base_url='http://test'
                ) as client:
                    resp = await client.get(
                        '/api/runtime/accounts',
                        headers={'Authorization': f'Bearer {api_key}'},
                    )
                    self.assertEqual(resp.status_code, 200)
                    payload = resp.json()
                    raw_dump = json.dumps(payload, ensure_ascii=False)
                    self.assertNotIn('@example.com', raw_dump)
                    self.assertNotIn('account_email', raw_dump)
                    self.assertNotIn('path_hint', raw_dump)
                    self.assertNotIn('colab-', raw_dump)
                    self.assertEqual(payload['configured_count'], 3)
                    self.assertEqual(payload['runtimes']['llm']['winning_account'], 'acc2')
                    self.assertEqual(payload['runtimes']['llm']['winning_gpu'], 'L4')


if __name__ == '__main__':
    unittest.main()
