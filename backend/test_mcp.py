"""Exercise the real stateless MCP server against isolated Studio data."""
import asyncio
from contextlib import asynccontextmanager
import json
import os
from pathlib import Path
import tempfile
import unittest
from unittest.mock import AsyncMock, patch

import httpx

if 'DRAWING_DATA' not in os.environ:
    os.environ['DRAWING_DATA'] = tempfile.mkdtemp(prefix='drawing-mcp-tests-')

from . import main
from .auth import Auth
from .database import Database
from .gallery import Gallery
from .mcp_gateway import has_mcp_sdk, mcp_lifespan
from .routers.comic_routes import runs
from .test_gallery_projects import FakeDrive
from .workflows import WorkflowStore


@unittest.skipUnless(has_mcp_sdk(), 'MCP server dependency unavailable')
class McpTests(unittest.IsolatedAsyncioTestCase):
    @asynccontextmanager
    async def studio(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            self.db = Database(root / 'data.sqlite3')
            self.auth = Auth(self.db)
            self.token = self.auth.key('test')
            self.headers = {'Authorization': 'Bearer ' + self.token['key'],
                            'Accept': 'application/json, text/event-stream'}
            self.tasks = AsyncMock()
            gallery = Gallery(self.db, FakeDrive(), root, settings=lambda: {'prune_local_after_archive': False})
            with patch.multiple(main, db=self.db, auth=self.auth, tasks=self.tasks, gallery=gallery,
                                ext_manager=None, workflows=WorkflowStore(root), llm_runtime=None):
                async with mcp_lifespan(main.app), httpx.AsyncClient(
                    transport=httpx.ASGITransport(app=main.app), base_url='https://studio.local'
                ) as client:
                    self.client = client
                    try:
                        yield
                    finally:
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
            names = {t['name'] for t in tools}
            self.assertTrue({'list_models', 'submit_task', 'storyboard', 'create_comic', 'search_civitai'} <= names)
            self.assertFalse({'start_runtime', 'get_settings', 'run_shell', 'delete_image'} & names)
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
            from PIL import Image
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
