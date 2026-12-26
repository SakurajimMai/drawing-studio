"""Comprehensive unit & ASGI integration tests for Drawing Studio Extensibility & Router Decomposition.

Covers:
1. Declarative JSON manifest discovery, hot-reload, path-traversal protection, and non-destructive
   workflow seeding (`catalog_items`, `model_packs`, `loader_mappings`, `studio_blueprints`,
   `page_templates`, `workflows`).
2. Python plugin discovery (`*.py` and `<pkg>/plugin.py`, `_`-prefixed skip, `DRAWING_ENABLE_PYTHON_PLUGINS`
   gate, `ctx.include_router` under auth middleware, `ctx.register_workflow_mutator`, `ctx.on`
   lifecycle hooks, and rollback + fault isolation when a broken plugin or hook raises).
3. `GET /api/extensions` and `POST /api/extensions/reload` authentication & payload contract.
4. Decomposed `backend/routers/*` backward compatibility with runtime `main.*` monkeypatching.
"""
from __future__ import annotations

import json
import os
from pathlib import Path
import sys
import tempfile
import unittest
from unittest.mock import patch

from fastapi import APIRouter
import httpx

REPO_ROOT = Path(__file__).resolve().parent.parent
if str(REPO_ROOT) not in sys.path:
    sys.path.insert(0, str(REPO_ROOT))

if 'DRAWING_DATA' not in os.environ:
    os.environ['DRAWING_DATA'] = tempfile.mkdtemp(prefix='drawing-test-ext-')

from backend import creative_studio, main, model_catalog, workflows as workflows_mod  # noqa: E402
from backend.auth import Auth, password_hash  # noqa: E402
from backend.database import Database  # noqa: E402
from backend.extensions import ExtensionManager  # noqa: E402
from backend.gallery import Gallery  # noqa: E402
from backend.workflows import WorkflowStore  # noqa: E402


def _minimal_api_workflow(default_denoise: float = 1.0) -> dict:
    return {
        '1': {
            'class_type': 'CheckpointLoaderSimple',
            'inputs': {'ckpt_name': 'sd_xl_base_1.0.safetensors'},
        },
        '2': {
            'class_type': 'EmptyLatentImage',
            'inputs': {'width': 1024, 'height': 1024, 'batch_size': 1},
        },
        '3': {
            'class_type': 'CLIPTextEncode',
            'inputs': {'text': 'hello extension', 'clip': ['1', 1]},
        },
        '4': {
            'class_type': 'CLIPTextEncode',
            'inputs': {'text': 'bad quality', 'clip': ['1', 1]},
        },
        '5': {
            'class_type': 'KSampler',
            'inputs': {
                'model': ['1', 0],
                'positive': ['3', 0],
                'negative': ['4', 0],
                'latent_image': ['2', 0],
                'seed': 42,
                'steps': 20,
                'cfg': 7.0,
                'sampler_name': 'euler',
                'scheduler': 'normal',
                'denoise': default_denoise,
            },
        },
        '6': {
            'class_type': 'VAEDecode',
            'inputs': {'samples': ['5', 0], 'vae': ['1', 2]},
        },
        '7': {
            'class_type': 'SaveImage',
            'inputs': {'images': ['6', 0], 'filename_prefix': 'ext_test'},
        },
    }


class _StubRuntime:
    def __init__(self, state: str = 'off'):
        self.handle = {'state': state, 'endpoint': 'https://gpu.local' if state == 'ready' else ''}
        self.last_activity = 0.0

    async def status(self) -> dict:
        return dict(self.handle, logs=[])


class _StubDrive:
    def __init__(self, root: Path):
        self._folders = {}
        self.oauth = type('StubOAuth', (), {'path': root / 'drive.json'})()


class _StubTasks:
    def __init__(self, db: Database):
        self.db = db
        self.last_activity = 0.0
        self.submitted_payloads: list[dict] = []

    async def submit(self, payload: dict) -> dict:
        self.submitted_payloads.append(dict(payload))
        return self.db.save('tasks', {
            'id': 'task-ext-001',
            'status': 'queued',
            'params': payload,
            'results': [],
        })


