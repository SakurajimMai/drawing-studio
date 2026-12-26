"""Declarative workflow `ui_schema` inference, validation, and type-safe parameter application."""
from __future__ import annotations

import copy
import math

from .node_adapters import WorkflowError, _get, _targets

STANDARD_WORKFLOW_MAPPING_KEYS = frozenset({
    "prompt",
    "negative_prompt",
    "seed",
    "steps",
    "cfg",
    "sampler",
    "scheduler",
    "width",
    "height",
    "batch_size",
    "denoise",
    "shift",
    "source_image",
    "mask_image",
    "source_video",
    "video_vae",
    "length",
    "fps",
})

ALLOWED_UI_SCHEMA_TYPES = frozenset({
    "number",
    "slider",
    "select",
    "boolean",
    "text",
    "textarea",
})

_TYPE_ALIASES = {
    "bool": "boolean",
    "switch": "boolean",
    "toggle": "boolean",
    "int": "number",
    "integer": "number",
    "float": "number",
    "range": "slider",
    "enum": "select",
    "combo": "select",
    "dropdown": "select",
    "string": "text",
    "str": "text",
    "multiline": "textarea",
}


def _humanize_key(key: str) -> str:
    cleaned = str(key or "").replace(".", " ").replace("_", " ").replace("-", " ").strip()
    return " ".join(part.capitalize() if part.isascii() else part for part in cleaned.split()) or str(key)


def _normalize_target_repr(target):
    if isinstance(target, str):
        return target.strip()
    if isinstance(target, dict) and "node" in target and "input" in target:
        return f"{target['node']}.{target['input']}"
    if isinstance(target, list):
        return [_normalize_target_repr(t) for t in target]
    return target


def _extract_baked_default(graph: dict, target):
    if not isinstance(graph, dict) or target is None:
        return None
    try:
        for node_id, input_name in _targets(target):
            node = graph.get(str(node_id))
            if not isinstance(node, dict):
                continue
            inputs = node.get("inputs")
            if not isinstance(inputs, dict) or input_name not in inputs:
                continue
            val = inputs[input_name]
            if not isinstance(val, list):
                return copy.deepcopy(val)
    except WorkflowError:
        return None
    return None


def _infer_type_from_value(value, *, has_bounds: bool = False, has_options: bool = False) -> str:
    if has_options:
        return "select"
    if isinstance(value, bool):
        return "boolean"
    if isinstance(value, (int, float)):
        return "slider" if has_bounds else "number"
    return "text"


def _normalize_schema_item(raw_item: dict, *, graph: dict, mapping: dict, inferred: bool = False) -> dict | None:
    if not isinstance(raw_item, dict):
        return None
    key = str(raw_item.get("key") or raw_item.get("name") or "").strip()
    if not key:
        return None

    target = raw_item.get("target") if raw_item.get("target") is not None else mapping.get(key)
    baked = _extract_baked_default(graph, target)
    has_explicit_default = "default" in raw_item and raw_item["default"] is not None
    default_val = copy.deepcopy(raw_item["default"]) if has_explicit_default else baked

    raw_options = raw_item.get("options")
    options = copy.deepcopy(raw_options) if isinstance(raw_options, list) and len(raw_options) > 0 else None
    min_val = raw_item.get("min")
    max_val = raw_item.get("max")
    step_val = raw_item.get("step")

    raw_type = str(raw_item.get("type") or "").strip().lower()
    norm_type = _TYPE_ALIASES.get(raw_type, raw_type)
    if norm_type not in ALLOWED_UI_SCHEMA_TYPES:
        norm_type = _infer_type_from_value(
            default_val,
            has_bounds=(min_val is not None and max_val is not None),
            has_options=(options is not None),
        )

    if default_val is None and not inferred:
        if norm_type == "boolean":
            default_val = False
        elif norm_type in ("number", "slider"):
            default_val = min_val if min_val is not None else 0
        elif norm_type == "select" and options:
            first = options[0]
            default_val = first.get("value") if isinstance(first, dict) and "value" in first else first
        else:
            default_val = ""

    descriptor: dict = {
        "key": key,
        "label": str(raw_item.get("label") or _humanize_key(key)).strip(),
        "type": norm_type,
        "default": default_val,
    }
    if min_val is not None and not isinstance(min_val, bool):
        descriptor["min"] = min_val
    if max_val is not None and not isinstance(max_val, bool):
        descriptor["max"] = max_val
    if step_val is not None and not isinstance(step_val, bool):
        descriptor["step"] = step_val
    if options is not None:
        descriptor["options"] = options
    if raw_item.get("hint"):
        descriptor["hint"] = str(raw_item["hint"]).strip()
    if raw_item.get("group"):
        descriptor["group"] = str(raw_item["group"]).strip()
    if target is not None:
        descriptor["target"] = _normalize_target_repr(target)
    if inferred:
        descriptor["inferred"] = True
    return descriptor


