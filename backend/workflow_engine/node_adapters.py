"""Core ComfyUI graph error type, path/mapping helpers, video CRF adapter, and LoRA slot wiring."""
from __future__ import annotations

import copy
from datetime import datetime, timezone
import math
from pathlib import PurePosixPath


class WorkflowError(ValueError):
    """Actionable workflow validation, mapping, or dependency error."""

    def __init__(self, message, *, details=None):
        super().__init__(message)
        self.details = details or {}


def now() -> str:
    return datetime.now(timezone.utc).isoformat()


def _path(value) -> str:
    value = str(value).replace("\\", "/")
    p = PurePosixPath(value)
    if not value or p.is_absolute() or ".." in p.parts or "\x00" in value or ":" in value:
        raise WorkflowError(f"模型或输入文件路径无效: {value!r}")
    return value


validate_comfy_path = _path


def _get(data, path: str, default=None):
    for key in str(path).split("."):
        if not isinstance(data, dict) or key not in data:
            return default
        data = data[key]
    return data


def _targets(value):
    if value is None:
        return
    values = value if isinstance(value, list) else [value]
    for target in values:
        if isinstance(target, str):
            if "." not in target:
                raise WorkflowError(f"无效的目标节点字段映射: {target!r}")
            node, name = target.split(".", 1)
        elif isinstance(target, dict) and "node" in target and "input" in target:
            node, name = target["node"], target["input"]
        else:
            raise WorkflowError(f"无效的目标节点字段映射: {target!r}")
        yield str(node), str(name)


def parse_video_crf(value, default: int = 15) -> int:
    """Normalize video export CRF (0-30, lower = higher quality)."""
    if value in (None, ""):
        return default
    if isinstance(value, bool):
        raise WorkflowError("视频导出 CRF 须在 0 到 30 之间")
    try:
        numeric = float(value)
    except (TypeError, ValueError) as exc:
        raise WorkflowError("视频导出 CRF 须在 0 到 30 之间") from exc
    if not math.isfinite(numeric):
        raise WorkflowError("视频导出 CRF 须在 0 到 30 之间")
    crf = int(round(numeric))
    if crf < 0 or crf > 30:
        raise WorkflowError("视频导出 CRF 须在 0 到 30 之间")
    return crf


def _find_input_spec(schema, key):
    if not isinstance(schema, dict):
        return None
    for group in ("required", "optional"):
        group_dict = schema.get(group)
        if isinstance(group_dict, dict) and key in group_dict:
            return group_dict[key]
    return schema.get(key)


def _dynamic_option_inputs(spec, option_key):
    if not (isinstance(spec, (list, tuple)) and len(spec) >= 2):
        return None
    if spec[0] != "COMFY_DYNAMICCOMBO_V3" or not isinstance(spec[1], dict):
        return None
    for option in spec[1].get("options") or []:
        if isinstance(option, dict) and option.get("key") == option_key:
            return option.get("inputs") or {}
    return None


def adapt_save_video(prompt: dict, object_info: dict | None, crf: int = 15) -> dict:
    """Configure SaveVideo for high-quality H.264 re-encoding when ComfyUI exposes DynamicCombo CRF."""
    prompt = copy.deepcopy(prompt)
    schema = (object_info or {}).get("SaveVideo", {}).get("input")
    fmt_spec = _find_input_spec(schema, "format")
    mp4_inputs = _dynamic_option_inputs(fmt_spec, "mp4")
    codec_spec = _find_input_spec(mp4_inputs, "codec")
    h264_inputs = _dynamic_option_inputs(codec_spec, "h264")
    encoding_spec = _find_input_spec(h264_inputs, "encoding")
    reencode_inputs = _dynamic_option_inputs(encoding_spec, "re-encode")
    crf_spec = _find_input_spec(reencode_inputs, "crf")
    if crf_spec is None:
        return prompt
    target_crf = float(parse_video_crf(crf, default=15))
    for node in prompt.values():
        if node.get("class_type") != "SaveVideo":
            continue
        inputs = node.setdefault("inputs", {})
        fmt_val = inputs.get("format", "auto")
        codec_val = inputs.get("format.codec", inputs.get("codec", "auto"))
        if fmt_val in ("auto", "mp4") and codec_val in ("auto", "h264"):
            inputs["format"] = "mp4"
            inputs["format.codec"] = "h264"
            inputs.pop("codec", None)
            inputs["format.codec.encoding"] = "re-encode"
            inputs["format.codec.encoding.crf"] = target_crf
    return prompt


