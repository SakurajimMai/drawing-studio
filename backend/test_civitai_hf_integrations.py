"""Focused unit tests for HuggingFace Hub HTTP/LFS protocol and Civitai PNG metadata & MCP transport."""
from __future__ import annotations

import base64
import hashlib
import io
import json
import unittest

from PIL import Image

from .civitai_publish import (
    CivitaiMcpSession,
    build_civitai_image_metadata,
    inject_png_parameters_chunk,
    prepare_image_bytes_for_civitai,
)
from .huggingface import (
    commit_files_to_huggingface,
    infer_hf_drive_kind,
    normalize_upload_path_in_repo,
    parse_hf_input,
    scrub_secrets,
    select_hf_file_for_pull,
)
from .test_civitai_api import _FakeHttpResponse


class _MockClient:
    def __init__(self, handler):
        self._handler = handler

    async def __aenter__(self):
        return self

    async def __aexit__(self, exc_type, exc, tb):
        return False

    async def post(self, url, *, headers=None, json=None, content=None, **kwargs):
        return await self._handler('POST', url, headers=headers or {}, json_body=json, content=content)

    async def put(self, url, *, headers=None, content=None, **kwargs):
        return await self._handler('PUT', url, headers=headers or {}, content=content)


class HuggingFaceProtocolUnitTests(unittest.IsolatedAsyncioTestCase):
    def test_parse_hf_input_and_drive_kind_recommendation(self):
        p1 = parse_hf_input('Comfy-Org/MOSS-Image')
        self.assertEqual((p1['repo_id'], p1['repo_type'], p1['revision'], p1['repo_path']), ('Comfy-Org/MOSS-Image', 'model', 'main', ''))

        p2 = parse_hf_input('https://hf-mirror.com/SPK1337/Qwen4-NInfer/resolve/AllowA4/models/qwen4.ninfer')
        self.assertEqual(p2['repo_id'], 'SPK1337/Qwen4-NInfer')
        self.assertEqual(p2['revision'], 'AllowA4')
        self.assertEqual(p2['repo_path'], 'models/qwen4.ninfer')

        p3 = parse_hf_input('https://huggingface.co/datasets/artist/manga-archive/tree/v1/ch01')
        self.assertEqual((p3['repo_id'], p3['repo_type'], p3['revision'], p3['repo_path']), ('artist/manga-archive', 'dataset', 'v1', 'ch01'))

        for bad in ('', '../etc/passwd', 'https://evil.example/a/b', 'owner/repo/../../secret'):
            with self.assertRaises(ValueError):
                parse_hf_input(bad)

        for bad_dest in ('../outside.png', 'a/../../b.png', '.git/config', 'sub/.git/hooks'):
            with self.assertRaises(ValueError):
                normalize_upload_path_in_repo(bad_dest, 'pic.png')

        self.assertEqual(normalize_upload_path_in_repo('artworks/', 'pic.png'), 'artworks/pic.png')
        self.assertEqual(normalize_upload_path_in_repo('', 'pic.png'), 'pic.png')

        # Drive folder recommendations across weights
        self.assertEqual(infer_hf_drive_kind('Qwen3.5-4B.Q8_0.gguf'), 'llm')
        self.assertEqual(infer_hf_drive_kind('Qwen4.ninfer'), 'llm')
        self.assertEqual(infer_hf_drive_kind('split_files/vae/flux2-vae.safetensors'), 'vae')
        self.assertEqual(infer_hf_drive_kind('split_files/text_encoders/qwen_3.safetensors'), 'text_encoders')
        self.assertEqual(infer_hf_drive_kind('split_files/diffusion_models/anima.safetensors'), 'diffusion_models')
        self.assertEqual(infer_hf_drive_kind('adapter_model.safetensors', library_name='peft'), 'loras')
        self.assertEqual(infer_hf_drive_kind('4x-AnimeSharp.pth'), 'upscale_models')
        self.assertEqual(infer_hf_drive_kind('waiIllustrious_v17.safetensors', tags=['sdxl']), 'checkpoints')

    def test_select_hf_file_disambiguates_multi_weight_repos(self):
        repo = {
            'repo_id': 'org/multi-gguf',
            'path_hint': '',
            'files': [
                {'repo_path': 'model-q4.gguf', 'filename': 'model-q4.gguf'},
                {'repo_path': 'model-q8.gguf', 'filename': 'model-q8.gguf'},
            ],
        }
        with self.assertRaises(ValueError):
            select_hf_file_for_pull(repo)
        chosen = select_hf_file_for_pull(repo, 'model-q4.gguf')
        self.assertEqual(chosen['repo_path'], 'model-q4.gguf')

    async def test_hf_multipart_lfs_commit_and_self_namespace_fallback(self):
        payload = b'A' * 10 + b'B' * 10 + b'C' * 5
        expected_sha = hashlib.sha256(payload).hexdigest()
        events = []

        async def handler(method, url, *, headers=None, json_body=None, content=None):
            events.append((method, url, json_body, content))
            if url.endswith('/api/repos/create'):
                if 'organization' in json_body:
                    return _FakeHttpResponse(400, {'error': 'You cannot pass your own username as organization'})
                return _FakeHttpResponse(201, {'url': 'https://huggingface.co/selfuser/weights'})
            if '/preupload/' in url:
                return _FakeHttpResponse(200, {'files': [{'path': 'weights/demo.safetensors', 'uploadMode': 'lfs'}]})
            if url.endswith('.git/info/lfs/objects/batch'):
                return _FakeHttpResponse(200, {
                    'transfer': 'multipart',
                    'objects': [{
                        'oid': expected_sha,
                        'size': len(payload),
                        'actions': {
                            'upload': {
                                'href': 'https://lfs.hf.test/complete',
                                'header': {
                                    'chunk_size': '10',
                                    '1': 'https://s3.hf.test/part1',
                                    '2': 'https://s3.hf.test/part2',
                                    '3': 'https://s3.hf.test/part3',
                                },
                            },
                            'verify': {'href': 'https://huggingface.co/api/lfs/verify'},
                        },
                    }],
                })
            if method == 'PUT' and url.startswith('https://s3.hf.test/part'):
                pno = url[-1]
                return _FakeHttpResponse(200, {}, headers={'ETag': f'"etag-{pno}"'})
            if url == 'https://lfs.hf.test/complete':
                self.assertEqual(len(json_body['parts']), 3)
                self.assertEqual(json_body['parts'][0], {'partNumber': 1, 'etag': '"etag-1"'})
                return _FakeHttpResponse(200, {})
            if url == 'https://huggingface.co/api/lfs/verify':
                self.assertEqual(json_body, {'oid': expected_sha, 'size': len(payload)})
                return _FakeHttpResponse(200, {})
            if '/commit/' in url:
                lines = [json.loads(ln) for ln in content.decode('utf-8').strip().splitlines()]
                self.assertEqual(lines[1]['key'], 'lfsFile')
                self.assertEqual(lines[1]['value']['oid'], expected_sha)
                return _FakeHttpResponse(200, {'commitOid': 'abc12345'})
            raise AssertionError(f'Unhandled {method} {url}')

        res = await commit_files_to_huggingface(
            repo_id='selfuser/weights',
            repo_type='model',
            files=[{'path': 'weights/demo.safetensors', 'bytes': payload}],
            hf_token='hf_secret_token_xyz123456',
            client_factory=lambda: _MockClient(handler),
        )
        self.assertEqual(res['commit_oid'], 'abc12345')
        self.assertEqual(res['files'][0]['upload_mode'], 'lfs')
        self.assertEqual(scrub_secrets('Err Bearer hf_secret_token_xyz123456', 'hf_secret_token_xyz123456'), 'Err Bearer ***')