def infer_workflow_ui_schema(workflow_doc: dict | None) -> list[dict]:
    """Build normalized `ui_schema` from explicit declarations plus non-core `mapping` fields."""
    if not isinstance(workflow_doc, dict):
        return []
    graph = workflow_doc.get("workflow") if isinstance(workflow_doc.get("workflow"), dict) else {}
    mapping = workflow_doc.get("mapping") if isinstance(workflow_doc.get("mapping"), dict) else {}
    raw_explicit = workflow_doc.get("ui_schema")
    explicit_list = raw_explicit if isinstance(raw_explicit, list) else []

    normalized: list[dict] = []
    seen_keys: set[str] = set()

    for item in explicit_list:
        desc = _normalize_schema_item(item, graph=graph, mapping=mapping, inferred=False)
        if desc is not None and desc["key"] not in seen_keys:
            seen_keys.add(desc["key"])
            normalized.append(desc)

    for key, target in mapping.items():
        clean_key = str(key or "").strip()
        if not clean_key or clean_key in seen_keys or clean_key in STANDARD_WORKFLOW_MAPPING_KEYS:
            continue
        baked = _extract_baked_default(graph, target)
        if isinstance(baked, bool):
            inferred_type = "boolean"
        elif isinstance(baked, (int, float)):
            inferred_type = "number"
        else:
            inferred_type = "text"
        desc = _normalize_schema_item(
            {
                "key": clean_key,
                "type": inferred_type,
                "default": baked,
                "target": target,
            },
            graph=graph,
            mapping=mapping,
            inferred=True,
        )
        if desc is not None:
            seen_keys.add(clean_key)
            normalized.append(desc)

    return normalized


def coerce_ui_schema_value(item: dict, raw_value):
    """Coerce `raw_value` according to `item['type']`, respecting `min`, `max`, and `options`."""
    key = str(item.get("key") or "param")
    ftype = str(item.get("type") or "text").strip().lower()

    if ftype == "boolean":
        if isinstance(raw_value, bool):
            return raw_value
        if isinstance(raw_value, (int, float)) and not isinstance(raw_value, bool):
            return bool(raw_value)
        if isinstance(raw_value, str):
            low = raw_value.strip().lower()
            if low in ("1", "true", "yes", "on"):
                return True
            if low in ("0", "false", "no", "off", ""):
                return False
            raise WorkflowError(f"扩展参数 {key} 须为布尔值")
        return bool(raw_value)

    if ftype in ("number", "slider"):
        if isinstance(raw_value, bool):
            raise WorkflowError(f"扩展参数 {key} 须为数字")
        try:
            num = float(raw_value)
        except (TypeError, ValueError) as exc:
            raise WorkflowError(f"扩展参数 {key} 须为数字") from exc
        if not math.isfinite(num):
            raise WorkflowError(f"扩展参数 {key} 须为有效有限数字")

        min_val = item.get("min")
        max_val = item.get("max")
        if min_val is not None and not isinstance(min_val, bool):
            num = max(float(min_val), num)
        if max_val is not None and not isinstance(max_val, bool):
            num = min(float(max_val), num)

        default_val = item.get("default")
        step_val = item.get("step")
        has_fractional_spec = any(
            isinstance(v, float) and not v.is_integer()
            for v in (default_val, step_val, min_val, max_val)
            if v is not None and not isinstance(v, bool)
        )
        default_is_float = isinstance(default_val, float)
        if not has_fractional_spec and not default_is_float:
            if step_val is not None and not isinstance(step_val, bool) and float(step_val).is_integer():
                return int(round(num))
            if num.is_integer():
                return int(num)
        return round(float(num), 6)

    if ftype == "select":
        options = item.get("options")
        if isinstance(options, list) and options:
            allowed = [
                opt.get("value") if isinstance(opt, dict) and "value" in opt else opt
                for opt in options
            ]
            if raw_value in allowed:
                return copy.deepcopy(raw_value)
            # Match stringified numeric/bool select choices (e.g. HTML <select> string "2" -> 2)
            raw_str = str(raw_value)
            for candidate in allowed:
                if not isinstance(candidate, bool) and str(candidate) == raw_str:
                    return copy.deepcopy(candidate)
            raise WorkflowError(f"扩展参数 {key} 的值 {raw_value!r} 不在允许选项中")
        return "" if raw_value is None else str(raw_value)

    # text / textarea
    return "" if raw_value is None else str(raw_value)


