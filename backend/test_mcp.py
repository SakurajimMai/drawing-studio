"""Exercise the real stateless MCP server against isolated Studio data."""
import asyncio
import base64
from contextlib import asynccontextmanager
import io
import json
import os
from pathlib import Path
import tempfile
import unittest
from unittest.mock import AsyncMock, patch
import zipfile

import httpx
from PIL import Image

if 'DRAWING_DATA' not in os.environ:
    os.environ['DRAWING_DATA'] = tempfile.mkdtemp(prefix='drawing-mcp-tests-')

from . import main
from .auth import Auth
from .civitai import update_integrations_tokens
from .cu_accounting import CuLedger
from .database import Database
from .extensions import ExtensionManager
from .gallery import Gallery
from .llm_runtime import LlmRuntime
from .mcp_gateway import has_mcp_sdk, mcp_lifespan
from .model_downloader import DriveModelDownloader
from .routers.comic_routes import runs
from .runtime import ColabRuntimeBase
from .test_civitai_api import _FakeHttpResponse, _MockDriveForCivitai, _sample_civitai_model_payload
from .test_gallery_projects import FakeDrive
from .workflows import WorkflowStore


class _AsyncClientMock:
    def __init__(self, handler):
        self._handler = handler

    async def __aenter__(self):
        return self

    async def __aexit__(self, exc_type, exc, tb):
        return False

    async def get(self, url, *, params=None, headers=None, **kwargs):
        return await self._handler('GET', url, params=params, headers=headers or {}, **kwargs)

    async def head(self, url, *, headers=None, **kwargs):
        return await self._handler('HEAD', url, headers=headers or {}, **kwargs)

    async def post(self, url, *, params=None, headers=None, json=None, content=None, **kwargs):
        return await self._handler(
            'POST', url, params=params, headers=headers or {}, json_body=json, content=content, **kwargs
        )

    async def put(self, url, *, headers=None, content=None, **kwargs):
        return await self._handler('PUT', url, headers=headers or {}, content=content, **kwargs)

    def build_request(self, method, url, *, headers=None):
        return {'method': method, 'url': url, 'headers': dict(headers or {})}

    async def send(self, req, *, stream=False):
        return await self._handler(req['method'], req['url'], headers=req['headers'], stream=stream)


class _HybridTestDrive(FakeDrive, _MockDriveForCivitai):
    """Combines FakeDrive gallery archival/download with _MockDriveForCivitai resumable model uploads."""

    def __init__(self, oauth_cred_path: Path):
        FakeDrive.__init__(self)
        _MockDriveForCivitai.__init__(self, oauth_cred_path)

    async def folders(self) -> dict[str, str]:
        base = await FakeDrive.folders(self)
        models = await _MockDriveForCivitai.folders(self)
        return {**base, **models, 'llm': 'fld_llm', 'text_encoders': 'fld_te'}


