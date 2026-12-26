"""MiniMax H3 video generation helpers: 17k+5 timing, RIFE frame interpolation, keyframes, and continuation."""
from __future__ import annotations

import copy
import math

from .node_adapters import WorkflowError, _path, parse_video_crf
from .seedvr2 import normalize_seedvr2_params

H3_VIDEO_NODES = ("MiniMaxH3ReferenceToVideo", "MiniMaxH3ImageToVideo")


def parse_frame_interp(value) -> int | None:
    """H3 补帧：关闭、48fps（2×）或 60fps（3× 到 72 再抽帧到 60）。"""
    if value in (None, "", "off", "none", "关", "关闭", False, 0, "0", 24, "24"):
        return None
    if value in (48, "48", "48fps", 2, "2", "2x", "2×"):
        return 48
    if value in (60, "60", "60fps"):
        return 60
    raise WorkflowError("补帧只支持关闭、48fps 或 60fps")


def parse_continue_frames(value, length: int) -> int:
    """H3 路线B 尾段惯性续写重叠帧数：须满足 17k+5（如 5、22、39）且小于本段总帧数。"""
    if value in (None, ""):
        return 5
    try:
        frames = int(value)
    except (ValueError, TypeError) as exc:
        raise WorkflowError("续写重叠帧数须为整数（如 5 或 22）") from exc
    if frames < 5 or (frames - 5) % 17 != 0 or frames >= length:
        raise WorkflowError(f"续写重叠帧数须满足 17k+5（如 5、22、39）且小于视频总帧数 {length}")
    return frames


def compute_keyframe_indices(
    count: int,
    length: int,
    *,
    continue_mode: bool = False,
    continue_frames: int = 5,
    custom_frames=None,
) -> list[int]:
    """计算 H3 多关键帧在时间轴上的锚定帧号（0 .. length-1）。"""
    if count <= 0:
        return []
    if continue_mode:
        if count == 1:
            auto = [length - 1]
        else:
            auto = [round((i + 1) * (length - 1) / count) for i in range(count)]
            min_idx = min(length - 1, continue_frames)
            for i in range(count):
                floor = min_idx if i == 0 else min(length - 1, auto[i - 1] + 1)
                if auto[i] < floor:
                    auto[i] = floor
            auto[-1] = length - 1
    else:
        if count == 1:
            auto = [0]
        else:
            auto = [round(i * (length - 1) / (count - 1)) for i in range(count)]

    if custom_frames is None:
        return auto
    if not isinstance(custom_frames, list) or len(custom_frames) != count:
        raise WorkflowError("keyframe_frames 长度须与 keyframes 一致")
    min_allowed = continue_frames if continue_mode else 0
    resolved = []
    for i, raw in enumerate(custom_frames):
        if raw in (None, ""):
            idx = auto[i]
        else:
            try:
                idx = int(raw)
            except (ValueError, TypeError) as exc:
                raise WorkflowError("关键帧帧号须为整数") from exc
            if idx < 0:
                idx = length + idx
        if idx < min_allowed or idx >= length:
            raise WorkflowError(f"关键帧帧号 {idx} 超出允许范围 [{min_allowed}, {length - 1}]")
        resolved.append(idx)
    return resolved


def apply_h3_frame_interp(prompt: dict, interp: int) -> int:
    """Insert RIFE after decode and pad so duration stays length/24."""
    multiplier, container_fps, pads = (2, 48, 1) if interp == 48 else (3, 72, 2)

    def fresh(prefix: str) -> str:
        ident = prefix
        while ident in prompt:
            ident += "_"
        return ident

    for node in list(prompt.values()):
        if node.get("class_type") not in ("CreateVideo", "VHS_VideoCombine"):
            continue
        fps_key = "fps" if node["class_type"] == "CreateVideo" else "frame_rate"
        images = node["inputs"].get("images")
        if not (isinstance(images, list) and len(images) == 2):
            raise WorkflowError("补帧需要 CreateVideo 的 images 连接到解码节点")
        rife_id = fresh("h3_rife")
        prompt[rife_id] = {
            "class_type": "RIFE VFI",
            "inputs": {
                "ckpt_name": "rife49.pth",
                "frames": copy.deepcopy(images),
                "clear_cache_after_n_frames": 10,
                "multiplier": multiplier,
                "fast_mode": False,
                "ensemble": True,
                "scale_factor": 1.0,
                "dtype": "float32",
                "torch_compile": False,
                "batch_size": 1,
            },
        }
        frames = [rife_id, 0]
        if pads:
            last_id = fresh("h3_rife_last")
            prompt[last_id] = {
                "class_type": "ImageFromBatch",
                "inputs": {
                    "image": [rife_id, 0],
                    "batch_index": -1,
                    "length": 1,
                },
            }
            current = [rife_id, 0]
            for i in range(pads):
                pad_id = fresh(f"h3_rife_pad{i + 1}")
                prompt[pad_id] = {
                    "class_type": "ImageBatch",
                    "inputs": {
                        "image1": current,
                        "image2": [last_id, 0],
                    },
                }
                current = [pad_id, 0]
            frames = current
        node["inputs"]["images"] = frames
        node["inputs"][fps_key] = container_fps
    return container_fps


