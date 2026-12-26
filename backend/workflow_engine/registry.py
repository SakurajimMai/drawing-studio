"""Pluggable ComfyUI model-loader mapping registry and workflow graph mutator registry."""
from __future__ import annotations

import copy
import inspect
from typing import Callable

_BUILTIN_MODEL_LOADERS: dict[str, dict[str, str]] = {
    "CheckpointLoaderSimple": {"ckpt_name": "checkpoints"},
    "UNETLoader": {"unet_name": "diffusion_models"},
    "CLIPLoader": {"clip_name": "text_encoders"},
    "DualCLIPLoader": {"clip_name1": "text_encoders", "clip_name2": "text_encoders"},
    "TripleCLIPLoader": {
        "clip_name1": "text_encoders",
        "clip_name2": "text_encoders",
        "clip_name3": "text_encoders",
    },
    "LoraLoader": {"lora_name": "loras"},
    "LoraLoaderModelOnly": {"lora_name": "loras"},
    "VAELoader": {"vae_name": "vae"},
    "UpscaleModelLoader": {"model_name": "upscale_models"},
    "SeedVR2LoadDiTModel": {"model": "seedvr2"},
    "SeedVR2LoadVAEModel": {"model": "seedvr2"},
    "MinimaxH3LatentUpscaler3DRefineHandoff": {"model_name": "latent_upscale_models"},
    "RIFE VFI": {"ckpt_name": "vfi_models"},
}

# Mutated in-place so existing `from .workflows import MODEL_LOADERS` callers (e.g. tasks.py)
# automatically observe dynamically registered custom ComfyUI loader nodes.
MODEL_LOADERS: dict[str, dict[str, str]] = copy.deepcopy(_BUILTIN_MODEL_LOADERS)
_CUSTOM_LOADER_MAPPINGS: dict[tuple[str, str], str] = {}

_WORKFLOW_MUTATORS: dict[str, dict] = {}
_MUTATOR_COUNTER = 0


def register_loader_mapping(
    class_type: str,
    input_field: str,
    model_kind: str | None = None,
    *,
    kind: str | None = None,
) -> dict:
    """Register or override a ComfyUI loader node `(class_type, input_field) -> model_kind` mapping."""
    cls = str(class_type or "").strip()
    field = str(input_field or "").strip()
    resolved_kind = str(model_kind if model_kind is not None else (kind or "")).strip()
    if not cls or not field or not resolved_kind:
        raise ValueError("register_loader_mapping 需要非空的 class_type、input_field 与 model_kind")
    _CUSTOM_LOADER_MAPPINGS[(cls, field)] = resolved_kind
    MODEL_LOADERS.setdefault(cls, {})[field] = resolved_kind
    return {
        "class_type": cls,
        "input_field": field,
        "kind": resolved_kind,
        "model_kind": resolved_kind,
        "builtin": False,
    }


def clear_custom_loader_mappings() -> None:
    """Remove all custom loader mappings and restore built-in ComfyUI loader definitions in-place."""
    _CUSTOM_LOADER_MAPPINGS.clear()
    MODEL_LOADERS.clear()
    MODEL_LOADERS.update(copy.deepcopy(_BUILTIN_MODEL_LOADERS))


def get_loader_mappings() -> dict[str, dict[str, str]]:
    """Return a deep-copied snapshot of active `{class_type: {input_field: model_kind}}` mappings."""
    return copy.deepcopy(MODEL_LOADERS)


def list_loader_mappings() -> list[dict]:
    """Return a JSON-serializable flat list of all active built-in and custom loader mappings."""
    items: list[dict] = []
    for cls, fields in MODEL_LOADERS.items():
        for field, kind in fields.items():
            items.append({
                "class_type": cls,
                "input_field": field,
                "kind": kind,
                "model_kind": kind,
                "builtin": (cls, field) not in _CUSTOM_LOADER_MAPPINGS,
            })
    return items


def register_workflow_mutator(
    name: str,
    fn: Callable,
    *,
    priority: int = 100,
    description: str = "",
) -> dict:
    """Register a ComfyUI API graph mutator invoked at the end of `WorkflowStore.build()`."""
    global _MUTATOR_COUNTER
    clean_name = str(name or "").strip()
    if not clean_name:
        raise ValueError("workflow mutator name 不能为空")
    if not callable(fn):
        raise TypeError("workflow mutator fn 须为可调用函数")
    _MUTATOR_COUNTER += 1
    prev_order = _WORKFLOW_MUTATORS.get(clean_name, {}).get("order")
    entry = {
        "name": clean_name,
        "fn": fn,
        "priority": int(priority),
        "description": str(description or "").strip(),
        "order": prev_order if prev_order is not None else _MUTATOR_COUNTER,
    }
    _WORKFLOW_MUTATORS[clean_name] = entry
    return {
        "name": entry["name"],
        "priority": entry["priority"],
        "description": entry["description"],
    }


def unregister_workflow_mutator(name: str) -> bool:
    """Unregister a workflow graph mutator by name; returns True if removed."""
    clean_name = str(name or "").strip()
    return _WORKFLOW_MUTATORS.pop(clean_name, None) is not None


def clear_workflow_mutators() -> None:
    """Clear all registered workflow graph mutators."""
    _WORKFLOW_MUTATORS.clear()


def list_workflow_mutators() -> list[dict]:
    """List registered workflow mutators sorted by `(priority, registration_order)`."""
    ordered = sorted(_WORKFLOW_MUTATORS.values(), key=lambda e: (e["priority"], e["order"]))
    return [
        {
            "name": e["name"],
            "priority": e["priority"],
            "description": e["description"],
        }
        for e in ordered
    ]


def _invoke_mutator(fn: Callable, prompt: dict, params: dict, context: dict):
    try:
        sig = inspect.signature(fn)
        has_varargs = any(p.kind == inspect.Parameter.VAR_POSITIONAL for p in sig.parameters.values())
        if has_varargs:
            return fn(prompt, params, context)
        positional = [
            p
            for p in sig.parameters.values()
            if p.kind in (inspect.Parameter.POSITIONAL_ONLY, inspect.Parameter.POSITIONAL_OR_KEYWORD)
        ]
        if len(positional) >= 3:
            return fn(prompt, params, context)
        if len(positional) == 2:
            return fn(prompt, params)
        if len(positional) == 1:
            return fn(prompt)
        return fn()
    except (ValueError, TypeError):
        return fn(prompt, params, context)


def apply_registered_mutators(
    prompt: dict,
    params: dict,
    context: dict | None = None,
) -> dict:
    """Run all registered workflow graph mutators in ascending priority order."""
    if not _WORKFLOW_MUTATORS:
        return prompt
    ctx = context if isinstance(context, dict) else {}
    ordered = sorted(_WORKFLOW_MUTATORS.values(), key=lambda e: (e["priority"], e["order"]))
    current = prompt
    for entry in ordered:
        result = _invoke_mutator(entry["fn"], current, params, ctx)
        if isinstance(result, dict):
            current = result
    return current
