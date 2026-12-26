"""Spatial regional prompting (`ConditioningSetArea` / `ConditioningCombine`) for multi-character & comic panels."""
from __future__ import annotations

import copy
import math

from .h3_video import H3_VIDEO_NODES
from .node_adapters import WorkflowError


def _snap8(val, minimum: int = 8) -> int:
    return max(minimum, int(round(float(val) / 8.0)) * 8)


def normalize_workflow_regions(raw_regions, canvas_width: int, canvas_height: int) -> list[dict]:
    """Validate and normalize spatial regional prompts for native ConditioningSetArea."""
    if raw_regions in (None, "", []):
        return []
    if not isinstance(raw_regions, list):
        raise WorkflowError("regions 须为分区数组")
    if len(raw_regions) > 12:
        raise WorkflowError("单次最多支持 12 个空间分区（regions）")
    cw = max(64, _snap8(canvas_width or 1024, 64))
    ch = max(64, _snap8(canvas_height or 1024, 64))
    normalized = []
    for idx, item in enumerate(raw_regions):
        loc = f"第 {idx + 1} 个分区"
        if not isinstance(item, dict):
            raise WorkflowError(f"{loc} 须为对象")
        text = str(item.get("prompt") or "").strip()
        if not text:
            continue
        raw_strength = item.get("strength", 1.0)
        if isinstance(raw_strength, bool):
            raise WorkflowError(f"{loc} strength 须为数值")
        try:
            strength = float(raw_strength)
        except (TypeError, ValueError) as exc:
            raise WorkflowError(f"{loc} strength 须为数值") from exc
        if not math.isfinite(strength) or strength <= 0.0 or strength > 10.0:
            raise WorkflowError(f"{loc} strength 须在 (0, 10] 之间")

        box = item.get("box")
        if box is not None:
            if not isinstance(box, (list, tuple)) or len(box) != 4:
                raise WorkflowError(f"{loc} box 须为 [x1, y1, x2, y2]")
            try:
                bx1, by1, bx2, by2 = [float(v) for v in box]
            except (TypeError, ValueError) as exc:
                raise WorkflowError(f"{loc} box 坐标须为数字") from exc
            if not all(math.isfinite(v) for v in (bx1, by1, bx2, by2)) or bx2 <= bx1 or by2 <= by1:
                raise WorkflowError(f"{loc} box 范围无效")
            if max(abs(bx1), abs(by1), abs(bx2), abs(by2)) <= 1.0001 and min(bx1, by1) >= -0.0001:
                px1, py1, px2, py2 = bx1 * cw, by1 * ch, bx2 * cw, by2 * ch
            else:
                px1, py1, px2, py2 = bx1, by1, bx2, by2
            x = max(0, min(cw - 64, int(round(px1 / 8.0)) * 8))
            y = max(0, min(ch - 64, int(round(py1 / 8.0)) * 8))
            w = max(64, min(cw - x, _snap8(px2 - x, 64)))
            h = max(64, min(ch - y, _snap8(py2 - y, 64)))
        else:
            try:
                raw_x = float(item.get("x", 0))
                raw_y = float(item.get("y", 0))
                raw_w = float(item.get("width", cw))
                raw_h = float(item.get("height", ch))
            except (TypeError, ValueError) as exc:
                raise WorkflowError(f"{loc} 坐标 x/y/width/height 须为数字") from exc
            if (
                any(isinstance(item.get(k), bool) for k in ("x", "y", "width", "height"))
                or not all(math.isfinite(v) for v in (raw_x, raw_y, raw_w, raw_h))
                or raw_x < 0
                or raw_y < 0
                or raw_w <= 0
                or raw_h <= 0
            ):
                raise WorkflowError(f"{loc} 坐标 x/y 须 >= 0 且 width/height 须 > 0")
            x = min(cw - 64, int(round(raw_x / 8.0)) * 8)
            y = min(ch - 64, int(round(raw_y / 8.0)) * 8)
            w = max(64, min(cw - x, _snap8(raw_w, 64)))
            h = max(64, min(ch - y, _snap8(raw_h, 64)))

        entry = {
            "prompt": text,
            "x": x,
            "y": y,
            "width": w,
            "height": h,
            "strength": round(strength, 3),
        }
        if item.get("label"):
            entry["label"] = str(item["label"])[:40]
        normalized.append(entry)
    return normalized


