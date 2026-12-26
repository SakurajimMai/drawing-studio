"""Native ComfyUI workflows, declarative `ui_schema`, and pluggable graph build facade.

Decomposed into single-responsibility modules under `backend.workflow_engine` while
re-exporting 100% of public symbols and helpers for full backward compatibility.
"""
from __future__ import annotations

import copy
import hashlib
import json
import math
import os
from pathlib import Path
import secrets
import tempfile

from .workflow_engine import (  # noqa: F401
    ALLOWED_UI_SCHEMA_TYPES, BUILTIN_WORKFLOWS, BUILTINS, H3_VIDEO_NODES, MODEL_LOADERS,
    SEEDVR2_ATTENTION_MODES, SEEDVR2_COLOR_CORRECTIONS, SEEDVR2_DEFAULT_DIT, SEEDVR2_DEFAULT_VAE,
    SEEDVR2_MODELS, SEEDVR2_PARAM_KEYS, SEEDVR2_PRESETS, STANDARD_WORKFLOW_MAPPING_KEYS,
    WorkflowError, _builtin, _dynamic_option_inputs, _find_input_spec, _get, _path,
    _scale_baked_dual_areas, _snap8, _targets, _trace_latent_scale, adapt_save_video,
    adapt_seedvr2, apply_build_regions, apply_h3_frame_interp, apply_regional_conditioning,
    apply_registered_mutators, apply_ui_schema_params, apply_workflow_loras,
    build_builtin_workflow, clear_custom_loader_mappings, clear_workflow_mutators,
    coerce_ui_schema_value, combo_choices, compose_ai_refinement, compute_keyframe_indices,
    finalize_h3_graph, get_loader_mappings, infer_workflow_ui_schema, list_loader_mappings,
    list_workflow_mutators, normalize_h3_and_video_build_params, normalize_seedvr2_params,
    normalize_workflow_regions, now, parse_continue_frames, parse_frame_interp, parse_video_crf,
    register_loader_mapping, register_workflow_mutator, ui_to_api, unregister_workflow_mutator,
)