class DeclarativeManifestTests(unittest.IsolatedAsyncioTestCase):
    async def test_manifest_discovery_hot_reload_and_non_destructive_workflows(self):
        with tempfile.TemporaryDirectory() as tmp:
            base = Path(tmp)
            root_dir = base / 'root'
            data_dir = base / 'data'
            (root_dir / 'extensions').mkdir(parents=True)
            (data_dir / 'extensions').mkdir(parents=True)
            wf_store = WorkflowStore(data_dir)

            # Existing user-edited workflow must NEVER be overwritten by extension manifests
            wf_store.save({
                'id': 'user-edited-wf',
                'name': 'User Preserved Workflow',
                'mode': 'txt2img',
                'mapping': {'prompt': '3.text'},
                'workflow': _minimal_api_workflow(),
            })

            # Relative workflow file referenced from manifest
            rel_wf_path = data_dir / 'extensions' / 'sub_workflows' / 'ext_rel_wf.json'
            rel_wf_path.parent.mkdir(parents=True)
            rel_wf_path.write_text(json.dumps({
                'id': 'ext-rel-wf',
                'name': 'Relative Extension Workflow',
                'mode': 'txt2img',
                'mapping': {'prompt': '3.text'},
                'workflow': _minimal_api_workflow(),
            }, ensure_ascii=False), encoding='utf-8')

            manifest_path = data_dir / 'extensions' / 'anime_suite.json'
            manifest_doc = {
                'id': 'anime-suite',
                'name': 'Anime Studio Extension Suite',
                'version': '1.3.0',
                'description': 'Adds catalog LoRA, pack, loader mapping, blueprint, template, and workflows',
                'author': 'StudioTest',
                'enabled': True,
                'catalog_items': [
                    {
                        'id': 'ext-illustrious-style-lora',
                        'name': 'Ext Illustrious Style LoRA',
                        'filename': 'ext_illustrious_style.safetensors',
                        'kind': 'loras',
                        'category': 'image',
                        'family': 'Illustrious',
                        'repo_id': 'StudioTest/Illustrious-LoRAs',
                        'repo_path': 'loras/ext_illustrious_style.safetensors',
                        'approx_gb': 0.22,
                        'tags': ['anime', 'ext'],
                    }
                ],
                'model_packs': {
                    'ext-illustrious-pack': {
                        'name': 'Ext Illustrious Starter Pack',
                        'category': 'image',
                        'description': 'Extension declarative model pack',
                        'model_ids': ['ext-illustrious-style-lora'],
                    }
                },
                'loader_mappings': [
                    {
                        'class_type': 'WanVideoCustomModelLoader',
                        'input_field': 'wan_model_name',
                        'kind': 'diffusion_models',
                    }
                ],
                'studio_blueprints': {
                    'ext-ova-director': {
                        'name': 'OVA 动画分镜扩展工坊',
                        'subtitle': '由 JSON 清单注入的创作蓝图',
                    }
                },
                'page_templates': {
                    'ext-cinematic-2': {
                        'name': '电影宽画幅上下双格',
                        'canvas_width': 1600,
                        'canvas_height': 900,
                        'reading_order': 'ltr',
                        'panels': [
                            {'label': '上镜', 'box': [0.0, 0.0, 1.0, 0.48]},
                            {'label': '下镜', 'box': [0.0, 0.52, 1.0, 1.0]},
                        ],
                    }
                },
                'workflows': [
                    {
                        'id': 'ext-inline-schema-wf',
                        'name': 'Inline Schema Workflow',
                        'mode': 'txt2img',
                        'mapping': {'prompt': '3.text'},
                        'ui_schema': [
                            {
                                'key': 'denoise_strength',
                                'label': '重绘幅度',
                                'type': 'slider',
                                'default': 0.85,
                                'min': 0.1,
                                'max': 1.0,
                                'step': 0.05,
                                'target': '5.denoise',
                            }
                        ],
                        'workflow': _minimal_api_workflow(0.85),
                    },
                    'sub_workflows/ext_rel_wf.json',
                    {
                        'id': 'user-edited-wf',
                        'name': 'Should Not Overwrite User Edit',
                        'mode': 'txt2img',
                        'mapping': {'prompt': '3.text'},
                        'workflow': _minimal_api_workflow(),
                    },
                ],
            }
            manifest_path.write_text(json.dumps(manifest_doc, ensure_ascii=False), encoding='utf-8')

            # Disabled manifest should be listed with enabled=False and never applied
            (root_dir / 'extensions' / 'disabled_suite.json').write_text(json.dumps({
                'id': 'disabled-suite',
                'name': 'Disabled Suite',
                'enabled': False,
                'catalog_items': [
                    {
                        'id': 'should-not-register',
                        'filename': 'never.safetensors',
                        'kind': 'loras',
                        'url': 'https://huggingface.co/org/repo/resolve/main/never.safetensors',
                    }
                ],
            }), encoding='utf-8')

            registered_events: list[dict] = []
            mgr = ExtensionManager(
                root_dir=root_dir,
                data_dir=data_dir,
                get_workflows=lambda: wf_store,
            )
            mgr._register_hook('model_registered', lambda item: registered_events.append(item), plugin_id='test')

            try:
                summary = mgr.load_manifests()
                self.assertTrue(summary['ok'])
                self.assertEqual(summary['errors'], [])

                by_id = {m['id']: m for m in summary['manifests']}
                self.assertTrue(by_id['anime-suite']['loaded'])
                self.assertFalse(by_id['disabled-suite']['loaded'])
                self.assertFalse(by_id['disabled-suite']['enabled'])

                # 1) Catalog items & packs
                cat = model_catalog.get_catalog([])
                cat_ids = {m['id']: m for m in cat['models']}
                self.assertIn('ext-illustrious-style-lora', cat_ids)
                self.assertNotIn('should-not-register', cat_ids)
                self.assertIn(
                    'https://huggingface.co/StudioTest/Illustrious-LoRAs/resolve/main/loras/ext_illustrious_style.safetensors',
                    cat_ids['ext-illustrious-style-lora']['url'],
                )
                pack_ids = {p['id'] for p in cat['packs']}
                self.assertIn('ext-illustrious-pack', pack_ids)
                self.assertEqual(len(registered_events), 1)

                # 2) Loader mappings
                get_loaders = getattr(workflows_mod, 'get_loader_mappings', None)
                active_loaders = get_loaders() if callable(get_loaders) else workflows_mod.MODEL_LOADERS
                self.assertEqual(
                    active_loaders.get('WanVideoCustomModelLoader', {}).get('wan_model_name'),
                    'diffusion_models',
                )

                # 3) Studio blueprints & page templates
                get_bp_payload = getattr(creative_studio, 'get_studio_blueprints_payload', None)
                if callable(get_bp_payload):
                    bp_payload = get_bp_payload(wf_store)
                    bp_ids = {b['id'] for b in bp_payload['pipelines']}
                    tpl_ids = {t['id'] for t in bp_payload['page_templates']}
                else:
                    bp_ids = {b['id'] for b in creative_studio.CREATIVE_PIPELINES}
                    tpl_ids = {t['id'] for t in creative_studio.PAGE_TEMPLATES}
                self.assertIn('ext-ova-director', bp_ids)
                self.assertIn('ext-cinematic-2', tpl_ids)

                # 4) Workflows seeded without overwriting user-edited-wf
                inline_wf = wf_store.get('ext-inline-schema-wf')
                self.assertIsNotNone(inline_wf)
                self.assertEqual(inline_wf['ui_schema'][0]['key'], 'denoise_strength')
                self.assertIsNotNone(wf_store.get('ext-rel-wf'))
                self.assertEqual(wf_store.get('user-edited-wf')['name'], 'User Preserved Workflow')

                # 5) Hot reload reflects modified manifest & blocks path traversal
                manifest_doc['catalog_items'].append({
                    'id': 'ext-illustrious-style-lora-v2',
                    'name': 'Ext Illustrious Style LoRA v2',
                    'filename': 'ext_illustrious_style_v2.safetensors',
                    'kind': 'loras',
                    'url': 'https://huggingface.co/StudioTest/Illustrious-LoRAs/resolve/main/v2.safetensors',
                })
                manifest_doc.pop('model_packs', None)
                manifest_doc['workflows'].append('../../../etc/passwd')
                manifest_path.write_text(json.dumps(manifest_doc, ensure_ascii=False), encoding='utf-8')

                reloaded = mgr.reload_manifests()
                cat_after = model_catalog.get_catalog([])
                cat_after_ids = {m['id'] for m in cat_after['models']}
                pack_after_ids = {p['id'] for p in cat_after['packs']}
                self.assertIn('ext-illustrious-style-lora-v2', cat_after_ids)
                self.assertNotIn('ext-illustrious-pack', pack_after_ids)
                self.assertTrue(any('越界' in e['error'] for e in reloaded['errors']))
            finally:
                await mgr.shutdown()


