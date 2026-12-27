"""Comprehensive unit and ASGI tests for Civitai integration, 0600 tokens, and flexible LoRAs."""
from __future__ import annotations

import asyncio
import base64
import hashlib
import io
import json
import os
import stat
import tempfile
import unittest
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import patch
from urllib.parse import parse_qs, urlsplit

import httpx
from PIL import Image

from backend import main
from backend.auth import Auth
from backend.civitai import (
    _build_installed_index,
    _match_installed_version,
    get_effective_tokens,
    get_integrations_status,
    map_civitai_base_model,
    map_civitai_type,
    mask_token_preview,
    normalize_generation_loras_and_prompt,
    parse_civitai_input,
    resolve_integrations_path,
    update_integrations_tokens,
)
from backend.database import Database
from backend.drive import Drive
from backend.gallery import Gallery
from backend.model_catalog import parse_model_source_url
from backend.model_downloader import DriveModelDownloader, _upstream_headers
from backend.runtime import OAuth
from backend.tasks import Tasks
from backend.workflows import WorkflowStore
from ops import download_models as dl_cli


def _sample_civitai_model_payload(
    *,
    model_id: int = 2543841,
    version_id: int = 3415950,
    filename: str = 'oblivion_cgi_v2.safetensors',
    sha256: str = 'a' * 64,
    size_bytes: int = 16384,
    base_model: str = 'Illustrious',
    model_type: str = 'LORA',
    trained_words: list[str] | None = None,
) -> dict:
    return {
        'id': model_id,
        'name': 'Oblivion CGI Style LoRA',
        'type': model_type,
        'nsfw': False,
        'tags': ['anime', 'cg', 'lighting'],
        'creator': {'username': 'studio_artist'},
        'stats': {
            'downloadCount': 15240,
            'rating': 4.96,
            'thumbsUpCount': 1890,
        },
        'modelVersions': [
            {
                'id': version_id,
                'modelId': model_id,
                'name': 'v2.0 Illustrious',
                'baseModel': base_model,
                'trainedWords': trained_words if trained_words is not None else ['oblivion_cg', 'dramatic_rim_light'],
                'downloadUrl': f'https://civitai.com/api/download/models/{version_id}',
                'settings': {'strength': 0.75},
                'files': [
                    {
                        'id': 901,
                        'name': 'training_captions.zip',
                        'type': 'Training Data',
                        'primary': False,
                        'sizeKB': 12.0,
                        'hashes': {},
                    },
                    {
                        'id': 902,
                        'name': filename,
                        'type': 'Model',
                        'primary': True,
                        'sizeBytes': size_bytes,
                        'sizeKB': size_bytes / 1024.0,
                        'hashes': {'SHA256': sha256.upper()},
                        'downloadUrl': f'https://civitai.com/api/download/models/{version_id}',
                    },
                ],
                'images': [
                    {'url': 'https://image.civitai.com/preview/oblivion_v2.webp', 'type': 'image'},
                ],
            }
        ],
    }


class _FakeHttpResponse:
    def __init__(self, status_code: int, payload=None, *, headers: dict | None = None, body: bytes = b''):
        self.status_code = status_code
        self._payload = payload
        self.headers = {str(k).lower(): str(v) for k, v in (headers or {}).items()}
        self._body = body

    def json(self):
        if self._payload is not None:
            return self._payload
        return json.loads(self._body.decode('utf-8'))

    async def aiter_bytes(self, chunk_size: int = 65536):
        for pos in range(0, len(self._body), chunk_size):
            yield self._body[pos:pos + chunk_size]

    async def aclose(self):
        return None


class _FakeCivitaiApiClient:
    def __init__(self, calls: list, responder):
        self._calls = calls
        self._responder = responder

    async def __aenter__(self):
        return self

    async def __aexit__(self, exc_type, exc, tb):
        return False

    async def get(self, url: str, params=None, headers=None, **kwargs):
        self._calls.append(('GET', url, params, dict(headers or {})))
        return self._responder('GET', url, params=params, headers=headers or {})


class _MockDriveForCivitai:
    def __init__(self, oauth_cred_path: Path):
        self.oauth = SimpleNamespace(
            path=oauth_cred_path,
            _base_path=lambda: oauth_cred_path,
        )
        self.existing_by_folder: dict[tuple[str, str], list[dict]] = {}
        self.uploaded: dict[str, dict] = {}
        self._sessions: dict[str, dict] = {}

    def is_configured(self) -> bool:
        return True

    async def folders(self) -> dict[str, str]:
        return {
            'loras': 'fld_loras',
            'checkpoints': 'fld_ckpts',
            'diffusion_models': 'fld_diff',
            'embeddings': 'fld_emb',
            'vae': 'fld_vae',
            'upscale_models': 'fld_up',
            'controlnet': 'fld_cn',
        }

    async def find_in_folder(self, folder_id: str, filename: str) -> list[dict]:
        return list(self.existing_by_folder.get((folder_id, filename), []))

    async def create_resumable_session(self, folder_id: str, filename: str, *, total_size=None, mime='application/octet-stream') -> str:
        sid = f'https://www.googleapis.com/upload/drive/v3/files?uploadType=resumable&upload_id=sess_{len(self._sessions) + 1}'
        self._sessions[sid] = {
            'folder_id': folder_id,
            'filename': filename,
            'buf': bytearray(),
            'total_size': total_size,
        }
        return sid

    async def upload_chunk(self, upload_url: str, raw: bytes, *, content_range: str, mime: str):
        sess = self._sessions[upload_url]
        sess['buf'].extend(raw)
        total_part = content_range.split('/')[-1]
        is_done = total_part != '*' and len(sess['buf']) >= int(total_part)
        if is_done:
            fid = f'drv_{len(self.uploaded) + 1}'
            digest_sha = hashlib.sha256(sess['buf']).hexdigest()
            digest_md5 = hashlib.md5(sess['buf']).hexdigest()
            row = {
                'id': fid,
                'name': sess['filename'],
                'size': str(len(sess['buf'])),
                'modifiedTime': '2026-12-26T04:00:00Z',
                'md5Checksum': digest_md5,
                'sha256Checksum': digest_sha,
            }
            self.uploaded[fid] = {'row': row, 'bytes': bytes(sess['buf']), 'folder_id': sess['folder_id']}
            return _FakeHttpResponse(200, row)
        end_pos = max(0, len(sess['buf']) - 1)
        return _FakeHttpResponse(308, {}, headers={'range': f'bytes=0-{end_pos}'})

    async def trash(self, file_id: str):
        self.uploaded.pop(file_id, None)
        return {'id': file_id, 'trashed': True}

    async def scan(self, *, init_if_missing: bool = False) -> list[dict]:
        rows = []
        for fid, info in self.uploaded.items():
            r = info['row']
            rows.append({
                'id': fid,
                'drive_file_id': fid,
                'file_id': fid,
                'name': r['name'],
                'filename': r['name'],
                'kind': 'loras',
                'type': 'loras',
                'size': int(r['size']),
                'modified_at': r['modifiedTime'],
                'modified_time': r['modifiedTime'],
                'md5': r['md5Checksum'],
                'drive_path': f"DrawingStudio/models/loras/{r['name']}",
                'status': 'drive_only',
            })
        return rows


