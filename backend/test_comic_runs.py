"""End-to-end comic runs using an isolated database, real compositor and fake GPU."""
import asyncio
import io
import json
import os
from pathlib import Path
import tempfile
import time
import unittest
import zipfile
from unittest.mock import patch

import httpx
from PIL import Image

if 'DRAWING_DATA' not in os.environ:
    os.environ['DRAWING_DATA'] = tempfile.mkdtemp(prefix='drawing-comic-tests-')

from . import main
from .auth import Auth, digest
from .database import Database
from .gallery import Gallery
from .routers.comic_routes import runs
from .studio_engine.comic_plan import consistency_notes, panel_task, plan_comic
from .test_gallery_projects import FakeDrive
from .workflows import WorkflowStore

BASE = '/api/studio/comics'
SCRIPT = """旁白：海边站台。「十年前。」
音效：电话响起。「铃铃……」
爸爸（电话里，镜头对着枕木）：末班车到了。
阿澄（望向窗外）：爸？
爸爸（声音从电话里传来）：抬头。
阿澄的眼睛里映出车窗。
爸爸（微笑）：没迟到吧？"""
CAST = [{'name': '阿澄', 'appearance': 'short black hair', 'outfit': 'yellow coat'},
        {'name': '爸爸', 'outfit': 'blue uniform', 'lora_id': 'driver', 'lora_weight': .65}]


class ComicPlanTests(unittest.TestCase):
    def test_target_pages_preserve_breaks_and_dialogue(self):
        job = plan_comic({'script': '阿澄：到了。\n---\n爸爸：走吧。', 'target_pages': 5,
                          'pages_per_chapter': 3, 'characters': CAST})
        self.assertEqual([c['count'] for c in job['chapters']], [3, 2])
        panels = [p for page in job['pages'] for p in page['panels']]
        self.assertEqual(len(panels), 15)
        self.assertEqual([p['dialogue'] for p in panels if p['dialogue']], ['到了。', '走吧。'])
        self.assertTrue(all('爸爸' in p['characters'] for p in job['pages'][-1]['panels']))
        self.assertEqual(len(plan_comic({'script': '一列火车飞过云海。', 'target_pages': 3})['pages']), 3)
        with self.assertRaisesRegex(ValueError, '至少需要 2 页'):
            plan_comic({'script': SCRIPT, 'target_pages': 1})

    def test_layout_anchors_narration_silent_panels_and_direction(self):
        job = plan_comic({'script': SCRIPT, 'characters': CAST})
        self.assertEqual([p['layout'] for p in job['pages']], ['manga-rtl-4', 'manga-action-3'])
        first, second = job['pages']
        self.assertGreater(first['panels'][0]['box'][0], first['panels'][1]['box'][0])
        self.assertEqual(first['panels'][0]['bubble_style'], 'narration')
        self.assertEqual(second['panels'][1]['dialogue'], '')
        self.assertEqual(first['panels'][2]['characters'], [])
        self.assertEqual(panel_task(job, 0, 2)['loras'], [])
        self.assertNotIn('1girl', panel_task(job, 0, 0)['prompt'])
        self.assertIn('yellow coat', panel_task(job, 0, 3)['prompt'])
        self.assertEqual(panel_task(job, 1, 2)['loras'][0]['strength'], .65)
        self.assertEqual(consistency_notes(job), [])
        left = plan_comic({'script': SCRIPT, 'reading_order': 'ltr'})
        self.assertEqual(left['pages'][0]['panels'][0]['box'][0], 0)
        self.assertEqual(len(consistency_notes(left)), 2)

    def test_long_script_and_explicit_breaks(self):
        speech = '我要等到最后一班车。' * 11
        job = plan_comic({'script': '第1章 黄昏\n阿澄：' + speech + '\n---\n老钟。\n第2章 晨光\n天亮。风吹。'})
        self.assertEqual(len(job['chapters']), 2)
        self.assertEqual(job['pages'][-1]['number'], 1)
        self.assertEqual(len(job['pages'][-1]['panels']), 2)
        self.assertEqual(''.join(p['dialogue'] for page in job['pages'] for p in page['panels']), speech)
        long_job = plan_comic({'script': '\n'.join(f'镜头 {i}。' for i in range(420)), 'pages_per_chapter': 25})
        self.assertEqual([c['count'] for c in long_job['chapters']], [25,25,25,25,5])
        self.assertEqual(len(long_job['pages']), 105)

    def test_validate_inputs(self):
        for invalid in ({'script': ''}, {'panels_per_page': -1}, {'panels_per_page': 6},
                        {'reading_order': 'down'}, {'script': '第1话'},
                        {'project': '../'}, {'style_preset': 'moss_multipanel'},
                        {'characters': [{'name': '同名'}, {'name': '同名'}]}):
            with self.assertRaises(ValueError):
                plan_comic({'script': SCRIPT, **invalid})