class CivitaiMetadataAndMcpStreamTests(unittest.IsolatedAsyncioTestCase):
    def test_lossless_png_ascii_and_utf8_itxt_chunk_injection_and_jpeg_conversion(self):
        buf = io.BytesIO()
        Image.new('RGBA', (64, 96), (20, 40, 80, 255)).save(buf, format='PNG')
        raw_png = buf.getvalue()

        # ASCII / Latin-1 uses tEXt; CJK Unicode uses iTXt; re-injection replaces cleanly
        first = inject_png_parameters_chunk(raw_png, '1girl, solo\nSteps: 20, Seed: 1')
        second = inject_png_parameters_chunk(first, '少女, 庭院灯火\nNegative prompt: 模糊\nSteps: 28, Seed: 99')
        with Image.open(io.BytesIO(second)) as im:
            self.assertEqual(im.size, (64, 96))
            self.assertEqual(im.info.get('parameters'), '少女, 庭院灯火\nNegative prompt: 模糊\nSteps: 28, Seed: 99')

        # JPEG converts to PNG carrying embedded Civitai resources when embed_metadata=True
        jbuf = io.BytesIO()
        Image.new('RGB', (80, 80), 'teal').save(jbuf, format='JPEG')
        row = {
            'id': 'g1',
            'params': {
                'prompt': json.dumps({'summary': {'caption': '1girl, moonlit shrine'}}),
                'loras': [{'civitai_version_id': 3415950, 'weight': 0.75}],
                'steps': 32,
                'seed': 888,
            },
        }
        out_bytes, mime, w, h, meta = prepare_image_bytes_for_civitai(jbuf.getvalue(), row=row, embed_metadata=True)
        self.assertEqual((mime, w, h), ('image/png', 80, 80))
        self.assertEqual(meta['prompt'], '1girl, moonlit shrine')
        with Image.open(io.BytesIO(out_bytes)) as converted:
            self.assertEqual(converted.format, 'PNG')
            self.assertIn('"modelVersionId":3415950', converted.info.get('parameters', ''))

    async def test_civitai_mcp_session_parses_sse_event_stream_responses(self):
        async def sse_handler(method, url, *, headers=None, json_body=None, **kwargs):
            rid = json_body.get('id', 1)
            if json_body['method'] == 'initialize':
                sse = f'event: message\ndata: {json.dumps({"jsonrpc":"2.0","id":rid,"result":{"protocolVersion":"2025-03-26"}})}\n\n'
            else:
                payload = {'id': 555, 'title': 'SSE Post', 'publishedAt': '2026-12-31T00:00:00Z'}
                sse = f'event: message\ndata: {json.dumps({"jsonrpc":"2.0","id":rid,"result":{"content":[{"type":"text","text":json.dumps(payload)}]}})}\n\n'
            return _FakeHttpResponse(200, None, headers={'content-type': 'text/event-stream'}, body=sse.encode('utf-8'))

        async with CivitaiMcpSession('civ_tok_1234', client_factory=lambda: _MockClient(sse_handler)) as sess:
            post = await sess.get_post(555)
            self.assertEqual(post['id'], 555)
            self.assertEqual(post['title'], 'SSE Post')