def apply_workflow_loras(prompt: dict, params: dict, catalog: list, resolve) -> None:
    """Match imported LoRA slots by node identity/filename and chain any additional user LoRAs."""
    slots = {
        key: node
        for key, node in prompt.items()
        if node.get("class_type") in ("LoraLoader", "LoraLoaderModelOnly")
    }
    user_loras = [
        ({"name": item} if isinstance(item, str) else item)
        for item in (params.get("loras") or [])
    ]
    extra_loras = []
    for lora in user_loras:
        ref = lora.get("id") or lora.get("name")
        if not ref:
            continue
        model = next(
            (m for m in catalog if ref in (m.get("id"), m.get("name"), m.get("filename"), m.get("comfy_name"))),
            {},
        )
        names = {
            v
            for v in [
                ref,
                lora.get("name"),
                model.get("id"),
                model.get("name"),
                model.get("filename"),
                model.get("comfy_name"),
            ]
            if v
        }
        target = lora.get("node_id")
        matches = [
            node
            for key, node in slots.items()
            if (str(key) == str(target) if target is not None else node["inputs"].get("lora_name") in names)
        ]
        if not matches and target is None and len(slots) == len(user_loras) == 1:
            matches = list(slots.values())  # Legacy single-slot replacement.
        enabled = lora.get("enabled", True) is not False
        if not matches:
            if enabled:
                extra_loras.append(lora)
            continue
        resolved = resolve(ref, "loras")
        strength = float(lora.get("strength", lora.get("weight", 1.0)))
        for node in matches:
            node["inputs"]["lora_name"] = resolved
            for field in ("strength_model", "strength_clip"):
                if field in node["inputs"]:
                    node["inputs"][field] = float(lora.get(field, strength)) if enabled else 0.0

    if not extra_loras:
        return

    def _upstream_is_moss(node_id: str) -> bool:
        cur, seen = str(node_id), set()
        for _ in range(20):
            if cur in seen or cur not in prompt:
                return False
            seen.add(cur)
            node = prompt[cur]
            ctype = node.get("class_type")
            inputs = node.get("inputs") or {}
            if ctype == "ModelSamplingAuraFlow":
                return True
            if ctype == "UNETLoader" and "moss" in str(inputs.get("unet_name", "")).lower():
                return True
            link = inputs.get("model")
            if isinstance(link, list) and len(link) >= 1:
                cur = str(link[0])
            else:
                return False
        return False

    anchor_id = None
    anchor_class = None
    if slots:
        referenced_by_slots = {
            str(n["inputs"]["model"][0])
            for n in slots.values()
            if isinstance((n.get("inputs") or {}).get("model"), list) and len(n["inputs"]["model"]) >= 1
        }
        tails = [k for k in slots if str(k) not in referenced_by_slots] or list(slots.keys())
        moss_tails = [t for t in tails if _upstream_is_moss(t)]
        anchor_id = moss_tails[-1] if moss_tails else tails[-1]
        anchor_class = prompt[anchor_id]["class_type"]
    else:
        for preferred in ("ModelSamplingAuraFlow", "ModelSamplingSD3", "UNETLoader", "CheckpointLoaderSimple"):
            hits = [k for k, n in prompt.items() if n.get("class_type") == preferred]
            if hits:
                anchor_id = hits[-1]
                anchor_class = "LoraLoader" if preferred == "CheckpointLoaderSimple" else "LoraLoaderModelOnly"
                break

    if anchor_id is None:
        return

    existing_node_ids = list(prompt.keys())
    prev_id = str(anchor_id)
    next_idx = 1
    for lora in extra_loras:
        ref = lora.get("id") or lora.get("name")
        resolved = resolve(ref, "loras")
        strength = float(lora.get("strength", lora.get("weight", 0.8)))
        while f"extra_lora_{next_idx}" in prompt:
            next_idx += 1
        new_id = f"extra_lora_{next_idx}"
        next_idx += 1
        if anchor_class == "LoraLoader":
            prompt[new_id] = {
                "class_type": "LoraLoader",
                "inputs": {
                    "model": [prev_id, 0],
                    "clip": [prev_id, 1],
                    "lora_name": resolved,
                    "strength_model": float(lora.get("strength_model", strength)),
                    "strength_clip": float(lora.get("strength_clip", strength)),
                },
            }
        else:
            prompt[new_id] = {
                "class_type": "LoraLoaderModelOnly",
                "inputs": {
                    "model": [prev_id, 0],
                    "lora_name": resolved,
                    "strength_model": float(lora.get("strength_model", strength)),
                },
            }
        prev_id = new_id

    last_id = prev_id
    for nid in existing_node_ids:
        inputs = prompt[nid].get("inputs") or {}
        for field_name, val in list(inputs.items()):
            if isinstance(val, list) and len(val) == 2 and str(val[0]) == str(anchor_id):
                if val[1] == 0:
                    inputs[field_name] = [last_id, 0]
                elif val[1] == 1 and anchor_class == "LoraLoader":
                    inputs[field_name] = [last_id, 1]