def normalize_h3_and_video_build_params(p: dict, record: dict) -> dict:
    """Validate H3 / video / SeedVR2 parameters and strip video-only fields from image builds."""
    wf_graph = record.get("workflow", {}) or {}
    h3_nodes = [(key, node) for key, node in wf_graph.items() if node.get("class_type") in H3_VIDEO_NODES]
    h3_ref_nodes = [(key, node) for key, node in h3_nodes if node.get("class_type") == "MiniMaxH3ReferenceToVideo"]
    h3_i2v_nodes = [(key, node) for key, node in h3_nodes if node.get("class_type") == "MiniMaxH3ImageToVideo"]
    h3_continue_mode = bool(
        h3_i2v_nodes and any(n.get("class_type") == "LoadVideo" for n in wf_graph.values())
    )

    if h3_nodes:
        original = h3_nodes[0][1]["inputs"]
        for key in ("width", "height", "length"):
            p.setdefault(key, original.get(key, 124 if key == "length" else 864 if key == "width" else 480))
        sampler = next(
            (
                n["inputs"]
                for n in wf_graph.values()
                if n.get("class_type") in ("KSampler", "KSamplerAdvanced", "BasicScheduler")
                and "steps" in n["inputs"]
            ),
            {},
        )
        p.setdefault("steps", sampler.get("steps", 8))
        try:
            fps = float(p.get("fps", 24))
            if not math.isfinite(fps) or fps != 24:
                raise ValueError("fps")
            for key in ("width", "height"):
                value = float(p[key])
                if not math.isfinite(value) or not 32 <= value <= 16384 or value % 32:
                    raise ValueError(key)
                p[key] = int(value)
            if p.get("duration_seconds") is not None:
                seconds = float(p["duration_seconds"])
                if not math.isfinite(seconds) or seconds <= 0:
                    raise ValueError("duration_seconds")
                p["length"] = 5 + 17 * max(0, math.ceil((seconds * fps - 5) / 17 - 1e-9))
            length = float(p["length"])
            if not math.isfinite(length) or not 5 <= length <= 3600:
                raise ValueError("length")
            p["length"] = 5 + 17 * max(0, math.ceil((length - 5) / 17 - 1e-9))
            if p["length"] > 3600:
                raise ValueError("length")
            for node in wf_graph.values():
                if node.get("class_type") in ("CreateVideo", "VHS_VideoCombine"):
                    graph_fps = node["inputs"].get("fps", node["inputs"].get("frame_rate", 24))
                    if isinstance(graph_fps, list) or float(graph_fps) != 24:
                        raise ValueError("graph fps")
        except (ValueError, TypeError, OverflowError) as exc:
            raise WorkflowError(
                "H3 视频参数无效：宽高须为 32 的倍数，帧率为 24，时长须为正数且对齐后不超过 3600 帧"
            ) from exc
        p["fps"] = 24
        p["actual_duration_seconds"] = p["length"] / 24
        interp = parse_frame_interp(p.get("frame_interp"))
        p["frame_interp"] = interp or "off"
        p["output_fps"] = interp or 24
        p["video_crf"] = parse_video_crf(p.get("video_crf"), default=15)
    elif any(
        n.get("class_type") in ("CreateVideo", "VHS_VideoCombine", "SaveVideo") for n in wf_graph.values()
    ):
        p["video_crf"] = parse_video_crf(p.get("video_crf"), default=15)
    elif p["mode"] != "video_seedvr2":
        for key in (
            "duration_seconds",
            "fps",
            "length",
            "actual_duration_seconds",
            "frame_interp",
            "output_fps",
            "video_crf",
        ):
            p.pop(key, None)

    if not h3_nodes:
        for key in ("ref_images", "keyframes", "keyframe_frames", "continue_frames"):
            p.pop(key, None)
        has_load_video = any(n.get("class_type") == "LoadVideo" for n in wf_graph.values())
        if p["mode"] != "video_seedvr2" and not has_load_video:
            for key in ("source_video", "source_video_id"):
                p.pop(key, None)

    if p["mode"] == "video_seedvr2":
        source_video = p.get("source_video")
        if not source_video or not isinstance(source_video, str):
            raise WorkflowError("缺少待精修的源视频")
        p["source_video"] = _path(source_video)
        normalize_seedvr2_params(p, is_video=True)
    elif p["mode"] == "seedvr2":
        normalize_seedvr2_params(p, is_video=False)
    else:
        if h3_ref_nodes:
            if "ref_images" in p:
                if not isinstance(p["ref_images"], list) or len(p["ref_images"]) > 9:
                    raise WorkflowError("H3 参考图片须为有序数组，最多 9 张")
                if any(not isinstance(v, str) for v in p["ref_images"]):
                    raise WorkflowError("H3 参考图片路径须为字符串")
                p["ref_images"] = [_path(v) for v in p["ref_images"]]
            for key in ("keyframes", "keyframe_frames", "source_video", "source_video_id", "continue_frames"):
                p.pop(key, None)
        if h3_i2v_nodes:
            if h3_continue_mode:
                default_cf = next(
                    (
                        n["inputs"].get("length", 5)
                        for n in wf_graph.values()
                        if n.get("class_type") == "ImageFromBatch"
                        and isinstance(n["inputs"].get("image"), list)
                        and wf_graph.get(str(n["inputs"]["image"][0]), {}).get("class_type")
                        == "GetVideoComponents"
                    ),
                    5,
                )
                p["continue_frames"] = parse_continue_frames(p.get("continue_frames", default_cf), p["length"])
                if p.get("source_video"):
                    p["source_video"] = _path(p["source_video"])
            else:
                for key in ("source_video", "source_video_id", "continue_frames"):
                    p.pop(key, None)
            if "keyframes" not in p and "ref_images" in p:
                p["keyframes"] = p.pop("ref_images")
            else:
                p.pop("ref_images", None)
            if "keyframes" in p:
                if not isinstance(p["keyframes"], list) or len(p["keyframes"]) > 9:
                    raise WorkflowError("H3 关键帧须为有序数组，最多 9 张")
                if any(not isinstance(v, str) for v in p["keyframes"]):
                    raise WorkflowError("H3 关键帧路径须为字符串")
                p["keyframes"] = [_path(v) for v in p["keyframes"]]
                p["keyframe_frames"] = compute_keyframe_indices(
                    len(p["keyframes"]),
                    p["length"],
                    continue_mode=h3_continue_mode,
                    continue_frames=p.get("continue_frames", 5),
                    custom_frames=p.get("keyframe_frames"),
                )
            else:
                p.pop("keyframe_frames", None)

    return {
        "h3_nodes": h3_nodes,
        "h3_ref_nodes": h3_ref_nodes,
        "h3_i2v_nodes": h3_i2v_nodes,
        "h3_continue_mode": h3_continue_mode,
    }