class WorkflowStore:
    """Persistent store and compiler for built-in, bundled, and user/plugin ComfyUI workflows."""

    _builtin = staticmethod(build_builtin_workflow)

    def __init__(self, data_dir):
        self.data_dir = Path(data_dir)
        self.directory = self.data_dir / "workflows"
        self.directory.mkdir(parents=True, exist_ok=True)

    def _file(self, ident) -> Path:
        ident = str(ident)
        if not ident or any(c not in "abcdefghijklmnopqrstuvwxyzABCDEFGHIJKLMNOPQRSTUVWXYZ0123456789_-" for c in ident):
            raise WorkflowError("工作流 ID 只能包含字母、数字、下划线和短横线")
        return self.directory / f"{ident}.json"

    @staticmethod
    def _with_ui_schema(record: dict | None) -> dict | None:
        if isinstance(record, dict):
            record["ui_schema"] = infer_workflow_ui_schema(record)
        return record

    def list(self) -> list[dict]:
        records = {ident: self.get(ident) for ident, _, _ in BUILTINS}
        for path in sorted(self.directory.glob("*.json")):
            record = self._with_ui_schema(json.loads(path.read_text("utf-8")))
            records[record["id"]] = record
        return list(records.values())

    def get(self, ident) -> dict | None:
        path = self._file(ident)
        if path.exists():
            return self._with_ui_schema(json.loads(path.read_text("utf-8")))
        for key, name, mode in BUILTINS:
            if key == ident:
                dep = (
                    "ComfyUI-SeedVR2_VideoUpscaler" if mode in ("seedvr2", "video_seedvr2")
                    else "ComfyUI-SUPIR" if mode == "supir" else None
                )
                return {
                    "id": key, "name": name, "mode": mode, "builtin": True, "version": 1,
                    "requires_import": mode == "supir", "dependency": dep, "ui_schema": [],
                }
        return None

    def save(self, record: dict, *, object_info=None, widget_names=None) -> dict:
        record = copy.deepcopy(record)
        record.setdefault("id", secrets.token_hex(8))
        path = self._file(record["id"])
        previous = self.get(record["id"])
        raw = record.get("workflow", record.get("prompt"))
        if isinstance(raw, str):
            raw = json.loads(raw)
        if not isinstance(raw, dict):
            raise WorkflowError("请提供原生 API 工作流 JSON 或 UI workflow JSON")
        record["source_workflow"] = copy.deepcopy(raw)
        if "nodes" in raw:
            raw = ui_to_api(raw, object_info or record.get("object_info"), widget_names or record.get("widget_names"))
        elif "prompt" in raw and isinstance(raw["prompt"], dict):
            raw = raw["prompt"]
        record["workflow"] = self._validate(raw)
        record.setdefault("mapping", {})
        for field, target in record["mapping"].items():
            for node, name in _targets(target):
                if node not in raw or name not in raw[node]["inputs"]:
                    raise WorkflowError(f"字段 {field} 映射不存在: {node}.{name}")
        for item in record.get("ui_schema") or []:
            if isinstance(item, dict) and item.get("target") is not None:
                for node, name in _targets(item["target"]):
                    if node not in raw or name not in raw[node]["inputs"]:
                        raise WorkflowError(f"ui_schema 字段 {item.get('key')} 目标不存在: {node}.{name}")
        record.update(builtin=False, version=(previous or {}).get("version", 0) + 1, updated_at=now())
        fd, temp = tempfile.mkstemp(dir=self.directory, prefix=".workflow-", suffix=".tmp")
        try:
            with os.fdopen(fd, "w", encoding="utf-8") as stream:
                json.dump(record, stream, ensure_ascii=False, indent=2)
            os.replace(temp, path)
        finally:
            if os.path.exists(temp):
                os.unlink(temp)
        return self._with_ui_schema(record)

    def delete(self, ident) -> bool:
        path = self._file(ident)
        if not path.exists():
            return False
        path.unlink()
        return True

    def sync_bundled(self, source_dir=None) -> dict:
        """Incrementally seed bundled workflows/*.json into data/workflows without overwriting user edits."""
        src_dir = (
            Path(source_dir) if source_dir is not None
            else Path(os.environ.get("DRAWING_ROOT", str(Path(__file__).resolve().parent.parent))) / "workflows"
        )
        added, skipped, errors = [], [], []
        if not src_dir.is_dir() or src_dir.resolve() == self.directory.resolve():
            return {"added": added, "skipped": skipped, "errors": errors, "total": 0}
        for path in sorted(src_dir.glob("*.json")):
            try:
                raw_text = path.read_text(encoding="utf-8")
                doc = json.loads(raw_text)
                if not isinstance(doc, dict):
                    raise ValueError("工作流预设 JSON 顶层须为对象")
                ident = str(doc.get("id") or path.stem).strip()
                target = self._file(ident)
            except Exception as exc:
                errors.append({"file": path.name, "error": str(exc)})
                continue
            if target.exists():
                skipped.append(ident)
                continue
            content = raw_text if doc.get("id") == ident else json.dumps({**doc, "id": ident}, ensure_ascii=False, indent=2)
            fd, temp = tempfile.mkstemp(dir=self.directory, prefix=".workflow-sync-", suffix=".tmp")
            try:
                with os.fdopen(fd, "w", encoding="utf-8") as stream:
                    stream.write(content)
                os.replace(temp, target)
            finally:
                if os.path.exists(temp):
                    os.unlink(temp)
            added.append(ident)
        return {"added": added, "skipped": skipped, "errors": errors, "total": len(added) + len(skipped)}

    @staticmethod
    def _validate(prompt: dict) -> dict:
        if not isinstance(prompt, dict) or not prompt:
            raise WorkflowError("API 工作流为空")
        prompt = {str(key): value for key, value in prompt.items()}
        for node_id, node in prompt.items():
            if not isinstance(node, dict) or not isinstance(node.get("class_type"), str) or not isinstance(node.get("inputs"), dict):
                raise WorkflowError(f"节点 {node_id} 不是有效 API 节点")
        return prompt

    def build(self, params: dict, models=None, resolver=None, object_info=None) -> dict:
        """Compile user parameters and workflow definition into an executable ComfyUI API prompt."""
        raw_params = copy.deepcopy(params)
        p = copy.deepcopy(params)
        p.update(p.pop("comfy", {}) or {})
        if p.get("input_image") and not p.get("image"):
            p["image"] = p["input_image"]
        if p.get("sampler_name") and not p.get("sampler"):
            p["sampler"] = p["sampler_name"]
        aliases = {"text2img": "txt2img", "image2image": "img2img", "inpainting": "inpaint", "latent": "hires", "standard": "upscale", "esrgan": "upscale", "video-seedvr2": "video_seedvr2"}
        mode = aliases.get(p.get("mode"), p.get("mode", "txt2img"))
        default_ids = {"txt2img": "sdxl-txt2img", "img2img": "sdxl-img2img", "inpaint": "sdxl-inpaint", "hires": "sdxl-hires", "upscale": "esrgan", "seedvr2": "seedvr2", "video_seedvr2": "video-seedvr2", "supir": "supir"}
        ident = p.get("workflow_id") or p.get("workflow") or default_ids.get(mode, mode)
        if isinstance(ident, dict):
            raise WorkflowError("自定义工作流请先保存，再用 workflow_id 引用")
        record = self.get(ident)
        if not record:
            raise WorkflowError(f"找不到工作流 {ident}")
        p["mode"] = record.get("mode", mode)
        if p.get("size") and p["size"] != "auto":
            try:
                width, height = str(p["size"]).lower().split("x")
                p.setdefault("width", int(width))
                p.setdefault("height", int(height))
            except ValueError as exc:
                raise WorkflowError("size 应为 1024x1024 形式") from exc

        h3_info = normalize_h3_and_video_build_params(p, record)
        if isinstance(p.get("upscale"), dict):
            up = copy.deepcopy(p["upscale"])
            for old, new in (("target_width", "width"), ("target_height", "height")):
                if up.get(old):
                    up.setdefault(new, up[old])
            p["upscale"] = up
        has_seedvr2 = (
            p["mode"] in ("seedvr2", "video_seedvr2")
            or ident in ("seedvr2", "video-seedvr2")
            or any(n.get("class_type") == "SeedVR2VideoUpscaler" for n in (record.get("workflow") or {}).values())
        )
        if p.get("seed") in (None, -1, "-1", ""):
            p["seed"] = secrets.randbits(32 if has_seedvr2 else 63)
        else:
            p["seed"] = int(p["seed"])
            if p["mode"] in ("seedvr2", "video_seedvr2") or ident in ("seedvr2", "video-seedvr2"):
                p["seed"] = p["seed"] % 4294967295
        if "n" in p:
            p["batch_size"] = p["n"]
        if "shift" in p:
            raw_shift = p.get("shift")
            if raw_shift in (None, ""):
                p.pop("shift", None)
            elif isinstance(raw_shift, bool):
                raise WorkflowError("Shift 须为 0 到 100 之间的数字")
            else:
                try:
                    shift_val = float(raw_shift)
                except (TypeError, ValueError) as exc:
                    raise WorkflowError("Shift 须为 0 到 100 之间的数字") from exc
                if not math.isfinite(shift_val) or shift_val < 0.0 or shift_val > 100.0:
                    raise WorkflowError("Shift 须在 0 到 100 之间")
                p["shift"] = shift_val

        if record.get("workflow"):
            for field, target in record.get("mapping", {}).items():
                if "." in field or (field in p and p[field] is not None):
                    continue
                for node, name in _targets(target):
                    baked = record["workflow"].get(node, {}).get("inputs", {}).get(name)
                    if baked is not None and not isinstance(baked, list):
                        p[field] = copy.deepcopy(baked)
                        break
        for key, value in {"width": 1024, "height": 1024, "steps": 28, "cfg": 5.5, "sampler": "euler", "scheduler": "normal", "prompt": "", "negative_prompt": "", "batch_size": p.get("n", 1), "denoise": 0.65, "loras": []}.items():
            p.setdefault(key, value)

        required: list[dict] = []
        catalog = p.get("model_snapshot", models or [])

        def resolve(ref, kind):
            if not ref:
                raise WorkflowError(f"未选择 {kind} 模型")
            matches = [m for m in catalog if ref in (m.get("id"), m.get("name"), m.get("filename"), m.get("comfy_name"))]
            matches.sort(key=lambda m: (bool(m.get("drive_file_id")), m.get("kind") == kind, m.get("status") in ("ready", "cached")), reverse=True)
            item = matches[0] if matches else (resolver(ref, kind) if resolver else None)
            item = copy.deepcopy(item) if isinstance(item, dict) else {"id": ref, "filename": item or ref, "kind": kind, "unindexed": True}
            name = _path(item.get("comfy_name") or item.get("filename") or item.get("path") or item.get("name"))
            item["comfy_name"] = name
            item.setdefault("kind", kind)
            if item not in required:
                required.append(item)
            return name

        if record.get("workflow"):
            prompt = copy.deepcopy(record["workflow"])
            fields = {**copy.deepcopy(p), **(p.get("fields") or {})}
            sentinel = object()
            for field, target in record.get("mapping", {}).items():
                value = _get(fields, field, sentinel)
                if value is sentinel:
                    continue
                kind = record.get("model_fields", {}).get(field)
                if kind:
                    value = resolve(value, kind)
                for node, name in _targets(target):
                    prompt[node]["inputs"][name] = copy.deepcopy(value)
            apply_ui_schema_params(prompt, record, p, explicit_params=raw_params, resolve_model=resolve)
            if "shift" in p and "shift" not in record.get("mapping", {}):
                for node in prompt.values():
                    if node.get("class_type") == "ModelSamplingAuraFlow" and isinstance(node.get("inputs"), dict) and "shift" in node["inputs"]:
                        node["inputs"]["shift"] = p["shift"]
            for node in prompt.values():
                if node.get("class_type") == "SeedVR2VideoUpscaler" and isinstance(node.get("inputs"), dict):
                    raw_s = node["inputs"].get("seed")
                    if isinstance(raw_s, int) and not isinstance(raw_s, bool):
                        node["inputs"]["seed"] = raw_s % (2 ** 32)
            for node_id, _ in h3_info["h3_nodes"]:
                prompt[node_id]["inputs"].update({key: p[key] for key in ("width", "height", "length")})
            apply_workflow_loras(prompt, p, catalog, resolve)
        else:
            prompt = self._builtin(p, resolve, catalog=catalog)

        apply_build_regions(prompt, p, h3_nodes=h3_info["h3_nodes"])
        compose_ai_refinement(self, prompt, p, ident=ident, required=required, models=models, resolver=resolver)
        if h3_info["h3_nodes"] and parse_frame_interp(p.get("frame_interp")):
            apply_h3_frame_interp(prompt, parse_frame_interp(p.get("frame_interp")))
        for node in prompt.values():
            for field, kind in MODEL_LOADERS.get(node["class_type"], {}).items():
                if isinstance(node["inputs"].get(field), str):
                    node["inputs"][field] = resolve(node["inputs"][field], kind)
        finalize_h3_graph(prompt, p, h3_info)

        prompt = apply_registered_mutators(
            prompt, p,
            {"workflow_id": ident, "workflow": record, "mode": p.get("mode"), "models": catalog, "object_info": object_info, "required_models": required, "resolve_model": resolve},
        )
        prompt = self._validate(prompt)
        for node in prompt.values():
            for field, kind in MODEL_LOADERS.get(node["class_type"], {}).items():
                if isinstance(node["inputs"].get(field), str):
                    node["inputs"][field] = resolve(node["inputs"][field], kind)

        if object_info is not None:
            prompt = adapt_seedvr2(prompt, object_info)
            prompt = adapt_save_video(prompt, object_info, crf=p.get("video_crf", 15))
            missing = sorted({node["class_type"] for node in prompt.values()} - set(object_info))
            if missing:
                raise WorkflowError("ComfyUI 缺少节点: " + ", ".join(missing) + "；请安装对应扩展并重启 ComfyUI，或导入兼容工作流", details={"missing_nodes": missing, "dependency": record.get("dependency")})
            errors = []
            for node_id, node in prompt.items():
                metadata = object_info[node["class_type"]]
                for field in metadata.get("input", {}).get("required", {}):
                    if field not in node["inputs"]:
                        errors.append(f"{node_id}.{field} 缺少必填输入")
                for group in ("required", "optional"):
                    for field, spec in metadata.get("input", {}).get(group, {}).items():
                        value = node["inputs"].get(field)
                        choices = combo_choices(spec)
                        if choices is not None and value is not None and not isinstance(value, list) and value not in choices:
                            errors.append(f"{node_id}.{field}: {value!r} 不在服务器可选项中（模型可能尚未同步或节点版本不同）")
            if errors:
                raise WorkflowError("；".join(errors), details={"invalid_inputs": errors})

        p.update(workflow_id=ident, workflow_version=record["version"], model_snapshot=required)
        output_nodes = [key for key, node in prompt.items() if node["class_type"] in {"SaveImage", "SaveVideo", "SaveAnimatedWEBP", "VHS_VideoCombine"}]
        return {
            "prompt": prompt, "params": p, "workflow_id": ident, "workflow_version": record["version"],
            "required_models": required, "output_nodes": output_nodes,
            "workflow_hash": hashlib.sha256(json.dumps(prompt, sort_keys=True).encode()).hexdigest(),
        }
