"""Comprehensive tests for Creative Workflows (Comic, Doujinshi, Short Drama),
native ConditioningSetArea regional prompting, PIL screentone/bubble page composer,
and CBZ / Webtoon booklet export.
"""
from __future__ import annotations

import io
import json
import os
import tempfile
import time
import unittest
import unittest.mock
import xml.etree.ElementTree as ET
import zipfile
from pathlib import Path

import httpx
from PIL import Image

if 'DRAWING_DATA' not in os.environ:
    os.environ['DRAWING_DATA'] = tempfile.mkdtemp(prefix='drawing-test-creative-')

from . import main
from .auth import Auth, digest
from .database import Database
from .gallery import Gallery
from .model_catalog import resolve_workflow_downloads
from .workflows import WorkflowError, WorkflowStore

REPO_ROOT = Path(__file__).resolve().parent.parent
WORKFLOWS_DIR = REPO_ROOT / 'workflows'


def _make_sample_png(width=640, height=960, color=(90, 140, 210)) -> bytes:
    im = Image.new('RGB', (width, height), color)
    # Add a gradient band from dark shadow (20) -> midtone (135) -> highlight (248)
    for y in range(height):
        val = int(20 + (228 * y) / max(1, height - 1))
        for x in range(min(width, 120)):
            im.putpixel((x, y), (val, max(0, val - 15), min(255, val + 15)))
    buf = io.BytesIO()
    im.save(buf, format='PNG')
    return buf.getvalue()