class PythonPluginTests(unittest.IsolatedAsyncioTestCase):
    async def test_python_plugin_discovery_routers_mutators_hooks_and_fault_isolation(self):
        with tempfile.TemporaryDirectory() as tmp:
            base = Path(tmp)
            root_dir = base / 'root'
            data_dir = base / 'data'
            plugins_dir = data_dir / 'plugins'
            plugins_dir.mkdir(parents=True)

            # 1) Underscore-prefixed helper file must be ignored
            (plugins_dir / '_private_helper.py').write_text(
                'raise RuntimeError("Should never be imported!")\n',
                encoding='utf-8',
            )

            # 2) Broken plugin that partially registers a route & hook before crashing -> must roll back cleanly!
            (plugins_dir / '10_broken.py').write_text(
                'from fastapi import APIRouter\n'
                'PLUGIN_META = {"id": "broken-ext", "name": "Broken Ext", "version": "0.1.0"}\n'
                'def register(ctx):\n'
                '    r = APIRouter()\n'
                '    @r.get("/leak")\n'
                '    async def leak():\n'
                '        return {"leaked": True}\n'
                '    ctx.include_router(r)\n'
                '    ctx.on("startup", lambda p: (_ for _ in ()).throw(AssertionError("should be rolled back")))\n'
                '    raise RuntimeError("plugin init exploded")\n',
                encoding='utf-8',
            )

            # 3) Healthy single-file plugin registering APIRouter, workflow mutator, and lifecycle hooks
            hook_log_file = base / 'hook_events.jsonl'
            (plugins_dir / '20_watermark.py').write_text(
                'import json\n'
                'from pathlib import Path\n'
                'from fastapi import APIRouter\n\n'
                'PLUGIN_META = {\n'
                '    "id": "watermark-pro",\n'
                '    "name": "Watermark & Audit Plugin",\n'
                '    "version": "2.1.0",\n'
                '    "author": "DrawingStudio",\n'
                '}\n\n'
                f'LOG_FILE = Path({str(hook_log_file)!r})\n\n'
                'def _record(ev, data):\n'
                '    with LOG_FILE.open("a", encoding="utf-8") as fh:\n'
                '        fh.write(json.dumps({"event": ev, "data": data}, ensure_ascii=False) + "\\n")\n\n'
                'def register(ctx):\n'
                '    router = APIRouter()\n'
                '    @router.get("/ping")\n'
                '    async def ping():\n'
                '        return {"ok": True, "plugin": ctx.plugin_id, "theme": ctx.get_settings().get("theme")}\n'
                '    ctx.include_router(router)\n\n'
                '    def mutate_graph(prompt, params, context):\n'
                '        for node in prompt.values():\n'
                '            if node.get("class_type") == "SaveImage":\n'
                '                node.setdefault("inputs", {})["filename_prefix"] = "plugin_tagged"\n'
                '        return prompt\n'
                '    ctx.register_workflow_mutator("tag_save_prefix", mutate_graph, priority=25, description="Tag SaveImage prefix")\n\n'
                '    ctx.on("startup", lambda payload: _record("startup", payload))\n'
                '    ctx.on("startup", lambda payload: (_ for _ in ()).throw(ValueError("isolated hook fault")))\n'
                '    ctx.on("task_submitted", lambda task: _record("task_submitted", {"id": task.get("id")}))\n'
                '    ctx.on("shutdown", lambda payload: _record("shutdown", payload))\n',
                encoding='utf-8',
            )

            # 4) Package-style `<pkg>/plugin.py` plugin
            pkg_dir = plugins_dir / '30_pkg_demo'
            pkg_dir.mkdir()
            (pkg_dir / 'plugin.py').write_text(
                'from fastapi import APIRouter\n'
                'PLUGIN_META = {"id": "pkg-demo", "name": "Package Demo", "version": "1.0.0"}\n'
                'async def register(ctx):\n'
                '    r = APIRouter()\n'
                '    @r.get("/hello")\n'
                '    async def hello():\n'
                '        return {"pkg": True}\n'
                '    ctx.include_router(r, prefix="/api/ext/pkg-demo")\n',
                encoding='utf-8',
            )

            db = Database(data_dir / 'studio.sqlite3')
            db.save('settings', {'id': 'main', 'password_hash': password_hash('pw-ext'), 'theme': 'dark'})
            auth_obj = Auth(db)
            api_key = auth_obj.key('ext-key')['key']
            wf_store = WorkflowStore(data_dir)
            wf_store.save({
                'id': 'mutator-check-wf',
                'name': 'Mutator Check',
                'mode': 'txt2img',
                'mapping': {'prompt': '3.text'},
                'workflow': _minimal_api_workflow(),
            })

            mgr = ExtensionManager(
                app=main.app,
                root_dir=root_dir,
                data_dir=data_dir,
                get_workflows=lambda: wf_store,
                get_db=lambda: db,
                get_settings=lambda: db.get('settings', 'main') or {},
            )

            with (
                patch.object(main, 'db', db),
                patch.object(main, 'auth', auth_obj),
                patch.object(main, 'workflows', wf_store),
                patch.object(main, 'tasks', _StubTasks(db)),
                patch.object(main, 'ext_manager', mgr),
            ):
                try:
                    summary = await mgr.startup()
                    plugin_ids = [p['id'] for p in summary['plugins']]
                    self.assertEqual(plugin_ids, ['watermark-pro', 'pkg-demo'])

                    # Both the broken plugin registration error and the broken startup hook error were isolated
                    err_kinds = {(e['kind'], e['id']) for e in summary['errors']}
                    self.assertIn(('plugin', '10_broken'), err_kinds)
                    self.assertIn(('hook', 'watermark-pro'), err_kinds)

                    mut_names = {m['name'] for m in summary['workflow_mutators']}
                    self.assertIn('tag_save_prefix', mut_names)

                    # If workflow_engine mutator pipeline is active, build() applies tag_save_prefix automatically
                    if hasattr(workflows_mod, 'register_workflow_mutator'):
                        built = wf_store.build({'workflow_id': 'mutator-check-wf', 'prompt': 'cyber'})
                        self.assertEqual(built['prompt']['7']['inputs']['filename_prefix'], 'plugin_tagged')

                    async with httpx.AsyncClient(
                        transport=httpx.ASGITransport(app=main.app),
                        base_url='http://test',
                    ) as client:
                        # Unauthenticated requests to plugin router under /api/ext/* MUST be blocked by auth middleware
                        unauth = await client.get('/api/ext/watermark-pro/ping')
                        self.assertEqual(unauth.status_code, 401)

                        headers = {'Authorization': f'Bearer {api_key}'}
                        ok_ping = await client.get('/api/ext/watermark-pro/ping', headers=headers)
                        self.assertEqual(ok_ping.status_code, 200)
                        self.assertEqual(ok_ping.json(), {'ok': True, 'plugin': 'watermark-pro', 'theme': 'dark'})

                        ok_pkg = await client.get('/api/ext/pkg-demo/hello', headers=headers)
                        self.assertEqual(ok_pkg.status_code, 200)
                        self.assertEqual(ok_pkg.json(), {'pkg': True})

                        # Rolled-back broken plugin route must NOT exist
                        leaked = await client.get('/api/ext/broken-ext/leak', headers=headers)
                        self.assertEqual(leaked.status_code, 404)

                        # Submitting a task via decomposed tasks_workflows_routes triggers 'task_submitted' hook
                        sub = await client.post('/api/tasks', headers=headers, json={'prompt': 'hook test'})
                        self.assertEqual(sub.status_code, 202)

                    await mgr.shutdown()
                    logged_events = [
                        json.loads(line)['event']
                        for line in hook_log_file.read_text(encoding='utf-8').splitlines()
                        if line.strip()
                    ]
                    self.assertEqual(logged_events, ['startup', 'task_submitted', 'shutdown'])

                    # Verify DRAWING_ENABLE_PYTHON_PLUGINS=0 gate
                    with patch.dict(os.environ, {'DRAWING_ENABLE_PYTHON_PLUGINS': '0'}):
                        disabled_summary = await mgr.startup()
                        self.assertFalse(disabled_summary['python_plugins_enabled'])
                        self.assertEqual(disabled_summary['plugins'], [])
                finally:
                    await mgr.shutdown()


