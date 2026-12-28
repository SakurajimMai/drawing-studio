"""Tests for standalone Google Colab and Google Drive OAuth2 authorization flows."""
import hashlib
import base64
import json
import os
import stat
import tempfile
import unittest
from pathlib import Path
from urllib.parse import parse_qs, urlsplit

import httpx

from . import main
from .database import Database
from .drive import Drive
from .oauth_flow import (
    DEFAULT_MANUAL_REDIRECT_URI,
    DRIVE_FILE_SCOPES,
    GOOGLE_DEVICE_CODE_URL,
    OAuthFlowManager,
    extract_code_and_state,
    mask_client_id,
    parse_client_config,
    pkce_pair,
)
from .runtime import AdapterError, Runtime


class FakeResponse:
    def __init__(self, status_code, payload):
        self.status_code = status_code
        self._payload = payload

    def json(self):
        return self._payload


class FakeAsyncClient:
    def __init__(self, calls, responder):
        self._calls = calls
        self._responder = responder

    async def __aenter__(self):
        return self

    async def __aexit__(self, exc_type, exc, tb):
        return False

    async def post(self, url, data=None, headers=None, **kwargs):
        self._calls.append(('POST', url, dict(data or {}), dict(headers or {})))
        return self._responder('POST', url, data=data, headers=headers)

    async def get(self, url, params=None, headers=None, **kwargs):
        self._calls.append(('GET', url, dict(params or {}), dict(headers or {})))
        return self._responder('GET', url, params=params, headers=headers)


class OAuthHelpersTests(unittest.TestCase):
    def test_parse_client_config_variants(self):
        installed = parse_client_config(json.dumps({
            'installed': {
                'client_id': 'cid-installed.apps.googleusercontent.com',
                'client_secret': 'sec-installed',
                'redirect_uris': ['http://127.0.0.1:8765/callback'],
            }
        }))
        self.assertEqual(installed['client_id'], 'cid-installed.apps.googleusercontent.com')
        self.assertEqual(installed['client_secret'], 'sec-installed')
        self.assertEqual(installed['redirect_uris'], ['http://127.0.0.1:8765/callback'])
        self.assertEqual(installed['client_kind'], 'installed')

        web = parse_client_config({
            'web': {
                'client_id': 'cid-web',
                'client_secret': 'sec-web',
                'redirect_uris': ['https://draw.example.com/api/oauth/drive/callback'],
            }
        })
        self.assertEqual(web['client_id'], 'cid-web')
        self.assertEqual(web['client_secret'], 'sec-web')
        self.assertEqual(web['client_kind'], 'web')

        flat = parse_client_config({'client_id': 'cid-flat'})
        self.assertEqual(flat['client_kind'], 'flat')

        with self.assertRaises(ValueError):
            parse_client_config('[1, 2, 3]')

    def test_extract_code_and_state_and_pkce(self):
        code, st = extract_code_and_state('4/0AQ-raw-code')
        self.assertEqual(code, '4/0AQ-raw-code')
        self.assertIsNone(st)

        code2, st2 = extract_code_and_state('http://127.0.0.1:8765/callback?state=xyz123&code=4%2F0AQ-url-code&scope=openid')
        self.assertEqual(code2, '4/0AQ-url-code')
        self.assertEqual(st2, 'xyz123')

        with self.assertRaises(ValueError):
            extract_code_and_state('http://127.0.0.1:8765/callback?error=access_denied')

        verifier, challenge = pkce_pair()
        expected = base64.urlsafe_b64encode(hashlib.sha256(verifier.encode('ascii')).digest()).decode('ascii').rstrip('=')
        self.assertEqual(challenge, expected)
        self.assertTrue(mask_client_id('1234567890-abcdef.apps.googleusercontent.com').startswith('12345678...'))