@unittest.skipUnless(has_mcp_sdk(), 'MCP server dependency unavailable')
class McpTests(unittest.IsolatedAsyncioTestCase):
    @asynccontextmanager
    async def studio(self, *, downloader_client_factory=None):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            priv = root / 'private'
            priv.mkdir(parents=True, exist_ok=True)
            cred_path = priv / 'drive.json'
            cred_path.write_text('{"refresh_token":"r"}', encoding='utf-8')

            self.root = root
            self.db = Database(root / 'data.sqlite3')
            self.auth = Auth(self.db)
            self.token = self.auth.key('test')
            self.headers = {'Authorization': 'Bearer ' + self.token['key'],
                            'Accept': 'application/json, text/event-stream'}
            self.tasks = AsyncMock()
            self.tasks.invalidate_object_info = lambda port=None: None
            self.drive = _HybridTestDrive(cred_path)
            self.settings_fn = lambda: {
                'prune_local_after_archive': False,
                'drive_credentials_file': str(cred_path),
                'idle_minutes': 45,
                'active_colab_account': 'default',
                **(self.db.get('settings', 'main') or {}),
            }
            gallery = Gallery(self.db, self.drive, root, settings=self.settings_fn)
            cu_ledger = CuLedger(root / 'cu_ledger.json')
            llm_rt = LlmRuntime(
                self.settings_fn,
                cu_ledger=cu_ledger,
                data_dir=root,
                drive=lambda: self.drive,
                models_provider=lambda: self.db.list('models'),
            )
            wf_store = WorkflowStore(root)
            ext_mgr = ExtensionManager(
                app=main.app,
                get_root=lambda: root,
                get_data=lambda: root,
                get_workflows=lambda: wf_store,
                get_db=lambda: self.db,
                get_settings=self.settings_fn,
                emit_sse=lambda *a, **kw: None,
            )
            ext_mgr.load_manifests()
            mock_rt = AsyncMock()
            mock_rt.oauth = None
            mock_rt.touch_activity = lambda at=None: 1000.0
            mock_rt.handle = {'state': 'off', 'colab_account': 'default'}
            mock_rt._effective_account_id = lambda aid=None: str(aid or 'default')
            mock_rt.status.return_value = {
                'state': 'off',
                'gpu': 'G4',
                'mode': 'temporary',
                'colab_account': 'default',
                'active_colab_account': 'default',
                'endpoint': 'm-s-secret-endpoint-never-leak',
                'runtime_id': 'm-s-secret-endpoint-never-leak',
                'instance_id': 'm-s-secret-endpoint-never-leak',
                'started_at': None,
                'ready_at': None,
                'error': None,
                'logs': [
                    {'time': 1.0, 'state': 'off', 'message': 'Idle on /root/secret_host_dir with Bearer ya29.secret_tok_99'},
                ],
            }
            mock_rt.gpus.return_value = {
                'account_id': 'default',
                'configured': True,
                'cpu_available': True,
                'balance': 88.5,
                'consumption_rate': 0.0,
                'assignments_count': 0,
                'gpus': [{'id': 'L4', 'name': 'NVIDIA L4', 'vram_gb': 24, 'eligible': True}],
            }
            mock_comfy = AsyncMock()
            self.mock_runtime = mock_rt
            self.mock_comfy = mock_comfy
            self.cu_ledger = cu_ledger
            self.llm_rt = llm_rt
            self.ext_mgr = ext_mgr
            self.wf_store = wf_store
            downloader = DriveModelDownloader(
                self.db,
                self.drive,
                lambda: self.mock_runtime,
                lambda: self.llm_rt,
                data_dir=root,
                allow_private_urls=True,
                http_client_factory=downloader_client_factory,
            )
            env_clean = {
                'CIVITAI_API_TOKEN': '',
                'DRAWING_CIVITAI_TOKEN': '',
                'HF_TOKEN': '',
                'DRAWING_HF_TOKEN': '',
                'DRAWING_USE_HF_MIRROR': '',
            }
            async def _block_live_colab_tun(*_a, **_kw):
                raise AssertionError('Blocked live Colab tunnel call in unit tests (0 CU guardrail)')

            with patch.dict(os.environ, env_clean, clear=False), patch.object(
                ColabRuntimeBase, '_tun', side_effect=_block_live_colab_tun
            ), patch.multiple(
                main,
                DATA=root,
                db=self.db,
                auth=self.auth,
                drive=self.drive,
                settings=self.settings_fn,
                runtime=mock_rt,
                comfy=mock_comfy,
                cu_ledger=cu_ledger,
                tasks=self.tasks,
                gallery=gallery,
                model_downloader=downloader,
                civitai_http_client_factory=None,
                hf_http_client_factory=None,
                ext_manager=ext_mgr,
                workflows=wf_store,
                llm_runtime=llm_rt,
                spawn=lambda coro: (coro.close() if hasattr(coro, 'close') else None),
            ):
                async with mcp_lifespan(main.app), httpx.AsyncClient(
                    transport=httpx.ASGITransport(app=main.app), base_url='https://studio.local'
                ) as client:
                    self.client = client
                    try:
                        yield
                    finally:
                        await downloader.shutdown()
                        await runs.close()
                        await gallery.close()

    async def rpc(self, method, params, path='/mcp', notify=False):
        data = {'jsonrpc': '2.0', 'method': method, 'params': params}
        if not notify:
            data['id'] = 1
        response = await self.client.post(path, headers=self.headers, json=data)
        self.assertEqual(response.status_code, 202 if notify else 200, response.text[:200])
        return None if notify else response.json()

    async def call(self, name, /, **args):
        packet = await self.rpc('tools/call', {'name': name, 'arguments': args})
        self.assertIn('result', packet)
        result = packet['result']
        self.assertFalse(result.get('isError'), result['content'][:1])
        return result['structuredContent']

    async def call_expect_error(self, name, /, **args) -> str:
        packet = await self.rpc('tools/call', {'name': name, 'arguments': args})
        if 'error' in packet:
            return json.dumps(packet['error'], ensure_ascii=False)
        result = packet['result']
        self.assertTrue(result.get('isError'), f'Expected {name} to fail, got {result}')
        return '\n'.join(c.get('text', '') for c in result.get('content', []))

    async def test_bearer_only_revocation_and_origins(self):
        async with self.studio():
            self.client.cookies.set('drawing_session', self.auth.issue_session())
            self.assertEqual((await self.client.get('/api/models')).status_code, 200)
            for path in ('/mcp', '/mcp/', '/api/mcp', '/api/mcp/'):
                response = await self.client.post(path, json={})
                self.assertEqual(response.status_code, 401)
                self.assertIn('Bearer', response.headers['www-authenticate'])
            self.client.cookies.clear()
            for origin in ('null', 'https://other.example', 'http://studio.local'):
                res = await self.client.post('/mcp', headers={**self.headers, 'origin': origin}, json={})
                self.assertEqual(res.status_code, 403)
            self.headers['origin'] = 'https://studio.local'
            self.assertEqual((await self.client.get('/api/models', headers=self.headers)).status_code, 200)
            self.assertEqual((await self.rpc('ping', {}))['result'], {})
            self.assertNotIn(self.token['key'], json.dumps(self.db.list('requests')))
            revoked = await self.client.delete('/api/keys/' + self.token['id'], headers=self.headers)
            self.assertEqual(revoked.status_code, 200)
            self.assertEqual((await self.client.get('/api/models', headers=self.headers)).status_code, 401)
            self.assertEqual((await self.client.post('/mcp', headers=self.headers, json={})).status_code, 401)

    async def test_initialize_and_tool_discovery(self):
        async with self.studio():
            packet = await self.rpc('initialize', {
                'protocolVersion': '2025-11-25', 'clientInfo': {'name': 'test', 'version': '1'},
                'capabilities': {},
            })
            self.assertIn('tools', packet['result']['capabilities'])
            self.headers['MCP-Protocol-Version'] = packet['result']['protocolVersion']
            await self.rpc('notifications/initialized', {}, notify=True)
            tools = (await self.rpc('tools/list', {}, '/api/mcp'))['result']['tools']
            by_name = {t['name']: t for t in tools}
            names = set(by_name)
            self.assertEqual(len(tools), 93)
            expected_all_domains = {
                # Domain 1: Image GPU Runtime & CU Ledger
                'studio_status', 'list_colab_accounts', 'list_runtime_gpus', 'get_cu_summary', 'get_runtime_logs',
                'start_runtime', 'race_runtime_gpus', 'stop_runtime', 'manage_runtime',
                # Domain 2: LLM Runtime & Chat
                'llm_status', 'list_llm_presets', 'get_llm_logs', 'update_llm_config',
                'start_llm_runtime', 'race_llm_gpus', 'stop_llm_runtime', 'manage_llm_runtime', 'llm_chat',
                # Domain 3: Workflows, Presets & Tasks
                'list_workflows', 'get_workflow', 'save_workflow', 'delete_workflow',
                'sync_default_workflows', 'list_seedvr2_catalog',
                'list_presets', 'save_preset', 'delete_preset',
                'submit_task', 'list_tasks', 'get_task', 'cancel_task',
                # Domain 4 + Hub: Models, Catalog, Downloads, GPU Sync, Civitai & HF
                'integrations_status', 'list_models', 'update_model', 'delete_model',
                'scan_drive_models', 'list_model_catalog', 'list_downloads',
                'enqueue_model_download', 'manage_model_download',
                'sync_models_to_gpu', 'cancel_model_sync', 'clear_model_gpu_cache',
                'search_civitai', 'resolve_civitai', 'pull_civitai_lora', 'pull_civitai_model',
                'upload_civitai_image', 'create_civitai_post', 'publish_civitai_post', 'get_civitai_post',
                'search_huggingface', 'resolve_huggingface', 'pull_huggingface_model', 'upload_to_huggingface',
                # Domain 5: Gallery, Projects & Video Post-Processing
                'list_gallery', 'get_gallery_item', 'update_gallery_item', 'batch_gallery_items',
                'delete_gallery_item', 'sync_gallery_drive', 'retry_gallery_archive',
                'list_projects', 'create_project', 'rename_project', 'delete_project',
                'concat_gallery_videos', 'extract_video_frame',
                # Domain 6: Manga Bookshelf
                'list_manga_books', 'get_manga_book', 'save_manga_book',
                'update_manga_progress', 'delete_manga_book',
                # Domain 7: Creative Studio & Multi-Page Comics
                'list_studio_blueprints', 'list_studio_characters', 'save_studio_character', 'delete_studio_character',
                'list_studio_versions', 'get_studio_version', 'save_studio_version', 'delete_studio_version',
                'compose_manga_page', 'export_webtoon_strip', 'storyboard',
                'create_comic', 'list_comics', 'get_comic', 'start_comic',
                'edit_comic_panel', 'pause_comic', 'delete_comic',
                # Domain 8: Extensions
                'list_extensions', 'reload_extensions',
            }
            self.assertEqual(names, expected_all_domains)

            # Security redlines: credential / password / API key / OAuth / raw shell routes MUST NOT exist
            forbidden_tools = {
                'get_settings', 'update_settings', 'run_shell', 'delete_image',
                'login', 'logout', 'create_key', 'list_keys', 'revoke_key',
                'oauth_start', 'oauth_exchange', 'oauth_import', 'update_integrations_tokens',
            }
            self.assertFalse(forbidden_tools & names)
            for sensitive_field in ('hf_token', 'frp_token', 'civitai_token', 'password', 'local_path', 'file_path'):
                for tool_def in tools:
                    self.assertNotIn(
                        sensitive_field,
                        tool_def['inputSchema'].get('properties', {}),
                        f"{tool_def['name']} leaked {sensitive_field} in inputSchema",
                    )

            # Verify ToolAnnotations accuracy across READ, LOOKUP, WRITE, PUBLISH, and EDIT
            for ro_tool in (
                'studio_status', 'list_colab_accounts', 'list_runtime_gpus', 'get_cu_summary', 'get_runtime_logs',
                'llm_status', 'list_llm_presets', 'get_llm_logs',
                'integrations_status', 'list_workflows', 'get_workflow', 'list_seedvr2_catalog',
                'list_presets', 'list_models', 'list_model_catalog', 'list_downloads',
                'list_tasks', 'get_task', 'list_gallery', 'get_gallery_item', 'list_projects',
                'list_manga_books', 'get_manga_book', 'list_studio_blueprints',
                'list_studio_characters', 'list_studio_versions', 'get_studio_version',
                'storyboard', 'list_comics', 'get_comic', 'list_extensions',
            ):
                self.assertTrue(by_name[ro_tool]['annotations']['readOnlyHint'], ro_tool)
                self.assertFalse(by_name[ro_tool]['annotations']['openWorldHint'], ro_tool)
            for lookup_tool in ('search_civitai', 'resolve_civitai', 'get_civitai_post', 'search_huggingface', 'resolve_huggingface'):
                self.assertTrue(by_name[lookup_tool]['annotations']['readOnlyHint'], lookup_tool)
                self.assertTrue(by_name[lookup_tool]['annotations']['openWorldHint'], lookup_tool)
            for write_tool in (
                'start_runtime', 'race_runtime_gpus', 'start_llm_runtime', 'race_llm_gpus', 'llm_chat', 'save_workflow', 'save_preset',
                'enqueue_model_download', 'sync_models_to_gpu', 'scan_drive_models',
                'pull_civitai_model', 'upload_civitai_image', 'create_civitai_post',
                'pull_huggingface_model', 'upload_to_huggingface', 'submit_task',
                'create_project', 'concat_gallery_videos', 'extract_video_frame',
                'save_manga_book', 'save_studio_character', 'compose_manga_page',
                'export_webtoon_strip', 'create_comic', 'start_comic',
            ):
                self.assertFalse(by_name[write_tool]['annotations']['readOnlyHint'], write_tool)
                self.assertFalse(by_name[write_tool]['annotations']['destructiveHint'], write_tool)
            for edit_tool in (
                'stop_runtime', 'manage_runtime', 'update_llm_config', 'stop_llm_runtime', 'manage_llm_runtime',
                'delete_workflow', 'delete_preset', 'cancel_task', 'update_model', 'delete_model',
                'manage_model_download', 'cancel_model_sync', 'clear_model_gpu_cache',
                'update_gallery_item', 'batch_gallery_items', 'delete_gallery_item',
                'rename_project', 'delete_project', 'update_manga_progress', 'delete_manga_book',
                'delete_studio_character', 'delete_studio_version',
                'edit_comic_panel', 'pause_comic', 'delete_comic', 'reload_extensions',
            ):
                self.assertFalse(by_name[edit_tool]['annotations']['readOnlyHint'], edit_tool)
                self.assertTrue(by_name[edit_tool]['annotations']['destructiveHint'], edit_tool)
            self.assertTrue(by_name['publish_civitai_post']['annotations']['idempotentHint'])

            for t in tools:
                self.assertNotIn('ctx', t['inputSchema']['properties'])
            invalid = await self.rpc('tools/call', {'name': 'list_models', 'arguments': {'limit': 500}})
            self.assertTrue('error' in invalid or invalid['result'].get('isError'))

    async def test_task_dispatch_and_private_fields(self):
        async with self.studio():
            self.db.save('models', {'id': 'm1', 'name': 'demo', 'local_path': '/private', 'token': 'private'})
            self.assertEqual((await self.call('list_models'))['items'], [{'id': 'm1', 'name': 'demo'}])
            self.tasks.submit.return_value = {'id': 'job_1', 'status': 'queued', 'prompt': {'private': True}}
            task = await self.call('submit_task', prompt='A station', seed=0, workflow_id='moss-sft')
            self.assertEqual(task, {'id': 'job_1', 'status': 'queued', 'results': []})
            self.tasks.submit.assert_awaited_once_with({'prompt': 'A station', 'seed': 0, 'workflow_id': 'moss-sft'})
            self.db.save('tasks', task)
            self.assertEqual((await self.call('get_task', task_id='job_1'))['status'], 'queued')
            self.assertEqual((await self.call('list_tasks'))['total'], 1)
            self.tasks.cancel.return_value = {**task, 'status': 'cancelled'}
            self.assertEqual((await self.call('cancel_task', task_id='job_1'))['status'], 'cancelled')
            self.tasks.cancel.assert_awaited_once_with('job_1')

    async def test_mcp_comic_with_existing_artwork(self):
        async with self.studio():
            original = Path(main.gallery.root) / 'image.png'
            Image.new('RGB', (360, 420), 'lightblue').save(original)
            self.db.save('gallery', {'id': 'image_1', 'media_type': 'image', 'local_path': str(original)})
            draft = await self.call('create_comic', title='Station', script='一列火车驶进车站。')
            self.assertEqual(draft['status'], 'draft')
            comic_id = draft['id']
            self.assertEqual((await self.call('list_comics'))['items'][0]['id'], comic_id)
            self.assertEqual((await self.call('get_comic', comic_id=comic_id))['total_panels'], 1)
            edits = dict(comic_id=comic_id, revision=draft['revision'], page=1, panel=1,
                         image_id='image_1', dialogue='到了。')
            edited = await self.call('edit_comic_panel', **edits)
            self.assertEqual(edited['ready_panels'], 1)
            stale = await self.rpc('tools/call', {'name': 'edit_comic_panel', 'arguments': edits})
            self.assertTrue(stale['result']['isError'])
            await self.call('start_comic', comic_id=comic_id, revision=edited['revision'])
            if comic_id in runs.workers:
                await asyncio.wait_for(runs.workers[comic_id], timeout=15)
            final = await self.call('get_comic', comic_id=comic_id)
            self.assertEqual(final['status'], 'completed')
            self.assertTrue(final['chapters'][0]['book_id'])
            self.tasks.submit.assert_not_awaited()

    async def test_integrations_status_and_multi_type_civitai_pull_via_mcp(self):
        weight_bytes = b'SAFETENSORS_WEIGHT_DATA_12345678'
        weight_sha = __import__('hashlib').sha256(weight_bytes).hexdigest()

        async def dl_handler(method, url, *, headers=None, stream=False, **kwargs):
            if method == 'HEAD':
                return _FakeHttpResponse(200, {}, headers={'content-length': str(len(weight_bytes))})
            return _FakeHttpResponse(200, {}, headers={'content-length': str(len(weight_bytes))}, body=weight_bytes)

        async with self.studio(downloader_client_factory=lambda **kw: _AsyncClientMock(dl_handler)):
            st0 = await self.call('integrations_status')
            self.assertFalse(st0['civitai_configured'])
            self.assertFalse(st0['hf_configured'])
            self.assertEqual(st0['hf_endpoint'], 'https://huggingface.co')
            self.assertEqual(st0['hf_endpoint_mode'], 'official')

            raw_civ = 'civitai_secret_live_key_8899'
            raw_hf = 'hf_secret_live_token_4455'
            update_integrations_tokens(
                {'civitai_token': raw_civ, 'hf_token': raw_hf, 'use_hf_mirror': True},
                self.drive,
                self.settings_fn,
            )
            st1 = await self.call('integrations_status')
            self.assertTrue(st1['civitai_configured'])
            self.assertTrue(st1['hf_configured'])
            self.assertEqual(st1['civitai_token_preview'], 'civi...8899')
            self.assertEqual(st1['hf_token_preview'], 'hf_s...4455')
            self.assertEqual(st1['hf_endpoint'], 'https://hf-mirror.com')
            self.assertEqual(st1['hf_endpoint_mode'], 'mirror')
            self.assertNotIn(raw_civ, json.dumps(st1))
            self.assertNotIn(raw_hf, json.dumps(st1))

            seen_civitai_queries = []
            type_fixtures = {
                101: ('LORA', 'loras', 'style_lora.safetensors'),
                102: ('LoCon', 'loras', 'style_locon.safetensors'),
                103: ('Checkpoint', 'checkpoints', 'base_ilxl.safetensors'),
                104: ('VAE', 'vae', 'anime_vae.safetensors'),
                105: ('TextualInversion', 'embeddings', 'neg_embed.pt'),
                106: ('Upscaler', 'upscale_models', '4x_anime_sharp.pth'),
            }

            async def civitai_handler(method, url, *, params=None, headers=None, **kwargs):
                self.assertEqual(headers.get('Authorization'), f'Bearer {raw_civ}')
                if url.endswith('/models'):
                    seen_civitai_queries.append(list(params or []))
                    return _FakeHttpResponse(200, {
                        'items': [
                            _sample_civitai_model_payload(
                                model_id=mid,
                                version_id=mid * 10,
                                filename=fname,
                                sha256=weight_sha,
                                size_bytes=len(weight_bytes),
                                model_type=mtype,
                            )
                            for mid, (mtype, _, fname) in type_fixtures.items()
                        ],
                        'metadata': {'totalItems': len(type_fixtures)},
                    })
                for mid, (mtype, _, fname) in type_fixtures.items():
                    if url.endswith(f'/models/{mid}'):
                        return _FakeHttpResponse(200, _sample_civitai_model_payload(
                            model_id=mid,
                            version_id=mid * 10,
                            filename=fname,
                            sha256=weight_sha,
                            size_bytes=len(weight_bytes),
                            model_type=mtype,
                        ))
                return _FakeHttpResponse(404, {})

            main.civitai_http_client_factory = lambda: _AsyncClientMock(civitai_handler)

            search_res = await self.call('search_civitai', q='anime', types='LORA,LoCon,Checkpoint,VAE,Embedding,Upscaler', limit=10)
            self.assertEqual(len(search_res['items']), 6)
            sent_types = [v for k, v in seen_civitai_queries[-1] if k == 'types']
            self.assertEqual(sent_types, ['LORA', 'LoCon', 'Checkpoint', 'VAE', 'TextualInversion', 'Upscaler'])

            # Resolve & pull every model type and verify Drive folder mapping
            for mid, (mtype, expected_kind, fname) in type_fixtures.items():
                resolved = await self.call('resolve_civitai', source=f'https://civitai.com/models/{mid}')
                self.assertEqual(resolved['kind'], expected_kind)
                pulled = await self.call('pull_civitai_model', source=str(mid))
                self.assertEqual(pulled['resolved']['type'], mtype)
                self.assertEqual(pulled['resolved']['kind'], expected_kind)
                self.assertEqual(pulled['job']['kind'], expected_kind)
                self.assertEqual(pulled['job']['filename'], fname)

            await asyncio.sleep(0.15)
            dls = await self.call('list_downloads')
            self.assertEqual(dls['total'], 6)

    async def test_huggingface_search_resolve_pull_and_regular_plus_lfs_uploads_via_mcp(self):
        hf_weight = b'HF_GGUF_OR_SAFETENSORS_PAYLOAD_0123456789'
        hf_sha = __import__('hashlib').sha256(hf_weight).hexdigest()
        raw_hf = 'hf_super_secret_write_token_9911'

        async def dl_handler(method, url, *, headers=None, **kwargs):
            self.assertEqual(headers.get('Authorization'), f'Bearer {raw_hf}')
            self.assertTrue(url.startswith('https://hf-mirror.com/PrivateOrg/MyFluxLora/resolve/main/'))
            return _FakeHttpResponse(200, {}, headers={'content-length': str(len(hf_weight))}, body=hf_weight)

        async with self.studio(downloader_client_factory=lambda **kw: _AsyncClientMock(dl_handler)):
            # 1. Missing HF token blocks upload with clear hint
            orig_png = self.root / 'images' / 'gal_art_1.png'
            orig_png.parent.mkdir(parents=True, exist_ok=True)
            Image.new('RGB', (128, 128), 'coral').save(orig_png, format='PNG')
            # Archive to fake Drive and delete local copy to verify automatic Drive restore!
            drv_up = await self.drive.upload(orig_png, 'originals', 'gal_art_1.png')
            orig_png.unlink()
            self.db.save('gallery', {
                'id': 'gal_art_1',
                'filename': 'gal_art_1.png',
                'local_path': str(orig_png),
                'local_cached': False,
                'drive_file_id': drv_up['id'],
                'archive_status': 'saved',
                'media_type': 'image',
                'width': 128,
                'height': 128,
                'project': 'HF合集',
                'tags': ['illustrious'],
                'params': {'prompt': '1girl, starry sky', 'steps': 28, 'seed': 77},
            })

            missing_msg = await self.call_expect_error(
                'upload_to_huggingface',
                repo_id='artist/my-art-dataset',
                gallery_id='gal_art_1',
            )
            self.assertIn('HuggingFace Token', missing_msg)

            # Configure HF token + mirror mode
            update_integrations_tokens(
                {'hf_token': raw_hf, 'use_hf_mirror': True},
                self.drive,
                self.settings_fn,
            )

            hf_calls = []
            s3_uploaded = {}

            async def hf_handler(method, url, *, params=None, headers=None, json_body=None, content=None, **kwargs):
                hf_calls.append((method, url, params, dict(headers or {}), json_body, content))
                if method == 'GET' and url == 'https://hf-mirror.com/api/models':
                    self.assertEqual(headers.get('Authorization'), f'Bearer {raw_hf}')
                    return _FakeHttpResponse(200, [
                        {
                            'id': 'PrivateOrg/MyFluxLora',
                            'author': 'PrivateOrg',
                            'pipeline_tag': 'text-to-image',
                            'library_name': 'peft',
                            'downloads': 4200,
                            'likes': 128,
                            'private': True,
                            'gated': False,
                            'tags': ['lora', 'flux', 'safetensors'],
                            'lastModified': '2026-12-30T10:00:00Z',
                        }
                    ])
                if method == 'GET' and url == 'https://hf-mirror.com/api/models/PrivateOrg/MyFluxLora':
                    self.assertEqual(headers.get('Authorization'), f'Bearer {raw_hf}')
                    return _FakeHttpResponse(200, {
                        'id': 'PrivateOrg/MyFluxLora',
                        'author': 'PrivateOrg',
                        'private': True,
                        'pipeline_tag': 'text-to-image',
                        'library_name': 'peft',
                        'tags': ['lora', 'flux'],
                        'downloads': 4200,
                        'likes': 128,
                        'siblings': [
                            {'rfilename': 'README.md', 'size': 420},
                            {
                                'rfilename': 'loras/flux_private_style.safetensors',
                                'size': len(hf_weight),
                                'lfs': {'size': len(hf_weight), 'sha256': hf_sha},
                            },
                        ],
                    })
                if method == 'POST' and url == 'https://huggingface.co/api/repos/create':
                    self.assertEqual(headers.get('Authorization'), f'Bearer {raw_hf}')
                    return _FakeHttpResponse(200, {'url': f"https://huggingface.co/{json_body['organization']}/{json_body['name']}"})
                if method == 'POST' and '/preupload/' in url:
                    files_resp = []
                    for f in json_body['files']:
                        mode = 'lfs' if f['path'].endswith('.cbz') else 'regular'
                        files_resp.append({'path': f['path'], 'uploadMode': mode, 'shouldIgnore': False})
                    return _FakeHttpResponse(200, {'files': files_resp})
                if method == 'POST' and url.endswith('.git/info/lfs/objects/batch'):
                    obj = json_body['objects'][0]
                    return _FakeHttpResponse(200, {
                        'transfer': 'basic',
                        'objects': [
                            {
                                'oid': obj['oid'],
                                'size': obj['size'],
                                'actions': {
                                    'upload': {
                                        'href': f"https://s3.hf.test/lfs/{obj['oid']}",
                                        'header': {'x-amz-meta-test': '1'},
                                    }
                                },
                            }
                        ],
                    })
                if method == 'PUT' and url.startswith('https://s3.hf.test/lfs/'):
                    # Presigned S3 upload MUST NOT leak HF Bearer token!
                    self.assertNotIn('Authorization', headers)
                    s3_uploaded[url] = bytes(content or b'')
                    return _FakeHttpResponse(200, {}, headers={'ETag': '"etag-1"'})
                if method == 'POST' and '/commit/' in url:
                    self.assertEqual(headers.get('Content-Type'), 'application/x-ndjson')
                    return _FakeHttpResponse(200, {
                        'commitOid': 'c0ffee1234567890',
                        'commitUrl': 'https://huggingface.co/datasets/artist/my-art-dataset/commit/c0ffee1234567890',
                    })
                raise AssertionError(f'Unexpected HF mock request: {method} {url}')

            main.hf_http_client_factory = lambda: _AsyncClientMock(hf_handler)

            # 2. Search HF
            found = await self.call('search_huggingface', q='flux', task='text-to-image', tags='lora', library='peft')
            self.assertEqual(found['endpoint'], 'https://hf-mirror.com')
            self.assertTrue(found['use_hf_mirror'])
            self.assertEqual(found['items'][0]['repo_id'], 'PrivateOrg/MyFluxLora')

            # 3. Resolve HF private repo
            resolved = await self.call('resolve_huggingface', source='https://huggingface.co/PrivateOrg/MyFluxLora')
            self.assertEqual(resolved['repo_id'], 'PrivateOrg/MyFluxLora')
            self.assertEqual(resolved['total_weight_files'], 1)
            self.assertEqual(resolved['selected_file']['recommended_kind'], 'loras')
            self.assertEqual(resolved['selected_file']['sha256'], hf_sha)

            # 4. Pull HF model into Drive
            pulled = await self.call('pull_huggingface_model', source='PrivateOrg/MyFluxLora')
            self.assertEqual(pulled['resolved']['kind'], 'loras')
            self.assertEqual(pulled['resolved']['filename'], 'flux_private_style.safetensors')
            await asyncio.sleep(0.15)
            self.assertTrue(any(m.get('filename') == 'flux_private_style.safetensors' for m in self.db.list('models')))

            # 5. Upload gallery artwork (auto-restored from Drive!) via regular base64 NDJSON commit + metadata + README
            up_art = await self.call(
                'upload_to_huggingface',
                repo_id='artist/my-art-dataset',
                repo_type='dataset',
                gallery_id='gal_art_1',
                path_in_repo='artworks/',
                commit_message='Add starry illustration',
                private=True,
                include_metadata=True,
                include_readme=True,
            )
            self.assertEqual(up_art['commit_oid'], 'c0ffee1234567890')
            self.assertEqual([f['path'] for f in up_art['files']], ['artworks/gal_art_1.png', 'artworks/gal_art_1.json', 'README.md'])
            self.assertTrue(all(f['upload_mode'] == 'regular' for f in up_art['files']))
            commit_call = next(c for c in hf_calls if '/commit/' in c[1])
            ndjson_rows = [json.loads(line) for line in commit_call[5].decode('utf-8').strip().splitlines()]
            self.assertEqual(ndjson_rows[0]['key'], 'header')
            self.assertEqual([r['key'] for r in ndjson_rows[1:]], ['file', 'file', 'file'])

            # 6. Upload manga book as CBZ via LFS batch + S3 PUT + lfsFile NDJSON commit
            p1 = self.root / 'images' / 'manga_p1.png'
            p2 = self.root / 'images' / 'manga_p2.png'
            Image.new('RGB', (320, 480), 'white').save(p1, format='PNG')
            Image.new('RGB', (320, 480), 'ivory').save(p2, format='PNG')
            self.db.save('gallery', {'id': 'manga_p1', 'filename': 'manga_p1.png', 'local_path': str(p1), 'media_type': 'image', 'width': 320, 'height': 480})
            self.db.save('gallery', {'id': 'manga_p2', 'filename': 'manga_p2.png', 'local_path': str(p2), 'media_type': 'image', 'width': 320, 'height': 480})
            self.db.save('manga_books', {
                'id': 'book_ep1',
                'title': 'Starlight Ep1',
                'kind': 'doujinshi',
                'author': 'Studio',
                'reading_mode': 'rtl',
                'page_ids': ['manga_p1', 'manga_p2'],
                'cover_id': 'manga_p1',
            })

            hf_calls.clear()
            up_cbz = await self.call(
                'upload_to_huggingface',
                repo_id='artist/my-art-dataset',
                repo_type='dataset',
                manga_book_id='book_ep1',
                path_in_repo='volumes/ep1.cbz',
            )
            self.assertEqual(up_cbz['source_kind'], 'manga_book')
            self.assertEqual(up_cbz['files'][0]['path'], 'volumes/ep1.cbz')
            self.assertEqual(up_cbz['files'][0]['upload_mode'], 'lfs')
            self.assertEqual(len(s3_uploaded), 1)
            uploaded_cbz_bytes = next(iter(s3_uploaded.values()))
            with zipfile.ZipFile(io.BytesIO(uploaded_cbz_bytes), 'r') as zf:
                self.assertIn('ComicInfo.xml', zf.namelist())
            cbz_commit = next(c for c in hf_calls if '/commit/' in c[1])
            cbz_ndjson = [json.loads(line) for line in cbz_commit[5].decode('utf-8').strip().splitlines()]
            self.assertEqual(cbz_ndjson[1]['key'], 'lfsFile')
            self.assertEqual(cbz_ndjson[1]['value']['path'], 'volumes/ep1.cbz')

            # Zero token leak check across responses & requests table
            self.assertNotIn(raw_hf, json.dumps(up_art))
            self.assertNotIn(raw_hf, json.dumps(up_cbz))
            self.assertNotIn(raw_hf, json.dumps(self.db.list('requests')))

    async def test_civitai_upload_and_post_lifecycle_metadata_and_security_isolation(self):
        async with self.studio():
            # Seed installed model & LoRA with Civitai version IDs so PNG metadata links them automatically
            self.db.save('models', {
                'id': 'ckpt_ilxl',
                'name': 'WAI Illustrious v17',
                'filename': 'wai_illustrious_sdxl_v17.safetensors',
                'kind': 'checkpoints',
                'civitai_version_id': 3201888,
                'drive_file_id': 'drv_ckpt',
            })
            self.db.save('models', {
                'id': 'lora_wangzhe',
                'name': 'WangZhe 2.5D',
                'filename': 'moss_wangzhe_25d.safetensors',
                'kind': 'loras',
                'civitai_version_id': 3430983,
                'drive_file_id': 'drv_lora',
            })

            img_path = self.root / 'images' / 'post_pic_1.png'
            img_path.parent.mkdir(parents=True, exist_ok=True)
            Image.new('RGB', (512, 768), 'navy').save(img_path, format='PNG')
            drv_img = await self.drive.upload(img_path, 'originals', 'post_pic_1.png')
            img_path.unlink()  # Force Drive restore!

            self.db.save('gallery', {
                'id': 'post_pic_1',
                'filename': 'post_pic_1.png',
                'local_path': str(img_path),
                'local_cached': False,
                'drive_file_id': drv_img['id'],
                'archive_status': 'saved',
                'media_type': 'image',
                'width': 512,
                'height': 768,
                'params': {
                    'prompt': '1girl, lantern courtyard, masterpiece',
                    'negative_prompt': 'lowres, bad anatomy',
                    'model': 'wai_illustrious_sdxl_v17.safetensors',
                    'loras': ['moss_wangzhe_25d.safetensors:0.85'],
                    'steps': 28,
                    'cfg': 5.5,
                    'sampler': 'euler_ancestral',
                    'scheduler': 'karras',
                    'seed': 123456789,
                },
            })
            self.db.save('gallery', {
                'id': 'video_item_1',
                'filename': 'clip.mp4',
                'local_path': str(self.root / 'images' / 'clip.mp4'),
                'media_type': 'video',
            })

            # 1. Missing Civitai API Key intercepted with clear prompt
            no_key_err = await self.call_expect_error(
                'create_civitai_post',
                gallery_ids=['post_pic_1'],
                title='Night Lanterns',
            )
            self.assertIn('Civitai API Key', no_key_err)

            raw_civ = 'civitai_post_secret_token_7766'
            update_integrations_tokens({'civitai_token': raw_civ}, self.drive, self.settings_fn)

            mcp_calls = []
            uploaded_png_streams = []

            async def civitai_mcp_handler(method, url, *, headers=None, json_body=None, **kwargs):
                self.assertEqual(url, 'https://mcp.civitai.com/mcp')
                self.assertEqual(headers.get('Authorization'), f'Bearer {raw_civ}')
                rpc_method = json_body['method']
                mcp_calls.append((rpc_method, json_body.get('params') or {}, dict(headers or {})))

                if rpc_method == 'initialize':
                    return _FakeHttpResponse(
                        200,
                        {
                            'jsonrpc': '2.0',
                            'id': json_body['id'],
                            'result': {
                                'protocolVersion': '2025-03-26',
                                'capabilities': {'tools': {}},
                                'serverInfo': {'name': 'civitai-mcp-server', 'version': '0.2.0'},
                            },
                        },
                        headers={'Mcp-Session-Id': 'civ-sess-42'},
                    )
                if rpc_method == 'notifications/initialized':
                    return _FakeHttpResponse(202, {})
                if rpc_method == 'tools/call':
                    self.assertEqual(headers.get('Mcp-Session-Id'), 'civ-sess-42')
                    t_name = json_body['params']['name']
                    t_args = json_body['params']['arguments']
                    if t_name == 'upload_image':
                        raw_img = base64.b64decode(t_args['data'])
                        uploaded_png_streams.append(raw_img)
                        payload = {
                            'uuid': f'11111111-2222-4333-8444-{len(uploaded_png_streams):012d}',
                            'width': 512,
                            'height': 768,
                        }
                        return _FakeHttpResponse(200, {
                            'jsonrpc': '2.0',
                            'id': json_body['id'],
                            'result': {'content': [{'type': 'text', 'text': json.dumps(payload)}], 'isError': False},
                        })
                    if t_name == 'create_post':
                        # Verify strict Civitai MCP create_post schema (additionalProperties: false!)
                        allowed_top = {'title', 'detail', 'images', 'tags', 'modelVersionId', 'collectionId', 'publish'}
                        self.assertTrue(set(t_args.keys()) <= allowed_top, f'Illegal top keys: {set(t_args) - allowed_top}')
                        allowed_img = {'uuid', 'url', 'width', 'height', 'type', 'techniques', 'hideMeta'}
                        for img_entry in t_args['images']:
                            self.assertTrue(set(img_entry.keys()) <= allowed_img)
                        post_data = {
                            'id': 987654,
                            'url': 'https://civitai.com/posts/987654',
                            'title': t_args.get('title', ''),
                            'publishedAt': '2026-12-31T12:00:00Z' if t_args.get('publish') else None,
                            'processingImageIds': [1001],
                        }
                        return _FakeHttpResponse(200, {
                            'jsonrpc': '2.0',
                            'id': json_body['id'],
                            'result': {'structuredContent': post_data, 'content': [{'type': 'text', 'text': json.dumps(post_data)}]},
                        })
                    if t_name == 'publish_post':
                        pub_data = {
                            'id': t_args['id'],
                            'url': f"https://civitai.com/posts/{t_args['id']}",
                            'publishedAt': '2026-12-31T12:05:00Z',
                        }
                        return _FakeHttpResponse(200, {
                            'jsonrpc': '2.0',
                            'id': json_body['id'],
                            'result': {'structuredContent': pub_data, 'content': [{'type': 'text', 'text': json.dumps(pub_data)}]},
                        })
                    if t_name == 'get_post':
                        get_data = {
                            'id': t_args['id'],
                            'title': 'Night Lanterns',
                            'publishedAt': '2026-12-31T12:05:00Z',
                            'imageCount': 1,
                            'author': {'username': 'studio_artist'},
                        }
                        return _FakeHttpResponse(200, {
                            'jsonrpc': '2.0',
                            'id': json_body['id'],
                            'result': {'structuredContent': get_data, 'content': [{'type': 'text', 'text': json.dumps(get_data)}]},
                        })
                raise AssertionError(f'Unexpected RPC {rpc_method}')

            main.civitai_http_client_factory = lambda: _AsyncClientMock(civitai_mcp_handler)

            # 2. Create draft post via MCP and verify embedded PNG A1111 + Civitai resources metadata
            draft_post = await self.call(
                'create_civitai_post',
                gallery_ids=['post_pic_1'],
                title='Night Lanterns',
                description='Generated in Drawing Studio',
                tags=['anime', 'lantern'],
                nsfw=True,
                publish=False,
                model_version_id=3430983,
            )
            self.assertEqual(draft_post['post_id'], 987654)
            self.assertEqual(draft_post['status'], 'draft')
            self.assertFalse(draft_post['published'])
            self.assertIn('nsfw', draft_post['tags'])
            self.assertTrue(draft_post['images'][0]['metadata_embedded'])

            # Inspect actual PNG bytes uploaded to Civitai
            self.assertEqual(len(uploaded_png_streams), 1)
            with Image.open(io.BytesIO(uploaded_png_streams[0])) as uploaded_pil:
                embedded_params = uploaded_pil.info.get('parameters', '')
            self.assertIn('1girl, lantern courtyard, masterpiece', embedded_params)
            self.assertIn('Negative prompt: lowres, bad anatomy', embedded_params)
            self.assertIn('Steps: 28', embedded_params)
            self.assertIn('CFG scale: 5.5', embedded_params)
            self.assertIn('Seed: 123456789', embedded_params)
            self.assertIn('"modelVersionId":3201888', embedded_params)
            self.assertIn('"modelVersionId":3430983', embedded_params)

            # 3. Publish draft post & fetch post details
            published_post = await self.call('publish_civitai_post', post_id=987654)
            self.assertEqual(published_post['post_id'], 987654)
            self.assertEqual(published_post['status'], 'published')
            self.assertTrue(published_post['published'])

            fetched_post = await self.call('get_civitai_post', post_id=987654)
            self.assertEqual(fetched_post['post_id'], 987654)
            self.assertEqual(fetched_post['author'], 'studio_artist')
            self.assertEqual(fetched_post['image_count'], 1)

            # 4. Security boundaries: path traversal, video rejection, host file_path rejection, tampered DB path, zero secret leak
            err_traversal = await self.call_expect_error('create_civitai_post', gallery_ids=['../../etc/passwd'])
            self.assertTrue(err_traversal)

            err_video = await self.call_expect_error('upload_civitai_image', gallery_ids=['video_item_1'])
            self.assertIn('图片', err_video)

            err_path_in_repo = await self.call_expect_error(
                'upload_to_huggingface',
                repo_id='artist/my-art',
                gallery_id='post_pic_1',
                path_in_repo='../../etc/shadow',
            )
            self.assertTrue(err_path_in_repo)

            # REST direct host path parameters must be rejected with 400
            for ep_path, bad_body in [
                ('/api/civitai/upload', {'file_path': '/etc/passwd'}),
                ('/api/civitai/posts', {'local_path': '/etc/passwd', 'gallery_ids': ['post_pic_1']}),
                ('/api/huggingface/upload', {'repo_id': 'a/b', 'path': '/etc/passwd', 'gallery_id': 'post_pic_1'}),
            ]:
                bad_res = await self.client.post(ep_path, headers=self.headers, json=bad_body)
                self.assertEqual(bad_res.status_code, 400)
                self.assertEqual(bad_res.json().get('code'), 'forbidden_local_path')

            # Even a tampered SQLite gallery record pointing outside gallery.root is blocked
            with tempfile.NamedTemporaryFile(suffix='.png', delete=False) as outside_fp:
                outside_path = Path(outside_fp.name)
            try:
                Image.new('RGB', (32, 32), 'red').save(outside_path, format='PNG')
                self.db.save('gallery', {
                    'id': 'tampered_outside',
                    'filename': 'out.png',
                    'local_path': str(outside_path),
                    'media_type': 'image',
                })
                tampered_err = await self.call_expect_error('upload_civitai_image', gallery_ids=['tampered_outside'])
                self.assertIn('受控', tampered_err)
            finally:
                outside_path.unlink(missing_ok=True)

            # Upstream error echoing raw token must NEVER leak into MCP error or requests table
            async def leaky_upstream_handler(method, url, **kwargs):
                return _FakeHttpResponse(500, {'error': f'Upstream crash with Bearer {raw_civ}'})

            main.civitai_http_client_factory = lambda: _AsyncClientMock(leaky_upstream_handler)
            leak_err = await self.call_expect_error('get_civitai_post', post_id=987654)
            self.assertNotIn(raw_civ, leak_err)
            rest_err = await self.client.get('/api/civitai/posts/987654', headers=self.headers)
            self.assertNotIn(raw_civ, rest_err.text)
            self.assertNotIn(raw_civ, json.dumps(self.db.list('requests')))

    async def test_no_mcp_sdk_android_termux_compatibility(self):
        # backend/main.py and backend/mcp_gateway.py must never import mcp at module top level
        main_src = Path(main.__file__).read_text(encoding='utf-8')
        gw_src = (Path(main.__file__).parent / 'mcp_gateway.py').read_text(encoding='utf-8')
        self.assertNotIn('\nimport mcp', main_src)
        self.assertNotIn('\nfrom mcp', main_src)
        self.assertNotIn('mcp_tools', main_src)
        self.assertNotIn('mcp_domains', main_src)
        self.assertNotIn('\nimport mcp', gw_src)
        self.assertNotIn('\nfrom mcp', gw_src)

        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            db = Database(root / 'data.sqlite3')
            auth = Auth(db)
            tok = auth.key('termux')
            with patch('backend.mcp_gateway.has_mcp_sdk', return_value=False), patch.multiple(
                main, db=db, auth=auth, runtime=None, drive=None
            ):
                async with mcp_lifespan(main.app), httpx.AsyncClient(
                    transport=httpx.ASGITransport(app=main.app), base_url='https://studio.local'
                ) as client:
                    headers = {'Authorization': 'Bearer ' + tok['key']}
                    st = await client.get('/api/settings', headers=headers)
                    self.assertEqual(st.status_code, 200)
                    self.assertFalse(st.json()['mcp_available'])
                    r_mcp = await client.post('/mcp', headers=headers, json={'jsonrpc': '2.0', 'id': 1, 'method': 'ping'})
                    self.assertEqual(r_mcp.status_code, 503)

    async def test_domain1_image_runtime_and_cu_ledger_zero_cu(self):
        async with self.studio():
            self.cu_ledger.start_session(
                'image',
                account_id='slot_a',
                gpu='G4',
                endpoint='m-s-secret-endpoint-cu',
                started_at=1000.0,
                start_balance=100.0,
            )
            self.cu_ledger.end_session('image', reason='stopped', ended_at=2800.0)
            self.mock_runtime.status.return_value = {
                'state': 'ready',
                'gpu': 'G4',
                'actual_gpu': 'NVIDIA Blackwell G4',
                'mode': 'temporary',
                'high_ram': True,
                'colab_account': 'slot_a',
                'active_colab_account': 'slot_a',
                'endpoint': 'm-s-secret-endpoint-never-leak',
                'runtime_id': 'm-s-secret-endpoint-never-leak',
                'instance_id': 'm-s-secret-endpoint-never-leak',
                'started_at': 1000.0,
                'ready_at': 1045.0,
                'error': 'Recovered from /root/private/colab.json with Bearer ya29.secret_123',
                'logs': [
                    {'time': 1001.0, 'state': 'allocating', 'message': 'Booting'},
                    {'time': 1045.0, 'state': 'ready', 'message': 'Token ya29.secret_123 at /root/private/key'},
                ],
            }

            st = await self.call('studio_status')
            self.assertEqual(st['state'], 'ready')
            self.assertEqual(st['gpu'], 'G4')
            self.assertEqual(st['mode'], 'temporary')
            self.assertEqual(st['queue_count'], 0)
            self.assertEqual(st['account_id'], 'slot_a')
            self.assertEqual(st['idle_minutes'], 45)
            self.assertEqual(st['started_at'], 1000.0)
            self.assertEqual(st['ready_at'], 1045.0)
            self.assertNotIn('endpoint', st)
            self.assertNotIn('runtime_id', st)
            self.assertNotIn('ya29.secret_123', json.dumps(st))
            self.assertNotIn('/root/private', json.dumps(st))

            gpus = await self.call('list_runtime_gpus', account_id='slot_a')
            self.assertTrue(gpus['configured'])
            self.assertEqual(gpus['gpus'][0]['id'], 'L4')

            cu = await self.call('get_cu_summary')
            self.assertGreater(cu['combined_total_cu_used'], 0)
            self.assertNotIn('m-s-secret-endpoint-cu', json.dumps(cu))

            logs = await self.call('get_runtime_logs', limit=1)
            self.assertEqual(logs['total'], 2)
            self.assertEqual(len(logs['items']), 1)
            self.assertNotIn('ya29.secret_123', json.dumps(logs))
            self.assertNotIn('/root/private', json.dumps(logs))

            self.mock_runtime.reserve_start = lambda gpu, mode, account_id=None, **kw: {
                'state': 'allocating',
                'gpu': gpu,
                'mode': mode,
                'colab_account': account_id or 'default',
                'gpu_strategy': kw.get('gpu_strategy'),
                'candidate_gpus': kw.get('fallback_gpus') or [gpu],
                'min_vram_gb': kw.get('min_vram_gb', 0),
                'high_ram': bool(kw.get('high_ram')),
                'endpoint': 'm-s-secret-start',
            }
            self.mock_runtime.start = AsyncMock(return_value={'state': 'ready'})
            started = await self.call(
                'start_runtime',
                gpu='g4',
                mode='persistent',
                gpu_strategy='fallback',
                fallback_gpus=['G4', 'A100'],
                min_vram_gb=40,
                high_ram=True,
                auto_retry=True,
                account_id='slot_a',
            )
            self.assertEqual(started['state'], 'allocating')
            self.assertEqual(started['gpu'], 'G4')
            self.assertEqual(started['account_id'], 'slot_a')
            self.assertNotIn('endpoint', started)

            self.mock_runtime.restart_comfy.return_value = {'state': 'ready', 'gpu': 'G4', 'endpoint': 'secret'}
            self.assertEqual((await self.call('manage_runtime', action='restart'))['state'], 'ready')
            self.mock_runtime.reset.return_value = {'state': 'off', 'gpu': 'G4'}
            self.assertEqual((await self.call('manage_runtime', action='recover'))['state'], 'off')
            self.assertEqual((await self.call('manage_runtime', action='reset'))['state'], 'off')
            self.mock_runtime.stop.return_value = {'state': 'off', 'gpu': 'G4'}
            self.assertEqual((await self.call('stop_runtime'))['state'], 'off')

    async def test_domain2_llm_runtime_config_and_chat_zero_cu(self):
        async with self.studio():
            # Seed private tokens directly in backend config and verify MCP NEVER leaks or overwrites them
            raw_hf = 'hf_secret_llm_config_token_1122'
            raw_frp = 'frp_secret_tunnel_token_3344'
            self.llm_rt.update_config({'hf_token': raw_hf, 'frp_token': raw_frp, 'frp_enabled': True})

            presets = await self.call('list_llm_presets')
            self.assertGreaterEqual(len(presets['presets']), 5)
            self.assertNotIn(raw_hf, json.dumps(presets))
            self.assertNotIn(raw_frp, json.dumps(presets))

            st = await self.call('llm_status')
            self.assertEqual(st['state'], 'off')
            self.assertTrue(st['config']['has_hf_token'])
            self.assertNotIn(raw_hf, json.dumps(st))
            self.assertNotIn(raw_frp, json.dumps(st))
            self.assertNotIn('frp_token', json.dumps(st))

            # Offline llm_chat gives safe coded 503 hint
            not_ready_msg = await self.call_expect_error('llm_chat', prompt='扩写赛博夜景提示词')
            self.assertIn('大模型服务未就绪', not_ready_msg)

            # Safe config update
            updated = await self.call(
                'update_llm_config',
                preset_id='qwen4-35b-a3b-l4-ninfer',
                ctx_size=65536,
                enable_thinking=True,
                enable_vision=True,
            )
            self.assertEqual(updated['config']['preset_id'], 'qwen4-35b-a3b-l4-ninfer')
            self.assertEqual(updated['config']['ctx_size'], 65536)
            # Secret tokens remain intact in underlying config without ever being exposed
            self.assertEqual(self.llm_rt._config['hf_token'], raw_hf)
            self.assertEqual(self.llm_rt._config['frp_token'], raw_frp)
            self.assertNotIn(raw_hf, json.dumps(updated))
            self.assertNotIn(raw_frp, json.dumps(updated))

            # Path traversal in filename blocked
            bad_fn = await self.call_expect_error('update_llm_config', preset_id='custom', filename='../../etc/passwd')
            self.assertIn('路径', bad_fn)

            # Mock LLM runtime lifecycle & OpenAI chat proxy (0 CU!)
            with patch.object(
                self.llm_rt,
                'reserve_start',
                return_value={'state': 'allocating', 'gpu': 'L4', 'model_alias': 'qwen4-35b-a3b-uncensored', 'endpoint': 'secret-ep'},
            ), patch.object(self.llm_rt, 'start', new=AsyncMock(return_value={'state': 'ready'})), patch.object(
                self.llm_rt, 'restart_server', new=AsyncMock(return_value={'state': 'ready', 'gpu': 'L4'})
            ), patch.object(
                self.llm_rt, 'reset', new=AsyncMock(return_value={'state': 'off'})
            ), patch.object(
                self.llm_rt, 'stop', new=AsyncMock(return_value={'state': 'off'})
            ), patch.object(
                self.llm_rt, 'read_server_logs', new=AsyncMock(return_value='llama-server listening on /root/model with Bearer hf_secret_999')
            ):
                st_start = await self.call('start_llm_runtime', gpu='L4', mode='temporary')
                self.assertEqual(st_start['state'], 'allocating')
                self.assertNotIn('endpoint', st_start)

                self.llm_rt.handle['state'] = 'ready'
                self.llm_rt.handle['endpoint'] = 'm-s-llm-secret'
                self.llm_rt.handle['model_alias'] = 'qwen4-35b-a3b-uncensored'
                with patch.object(self.llm_rt, 'status', new=AsyncMock(return_value={
                    'state': 'ready',
                    'endpoint': 'm-s-llm-secret',
                    'logs': [{'time': 10.0, 'state': 'ready', 'message': 'Booted at /root/secret with Bearer ya29.tok9'}],
                })):
                    logs = await self.call('get_llm_logs', lines=50, limit=10)
                self.assertNotIn('hf_secret_999', json.dumps(logs))
                self.assertNotIn('ya29.tok9', json.dumps(logs))
                self.assertNotIn('/root/model', json.dumps(logs))
                self.assertNotIn('/root/secret', json.dumps(logs))

                seen_chat_payloads = []

                async def fake_proxy_http(method, target_path, *, payload=None, timeout=300.0):
                    seen_chat_payloads.append((method, target_path, payload))
                    resp_obj = {
                        'id': 'chatcmpl-mcp-1',
                        'model': payload.get('model') or 'qwen4-35b-a3b-uncensored',
                        'choices': [
                            {
                                'index': 0,
                                'finish_reason': 'stop',
                                'message': {
                                    'role': 'assistant',
                                    'content': '1girl, neon rain alley, cinematic rim lighting',
                                    'reasoning_content': 'Expanded atmosphere and lighting tags.',
                                },
                            }
                        ],
                        'usage': {'prompt_tokens': 24, 'completion_tokens': 18, 'total_tokens': 42},
                    }
                    return 200, {'content-type': 'application/json'}, json.dumps(resp_obj).encode('utf-8')

                with patch.object(self.llm_rt, 'proxy_http', side_effect=fake_proxy_http):
                    chat_res = await self.call(
                        'llm_chat',
                        system_prompt='You are an anime prompt director.',
                        prompt='赛博雨夜少女',
                        temperature=0.6,
                        max_tokens=256,
                        reasoning_effort='high',
                    )
                    self.assertEqual(chat_res['content'], '1girl, neon rain alley, cinematic rim lighting')
                    self.assertEqual(chat_res['reasoning_content'], 'Expanded atmosphere and lighting tags.')
                    self.assertEqual(chat_res['usage']['total_tokens'], 42)
                    sent_body = seen_chat_payloads[-1][2]
                    self.assertIs(sent_body['stream'], False)
                    self.assertEqual(sent_body['messages'][0]['role'], 'system')
                    self.assertEqual(sent_body['messages'][1]['content'], '赛博雨夜少女')

                self.assertEqual((await self.call('manage_llm_runtime', action='restart'))['state'], 'ready')
                self.assertEqual((await self.call('manage_llm_runtime', action='reset'))['state'], 'off')
                self.assertEqual((await self.call('stop_llm_runtime'))['state'], 'off')

    async def test_domain3_workflows_presets_and_full_tasks(self):
        async with self.studio():
            # 1. Save custom workflow with ui_schema, inspect missing dependencies, sync defaults, SeedVR2 catalog
            wf_graph = {
                '1': {'class_type': 'CheckpointLoaderSimple', 'inputs': {'ckpt_name': 'wai_illustrious_sdxl_v17.safetensors'}},
                '2': {'class_type': 'CLIPTextEncode', 'inputs': {'text': 'hello', 'clip': ['1', 1]}},
                '3': {'class_type': 'PerturbedAttentionGuidance', 'inputs': {'model': ['1', 0], 'scale': 2.0}},
                '4': {'class_type': 'SaveImage', 'inputs': {'filename_prefix': 'MCP', 'images': ['1', 0]}},
            }
            saved_wf = await self.call(
                'save_workflow',
                workflow_id='mcp-pag-test',
                name='MCP PAG Workflow',
                mode='txt2img',
                workflow=wf_graph,
                mapping={'prompt': '2.text', 'model': '1.ckpt_name'},
                model_field_kinds={'model': 'checkpoints'},
                ui_schema=[
                    {'key': 'pag_scale', 'label': 'PAG Scale', 'type': 'slider', 'target': '3.scale', 'default': 2.0, 'min': 0.0, 'max': 5.0},
                ],
                badges=['PAG'],
            )
            self.assertEqual(saved_wf['id'], 'mcp-pag-test')
            self.assertIn('pag_scale', saved_wf['mappable_keys'])
            self.assertIn('prompt', saved_wf['mappable_keys'])

            inspected = await self.call('get_workflow', workflow_id='mcp-pag-test')
            self.assertEqual(inspected['mode'], 'txt2img')
            self.assertFalse(inspected['builtin'])
            self.assertEqual(inspected['ui_schema'][0]['key'], 'pag_scale')
            self.assertIn('missing_dependencies', inspected)
            self.assertGreaterEqual(inspected['missing_dependencies']['missing_count'], 1)

            sync_res = await self.call('sync_default_workflows')
            self.assertGreaterEqual(sync_res['total'], 1)

            seedvr2 = await self.call('list_seedvr2_catalog')
            self.assertTrue(seedvr2['models'])
            self.assertTrue(seedvr2['presets'])

            # 2. Presets CRUD & host-path injection blocking
            bad_preset = await self.call_expect_error(
                'save_preset',
                name='Evil Preset',
                params={'local_path': '/etc/passwd'},
            )
            self.assertIn('宿主机', bad_preset)

            preset = await self.call(
                'save_preset',
                preset_id='preset_anime_hq',
                name='Anime HQ',
                params={'steps': 30, 'cfg': 5.5, 'sampler': 'euler_ancestral'},
            )
            self.assertEqual(preset['id'], 'preset_anime_hq')
            self.assertEqual((await self.call('list_presets'))['total'], 1)
            self.assertTrue((await self.call('delete_preset', preset_id='preset_anime_hq'))['ok'])

            # 3. Full-parameter submit_task + host-path blocking + list_tasks filters + get_task diagnostics
            bad_task = await self.call_expect_error(
                'submit_task',
                prompt='1girl',
                custom_params={'file_path': '/root/secret.png'},
            )
            self.assertIn('宿主机', bad_task)

            bad_task_val = await self.call_expect_error(
                'submit_task',
                prompt='1girl',
                custom_params={'extra': '/etc/shadow'},
            )
            self.assertIn('路径', bad_task_val)

            self.tasks.submit.reset_mock()
            full_row = {
                'id': 'task_full_1',
                'status': 'failed',
                'stage': 'error',
                'progress': 40,
                'media_kind': 'image',
                'retryable': True,
                'created_at': '2026-12-31T10:00:00+00:00',
                'finished_at': '2026-12-31T10:01:00+00:00',
                'cu_actual_delta': 0.125,
                'error': 'Missing node weight at /root/private/models/foo.safetensors with Bearer hf_tok_secret99',
                'params': {
                    'prompt': '1girl, pagoda twilight',
                    'negative_prompt': 'lowres',
                    'workflow_id': 'mcp-pag-test',
                    'model': 'wai_illustrious_sdxl_v17.safetensors',
                    'project': '冬日集',
                    'cfg': 5.5,
                    'sampler': 'dpmpp_2m',
                    'scheduler': 'karras',
                    'denoise': 0.75,
                    'batch_size': 2,
                    'auto_trigger_words': True,
                    'upscale': {'mode': 'latent', 'scale': 1.5},
                    'custom_params': {'pag_scale': 2.8},
                },
                'results': [],
            }
            self.tasks.submit.return_value = full_row
            submitted = await self.call(
                'submit_task',
                prompt='1girl, pagoda twilight',
                negative_prompt='lowres',
                workflow_id='mcp-pag-test',
                model='wai_illustrious_sdxl_v17.safetensors',
                project='冬日集',
                width=832,
                height=1216,
                steps=28,
                cfg=5.5,
                sampler='dpmpp_2m',
                scheduler='karras',
                denoise=0.75,
                batch_size=2,
                auto_trigger_words=True,
                upscale={'mode': 'latent', 'scale': 1.5},
                custom_params={'pag_scale': 2.8},
            )
            self.assertEqual(submitted['id'], 'task_full_1')
            sent_task_args = self.tasks.submit.await_args[0][0]
            self.assertEqual(sent_task_args['cfg'], 5.5)
            self.assertEqual(sent_task_args['sampler'], 'dpmpp_2m')
            self.assertEqual(sent_task_args['scheduler'], 'karras')
            self.assertEqual(sent_task_args['denoise'], 0.75)
            self.assertEqual(sent_task_args['batch_size'], 2)
            self.assertTrue(sent_task_args['auto_trigger_words'])
            self.assertEqual(sent_task_args['custom_params'], {'pag_scale': 2.8})

            self.db.save('tasks', full_row)
            listed = await self.call(
                'list_tasks',
                status='failed',
                kind='image',
                model='wai_illustrious_sdxl_v17.safetensors',
                date='2026-12-31',
            )
            self.assertEqual(listed['total'], 1)
            detail = await self.call('get_task', task_id='task_full_1')
            self.assertEqual(detail['workflow_id'], 'mcp-pag-test')
            self.assertEqual(detail['model'], 'wai_illustrious_sdxl_v17.safetensors')
            self.assertEqual(detail['prompt'], '1girl, pagoda twilight')
            self.assertEqual(detail['cu_cost'], 0.125)
            self.assertNotIn('/root/private', detail['error'])
            self.assertNotIn('hf_tok_secret99', detail['error'])

            self.assertTrue((await self.call('delete_workflow', workflow_id='mcp-pag-test'))['ok'])

    async def test_domain4_models_catalog_downloads_and_gpu_sync(self):
        weight_bytes = b'CATALOG_MODEL_BYTES_0123456789'

        async def dl_handler(method, url, **kwargs):
            return _FakeHttpResponse(200, {}, headers={'content-length': str(len(weight_bytes))}, body=weight_bytes)

        async with self.studio(downloader_client_factory=lambda **kw: _AsyncClientMock(dl_handler)):
            # Mock Drive.scan for scan_drive_models
            self.drive.scan = AsyncMock(return_value=[
                {
                    'id': 'drv_lora_1',
                    'drive_file_id': 'drv_lora_1',
                    'name': 'winter_ink.safetensors',
                    'filename': 'winter_ink.safetensors',
                    'kind': 'loras',
                    'size': 2048,
                    'modified_time': '2026-12-31T00:00:00Z',
                }
            ])
            scanned = await self.call('scan_drive_models')
            self.assertEqual(scanned['total'], 1)
            self.assertEqual(scanned['items'][0]['id'], 'drv_lora_1')

            updated_m = await self.call(
                'update_model',
                model_id='drv_lora_1',
                favorite=True,
                tags=['ink', 'winter'],
                trigger_words=['winter_ink_style'],
                recommended_weight=0.85,
                family='Illustrious',
                notes=' ink wash style ',
            )
            self.assertTrue(updated_m['favorite'])
            self.assertEqual(updated_m['trigger_words'], ['winter_ink_style'])
            self.assertEqual(updated_m['recommended_weight'], 0.85)
            self.assertNotIn('local_path', updated_m)
            self.assertNotIn('gpu_path', updated_m)

            # Seed Civitai IDs & gpu_path in DB to verify list_models returns metadata and strips gpu_path/local_path
            self.db.save('models', {
                **self.db.get('models', 'drv_lora_1'),
                'civitai_model_id': 12345,
                'civitai_version_id': 67890,
                'local_path': '/root/secret/model.safetensors',
                'gpu_path': '/content/ComfyUI/models/loras/winter_ink.safetensors',
            })
            fav_models = await self.call('list_models', favorite=True, status='drive')
            self.assertEqual(fav_models['total'], 1)
            m0 = fav_models['items'][0]
            self.assertEqual(m0['civitai_model_id'], 12345)
            self.assertEqual(m0['civitai_version_id'], 67890)
            self.assertEqual(m0['trigger_words'], ['winter_ink_style'])
            self.assertNotIn('local_path', m0)
            self.assertNotIn('gpu_path', m0)

            cat = await self.call('list_model_catalog', only_missing=True)
            self.assertTrue(cat['packs'])
            self.assertGreater(cat['total_models'], 0)

            # Enqueue download via supported URL and manage download lifecycle
            enq = await self.call(
                'enqueue_model_download',
                url='https://example.com/models/custom_style.safetensors',
                kind='loras',
                filename='custom_style.safetensors',
                mode='server',
            )
            job_id = enq['jobs'][0]['id']
            await asyncio.sleep(0.15)
            retried = await self.call('manage_model_download', job_id=job_id, action='retry')
            retry_id = retried['id']
            await asyncio.sleep(0.15)
            await self.call('manage_model_download', job_id=retry_id, action='cancel')
            del_dl = await self.call('manage_model_download', job_id=job_id, action='delete')
            self.assertTrue(del_dl.get('ok', True))

            # GPU sync batch, cancel sync, clear GPU cache (with mocked ready runtime & Comfy, 0 CU)
            self.mock_runtime.status.return_value = {'state': 'ready', 'gpu': 'G4', 'endpoint': 'ep-1'}
            sync_gate = asyncio.Event()

            async def slow_comfy_sync(row, drive, on_progress=None):
                await sync_gate.wait()
                return {'path': '/content/ComfyUI/models/loras/winter_ink.safetensors'}

            self.mock_comfy.sync_model.side_effect = slow_comfy_sync
            sync_res = await self.call('sync_models_to_gpu', model_ids=['drv_lora_1'])
            self.assertEqual(sync_res['started'], ['drv_lora_1'])
            self.assertNotIn('gpu_path', json.dumps(sync_res))

            cancelled_sync = await self.call('cancel_model_sync', model_id='drv_lora_1')
            self.assertEqual(cancelled_sync['id'], 'drv_lora_1')
            self.assertNotIn('gpu_path', cancelled_sync)

            cleared = await self.call('clear_model_gpu_cache', model_id='drv_lora_1')
            self.assertEqual(cleared['status'], 'drive')
            self.mock_comfy.remove_model.assert_awaited_once()

            self.assertTrue((await self.call('delete_model', model_id='drv_lora_1'))['ok'])

    async def test_domains5_and_6_gallery_projects_video_and_manga_bookshelf(self):
        async with self.studio():
            # 1. Projects CRUD
            created_proj = await self.call('create_project', name='星海短剧')
            self.assertEqual(created_proj['name'], '星海短剧')
            projs = await self.call('list_projects')
            self.assertTrue(any(p['name'] == '星海短剧' for p in projs['projects']))
            renamed_proj = await self.call('rename_project', project_name='星海短剧', new_name='星海剧场')
            self.assertEqual(renamed_proj['name'], '星海剧场')

            # 2. Seed gallery images & videos
            img_dir = self.root / 'images'
            img_dir.mkdir(parents=True, exist_ok=True)
            for idx, color in ((1, 'darkslateblue'), (2, 'midnightblue')):
                p = img_dir / f'ep1_p{idx}.png'
                Image.new('RGB', (400, 600), color).save(p, format='PNG')
                self.db.save('gallery', {
                    'id': f'ep1_p{idx}',
                    'filename': f'ep1_p{idx}.png',
                    'local_path': str(p),
                    'media_type': 'image',
                    'width': 400,
                    'height': 600,
                    'project': '星海剧场',
                    'favorite': idx == 1,
                    'tags': ['manga', 'ep1'],
                    'archive_status': 'saved',
                    'created_at': f'2026-12-31T08:0{idx}:00+00:00',
                    'params': {
                        'prompt': f'page {idx} starry train',
                        'model': 'wai_illustrious_sdxl_v17.safetensors',
                        'loras': [{'name': 'winter_ink.safetensors', 'strength': 0.8}],
                    },
                })
            for vid_idx in (1, 2):
                vp = img_dir / f'clip_{vid_idx}.mp4'
                vp.write_bytes(b'\x00\x00\x00\x18ftypmp42' + bytes([vid_idx]) * 64)
                self.db.save('gallery', {
                    'id': f'clip_{vid_idx}',
                    'filename': f'clip_{vid_idx}.mp4',
                    'local_path': str(vp),
                    'media_type': 'video',
                    'width': 576,
                    'height': 1024,
                    'duration': 5.0,
                    'project': '星海剧场',
                    'archive_status': 'pending',
                    'created_at': f'2026-12-31T09:0{vid_idx}:00+00:00',
                    'params': {'prompt': f'shot {vid_idx}'},
                })

            # 3. Enhanced list_gallery, get_gallery_item (zero local_path!), update, sync & archive
            fav_gal = await self.call(
                'list_gallery',
                project='星海剧场',
                favorite=True,
                media_type='image',
                tag='ep1',
                date='2026-12-31',
                order='asc',
            )
            self.assertEqual(fav_gal['total'], 1)
            self.assertEqual(fav_gal['items'][0]['id'], 'ep1_p1')
            self.assertNotIn('local_path', json.dumps(fav_gal))

            item_detail = await self.call('get_gallery_item', image_id='ep1_p1')
            self.assertEqual(item_detail['download_url'], '/api/gallery/ep1_p1/download')
            self.assertEqual(item_detail['prompt'], 'page 1 starry train')
            self.assertEqual(item_detail['model'], 'wai_illustrious_sdxl_v17.safetensors')
            self.assertNotIn('local_path', json.dumps(item_detail))
            self.assertNotIn(str(self.root), json.dumps(item_detail))

            patched_item = await self.call('update_gallery_item', image_id='ep1_p2', favorite=True, tags=['manga', 'ep1', 'finale'])
            self.assertTrue(patched_item['favorite'])
            self.assertIn('finale', patched_item['tags'])

            with patch.object(main.gallery, 'sync_from_drive', new=AsyncMock(return_value={'imported': 0, 'updated': 0})):
                self.assertEqual((await self.call('sync_gallery_drive', project='星海剧场'))['imported'], 0)
            archived = await self.call('retry_gallery_archive', image_id='clip_1')
            self.assertNotIn('local_path', json.dumps(archived))

            # 4. Video concat & extract-frame (mocking ffmpeg file helpers for deterministic fast tests)
            def fake_concat(paths, out_path, trim, crf, clips=None):
                Path(out_path).write_bytes(b'\x00\x00\x00\x18ftypmp42CONCAT_VIDEO')

            def fake_video_preview(source, thumb_path):
                Image.new('RGB', (144, 256), 'teal').save(thumb_path, format='WEBP')
                return 576, 1024, 10.0

            def fake_extract_frame(source, dest_path, position='last'):
                Image.new('RGB', (576, 1024), 'gold').save(dest_path, format='PNG')

            with patch.object(main.gallery, 'concat_videos', side_effect=fake_concat), patch.object(
                main.gallery, 'video_preview', side_effect=fake_video_preview
            ), patch.object(main.gallery, 'extract_frame', side_effect=fake_extract_frame):
                concat_res = await self.call(
                    'concat_gallery_videos',
                    video_ids=['clip_1', 'clip_2'],
                    title='星海第一集',
                    trim_overlap_frames=5,
                )
                self.assertTrue(concat_res['gallery_id'])
                self.assertEqual(concat_res['media_type'], 'video')
                self.assertNotIn('local_path', json.dumps(concat_res))

                frame_res = await self.call('extract_video_frame', video_id='clip_1', position='last')
                self.assertTrue(frame_res['upload_id'].endswith('.png'))
                self.assertTrue(frame_res['url'].startswith('/api/uploads/'))
                self.assertNotIn(str(self.root), json.dumps(frame_res))

                # Extracted upload_id AND controlled gallery_id both resolve cleanly into submit_task H3 keyframes/ref_images
                self.tasks.submit.return_value = {'id': 'h3_kf_task', 'status': 'queued', 'results': []}
                submitted_h3 = await self.call(
                    'submit_task',
                    prompt='train leaves the station',
                    workflow_id='h3-fl2va-keyframes-8step-int8',
                    keyframes=[frame_res['upload_id'], 'ep1_p1'],
                    continue_frames=5,
                )
                self.assertEqual(submitted_h3['id'], 'h3_kf_task')
                passed_params = self.tasks.submit.call_args[0][0]
                self.assertEqual(passed_params['keyframes'][0], frame_res['upload_id'])
                self.assertEqual(passed_params['keyframes'][1], 'studio-ep1_p1.png')
                self.assertEqual(passed_params['continue_frames'], 5)

            # 5. Manga bookshelf CRUD, reading progress & HTTP 409 manga missing-page protection
            book = await self.call(
                'save_manga_book',
                title='星海列车 第一话',
                series='星海列车',
                chapter_label='第1话',
                kind='doujinshi',
                author='Studio',
                reading_mode='rtl',
                page_ids=['ep1_p1', 'ep1_p2'],
                cover_id='ep1_p1',
                favorite=True,
            )
            book_id = book['id']
            self.assertEqual(book['page_count'], 2)
            self.assertNotIn('local_path', json.dumps(book))

            updated_book = await self.call('save_manga_book', book_id=book_id, summary='银河铁道启程')
            self.assertEqual(updated_book['summary'], '银河铁道启程')

            prog = await self.call(
                'update_manga_progress',
                book_id=book_id,
                current_page=2,
                scroll_ratio=0.5,
                completed=True,
                bookmarks=[{'page': 1, 'label': '开篇'}],
            )
            self.assertEqual(prog['current_page'], 2)
            self.assertTrue(prog['completed'])

            shelf = await self.call('list_manga_books', favorite=True)
            self.assertEqual(shelf['total'], 1)
            self.assertNotIn('local_path', json.dumps(shelf))

            loaded_book = await self.call('get_manga_book', book_id=book_id)
            self.assertEqual(loaded_book['progress']['current_page'], 2)
            self.assertNotIn('local_path', json.dumps(loaded_book))

            # Deleting a bound manga page without confirm_manga=True MUST trigger 409 protection hint
            err_409_single = await self.call_expect_error('delete_gallery_item', image_id='ep1_p1', confirm_manga=False)
            self.assertIn('confirm_manga=True', err_409_single)
            self.assertIn('HTTP 409', err_409_single)
            self.assertIsNotNone(self.db.get('gallery', 'ep1_p1'))

            err_409_batch = await self.call_expect_error(
                'batch_gallery_items',
                image_ids=['ep1_p1'],
                action='delete',
                confirm_manga=False,
            )
            self.assertIn('confirm_manga=True', err_409_batch)
            self.assertIn('HTTP 409', err_409_batch)

            # Batch tag works, and explicit confirm_manga=True allows deletion
            await self.call('batch_gallery_items', image_ids=['ep1_p2'], action='tag', tags=['checked'])
            self.assertEqual(self.db.get('gallery', 'ep1_p2')['tags'], ['checked'])

            del_confirmed = await self.call('delete_gallery_item', image_id='ep1_p1', confirm_manga=True)
            self.assertTrue(del_confirmed['ok'])

            del_book = await self.call('delete_manga_book', book_id=book_id, delete_pages=False)
            self.assertTrue(del_book['ok'])
            del_proj = await self.call('delete_project', project_name='星海剧场', unassign=True)
            self.assertTrue(del_proj['ok'])

    async def test_domains7_and_8_creative_studio_comics_and_extensions(self):
        async with self.studio():
            # 1. Blueprints
            bps = await self.call('list_studio_blueprints')
            self.assertTrue(bps['pipelines'])
            self.assertTrue(bps['page_templates'])
            self.assertTrue(bps['style_presets'])

            # 2. Seed controlled panel images
            img_dir = self.root / 'images'
            img_dir.mkdir(parents=True, exist_ok=True)
            for idx, color in ((1, 'steelblue'), (2, 'lightskyblue')):
                p = img_dir / f'panel_src_{idx}.png'
                Image.new('RGB', (480, 640), color).save(p, format='PNG')
                self.db.save('gallery', {
                    'id': f'panel_src_{idx}',
                    'filename': f'panel_src_{idx}.png',
                    'local_path': str(p),
                    'media_type': 'image',
                    'width': 480,
                    'height': 640,
                })

            # 3. Character Bible CRUD
            char = await self.call(
                'save_studio_character',
                name='林月',
                appearance='silver hair, amber eyes',
                outfit='dark blue trench coat',
                gender_tag='1girl',
                ref_image_id='panel_src_1',
                lora_id='linyue_v1.safetensors',
                lora_weight=0.85,
                trigger_words=['linyue_char'],
                tags=['主角'],
            )
            char_id = char['id']
            self.assertEqual(char['name'], '林月')
            patched_char = await self.call('save_studio_character', character_id=char_id, outfit='white winter coat')
            self.assertEqual(patched_char['outfit'], 'white winter coat')
            self.assertEqual((await self.call('list_studio_characters'))['total'], 1)

            # 4. Studio Version Snapshots CRUD
            ver = await self.call(
                'save_studio_version',
                project='夜行列车',
                pipeline='comic',
                chapter='第1话',
                note='初版分镜快照',
                script='林月：列车马上进站了。',
                characters=[patched_char],
                shots=[{'id': 'shot_1', 'visual': '站台夜景'}],
                panel_slots=[{'imageId': 'panel_src_1', 'text': '列车马上进站了。'}],
            )
            ver_id = ver['id']
            self.assertEqual(ver['character_count'], 1)
            self.assertEqual((await self.call('list_studio_versions', project='夜行列车'))['total'], 1)
            loaded_ver = await self.call('get_studio_version', version_id=ver_id)
            self.assertEqual(loaded_ver['draft']['project'], '夜行列车')
            self.assertTrue((await self.call('delete_studio_version', version_id=ver_id))['ok'])

            # 5. 0-CU Screentone Page Compositor & Webtoon Strip Exporter
            composed = await self.call(
                'compose_manga_page',
                panel_images=['panel_src_1', 'panel_src_2'],
                template_id='manga-rtl-4',
                tone_mode='screentone',
                bubbles=[{'panel_index': 0, 'text': '准点发车！', 'style': 'speech'}],
                project='夜行列车',
                chapter='第1话',
            )
            self.assertTrue(composed['ok'])
            composed_gid = composed['gallery_id']
            self.assertTrue(composed_gid)
            self.assertNotIn('local_path', json.dumps(composed))

            strip = await self.call(
                'export_webtoon_strip',
                item_ids=['panel_src_1', composed_gid],
                project='夜行列车',
                title='夜行列车条漫版',
                target_width=720,
                gap=12,
                tone_mode='manga_ink',
            )
            self.assertEqual(strip['format'], 'webtoon_strip')
            self.assertTrue(strip['gallery_id'])
            self.assertNotIn('local_path', json.dumps(strip))

            # 6. Storyboard with Character Bible injection & LLM fallback/mock (0 CU)
            sb = await self.call(
                'storyboard',
                script='林月：信号灯变绿了！\n列车冲出迷雾。',
                pipeline='comic',
                shot_count=2,
                use_llm=False,
                characters=[patched_char],
            )
            self.assertEqual(len(sb['shots']), 2)
            self.assertIn('linyue_char', json.dumps(sb['shots']))

            # 7. Enhanced Multi-Page Comics: visual + speaker edit, redraw_page/redraw_panel, new_edition_chapter, delete_comic
            comic = await self.call(
                'create_comic',
                title='迷雾车站',
                script='林月：车来了。\n列车停靠站台。',
                kind='doujinshi',
                style_preset='manga_bw',
                use_llm=False,
                characters=[patched_char],
            )
            cid = comic['id']
            edited_panel = await self.call(
                'edit_comic_panel',
                comic_id=cid,
                revision=comic['revision'],
                page=1,
                panel=1,
                visual='林月站在雨夜站台回望灯光',
                speaker='林月',
                dialogue='真的是末班车。',
                image_id='panel_src_1',
            )
            p0 = edited_panel['page']['panels'][0]
            self.assertEqual(p0['visual'], '林月站在雨夜站台回望灯光')
            self.assertEqual(p0['speaker'], '林月')
            self.assertEqual(p0['dialogue'], '真的是末班车。')
            self.assertEqual(p0['image_id'], 'panel_src_1')

            edited_panel2 = await self.call(
                'edit_comic_panel',
                comic_id=cid,
                revision=edited_panel['revision'],
                page=1,
                panel=2,
                image_id='panel_src_2',
                dialogue='上车吧。',
            )
            await self.call('start_comic', comic_id=cid, revision=edited_panel2['revision'])
            if cid in runs.workers:
                await asyncio.wait_for(runs.workers[cid], timeout=15)
            done_comic = await self.call('get_comic', comic_id=cid)
            self.assertEqual(done_comic['status'], 'completed')
            first_book_id = done_comic['chapters'][0]['book_id']
            self.assertTrue(first_book_id)

            # Single-panel redraw + new_edition_chapter (1-based validation & execution)
            mismatch_err = await self.call_expect_error(
                'start_comic',
                comic_id=cid,
                revision=done_comic['revision'],
                redraw_page=1,
            )
            self.assertIn('redraw_panel', mismatch_err)

            def fake_task_submit(params, *, task_id=None):
                tid = task_id or 'redraw_task_1'
                row = {
                    'id': tid,
                    'status': 'completed',
                    'results': [{'id': 'panel_src_2', 'media_type': 'image'}],
                }
                self.db.save('tasks', row)
                return row

            self.tasks.submit.side_effect = fake_task_submit
            restarted = await self.call(
                'start_comic',
                comic_id=cid,
                revision=done_comic['revision'],
                redraw_page=1,
                redraw_panel=1,
                new_edition_chapter=1,
            )
            if cid in runs.workers:
                await asyncio.wait_for(runs.workers[cid], timeout=15)
            after_redraw = await self.call('get_comic', comic_id=cid)
            self.assertEqual(after_redraw['status'], 'completed')
            self.assertNotEqual(after_redraw['chapters'][0]['book_id'], first_book_id)

            deleted_comic = await self.call('delete_comic', comic_id=cid, revision=after_redraw['revision'])
            self.assertTrue(deleted_comic['ok'])
            self.assertTrue((await self.call('delete_studio_character', character_id=char_id))['ok'])

            # 8. Extensions introspection & hot-reload without leaking host paths
            ext_dir = self.root / 'extensions'
            ext_dir.mkdir(parents=True, exist_ok=True)
            (ext_dir / 'mcp_test_pack.json').write_text(
                json.dumps({
                    'id': 'mcp-test-pack',
                    'name': 'MCP Declarative Pack',
                    'version': '1.2.0',
                    'enabled': True,
                    'loader_mappings': [
                        {'class_type': 'McpCustomLoader', 'input_field': 'model_file', 'kind': 'diffusion_models'}
                    ],
                }),
                encoding='utf-8',
            )
            reloaded = await self.call('reload_extensions')
            self.assertTrue(reloaded['ok'])
            self.assertTrue(any(m['id'] == 'mcp-test-pack' and m['loaded'] for m in reloaded['manifests']))
            listed_ext = await self.call('list_extensions')
            self.assertNotIn('extension_dirs', listed_ext)
            self.assertNotIn('plugin_dirs', listed_ext)
            self.assertNotIn(str(self.root), json.dumps(listed_ext))
            for m in listed_ext['manifests']:
                self.assertNotIn('path', m)

    async def test_multi_account_gpu_race_and_colab_accounts_via_mcp_zero_leak(self):
        async with self.studio():
            # Seed multiple Colab accounts with private email/path metadata in DB settings
            self.db.save('settings', {
                'id': 'main',
                'active_colab_account': 'default',
                'colab_accounts': [
                    {
                        'id': 'default',
                        'label': '主力一号',
                        'configured': True,
                        'account_email': 'private-owner1@gmail.com',
                        'path_hint': '/root/.config/private/colab.json',
                    },
                    {
                        'id': 'acc2',
                        'label': '备用二号',
                        'configured': True,
                        'account_email': 'private-owner2@gmail.com',
                        'path_hint': '/root/.config/private/colab-acc2.json',
                    },
                ],
            })

            # 1. list_colab_accounts returns sanitized account list + occupancy with ZERO email/path leaks
            acc_info = await self.call('list_colab_accounts')
            self.assertEqual(acc_info['configured_count'], 2)
            self.assertEqual([a['id'] for a in acc_info['accounts']], ['default', 'acc2'])
            dumped_acc = json.dumps(acc_info, ensure_ascii=False)
            self.assertNotIn('private-owner', dumped_acc)
            self.assertNotIn('account_email', dumped_acc)
            self.assertNotIn('path_hint', dumped_acc)
            self.assertNotIn('/root/', dumped_acc)

            # 2. Duplicate account or < 2 targets or host path injection rejected cleanly
            dup_err = await self.call_expect_error(
                'race_runtime_gpus',
                targets=[
                    {'account_id': 'default', 'gpu': 'A100'},
                    {'account_id': 'default', 'gpu': 'G4'},
                ],
            )
            self.assertIn('同一 Colab 账号', dup_err)

            short_err = await self.call_expect_error(
                'race_runtime_gpus',
                targets=[{'account_id': 'default', 'gpu': 'A100'}],
            )
            self.assertIn('2', short_err)

            path_err = await self.call_expect_error(
                'race_runtime_gpus',
                targets=[
                    {'account_id': 'default', 'gpu': 'A100', 'local_path': '/etc/passwd'},
                    {'account_id': 'acc2', 'gpu': 'G4'},
                ],
            )
            self.assertIn('宿主机', path_err)

            # 3. race_runtime_gpus + studio_status expose sanitized race_status / winning_account / winning_gpu
            captured_start_kwargs = {}

            def fake_reserve_start(gpu, mode, account_id=None, **kw):
                captured_start_kwargs.update({'gpu': gpu, 'mode': mode, 'account_id': account_id, **kw})
                return {
                    'state': 'allocating',
                    'gpu': gpu,
                    'mode': mode,
                    'colab_account': 'default',
                    'gpu_strategy': kw.get('gpu_strategy'),
                    'race_targets': kw.get('race_targets'),
                    'race_status': [
                        {'account_id': 'default', 'gpus': ['A100'], 'current_target_gpu': 'A100', 'state': 'allocating', 'attempt': 0},
                        {'account_id': 'acc2', 'gpus': ['G4'], 'current_target_gpu': 'G4', 'state': 'allocating', 'attempt': 0},
                    ],
                    'winning_account': None,
                    'winning_gpu': None,
                    'endpoint': 'm-s-never-leak-race-ep',
                }

            self.mock_runtime.reserve_start = fake_reserve_start
            self.mock_runtime.start = AsyncMock(return_value={'state': 'ready'})

            race_started = await self.call(
                'race_runtime_gpus',
                targets=[
                    {'account_id': 'default', 'gpu': 'a100', 'high_ram': True},
                    {'account_id': 'acc2', 'gpus': ['g4', 'l4']},
                ],
                mode='temporary',
                max_retries=25,
                retry_interval=20.0,
            )
            self.assertEqual(race_started['gpu_strategy'], 'race')
            self.assertEqual(len(race_started['race_targets']), 2)
            self.assertEqual(race_started['race_targets'][0]['gpu'], 'A100')
            self.assertEqual(race_started['race_targets'][1]['gpus'], ['G4', 'L4'])
            self.assertNotIn('endpoint', json.dumps(race_started))
            self.assertIsNone(captured_start_kwargs['account_id'])

            self.mock_runtime.status.return_value = {
                'state': 'ready',
                'gpu': 'G4',
                'actual_gpu': 'NVIDIA G4',
                'mode': 'temporary',
                'colab_account': 'acc2',
                'active_colab_account': 'default',
                'gpu_strategy': 'race',
                'winning_account': 'acc2',
                'winning_gpu': 'G4',
                'race_targets': race_started['race_targets'],
                'race_status': [
                    {'account_id': 'default', 'gpus': ['A100'], 'state': 'cancelled', 'message': 'Stopped on /root/secret'},
                    {'account_id': 'acc2', 'gpus': ['G4', 'L4'], 'state': 'won', 'message': 'Won with Bearer ya29.secret123'},
                ],
                'endpoint': 'm-s-secret-ep-win',
                'runtime_id': 'm-s-secret-ep-win',
            }
            st_after = await self.call('studio_status')
            self.assertEqual(st_after['winning_account'], 'acc2')
            self.assertEqual(st_after['winning_gpu'], 'G4')
            self.assertEqual(st_after['account_id'], 'acc2')
            dumped_st = json.dumps(st_after, ensure_ascii=False)
            self.assertNotIn('m-s-secret-ep-win', dumped_st)
            self.assertNotIn('/root/secret', dumped_st)
            self.assertNotIn('ya29.secret123', dumped_st)

            # 4. race_llm_gpus dispatches multi-account LLM GPU race cleanly with zero secret leak
            with patch.object(
                self.llm_rt,
                'reserve_start',
                return_value={
                    'state': 'allocating',
                    'gpu': 'L4',
                    'colab_account': 'default',
                    'gpu_strategy': 'race',
                    'race_targets': [
                        {'account_id': 'default', 'gpu': 'L4', 'gpus': ['L4'], 'high_ram': False},
                        {'account_id': 'acc2', 'gpu': 'A100', 'gpus': ['A100'], 'high_ram': True},
                    ],
                    'race_status': [
                        {'account_id': 'default', 'gpus': ['L4'], 'state': 'won'},
                        {'account_id': 'acc2', 'gpus': ['A100'], 'state': 'cancelled'},
                    ],
                    'winning_account': 'default',
                    'winning_gpu': 'L4',
                    'endpoint': 'm-s-llm-secret-race',
                },
            ), patch.object(self.llm_rt, 'start', new=AsyncMock(return_value={'state': 'ready'})):
                llm_race = await self.call(
                    'race_llm_gpus',
                    preset_id='huihui-qwen3.8-27b-ud-q4-k-xl',
                    targets=[
                        {'account_id': 'default', 'gpu': 'L4'},
                        {'account_id': 'acc2', 'gpu': 'A100', 'high_ram': True},
                    ],
                    max_retries=20,
                    retry_interval=25.0,
                )
                self.assertEqual(llm_race['gpu_strategy'], 'race')
                self.assertEqual(llm_race['winning_account'], 'default')
                self.assertEqual(llm_race['winning_gpu'], 'L4')
                self.assertNotIn('m-s-llm-secret-race', json.dumps(llm_race))
