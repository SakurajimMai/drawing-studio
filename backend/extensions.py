"""Pluggable Extension & Plugin Architecture for Drawing Studio.

Supports two zero-intrusion extension mechanisms:
1. Declarative JSON Extension Manifests (`*.json` in `ROOT/extensions` and `DATA/extensions`),
   able to register catalog models, model packs, ComfyUI loader mappings, Creative Studio
   blueprints & page templates, and bundled workflows (with `ui_schema`) without touching code.
2. Python Plugin Modules (`*.py` or `<pkg>/plugin.py` in `ROOT/plugins` and `DATA/plugins`,
   gated by `DRAWING_ENABLE_PYTHON_PLUGINS`, default `'1'`), exposing `PLUGIN_META` and
   `register(ctx: ExtensionContext)` for custom FastAPI routers, workflow graph mutators,
   declarative registries, and fault-isolated lifecycle hooks.
"""
from __future__ import annotations

import asyncio
import copy
import hashlib
import importlib.util
import inspect
import json
import logging
import os
import sys
from pathlib import Path, PurePosixPath
from typing import Any, Callable

from fastapi import APIRouter, FastAPI
from starlette.routing import Mount

log = logging.getLogger(__name__)

LIFECYCLE_EVENTS = frozenset({
    'startup',
    'shutdown',
    'sse_emit',
    'task_submitted',
    'model_registered',
})


def is_python_plugins_enabled() -> bool:
    raw = os.environ.get('DRAWING_ENABLE_PYTHON_PLUGINS', '1').strip().lower()
    return raw not in {'0', 'false', 'no', 'off'}


def _dedupe_paths(paths: list[Path]) -> list[Path]:
    seen: set[Path] = set()
    result: list[Path] = []
    for p in paths:
        resolved = p.resolve()
        if resolved not in seen:
            seen.add(resolved)
            result.append(p)
    return result


def _normalize_catalog_item(raw: dict) -> dict:
    if not isinstance(raw, dict):
        raise ValueError('catalog_item 必须是 JSON 对象')
    ident = str(raw.get('id') or '').strip()
    if not ident:
        raise ValueError('catalog_item 缺少非空 id')
    repo_id = str(raw.get('repo_id') or '').strip()
    repo_path = str(raw.get('repo_path') or '').strip().lstrip('/')
    url = str(raw.get('url') or '').strip()
    filename = str(raw.get('filename') or '').strip()
    if not filename:
        if repo_path:
            filename = PurePosixPath(repo_path).name
        elif url:
            filename = PurePosixPath(url.split('?', 1)[0]).name
    if not filename:
        raise ValueError(f'catalog_item {ident!r} 缺少 filename')
    revision = str(raw.get('revision') or 'main').strip() or 'main'
    if not url and repo_id:
        from . import model_catalog
        hf_fn = getattr(model_catalog, 'hf_resolve_url', None)
        if callable(hf_fn):
            url = hf_fn(repo_id, repo_path or filename, revision=revision)
        else:
            url = f'https://huggingface.co/{repo_id}/resolve/{revision}/{repo_path or filename}'
    item = copy.deepcopy(raw)
    item.update({
        'id': ident,
        'name': str(raw.get('name') or ident).strip(),
        'filename': filename,
        'kind': str(raw.get('kind') or 'checkpoints').strip(),
        'category': str(raw.get('category') or 'image').strip(),
        'family': str(raw.get('family') or 'Extension').strip(),
        'source_type': str(raw.get('source_type') or ('huggingface' if repo_id else 'direct')).strip(),
        'repo_id': repo_id,
        'repo_path': repo_path or filename,
        'revision': revision,
        'url': url,
        'approx_gb': float(raw.get('approx_gb') or 0.0),
        'sha256': str(raw.get('sha256') or '').strip(),
        'requires_token': bool(raw.get('requires_token', False)),
        'recommended': bool(raw.get('recommended', False)),
        'notes': str(raw.get('notes') or ''),
        'tags': [str(t) for t in (raw.get('tags') or []) if str(t).strip()],
    })
    return item


def _normalize_model_pack(pack_id: str, raw: dict) -> dict:
    if not isinstance(raw, dict):
        raise ValueError(f'model_pack {pack_id!r} 必须是 JSON 对象')
    pid = str(pack_id or raw.get('id') or '').strip()
    if not pid:
        raise ValueError('model_pack 缺少非空 id')
    model_ids = raw.get('model_ids')
    if not isinstance(model_ids, list):
        model_ids = []
    pack = copy.deepcopy(raw)
    pack.update({
        'id': pid,
        'name': str(raw.get('name') or pid).strip(),
        'category': str(raw.get('category') or 'image').strip(),
        'description': str(raw.get('description') or '').strip(),
        'model_ids': [str(m).strip() for m in model_ids if str(m).strip()],
    })
    return pack