class OAuthFlowManagerTests(unittest.IsolatedAsyncioTestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.root = Path(self.tmp.name)
        self.colab_path = self.root / 'colab.json'
        self.drive_path = self.root / 'drive.json'
        self.settings = lambda: {
            'colab_credentials_file': str(self.colab_path),
            'drive_credentials_file': str(self.drive_path),
        }
        self.runtime = Runtime(self.settings)
        self.drive = Drive(self.settings)
        self.calls = []
        self.now = 1_700_000_000.0

    def tearDown(self):
        self.tmp.cleanup()

    def _manager(self, responder):
        return OAuthFlowManager(
            self.runtime,
            self.drive,
            http_client_factory=lambda timeout=30: FakeAsyncClient(self.calls, responder),
            time_fn=lambda: self.now,
        )

    async def test_manual_pkce_flow_saves_0600_and_never_leaks_secrets(self):
        def responder(method, url, **kwargs):
            if method == 'POST' and url.endswith('/token'):
                return FakeResponse(200, {
                    'access_token': 'ya29.fresh-colab',
                    'refresh_token': '1//0g-secret-refresh',
                    'expires_in': 3600,
                    'scope': 'openid https://www.googleapis.com/auth/colaboratory',
                })
            if method == 'GET' and 'userinfo' in url:
                return FakeResponse(200, {'email': 'colab-owner@example.com'})
            raise AssertionError(f'Unexpected call: {method} {url}')

        mgr = self._manager(responder)
        initial = mgr.all_status()
        self.assertFalse(initial['colab']['configured'])
        self.assertFalse(initial['drive']['configured'])

        started = mgr.start('colab', {'client_id': 'colab-client-id-12345678', 'flow_mode': 'manual'})
        auth_query = parse_qs(urlsplit(started['auth_url']).query)
        self.assertEqual(auth_query['code_challenge_method'][0], 'S256')
        self.assertEqual(auth_query['access_type'][0], 'offline')
        self.assertIn('https://www.googleapis.com/auth/colaboratory', auth_query['scope'][0])

        # CSRF mismatch in pasted callback URL is rejected cleanly.
        with self.assertRaises(ValueError):
            await mgr.exchange('colab', flow_id=started['flow_id'], code_or_url='http://127.0.0.1:8765/callback?state=wrong-state&code=abc')

        res = await mgr.exchange(
            'colab',
            flow_id=started['flow_id'],
            code_or_url=f"http://127.0.0.1:8765/callback?state={started['state']}&code=4/0A-good-code",
        )
        self.assertTrue(res['ok'])
        self.assertEqual(res['account_email'], 'colab-owner@example.com')
        self.assertTrue(res['status']['configured'])
        serialized = json.dumps(res)
        self.assertNotIn('1//0g-secret-refresh', serialized)
        self.assertNotIn('ya29.fresh-colab', serialized)

        # PKCE verifier sent to token exchange endpoint.
        token_post = self.calls[0]
        self.assertEqual(token_post[2]['grant_type'], 'authorization_code')
        self.assertIn('code_verifier', token_post[2])
        self.assertEqual(token_post[2]['code'], '4/0A-good-code')

        # Credential persisted with strict 0600 mode on POSIX systems.
        self.assertTrue(self.colab_path.is_file())
        if os.name != 'nt':
            mode = stat.S_IMODE(self.colab_path.stat().st_mode)
            self.assertEqual(mode, 0o600)
        saved = json.loads(self.colab_path.read_text(encoding='utf-8'))
        self.assertEqual(saved['refresh_token'], '1//0g-secret-refresh')

        # Replay of consumed single-use flow is rejected.
        with self.assertRaises(ValueError):
            await mgr.exchange('colab', flow_id=started['flow_id'], code_or_url='4/0A-good-code')

    async def test_import_and_drive_test_and_disconnect(self):
        def responder(method, url, **kwargs):
            if method == 'POST' and url.endswith('/token'):
                return FakeResponse(200, {'access_token': 'ya29.drive-tok', 'expires_in': 3600})
            if method == 'GET' and 'userinfo' in url:
                return FakeResponse(200, {'email': 'drive-user@example.com'})
            if method == 'GET' and 'drive/v3/about' in url:
                return FakeResponse(200, {'user': {'emailAddress': 'drive-user@example.com', 'displayName': 'Raven Drive'}})
            raise AssertionError(f'Unexpected call: {method} {url}')

        mgr = self._manager(responder)
        imp = await mgr.import_credentials('drive', {
            'credential_json': json.dumps({
                'client_id': 'drive-cid-987654321',
                'client_secret': 'drive-sec-topsecret',
                'refresh_token': '1//0g-drive-ref',
            }),
            'verify': True,
        })
        self.assertTrue(imp['ok'])
        self.assertTrue(imp['verified'])
        self.assertTrue(imp['status']['configured'])
        self.assertNotIn('drive-sec-topsecret', json.dumps(imp))
        self.assertNotIn('1//0g-drive-ref', json.dumps(imp))

        # Patch runtime & drive token refresh in test_connection by pre-caching tokens via oauth file:
        # test_connection forces refresh via oauth.token(force=True) which uses httpx directly unless patched.
        orig_async_client = httpx.AsyncClient
        calls = self.calls
        try:
            httpx.AsyncClient = lambda *a, **kw: FakeAsyncClient(calls, responder)
            probe = await mgr.test_connection('drive')
        finally:
            httpx.AsyncClient = orig_async_client

        self.assertTrue(probe['ok'])
        self.assertEqual(probe['account_email'], 'drive-user@example.com')

        disc = mgr.disconnect('drive')
        self.assertTrue(disc['ok'])
        self.assertFalse(self.drive_path.exists())
        self.assertFalse(disc['status']['configured'])

    async def test_fastapi_callback_route_without_session_cookie(self):
        old_db, old_rt, old_dr, old_mgr = main.db, main.runtime, main.drive, main.oauth_flows
        db = Database(self.root / 'studio.sqlite3')
        db.save('settings', {'id': 'main', 'password_hash': 'x:y', 'colab_credentials_file': str(self.colab_path), 'drive_credentials_file': str(self.drive_path)})
        rt = Runtime(lambda: db.get('settings', 'main') or {})
        dr = Drive(lambda: db.get('settings', 'main') or {})

        def responder(method, url, **kwargs):
            if method == 'POST' and url.endswith('/token'):
                return FakeResponse(200, {'access_token': 'ya29.cb', 'refresh_token': '1//0g-cb-ref', 'expires_in': 3600})
            if method == 'GET' and 'userinfo' in url:
                return FakeResponse(200, {'email': 'cb@example.com'})
            raise AssertionError(f'Unexpected call: {method} {url}')

        mgr = OAuthFlowManager(rt, dr, http_client_factory=lambda timeout=30: FakeAsyncClient(self.calls, responder))
        main.db, main.runtime, main.drive, main.oauth_flows = db, rt, dr, mgr
        try:
            started = mgr.start(
                'colab',
                {'client_id': 'cb-cid-12345678', 'flow_mode': 'web_callback'},
                callback_url='https://draw.example.com/api/oauth/colab/callback',
            )
            transport = httpx.ASGITransport(app=main.app)
            async with httpx.AsyncClient(transport=transport, base_url='https://draw.example.com') as client:
                # Authenticated OAuth status endpoint requires login
                unauth = await client.get('/api/oauth/status')
                self.assertEqual(unauth.status_code, 401)

                # Callback endpoint does not require session cookie; validated by single-use state token
                cb = await client.get('/api/oauth/colab/callback', params={'state': started['state'], 'code': 'cb-code-1'})
                self.assertEqual(cb.status_code, 200)
                self.assertIn('studio:oauth-complete', cb.text)
                self.assertIn('cb@example.com', cb.text)

            self.assertTrue(self.colab_path.is_file())
        finally:
            main.db, main.runtime, main.drive, main.oauth_flows = old_db, old_rt, old_dr, old_mgr

    async def test_multi_colab_dynamic_accounts_and_legacy_account3_compat(self):
        old_db, old_rt, old_dr, old_mgr = main.db, main.runtime, main.drive, main.oauth_flows
        db = Database(self.root / 'studio.sqlite3')
        db.save('settings', {
            'id': 'main',
            'password_hash': 'x:y',
            'colab_credentials_file': str(self.colab_path),
            'drive_credentials_file': str(self.drive_path),
            'active_colab_account': 'default',
        })
        rt = Runtime(lambda: db.get('settings', 'main') or {})
        dr = Drive(lambda: db.get('settings', 'main') or {})

        def responder(method, url, **kwargs):
            if method == 'POST' and url.endswith('/token'):
                ref = (kwargs.get('data') or {}).get('refresh_token', '')
                return FakeResponse(200, {'access_token': f'ya29.tok-{ref}', 'expires_in': 3600})
            if method == 'GET' and 'userinfo' in url:
                auth = (kwargs.get('headers') or {}).get('Authorization', '')
                if 'ref-acc2' in auth:
                    email = 'acc2@example.com'
                elif 'ref-acc3' in auth:
                    email = 'acc3@example.com'
                else:
                    email = 'main@example.com'
                return FakeResponse(200, {'email': email})
            raise AssertionError(f'Unexpected call: {method} {url}')

        mgr = OAuthFlowManager(rt, dr, http_client_factory=lambda timeout=30: FakeAsyncClient(self.calls, responder))
        main.db, main.runtime, main.drive, main.oauth_flows = db, rt, dr, mgr
        try:
            # Clean default public install starts with only 'default' (no hardcoded 'account3')
            st0 = mgr.all_status()
            self.assertEqual([a['id'] for a in st0['colab_accounts']], ['default'])

            # Creating a new slot auto-picks account2 and persists label
            created = mgr.create_colab_account(db, label='备用算力账号')
            self.assertTrue(created['ok'])
            self.assertEqual(created['account']['id'], 'account2')
            self.assertEqual(created['account']['label'], '备用算力账号')

            # Legacy colab-account3.json on disk is auto-discovered for backward compatibility
            (self.root / 'colab-account3.json').write_text(json.dumps({
                'client_id': 'cid-acc3-5678',
                'refresh_token': '1//ref-acc3',
                'account_email': 'acc3@example.com',
            }))
            ids = [a['id'] for a in mgr.all_status()['colab_accounts']]
            self.assertIn('default', ids)
            self.assertIn('account2', ids)
            self.assertIn('account3', ids)

            imp1 = await mgr.import_credentials('colab', {
                'account_id': 'default',
                'credential_json': {'client_id': 'cid-main-1234', 'refresh_token': '1//ref-main'},
                'verify': True,
            })
            imp2 = await mgr.import_credentials('colab', {
                'account_id': 'account2',
                'credential_json': {'client_id': 'cid-acc2-5678', 'refresh_token': '1//ref-acc2'},
                'verify': True,
            })
            self.assertEqual(imp1['account_email'], 'main@example.com')
            self.assertEqual(imp2['account_email'], 'acc2@example.com')
            self.assertTrue(self.colab_path.is_file())
            self.assertTrue((self.root / 'colab-account2.json').is_file())

            db.save('settings', {'id': 'main', 'active_colab_account': 'account2'})
            self.assertEqual(rt.oauth.path.name, 'colab-account2.json')
            st1 = mgr.all_status()
            self.assertEqual(st1['active_colab_account'], 'account2')
            self.assertEqual(st1['colab']['account_email'], 'acc2@example.com')
            acc2_row = next(a for a in st1['colab_accounts'] if a['id'] == 'account2')
            self.assertTrue(acc2_row['configured'])
            self.assertTrue(acc2_row['active'])

            # Deleting non-default slot removes its file & falls back active account to default
            deleted = mgr.delete_colab_account(db, 'account2')
            self.assertTrue(deleted['ok'])
            self.assertEqual(deleted['active_colab_account'], 'default')
            self.assertFalse((self.root / 'colab-account2.json').exists())
            with self.assertRaises(ValueError):
                mgr.delete_colab_account(db, 'default')

            # Verify start_runtime 409 conflict does NOT pollute active_colab_account
            rt.handle = {'state': 'ready', 'endpoint': 'ep-live', 'colab_account': 'default'}
            import time
            from .auth import Auth, digest
            old_auth = main.auth
            main.auth = Auth(db)
            token_val = 'test-session-tok'
            main.auth.sessions[digest(token_val)] = time.time() + 3600
            try:
                async with httpx.AsyncClient(transport=httpx.ASGITransport(app=main.app), base_url='https://draw.example.com') as client:
                    resp = await client.post(
                        '/api/runtime/start',
                        json={'gpu': 'G4', 'mode': 'temporary', 'account_id': 'account3'},
                        cookies={'drawing_session': token_val},
                    )
                self.assertEqual(resp.status_code, 409)
                self.assertEqual((db.get('settings', 'main') or {}).get('active_colab_account'), 'default')
            finally:
                main.auth = old_auth
        finally:
            main.db, main.runtime, main.drive, main.oauth_flows = old_db, old_rt, old_dr, old_mgr

    async def test_shared_client_persistence_auto_discovery_and_secret_isolation(self):
        mgr = self._manager(lambda *a, **kw: FakeResponse(500, {}))
        try:
            st0 = mgr.all_status()
            self.assertFalse(st0['shared_client']['configured'])
            self.assertFalse(st0['drive']['can_one_click'])
            self.assertFalse(st0['colab']['can_one_click'])

            # Auto-discovered client_secret*.json in credential directory
            auto_file = self.root / 'client_secret_desktop.json'
            auto_file.write_text(json.dumps({
                'installed': {
                    'client_id': 'auto-discovered-cid-123456.apps.googleusercontent.com',
                    'client_secret': 'auto-sec-never-leak',
                    'redirect_uris': ['http://localhost'],
                }
            }), encoding='utf-8')
            st_auto = mgr.all_status()
            self.assertTrue(st_auto['shared_client']['configured'])
            self.assertEqual(st_auto['shared_client']['source'], 'auto_file')
            self.assertEqual(st_auto['drive']['client_source'], 'auto_file')
            self.assertEqual(st_auto['drive']['client_kind'], 'installed')
            self.assertTrue(st_auto['drive']['can_one_click'])
            self.assertTrue(st_auto['colab']['can_one_click'])
            self.assertNotIn('auto-sec-never-leak', json.dumps(st_auto))

            # Auto-discovered client_secret*.json in DRAWING_DATA directory when credential dir has none
            auto_file.unlink()
            data_sub = self.root / 'data_only_dir'
            data_sub.mkdir(parents=True, exist_ok=True)
            (data_sub / 'client_secret_data_dir.json').write_text(json.dumps({
                'installed': {
                    'client_id': 'data-dir-cid-654321.apps.googleusercontent.com',
                    'client_secret': 'data-dir-sec-never-leak',
                }
            }), encoding='utf-8')
            old_data_env = os.environ.get('DRAWING_DATA')
            os.environ['DRAWING_DATA'] = str(data_sub)
            try:
                st_data_auto = mgr.all_status()
                self.assertTrue(st_data_auto['shared_client']['configured'])
                self.assertEqual(st_data_auto['shared_client']['source'], 'auto_file')
                self.assertIn('data-dir', st_data_auto['shared_client']['client_id_preview'])
                self.assertNotIn('data-dir-sec-never-leak', json.dumps(st_data_auto))
            finally:
                if old_data_env is None:
                    os.environ.pop('DRAWING_DATA', None)
                else:
                    os.environ['DRAWING_DATA'] = old_data_env

            # Saving shared client writes 0600 oauth_client.json and overrides auto_file
            shared_status = mgr.save_shared_client({
                'client_json': json.dumps({
                    'installed': {
                        'client_id': 'shared-desktop-cid-999999.apps.googleusercontent.com',
                        'client_secret': 'shared-desktop-secret-xyz',
                        'redirect_uris': ['http://127.0.0.1:8765/callback'],
                    }
                })
            })
            shared_path = self.root / 'oauth_client.json'
            self.assertTrue(shared_path.is_file())
            if os.name != 'nt':
                self.assertEqual(stat.S_IMODE(shared_path.stat().st_mode), 0o600)
            self.assertTrue(shared_status['configured'])
            self.assertEqual(shared_status['source'], 'shared')
            self.assertEqual(shared_status['client_kind'], 'installed')
            self.assertTrue(shared_status['has_client_secret'])
            self.assertNotIn('shared-desktop-secret-xyz', json.dumps(shared_status))

            st_shared = mgr.all_status()
            for purpose in ('drive', 'colab'):
                self.assertFalse(st_shared[purpose]['configured'])
                self.assertTrue(st_shared[purpose]['has_client_id'])
                self.assertTrue(st_shared[purpose]['has_client_secret'])
                self.assertTrue(st_shared[purpose]['can_one_click'])
                self.assertEqual(st_shared[purpose]['client_source'], 'shared')
                self.assertEqual(st_shared[purpose]['client_kind'], 'installed')
            self.assertNotIn('shared-desktop-secret-xyz', json.dumps(st_shared))

            # Global env var takes priority over shared file, and purpose env var takes priority over global env
            old_global = os.environ.get('DRAWING_OAUTH_CLIENT_ID')
            old_global_sec = os.environ.get('DRAWING_OAUTH_CLIENT_SECRET')
            old_drive = os.environ.get('DRAWING_DRIVE_CLIENT_ID')
            try:
                os.environ['DRAWING_OAUTH_CLIENT_ID'] = 'global-env-cid-11111111'
                os.environ['DRAWING_OAUTH_CLIENT_SECRET'] = 'global-env-sec'
                self.assertEqual(mgr.status('colab')['client_source'], 'env')
                self.assertIn('global-e', mgr.status('colab')['client_id_preview'])

                os.environ['DRAWING_DRIVE_CLIENT_ID'] = 'drive-env-cid-22222222'
                self.assertEqual(mgr.status('drive')['client_source'], 'env')
                self.assertIn('drive-en', mgr.status('drive')['client_id_preview'])
            finally:
                for k, prev in (
                    ('DRAWING_OAUTH_CLIENT_ID', old_global),
                    ('DRAWING_OAUTH_CLIENT_SECRET', old_global_sec),
                    ('DRAWING_DRIVE_CLIENT_ID', old_drive),
                ):
                    if prev is None:
                        os.environ.pop(k, None)
                    else:
                        os.environ[k] = prev

            # Passing a brand-new explicit client_id without secret must NOT reuse old unrelated secret
            started_new = mgr.start('colab', {'client_id': 'brand-new-public-cid', 'flow_mode': 'manual'})
            flow_entry = mgr._flows[started_new['flow_id']]
            self.assertEqual(flow_entry['client_id'], 'brand-new-public-cid')
            self.assertEqual(flow_entry['client_secret'], '')
            # And explicit client_id in start() updates shared oauth_client.json for cross-purpose unlock
            saved_shared = json.loads(shared_path.read_text(encoding='utf-8'))
            self.assertEqual(saved_shared['client_id'], 'brand-new-public-cid')
            self.assertNotIn('client_secret', saved_shared)
        finally:
            await mgr.aclose()

    async def test_cross_purpose_reuse_colab_to_drive_one_click_and_drive_file_scope(self):
        mgr = self._manager(lambda *a, **kw: FakeResponse(500, {}))
        try:
            # Import colab credentials only (no oauth_client.json on disk) -> drive unlocks via 'cross'
            await mgr.import_credentials('colab', {
                'credential_json': {
                    'client_id': 'cross-colab-cid-1234567890.apps.googleusercontent.com',
                    'client_secret': 'cross-colab-sec-hidden',
                    'refresh_token': '1//cross-colab-refresh',
                },
                'verify': False,
            })
            self.assertFalse((self.root / 'oauth_client.json').exists())

            drive_st = mgr.status('drive')
            self.assertFalse(drive_st['configured'])
            self.assertTrue(drive_st['has_client_id'])
            self.assertTrue(drive_st['has_client_secret'])
            self.assertTrue(drive_st['can_one_click'])
            self.assertEqual(drive_st['client_source'], 'cross')
            self.assertNotIn('cross-colab-sec-hidden', json.dumps(drive_st))

            # 1-click start Drive without passing client_id, using scope_mode='drive_file'
            started = await mgr.start_async('drive', {'flow_mode': 'auto', 'scope_mode': 'drive_file'})
            self.assertEqual(started['flow_mode'], 'loopback')
            self.assertTrue(started['loopback_listening'])
            self.assertEqual(started['scopes'], DRIVE_FILE_SCOPES)
            q = parse_qs(urlsplit(started['auth_url']).query)
            self.assertEqual(q['client_id'][0], 'cross-colab-cid-1234567890.apps.googleusercontent.com')
            self.assertIn('https://www.googleapis.com/auth/drive.file', q['scope'][0])
            self.assertNotIn('https://www.googleapis.com/auth/drive ', q['scope'][0] + ' ')

            # Web client auto-selects web_callback instead of loopback
            mgr.save_shared_client({
                'client_json': {
                    'web': {
                        'client_id': 'web-only-cid-123456.apps.googleusercontent.com',
                        'client_secret': 'web-only-sec',
                        'redirect_uris': ['https://studio.example.com/api/oauth/drive/callback'],
                    }
                }
            })
            web_started = await mgr.start_async(
                'drive',
                {'flow_mode': 'auto'},
                callback_url='https://studio.example.com/api/oauth/drive/callback',
            )
            self.assertEqual(web_started['flow_mode'], 'web_callback')
            self.assertFalse(web_started['loopback_listening'])
            self.assertEqual(web_started['redirect_uri'], 'https://studio.example.com/api/oauth/drive/callback')
        finally:
            await mgr.aclose()

    async def test_real_loopback_http_callback_autocompletes_and_asgi_routes(self):
        from .auth import Auth, digest

        old_db, old_rt, old_dr, old_mgr, old_auth = main.db, main.runtime, main.drive, main.oauth_flows, main.auth
        db = Database(self.root / 'studio.sqlite3')
        db.save('settings', {
            'id': 'main',
            'password_hash': 'x:y',
            'colab_credentials_file': str(self.colab_path),
            'drive_credentials_file': str(self.drive_path),
        })
        rt = Runtime(lambda: db.get('settings', 'main') or {})
        dr = Drive(lambda: db.get('settings', 'main') or {})

        def responder(method, url, **kwargs):
            if method == 'POST' and url.endswith('/token'):
                data = kwargs.get('data') or {}
                if data.get('code') == 'bad-upstream':
                    raise httpx.ConnectError('network unreachable')
                return FakeResponse(200, {
                    'access_token': 'ya29.loopback-drive-tok',
                    'refresh_token': '1//0g-loopback-drive-refresh',
                    'expires_in': 3600,
                    'scope': ' '.join(DRIVE_FILE_SCOPES),
                })
            if method == 'GET' and 'userinfo' in url:
                return FakeResponse(200, {'email': 'loopback-drive@example.com'})
            raise AssertionError(f'Unexpected call: {method} {url}')

        sse_events = []
        mgr = OAuthFlowManager(
            rt,
            dr,
            http_client_factory=lambda timeout=30: FakeAsyncClient(self.calls, responder),
            time_fn=lambda: self.now,
            on_complete=lambda payload: (sse_events.append(payload), main.emit('oauth', payload)),
        )
        main.db, main.runtime, main.drive, main.oauth_flows = db, rt, dr, mgr
        main.auth = Auth(db)
        import time
        session_tok = 'loopback-test-session'
        main.auth.sessions[digest(session_tok)] = time.time() + 86400
        listener_q = __import__('asyncio').Queue(maxsize=16)
        main.listeners.add(listener_q)

        try:
            transport = httpx.ASGITransport(app=main.app)
            async with httpx.AsyncClient(
                transport=transport,
                base_url='http://127.0.0.1:8000',
                cookies={'drawing_session': session_tok},
            ) as api_client:
                # 1) Save shared desktop client once via POST /api/oauth/client
                save_res = await api_client.post('/api/oauth/client', json={
                    'client_json': json.dumps({
                        'installed': {
                            'client_id': 'desktop-1click-cid-123456.apps.googleusercontent.com',
                            'client_secret': 'desktop-1click-secret-999',
                            'redirect_uris': ['http://localhost'],
                        }
                    })
                })
                self.assertEqual(save_res.status_code, 200)
                save_body = save_res.json()
                self.assertTrue(save_body['ok'])
                self.assertTrue(save_body['shared_client']['configured'])
                self.assertTrue(save_body['status']['drive']['can_one_click'])
                self.assertTrue(save_body['status']['colab']['can_one_click'])
                self.assertNotIn('desktop-1click-secret-999', save_res.text)

                # Invalid empty client returns clean HTTP 400
                bad_client = await api_client.post('/api/oauth/client', json={'client_id': '   '})
                self.assertEqual(bad_client.status_code, 400)

                # 2) Start Drive OAuth with flow_mode='auto' -> real 127.0.0.1 loopback server
                start_res = await api_client.post('/api/oauth/drive/start', json={
                    'flow_mode': 'auto',
                    'scope_mode': 'drive_file',
                })
                self.assertEqual(start_res.status_code, 200)
                started = start_res.json()
                self.assertEqual(started['flow_mode'], 'loopback')
                self.assertTrue(started['loopback_listening'])
                port = started['loopback_port']
                flow_id = started['flow_id']
                self.assertEqual(started['redirect_uri'], f'http://127.0.0.1:{port}/callback')

                # 3) Poll flow while pending
                poll_pending = await api_client.get(f'/api/oauth/flows/{flow_id}')
                self.assertEqual(poll_pending.status_code, 200)
                p_body = poll_pending.json()
                self.assertEqual(p_body['status'], 'pending')
                self.assertFalse(p_body['ok'])
                self.assertTrue(p_body['loopback_listening'])

                # 4) Exercise real loopback HTTP server over 127.0.0.1 TCP
                async with httpx.AsyncClient(trust_env=False) as real_http:
                    fav = await real_http.get(f'http://127.0.0.1:{port}/favicon.ico')
                    self.assertEqual(fav.status_code, 204)

                    # Wrong state is rejected with 400 without consuming the flow
                    bad_state = await real_http.get(
                        f'http://127.0.0.1:{port}/callback',
                        params={'state': 'forged-state', 'code': '4/0A-forged'},
                    )
                    self.assertEqual(bad_state.status_code, 400)
                    self.assertIn(flow_id, mgr._flows)

                    # Real Google redirect with valid code & state auto-completes login
                    cb_ok = await real_http.get(
                        f'http://127.0.0.1:{port}/callback',
                        params={'state': started['state'], 'code': '4/0A-loopback-real-code'},
                    )
                    self.assertEqual(cb_ok.status_code, 200)
                    self.assertIn('Google Drive / Colab 授权成功，Drawing Studio 已自动完成登录，现在可以关闭此页面', cb_ok.text)
                    self.assertIn('window.close()', cb_ok.text)

                # Loopback server must close automatically right after completion
                self.assertNotIn(flow_id, mgr._loopback_servers)
                self.assertTrue(self.drive_path.is_file())
                if os.name != 'nt':
                    self.assertEqual(stat.S_IMODE(self.drive_path.stat().st_mode), 0o600)

                # SSE event emitted with zero secrets
                self.assertEqual(len(sse_events), 1)
                self.assertEqual(sse_events[0]['status'], 'completed')
                self.assertEqual(sse_events[0]['account_email'], 'loopback-drive@example.com')
                queued_msg = listener_q.get_nowait()
                self.assertEqual(queued_msg['event'], 'oauth')
                self.assertNotIn('1//0g-loopback-drive-refresh', json.dumps(queued_msg))
                self.assertNotIn('ya29.loopback-drive-tok', json.dumps(queued_msg))
                self.assertNotIn('desktop-1click-secret-999', json.dumps(queued_msg))

                # 5) Poll GET /api/oauth/flows/{flow_id} returns completed + updated oauth_status
                poll_done = await api_client.get(f'/api/oauth/flows/{flow_id}')
                self.assertEqual(poll_done.status_code, 200)
                done_body = poll_done.json()
                self.assertEqual(done_body['status'], 'completed')
                self.assertTrue(done_body['ok'])
                self.assertEqual(done_body['account_email'], 'loopback-drive@example.com')
                self.assertTrue(done_body['oauth_status']['configured'])
                self.assertNotIn('1//0g-loopback-drive-refresh', poll_done.text)
                self.assertNotIn('ya29.loopback-drive-tok', poll_done.text)
                self.assertNotIn('desktop-1click-secret-999', poll_done.text)

                # Unknown flow_id returns expired
                poll_unknown = await api_client.get('/api/oauth/flows/nonexistent-flow-id')
                self.assertEqual(poll_unknown.status_code, 200)
                self.assertEqual(poll_unknown.json()['status'], 'expired')

                # 6) Upstream AdapterError on exchange returns HTTP 502 and records error flow
                start_err = (await api_client.post('/api/oauth/colab/start', json={'flow_mode': 'manual'})).json()
                ex_502 = await api_client.post('/api/oauth/colab/exchange', json={
                    'flow_id': start_err['flow_id'],
                    'code_or_url': 'bad-upstream',
                })
                self.assertEqual(ex_502.status_code, 502)
                poll_err = (await api_client.get(f"/api/oauth/flows/{start_err['flow_id']}")).json()
                self.assertEqual(poll_err['status'], 'error')
                self.assertFalse(poll_err['ok'])

                # 7) Web callback error query also records error by state in _completed_flows
                start_cb_err = (await api_client.post('/api/oauth/colab/start', json={'flow_mode': 'web_callback'})).json()
                cb_fail = await api_client.get(
                    '/api/oauth/colab/callback',
                    params={'state': start_cb_err['state'], 'error': 'access_denied'},
                )
                self.assertEqual(cb_fail.status_code, 400)
                poll_cb_err = (await api_client.get(f"/api/oauth/flows/{start_cb_err['flow_id']}")).json()
                self.assertEqual(poll_cb_err['status'], 'error')
                self.assertIn('access_denied', poll_cb_err['error'])
        finally:
            main.listeners.discard(listener_q)
            await mgr.aclose()
            main.db, main.runtime, main.drive, main.oauth_flows, main.auth = old_db, old_rt, old_dr, old_mgr, old_auth

    async def test_remote_vps_manual_exchange_fallback_on_loopback_flow_and_oserror_degrade(self):
        from unittest.mock import patch

        def responder(method, url, **kwargs):
            if method == 'POST' and url.endswith('/token'):
                return FakeResponse(200, {
                    'access_token': 'ya29.vps-colab',
                    'refresh_token': '1//0g-vps-colab-refresh',
                    'expires_in': 3600,
                })
            if method == 'GET' and 'userinfo' in url:
                return FakeResponse(200, {'email': 'vps-user@example.com'})
            raise AssertionError(f'Unexpected call: {method} {url}')

        mgr = self._manager(responder)
        try:
            mgr.save_shared_client({'client_id': 'vps-desktop-cid-123456', 'client_secret': 'vps-sec', 'client_kind': 'installed'})

            # Start two concurrent loopback flows to verify port 8765 -> OS ephemeral port fallback
            flow1 = await mgr.start_async('drive', {'flow_mode': 'loopback'})
            flow2 = await mgr.start_async('colab', {'flow_mode': 'loopback'})
            self.assertTrue(flow1['loopback_listening'])
            self.assertTrue(flow2['loopback_listening'])
            self.assertNotEqual(flow1['loopback_port'], flow2['loopback_port'])
            self.assertIn(flow2['flow_id'], mgr._loopback_servers)

            # Remote VPS user pastes redirected http://127.0.0.1:<port>/callback?state=...&code=... manually
            pasted_url = f"http://127.0.0.1:{flow2['loopback_port']}/callback?state={flow2['state']}&code=4/0A-vps-pasted"
            ex = await mgr.exchange('colab', flow_id=flow2['flow_id'], code_or_url=pasted_url)
            self.assertTrue(ex['ok'])
            self.assertEqual(ex['account_email'], 'vps-user@example.com')
            # Loopback listener for flow2 closed immediately on manual exchange
            self.assertNotIn(flow2['flow_id'], mgr._loopback_servers)
            poll2 = await mgr.poll_flow(flow2['flow_id'])
            self.assertEqual(poll2['status'], 'completed')

            # Socket bind OSError degrades gracefully to manual mode without crashing
            with patch('asyncio.start_server', side_effect=OSError('bind disabled')):
                degraded = await mgr.start_async('drive', {'flow_mode': 'loopback'})
            self.assertEqual(degraded['flow_mode'], 'manual')
            self.assertFalse(degraded['loopback_listening'])
            self.assertEqual(degraded['redirect_uri'], DEFAULT_MANUAL_REDIRECT_URI)
        finally:
            await mgr.aclose()

    async def test_device_flow_polling_pending_slow_down_and_completion(self):
        token_Step = {'count': 0}

        def responder(method, url, **kwargs):
            if method == 'POST' and url == GOOGLE_DEVICE_CODE_URL:
                return FakeResponse(200, {
                    'device_code': 'dev-secret-code-do-not-leak',
                    'user_code': 'ABCD-EFGH',
                    'verification_url': 'https://www.google.com/device',
                    'expires_in': 1800,
                    'interval': 5,
                })
            if method == 'POST' and url.endswith('/token'):
                token_Step['count'] += 1
                idx = token_Step['count']
                if idx == 1:
                    return FakeResponse(428, {'error': 'authorization_pending'})
                if idx == 2:
                    return FakeResponse(400, {'error': 'slow_down'})
                return FakeResponse(200, {
                    'access_token': 'ya29.device-drive-tok',
                    'refresh_token': '1//0g-device-drive-ref',
                    'expires_in': 3600,
                    'scope': ' '.join(DRIVE_FILE_SCOPES),
                })
            if method == 'GET' and 'userinfo' in url:
                return FakeResponse(200, {'email': 'device-owner@example.com'})
            raise AssertionError(f'Unexpected call: {method} {url}')

        completed_events = []
        mgr = OAuthFlowManager(
            self.runtime,
            self.drive,
            http_client_factory=lambda timeout=30: FakeAsyncClient(self.calls, responder),
            time_fn=lambda: self.now,
            on_complete=completed_events.append,
        )
        try:
            mgr.save_shared_client({'client_id': 'tv-device-cid-123456', 'client_secret': 'tv-device-sec'})
            started = await mgr.start_async('drive', {'flow_mode': 'device', 'scope_mode': 'drive_file'})
            self.assertEqual(started['flow_mode'], 'device')
            self.assertEqual(started['user_code'], 'ABCD-EFGH')
            self.assertEqual(started['verification_url'], 'https://www.google.com/device')
            self.assertEqual(started['auth_url'], 'https://www.google.com/device')
            self.assertEqual(started['interval'], 5)
            self.assertEqual(started['scopes'], DRIVE_FILE_SCOPES)
            self.assertNotIn('dev-secret-code-do-not-leak', json.dumps(started))

            fid = started['flow_id']

            # 1st poll: immediate -> authorization_pending
            p1 = await mgr.poll_flow(fid)
            self.assertEqual(p1['status'], 'pending')
            self.assertEqual(p1['user_code'], 'ABCD-EFGH')
            self.assertEqual(token_Step['count'], 1)
            self.assertNotIn('dev-secret-code-do-not-leak', json.dumps(p1))

            # Poll before 5s interval -> throttled locally without hitting Google
            self.now += 2.0
            p_throttled = await mgr.poll_flow(fid)
            self.assertEqual(p_throttled['status'], 'pending')
            self.assertEqual(token_Step['count'], 1)

            # 2nd upstream poll after 5s -> slow_down bumps interval from 5s to 10s
            self.now += 3.0
            p2 = await mgr.poll_flow(fid)
            self.assertEqual(p2['status'], 'pending')
            self.assertEqual(token_Step['count'], 2)
            self.assertEqual(mgr._flows[fid]['interval'], 10)

            # Poll after only 6s (< 10s new interval) -> still throttled
            self.now += 6.0
            await mgr.poll_flow(fid)
            self.assertEqual(token_Step['count'], 2)

            # 3rd upstream poll after full 10s -> HTTP 200 completes login!
            self.now += 4.0
            p3 = await mgr.poll_flow(fid)
            self.assertEqual(token_Step['count'], 3)
            self.assertEqual(p3['status'], 'completed')
            self.assertTrue(p3['ok'])
            self.assertEqual(p3['account_email'], 'device-owner@example.com')
            self.assertTrue(p3['oauth_status']['configured'])
            self.assertTrue(self.drive_path.is_file())
            if os.name != 'nt':
                self.assertEqual(stat.S_IMODE(self.drive_path.stat().st_mode), 0o600)
            self.assertEqual(len(completed_events), 1)
            self.assertEqual(completed_events[0]['status'], 'completed')
            for blob in (json.dumps(p3), json.dumps(completed_events)):
                self.assertNotIn('dev-secret-code-do-not-leak', blob)
                self.assertNotIn('tv-device-sec', blob)
                self.assertNotIn('1//0g-device-drive-ref', blob)
                self.assertNotIn('ya29.device-drive-tok', blob)
        finally:
            await mgr.aclose()

    def test_render_oauth_result_html_escapes_xss_and_supports_both_loopback_and_web_callback(self):
        from .oauth_flow import render_oauth_result_html

        loopback_ok = render_oauth_result_html(
            ok=True,
            purpose='drive',
            account_email='user+<script>alert(1)</script>@example.com',
            post_message=False,
        )
        self.assertIn('Google Drive / Colab 授权成功，Drawing Studio 已自动完成登录，现在可以关闭此页面', loopback_ok)
        self.assertIn('&lt;script&gt;alert(1)&lt;/script&gt;', loopback_ok)
        self.assertNotIn('<script>alert(1)</script>', loopback_ok)
        self.assertNotIn('studio:oauth-complete', loopback_ok)

        web_err = render_oauth_result_html(
            ok=False,
            purpose='colab',
            error='</script><img src=x onerror=alert(1)>',
            account_id='account2',
            post_message=True,
        )
        self.assertIn('studio:oauth-complete', web_err)
        self.assertIn('account2', web_err)
        self.assertNotIn('</script><img', web_err)
        self.assertIn('\\u003c/script>', web_err)

    async def test_deployment_hint_remote_ip_vs_localhost_web_callback_and_drive_scope(self):
        from .auth import Auth, digest
        import time

        old_db, old_rt, old_dr, old_mgr, old_auth = main.db, main.runtime, main.drive, main.oauth_flows, main.auth
        db = Database(self.root / 'studio.sqlite3')
        db.save('settings', {
            'id': 'main',
            'password_hash': 'x:y',
            'colab_credentials_file': str(self.colab_path),
            'drive_credentials_file': str(self.drive_path),
        })
        rt = Runtime(lambda: db.get('settings', 'main') or {})
        dr = Drive(lambda: db.get('settings', 'main') or {})
        mgr = OAuthFlowManager(rt, dr, time_fn=lambda: self.now)
        main.db, main.runtime, main.drive, main.oauth_flows = db, rt, dr, mgr
        main.auth = Auth(db)
        session_tok = 'hint-test-session'
        main.auth.sessions[digest(session_tok)] = time.time() + 3600
        cookies = {'drawing_session': session_tok}

        try:
            mgr.save_shared_client({
                'installed': {
                    'client_id': 'desktop-hint-cid-123456.apps.googleusercontent.com',
                    'client_secret': 'desktop-hint-sec',
                    'redirect_uris': ['http://127.0.0.1:8765/callback'],
                }
            })

            # 1. Localhost / 127.0.0.1 / [::1] -> is_remote_host=False, loopback mode
            for local_base, expected_host in (
                ('http://127.0.0.1:8000', '127.0.0.1'),
                ('http://localhost:32768', 'localhost'),
                ('http://[::1]:8000', '::1'),
            ):
                async with httpx.AsyncClient(
                    transport=httpx.ASGITransport(app=main.app),
                    base_url=local_base,
                    cookies=cookies,
                ) as client:
                    res = await client.get('/api/oauth/status')
                    self.assertEqual(res.status_code, 200)
                    payload = res.json()
                    for key in ('colab', 'drive', 'active_colab_account', 'colab_accounts', 'shared_client', 'deployment_hint'):
                        self.assertIn(key, payload)
                    hint = payload['deployment_hint']
                    self.assertEqual(hint['host'], expected_host)
                    self.assertFalse(hint['is_remote_host'])
                    self.assertEqual(hint['drive_recommended_mode'], 'loopback')
                    self.assertEqual(hint['colab_recommended_mode'], 'loopback')

            # 2. Remote IP with installed desktop client & drive.file scope -> device for Drive, loopback_paste for Colab
            async with httpx.AsyncClient(
                transport=httpx.ASGITransport(app=main.app),
                base_url='http://203.0.113.88:32768',
                cookies=cookies,
            ) as remote_client:
                r_remote = (await remote_client.get('/api/oauth/status')).json()
                hint_remote = r_remote['deployment_hint']
                self.assertEqual(hint_remote['host'], '203.0.113.88')
                self.assertTrue(hint_remote['is_remote_host'])
                self.assertEqual(hint_remote['drive_scope_mode'], 'drive.file')
                self.assertEqual(hint_remote['drive_recommended_mode'], 'device')
                self.assertEqual(hint_remote['colab_recommended_mode'], 'loopback_paste')
                self.assertTrue(hint_remote['reason'])

                # Full Drive scope does not support Google Device Code -> falls back to loopback_paste
                r_full = (await remote_client.get('/api/oauth/status?drive_scope_mode=full')).json()
                self.assertEqual(r_full['deployment_hint']['drive_scope_mode'], 'full')
                self.assertEqual(r_full['deployment_hint']['drive_recommended_mode'], 'loopback_paste')
                self.assertEqual(r_full['deployment_hint']['colab_recommended_mode'], 'loopback_paste')

            # 3. Remote HTTPS domain with Web OAuth client & matching redirect URIs -> web_callback
            mgr.save_shared_client({
                'web': {
                    'client_id': 'web-hint-cid-999999.apps.googleusercontent.com',
                    'client_secret': 'web-hint-sec',
                    'redirect_uris': [
                        'https://draw.example.com/api/oauth/drive/callback',
                        'https://draw.example.com/api/oauth/colab/callback',
                    ],
                }
            })
            async with httpx.AsyncClient(
                transport=httpx.ASGITransport(app=main.app),
                base_url='http://127.0.0.1:8000',
                cookies=cookies,
            ) as proxy_client:
                r_web = (await proxy_client.get(
                    '/api/oauth/status',
                    headers={'X-Forwarded-Host': 'draw.example.com', 'X-Forwarded-Proto': 'https'},
                )).json()
                hint_web = r_web['deployment_hint']
                self.assertEqual(hint_web['host'], 'draw.example.com')
                self.assertTrue(hint_web['is_remote_host'])
                self.assertEqual(hint_web['drive_recommended_mode'], 'web_callback')
                self.assertEqual(hint_web['colab_recommended_mode'], 'web_callback')

                # Mismatched host on web client falls back cleanly instead of recommending broken web_callback
                r_mismatch = (await proxy_client.get(
                    '/api/oauth/status',
                    headers={'X-Forwarded-Host': 'other-host.example.com:8443', 'X-Forwarded-Proto': 'https'},
                )).json()
                hint_mm = r_mismatch['deployment_hint']
                self.assertEqual(hint_mm['host'], 'other-host.example.com')
                self.assertTrue(hint_mm['is_remote_host'])
                self.assertEqual(hint_mm['drive_recommended_mode'], 'device')
                self.assertEqual(hint_mm['colab_recommended_mode'], 'loopback_paste')
        finally:
            await mgr.aclose()
            main.db, main.runtime, main.drive, main.oauth_flows, main.auth = old_db, old_rt, old_dr, old_mgr, old_auth