class Queue:
    def __init__(self):
        self.calls = []
        self.fail_at = None
        self.hold = False
        self.enqueued = asyncio.Event()

    async def submit(self, params, *, task_id):
        self.calls.append((task_id, params))
        task = main.db.save('tasks', {'id': task_id, 'status': 'queued', 'params': params})
        self.enqueued.set()
        if self.hold:
            return task
        if len(self.calls) == self.fail_at:
            return main.db.save('tasks', {'id': task_id, 'status': 'failed', 'error': 'GPU interrupted'})
        return await self.finish(task_id)

    async def finish(self, task_id):
        params = main.db.get('tasks', task_id)['params']
        b = io.BytesIO()
        Image.new('RGB', (260, 180), (20, 40, 25 * len(self.calls) % 255)).save(b, 'PNG')
        image = await main.gallery.archive(task_id, b.getvalue(), 'frame.png', params, project=params['project'])
        return main.db.save('tasks', {'id': task_id, 'status': 'completed', 'results': [{'id': image['id']}]})


class ComicRunTests(unittest.IsolatedAsyncioTestCase):
    async def asyncSetUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        root = Path(tmp.name)
        db = Database(root / 'studio.sqlite3')
        auth = Auth(db)
        token = 'local-comic-test'
        auth.sessions[digest(token)] = time.time() + 3600
        self.queue = Queue()
        self.db = db
        self.gallery = Gallery(db, FakeDrive(), root, settings=lambda: {'prune_local_after_archive': False})
        patcher = patch.multiple(main, db=db, tasks=self.queue, gallery=self.gallery, auth=auth, llm_runtime=None)
        patcher.start()
        self.addCleanup(patcher.stop)
        interval = patch.object(runs, 'poll_interval', .01)
        interval.start()
        self.addCleanup(interval.stop)
        self.client = httpx.AsyncClient(transport=httpx.ASGITransport(app=main.app),
                                        base_url='https://studio.local', cookies={'drawing_session': token})

    async def asyncTearDown(self):
        await runs.close()
        await self.client.aclose()
        await self.gallery.close()

    async def create(self, **changes):
        result = await self.client.post(BASE, json={'script': SCRIPT, 'title': '准点', 'start': True, **changes})
        self.assertEqual(result.status_code, 201, result.text)
        job = result.json()
        self.key = job['id']
        self.path = BASE + '/' + self.key
        return job

    async def settle(self):
        if self.key in runs.workers:
            await asyncio.wait_for(runs.workers[self.key], 15)
        return (await self.client.get(self.path)).json()

    async def start(self, job, **changes):
        result = await self.client.post(self.path + '/start', json={'revision': job['revision'], **changes})
        self.assertEqual(result.status_code, 202, result.text)
        return await self.settle()

    async def test_production_redraw_and_dialogue_only_recompose(self):
        await self.create()
        job = await self.settle()
        self.assertEqual(job['status'], 'completed', job['error'])
        self.assertEqual(len(self.queue.calls), 7)
        book_id = job['chapters'][0]['book_id']
        shelf = (await self.client.get('/api/manga')).json()
        self.assertEqual(shelf['total'], 1)
        path = '/api/manga/' + book_id
        book = (await self.client.get(path)).json()
        self.assertEqual(book['page_count'], 2)
        self.assertEqual(book['reading_mode'], 'rtl')
        self.assertEqual([p['id'] for p in book['pages']], [p['image_id'] for p in job['pages']])
        self.assertEqual([p['width'] for p in book['pages']], [1200, 1200])
        raw = (await self.client.get(path + '/cbz')).content
        with zipfile.ZipFile(io.BytesIO(raw)) as archive:
            self.assertEqual(archive.namelist(), ['ComicInfo.xml','001.png','002.png'])
            self.assertIsNone(archive.testzip())
        rev = job['revision']
        patched = await self.client.patch(self.path + '/panels/1/1', json={'revision': rev, 'dialogue': '你来了！'})
        self.assertEqual(patched.status_code, 200)
        self.assertEqual((await self.client.post(self.path + '/start', json={'revision': rev})).status_code, 409)
        edition = await self.start(patched.json())
        self.assertEqual(len(self.queue.calls), 7)
        self.assertNotEqual(job['pages'][1]['image_id'], edition['pages'][1]['image_id'])
        self.assertEqual(job['pages'][0], edition['pages'][0])
        new = await self.start(edition, redraw=[0, 2])
        self.assertEqual(len(self.queue.calls), 8)
        self.assertEqual(new['chapters'][0]['book_id'], book_id)
        self.assertEqual(new['pages'][1], edition['pages'][1])
        self.assertEqual(new['pages'][0]['panels'][0], edition['pages'][0]['panels'][0])
        self.assertEqual(self.db.get('manga_books', book_id)['page_ids'], [p['image_id'] for p in new['pages']])
        self.assertEqual((await self.client.get('/api/manga')).json()['total'], 1)
        deleted = await self.client.delete(self.path, params={'revision': new['revision']})
        self.assertEqual(deleted.status_code, 204)
        self.assertEqual((await self.client.get(path)).status_code, 200)

    async def test_interrupt_recovery_and_manual_shelf_change(self):
        self.queue.fail_at = 5
        await self.create()
        failed = await self.settle()
        self.assertEqual(failed['status'], 'failed')
        self.assertEqual(failed['ready_pages'], 1)
        shelf = (await self.client.get('/api/manga')).json()
        self.assertEqual(shelf['total'], 0)
        self.assertFalse(shelf['uncollected_pages'])
        self.assertFalse(shelf['suggested_projects'])
        done = await self.start(failed)
        self.assertEqual(done['status'], 'completed')
        self.assertEqual(len(self.queue.calls), 8)
        chapter = done['chapters'][0]
        reversed_pages = chapter['published_ids'][::-1]
        self.db.save('manga_books', {'id': chapter['book_id'], 'page_ids': reversed_pages})
        conflict = await self.start(done, redraw=[0, 1])
        self.assertEqual(conflict['status'], 'failed')
        self.assertEqual(self.db.get('manga_books', chapter['book_id'])['page_ids'], reversed_pages)
        alternate = await self.start(conflict, new_edition=0)
        self.assertEqual(alternate['status'], 'completed')
        self.assertNotEqual(alternate['chapters'][0]['book_id'], chapter['book_id'])
        self.assertEqual(len(self.queue.calls), 9)

    async def test_pause_and_restore_inflight_without_double_submit(self):
        self.queue.hold = True
        await self.create(script='阿澄：走吧。\n夕阳。')
        await asyncio.wait_for(self.queue.enqueued.wait(), 3)
        task_id = self.queue.calls[0][0]
        result = (await self.client.get(self.path)).json()
        self.assertEqual(result['pages'][0]['panels'][0]['task_id'], task_id)
        self.assertEqual((await self.client.patch(self.path + '/panels/0/0', json={})).status_code, 409)
        await runs.close()
        runs.restore()
        pause = await self.client.post(self.path + '/pause')
        self.assertEqual(pause.status_code, 200)
        await self.queue.finish(task_id)
        paused = await self.settle()
        self.assertEqual(paused['status'], 'paused')
        self.assertEqual(len(self.queue.calls), 1)
        self.queue.hold = False
        done = await self.start(paused)
        self.assertEqual(done['status'], 'completed')
        self.assertEqual(len(self.queue.calls), 2)
        self.assertEqual(done['pages'][0]['panels'][0]['task_id'], task_id)

    async def test_planning_only_manual_import_and_single_panel_generation(self):
        await self.create(start=False, use_llm=True, script='第一话\n城市。\n小巷。\n第二话\n回家。')
        job = await self.settle()
        self.assertEqual(job['status'], 'draft')
        self.assertIn('本地', job['warning'])
        self.assertFalse(self.queue.calls)
        self.assertEqual(len(job['chapters']), 2)
        draft = await self.start(job, redraw=[0, 1])
        self.assertEqual(len(self.queue.calls), 1)
        self.assertEqual(draft['ready_panels'], 1)
        pic = draft['pages'][0]['panels'][1]['image_id']
        patched = await self.client.patch(self.path + '/panels/0/0', json={'revision': draft['revision'], 'image_id': pic})
        done = await self.start(patched.json())
        self.assertEqual(done['status'], 'completed')
        self.assertEqual(len(self.queue.calls), 2)
        self.assertEqual((await self.client.get('/api/manga')).json()['total'], 2)

    async def test_ai_preserves_explicit_dialogue_and_can_fill_a_synopsis(self):
        class Director:
            handle = {'state': 'ready'}

            async def proxy_http(self, method, path, *, payload, timeout):
                shots = [
                    {'shot_type': 'ws', 'scene_en': 'sky at dusk', 'dialogue': '', 'character_names': []},
                    {'shot_type': 'cu', 'scene_en': 'looking up', 'dialogue': '回家吧。', 'character_names': ['阿澄']},
                ]
                return 200, {}, json.dumps({'choices': [{'message': {'content': json.dumps(shots)}}]}).encode()

        main.llm_runtime = Director()
        await self.create(script='爸爸（电话里）：抬头。\n海浪拍岸。', characters=CAST, start=False, use_llm=True)
        draft = await self.settle()
        first, second = draft['pages'][0]['panels']
        self.assertEqual([first['dialogue'], second['dialogue']], ['抬头。', ''])
        self.assertEqual(first['scene'], 'sky at dusk')
        self.assertEqual(second['characters'], [])
        await self.create(script='海边。一个人走来。', characters=CAST, start=False, use_llm=True)
        draft = await self.settle()
        first, second = draft['pages'][0]['panels']
        self.assertEqual(first['characters'], [])
        self.assertEqual(second['characters'], ['阿澄'])
        self.assertEqual(second['dialogue'], '回家吧。')
        self.assertFalse(self.queue.calls)

    async def test_shipped_workflows_compile_with_panel_payload(self):
        workflows = WorkflowStore(self.gallery.root)
        workflows.sync_bundled(Path(__file__).resolve().parent.parent / 'workflows')
        for style in ['webtoon_color', 'manga_bw', 'doujin_b5']:
            job = plan_comic({'script': SCRIPT, 'style_preset': style})
            payload = panel_task(job, 0, 2)
            built = workflows.build(payload)
            self.assertEqual(built['params']['studio_comic_id'], job['id'])
            self.assertTrue(built['output_nodes'])

    async def test_failed_single_frame_retry_and_gallery_override(self):
        job = await self.create(start=False)
        self.queue.fail_at = 1
        failed = await self.start(job, redraw=[1, 1])
        self.assertEqual(failed['status'], 'failed')
        focused = await self.start(failed, resume_focus=True)
        self.assertEqual(focused['ready_panels'], 1)
        self.assertEqual(focused['status'], 'draft')
        self.assertEqual(len(self.queue.calls), 2)
        picture = focused['pages'][1]['panels'][1]['image_id']
        draft = focused
        for index in (0, 2):
            res = await self.client.patch(self.path + '/panels/1/' + str(index),
                                          json={'image_id': picture, 'revision': draft['revision']})
            draft = res.json()
        res = await self.client.patch(self.path + '/panels/1/0',
                                      json={'dialogue': '出发。', 'revision': draft['revision']})
        self.assertEqual(res.json()['ready_panels'], 3)
        self.assertEqual(len(self.queue.calls), 2)