class TokenPersistenceAndMaskingTests(unittest.IsolatedAsyncioTestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.root = Path(self.tmp.name)
        self.priv_dir = self.root / 'private'
        self.priv_dir.mkdir(parents=True, exist_ok=True)
        self.drive_cred_path = self.priv_dir / 'drive.json'
        self.drive_cred_path.write_text('{"refresh_token": "r"}', encoding='utf-8')
        self.settings_fn = lambda: {'drive_credentials_file': str(self.drive_cred_path)}
        self.drive = Drive(self.settings_fn)

    def tearDown(self):
        self.tmp.cleanup()

    def test_0600_integrations_persistence_masking_and_env_fallbacks(self):
        expected_path = self.priv_dir / 'integrations.json'
        self.assertEqual(resolve_integrations_path(self.drive, self.settings_fn), expected_path)

        with patch.dict(os.environ, {'CIVITAI_API_TOKEN': '', 'DRAWING_CIVITAI_TOKEN': '', 'HF_TOKEN': '', 'DRAWING_HF_TOKEN': ''}, clear=False):
            st0 = get_integrations_status(self.drive, self.settings_fn)
            self.assertFalse(st0['civitai_configured'])
            self.assertEqual(st0['civitai_token_preview'], '')
            self.assertFalse(st0['hf_configured'])

            # Env fallback when file absent
            with patch.dict(os.environ, {'CIVITAI_API_TOKEN': 'civitai_env_secret_9a2f', 'DRAWING_HF_TOKEN': 'hf_env_secret_7788'}, clear=False):
                st_env = get_integrations_status(self.drive, self.settings_fn)
                self.assertTrue(st_env['civitai_configured'])
                self.assertEqual(st_env['civitai_token_preview'], 'civi...9a2f')
                self.assertTrue(st_env['hf_configured'])
                self.assertEqual(st_env['hf_token_preview'], 'hf_e...7788')
                self.assertNotIn('civitai_env_secret_9a2f', json.dumps(st_env))
                self.assertNotIn('hf_env_secret_7788', json.dumps(st_env))

            # Persist 0600 file
            raw_civ = 'civitai_live_tok_supersecret_9a2f'
            raw_hf = 'hf_live_tok_supersecret_abcd'
            saved_st = update_integrations_tokens(
                {'civitai_token': raw_civ, 'hf_token': raw_hf, 'use_hf_mirror': True},
                self.drive,
                self.settings_fn,
            )
            self.assertTrue(expected_path.is_file())
            if os.name != 'nt':
                self.assertEqual(stat.S_IMODE(expected_path.stat().st_mode), 0o600)
            self.assertTrue(saved_st['civitai_configured'])
            self.assertEqual(saved_st['civitai_token_preview'], 'civi...9a2f')
            self.assertTrue(saved_st['hf_configured'])
            self.assertEqual(saved_st['hf_token_preview'], 'hf_l...abcd')
            self.assertTrue(saved_st['use_hf_mirror'])
            self.assertIsInstance(saved_st['updated_at'], float)
            self.assertNotIn(raw_civ, json.dumps(saved_st))
            self.assertNotIn(raw_hf, json.dumps(saved_st))

            # Partial update (blank password input from form) preserves existing token; clear_civitai wipes it
            st_partial = update_integrations_tokens({'civitai_token': '', 'use_hf_mirror': False}, self.drive, self.settings_fn)
            self.assertTrue(st_partial['civitai_configured'])
            self.assertFalse(st_partial['use_hf_mirror'])
            eff = get_effective_tokens(self.drive, self.settings_fn)
            self.assertEqual(eff['civitai_token'], raw_civ)

            st_cleared = update_integrations_tokens({'clear_civitai': True, 'clear_hf': True}, self.drive, self.settings_fn)
            self.assertFalse(st_cleared['civitai_configured'])
            self.assertEqual(st_cleared['civitai_token_preview'], '')
            self.assertFalse(st_cleared['hf_configured'])
            self.assertEqual(mask_token_preview('short'), 'sh...t')
            self.assertEqual(mask_token_preview('abc'), '***')


class CivitaiParserAndMapperTests(unittest.TestCase):
    def test_reused_filename_does_not_mark_update_installed(self):
        row = dict(id='old', filename='style.safetensors', civitai_version_id=7, sha256='a' * 64)
        installed = _build_installed_index([row])
        for version_id, sha in [(8, ''), (7, 'b' * 64)]:
            self.assertIsNone(_match_installed_version(installed, version_id=version_id,
                                                       sha256=sha, filename=row['filename']))
        self.assertIs(_match_installed_version(installed, version_id=7, sha256='a' * 64, filename=''), row)

    def test_universal_input_parser_all_formats(self):
        p1 = parse_civitai_input('https://civitai.com/models/2543841')
        self.assertEqual((p1['model_id'], p1['version_id']), (2543841, None))

        p2 = parse_civitai_input('https://civitai.com/models/2543841/oblivion-cgi-style-lora')
        self.assertEqual((p2['model_id'], p2['version_id']), (2543841, None))

        p3 = parse_civitai_input('https://civitai.com/models/2543841?modelVersionId=3415950')
        self.assertEqual((p3['model_id'], p3['version_id']), (2543841, 3415950))

        p4 = parse_civitai_input('https://civitai.com/api/download/models/3415950')
        self.assertEqual((p4['model_id'], p4['version_id']), (None, 3415950))

        p4_red = parse_civitai_input('https://civitai.red/models/2543841?modelVersionId=3415950')
        self.assertEqual((p4_red['model_id'], p4_red['version_id']), (2543841, 3415950))

        p5 = parse_civitai_input('urn:air:sdxl:lora:civitai:2543841@3415950')
        self.assertEqual((p5['model_id'], p5['version_id'], p5['kind_hint'], p5['family_hint']), (2543841, 3415950, 'loras', 'sdxl'))

        p6 = parse_civitai_input('urn:air:illustrious:lora:civitai:2543841')
        self.assertEqual((p6['model_id'], p6['version_id'], p6['family_hint']), (2543841, None, 'illustrious'))

        p7 = parse_civitai_input('civitai:2543841@3415950')
        self.assertEqual((p7['model_id'], p7['version_id']), (2543841, 3415950))

        p8 = parse_civitai_input('2543841')
        self.assertEqual((p8['model_id'], p8['version_id'], p8['ambiguous_id']), (2543841, None, 2543841))

        p9 = parse_civitai_input('version:3415950')
        self.assertEqual((p9['model_id'], p9['version_id']), (None, 3415950))

        with self.assertRaises(ValueError):
            parse_civitai_input('https://example.com/not-civitai')
        with self.assertRaises(ValueError):
            parse_civitai_input('')

    def test_catalog_url_parser_and_type_base_model_mapping(self):
        parsed_page = parse_model_source_url('https://civitai.com/models/2543841/my-slug')
        self.assertEqual(parsed_page['source_type'], 'civitai')
        self.assertEqual(parsed_page['civitai_model_id'], 2543841)
        self.assertIsNone(parsed_page['civitai_version_id'])

        self.assertEqual(map_civitai_type('LORA'), 'loras')
        self.assertEqual(map_civitai_type('LoCon'), 'loras')
        self.assertEqual(map_civitai_type('DoRA'), 'loras')
        self.assertEqual(map_civitai_type('Checkpoint'), 'checkpoints')
        self.assertEqual(map_civitai_type('TextualInversion'), 'embeddings')
        self.assertEqual(map_civitai_type('VAE'), 'vae')
        self.assertEqual(map_civitai_type('Upscaler'), 'upscale_models')
        self.assertEqual(map_civitai_type('Controlnet'), 'controlnet')

        self.assertEqual(map_civitai_base_model('Illustrious'), 'illustrious')
        self.assertEqual(map_civitai_base_model('NoobAI XL'), 'illustrious')
        self.assertEqual(map_civitai_base_model('Anima v1'), 'anima')
        self.assertEqual(map_civitai_base_model('MOSS Image'), 'moss')
        self.assertEqual(map_civitai_base_model('Flux.1 D'), 'flux')
        self.assertEqual(map_civitai_base_model('Pony'), 'pony')
        self.assertEqual(map_civitai_base_model('SDXL 1.0'), 'sdxl')
        self.assertEqual(map_civitai_base_model('SD 1.5'), 'sd15')
        self.assertEqual(map_civitai_base_model(' Wan Video 2.1 '), 'wan-video-2-1')


class CivitaiAsgiAndDownloaderTests(unittest.IsolatedAsyncioTestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.root = Path(self.tmp.name)
        self.db = Database(self.root / 'studio.sqlite3')
        self.db.save('settings', {'id': 'main', 'drive_credentials_file': str(self.root / 'private' / 'drive.json')})
        (self.root / 'private').mkdir(parents=True, exist_ok=True)
        (self.root / 'private' / 'drive.json').write_text('{"refresh_token": "tok"}', encoding='utf-8')
        self.auth = Auth(self.db)
        self.api_key = self.auth.key('civitai-test')['key']
        self.headers = {'Authorization': f'Bearer {self.api_key}'}
        self.drive = _MockDriveForCivitai(self.root / 'private' / 'drive.json')
        self.workflows = WorkflowStore(self.root)
        self.workflows.sync_bundled(Path(__file__).resolve().parent.parent / 'workflows')
        self.gallery = Gallery(self.db, self.drive, self.root, settings=lambda: self.db.get('settings', 'main') or {})
        self.api_calls: list = []

    def tearDown(self):
        self.tmp.cleanup()

    async def test_tokens_search_resolve_pull_redirect_scoping_and_scan_preservation(self):
        lora_bytes = b'SAFETENSORS_TEST_WEIGHTS_' * 256
        lora_sha = hashlib.sha256(lora_bytes).hexdigest()
        sample_model = _sample_civitai_model_payload(
            model_id=2543841,
            version_id=3415950,
            filename='oblivion_cgi_v2.safetensors',
            sha256=lora_sha,
            size_bytes=len(lora_bytes),
        )
        second_model = _sample_civitai_model_payload(
            model_id=998877,
            version_id=776655,
            filename='already_installed.safetensors',
            sha256='b' * 64,
            size_bytes=4096,
            base_model='MOSS',
        )
        self.db.save('models', {
            'id': 'drv_existing_99',
            'drive_file_id': 'drv_existing_99',
            'name': 'already_installed.safetensors',
            'filename': 'already_installed.safetensors',
            'kind': 'loras',
            'status': 'drive',
            'sha256': 'b' * 64,
        })

        def api_responder(method, url, *, params=None, headers=None):
            if url.endswith('/api/v1/models'):
                return _FakeHttpResponse(200, {
                    'items': [sample_model, second_model],
                    'metadata': {'nextCursor': 'cur_next_2', 'currentPage': 1},
                })
            if url.endswith('/api/v1/models/2543841'):
                return _FakeHttpResponse(200, sample_model)
            if url.endswith('/api/v1/models/3415950'):
                # Simulate plain numeric version_id 404ing on /models/{id} and succeeding on /model-versions/{id}
                return _FakeHttpResponse(404, {})
            if url.endswith('/api/v1/model-versions/3415950'):
                return _FakeHttpResponse(200, {
                    **sample_model['modelVersions'][0],
                    'model': {'name': sample_model['name'], 'type': 'LORA', 'nsfw': False},
                })
            raise AssertionError(f'Unexpected Civitai API URL: {url}')

        downloader = DriveModelDownloader(
            self.db,
            self.drive,
            lambda: None,
            lambda: None,
            lambda *a: None,
            self.root,
            allow_private_urls=True,
            chunk_size=256 * 1024,
        )

        # Track upstream download headers across Civitai 307 -> Cloudflare R2 redirect
        download_hop_headers: list[tuple[str, str, dict]] = []

        class _FakeDownloadStreamClient:
            def __init__(self, *args, **kwargs):
                pass

            async def __aenter__(self):
                return self

            async def __aexit__(self, exc_type, exc, tb):
                return False

            async def head(self, url, headers=None, follow_redirects=False):
                download_hop_headers.append(('HEAD', url, dict(headers or {})))
                if 'civitai.com/api/download/models/3415950' in url:
                    return _FakeHttpResponse(
                        307,
                        headers={'location': 'https://r2-presigned.example-cdn.com/oblivion_cgi_v2.safetensors?X-Amz-Signature=sig123'},
                    )
                if 'civitai.com/api/download/models/401401' in url:
                    return _FakeHttpResponse(401, headers={})
                return _FakeHttpResponse(
                    200,
                    headers={
                        'content-length': str(len(lora_bytes)),
                        'content-disposition': 'attachment; filename="oblivion_cgi_v2.safetensors"',
                    },
                )

            def build_request(self, method, url, headers=None):
                return SimpleNamespace(method=method, url=url, headers=dict(headers or {}))

            async def send(self, req, stream=True):
                download_hop_headers.append((req.method, req.url, dict(req.headers)))
                if 'civitai.com/api/download/models/3415950' in req.url:
                    return _FakeHttpResponse(
                        307,
                        headers={'location': 'https://r2-presigned.example-cdn.com/oblivion_cgi_v2.safetensors?X-Amz-Signature=sig123'},
                    )
                if 'civitai.com/api/download/models/401401' in req.url:
                    return _FakeHttpResponse(401, body=b'Unauthorized')
                return _FakeHttpResponse(
                    200,
                    headers={'content-length': str(len(lora_bytes))},
                    body=lora_bytes,
                )

        downloader.http_client_factory = _FakeDownloadStreamClient

        settings_fn = lambda: self.db.get('settings', 'main') or {'colab_credentials_file': str(self.root / 'private' / 'colab.json')}
        fake_runtime = SimpleNamespace(
            status=lambda: asyncio.sleep(0, result={'state': 'off'}),
            settings=settings_fn,
            oauth=OAuth(settings_fn, 'colab'),
            handle={'state': 'off'},
        )

        with (
            patch.object(main, 'db', self.db),
            patch.object(main, 'auth', self.auth),
            patch.object(main, 'drive', self.drive),
            patch.object(main, 'runtime', fake_runtime),
            patch.object(main, 'oauth_flows', None),
            patch.object(main, 'model_downloader', downloader),
            patch.object(main, 'civitai_http_client_factory', lambda: _FakeCivitaiApiClient(self.api_calls, api_responder)),
            patch.dict(os.environ, {'CIVITAI_API_TOKEN': '', 'DRAWING_CIVITAI_TOKEN': '', 'HF_TOKEN': '', 'DRAWING_HF_TOKEN': ''}, clear=False),
        ):
            async with httpx.AsyncClient(transport=httpx.ASGITransport(app=main.app), base_url='http://test') as client:
                # 1) Save tokens via POST /api/integrations/tokens & verify alias /api/civitai/config + /api/settings
                secret_civ = 'civitai_secret_token_value_9a2f'
                secret_hf = 'hf_secret_token_value_1122'
                r_tok = await client.post('/api/integrations/tokens', headers=self.headers, json={
                    'civitai_token': secret_civ,
                    'hf_token': secret_hf,
                    'use_hf_mirror': True,
                })
                self.assertEqual(r_tok.status_code, 200)
                tok_json = r_tok.json()
                self.assertTrue(tok_json['civitai_configured'])
                self.assertEqual(tok_json['civitai_token_preview'], 'civi...9a2f')
                self.assertTrue(tok_json['hf_configured'])
                self.assertEqual(tok_json['hf_token_preview'], 'hf_s...1122')
                self.assertNotIn(secret_civ, json.dumps(tok_json))
                self.assertNotIn(secret_hf, json.dumps(tok_json))

                r_alias = await client.get('/api/civitai/config', headers=self.headers)
                self.assertEqual(r_alias.status_code, 200)
                self.assertEqual(r_alias.json()['civitai_token_preview'], 'civi...9a2f')

                r_settings = await client.get('/api/settings', headers=self.headers)
                self.assertEqual(r_settings.status_code, 200)
                s_json = r_settings.json()
                self.assertTrue(s_json['civitai_configured'])
                self.assertTrue(s_json['hf_configured'])
                self.assertNotIn(secret_civ, json.dumps(s_json))
                self.assertNotIn(secret_hf, json.dumps(s_json))

                # 2) GET /api/civitai/search: cursor pagination on q, limit clamping, Bearer header, Drive cross-check
                self.api_calls.clear()
                r_search = await client.get(
                    '/api/civitai/search',
                    headers=self.headers,
                    params={'q': 'oblivion', 'types': 'LORA', 'base_model': 'Illustrious', 'limit': 999, 'page': 3, 'cursor': 'cur_1'},
                )
                self.assertEqual(r_search.status_code, 200)
                s_payload = r_search.json()
                self.assertEqual(len(s_payload['items']), 2)
                self.assertFalse(s_payload['items'][0]['versions'][0]['already_in_drive'])
                self.assertTrue(s_payload['items'][1]['versions'][0]['already_in_drive'])
                self.assertEqual(s_payload['items'][1]['versions'][0]['existing_model_id'], 'drv_existing_99')

                _, called_url, called_params, called_hdrs = self.api_calls[-1]
                self.assertEqual(called_hdrs.get('Authorization'), f'Bearer {secret_civ}')
                param_dict = dict(called_params)
                self.assertEqual(param_dict['limit'], '50')  # bounded to 50
                self.assertEqual(param_dict['query'], 'oblivion')
                self.assertEqual(param_dict['cursor'], 'cur_1')
                self.assertNotIn('page', param_dict)  # never send page when query search is active

                # 3) POST /api/civitai/resolve with plain numeric version_id fallback (404 on /models -> 200 on /model-versions)
                r_resolve = await client.post('/api/civitai/resolve', headers=self.headers, json={'input': '3415950'})
                self.assertEqual(r_resolve.status_code, 200)
                res_mod = r_resolve.json()['model']
                self.assertEqual(res_mod['selected_version_id'], 3415950)
                self.assertEqual(res_mod['versions'][0]['filename'], 'oblivion_cgi_v2.safetensors')
                self.assertEqual(res_mod['versions'][0]['family'], 'illustrious')
                self.assertEqual(res_mod['versions'][0]['recommended_weight'], 0.75)
                self.assertEqual(res_mod['versions'][0]['trained_words'], ['oblivion_cg', 'dramatic_rim_light'])

                # 4) POST /api/civitai/pull -> auto-injects saved token, scopes Authorization away from R2 redirect, enriches DB!
                r_pull = await client.post('/api/civitai/pull', headers=self.headers, json={
                    'input': 'https://civitai.com/models/2543841?modelVersionId=3415950',
                    'mode': 'server',
                })
                self.assertEqual(r_pull.status_code, 200)
                pull_data = r_pull.json()
                self.assertTrue(pull_data['ok'])
                job_id = pull_data['job']['id']

                for _ in range(80):
                    cur_job = downloader.get_job(job_id)
                    if cur_job['status'] in {'completed', 'error', 'cancelled'}:
                        break
                    await asyncio.sleep(0.03)
                cur_job = downloader.get_job(job_id)
                self.assertEqual(cur_job['status'], 'completed', cur_job)

                # Verify Authorization header was sent ONLY to civitai.com and NEVER to r2-presigned.example-cdn.com
                civitai_hops = [h for _, u, h in download_hop_headers if 'civitai.com' in u]
                r2_hops = [h for _, u, h in download_hop_headers if 'r2-presigned.example-cdn.com' in u]
                self.assertTrue(civitai_hops)
                self.assertTrue(r2_hops)
                for h in civitai_hops:
                    self.assertEqual(h.get('Authorization'), f'Bearer {secret_civ}')
                for h in r2_hops:
                    self.assertNotIn('Authorization', h)
                    self.assertNotIn('authorization', {k.lower() for k in h})
                self.assertNotIn('Authorization', _upstream_headers('https://r2.cloudflarestorage.com/x', civitai_token=secret_civ))

                # Verify SQLite models record has all rich Civitai metadata
                saved_model = self.db.get('models', cur_job['drive_file_id'])
                self.assertEqual(saved_model['civitai_model_id'], 2543841)
                self.assertEqual(saved_model['civitai_version_id'], 3415950)
                self.assertEqual(saved_model['family'], 'illustrious')
                self.assertEqual(saved_model['trigger_words'], ['oblivion_cg', 'dramatic_rim_light'])
                self.assertEqual(saved_model['recommended_weight'], 0.75)
                self.assertEqual(saved_model['sha256'], lora_sha)
                self.assertEqual(saved_model['preview_url'], 'https://image.civitai.com/preview/oblivion_v2.webp')
                self.assertIn('anime', saved_model['tags'])

                # 5) POST /api/models/scan preserves all Civitai metadata fields!
                r_scan = await client.post('/api/models/scan', headers=self.headers)
                self.assertEqual(r_scan.status_code, 200)
                after_scan = self.db.get('models', cur_job['drive_file_id'])
                self.assertEqual(after_scan['civitai_model_id'], 2543841)
                self.assertEqual(after_scan['civitai_version_id'], 3415950)
                self.assertEqual(after_scan['trigger_words'], ['oblivion_cg', 'dramatic_rim_light'])
                self.assertEqual(after_scan['preview_url'], 'https://image.civitai.com/preview/oblivion_v2.webp')
                self.assertEqual(after_scan['sha256'], lora_sha)

                # 6) skip_existing=True on an existing un-enriched Drive file still persists Civitai metadata!
                self.drive.existing_by_folder[('fld_loras', 'oblivion_skip_enrich.safetensors')] = [{
                    'id': 'drv_preexisting_1',
                    'name': 'oblivion_skip_enrich.safetensors',
                    'size': str(len(lora_bytes)),
                    'modifiedTime': '2026-12-26T04:10:00Z',
                }]
                self.db.save('models', {
                    'id': 'drv_preexisting_1',
                    'drive_file_id': 'drv_preexisting_1',
                    'name': 'oblivion_skip_enrich.safetensors',
                    'filename': 'oblivion_skip_enrich.safetensors',
                    'kind': 'loras',
                    'status': 'drive',
                })
                r_pull_skip = await client.post('/api/civitai/pull', headers=self.headers, json={
                    'version_id': 3415950,
                    'filename': 'oblivion_skip_enrich',  # extension auto-sanitized to .safetensors
                    'trigger_words': 'custom_trig_a, custom_trig_b',
                    'mode': 'server',
                    'skip_existing': True,
                })
                self.assertEqual(r_pull_skip.status_code, 200)
                skip_job_id = r_pull_skip.json()['job']['id']
                for _ in range(80):
                    sj = downloader.get_job(skip_job_id)
                    if sj['status'] in {'completed', 'error', 'cancelled'}:
                        break
                    await asyncio.sleep(0.03)
                sj = downloader.get_job(skip_job_id)
                self.assertEqual(sj['status'], 'completed')
                self.assertTrue(sj['skipped'])
                enriched_pre = self.db.get('models', 'drv_preexisting_1')
                self.assertEqual(enriched_pre['civitai_version_id'], 3415950)
                self.assertEqual(enriched_pre['trigger_words'], ['custom_trig_a', 'custom_trig_b'])
                self.assertEqual(enriched_pre['family'], 'illustrious')

                # 7) Civitai HTTP 401 surfaces clear Chinese API Key configuration message
                await client.post('/api/integrations/tokens', headers=self.headers, json={'clear_civitai': True})
                r_401 = await client.post('/api/models/downloads', headers=self.headers, json={
                    'url': 'https://civitai.com/api/download/models/401401',
                    'kind': 'loras',
                    'filename': 'gated_lora.safetensors',
                    'mode': 'server',
                })
                self.assertEqual(r_401.status_code, 202)
                err_job_id = r_401.json()['jobs'][0]['id']
                for _ in range(80):
                    ej = downloader.get_job(err_job_id)
                    if ej['status'] in {'completed', 'error', 'cancelled'}:
                        break
                    await asyncio.sleep(0.03)
                ej = downloader.get_job(err_job_id)
                self.assertEqual(ej['status'], 'error')
                self.assertIn('Civitai API Key', ej['error'])

        await downloader.shutdown()


class EnhancedLoraAndGenerationApiTests(unittest.IsolatedAsyncioTestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.root = Path(self.tmp.name)
        self.db = Database(self.root / 'studio.sqlite3')
        self.db.save('settings', {'id': 'main'})
        self.auth = Auth(self.db)
        self.api_key = self.auth.key('gen-test')['key']
        self.headers = {'Authorization': f'Bearer {self.api_key}'}
        self.workflows = WorkflowStore(self.root)
        self.workflows.sync_bundled(Path(__file__).resolve().parent.parent / 'workflows')

        # Seed base checkpoint, diffusion_model, and two Civitai LoRAs
        self.db.save('models', {
            'id': 'ckpt_wai_v17',
            'drive_file_id': 'ckpt_wai_v17',
            'name': 'wai_illustrious_sdxl_v17.safetensors',
            'filename': 'wai_illustrious_sdxl_v17.safetensors',
            'kind': 'checkpoints',
            'family': 'illustrious',
            'status': 'ready',
            'size': 6900000000,
        })
        self.db.save('models', {
            'id': 'diff_moss_sft',
            'drive_file_id': 'diff_moss_sft',
            'name': 'moss_image_sft_int8_convrot.safetensors',
            'filename': 'moss_image_sft_int8_convrot.safetensors',
            'kind': 'diffusion_models',
            'family': 'moss',
            'status': 'drive',
            'size': 5400000000,
        })
        self.db.save('models', {
            'id': 'lora_oblivion',
            'drive_file_id': 'lora_oblivion',
            'name': 'Oblivion CGI LoRA',
            'filename': 'oblivion_cgi_v2.safetensors',
            'kind': 'loras',
            'family': 'illustrious',
            'status': 'ready',
            'size': 150000000,
            'trigger_words': ['oblivion_cg', 'rim_lighting'],
            'recommended_weight': 0.75,
            'civitai_model_id': 2543841,
            'civitai_version_id': 3415950,
            'civitai_url': 'https://civitai.com/models/2543841?modelVersionId=3415950',
            'preview_url': 'https://image.civitai.com/preview/oblivion.webp',
            'favorite': True,
            'tags': ['cg', 'style'],
            'notes': 'CG lighting LoRA',
        })
        self.db.save('models', {
            'id': 'lora_moss_25d',
            'drive_file_id': 'lora_moss_25d',
            'name': 'MOSS 2.5D Style',
            'filename': 'moss_wangzhe_25d.safetensors',
            'kind': 'loras',
            'family': 'moss',
            'status': 'drive',
            'size': 142000000,
            'trigger_words': ['wangzhe_25d'],
            'recommended_weight': 0.8,
            'civitai_model_id': 2600001,
            'civitai_version_id': 3430983,
        })

    def tearDown(self):
        self.tmp.cleanup()

    async def test_api_loras_v1_models_and_flexible_lora_normalization_in_tasks_and_v1_images(self):
        fake_runtime = SimpleNamespace(
            status=lambda: asyncio.sleep(0, result={'state': 'ready'}),
            handle={'state': 'ready'},
            oauth=SimpleNamespace(path=self.root / 'colab.json'),
        )
        fake_llm_rt = SimpleNamespace(
            get_config=lambda: {'model_alias': 'qwen4-test', 'ctx_size': 32768, 'enable_thinking': True},
            handle={'state': 'off', 'loaded_models': ['qwen4-test']},
        )
        tasks_mgr = Tasks(self.db, fake_runtime, SimpleNamespace(), None, self.workflows, lambda *a: None)

        # 1) Direct Tasks.submit with all flexible LoRA formats + prompt <lora:...> extraction + auto_trigger_words
        task_row = await tasks_mgr.submit({
            'model': 'wai_illustrious_sdxl_v17.safetensors',
            'prompt': '1girl, silver hair, rim_lighting <lora:moss_wangzhe_25d:0.65>',
            'loras': [
                {'civitai_version_id': 3415950, 'weight': 0.85},
            ],
            'auto_trigger_words': True,
        })
        snap = task_row['params']
        # <lora:...> stripped from prompt; oblivion_cg & wangzhe_25d appended; rim_lighting NOT duplicated!
        self.assertNotIn('<lora:', snap['prompt'])
        self.assertIn('oblivion_cg', snap['prompt'])
        self.assertIn('wangzhe_25d', snap['prompt'])
        self.assertEqual(snap['prompt'].lower().count('rim_lighting'), 1)

        lora_nodes = [n for n in task_row['prompt'].values() if n['class_type'] == 'LoraLoader']
        self.assertEqual(len(lora_nodes), 2)
        by_lora_name = {n['inputs']['lora_name']: n['inputs'] for n in lora_nodes}
        self.assertAlmostEqual(by_lora_name['oblivion_cgi_v2.safetensors']['strength_model'], 0.85)
        self.assertAlmostEqual(by_lora_name['moss_wangzhe_25d.safetensors']['strength_model'], 0.65)

        # Test shorthand strings ("civitai:3415950:0.7", "oblivion_cgi_v2.safetensors:0.9", {"lora": ..., "strength": ...})
        p_short = normalize_generation_loras_and_prompt(
            {
                'prompt': 'portrait',
                'loras': ['civitai:3415950:0.7', {'lora': 'moss_wangzhe_25d', 'strength': 0.55}],
                'auto_trigger_words': True,
            },
            self.db.list('models'),
        )
        self.assertEqual(len(p_short['loras']), 2)
        self.assertEqual(p_short['loras'][0]['name'], 'oblivion_cgi_v2.safetensors')
        self.assertAlmostEqual(p_short['loras'][0]['strength_model'], 0.7)
        self.assertEqual(p_short['loras'][1]['name'], 'moss_wangzhe_25d.safetensors')
        self.assertAlmostEqual(p_short['loras'][1]['strength_model'], 0.55)
        self.assertIn('oblivion_cg', p_short['prompt'])
        self.assertIn('wangzhe_25d', p_short['prompt'])

        # MOSS JSON layout prompt keeps valid JSON while injecting trigger words into summary.caption
        p_moss_json = normalize_generation_loras_and_prompt(
            {
                'prompt': json.dumps({'summary': {'caption': '1girl, courtyard'}, 'regions': []}, ensure_ascii=False),
                'loras': ['civitai:3430983:0.8'],
                'auto_trigger_words': True,
            },
            self.db.list('models'),
        )
        parsed_moss = json.loads(p_moss_json['prompt'])
        self.assertIn('wangzhe_25d', parsed_moss['summary']['caption'])

        # Missing Civitai LoRA raises clear ValueError pointing to POST /api/civitai/pull
        with self.assertRaises(ValueError) as ctx:
            await tasks_mgr.submit({
                'model': 'wai_illustrious_sdxl_v17.safetensors',
                'prompt': '1girl',
                'loras': [{'civitai_version_id': 9999999, 'weight': 0.8}],
            })
        self.assertIn('/api/civitai/pull', str(ctx.exception))
        self.assertIn('9999999', str(ctx.exception))

        # Prepare a dummy completed PNG in gallery so POST /v1/images/generations returns b64_json cleanly
        img_dir = self.root / 'images'
        img_dir.mkdir(parents=True, exist_ok=True)
        img_path = img_dir / 'out_test.png'
        buf = io.BytesIO()
        Image.new('RGB', (16, 16), color=(80, 120, 200)).save(buf, format='PNG')
        img_bytes = buf.getvalue()
        img_path.write_bytes(img_bytes)
        self.db.save('gallery', {
            'id': 'gal_1',
            'filename': 'out_test.png',
            'local_path': str(img_path),
            'url': '/api/gallery/gal_1/download',
        })

        submitted_v1_params: list[dict] = []
        real_submit = tasks_mgr.submit

        async def auto_complete_submit(params):
            submitted_v1_params.append(dict(params))
            row = await real_submit(params)
            return self.db.save('tasks', {**row, 'status': 'completed', 'results': ['gal_1']})

        fake_v1_tasks = SimpleNamespace(submit=auto_complete_submit)

        with (
            patch.object(main, 'db', self.db),
            patch.object(main, 'auth', self.auth),
            patch.object(main, 'runtime', fake_runtime),
            patch.object(main, 'llm_runtime', fake_llm_rt),
            patch.object(main, 'tasks', fake_v1_tasks),
            patch.object(main, 'gallery', None),
        ):
            async with httpx.AsyncClient(transport=httpx.ASGITransport(app=main.app), base_url='http://test') as client:
                # 2) GET /api/loras with filtering
                r_loras = await client.get('/api/loras', headers=self.headers, params={'family': 'illustrious'})
                self.assertEqual(r_loras.status_code, 200)
                loras_list = r_loras.json()
                self.assertEqual(len(loras_list), 1)
                self.assertEqual(loras_list[0]['id'], 'lora_oblivion')
                self.assertEqual(loras_list[0]['civitai_version_id'], 3415950)
                self.assertEqual(loras_list[0]['trigger_words'], ['oblivion_cg', 'rim_lighting'])

                # 3) GET /v1/models (checkpoints + diffusion_models) & ?include_loras=true
                r_m_base = await client.get('/v1/models', headers=self.headers)
                self.assertEqual(r_m_base.status_code, 200)
                ids_base = {m['id']: m for m in r_m_base.json()['data']}
                self.assertIn('ckpt_wai_v17', ids_base)
                self.assertIn('diff_moss_sft', ids_base)
                self.assertEqual(ids_base['diff_moss_sft']['kind'], 'diffusion_models')
                self.assertNotIn('lora_oblivion', ids_base)

                r_m_all = await client.get('/v1/models', headers=self.headers, params={'include_loras': 'true'})
                self.assertEqual(r_m_all.status_code, 200)
                ids_all = {m['id']: m for m in r_m_all.json()['data']}
                self.assertIn('lora_oblivion', ids_all)
                self.assertEqual(ids_all['lora_oblivion']['civitai_version_id'], 3415950)
                self.assertEqual(ids_all['lora_oblivion']['trigger_words'], ['oblivion_cg', 'rim_lighting'])

                # 4) POST /v1/images/generations with top-level loras, auto_trigger_words, negative_prompt, steps, cfg, size
                r_gen = await client.post('/v1/images/generations', headers=self.headers, json={
                    'model': 'wai_illustrious_sdxl_v17.safetensors',
                    'prompt': '1girl, starry sky',
                    'negative_prompt': 'lowres, blurry',
                    'size': '832x1216',
                    'steps': 24,
                    'cfg': 5.0,
                    'seed': 12345,
                    'loras': ['civitai:3415950:0.8'],
                    'auto_trigger_words': True,
                })
                self.assertEqual(r_gen.status_code, 200)
                gen_data = r_gen.json()['data']
                self.assertEqual(base64.b64decode(gen_data[0]['b64_json']), img_bytes)

                saved_tasks = self.db.list('tasks')
                latest_task = max(saved_tasks, key=lambda t: t['created_at'])
                self.assertEqual(latest_task['params']['width'], 832)
                self.assertEqual(latest_task['params']['height'], 1216)
                self.assertEqual(latest_task['params']['steps'], 24)
                self.assertEqual(latest_task['params']['negative_prompt'], 'lowres, blurry')
                self.assertIn('oblivion_cg', latest_task['params']['prompt'])

                # Missing Civitai LoRA on /v1/images/generations returns 400 actionable error
                r_bad = await client.post('/v1/images/generations', headers=self.headers, json={
                    'model': 'wai_illustrious_sdxl_v17.safetensors',
                    'prompt': '1girl',
                    'loras': ['civitai:8888888:0.8'],
                })
                self.assertEqual(r_bad.status_code, 400)
                self.assertIn('/api/civitai/pull', r_bad.json()['error']['message'])

    def test_cli_download_models_civitai_repeatable_flag(self):
        parser = dl_cli.build_parser()
        args = parser.parse_args([
            '--civitai', 'https://civitai.com/models/2543841',
            '--civitai', 'urn:air:sdxl:lora:civitai:123@456',
            '--civitai-token', 'civ_cli_tok',
            '--mode', 'server',
        ])
        self.assertEqual(args.civitai, ['https://civitai.com/models/2543841', 'urn:air:sdxl:lora:civitai:123@456'])
        self.assertEqual(args.civitai_token, 'civ_cli_tok')

        recorded_requests: list[tuple[str, str, dict | None]] = []

        class _FakeStudioClient:
            def __init__(self, *a, **kw):
                pass

            def login_if_needed(self):
                return None

            def request(self, method, path, json_body=None):
                recorded_requests.append((method, path, json_body))
                idx = len(recorded_requests)
                return 200, {
                    'ok': True,
                    'resolved': {'version_id': 3415950 + idx, 'family': 'illustrious', 'trigger_words': ['oblivion_cg']},
                    'job': {'id': f'dl_cli_{idx}', 'mode': 'server', 'kind': 'loras', 'filename': f'lora_{idx}.safetensors'},
                }

        with patch.object(dl_cli, 'StudioClient', _FakeStudioClient):
            rc = dl_cli.main([
                '--civitai', 'https://civitai.com/models/2543841',
                '--civitai', '3415950',
                '--civitai-token', 'civ_cli_tok',
                '--mode', 'server',
            ])
        self.assertEqual(rc, 0)
        self.assertEqual(len(recorded_requests), 2)
        self.assertEqual(recorded_requests[0][0], 'POST')
        self.assertEqual(recorded_requests[0][1], '/api/civitai/pull')
        self.assertEqual(recorded_requests[0][2]['input'], 'https://civitai.com/models/2543841')
        self.assertEqual(recorded_requests[0][2]['civitai_token'], 'civ_cli_tok')
        self.assertEqual(recorded_requests[1][2]['input'], '3415950')


if __name__ == '__main__':
    unittest.main()