class CreativeWorkflowsAndRegionalTests(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.store = WorkflowStore(Path(self.tmp.name))
        self.sync_res = self.store.sync_bundled(WORKFLOWS_DIR)

    def test_six_new_creative_workflows_sync_and_build_with_extra_loras(self):
        self.assertEqual(self.sync_res['errors'], [])
        creative_ids = [
            'comic-illustrious-regional',
            'comic-manga-screentone',
            'comic-moss-multipanel-hd',
            'doujin-char-turnaround',
            'doujin-cover-cg',
            'drama-vertical-keyframe',
        ]
        for wf_id in creative_ids:
            self.assertIsNotNone(self.store.get(wf_id), f'Missing bundled workflow {wf_id}')
            built = self.store.build({
                'workflow_id': wf_id,
                'prompt': '1girl, silver hair, test creative workflow',
                'seed': 777,
                'loras': [{'name': 'char_linyue_v1.safetensors', 'strength': 0.85}],
            })
            self.assertEqual(built['workflow_id'], wf_id)
            self.assertTrue(built['output_nodes'], f'{wf_id} must expose SaveImage output node')
            lora_nodes = [
                n for n in built['prompt'].values()
                if n['class_type'] in ('LoraLoader', 'LoraLoaderModelOnly')
            ]
            self.assertGreaterEqual(len(lora_nodes), 1, f'{wf_id} must chain extra character LoRA')
            req_files = [m.get('comfy_name') or m.get('filename') for m in built['required_models']]
            self.assertIn('char_linyue_v1.safetensors', req_files)

            # Every bundled creative workflow must resolve 100% of its models in model_catalog (zero manual gaps)
            dl_info = resolve_workflow_downloads(self.store.get(wf_id), [])
            self.assertEqual(dl_info['manual'], [], f'{wf_id} should have zero uncataloged manual models')
            self.assertGreaterEqual(len(dl_info['downloadable']), 1)

    def test_comic_illustrious_regional_rescales_left_right_and_top_bottom_splits(self):
        lr = self.store.build({
            'workflow_id': 'comic-illustrious-regional',
            'prompt': 'global manga page',
            'region_left_prompt': '1girl, heroine left',
            'region_right_prompt': '1boy, rival right',
            'region_split': 'left_right',
            'width': 896,
            'height': 1344,
        })
        p_lr = lr['prompt']
        self.assertEqual(p_lr['3']['inputs']['text'], '1girl, heroine left')
        self.assertEqual(p_lr['5']['inputs']['text'], '1boy, rival right')
        self.assertEqual(p_lr['4']['inputs']['x'], 0)
        self.assertEqual(p_lr['4']['inputs']['width'], 448)
        self.assertEqual(p_lr['4']['inputs']['height'], 1344)
        self.assertEqual(p_lr['6']['inputs']['x'], 448)
        self.assertEqual(p_lr['6']['inputs']['width'], 448)
        self.assertEqual(p_lr['6']['inputs']['height'], 1344)

        # 1.25x LatentUpscaleBy Pass-2 KSampler ("13") must get cloned 1.25x scaled ConditioningSetArea boxes!
        self.assertNotEqual(p_lr['11']['inputs']['positive'], p_lr['13']['inputs']['positive'])
        self.assertEqual(p_lr['baked_area_4_s']['inputs']['x'], 0)
        self.assertEqual(p_lr['baked_area_4_s']['inputs']['width'], 560)
        self.assertEqual(p_lr['baked_area_4_s']['inputs']['height'], 1680)
        self.assertEqual(p_lr['baked_area_6_s']['inputs']['x'], 560)
        self.assertEqual(p_lr['baked_area_6_s']['inputs']['width'], 560)
        self.assertEqual(p_lr['baked_area_6_s']['inputs']['height'], 1680)

        tb = self.store.build({
            'workflow_id': 'comic-illustrious-regional',
            'region_split': 'top_bottom',
            'width': 896,
            'height': 1280,
        })
        p_tb = tb['prompt']
        self.assertEqual(p_tb['4']['inputs']['y'], 0)
        self.assertEqual(p_tb['4']['inputs']['width'], 896)
        self.assertEqual(p_tb['4']['inputs']['height'], 640)
        self.assertEqual(p_tb['6']['inputs']['y'], 640)
        self.assertEqual(p_tb['6']['inputs']['width'], 896)
        self.assertEqual(p_tb['6']['inputs']['height'], 640)
        self.assertEqual(p_tb['baked_area_4_s']['inputs']['width'], 1120)
        self.assertEqual(p_tb['baked_area_4_s']['inputs']['height'], 800)
        self.assertEqual(p_tb['baked_area_6_s']['inputs']['y'], 800)
        self.assertEqual(p_tb['baked_area_6_s']['inputs']['height'], 800)

        # Explicit dynamic regions on comic-illustrious-regional detach the baked 2-panel subtree cleanly
        override = self.store.build({
            'workflow_id': 'comic-illustrious-regional',
            'prompt': 'three-panel override',
            'width': 960,
            'height': 1280,
            'regions': [
                {'prompt': 'top panel', 'box': [0.0, 0.0, 1.0, 0.33]},
                {'prompt': 'mid panel', 'box': [0.0, 0.33, 1.0, 0.66]},
                {'prompt': 'bot panel', 'box': [0.0, 0.66, 1.0, 1.0]},
            ],
        })
        # KSampler "11" positive must NOT depend on baked nodes "4" or "6"
        def _upstream_ids(graph, start):
            seen, q = set(), [str(start)]
            while q:
                cur = q.pop(0)
                if cur in seen or cur not in graph:
                    continue
                seen.add(cur)
                for v in (graph[cur].get('inputs') or {}).values():
                    if isinstance(v, list) and len(v) == 2:
                        q.append(str(v[0]))
            return seen

        up_11 = _upstream_ids(override['prompt'], override['prompt']['11']['inputs']['positive'][0])
        self.assertNotIn('4', up_11)
        self.assertNotIn('6', up_11)

    def test_seedvr2_bundled_workflows_clamp_random_and_64bit_seeds_to_32bit(self):
        seedvr2_wfs = (
            'comic-manga-screentone',
            'comic-moss-multipanel-hd',
            'doujin-cover-cg',
            'drama-vertical-keyframe',
            'pack-anima-seedvr2',
            'pack-illustrious-seedvr2',
        )
        for wf_id in seedvr2_wfs:
            for raw_seed in (-1, None, '', 7812345678901234567):
                built = self.store.build({'workflow_id': wf_id, 'seed': raw_seed})
                svr_nodes = [
                    n for n in built['prompt'].values()
                    if n.get('class_type') == 'SeedVR2VideoUpscaler'
                ]
                self.assertTrue(svr_nodes, wf_id)
                for sn in svr_nodes:
                    s_val = sn['inputs']['seed']
                    self.assertGreaterEqual(s_val, 0)
                    self.assertLessEqual(s_val, 2 ** 32 - 1, f'{wf_id} SeedVR2 seed overflowed 32-bit max')
                if raw_seed in (-1, None, ''):
                    self.assertLessEqual(built['params']['seed'], 2 ** 32 - 1)

    def test_dynamic_regions_injection_across_builtin_and_api_workflows_and_validation(self):
        # Normalized [0..1] boxes + extra LoRA CLIP propagation on builtin SDXL
        built = self.store.build({
            'workflow_id': 'sdxl-txt2img',
            'model': 'wai_illustrious_sdxl_v17.safetensors',
            'loras': [{'name': 'hero_lora.safetensors', 'strength': 0.75}],
            'prompt': 'three-panel manga page, clean white gutters',
            'width': 960,
            'height': 1440,
            'regions': [
                {'label': 'Top', 'prompt': '1girl, rooftop wind', 'box': [0.0, 0.0, 1.0, 0.33], 'strength': 1.0},
                {'label': 'Mid', 'prompt': '1boy, dark coat', 'box': [0.0, 0.33, 1.0, 0.66], 'strength': 0.9},
                {'label': 'Bot', 'prompt': 'close-up clash sparks', 'x': 0, 'y': 960, 'width': 960, 'height': 480},
            ],
        })
        graph = built['prompt']
        areas = [n for n in graph.values() if n['class_type'] == 'ConditioningSetArea']
        combines = [n for n in graph.values() if n['class_type'] == 'ConditioningCombine']
        self.assertEqual(len(areas), 3)
        self.assertEqual(len(combines), 3)  # 2 inter-region combines + 1 global merge

        # Verify regional CLIPTextEncode nodes use the post-LoRA CLIP output, not raw checkpoint!
        lora_id = next(k for k, n in graph.items() if n['class_type'] == 'LoraLoader')
        for k, n in graph.items():
            if k.startswith('region_encode_'):
                self.assertEqual(n['inputs']['clip'], [lora_id, 1])

        # Boundary & error validation
        with self.assertRaises(WorkflowError):
            self.store.build({
                'workflow_id': 'anima-base',
                'regions': 'not-a-list',
            })
        with self.assertRaises(WorkflowError):
            self.store.build({
                'workflow_id': 'anima-base',
                'regions': [{'prompt': 'p', 'x': 0, 'y': 0, 'width': -100, 'height': 200}],
            })
        with self.assertRaises(WorkflowError):
            self.store.build({
                'workflow_id': 'anima-base',
                'regions': [{'prompt': 'p', 'box': [0.0, 0.0, 0.5, 0.5], 'strength': True}],
            })
        with self.assertRaises(WorkflowError):
            self.store.build({
                'workflow_id': 'anima-base',
                'regions': [{'prompt': 'p', 'box': [0.0, 0.0, 0.5, 0.5], 'strength': 15.0}],
            })
        with self.assertRaises(WorkflowError):
            self.store.build({
                'workflow_id': 'anima-base',
                'regions': [{'prompt': f'p{i}', 'box': [0, 0, 1, 1]} for i in range(13)],
            })

        # Video workflows cleanly ignore/strip stale regions
        h3_built = self.store.build({
            'workflow_id': 'h3-fl2va-keyframes-8step-int8',
            'keyframes': ['a.png'],
            'regions': [{'prompt': 'stale comic region', 'box': [0, 0, 0.5, 1]}],
        })
        self.assertNotIn('regions', h3_built['params'])
        self.assertFalse(any(n['class_type'] == 'ConditioningSetArea' for n in h3_built['prompt'].values()))

    def test_multi_clip_and_latent_upscale_regional_conditioning_alignment(self):
        # 1. Cross-architecture dual-CLIP graph (doujin-cover-cg: Krea2 CLIP "2" -> MOSS CLIP "11")
        dual = self.store.build({
            'workflow_id': 'doujin-cover-cg',
            'width': 896,
            'height': 1280,
            'regions': [
                {'label': 'Heroine', 'prompt': '1girl, silver hair', 'box': [0.0, 0.0, 0.5, 1.0]},
                {'label': 'Rival', 'prompt': '1boy, dark coat', 'box': [0.5, 0.0, 1.0, 1.0]},
            ],
        })
        d_graph = dual['prompt']
        enc_clips = {
            tuple(n['inputs']['clip'])
            for k, n in d_graph.items()
            if k.startswith('region_encode_')
        }
        # Both Krea2 CLIP ["2", 0] and MOSS CLIP ["11", 0] must receive their own regional CLIPTextEncode nodes!
        self.assertIn(('2', 0), enc_clips)
        self.assertIn(('11', 0), enc_clips)

        def _collect_upstream_clips(start_id):
            found = set()
            queue = [str(start_id)]
            seen = set()
            while queue:
                cid = queue.pop(0)
                if cid in seen or cid not in d_graph:
                    continue
                seen.add(cid)
                inp = d_graph[cid].get('inputs') or {}
                if isinstance(inp.get('clip'), list):
                    found.add(tuple(inp['clip']))
                for k in ('conditioning', 'conditioning_1', 'conditioning_2'):
                    if isinstance(inp.get(k), list):
                        queue.append(str(inp[k][0]))
            return found

        # Stage-1 KSampler ("7") must ONLY trace to Krea2 CLIP ("2", 0); Stage-2 KSampler ("16") ONLY to MOSS ("11", 0)
        self.assertEqual(_collect_upstream_clips(d_graph['7']['inputs']['positive'][0]), {('2', 0)})
        self.assertEqual(_collect_upstream_clips(d_graph['16']['inputs']['positive'][0]), {('11', 0)})

        # 2. Two-pass LatentUpscaleBy graph (doujin-char-turnaround: Pass 1 1344x896 -> 1.35x Pass 2)
        hires = self.store.build({
            'workflow_id': 'doujin-char-turnaround',
            'width': 1344,
            'height': 896,
            'regions': [
                {'label': 'LeftHalf', 'prompt': 'front and side turnaround', 'box': [0.0, 0.0, 0.5, 1.0]},
                {'label': 'RightHalf', 'prompt': 'expression insets', 'box': [0.5, 0.0, 1.0, 1.0]},
            ],
        })
        h_graph = hires['prompt']
        area_widths = sorted(
            n['inputs']['width']
            for k, n in h_graph.items()
            if k.startswith('region_area_')
        )
        # Pass 1 half-width = 672; Pass 2 (1.35x) half-width = snap8(672 * 1.35) = 904
        self.assertEqual(area_widths, [672, 672, 904, 904])


class CreativeStudioEndpointsTests(unittest.IsolatedAsyncioTestCase):
    async def asyncSetUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.root = Path(self.tmp.name)
        (self.root / 'uploads').mkdir(parents=True, exist_ok=True)
        self.db = Database(self.root / 'studio.sqlite3')
        self.db.save('settings', {'id': 'main', 'prune_local_after_archive': False})
        self.auth = Auth(self.db)
        self.token = 'creative-studio-session-token'
        self.auth.sessions[digest(self.token)] = time.time() + 3600
        self.cookies = {'drawing_session': self.token}

        self.workflows = WorkflowStore(self.root)
        self.workflows.sync_bundled(WORKFLOWS_DIR)
        self.gallery = Gallery(self.db, None, self.root, settings=lambda: self.db.get('settings', 'main') or {})

        self._saved = (main.db, main.auth, main.workflows, main.gallery, main.llm_runtime, main.DATA)
        main.db = self.db
        main.auth = self.auth
        main.workflows = self.workflows
        main.gallery = self.gallery
        main.llm_runtime = None
        main.DATA = self.root

    async def asyncTearDown(self):
        await self.gallery.close()
        main.db, main.auth, main.workflows, main.gallery, main.llm_runtime, main.DATA = self._saved
        self.tmp.cleanup()

    async def test_blueprints_and_storyboard_across_comic_doujinshi_and_short_drama(self):
        async with httpx.AsyncClient(transport=httpx.ASGITransport(app=main.app), base_url='https://studio.local') as client:
            # Unauthenticated access must return 401
            unauth = await client.get('/api/studio/blueprints')
            self.assertEqual(unauth.status_code, 401)

            bp_resp = await client.get('/api/studio/blueprints', cookies=self.cookies)
            self.assertEqual(bp_resp.status_code, 200)
            bp = bp_resp.json()
            self.assertEqual([p['id'] for p in bp['pipelines']], ['comic', 'doujinshi', 'short_drama'])
            self.assertEqual(len(bp['page_templates']), 6)
            self.assertEqual(len(bp['creative_workflows']), 6)

            cast = [
                {
                    'id': 'c1',
                    'name': '林月',
                    'gender_tag': '1girl',
                    'appearance': 'silver long hair, crimson eyes',
                    'outfit': 'black samurai coat',
                    'trigger_words': ['linyue_char'],
                    'lora_id': 'lora-linyue',
                    'lora_name': 'linyue.safetensors',
                    'lora_weight': 0.85,
                },
                {
                    'id': 'c2',
                    'name': '顾沉',
                    'gender_tag': '1boy',
                    'appearance': 'dark blue short hair, golden eyes',
                    'outfit': 'white trench coat',
                    'trigger_words': 'guchen_char',
                    'lora_id': 'lora-guchen',
                    'lora_weight': 0.75,
                },
            ]

            # 1. Doujinshi breakdown with booklet structure (CharSheet + B5 Cover + inner + climax CG)
            dj_resp = await client.post(
                '/api/studio/storyboard',
                cookies=self.cookies,
                json={
                    'pipeline': 'doujinshi',
                    'script': '林月：你终于来了。\n顾沉：小心身后的咒纹！\n林月与顾沉并肩拔剑迎敌。',
                    'characters': cast,
                    'shot_count': 3,
                    'include_booklet_structure': True,
                },
            )
            self.assertEqual(dj_resp.status_code, 200)
            dj = dj_resp.json()
            self.assertEqual(len(dj['shots']), 5)  # 2 header pages + 3 story pages
            self.assertEqual(dj['shots'][0]['role'], 'char_sheet')
            self.assertTrue(dj['shots'][0]['title'].startswith('设定页 · '))
            self.assertEqual(dj['shots'][0]['recommended_workflow_id'], 'doujin-char-turnaround')
            self.assertIn('linyue_char', dj['shots'][0]['prompt'])
            self.assertEqual(dj['shots'][1]['role'], 'cover')
            self.assertTrue(dj['shots'][1]['title'].startswith('P01 · '))
            self.assertEqual(dj['shots'][1]['recommended_workflow_id'], 'doujin-cover-cg')
            # Contiguous P01 -> P02 -> P03 -> P04 numbering (must never skip P02!)
            self.assertTrue(dj['shots'][2]['title'].startswith('P02 · 黑白本篇内页'), dj['shots'][2]['title'])
            self.assertTrue(dj['shots'][3]['title'].startswith('P03 · 黑白本篇内页'), dj['shots'][3]['title'])
            self.assertTrue(dj['shots'][4]['title'].startswith('P04 · 高潮全彩跨页 CG'), dj['shots'][4]['title'])
            self.assertEqual(dj['shots'][-1]['role'], 'spread_cg')

            # Doujinshi without booklet bookends starts directly at P01 -> P02 -> P03
            dj_no_booklet = (
                await client.post(
                    '/api/studio/storyboard',
                    cookies=self.cookies,
                    json={
                        'pipeline': 'doujinshi',
                        'script': '林月：你终于来了。\n顾沉：小心身后的咒纹！\n林月与顾沉并肩拔剑迎敌。',
                        'characters': cast,
                        'shot_count': 3,
                        'include_booklet_structure': False,
                    },
                )
            ).json()
            self.assertEqual(len(dj_no_booklet['shots']), 3)
            self.assertTrue(dj_no_booklet['shots'][0]['title'].startswith('P01 · 黑白本篇内页'))
            self.assertTrue(dj_no_booklet['shots'][1]['title'].startswith('P02 · 黑白本篇内页'))
            self.assertTrue(dj_no_booklet['shots'][2]['title'].startswith('P03 · 高潮全彩跨页 CG'))

            # 2. Short drama breakdown with 9:16 32-multiple framing, H3 17k+5 timing, and Audio dialogue cue
            sd_resp = await client.post(
                '/api/studio/storyboard',
                cookies=self.cookies,
                json={
                    'pipeline': 'short_drama',
                    'script': '林月：全城都在搜捕我们，跟我走！\n顾沉在雨夜天台转身跟上。',
                    'characters': cast,
                    'shot_count': 2,
                    'aspect': '9:16',
                },
            )
            self.assertEqual(sd_resp.status_code, 200)
            sd = sd_resp.json()
            self.assertEqual(len(sd['shots']), 2)
            s0 = sd['shots'][0]
            self.assertEqual((s0['width'], s0['height']), (768, 1344))
            self.assertEqual(s0['width'] % 32, 0)
            self.assertEqual(s0['height'] % 32, 0)
            self.assertEqual((s0['h3_frames'] - 5) % 17, 0)
            self.assertIn('Audio:', s0['video_prompt'])
            self.assertIn('全城都在搜捕我们', s0['video_prompt'])
            self.assertTrue(s0['last_frame_prompt'])
            self.assertEqual(s0['loras'][0]['id'], 'lora-linyue')

            # 3. Error & boundary checks (including shot_count=0, boolean shot_count, string "false" booklet flag, color doujinshi)
            bad_pipe = await client.post('/api/studio/storyboard', cookies=self.cookies, json={'pipeline': 'unknown'})
            self.assertEqual(bad_pipe.status_code, 400)
            bad_cnt = await client.post('/api/studio/storyboard', cookies=self.cookies, json={'pipeline': 'comic', 'shot_count': 50})
            self.assertEqual(bad_cnt.status_code, 400)
            zero_cnt = await client.post('/api/studio/storyboard', cookies=self.cookies, json={'pipeline': 'comic', 'shot_count': 0})
            self.assertEqual(zero_cnt.status_code, 400)
            bool_cnt = await client.post('/api/studio/storyboard', cookies=self.cookies, json={'pipeline': 'comic', 'shot_count': True})
            self.assertEqual(bool_cnt.status_code, 400)

            color_dj = (
                await client.post(
                    '/api/studio/storyboard',
                    cookies=self.cookies,
                    json={
                        'pipeline': 'doujinshi',
                        'style_preset': 'webtoon_color',
                        'script': '林月心想：一定能画完。\n顾沉：加油。\n两人完成全彩画集。',
                        'characters': cast,
                        'shot_count': 3,
                        'include_booklet_structure': 'false',
                    },
                )
            ).json()
            self.assertEqual(len(color_dj['shots']), 3)
            self.assertTrue(color_dj['shots'][0]['title'].startswith('P01 · 全彩本篇内页'))
            self.assertEqual(color_dj['shots'][0]['bubble_style'], 'thought')

    async def test_storyboard_llm_director_integration_and_graceful_fallback(self):
        class _FakeLlmRuntime:
            def __init__(self, content, status_code=200):
                self.handle = {'state': 'ready'}
                self._content = content
                self._status = status_code

            def get_config(self):
                return {'model_alias': 'qwen4-test'}

            async def proxy_http(self, method, path, *, payload=None, timeout=75.0):
                body = json.dumps({
                    'choices': [{'message': {'content': self._content}}],
                }).encode('utf-8')
                return self._status, {}, body

        main.llm_runtime = _FakeLlmRuntime(
            '<think>planning shots...</think>\n'
            '[{"shot_type": "ecu", "character_names": ["林月"], "speaker": "林月", '
            '"dialogue": "破！", "visual_summary": "林月刀锋极特写", "scene_en": "glowing blade edge in rain"}]'
        )
        async with httpx.AsyncClient(transport=httpx.ASGITransport(app=main.app), base_url='https://studio.local') as client:
            ok_llm = await client.post(
                '/api/studio/storyboard',
                cookies=self.cookies,
                json={
                    'pipeline': 'comic',
                    'script': '林月拔刀。',
                    'characters': [{'name': '林月', 'appearance': 'silver hair', 'trigger_words': ['linyue_tag']}],
                    'shot_count': 1,
                    'use_llm': True,
                },
            )
            self.assertEqual(ok_llm.status_code, 200)
            data = ok_llm.json()
            self.assertTrue(data['llm_used'])
            self.assertEqual(data['shots'][0]['shot_type'], 'ecu')
            self.assertIn('linyue_tag', data['shots'][0]['prompt'])
            self.assertIn('glowing blade edge in rain', data['shots'][0]['prompt'])

            # LLM output with bracketed prose prefix [Note: ...] and string duration_seconds="5s" must still succeed!
            main.llm_runtime = _FakeLlmRuntime(
                'Director notes [2 beats]:\n'
                '[{"shot_type": "cu", "character_names": ["林月"], "speaker": "林月", '
                '"dialogue": "走！", "visual_summary": "林月回眸", "scene_en": "neon rain", "duration_seconds": "5s"}]'
            )
            prefixed_llm = await client.post(
                '/api/studio/storyboard',
                cookies=self.cookies,
                json={'pipeline': 'short_drama', 'script': '林月：走！', 'shot_count': 1, 'use_llm': True},
            )
            self.assertEqual(prefixed_llm.status_code, 200)
            self.assertTrue(prefixed_llm.json()['llm_used'])
            self.assertEqual(prefixed_llm.json()['shots'][0]['h3_frames'], 124)

            # Non-numeric duration_seconds ("auto") falls back cleanly to default duration (8s -> 192 frames)
            main.llm_runtime = _FakeLlmRuntime(
                '[{"shot_type": "cu", "visual_summary": "终幕", "duration_seconds": "auto"}]'
            )
            auto_dur_llm = await client.post(
                '/api/studio/storyboard',
                cookies=self.cookies,
                json={'pipeline': 'short_drama', 'script': '终幕。', 'shot_count': 1, 'use_llm': True},
            )
            self.assertEqual(auto_dur_llm.status_code, 200)
            self.assertEqual(auto_dur_llm.json()['shots'][0]['h3_frames'], 192)

            # Broken LLM output must fall back deterministically instead of 500
            main.llm_runtime = _FakeLlmRuntime('NOT VALID JSON AT ALL', status_code=200)
            fb = await client.post(
                '/api/studio/storyboard',
                cookies=self.cookies,
                json={'pipeline': 'comic', 'script': '林月：快走！', 'shot_count': 2, 'use_llm': True},
            )
            self.assertEqual(fb.status_code, 200)
            self.assertFalse(fb.json()['llm_used'])
            self.assertEqual(len(fb.json()['shots']), 2)

    async def test_compose_page_screentone_speech_bubbles_cbz_and_webtoon_strip(self):
        img1 = await self.gallery.archive('t1', _make_sample_png(640, 960, (190, 80, 90)), 'p1.png', {'prompt': 'panel 1'}, project='同人新刊')
        img2 = await self.gallery.archive('t2', _make_sample_png(640, 960, (70, 140, 210)), 'p2.png', {'prompt': 'panel 2'}, project='同人新刊')
        img3 = await self.gallery.archive('t3', _make_sample_png(960, 640, (120, 180, 120)), 'p3.png', {'prompt': 'panel 3'}, project='同人新刊')

        async with httpx.AsyncClient(transport=httpx.ASGITransport(app=main.app), base_url='https://studio.local') as client:
            # 1. Compose B5 screentone manga page with all 4 bubble types
            comp_resp = await client.post(
                '/api/studio/compose-page',
                cookies=self.cookies,
                json={
                    'template_id': 'manga-action-3',
                    'reading_order': 'rtl',
                    'tone_mode': 'screentone',
                    'gutter': 24,
                    'margin': 36,
                    'border_width': 4,
                    'page_footer': '— 01 —',
                    'panel_images': [img1['id'], img2['id'], img3['id']],
                    'bubbles': [
                        {'panel_index': 0, 'text': '这一剑，斩断宿命！', 'style': 'shout'},
                        {'panel_index': 1, 'text': '竟然挡住了……', 'style': 'thought'},
                        {'panel_index': 2, 'text': '北境历302年·冬', 'style': 'narration'},
                    ],
                    'project': '同人新刊',
                },
            )
            self.assertEqual(comp_resp.status_code, 200, comp_resp.text)
            composed_item = comp_resp.json()['item']
            self.assertEqual((composed_item['width'], composed_item['height']), (1200, 1700))
            self.assertEqual(composed_item['project'], '同人新刊')
            self.assertIn('screentone', composed_item['tags'])
            self.assertEqual(composed_item['params'].get('template_id'), 'manga-action-3')
            self.assertEqual(composed_item['params'].get('tone_mode'), 'screentone')
            self.assertEqual(composed_item['params'].get('reading_order'), 'rtl')

            # Regional params must also survive gallery_summary slimming for Draw re-application
            reg_saved = await self.gallery.archive(
                't-reg',
                _make_sample_png(320, 480),
                'reg.png',
                {
                    'workflow_id': 'comic-illustrious-regional',
                    'prompt': 'dual panel',
                    'region_left_prompt': 'heroine left',
                    'region_right_prompt': 'rival right',
                    'region_split': 'top_bottom',
                    'regions': [{'prompt': 'heroine left', 'x': 0, 'y': 0, 'width': 320, 'height': 240, 'strength': 1.0}],
                },
            )
            self.assertEqual(reg_saved['params'].get('region_left_prompt'), 'heroine left')
            self.assertEqual(reg_saved['params'].get('region_split'), 'top_bottom')
            self.assertEqual(len(reg_saved['params'].get('regions') or []), 1)

            # Malformed / non-dict JSON bodies must return HTTP 400 cleanly across studio & runtime endpoints
            for ep in (
                '/api/studio/storyboard',
                '/api/studio/compose-page',
                '/api/studio/export-booklet',
                '/api/runtime/start',
                '/api/llm/runtime/start',
                '/api/llm/config',
            ):
                bad_json = await client.post(ep, cookies=self.cookies, content=b'["not-a-dict"]', headers={'content-type': 'application/json'})
                self.assertIn(bad_json.status_code, (400, 405), ep)
            bad_patch = await client.patch('/api/llm/config', cookies=self.cookies, content=b'["not-a-dict"]', headers={'content-type': 'application/json'})
            self.assertEqual(bad_patch.status_code, 400)

            # Null optional numeric fields use defaults; corrupt image files return HTTP 400 instead of 500
            null_opts = await client.post(
                '/api/studio/compose-page',
                cookies=self.cookies,
                json={
                    'template_id': 'manga-action-3',
                    'panel_images': [img1['id']],
                    'margin': None,
                    'gutter': None,
                    'border_width': None,
                },
            )
            self.assertEqual(null_opts.status_code, 200)

            corrupt_upload = self.root / 'uploads' / 'corrupt.png'
            corrupt_upload.write_bytes(b'not-a-valid-png-file')
            corrupt_comp = await client.post(
                '/api/studio/compose-page',
                cookies=self.cookies,
                json={'template_id': 'manga-action-3', 'panel_images': ['corrupt.png']},
            )
            self.assertEqual(corrupt_comp.status_code, 400)
            corrupt_strip = await client.post(
                '/api/studio/export-booklet',
                cookies=self.cookies,
                json={'format': 'webtoon_strip', 'item_ids': ['corrupt.png']},
            )
            self.assertEqual(corrupt_strip.status_code, 400)

            composed_row = self.db.get('gallery', composed_item['id'])
            with Image.open(composed_row['local_path']) as rendered:
                self.assertEqual(rendered.size, (1200, 1700))
                # Screentone output on white paper must stay strictly grayscale (R == G == B)
                sample_pixels = [rendered.getpixel((x, y)) for x in range(80, 1100, 95) for y in range(80, 1600, 125)]
                for r, g, b in sample_pixels:
                    self.assertEqual((r, g), (g, b))
                # Must contain both pure black ink/dots and pure white highlights
                lums = {r for r, _, _ in sample_pixels}
                self.assertIn(0, lums)
                self.assertIn(255, lums)

            # 2. Path traversal & validation edge cases in compose-page and export-booklet
            trav = await client.post(
                '/api/studio/compose-page',
                cookies=self.cookies,
                json={'template_id': 'manga-action-3', 'panel_images': ['../../etc/passwd']},
            )
            self.assertEqual(trav.status_code, 404)

            bad_tone = await client.post(
                '/api/studio/compose-page',
                cookies=self.cookies,
                json={'template_id': 'manga-action-3', 'panel_images': [img1['id']], 'tone_mode': 'invalid_mode'},
            )
            self.assertEqual(bad_tone.status_code, 400)

            bad_margin = await client.post(
                '/api/studio/compose-page',
                cookies=self.cookies,
                json={'template_id': 'manga-action-3', 'panel_images': [img1['id']], 'margin': 'not-an-int'},
            )
            self.assertEqual(bad_margin.status_code, 400)

            bad_custom_box = await client.post(
                '/api/studio/compose-page',
                cookies=self.cookies,
                json={'panels': [{'box': [0.5, 0.5, 0.2, 0.9]}], 'panel_images': [img1['id']]},
            )
            self.assertEqual(bad_custom_box.status_code, 400)

            empty_booklet = await client.post(
                '/api/studio/export-booklet',
                cookies=self.cookies,
                json={'format': 'cbz', 'item_ids': []},
            )
            self.assertEqual(empty_booklet.status_code, 400)

            # 3. Export CBZ booklet with ComicInfo.xml
            cbz_resp = await client.post(
                '/api/studio/export-booklet',
                cookies=self.cookies,
                json={
                    'format': 'cbz',
                    'item_ids': [composed_item['id'], img1['id']],
                    'title': '星屑残响 & <夏刊>',
                    'author': 'Studio Circle',
                    'reading_direction': 'rtl',
                },
            )
            self.assertEqual(cbz_resp.status_code, 200)
            self.assertEqual(cbz_resp.headers['content-type'], 'application/vnd.comicbook+zip')
            with zipfile.ZipFile(io.BytesIO(cbz_resp.content), 'r') as zf:
                names = zf.namelist()
                self.assertIn('ComicInfo.xml', names)
                self.assertIn('001.png', names)
                self.assertIn('002.png', names)
                xml_root = ET.fromstring(zf.read('ComicInfo.xml').decode('utf-8'))
                self.assertEqual(xml_root.findtext('Title'), '星屑残响 & <夏刊>')
                self.assertEqual(xml_root.findtext('Writer'), 'Studio Circle')
                self.assertEqual(xml_root.findtext('PageCount'), '2')
                self.assertEqual(xml_root.findtext('Manga'), 'YesAndRightToLeft')

            # 4. Export Webtoon vertical long strip
            strip_resp = await client.post(
                '/api/studio/export-booklet',
                cookies=self.cookies,
                json={
                    'format': 'webtoon_strip',
                    'item_ids': [img1['id'], img2['id']],
                    'title': '条漫第1话',
                    'target_width': 800,
                    'gap': 20,
                    'tone_mode': 'manga_ink',
                    'project': '同人新刊',
                },
            )
            self.assertEqual(strip_resp.status_code, 200)
            strip_item = strip_resp.json()['item']
            self.assertEqual(strip_item['width'], 800)
            # Each 640x960 scaled to width 800 becomes 800x1200; two panels + 20px gap = 2420px
            self.assertEqual(strip_item['height'], 2420)

            # 5. Stage-upload endpoint stages gallery images directly on server (including Drive-pruned recovery)
            stage_resp = await client.post(
                '/api/studio/stage-upload',
                cookies=self.cookies,
                json={'gallery_id': img1['id']},
            )
            self.assertEqual(stage_resp.status_code, 200)
            staged = stage_resp.json()
            self.assertTrue(staged['ok'])
            staged_file = Path(self.tmp.name) / 'uploads' / staged['path']
            self.assertTrue(staged_file.is_file())

            # Video items and missing items are rejected cleanly by stage-upload
            vid_saved = self.db.save(
                'gallery',
                {
                    'id': 'vid-test-1',
                    'filename': 'clip.mp4',
                    'media_type': 'video',
                    'local_path': str(staged_file),
                },
            )
            vid_stage = await client.post(
                '/api/studio/stage-upload',
                cookies=self.cookies,
                json={'gallery_id': vid_saved['id']},
            )
            self.assertEqual(vid_stage.status_code, 400)

            missing_stage = await client.post(
                '/api/studio/stage-upload',
                cookies=self.cookies,
                json={'gallery_id': 'non-existent-id'},
            )
            self.assertEqual(missing_stage.status_code, 404)

    def test_dockerfiles_install_cjk_font_and_colab_runtime_protects_sibling_endpoint(self):
        for df_name in ('Dockerfile', 'Dockerfile.release'):
            content = (REPO_ROOT / df_name).read_text(encoding='utf-8')
            self.assertIn('fonts-wqy-microhei', content, f'{df_name} must install CJK font for speech bubbles')

        # Verify Runtime.start() never hijacks a sibling LlmRuntime protected endpoint during reconciliation
        import asyncio
        from .runtime import Runtime, TunnelRequestError, private_json

        with tempfile.TemporaryDirectory() as rt_dir:
            rt_root = Path(rt_dir)
            cred_file = rt_root / 'colab.json'
            private_json(cred_file, {'access_token': 'tok', 'expires_at': time.time() + 3600})
            with unittest.mock.patch.dict(os.environ, {'DRAWING_DATA': rt_dir, 'DRAWING_COLAB_CREDENTIALS': str(cred_file)}):
                rt = Runtime(
                    lambda: {'mode': 'temporary', 'active_colab_account': 'default'},
                    protected_endpoints=lambda: ['llm-sibling-ep'],
                )
                calls = []

                async def fake_tun(method, path, params=None, headers=None):
                    calls.append((method, path))
                    if path == '/tun/m/ccu-info':
                        return {'currentBalance': 50.0, 'consumptionRateHourly': 2.0, 'assignmentsCount': 0, 'eligibleGpus': ['L4']}
                    if path == '/tun/m/assignments':
                        # First call is baseline (empty); second call during capacity error sees sibling LLM's new endpoint!
                        assign_gets = sum(1 for m, p in calls if p == '/tun/m/assignments')
                        if assign_gets == 1:
                            return []
                        return [{'endpoint': 'llm-sibling-ep', 'runtimeProxyInfo': {'url': 'https://llm.proxy', 'token': 'ptok'}}]
                    if path == '/tun/m/assign':
                        raise TunnelRequestError('L4 busy', kind='capacity')
                    return {}

                rt._tun = fake_tun

                async def run_test():
                    # Normalized empty/whitespace account_id must still call 4-arg _tun without unexpected account_id kwarg
                    g_info = await rt.gpus(account_id='  default  ')
                    self.assertEqual(g_info['account_id'], 'default')
                    g_empty = await rt.gpus(account_id='')
                    self.assertEqual(g_empty['account_id'], 'default')
                    with self.assertRaises(TunnelRequestError):
                        await rt.start(gpu='L4', auto_retry=False)
                    self.assertIsNone(rt.handle.get('endpoint'), 'Runtime must NEVER hijack protected sibling LLM endpoint!')

                asyncio.run(run_test())

    async def test_unconfigured_runtime_gpus_returns_200_and_shared_colab_base_health_parity(self):
        from .llm_runtime import LlmRuntime
        from .runtime import AdapterError, Runtime, parse_nvidia_smi_memory, private_json

        # 1. parse_nvidia_smi_memory edge cases
        self.assertEqual(parse_nvidia_smi_memory(None), {})
        self.assertEqual(parse_nvidia_smi_memory(''), {})
        self.assertEqual(parse_nvidia_smi_memory('nvidia-smi unavailable'), {})
        self.assertEqual(
            parse_nvidia_smi_memory('18432, 24576\n0, 24576'),
            {'memory_used': 18432 * 1024**2, 'memory_total': 24576 * 1024**2},
        )

        # 2. Unconfigured /api/runtime/gpus and /api/llm/runtime/gpus return 200 (configured=False) instead of 503
        missing_cred = self.root / 'unconfigured_colab.json'
        saved_rt, saved_llm = main.runtime, main.llm_runtime
        try:
            with unittest.mock.patch.dict(
                os.environ,
                {'DRAWING_DATA': str(self.root), 'DRAWING_COLAB_CREDENTIALS': str(missing_cred)},
            ):
                rt = Runtime(lambda: self.db.get('settings', 'main') or {})
                llm_rt = LlmRuntime(lambda: self.db.get('settings', 'main') or {}, data_dir=self.root)
                main.runtime, main.llm_runtime = rt, llm_rt

                async with httpx.AsyncClient(
                    transport=httpx.ASGITransport(app=main.app),
                    base_url='https://studio.local',
                    cookies=self.cookies,
                ) as client:
                    r1 = await client.get('/api/runtime/gpus?account_id=default')
                    self.assertEqual(r1.status_code, 200)
                    self.assertEqual(r1.json()['configured'], False)
                    self.assertEqual(r1.json()['gpus'], [])
                    self.assertEqual(r1.json()['account_id'], 'default')

                    r2 = await client.get('/api/llm/runtime/gpus?account_id=default')
                    self.assertEqual(r2.status_code, 200)
                    self.assertEqual(r2.json()['configured'], False)
                    self.assertEqual(r2.json()['gpus'], [])

                    bad_acc = await client.get('/api/runtime/gpus?account_id=../evil')
                    self.assertEqual(bad_acc.status_code, 400)

                    # Once credential exists, endpoint queries runtime.gpus and marks configured=True
                    private_json(missing_cred, {'access_token': 'tok', 'expires_at': time.time() + 3600})

                    async def fake_tun(method, path, params=None, headers=None):
                        return {
                            'currentBalance': 88.5,
                            'consumptionRateHourly': 2.73,
                            'assignmentsCount': 0,
                            'eligibleGpus': ['L4', 'G4'],
                        }

                    rt._tun = fake_tun
                    llm_rt._tun = fake_tun
                    r3 = await client.get('/api/runtime/gpus?account_id=default')
                    self.assertEqual(r3.status_code, 200)
                    self.assertEqual(r3.json()['configured'], True)
                    self.assertEqual([g['id'] for g in r3.json()['gpus']], ['L4', 'G4'])

                    r4 = await client.get('/api/llm/runtime/gpus?account_id=default')
                    self.assertEqual(r4.status_code, 200)
                    self.assertEqual(r4.json()['configured'], True)
                    self.assertEqual(r4.json()['balance'], 88.5)

                # 3. Verify LlmRuntime shared _poll_runtime_status 2-strike backoff & error->ready recovery
                llm_rt.handle = {
                    'state': 'ready',
                    'endpoint': 'llm-ep-1',
                    'gpu': 'L4',
                    'model_alias': 'qwen4-test',
                    'engine': 'ninfer',
                }

                async def fake_assignments():
                    return [{
                        'endpoint': 'llm-ep-1',
                        'runtimeProxyInfo': {'url': 'https://llm.proxy', 'token': 'tok', 'tokenExpiresInSeconds': 3600},
                    }]

                probe_seq = iter([
                    AdapterError('transient timeout 1'),
                    AdapterError('transient timeout 2'),
                    {'stdout': 'LLM_HEALTH:{"ok": true, "models": ["qwen4-test"], "memory": "19200, 24576"}\n', 'executionError': None},
                ])

                async def fake_execute(*args, **kwargs):
                    item = next(probe_seq)
                    if isinstance(item, Exception):
                        raise item
                    return item

                llm_rt._assignments = fake_assignments
                llm_rt.execute = fake_execute

                llm_rt._status_checked = 0.0
                llm_rt._health_checked = 0.0
                st1 = await llm_rt.status()
                self.assertEqual(st1['state'], 'ready')
                self.assertEqual(llm_rt._health_failures, 1)

                llm_rt._status_checked = 0.0
                llm_rt._health_checked = 0.0
                st2 = await llm_rt.status()
                self.assertEqual(st2['state'], 'disconnected')
                self.assertEqual(st2['error'], 'LLM Jupyter 控制通道不可达')

                llm_rt._status_checked = 0.0
                llm_rt._health_checked = 0.0
                st3 = await llm_rt.status()
                self.assertEqual(st3['state'], 'ready')
                self.assertEqual(st3['loaded_models'], ['qwen4-test'])
                self.assertEqual(st3['memory_used'], 19200 * 1024**2)
        finally:
            main.runtime, main.llm_runtime = saved_rt, saved_llm

    async def test_studio_characters_crud_batch_migration_and_enriched_versions(self):
        ref_img = await self.gallery.archive(
            't-char-ref',
            _make_sample_png(320, 480, (120, 90, 200)),
            'linyue_ref.png',
            {'prompt': '1girl, silver hair'},
            project='星屑企划',
        )
        async with httpx.AsyncClient(
            transport=httpx.ASGITransport(app=main.app),
            base_url='https://studio.local',
            cookies=self.cookies,
        ) as client:
            # 1. Initially empty
            init_chars = await client.get('/api/studio/characters')
            self.assertEqual(init_chars.status_code, 200)
            self.assertEqual(init_chars.json(), [])

            # Validation errors: empty name, >60 char name, non-dict body, bad tags
            for bad_payload in (
                {'name': '   '},
                {'name': '林' * 61},
                {'name': '合法名', 'tags': {'bad': 1}},
            ):
                bad_res = await client.post('/api/studio/characters', json=bad_payload)
                self.assertEqual(bad_res.status_code, 400)
            bad_arr = await client.post(
                '/api/studio/characters',
                content=b'["not-dict"]',
                headers={'content-type': 'application/json'},
            )
            self.assertEqual(bad_arr.status_code, 400)

            # 2. Single character create with normalization + camelCase refImageId + optional LoRA metadata
            c1_resp = await client.post('/api/studio/characters', json={
                'name': '  林月  ',
                'appearance': 'A' * 550,
                'outfit': 'O' * 530,
                'refImageId': ref_img['id'],
                'notes': 'N' * 450,
                'tags': [f'tag-{i}' for i in range(16)],
                'gender_tag': '1girl',
                'lora_id': 'lora-linyue',
                'lora_name': 'linyue_v2.safetensors',
                'lora_weight': 0.85,
                'trigger_words': ['linyue_char', 'silver_blade'],
            })
            self.assertEqual(c1_resp.status_code, 201, c1_resp.text)
            c1 = c1_resp.json()
            self.assertEqual(c1['name'], '林月')
            self.assertEqual(len(c1['appearance']), 500)
            self.assertEqual(len(c1['outfit']), 500)
            self.assertEqual(c1['ref_image_id'], ref_img['id'])
            self.assertEqual(len(c1['notes']), 400)
            self.assertEqual(len(c1['tags']), 12)
            self.assertEqual(c1['lora_id'], 'lora-linyue')
            self.assertEqual(c1['trigger_words'], ['linyue_char', 'silver_blade'])
            self.assertTrue(c1['created_at'])
            self.assertTrue(c1['updated_at'])

            # 3. Batch localStorage migration import with client-provided IDs & upsert-by-id
            batch_resp = await client.post('/api/studio/characters', json={
                'items': [
                    {
                        'id': 'local-char-guchen',
                        'name': '顾沉',
                        'appearance': 'dark blue short hair, golden eyes',
                        'outfit': 'white trench coat',
                        'reference': ref_img['id'],
                        'tags': '男主, 剑客, 男主',
                        'notes': '第二主角',
                    },
                    {
                        'id': c1['id'],
                        'name': '林月（精修）',
                        'outfit': 'crimson battle kimono',
                    },
                ],
            })
            self.assertEqual(batch_resp.status_code, 201, batch_resp.text)
            b_data = batch_resp.json()
            self.assertTrue(b_data['ok'])
            self.assertEqual(b_data['count'], 2)

            listed = (await client.get('/api/studio/characters')).json()
            self.assertEqual(len(listed), 2)
            by_id = {x['id']: x for x in listed}
            self.assertEqual(by_id['local-char-guchen']['ref_image_id'], ref_img['id'])
            self.assertEqual(by_id['local-char-guchen']['tags'], ['男主', '剑客'])
            # Upsert preserved c1's appearance while updating name & outfit
            self.assertEqual(by_id[c1['id']]['name'], '林月（精修）')
            self.assertEqual(by_id[c1['id']]['outfit'], 'crimson battle kimono')
            self.assertEqual(len(by_id[c1['id']]['appearance']), 500)
            # Sorted newest first
            self.assertGreaterEqual(listed[0]['updated_at'], listed[1]['updated_at'])

            # 4. PATCH partial update & 404 on missing ID
            missing_patch = await client.patch('/api/studio/characters/non-existent-char', json={'notes': 'x'})
            self.assertEqual(missing_patch.status_code, 404)

            patched = await client.patch('/api/studio/characters/local-char-guchen', json={
                'notes': '更新后备注',
                'tags': ['白大衣', '冷静'],
            })
            self.assertEqual(patched.status_code, 200)
            self.assertEqual(patched.json()['notes'], '更新后备注')
            self.assertEqual(patched.json()['name'], '顾沉')
            self.assertEqual(patched.json()['tags'], ['白大衣', '冷静'])

            # 5. DELETE character
            del_res = await client.delete('/api/studio/characters/local-char-guchen')
            self.assertEqual(del_res.status_code, 200)
            self.assertEqual(del_res.json(), {'ok': True})
            after_del = (await client.get('/api/studio/characters')).json()
            self.assertEqual([x['id'] for x in after_del], [c1['id']])

            # 6. Enriched /api/studio/versions with note + summary counts + legacy row fallback
            ver_resp = await client.post('/api/studio/versions', json={
                'project': '星屑企划',
                'chapter': '第1话',
                'pipelineId': 'doujinshi',
                'note': '初版分镜与对白归档 ' + ('备' * 200),
                'script': '林月拔刀迎敌。',
                'characters': [
                    {'name': '林月', 'appearance': 'silver hair'},
                    {'name': '', 'appearance': 'dark cloak figure'},
                    {'name': '   ', 'appearance': ''},
                ],
                'shots': [{'id': 's1'}, {'id': 's2'}, {'id': 's3'}],
                'panelSlots': [
                    {'imageId': ref_img['id'], 'text': ''},
                    {'imageId': '', 'text': '破！'},
                    {'imageId': '', 'text': '   '},
                ],
            })
            self.assertEqual(ver_resp.status_code, 201, ver_resp.text)
            saved_ver = ver_resp.json()
            self.assertLessEqual(len(saved_ver['note']), 160)
            self.assertEqual(saved_ver['character_count'], 2)
            self.assertEqual(saved_ver['shot_count'], 3)
            self.assertEqual(saved_ver['filled_panel_count'], 2)

            # Seed an older legacy studio_versions record without precomputed counts/note
            legacy_row = self.db.save('studio_versions', {
                'project': '旧版漫画项目',
                'chapter': '旧章',
                'pipeline': 'comic',
                'draft': {
                    'project': '旧版漫画项目',
                    'pipelineId': 'comic',
                    'script': '旧稿',
                    'characters': [{'name': '旧主角', 'appearance': ''}],
                    'shots': [{'id': 'old-1'}],
                    'panelSlots': [{'imageId': 'img-old-1'}, {'imageId': '', 'text': ''}],
                },
            })

            ver_list = (await client.get('/api/studio/versions')).json()
            ver_map = {v['id']: v for v in ver_list}
            self.assertEqual(ver_map[saved_ver['id']]['character_count'], 2)
            self.assertEqual(ver_map[saved_ver['id']]['shot_count'], 3)
            self.assertEqual(ver_map[saved_ver['id']]['filled_panel_count'], 2)
            self.assertTrue(ver_map[saved_ver['id']]['note'].startswith('初版分镜与对白归档'))

            self.assertEqual(ver_map[legacy_row['id']]['note'], '')
            self.assertEqual(ver_map[legacy_row['id']]['character_count'], 1)
            self.assertEqual(ver_map[legacy_row['id']]['shot_count'], 1)
            self.assertEqual(ver_map[legacy_row['id']]['filled_panel_count'], 1)


if __name__ == '__main__':
    unittest.main()