def _set_nested(target_dict: dict, dotted_key: str, value) -> None:
    parts = str(dotted_key).split(".")
    cur = target_dict
    for k in parts[:-1]:
        nxt = cur.get(k)
        if not isinstance(nxt, dict):
            nxt = {}
            cur[k] = nxt
        cur = nxt
    cur[parts[-1]] = value


def apply_ui_schema_params(
    prompt: dict,
    workflow_doc: dict,
    params: dict,
    *,
    explicit_params: dict | None = None,
    resolve_model=None,
) -> dict:
    """Coerce and write `ui_schema` values from `custom_params`, `params`, or schema `default` into `prompt`."""
    if not isinstance(prompt, dict) or not isinstance(workflow_doc, dict):
        return prompt
    schema = infer_workflow_ui_schema(workflow_doc)
    if not schema:
        return prompt

    mapping = workflow_doc.get("mapping") if isinstance(workflow_doc.get("mapping"), dict) else {}
    model_fields = workflow_doc.get("model_fields") if isinstance(workflow_doc.get("model_fields"), dict) else {}
    p = params if isinstance(params, dict) else {}
    source_p = explicit_params if isinstance(explicit_params, dict) else p

    custom_p = p.get("custom_params") if isinstance(p.get("custom_params"), dict) else None
    source_custom = (
        source_p.get("custom_params")
        if isinstance(source_p.get("custom_params"), dict)
        else custom_p
    )
    source_fields = source_p.get("fields") if isinstance(source_p.get("fields"), dict) else {}
    source_comfy = source_p.get("comfy") if isinstance(source_p.get("comfy"), dict) else {}

    sentinel = object()
    for item in schema:
        key = item["key"]
        target = item.get("target") if item.get("target") is not None else mapping.get(key)
        if target is None:
            continue

        raw_val = sentinel
        from_custom = False
        if isinstance(source_custom, dict):
            cand = source_custom.get(key, _get(source_custom, key, sentinel))
            if cand is not sentinel and cand is not None and not (cand == "" and item["type"] in ("number", "slider", "boolean")):
                raw_val = cand
                from_custom = True

        if raw_val is sentinel:
            for bag in (source_fields, source_comfy, source_p):
                if not isinstance(bag, dict):
                    continue
                cand = bag.get(key, _get(bag, key, sentinel))
                if cand is not sentinel and cand is not None and not (cand == "" and item["type"] in ("number", "slider", "boolean")):
                    raw_val = cand
                    break

        if raw_val is sentinel:
            if item.get("default") is None:
                continue
            raw_val = item["default"]

        coerced = coerce_ui_schema_value(item, raw_val)
        write_val = coerced
        model_kind = model_fields.get(key)
        if model_kind and resolve_model is not None and isinstance(coerced, str) and coerced:
            write_val = resolve_model(coerced, model_kind)

        for node_id, input_name in _targets(target):
            node = prompt.get(str(node_id))
            if isinstance(node, dict) and isinstance(node.get("inputs"), dict):
                node["inputs"][input_name] = copy.deepcopy(write_val)

        if isinstance(params, dict):
            if "." in key:
                _set_nested(params, key, copy.deepcopy(coerced))
            else:
                params[key] = copy.deepcopy(coerced)
            if from_custom and isinstance(custom_p, dict):
                custom_p[key] = copy.deepcopy(coerced)

    return prompt