def _trace_latent_scale(prompt: dict, consumer_id: str) -> float:
    node = prompt.get(str(consumer_id)) or {}
    lat_link = (node.get("inputs") or {}).get("latent_image")
    scale = 1.0
    visited = set()
    while isinstance(lat_link, list) and len(lat_link) >= 1:
        cur_id = str(lat_link[0])
        if cur_id in visited or cur_id not in prompt:
            break
        visited.add(cur_id)
        lnode = prompt[cur_id]
        ltype = lnode.get("class_type")
        linp = lnode.get("inputs") or {}
        if ltype == "LatentUpscaleBy":
            try:
                factor = float(linp.get("scale_by", 1.0))
                if math.isfinite(factor) and factor > 0:
                    scale *= factor
            except (TypeError, ValueError):
                pass
            lat_link = linp.get("samples")
        elif ltype in ("KSampler", "KSamplerAdvanced"):
            lat_link = linp.get("latent_image")
        else:
            lat_link = linp.get("samples")
    return round(scale, 4)


def _scale_baked_dual_areas(
    prompt: dict,
    baked_areas: list,
    cw: int,
    ch: int,
    split_mode: str,
    *,
    has_dynamic_regions: bool = False,
) -> None:
    """Align 2 baked ConditioningSetArea nodes to canvas size and clone/scale for LatentUpscaleBy passes."""
    (nid0, node0), (nid1, node1) = baked_areas
    area_ids = {str(nid0), str(nid1)}

    def _depends_on_baked(start_id, seen=None):
        seen = set() if seen is None else seen
        cur = str(start_id)
        if cur in area_ids:
            return True
        if cur in seen or cur not in prompt:
            return False
        seen.add(cur)
        inp = prompt[cur].get("inputs") or {}
        for ck in ("conditioning", "conditioning_1", "conditioning_2", "conditioning_to", "conditioning_from"):
            val = inp.get(ck)
            if isinstance(val, list) and len(val) == 2 and _depends_on_baked(val[0], seen):
                return True
        return False

    if has_dynamic_regions:
        for nid, node in list(prompt.items()):
            if node.get("class_type") != "ConditioningCombine":
                continue
            inp = node.get("inputs") or {}
            c1, c2 = inp.get("conditioning_1"), inp.get("conditioning_2")
            d1 = isinstance(c1, list) and len(c1) == 2 and _depends_on_baked(c1[0])
            d2 = isinstance(c2, list) and len(c2) == 2 and _depends_on_baked(c2[0])
            if d1 and not d2 and isinstance(c2, list):
                replacement = copy.deepcopy(c2)
            elif d2 and not d1 and isinstance(c1, list):
                replacement = copy.deepcopy(c1)
            else:
                continue
            for cn in prompt.values():
                cinp = cn.get("inputs") or {}
                for fk, fv in list(cinp.items()):
                    if fv == [nid, 0]:
                        cinp[fk] = copy.deepcopy(replacement)
        return

    def _boxes_for_dims(width_px, height_px):
        if split_mode == "top_bottom":
            half_h = _snap8(height_px // 2, 64)
            return (0, 0, width_px, half_h), (0, half_h, width_px, max(64, height_px - half_h))
        half_w = _snap8(width_px // 2, 64)
        return (0, 0, half_w, height_px), (half_w, 0, max(64, width_px - half_w), height_px)

    b0, b1 = _boxes_for_dims(cw, ch)
    node0["inputs"].update(x=b0[0], y=b0[1], width=b0[2], height=b0[3])
    node1["inputs"].update(x=b1[0], y=b1[1], width=b1[2], height=b1[3])

    cloned_by_scale_node = {}

    def _fresh(prefix):
        cand = prefix
        while cand in prompt:
            cand += "_"
        return cand

    def _clone_scaled_cond(cur_id, scale):
        cur_id = str(cur_id)
        key = (scale, cur_id)
        if key in cloned_by_scale_node:
            return cloned_by_scale_node[key]
        if not _depends_on_baked(cur_id):
            return cur_id
        scw = max(128, _snap8(cw * scale, 64))
        sch = max(128, _snap8(ch * scale, 64))
        sb0, sb1 = _boxes_for_dims(scw, sch)
        if cur_id == str(nid0):
            new_id = _fresh(f"baked_area_{nid0}_s")
            cloned = copy.deepcopy(prompt[cur_id])
            cloned["inputs"].update(x=sb0[0], y=sb0[1], width=sb0[2], height=sb0[3])
            prompt[new_id] = cloned
            cloned_by_scale_node[key] = new_id
            return new_id
        if cur_id == str(nid1):
            new_id = _fresh(f"baked_area_{nid1}_s")
            cloned = copy.deepcopy(prompt[cur_id])
            cloned["inputs"].update(x=sb1[0], y=sb1[1], width=sb1[2], height=sb1[3])
            prompt[new_id] = cloned
            cloned_by_scale_node[key] = new_id
            return new_id
        cloned = copy.deepcopy(prompt[cur_id])
        cinp = cloned.get("inputs") or {}
        for ck in ("conditioning", "conditioning_1", "conditioning_2", "conditioning_to", "conditioning_from"):
            val = cinp.get(ck)
            if isinstance(val, list) and len(val) == 2 and _depends_on_baked(val[0]):
                cinp[ck] = [_clone_scaled_cond(val[0], scale), val[1]]
        new_id = _fresh(f"baked_cond_{cur_id}_s")
        prompt[new_id] = cloned
        cloned_by_scale_node[key] = new_id
        return new_id

    for cid, cnode in list(prompt.items()):
        ctype = cnode.get("class_type")
        cinp = cnode.get("inputs") or {}
        if ctype not in ("KSampler", "KSamplerAdvanced"):
            continue
        pos = cinp.get("positive")
        if not (isinstance(pos, list) and len(pos) == 2 and _depends_on_baked(pos[0])):
            continue
        scale = _trace_latent_scale(prompt, cid)
        if scale != 1.0:
            cinp["positive"] = [_clone_scaled_cond(pos[0], scale), pos[1]]


def apply_regional_conditioning(prompt: dict, regions: list[dict]) -> dict:
    """Inject native CLIPTextEncode -> ConditioningSetArea -> ConditioningCombine nodes."""
    if not regions:
        return prompt
    consumers = []
    for nid, node in prompt.items():
        ctype = node.get("class_type")
        inputs = node.get("inputs") or {}
        if (
            ctype in ("KSampler", "KSamplerAdvanced")
            and isinstance(inputs.get("positive"), list)
            and len(inputs["positive"]) == 2
        ):
            consumers.append((nid, "positive", inputs["positive"]))
        elif (
            ctype == "BasicGuider"
            and isinstance(inputs.get("conditioning"), list)
            and len(inputs["conditioning"]) == 2
        ):
            src_cls = prompt.get(str(inputs["conditioning"][0]), {}).get("class_type", "")
            if src_cls not in H3_VIDEO_NODES and src_cls != "MiniMaxH3AddGuide":
                consumers.append((nid, "conditioning", inputs["conditioning"]))
    if not consumers:
        raise WorkflowError("当前工作流不支持空间分区提示词（缺少标准正向条件采样节点）")

    fallback_clip = next(
        (
            copy.deepcopy(node["inputs"]["clip"])
            for node in prompt.values()
            if node.get("class_type") == "CLIPTextEncode"
            and isinstance((node.get("inputs") or {}).get("clip"), list)
        ),
        None,
    )

    def _trace_clip_link(start_cond_id):
        queue = [str(start_cond_id)]
        visited = set()
        while queue:
            cur_id = queue.pop(0)
            if cur_id in visited or cur_id not in prompt:
                continue
            visited.add(cur_id)
            cur_node = prompt[cur_id]
            inp = cur_node.get("inputs") or {}
            if isinstance(inp.get("clip"), list) and len(inp["clip"]) == 2:
                return copy.deepcopy(inp["clip"])
            for ck in ("conditioning", "conditioning_1", "conditioning_2", "conditioning_to", "conditioning_from"):
                val = inp.get(ck)
                if isinstance(val, list) and len(val) == 2:
                    queue.append(str(val[0]))
        return copy.deepcopy(fallback_clip)

    def fresh_id(prefix, idx):
        candidate = f"{prefix}_{idx}"
        while candidate in prompt:
            candidate += "_"
        return candidate

    encoded_by_clip = {}
    regional_by_clip_scale = {}
    merged_by_target = {}

    for merge_idx, (cid, field, orig_link) in enumerate(consumers, start=1):
        clip_link = _trace_clip_link(orig_link[0])
        if clip_link is None:
            raise WorkflowError("当前工作流未找到可用的 CLIP 编码输入，无法挂载空间分区节点")
        clip_key = (str(clip_link[0]), int(clip_link[1]))
        if clip_key not in encoded_by_clip:
            enc_ids = []
            for idx, reg in enumerate(regions, start=1):
                enc_id = fresh_id("region_encode", idx)
                prompt[enc_id] = {
                    "class_type": "CLIPTextEncode",
                    "inputs": {"text": reg["prompt"], "clip": copy.deepcopy(clip_link)},
                    "_meta": {"title": f"分区提示词 #{idx}"},
                }
                enc_ids.append(enc_id)
            encoded_by_clip[clip_key] = enc_ids

        scale = _trace_latent_scale(prompt, cid)
        cs_key = (clip_key, scale)
        if cs_key not in regional_by_clip_scale:
            enc_ids = encoded_by_clip[clip_key]
            regional_combined = None
            for idx, (reg, enc_id) in enumerate(zip(regions, enc_ids), start=1):
                rx = int(round(reg["x"] * scale / 8.0)) * 8 if scale != 1.0 else int(reg["x"])
                ry = int(round(reg["y"] * scale / 8.0)) * 8 if scale != 1.0 else int(reg["y"])
                rw = _snap8(reg["width"] * scale, 64) if scale != 1.0 else int(reg["width"])
                rh = _snap8(reg["height"] * scale, 64) if scale != 1.0 else int(reg["height"])
                area_id = fresh_id("region_area", idx)
                prompt[area_id] = {
                    "class_type": "ConditioningSetArea",
                    "inputs": {
                        "conditioning": [enc_id, 0],
                        "width": rw,
                        "height": rh,
                        "x": rx,
                        "y": ry,
                        "strength": float(reg["strength"]),
                    },
                    "_meta": {"title": f"空间分区 #{idx} ({rx},{ry} {rw}x{rh})"},
                }
                if regional_combined is None:
                    regional_combined = [area_id, 0]
                else:
                    comb_id = fresh_id("region_combine", idx)
                    prompt[comb_id] = {
                        "class_type": "ConditioningCombine",
                        "inputs": {
                            "conditioning_1": regional_combined,
                            "conditioning_2": [area_id, 0],
                        },
                        "_meta": {"title": f"合并分区 #{idx}"},
                    }
                    regional_combined = [comb_id, 0]
            regional_by_clip_scale[cs_key] = regional_combined

        target_key = (str(orig_link[0]), int(orig_link[1]), cs_key)
        if target_key not in merged_by_target:
            glue_id = fresh_id("region_global_merge", merge_idx)
            prompt[glue_id] = {
                "class_type": "ConditioningCombine",
                "inputs": {
                    "conditioning_1": copy.deepcopy(orig_link),
                    "conditioning_2": copy.deepcopy(regional_by_clip_scale[cs_key]),
                },
                "_meta": {"title": "全局风格 + 空间分区合成"},
            }
            merged_by_target[target_key] = [glue_id, 0]
        prompt[cid]["inputs"][field] = copy.deepcopy(merged_by_target[target_key])
    return prompt


def apply_build_regions(prompt: dict, p: dict, *, h3_nodes: list) -> None:
    """Align baked dual-panel ConditioningSetArea nodes and inject dynamic `regions` during build()."""
    if not h3_nodes and p["mode"] not in ("seedvr2", "video_seedvr2", "supir", "upscale"):
        baked_areas = [
            (nid, node)
            for nid, node in prompt.items()
            if node.get("class_type") == "ConditioningSetArea" and isinstance(node.get("inputs"), dict)
        ]
        norm_regions = []
        if "regions" in p and p.get("regions") not in (None, "", []):
            norm_regions = normalize_workflow_regions(
                p["regions"], p.get("width", 1024), p.get("height", 1024)
            )
        if len(baked_areas) == 2:
            cw = max(128, _snap8(p.get("width", 1024), 64))
            ch = max(128, _snap8(p.get("height", 1024), 64))
            split_mode = str(p.get("region_split") or "").strip().lower()
            a0, a1 = baked_areas[0][1]["inputs"], baked_areas[1][1]["inputs"]
            if not split_mode:
                split_mode = (
                    "top_bottom"
                    if int(a1.get("y", 0)) > int(a0.get("y", 0)) and int(a1.get("x", 0)) == int(a0.get("x", 0))
                    else "left_right"
                )
            normalized_split = "top_bottom" if split_mode in ("top_bottom", "vertical", "tb") else "left_right"
            if not norm_regions:
                p["region_split"] = normalized_split
            _scale_baked_dual_areas(
                prompt,
                baked_areas,
                cw,
                ch,
                normalized_split,
                has_dynamic_regions=bool(norm_regions),
            )
        if norm_regions:
            apply_regional_conditioning(prompt, norm_regions)
            p["regions"] = norm_regions
        else:
            p.pop("regions", None)
    else:
        p.pop("regions", None)