class ExtensionsApiAndRouterCompatTests(unittest.IsolatedAsyncioTestCase):
    async def test_extensions_api_auth_hot_reload_and_main_monkeypatch_compat(self):
        # Verify main.py decomposition line count budget & backwards-compatible surface
        main_lines = len((REPO_ROOT / 'backend' / 'main.py').read_text(encoding='utf-8').splitlines())
        self.assertLessEqual(main_lines, 460, f'Expected decomposed backend/main.py <= 460 lines, got {main_lines}')

        required_main_attrs = (
            'ROOT', 'DATA', 'db', 'auth', 'runtime', 'llm_runtime', 'cu_ledger',
            'drive', 'comfy', 'workflows', 'tasks', 'gallery', 'oauth_flows',
            'model_downloader', 'ext_manager', 'listeners', 'sync_locks', 'sync_tasks',
            'settings', 'emit', 'spawn', 'sync_model', 'idle_watchdog',
            'idle_watchdog_tick', 'llm_idle_watchdog_tick', '_reset_gpu_model_states',
            '_touch_runtime_activity', '_oauth_manager', '_get_llm_runtime',
            '_get_cu_ledger', '_get_model_downloader', 'events',
        )
        for attr in required_main_attrs:
            self.assertTrue(hasattr(main, attr), f'backend.main missing backward-compat attribute: {attr}')

        with tempfile.TemporaryDirectory() as tmp:
            base = Path(tmp)
            root_dir = base / 'root'
            data_dir = base / 'data'
            (root_dir / 'extensions').mkdir(parents=True)
            (data_dir / 'extensions').mkdir(parents=True)

            db = Database(data_dir / 'studio.sqlite3')
            db.save('settings', {
                'id': 'main',
                'password_hash': password_hash('pw-compat'),
                'theme': 'light',
                'mode': 'temporary',
                'idle_minutes': 45,
                'colab_credentials_file': str(data_dir / 'colab.json'),
                'drive_credentials_file': str(data_dir / 'drive.json'),
            })
            db.save('models', {
                'id': 'ckpt-monkey-1',
                'name': 'Monkeypatched Checkpoint',
                'filename': 'monkey_v1.safetensors',
                'kind': 'checkpoints',
                'status': 'drive',
            })
            auth_obj = Auth(db)
            api_key = auth_obj.key('compat-key')['key']
            from backend.drive import Drive
            from backend.runtime import Runtime

            stub_rt = Runtime(lambda: db.get('settings', 'main') or {}, scope='image')
            stub_rt.path = data_dir / 'runtime.json'
            stub_rt.handle = {'state': 'ready', 'endpoint': 'https://gpu.local'}
            stub_rt._status_checked = 1e18
            stub_rt._quota_checked = 1e18

            stub_drive = Drive(lambda: db.get('settings', 'main') or {})
            wf_store = WorkflowStore(data_dir)
            gal = Gallery(db, stub_drive, data_dir, settings=lambda: db.get('settings', 'main') or {})
            stub_tasks = _StubTasks(db)

            # Monkeypatch main.* AFTER router modules were already imported at startup!
            with (
                patch.object(main, 'ROOT', root_dir),
                patch.object(main, 'DATA', data_dir),
                patch.object(main, 'db', db),
                patch.object(main, 'auth', auth_obj),
                patch.object(main, 'runtime', stub_rt),
                patch.object(main, 'llm_runtime', None),
                patch.object(main, 'drive', stub_drive),
                patch.object(main, 'workflows', wf_store),
                patch.object(main, 'gallery', gal),
                patch.object(main, 'tasks', stub_tasks),
                patch.object(main, 'oauth_flows', None),
            ):
                try:
                    async with httpx.AsyncClient(
                        transport=httpx.ASGITransport(app=main.app),
                        base_url='http://test',
                    ) as client:
                        # Public health endpoint remains accessible without auth
                        r_health = await client.get('/api/health')
                        self.assertEqual(r_health.status_code, 200)
                        self.assertTrue(r_health.json()['ok'])

                        # Extension endpoints MUST require authentication
                        self.assertEqual((await client.get('/api/extensions')).status_code, 401)
                        self.assertEqual((await client.post('/api/extensions/reload')).status_code, 401)

                        headers = {'Authorization': f'Bearer {api_key}'}

                        # Verify decomposed routers dynamically read monkeypatched main.* objects
                        r_settings = await client.get('/api/settings', headers=headers)
                        self.assertEqual(r_settings.status_code, 200)
                        self.assertEqual(r_settings.json()['idle_minutes'], 45)

                        r_rt = await client.get('/api/runtime', headers=headers)
                        self.assertEqual(r_rt.status_code, 200)
                        self.assertEqual(r_rt.json()['state'], 'ready')
                        self.assertEqual(r_rt.json()['comfy_url'], '/comfy/')

                        r_models = await client.get('/api/models', headers=headers)
                        self.assertEqual(r_models.status_code, 200)
                        self.assertEqual([m['id'] for m in r_models.json()], ['ckpt-monkey-1'])

                        r_v1 = await client.get('/v1/models', headers=headers)
                        self.assertEqual(r_v1.status_code, 200)
                        self.assertIn('ckpt-monkey-1', [m['id'] for m in r_v1.json()['data']])

                        # Initial GET /api/extensions payload contract
                        r_ext = await client.get('/api/extensions', headers=headers)
                        self.assertEqual(r_ext.status_code, 200)
                        ext_body = r_ext.json()
                        for key in (
                            'ok', 'python_plugins_enabled', 'extension_dirs', 'plugin_dirs',
                            'manifests', 'plugins', 'workflow_mutators', 'loader_mappings', 'errors',
                        ):
                            self.assertIn(key, ext_body)

                        # Drop a live JSON extension manifest into DATA/extensions and hot-reload via API
                        (data_dir / 'extensions' / 'live_drop.json').write_text(json.dumps({
                            'id': 'live-drop-ext',
                            'name': 'Live Hot-Reload Extension',
                            'version': '1.0.0',
                            'catalog_items': [
                                {
                                    'id': 'live-drop-ckpt',
                                    'name': 'Live Drop Checkpoint',
                                    'filename': 'live_drop_v1.safetensors',
                                    'kind': 'checkpoints',
                                    'url': 'https://huggingface.co/StudioTest/LiveDrop/resolve/main/live_drop_v1.safetensors',
                                }
                            ],
                            'studio_blueprints': {
                                'live-drop-bp': {
                                    'name': '热加载测试工坊',
                                    'subtitle': '无需重启即刻生效',
                                }
                            },
                            'workflows': [
                                {
                                    'id': 'live-drop-wf',
                                    'name': 'Live Drop Workflow',
                                    'mode': 'txt2img',
                                    'mapping': {'prompt': '3.text'},
                                    'workflow': _minimal_api_workflow(),
                                }
                            ],
                        }, ensure_ascii=False), encoding='utf-8')

                        r_reload = await client.post('/api/extensions/reload', headers=headers)
                        self.assertEqual(r_reload.status_code, 200)
                        reload_body = r_reload.json()
                        self.assertEqual([m['id'] for m in reload_body['manifests']], ['live-drop-ext'])

                        # Newly hot-reloaded items are immediately visible across catalog, studio, and workflows APIs!
                        r_cat = await client.get('/api/models/catalog', headers=headers)
                        self.assertEqual(r_cat.status_code, 200)
                        self.assertIn('live-drop-ckpt', {m['id'] for m in r_cat.json()['models']})

                        r_bp = await client.get('/api/studio/blueprints', headers=headers)
                        self.assertEqual(r_bp.status_code, 200)
                        self.assertIn('live-drop-bp', {p['id'] for p in r_bp.json()['pipelines']})

                        r_wf = await client.get('/api/workflows/live-drop-wf', headers=headers)
                        self.assertEqual(r_wf.status_code, 200)
                        self.assertEqual(r_wf.json()['name'], 'Live Drop Workflow')
                finally:
                    await main.ext_manager.shutdown()
                    await gal.close()


if __name__ == '__main__':
    unittest.main()