def _normalize_studio_blueprint(bp_id: str, raw: dict) -> dict:
    if not isinstance(raw, dict):
        raise ValueError(f'studio_blueprint {bp_id!r} 必须是 JSON 对象')
    ident = str(bp_id or raw.get('id') or '').strip()
    if not ident:
        raise ValueError('studio_blueprint 缺少非空 id')
    spec = copy.deepcopy(raw)
    spec['id'] = ident
    spec.setdefault('name', ident)
    spec.setdefault('subtitle', str(spec.get('description') or ''))
    spec.setdefault('reference_sources', [])
    spec.setdefault('recommended_workflows', [])
    spec.setdefault('default_aspect', '2:3')
    spec.setdefault('default_style', 'webtoon_color')
    spec.setdefault('stages', [
        {'id': 'cast', 'title': '1. 角色设定锁定', 'desc': '配置出场角色外貌锚定词与专属 LoRA'},
        {'id': 'storyboard', 'title': '2. 剧本拆解分镜', 'desc': '拆解分格画面与台词对白'},
        {'id': 'generate', 'title': '3. 批量渲染出图', 'desc': '提交工作流队列生成高清素材'},
        {'id': 'compose', 'title': '4. 拼版与导出', 'desc': '套用版式合成页面并归档'},
    ])
    spec.setdefault('sample_script', '')
    return spec


def _normalize_page_template(tpl_id: str, raw: dict) -> dict:
    if not isinstance(raw, dict):
        raise ValueError(f'page_template {tpl_id!r} 必须是 JSON 对象')
    ident = str(tpl_id or raw.get('id') or '').strip()
    if not ident:
        raise ValueError('page_template 缺少非空 id')
    spec = copy.deepcopy(raw)
    spec['id'] = ident
    spec.setdefault('name', ident)
    spec.setdefault('category', 'comic')
    spec['canvas_width'] = int(spec.get('canvas_width') or 1200)
    spec['canvas_height'] = int(spec.get('canvas_height') or 1700)
    spec.setdefault('reading_order', 'rtl')
    spec.setdefault('description', '')
    if not isinstance(spec.get('panels'), list) or not spec['panels']:
        spec['panels'] = [{'label': '第1格', 'box': [0.0, 0.0, 1.0, 1.0]}]
    return spec


class ExtensionContext:
    """Sandboxed registration facade passed to Python plugins' `register(ctx)` entrypoint."""

    def __init__(
        self,
        manager: ExtensionManager,
        *,
        plugin_id: str,
        meta: dict[str, Any],
        plugin_path: Path,
    ):
        self._manager = manager
        self.plugin_id = plugin_id
        self.meta = dict(meta)
        self.plugin_path = plugin_path
        self._routers: list[str] = []
        self._mounted_routes: list[Any] = []
        self._mutators: list[str] = []
        self._hooks: list[tuple[str, Callable]] = []
        self._declarative_ops: list[tuple[str, tuple]] = []

    @property
    def root_dir(self) -> Path:
        return self._manager.root_dir

    @property
    def data_dir(self) -> Path:
        return self._manager.data_dir

    def get_db(self):
        return self._manager.get_db()

    def get_settings(self) -> dict:
        return self._manager.get_settings()

    def emit_sse(self, event: str, payload: Any = None) -> None:
        self._manager.emit_sse(event, payload)

    def include_router(self, router: APIRouter, prefix: str | None = None, **kwargs) -> str:
        """Mount a FastAPI APIRouter onto the application (defaulting to `/api/ext/<plugin_id>`)."""
        router_prefix = getattr(router, 'prefix', '') or ''
        if prefix is None:
            effective_prefix = '' if router_prefix.startswith('/') else f'/api/ext/{self.plugin_id}'
        elif prefix == '':
            effective_prefix = ''
        elif prefix.startswith('/'):
            effective_prefix = prefix.rstrip('/')
        else:
            effective_prefix = f'/api/ext/{prefix.strip("/")}'

        added_routes = self._manager._mount_plugin_router(router, prefix=effective_prefix, **kwargs)
        self._mounted_routes.extend(added_routes)
        display_prefix = (effective_prefix + router_prefix) or '/'
        self._routers.append(display_prefix)
        return display_prefix

    def register_workflow_mutator(
        self,
        name: str,
        fn: Callable,
        *,
        priority: int = 100,
        description: str = '',
    ) -> None:
        if not callable(fn):
            raise TypeError(f'Workflow mutator {name!r} 必须是可调用函数')
        clean_name = str(name or '').strip()
        if not clean_name:
            raise ValueError('Workflow mutator 名称不能为空')
        self._manager._register_mutator(
            clean_name,
            fn,
            priority=int(priority),
            description=str(description or ''),
            plugin_id=self.plugin_id,
        )
        self._mutators.append(clean_name)

    def register_loader_mapping(self, class_type: str, input_field: str, model_kind: str) -> None:
        ct = str(class_type or '').strip()
        fld = str(input_field or '').strip()
        knd = str(model_kind or '').strip()
        if not (ct and fld and knd):
            raise ValueError('loader_mapping 需要非空 class_type、input_field 与 model_kind')
        self._manager._apply_loader_mapping(ct, fld, knd, source=f'plugin:{self.plugin_id}')
        self._declarative_ops.append(('loader_mapping', (ct, fld, knd, f'plugin:{self.plugin_id}')))

    def register_catalog_item(self, item: dict) -> dict:
        norm = _normalize_catalog_item(item)
        self._manager._apply_catalog_item(norm)
        self._declarative_ops.append(('catalog_item', (norm,)))
        return norm

    def register_model_pack(self, pack_id: str, pack: dict) -> dict:
        norm = _normalize_model_pack(pack_id, pack)
        self._manager._apply_model_pack(norm['id'], norm)
        self._declarative_ops.append(('model_pack', (norm['id'], norm)))
        return norm

    def register_studio_blueprint(self, bp_id: str, spec: dict) -> dict:
        norm = _normalize_studio_blueprint(bp_id, spec)
        self._manager._apply_studio_blueprint(norm['id'], norm)
        self._declarative_ops.append(('studio_blueprint', (norm['id'], norm)))
        return norm

    def register_page_template(self, tpl_id: str, spec: dict) -> dict:
        norm = _normalize_page_template(tpl_id, spec)
        self._manager._apply_page_template(norm['id'], norm)
        self._declarative_ops.append(('page_template', (norm['id'], norm)))
        return norm

    def on(self, event_name: str, callback: Callable) -> None:
        ev = str(event_name or '').strip()
        if not ev:
            raise ValueError('event_name 不能为空')
        if not callable(callback):
            raise TypeError(f'Hook {ev!r} 回调必须是可调用函数')
        self._manager._register_hook(ev, callback, plugin_id=self.plugin_id)
        self._hooks.append((ev, callback))

    def _rollback(self) -> None:
        """Undo partial registrations when a broken plugin raises during `register(ctx)`."""
        self._manager._unmount_routes(self._mounted_routes)
        self._mounted_routes.clear()
        for mut_name in self._mutators:
            self._manager._unregister_mutator(mut_name)
        self._mutators.clear()
        for ev, cb in self._hooks:
            self._manager._unregister_hook(ev, cb)
        self._hooks.clear()
        self._declarative_ops.clear()