def finalize_h3_graph(prompt: dict, p: dict, h3_info: dict) -> None:
    """Rewire H3 reference images, Route A keyframes, Route B continuation tail, and output FPS."""
    h3_nodes = h3_info["h3_nodes"]
    if not h3_nodes:
        return
    h3_ref_nodes = h3_info["h3_ref_nodes"]
    h3_i2v_nodes = h3_info["h3_i2v_nodes"]
    h3_continue_mode = h3_info["h3_continue_mode"]

    interp = parse_frame_interp(p.get("frame_interp"))
    output_fps = 48 if interp == 48 else 72 if interp == 60 else 24
    for node in prompt.values():
        if node["class_type"] in ("CreateVideo", "VHS_VideoCombine"):
            node["inputs"]["fps" if node["class_type"] == "CreateVideo" else "frame_rate"] = output_fps

    if h3_ref_nodes and "ref_images" in p:
        old_loads = set()
        for node_id, _ in h3_ref_nodes:
            inputs = prompt[node_id]["inputs"]
            for key in list(inputs):
                if key == "ref_images" or key.startswith("ref_images.ref_image_"):
                    link = inputs[key]
                    if isinstance(link, list) and len(link) == 2:
                        old_loads.add(str(link[0]))
                    del inputs[key]
            for index, image in enumerate(p["ref_images"]):
                load_id = f"h3_ref_{node_id}_{index}"
                while load_id in prompt:
                    load_id += "_"
                prompt[load_id] = {"class_type": "LoadImage", "inputs": {"image": image}}
                inputs[f"ref_images.ref_image_{index}"] = [load_id, 0]
        used = {
            str(v[0])
            for node in prompt.values()
            for v in node["inputs"].values()
            if isinstance(v, list) and len(v) == 2
        }
        for key in old_loads - used:
            if prompt.get(key, {}).get("class_type") == "LoadImage":
                del prompt[key]

    if h3_i2v_nodes:
        if h3_continue_mode:
            cf = p["continue_frames"]
            cf_sec = round(cf / 24.0, 4)
            for node in prompt.values():
                if node["class_type"] == "LoadVideo" and p.get("source_video"):
                    node["inputs"]["file"] = p["source_video"]
                elif node["class_type"] == "ImageFromBatch":
                    img_link = node["inputs"].get("image")
                    if (
                        isinstance(img_link, list)
                        and len(img_link) == 2
                        and prompt.get(str(img_link[0]), {}).get("class_type") == "GetVideoComponents"
                    ):
                        node["inputs"]["batch_index"] = -cf
                        node["inputs"]["length"] = cf
                elif node["class_type"] == "TrimAudioDuration":
                    aud_link = node["inputs"].get("audio")
                    if (
                        isinstance(aud_link, list)
                        and len(aud_link) == 2
                        and prompt.get(str(aud_link[0]), {}).get("class_type") == "GetVideoComponents"
                    ):
                        node["inputs"]["start_index"] = -cf_sec
                        node["inputs"]["duration"] = cf_sec

        if "keyframes" in p:
            old_loads = set()
            indices = p["keyframe_frames"]
            for node_id, _ in h3_i2v_nodes:
                inputs = prompt[node_id]["inputs"]
                clear_keys = ("last_frame",) if h3_continue_mode else ("first_frame", "last_frame")
                for key in clear_keys:
                    link = inputs.pop(key, None)
                    if isinstance(link, list) and len(link) == 2:
                        old_loads.add(str(link[0]))
                if not p["keyframes"]:
                    continue
                cond_ref = [node_id, 0]
                visited = {node_id}
                while True:
                    nxt = next(
                        (
                            k
                            for k, n in prompt.items()
                            if k not in visited
                            and n.get("class_type") == "MiniMaxH3AddGuide"
                            and n["inputs"].get("positive") == cond_ref
                        ),
                        None,
                    )
                    if not nxt:
                        break
                    visited.add(nxt)
                    cond_ref = [nxt, 0]
                consumers = [
                    (cid, cfield)
                    for cid, cnode in prompt.items()
                    for cfield, cval in cnode["inputs"].items()
                    if cval == cond_ref
                ]
                vae_ref = copy.deepcopy(inputs.get("vae"))
                used_first = False
                used_last = False
                current_cond = cond_ref
                for idx, (image, frame_idx) in enumerate(zip(p["keyframes"], indices)):
                    load_id = f"h3_kf_{node_id}_{idx}"
                    while load_id in prompt:
                        load_id += "_"
                    prompt[load_id] = {"class_type": "LoadImage", "inputs": {"image": image}}
                    if not h3_continue_mode and frame_idx == 0 and not used_first:
                        inputs["first_frame"] = [load_id, 0]
                        used_first = True
                    elif frame_idx == p["length"] - 1 and not used_last:
                        inputs["last_frame"] = [load_id, 0]
                        used_last = True
                    else:
                        guide_id = f"h3_guide_{node_id}_{idx}"
                        while guide_id in prompt:
                            guide_id += "_"
                        guide_inputs = {
                            "positive": current_cond,
                            "latent": [node_id, 1],
                            "image": [load_id, 0],
                            "frame_idx": int(frame_idx),
                        }
                        if vae_ref is not None:
                            guide_inputs["vae"] = copy.deepcopy(vae_ref)
                        prompt[guide_id] = {"class_type": "MiniMaxH3AddGuide", "inputs": guide_inputs}
                        current_cond = [guide_id, 0]
                if current_cond != cond_ref:
                    for cid, cfield in consumers:
                        prompt[cid]["inputs"][cfield] = current_cond
            used = {
                str(v[0])
                for node in prompt.values()
                for v in node["inputs"].values()
                if isinstance(v, list) and len(v) == 2
            }
            for key in old_loads - used:
                if prompt.get(key, {}).get("class_type") == "LoadImage":
                    del prompt[key]
