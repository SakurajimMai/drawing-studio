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
from .database import Database
from .gallery import Gallery
from .mcp_gateway import has_mcp_sdk, mcp_lifespan
from .model_downloader import DriveModelDownloader
from .routers.comic_routes import runs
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
            self.drive = _HybridTestDrive(cred_path)
            self.settings_fn = lambda: {
                'prune_local_after_archive': False,
                'drive_credentials_file': str(cred_path),
            }
            gallery = Gallery(self.db, self.drive, root, settings=self.settings_fn)
            downloader = DriveModelDownloader(
                self.db,
                self.drive,
                lambda: None,
                lambda: None,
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
            with patch.dict(os.environ, env_clean, clear=False), patch.multiple(
                main,
                db=self.db,
                auth=self.auth,
                drive=self.drive,
                settings=self.settings_fn,
                tasks=self.tasks,
                gallery=gallery,
                model_downloader=downloader,
                civitai_http_client_factory=None,
                hf_http_client_factory=None,
                ext_manager=None,
                workflows=WorkflowStore(root),
                llm_runtime=None,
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

    async def call(self, name, **args):
        packet = await self.rpc('tools/call', {'name': name, 'arguments': args})
        self.assertIn('result', packet)
        result = packet['result']
        self.assertFalse(result.get('isError'), result['content'][:1])
        return result['structuredContent']

    async def call_expect_error(self, name, **args) -> str:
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
            self.assertEqual(len(tools), 29)
            expected_new = {
                'integrations_status',
                'search_civitai',
                'resolve_civitai',
                'pull_civitai_lora',
                'pull_civitai_model',
                'upload_civitai_image',
                'create_civitai_post',
                'publish_civitai_post',
                'get_civitai_post',
                'search_huggingface',
                'resolve_huggingface',
                'pull_huggingface_model',
                'upload_to_huggingface',
            }
            self.assertTrue(expected_new <= names)
            self.assertTrue({'list_models', 'submit_task', 'storyboard', 'create_comic'} <= names)
            self.assertFalse({'start_runtime', 'get_settings', 'run_shell', 'delete_image'} & names)

            # Verify ToolAnnotations accuracy
            self.assertTrue(by_name['integrations_status']['annotations']['readOnlyHint'])
            self.assertFalse(by_name['integrations_status']['annotations']['openWorldHint'])
            for lookup_tool in ('search_civitai', 'resolve_civitai', 'get_civitai_post', 'search_huggingface', 'resolve_huggingface'):
                self.assertTrue(by_name[lookup_tool]['annotations']['readOnlyHint'])
                self.assertTrue(by_name[lookup_tool]['annotations']['openWorldHint'])
            for write_tool in ('pull_civitai_model', 'upload_civitai_image', 'create_civitai_post', 'pull_huggingface_model', 'upload_to_huggingface'):
                self.assertFalse(by_name[write_tool]['annotations']['readOnlyHint'])
                self.assertFalse(by_name[write_tool]['annotations']['destructiveHint'])
                self.assertTrue(by_name[write_tool]['annotations']['openWorldHint'])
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