class ExtensionManager:
    """Central coordinator for declarative JSON manifests and Python plugins."""

    def __init__(
        self,
        *,
        app: FastAPI | None = None,
        root_dir: Path | str | None = None,
        data_dir: Path | str | None = None,
        get_root: Callable[[], Path] | None = None,
        get_data: Callable[[], Path] | None = None,
        get_workflows: Callable[[], Any] | None = None,
        get_db: Callable[[], Any] | None = None,
        get_settings: Callable[[], dict] | None = None,
        emit_sse: Callable[[str, Any], Any] | None = None,
    ):
        self.app = app
        self._static_root = Path(root_dir) if root_dir is not None else None
        self._static_data = Path(data_dir) if data_dir is not None else None
        self._get_root = get_root
        self._get_data = get_data
        self._get_workflows = get_workflows
        self._get_db = get_db
        self._get_settings = get_settings
        self._emit_sse = emit_sse

        self.manifests: list[dict[str, Any]] = []
        self.plugins: list[dict[str, Any]] = []
        self._manifest_errors: list[dict[str, Any]] = []
        self._plugin_errors: list[dict[str, Any]] = []
        self._hook_errors: list[dict[str, Any]] = []

        self._hooks: dict[str, list[tuple[str, Callable]]] = {}
        self._mounted_plugin_routes: list[Any] = []
        self._plugin_declarative_ops: list[tuple[str, tuple]] = []
        self._mutators_meta: dict[str, dict[str, Any]] = {}
        self._custom_loader_mappings: list[dict[str, str]] = []
        self._background_hook_tasks: set[asyncio.Task] = set()

        # Non-intrusive fallback tracking if target domain modules don't expose clear_* helpers
        self._fallback_catalog_ids: set[str] = set()
        self._fallback_pack_ids: set[str] = set()
        self._fallback_loader_originals: dict[tuple[str, str], str | None] = {}
        self._fallback_blueprint_ids: set[str] = set()
        self._fallback_template_ids: set[str] = set()

    @property
    def root_dir(self) -> Path:
        if self._get_root is not None:
            return Path(self._get_root())
        if self._static_root is not None:
            return self._static_root
        return Path(os.environ.get('DRAWING_ROOT', str(Path(__file__).resolve().parent.parent)))

    @property
    def data_dir(self) -> Path:
        if self._get_data is not None:
            return Path(self._get_data())
        if self._static_data is not None:
            return self._static_data
        return Path(os.environ.get('DRAWING_DATA', str(self.root_dir / 'data')))

    @property
    def workflows_store(self):
        return self._get_workflows() if self._get_workflows is not None else None

    @property
    def python_plugins_enabled(self) -> bool:
        return is_python_plugins_enabled()

    @property
    def extension_dirs(self) -> list[Path]:
        return _dedupe_paths([self.root_dir / 'extensions', self.data_dir / 'extensions'])

    @property
    def plugin_dirs(self) -> list[Path]:
        return _dedupe_paths([self.root_dir / 'plugins', self.data_dir / 'plugins'])

    def get_db(self):
        return self._get_db() if self._get_db is not None else None

    def get_settings(self) -> dict:
        return (self._get_settings() or {}) if self._get_settings is not None else {}

    def emit_sse(self, event: str, payload: Any = None) -> None:
        if self._emit_sse is not None:
            self._emit_sse(event, payload)

    # --- Router mounting (preserving catch-all StaticFiles `/` at the tail) ---

    def _mount_plugin_router(self, router: APIRouter, *, prefix: str = '', **kwargs) -> list[Any]:
        if self.app is None:
            return []
        routes_list = self.app.router.routes
        trailing_mounts: list[Any] = []
        while routes_list and isinstance(routes_list[-1], Mount) and (
            getattr(routes_list[-1], 'name', None) == 'web' or getattr(routes_list[-1], 'path', None) in {'', '/'}
        ):
            trailing_mounts.append(routes_list.pop())
        before = len(routes_list)
        try:
            self.app.include_router(router, prefix=prefix, **kwargs)
            added = list(routes_list[before:])
            self._mounted_plugin_routes.extend(added)
            return added
        finally:
            while trailing_mounts:
                routes_list.append(trailing_mounts.pop())

    def _unmount_routes(self, target_routes: list[Any]) -> None:
        if self.app is None or not target_routes:
            return
        remove_ids = {id(r) for r in target_routes}
        self.app.router.routes[:] = [r for r in self.app.router.routes if id(r) not in remove_ids]
        self._mounted_plugin_routes[:] = [r for r in self._mounted_plugin_routes if id(r) not in remove_ids]

    # --- Underlying Domain Registry Bridges ---

    def _apply_catalog_item(self, item: dict, *, notify: bool = True) -> None:
        from . import model_catalog
        reg_fn = getattr(model_catalog, 'register_catalog_item', None)
        if callable(reg_fn):
            reg_fn(copy.deepcopy(item))
        else:
            models_list = getattr(model_catalog, 'CATALOG_MODELS', None)
            if isinstance(models_list, list):
                models_list[:] = [m for m in models_list if m.get('id') != item['id']]
                models_list.append(copy.deepcopy(item))
                self._fallback_catalog_ids.add(item['id'])
            by_id = getattr(model_catalog, '_BY_ID', None)
            if isinstance(by_id, dict):
                by_id[item['id']] = copy.deepcopy(item)
            by_fn = getattr(model_catalog, '_BY_FILENAME', None)
            if isinstance(by_fn, dict):
                by_fn[item['filename']] = copy.deepcopy(item)
        if notify:
            self.notify_hook_sync('model_registered', copy.deepcopy(item))

    def _apply_model_pack(self, pack_id: str, pack: dict) -> None:
        from . import model_catalog
        reg_fn = getattr(model_catalog, 'register_model_pack', None)
        if callable(reg_fn):
            reg_fn(pack_id, copy.deepcopy(pack))
        else:
            packs_list = getattr(model_catalog, 'MODEL_PACKS', None)
            if isinstance(packs_list, list):
                packs_list[:] = [p for p in packs_list if p.get('id') != pack_id]
                packs_list.append(copy.deepcopy(pack))
                self._fallback_pack_ids.add(pack_id)

    def _apply_loader_mapping(self, class_type: str, input_field: str, kind: str, *, source: str = 'extension') -> None:
        from . import workflows as workflows_mod
        reg_fn = getattr(workflows_mod, 'register_loader_mapping', None)
        if callable(reg_fn):
            reg_fn(class_type, input_field, kind)
        else:
            loaders = getattr(workflows_mod, 'MODEL_LOADERS', None)
            if isinstance(loaders, dict):
                key = (class_type, input_field)
                if key not in self._fallback_loader_originals:
                    self._fallback_loader_originals[key] = (loaders.get(class_type) or {}).get(input_field)
                loaders.setdefault(class_type, {})[input_field] = kind
        self._custom_loader_mappings = [
            m for m in self._custom_loader_mappings
            if not (m['class_type'] == class_type and m['input_field'] == input_field)
        ]
        self._custom_loader_mappings.append({
            'class_type': class_type,
            'input_field': input_field,
            'kind': kind,
            'source': source,
        })

    def _apply_studio_blueprint(self, bp_id: str, spec: dict) -> None:
        from . import creative_studio
        reg_fn = getattr(creative_studio, 'register_studio_blueprint', None)
        if callable(reg_fn):
            reg_fn(bp_id, copy.deepcopy(spec))
        else:
            for attr in ('STUDIO_BLUEPRINTS', 'CREATIVE_PIPELINES'):
                target = getattr(creative_studio, attr, None)
                if isinstance(target, list):
                    target[:] = [b for b in target if b.get('id') != bp_id]
                    target.append(copy.deepcopy(spec))
                    self._fallback_blueprint_ids.add(bp_id)

    def _apply_page_template(self, tpl_id: str, spec: dict) -> None:
        from . import creative_studio
        reg_fn = getattr(creative_studio, 'register_page_template', None)
        if callable(reg_fn):
            reg_fn(tpl_id, copy.deepcopy(spec))
        else:
            templates = getattr(creative_studio, 'PAGE_TEMPLATES', None)
            if isinstance(templates, list):
                templates[:] = [t for t in templates if t.get('id') != tpl_id]
                templates.append(copy.deepcopy(spec))
                self._fallback_template_ids.add(tpl_id)

    def _clear_declarative_registries(self) -> None:
        from . import creative_studio, model_catalog, workflows as workflows_mod

        clear_cat = getattr(model_catalog, 'clear_custom_catalog_extensions', None)
        if callable(clear_cat):
            clear_cat()
        else:
            if self._fallback_catalog_ids:
                models_list = getattr(model_catalog, 'CATALOG_MODELS', None)
                if isinstance(models_list, list):
                    models_list[:] = [m for m in models_list if m.get('id') not in self._fallback_catalog_ids]
                by_id = getattr(model_catalog, '_BY_ID', None)
                if isinstance(by_id, dict):
                    for cid in self._fallback_catalog_ids:
                        by_id.pop(cid, None)
                self._fallback_catalog_ids.clear()
            if self._fallback_pack_ids:
                packs_list = getattr(model_catalog, 'MODEL_PACKS', None)
                if isinstance(packs_list, list):
                    packs_list[:] = [p for p in packs_list if p.get('id') not in self._fallback_pack_ids]
                self._fallback_pack_ids.clear()

        clear_loaders = getattr(workflows_mod, 'clear_custom_loader_mappings', None)
        if callable(clear_loaders):
            clear_loaders()
        elif self._fallback_loader_originals:
            loaders = getattr(workflows_mod, 'MODEL_LOADERS', None)
            if isinstance(loaders, dict):
                for (ct, fld), prev in self._fallback_loader_originals.items():
                    slot = loaders.get(ct)
                    if isinstance(slot, dict):
                        if prev is None:
                            slot.pop(fld, None)
                            if not slot:
                                loaders.pop(ct, None)
                        else:
                            slot[fld] = prev
            self._fallback_loader_originals.clear()

        clear_studio = getattr(creative_studio, 'clear_custom_studio_presets', None)
        if callable(clear_studio):
            clear_studio()
        else:
            if self._fallback_blueprint_ids:
                for attr in ('STUDIO_BLUEPRINTS', 'CREATIVE_PIPELINES'):
                    target = getattr(creative_studio, attr, None)
                    if isinstance(target, list):
                        target[:] = [b for b in target if b.get('id') not in self._fallback_blueprint_ids]
                self._fallback_blueprint_ids.clear()
            if self._fallback_template_ids:
                templates = getattr(creative_studio, 'PAGE_TEMPLATES', None)
                if isinstance(templates, list):
                    templates[:] = [t for t in templates if t.get('id') not in self._fallback_template_ids]
                self._fallback_template_ids.clear()

        self._custom_loader_mappings.clear()

    def _reapply_plugin_declarative_ops(self) -> None:
        for kind, args in self._plugin_declarative_ops:
            if kind == 'catalog_item':
                self._apply_catalog_item(args[0], notify=False)
            elif kind == 'model_pack':
                self._apply_model_pack(args[0], args[1])
            elif kind == 'loader_mapping':
                self._apply_loader_mapping(args[0], args[1], args[2], source=args[3])
            elif kind == 'studio_blueprint':
                self._apply_studio_blueprint(args[0], args[1])
            elif kind == 'page_template':
                self._apply_page_template(args[0], args[1])

    def _register_mutator(
        self,
        name: str,
        fn: Callable,
        *,
        priority: int = 100,
        description: str = '',
        plugin_id: str = '',
    ) -> None:
        from . import workflows as workflows_mod
        reg_fn = getattr(workflows_mod, 'register_workflow_mutator', None)
        if callable(reg_fn):
            reg_fn(name, fn, priority=priority, description=description)
        self._mutators_meta[name] = {
            'name': name,
            'priority': priority,
            'description': description,
            'plugin_id': plugin_id,
        }

    def _unregister_mutator(self, name: str) -> None:
        from . import workflows as workflows_mod
        unreg_fn = getattr(workflows_mod, 'unregister_workflow_mutator', None)
        if callable(unreg_fn):
            unreg_fn(name)
        self._mutators_meta.pop(name, None)

    def _register_hook(self, event_name: str, callback: Callable, *, plugin_id: str) -> None:
        self._hooks.setdefault(event_name, []).append((plugin_id, callback))

    def _unregister_hook(self, event_name: str, callback: Callable) -> None:
        entries = self._hooks.get(event_name)
        if entries:
            self._hooks[event_name] = [(pid, cb) for pid, cb in entries if cb is not callback]

    # --- Lifecycle Hooks ---

    async def emit_hook(self, event_name: str, payload: Any = None) -> list[Any]:
        """Invoke all listeners for `event_name`, isolating any plugin exception."""
        results: list[Any] = []
        for plugin_id, callback in list(self._hooks.get(event_name) or ()):
            try:
                out = callback(payload)
                if inspect.isawaitable(out):
                    out = await out
                results.append(out)
            except Exception as exc:
                log.exception('Extension hook %r in plugin %r failed: %s', event_name, plugin_id, exc)
                self._hook_errors.append({
                    'kind': 'hook',
                    'id': plugin_id,
                    'event': event_name,
                    'error': str(exc),
                })
        return results

    def notify_hook_sync(self, event_name: str, payload: Any = None) -> None:
        """Fire a hook from synchronous code (`emit`, sync catalog load) without blocking or crashing."""
        listeners = list(self._hooks.get(event_name) or ())
        if not listeners:
            return
        try:
            loop = asyncio.get_running_loop()
        except RuntimeError:
            loop = None

        for plugin_id, callback in listeners:
            try:
                if inspect.iscoroutinefunction(callback):
                    if loop is not None:
                        self._schedule_async_hook(loop, plugin_id, event_name, callback(payload))
                    continue
                out = callback(payload)
                if inspect.isawaitable(out):
                    if loop is not None:
                        self._schedule_async_hook(loop, plugin_id, event_name, out)
                    elif inspect.iscoroutine(out):
                        out.close()
            except Exception as exc:
                log.exception('Sync extension hook %r in plugin %r failed: %s', event_name, plugin_id, exc)
                self._hook_errors.append({
                    'kind': 'hook',
                    'id': plugin_id,
                    'event': event_name,
                    'error': str(exc),
                })

    def _schedule_async_hook(self, loop: asyncio.AbstractEventLoop, plugin_id: str, event_name: str, coro) -> None:
        async def _runner():
            try:
                await coro
            except Exception as exc:
                log.exception('Async extension hook %r in plugin %r failed: %s', event_name, plugin_id, exc)
                self._hook_errors.append({
                    'kind': 'hook',
                    'id': plugin_id,
                    'event': event_name,
                    'error': str(exc),
                })

        task = loop.create_task(_runner())
        self._background_hook_tasks.add(task)
        task.add_done_callback(self._background_hook_tasks.discard)

    # --- Declarative JSON Manifest Discovery & Reload ---

    def _sync_manifest_workflow(self, wf_entry: dict | str, manifest_path: Path) -> bool:
        wf_store = self.workflows_store
        if wf_store is None:
            return False
        if isinstance(wf_entry, str):
            rel = wf_entry.strip()
            if not rel:
                raise ValueError('workflow 相对路径不能为空')
            base_dir = manifest_path.parent.resolve()
            resolved = (base_dir / rel).resolve()
            allowed_roots = {base_dir, self.root_dir.resolve(), self.data_dir.resolve()}
            if not any(resolved == r or r in resolved.parents for r in allowed_roots):
                raise ValueError(f'workflow 路径越界: {rel}')
            if not resolved.is_file():
                raise ValueError(f'找不到扩展工作流文件: {rel}')
            wf_doc = json.loads(resolved.read_text(encoding='utf-8'))
            if not isinstance(wf_doc, dict):
                raise ValueError(f'扩展工作流 {rel} 顶层必须是 JSON 对象')
            wf_doc.setdefault('id', resolved.stem)
        elif isinstance(wf_entry, dict):
            wf_doc = copy.deepcopy(wf_entry)
        else:
            raise ValueError('workflows 条目必须是工作流 JSON 对象或相对路径字符串')

        ident = str(wf_doc.get('id') or '').strip()
        if not ident:
            raise ValueError('扩展工作流缺少非空 id')

        target_file = wf_store._file(ident) if hasattr(wf_store, '_file') else (Path(wf_store.directory) / f'{ident}.json')
        existing = wf_store.get(ident) if hasattr(wf_store, 'get') else None
        if target_file.exists() or (isinstance(existing, dict) and existing.get('builtin')):
            # Never overwrite existing user edits or builtin workflows
            return False

        wf_store.save(wf_doc)
        return True

    def load_manifests(self) -> dict[str, Any]:
        """Scan `extensions/*.json` across root & data dirs and apply declarative contributions."""
        self._clear_declarative_registries()
        self._reapply_plugin_declarative_ops()
        self.manifests = []
        self._manifest_errors = []

        for ext_dir in self.extension_dirs:
            if not ext_dir.is_dir():
                continue
            for path in sorted(ext_dir.glob('*.json')):
                if path.name.startswith(('.', '_')):
                    continue
                try:
                    raw = json.loads(path.read_text(encoding='utf-8'))
                    if not isinstance(raw, dict):
                        raise ValueError('扩展清单 JSON 顶层须为对象')
                except Exception as exc:
                    log.warning('Failed to parse extension manifest %s: %s', path, exc)
                    self._manifest_errors.append({
                        'kind': 'manifest',
                        'id': path.stem,
                        'source': str(path),
                        'error': str(exc),
                    })
                    continue

                manifest_id = str(raw.get('id') or path.stem).strip() or path.stem
                meta_summary = {
                    'id': manifest_id,
                    'name': str(raw.get('name') or manifest_id).strip(),
                    'version': str(raw.get('version') or '1.0.0').strip(),
                    'description': str(raw.get('description') or '').strip(),
                    'author': str(raw.get('author') or '').strip(),
                    'enabled': bool(raw.get('enabled', True)),
                    'loaded': False,
                    'path': str(path),
                    'counts': {
                        'catalog_items': 0,
                        'model_packs': 0,
                        'loader_mappings': 0,
                        'studio_blueprints': 0,
                        'page_templates': 0,
                        'workflows': 0,
                    },
                }
                if not meta_summary['enabled']:
                    self.manifests.append(meta_summary)
                    continue

                manifest_had_error = False

                def _record_err(section: str, err: Exception):
                    nonlocal manifest_had_error
                    manifest_had_error = True
                    log.warning('Extension manifest %s (%s) error: %s', manifest_id, section, err)
                    self._manifest_errors.append({
                        'kind': 'manifest',
                        'id': manifest_id,
                        'section': section,
                        'source': str(path),
                        'error': str(err),
                    })

                # 1. catalog_items
                raw_items = raw.get('catalog_items')
                if raw_items is not None:
                    if not isinstance(raw_items, list):
                        _record_err('catalog_items', ValueError('catalog_items 必须是数组'))
                    else:
                        for item in raw_items:
                            try:
                                norm_item = _normalize_catalog_item(item)
                                self._apply_catalog_item(norm_item)
                                meta_summary['counts']['catalog_items'] += 1
                            except Exception as exc:
                                _record_err('catalog_items', exc)

                # 2. model_packs
                raw_packs = raw.get('model_packs')
                if raw_packs is not None:
                    pack_iter = (
                        raw_packs.items()
                        if isinstance(raw_packs, dict)
                        else [(p.get('id') if isinstance(p, dict) else '', p) for p in raw_packs]
                        if isinstance(raw_packs, list)
                        else None
                    )
                    if pack_iter is None:
                        _record_err('model_packs', ValueError('model_packs 必须是对象或数组'))
                    else:
                        for pid, pspec in pack_iter:
                            try:
                                norm_pack = _normalize_model_pack(str(pid or ''), pspec)
                                self._apply_model_pack(norm_pack['id'], norm_pack)
                                meta_summary['counts']['model_packs'] += 1
                            except Exception as exc:
                                _record_err('model_packs', exc)

                # 3. loader_mappings
                raw_loaders = raw.get('loader_mappings')
                if raw_loaders is not None:
                    if isinstance(raw_loaders, dict):
                        for ct, fields in raw_loaders.items():
                            if not isinstance(fields, dict):
                                _record_err('loader_mappings', ValueError(f'{ct} 映射必须是对象'))
                                continue
                            for fld, knd in fields.items():
                                try:
                                    self._apply_loader_mapping(str(ct), str(fld), str(knd), source=manifest_id)
                                    meta_summary['counts']['loader_mappings'] += 1
                                except Exception as exc:
                                    _record_err('loader_mappings', exc)
                    elif isinstance(raw_loaders, list):
                        for entry in raw_loaders:
                            try:
                                if not isinstance(entry, dict):
                                    raise ValueError('loader_mappings 条目必须是对象')
                                ct = str(entry.get('class_type') or '').strip()
                                fld = str(entry.get('input_field') or entry.get('field') or '').strip()
                                knd = str(entry.get('kind') or entry.get('model_kind') or '').strip()
                                if not (ct and fld and knd):
                                    raise ValueError('loader_mappings 条目需包含 class_type、input_field、kind')
                                self._apply_loader_mapping(ct, fld, knd, source=manifest_id)
                                meta_summary['counts']['loader_mappings'] += 1
                            except Exception as exc:
                                _record_err('loader_mappings', exc)
                    else:
                        _record_err('loader_mappings', ValueError('loader_mappings 必须是数组或对象'))

                # 4. studio_blueprints & page_templates
                raw_bps = raw.get('studio_blueprints')
                if raw_bps is not None:
                    bp_iter = (
                        raw_bps.items()
                        if isinstance(raw_bps, dict)
                        else [(b.get('id') if isinstance(b, dict) else '', b) for b in raw_bps]
                        if isinstance(raw_bps, list)
                        else None
                    )
                    if bp_iter is None:
                        _record_err('studio_blueprints', ValueError('studio_blueprints 必须是对象或数组'))
                    else:
                        for bid, bspec in bp_iter:
                            try:
                                norm_bp = _normalize_studio_blueprint(str(bid or ''), bspec)
                                self._apply_studio_blueprint(norm_bp['id'], norm_bp)
                                meta_summary['counts']['studio_blueprints'] += 1
                            except Exception as exc:
                                _record_err('studio_blueprints', exc)

                raw_tpls = raw.get('page_templates')
                if raw_tpls is not None:
                    tpl_iter = (
                        raw_tpls.items()
                        if isinstance(raw_tpls, dict)
                        else [(t.get('id') if isinstance(t, dict) else '', t) for t in raw_tpls]
                        if isinstance(raw_tpls, list)
                        else None
                    )
                    if tpl_iter is None:
                        _record_err('page_templates', ValueError('page_templates 必须是对象或数组'))
                    else:
                        for tid, tspec in tpl_iter:
                            try:
                                norm_tpl = _normalize_page_template(str(tid or ''), tspec)
                                self._apply_page_template(norm_tpl['id'], norm_tpl)
                                meta_summary['counts']['page_templates'] += 1
                            except Exception as exc:
                                _record_err('page_templates', exc)

                # 5. workflows
                raw_wfs = raw.get('workflows')
                if raw_wfs is not None:
                    if not isinstance(raw_wfs, list):
                        _record_err('workflows', ValueError('workflows 必须是数组'))
                    else:
                        for wf_entry in raw_wfs:
                            try:
                                self._sync_manifest_workflow(wf_entry, path)
                                meta_summary['counts']['workflows'] += 1
                            except Exception as exc:
                                _record_err('workflows', exc)

                meta_summary['loaded'] = not manifest_had_error or any(meta_summary['counts'].values())
                self.manifests.append(meta_summary)

        return self.summary()

    def reload_manifests(self) -> dict[str, Any]:
        """Re-scan declarative JSON manifests on demand (`POST /api/extensions/reload`)."""
        return self.load_manifests()

    # --- Python Plugin Discovery & Loading ---

    def _discover_plugin_files(self) -> list[Path]:
        candidates: list[Path] = []
        for p_dir in self.plugin_dirs:
            if not p_dir.is_dir():
                continue
            for entry in sorted(p_dir.iterdir(), key=lambda p: p.name):
                if entry.name.startswith(('_', '.')):
                    continue
                if entry.is_file() and entry.suffix == '.py':
                    candidates.append(entry)
                elif entry.is_dir():
                    pkg_entry = entry / 'plugin.py'
                    if pkg_entry.is_file():
                        candidates.append(pkg_entry)
        return candidates

    def _unload_python_plugins(self) -> None:
        self._unmount_routes(list(self._mounted_plugin_routes))
        for mut_name in list(self._mutators_meta):
            self._unregister_mutator(mut_name)
        self._hooks.clear()
        self._plugin_declarative_ops.clear()
        self.plugins = []
        self._plugin_errors = []
        self._hook_errors = []

    def _import_plugin_module(self, plugin_path: Path):
        digest = hashlib.sha1(str(plugin_path.resolve()).encode('utf-8')).hexdigest()[:10]
        slug = (plugin_path.parent.name if plugin_path.name == 'plugin.py' else plugin_path.stem).replace('-', '_')
        mod_name = f'_drawing_studio_plugin_{slug}_{digest}'
        spec = importlib.util.spec_from_file_location(mod_name, plugin_path)
        if spec is None or spec.loader is None:
            raise ImportError(f'无法创建插件模块加载器: {plugin_path}')
        module = importlib.util.module_from_spec(spec)
        sys.modules[mod_name] = module
        try:
            spec.loader.exec_module(module)
        except Exception:
            sys.modules.pop(mod_name, None)
            raise
        return module

    async def load_python_plugins_async(self) -> list[dict[str, Any]]:
        self._unload_python_plugins()
        if not self.python_plugins_enabled:
            return self.plugins

        for plugin_path in self._discover_plugin_files():
            default_id = plugin_path.parent.name if plugin_path.name == 'plugin.py' else plugin_path.stem
            try:
                module = self._import_plugin_module(plugin_path)
                raw_meta = getattr(module, 'PLUGIN_META', None) or {}
                if not isinstance(raw_meta, dict):
                    raise ValueError('PLUGIN_META 必须是字典对象')
                plugin_id = str(raw_meta.get('id') or default_id).strip() or default_id
                plugin_meta = {
                    'id': plugin_id,
                    'name': str(raw_meta.get('name') or plugin_id).strip(),
                    'version': str(raw_meta.get('version') or '1.0.0').strip(),
                    'description': str(raw_meta.get('description') or '').strip(),
                    'author': str(raw_meta.get('author') or '').strip(),
                }
                if raw_meta.get('enabled') is False:
                    self.plugins.append({
                        **plugin_meta,
                        'enabled': False,
                        'loaded': False,
                        'path': str(plugin_path),
                        'routers': [],
                        'hooks': [],
                        'mutators': [],
                    })
                    continue

                register_fn = getattr(module, 'register', None)
                if not callable(register_fn):
                    raise ValueError('Python 插件必须定义可调用的 register(ctx) 函数')

                ctx = ExtensionContext(self, plugin_id=plugin_id, meta=plugin_meta, plugin_path=plugin_path)
                try:
                    out = register_fn(ctx)
                    if inspect.isawaitable(out):
                        await out
                except Exception:
                    ctx._rollback()
                    raise

                self._plugin_declarative_ops.extend(ctx._declarative_ops)
                self.plugins.append({
                    **plugin_meta,
                    'enabled': True,
                    'loaded': True,
                    'path': str(plugin_path),
                    'routers': list(ctx._routers),
                    'hooks': [ev for ev, _ in ctx._hooks],
                    'mutators': list(ctx._mutators),
                })
            except Exception as exc:
                log.exception('Failed to load Python plugin %s: %s', plugin_path, exc)
                self._plugin_errors.append({
                    'kind': 'plugin',
                    'id': default_id,
                    'source': str(plugin_path),
                    'error': str(exc),
                })

        return self.plugins

    def load_python_plugins(self) -> list[dict[str, Any]]:
        """Synchronous convenience wrapper for unit tests outside an active event loop."""
        return asyncio.run(self.load_python_plugins_async())

    # --- Full Lifecycle Startup / Shutdown / Introspection ---

    async def startup(self) -> dict[str, Any]:
        """Initialize Python plugins and declarative JSON manifests, then fire `'startup'` hook."""
        await self.load_python_plugins_async()
        self.load_manifests()
        await self.emit_hook('startup', {
            'root_dir': str(self.root_dir),
            'data_dir': str(self.data_dir),
        })
        return self.summary()

    async def shutdown(self) -> None:
        """Fire `'shutdown'` hook, await background hook tasks, and clean up dynamic plugin state."""
        await self.emit_hook('shutdown', {})
        if self._background_hook_tasks:
            await asyncio.gather(*tuple(self._background_hook_tasks), return_exceptions=True)
        self._unload_python_plugins()
        self._clear_declarative_registries()

    def summary(self) -> dict[str, Any]:
        from . import workflows as workflows_mod

        list_mut_fn = getattr(workflows_mod, 'list_workflow_mutators', None)
        if callable(list_mut_fn):
            mutators = []
            for item in list_mut_fn():
                entry = dict(item)
                meta = self._mutators_meta.get(entry.get('name', ''))
                if meta and meta.get('plugin_id') and 'plugin_id' not in entry:
                    entry['plugin_id'] = meta['plugin_id']
                mutators.append(entry)
        else:
            mutators = sorted(self._mutators_meta.values(), key=lambda m: (m['priority'], m['name']))

        list_loaders_fn = getattr(workflows_mod, 'list_loader_mappings', None)
        if callable(list_loaders_fn):
            loader_mappings = list_loaders_fn()
        else:
            loader_mappings = list(self._custom_loader_mappings)

        return {
            'ok': True,
            'python_plugins_enabled': self.python_plugins_enabled,
            'extension_dirs': [str(p) for p in self.extension_dirs],
            'plugin_dirs': [str(p) for p in self.plugin_dirs],
            'manifests': copy.deepcopy(self.manifests),
            'plugins': copy.deepcopy(self.plugins),
            'workflow_mutators': mutators,
            'loader_mappings': loader_mappings,
            'errors': [
                *copy.deepcopy(self._manifest_errors),
                *copy.deepcopy(self._plugin_errors),
                *copy.deepcopy(self._hook_errors),
            ],
        }
