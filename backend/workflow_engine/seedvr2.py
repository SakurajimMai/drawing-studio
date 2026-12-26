"""SeedVR2 single-image & video AI upscaler model registry, presets, validation, and node schema adapter."""
from __future__ import annotations

import copy
import math

from .node_adapters import WorkflowError, _path, parse_video_crf

SEEDVR2_COLOR_CORRECTIONS = ("lab", "wavelet", "wavelet_adaptive", "hsv", "adain", "none")
SEEDVR2_ATTENTION_MODES = ("sdpa", "flash_attn_2", "flash_attn_3", "sageattn_2", "sageattn_3")
SEEDVR2_DEFAULT_DIT = "seedvr2_ema_3b_fp8_e4m3fn.safetensors"
SEEDVR2_DEFAULT_VAE = "ema_vae_fp16.safetensors"

# Verified against upstream numz/ComfyUI-SeedVR2_VideoUpscaler src/utils/model_registry.py
SEEDVR2_MODELS = [
    {
        "filename": "seedvr2_ema_7b_sharp_fp16.safetensors",
        "label": "7B Sharp 满血 FP16",
        "category": "dit",
        "kind": "seedvr2",
        "size": "7B",
        "precision": "fp16",
        "variant": "sharp",
        "approx_gb": 14.4,
        "vram_hint": "G4 96G / H100 80G / A100 40G+",
        "repo": "numz/SeedVR2_comfyUI",
        "url": "https://huggingface.co/numz/SeedVR2_comfyUI/resolve/main/seedvr2_ema_7b_sharp_fp16.safetensors",
        "sha256": "20a93e01ff24beaeebc5de4e4e5be924359606c356c9c51509fba245bd2d77dd",
        "recommended": True,
        "notes": "满血高清首选：极致发丝、织物细节与二次元 CG 线稿锐度",
    },
    {
        "filename": "seedvr2_ema_7b_sharp_fp8_e4m3fn_mixed_block35_fp16.safetensors",
        "label": "7B Sharp FP8 混合 (Block35 FP16)",
        "category": "dit",
        "kind": "seedvr2",
        "size": "7B",
        "precision": "fp8_e4m3fn_mixed_block35_fp16",
        "variant": "sharp",
        "approx_gb": 7.8,
        "vram_hint": "24GB+ GPU（L4 / A100 / G4）",
        "repo": "AInVFX/SeedVR2_comfyUI",
        "url": "https://huggingface.co/AInVFX/SeedVR2_comfyUI/resolve/main/seedvr2_ema_7b_sharp_fp8_e4m3fn_mixed_block35_fp16.safetensors",
        "sha256": "0d2c5b8be0fda94351149c5115da26aef4f4932a7a2a928c6f184dda9186e0be",
        "recommended": True,
        "notes": "7B Sharp 混合精度版：保留关键层 FP16 锐度同时显存占用减半",
    },
    {
        "filename": "seedvr2_ema_7b_fp16.safetensors",
        "label": "7B 标准 FP16",
        "category": "dit",
        "kind": "seedvr2",
        "size": "7B",
        "precision": "fp16",
        "variant": "standard",
        "approx_gb": 14.4,
        "vram_hint": "G4 96G / H100 80G / A100 40G+",
        "repo": "numz/SeedVR2_comfyUI",
        "url": "https://huggingface.co/numz/SeedVR2_comfyUI/resolve/main/seedvr2_ema_7b_fp16.safetensors",
        "sha256": "7b8241aa957606ab6cfb66edabc96d43234f9819c5392b44d2492d9f0b0bbe4a",
        "recommended": False,
        "notes": "7B 标准全精度版：过渡更自然柔和，适合写实人像与胶片质感",
    },
    {
        "filename": "seedvr2_ema_7b_fp8_e4m3fn_mixed_block35_fp16.safetensors",
        "label": "7B 标准 FP8 混合 (Block35 FP16)",
        "category": "dit",
        "kind": "seedvr2",
        "size": "7B",
        "precision": "fp8_e4m3fn_mixed_block35_fp16",
        "variant": "standard",
        "approx_gb": 7.8,
        "vram_hint": "24GB+ GPU（L4 / A100 / G4）",
        "repo": "AInVFX/SeedVR2_comfyUI",
        "url": "https://huggingface.co/AInVFX/SeedVR2_comfyUI/resolve/main/seedvr2_ema_7b_fp8_e4m3fn_mixed_block35_fp16.safetensors",
        "sha256": "3d68b5ec0b295ae28092e355c8cad870edd00b817b26587d0cb8f9dd2df19bb2",
        "recommended": False,
        "notes": "7B 标准混合量化版：兼顾自然纹理与中等显存占用",
    },
    {
        "filename": "seedvr2_ema_3b_fp16.safetensors",
        "label": "3B 原精 FP16",
        "category": "dit",
        "kind": "seedvr2",
        "size": "3B",
        "precision": "fp16",
        "variant": "standard",
        "approx_gb": 6.4,
        "vram_hint": "16GB~24GB GPU",
        "repo": "numz/SeedVR2_comfyUI",
        "url": "https://huggingface.co/numz/SeedVR2_comfyUI/resolve/main/seedvr2_ema_3b_fp16.safetensors",
        "sha256": "2fd0e03a3dad24e07086750360727ca437de4ecd456f769856e960ae93e2b304",
        "recommended": False,
        "notes": "3B 全精度版：比 3B FP8 细节更干净，速度显著快于 7B",
    },
    {
        "filename": "seedvr2_ema_3b_fp8_e4m3fn.safetensors",
        "label": "3B FP8 轻量",
        "category": "dit",
        "kind": "seedvr2",
        "size": "3B",
        "precision": "fp8_e4m3fn",
        "variant": "standard",
        "approx_gb": 3.4,
        "vram_hint": "T4 16G / L4 24G / 通用",
        "repo": "numz/SeedVR2_comfyUI",
        "url": "https://huggingface.co/numz/SeedVR2_comfyUI/resolve/main/seedvr2_ema_3b_fp8_e4m3fn.safetensors",
        "sha256": "3bf1e43ebedd570e7e7a0b1b60d6a02e105978f505c8128a241cde99a8240cff",
        "recommended": True,
        "notes": "默认轻量均衡款：速度极快、显存友好、兼容性最稳",
    },
    {
        "filename": "ema_vae_fp16.safetensors",
        "label": "SeedVR2 EMA VAE (FP16)",
        "category": "vae",
        "kind": "seedvr2",
        "size": "VAE",
        "precision": "fp16",
        "variant": "standard",
        "approx_gb": 0.5,
        "vram_hint": "全系列通用（必需）",
        "repo": "numz/SeedVR2_comfyUI",
        "url": "https://huggingface.co/numz/SeedVR2_comfyUI/resolve/main/ema_vae_fp16.safetensors",
        "sha256": "20678548f420d98d26f11442d3528f8b8c94e57ee046ef93dbb7633da8612ca1",
        "recommended": True,
        "notes": "SeedVR2 全系列共享 VAE 编解码权重",
    },
]

SEEDVR2_PRESETS = {
    "full_hd": {
        "id": "full_hd",
        "name": "满血高清推荐",
        "badge": "G4/A100/H100 · 7B Sharp FP16",
        "description": "极细发丝与 CG 线稿质感，全驻显存零卸载，大显存卡首选",
        "image": {
            "dit_model": "seedvr2_ema_7b_sharp_fp16.safetensors",
            "seedvr2_vae": "ema_vae_fp16.safetensors",
            "resolution": 2560,
            "max_resolution": 4096,
            "color_correction": "wavelet",
            "input_noise_scale": 0.08,
            "latent_noise_scale": 0.0,
            "blocks_to_swap": 0,
            "swap_io_components": False,
            "offload_device": "none",
            "encode_tiled": False,
            "encode_tile_size": 1536,
            "encode_tile_overlap": 256,
            "decode_tiled": False,
            "decode_tile_size": 1536,
            "decode_tile_overlap": 256,
            "attention_mode": "sdpa",
            "free_gpu_before_run": True,
        },
        "video": {
            "dit_model": "seedvr2_ema_7b_sharp_fp16.safetensors",
            "seedvr2_vae": "ema_vae_fp16.safetensors",
            "resolution": 1440,
            "max_resolution": 4096,
            "color_correction": "wavelet",
            "input_noise_scale": 0.08,
            "latent_noise_scale": 0.0,
            "blocks_to_swap": 0,
            "swap_io_components": False,
            "offload_device": "none",
            "encode_tiled": True,
            "encode_tile_size": 1536,
            "encode_tile_overlap": 256,
            "decode_tiled": True,
            "decode_tile_size": 1536,
            "decode_tile_overlap": 256,
            "attention_mode": "sdpa",
            "frame_batch_size": 21,
            "temporal_overlap": 3,
            "prepend_frames": 2,
            "uniform_batch_size": True,
            "video_crf": 12,
            "free_gpu_before_run": True,
        },
    },
    "balanced": {
        "id": "balanced",
        "name": "均衡高清推荐",
        "badge": "3B FP8 · 快速稳定",
        "description": "速度与画质均衡，适合日常批量出图精修与 1080p 视频提升",
        "image": {
            "dit_model": "seedvr2_ema_3b_fp8_e4m3fn.safetensors",
            "seedvr2_vae": "ema_vae_fp16.safetensors",
            "resolution": 2048,
            "max_resolution": 4096,
            "color_correction": "lab",
            "input_noise_scale": 0.05,
            "latent_noise_scale": 0.0,
            "blocks_to_swap": 0,
            "swap_io_components": False,
            "offload_device": "cpu",
            "encode_tiled": True,
            "encode_tile_size": 1024,
            "encode_tile_overlap": 128,
            "decode_tiled": True,
            "decode_tile_size": 1024,
            "decode_tile_overlap": 128,
            "attention_mode": "sdpa",
            "free_gpu_before_run": False,
        },
        "video": {
            "dit_model": "seedvr2_ema_3b_fp8_e4m3fn.safetensors",
            "seedvr2_vae": "ema_vae_fp16.safetensors",
            "resolution": 1080,
            "max_resolution": 2560,
            "color_correction": "lab",
            "input_noise_scale": 0.05,
            "latent_noise_scale": 0.0,
            "blocks_to_swap": 0,
            "swap_io_components": False,
            "offload_device": "cpu",
            "encode_tiled": True,
            "encode_tile_size": 1024,
            "encode_tile_overlap": 128,
            "decode_tiled": True,
            "decode_tile_size": 1024,
            "decode_tile_overlap": 128,
            "attention_mode": "sdpa",
            "frame_batch_size": 13,
            "temporal_overlap": 3,
            "prepend_frames": 0,
            "uniform_batch_size": True,
            "video_crf": 15,
            "free_gpu_before_run": True,
        },
    },
    "low_vram": {
        "id": "low_vram",
        "name": "低显存省心模式",
        "badge": "L4 / T4 · 深度卸载",
        "description": "32 层 BlockSwap + CPU 卸载 + 768 分块，16G~24G 显存稳跑不爆",
        "image": {
            "dit_model": "seedvr2_ema_3b_fp8_e4m3fn.safetensors",
            "seedvr2_vae": "ema_vae_fp16.safetensors",
            "resolution": 1440,
            "max_resolution": 3072,
            "color_correction": "lab",
            "input_noise_scale": 0.0,
            "latent_noise_scale": 0.0,
            "blocks_to_swap": 32,
            "swap_io_components": True,
            "offload_device": "cpu",
            "encode_tiled": True,
            "encode_tile_size": 768,
            "encode_tile_overlap": 128,
            "decode_tiled": True,
            "decode_tile_size": 768,
            "decode_tile_overlap": 128,
            "attention_mode": "sdpa",
            "free_gpu_before_run": True,
        },
        "video": {
            "dit_model": "seedvr2_ema_3b_fp8_e4m3fn.safetensors",
            "seedvr2_vae": "ema_vae_fp16.safetensors",
            "resolution": 720,
            "max_resolution": 1920,
            "color_correction": "lab",
            "input_noise_scale": 0.0,
            "latent_noise_scale": 0.0,
            "blocks_to_swap": 32,
            "swap_io_components": True,
            "offload_device": "cpu",
            "encode_tiled": True,
            "encode_tile_size": 768,
            "encode_tile_overlap": 128,
            "decode_tiled": True,
            "decode_tile_size": 768,
            "decode_tile_overlap": 128,
            "attention_mode": "sdpa",
            "frame_batch_size": 5,
            "temporal_overlap": 3,
            "prepend_frames": 0,
            "uniform_batch_size": True,
            "video_crf": 15,
            "free_gpu_before_run": True,
        },
    },
}

SEEDVR2_PARAM_KEYS = (
    "dit_model",
    "seedvr2_vae",
    "resolution",
    "max_resolution",
    "color_correction",
    "input_noise_scale",
    "latent_noise_scale",
    "blocks_to_swap",
    "swap_io_components",
    "offload_device",
    "encode_tiled",
    "encode_tile_size",
    "encode_tile_overlap",
    "decode_tiled",
    "decode_tile_size",
    "decode_tile_overlap",
    "tile_overlap",
    "attention_mode",
    "frame_batch_size",
    "temporal_overlap",
    "prepend_frames",
    "uniform_batch_size",
    "video_crf",
    "free_gpu_before_run",
    "seedvr2_preset",
)


def adapt_seedvr2(prompt: dict, object_info: dict) -> dict:
    """Adapt only SeedVR2 optional scalar inputs to the installed node schema.

    Connections, model choices and requested values are never guessed. New
    required scalar fields may use the installed extension's declared default.
    """
    prompt = copy.deepcopy(prompt)
    for node in prompt.values():
        if not node["class_type"].startswith("SeedVR2") or node["class_type"] not in object_info:
            continue
        schema = object_info[node["class_type"]].get("input", {})
        known = {**schema.get("required", {}), **schema.get("optional", {})}
        node["inputs"] = {k: v for k, v in node["inputs"].items() if k in known}
        for key, spec in schema.get("required", {}).items():
            options = spec[1] if len(spec) > 1 and isinstance(spec[1], dict) else {}
            if key not in node["inputs"] and "default" in options:
                node["inputs"][key] = copy.deepcopy(options["default"])
    return prompt


def _seedvr2_even_int(val, default, lo, hi, label, *, allow_zero=False):
    if val in (None, ""):
        return default
    if isinstance(val, bool):
        raise WorkflowError(f"{label}须为整数")
    try:
        num = float(val)
    except (TypeError, ValueError) as exc:
        raise WorkflowError(f"{label}须为整数") from exc
    if not math.isfinite(num) or num != int(num):
        raise WorkflowError(f"{label}须为整数")
    iv = int(num)
    if allow_zero and iv == 0:
        return 0
    if iv < lo or iv > hi or iv % 2 != 0:
        raise WorkflowError(f"{label}须为 {lo} 到 {hi} 之间的偶数")
    return iv


def _seedvr2_range_int(val, default, lo, hi, label):
    if val in (None, ""):
        return default
    if isinstance(val, bool):
        raise WorkflowError(f"{label}须为整数")
    try:
        num = float(val)
    except (TypeError, ValueError) as exc:
        raise WorkflowError(f"{label}须为整数") from exc
    if not math.isfinite(num) or num != int(num):
        raise WorkflowError(f"{label}须为整数")
    iv = int(num)
    if iv < lo or iv > hi:
        raise WorkflowError(f"{label}须在 {lo} 到 {hi} 之间")
    return iv


def _seedvr2_step_int(val, default, lo, hi, step, label):
    iv = _seedvr2_range_int(val, default, lo, hi, label)
    if iv % step != 0:
        raise WorkflowError(f"{label}须为 {step} 的整数倍（{lo}..{hi}）")
    return iv


def _seedvr2_range_float(val, default, lo, hi, label):
    if val in (None, ""):
        return default
    if isinstance(val, bool):
        raise WorkflowError(f"{label}须为数字")
    try:
        num = float(val)
    except (TypeError, ValueError) as exc:
        raise WorkflowError(f"{label}须为数字") from exc
    if not math.isfinite(num) or num < lo or num > hi:
        raise WorkflowError(f"{label}须在 {lo} 到 {hi} 之间")
    return round(num, 4)


def _seedvr2_bool(val, default):
    if val in (None, ""):
        return default
    if isinstance(val, bool):
        return val
    if isinstance(val, str):
        low = val.strip().lower()
        if low in ("1", "true", "yes", "on"):
            return True
        if low in ("0", "false", "no", "off"):
            return False
    return bool(val)


def normalize_seedvr2_params(p: dict, *, is_video: bool) -> dict:
    """Validate and normalize SeedVR2 settings for both single-image and video modes."""
    nested = p.get("seedvr2") if isinstance(p.get("seedvr2"), dict) else {}
    up = p.get("upscale") if (not is_video and isinstance(p.get("upscale"), dict)) else {}
    up_nested = up.get("seedvr2") if isinstance(up.get("seedvr2"), dict) else {}

    def pick(*keys, default=None):
        for k in keys:
            if k in nested and nested[k] not in (None, ""):
                return nested[k]
        for k in keys:
            if k in up_nested and up_nested[k] not in (None, ""):
                return up_nested[k]
        for k in keys:
            if k in p and p[k] not in (None, ""):
                return p[k]
        for k in keys:
            if k in up and up[k] not in (None, ""):
                return up[k]
        return default

    dit_model = str(pick("dit_model", default=SEEDVR2_DEFAULT_DIT)).strip() or SEEDVR2_DEFAULT_DIT
    seedvr2_vae = str(pick("seedvr2_vae", default=SEEDVR2_DEFAULT_VAE)).strip() or SEEDVR2_DEFAULT_VAE
    dit_model = _path(dit_model)
    seedvr2_vae = _path(seedvr2_vae)

    res_hi = 4096 if is_video else 8192
    res_default = 1080 if is_video else 2048
    raw_res = pick("resolution")
    if raw_res is None and not is_video:
        raw_res = up.get("height")
    resolution = _seedvr2_even_int(raw_res, res_default, 128, res_hi, "精修短边分辨率")
    max_resolution = _seedvr2_even_int(pick("max_resolution"), 0, 128, 8192, "最大边分辨率", allow_zero=True)

    cc = str(pick("color_correction", default="lab")).strip()
    if cc not in SEEDVR2_COLOR_CORRECTIONS:
        raise WorkflowError("不支持的 SeedVR2 色彩校正模式")

    input_noise_scale = _seedvr2_range_float(pick("input_noise_scale"), 0.0, 0.0, 1.0, "输入微调噪声")
    latent_noise_scale = _seedvr2_range_float(pick("latent_noise_scale"), 0.0, 0.0, 1.0, "潜空间噪声")

    blocks_default = 0 if is_video else 32
    blocks_to_swap = _seedvr2_range_int(pick("blocks_to_swap"), blocks_default, 0, 36, "BlockSwap 层数")
    swap_io_components = _seedvr2_bool(pick("swap_io_components"), False)

    raw_offload = str(pick("offload_device", default="cpu")).strip().lower()
    if raw_offload not in ("none", "cpu") and not (raw_offload.startswith("cuda:") and raw_offload[5:].isdigit()):
        raise WorkflowError("不支持的卸载设备（仅支持 none / cpu / cuda:N）")
    if raw_offload == "none" and (blocks_to_swap > 0 or swap_io_components):
        raw_offload = "cpu"
    offload_device = raw_offload

    encode_tiled = _seedvr2_bool(pick("encode_tiled"), True)
    decode_tiled = _seedvr2_bool(pick("decode_tiled"), True)
    encode_tile_size = _seedvr2_step_int(pick("encode_tile_size"), 1024, 64, 4096, 32, "VAE 编码分块尺寸")
    decode_tile_size = _seedvr2_step_int(pick("decode_tile_size"), 768, 64, 4096, 32, "VAE 解码分块尺寸")
    shared_overlap = pick("tile_overlap")
    encode_tile_overlap = _seedvr2_step_int(
        pick("encode_tile_overlap", default=shared_overlap), 128, 0, 1024, 32, "VAE 编码分块重叠"
    )
    decode_tile_overlap = _seedvr2_step_int(
        pick("decode_tile_overlap", default=shared_overlap), 128, 0, 1024, 32, "VAE 解码分块重叠"
    )
    if encode_tiled and encode_tile_overlap >= encode_tile_size:
        raise WorkflowError(f"VAE 编码分块重叠 {encode_tile_overlap} 必须小于分块尺寸 {encode_tile_size}")
    if decode_tiled and decode_tile_overlap >= decode_tile_size:
        raise WorkflowError(f"VAE 解码分块重叠 {decode_tile_overlap} 必须小于分块尺寸 {decode_tile_size}")

    attention_mode = str(pick("attention_mode", default="sdpa")).strip()
    if attention_mode not in SEEDVR2_ATTENTION_MODES:
        raise WorkflowError("不支持的 SeedVR2 注意力后端")

    uniform_batch_size = _seedvr2_bool(pick("uniform_batch_size"), True)

    if is_video:
        raw_fbs = nested.get("frame_batch_size")
        if raw_fbs in (None, ""):
            raw_fbs = nested.get("batch_size")
        if raw_fbs in (None, ""):
            raw_fbs = p.get("frame_batch_size")
        fbs = _seedvr2_range_int(raw_fbs, 5, 1, 65, "时序批帧数")
        if (fbs - 1) % 4 != 0:
            raise WorkflowError("时序批帧数须满足 4k+1（如 1、5、9、13、17、21、33）")
        default_overlap = 0 if fbs == 1 else min(2, fbs - 1)
        temporal_overlap = _seedvr2_range_int(pick("temporal_overlap"), default_overlap, 0, 16, "批次重叠帧数")
        if temporal_overlap >= fbs:
            raise WorkflowError(f"批次重叠帧数 {temporal_overlap} 必须小于时序批帧数 {fbs}")
        prepend_frames = _seedvr2_range_int(pick("prepend_frames"), 0, 0, 32, "前置缓冲帧数")
        video_crf = parse_video_crf(pick("video_crf"), default=15)
        free_gpu_before_run = _seedvr2_bool(pick("free_gpu_before_run"), True)
    else:
        fbs = 1
        temporal_overlap = 0
        prepend_frames = 0
        video_crf = None
        free_gpu_before_run = _seedvr2_bool(pick("free_gpu_before_run"), False)

    normalized = {
        "dit_model": dit_model,
        "seedvr2_vae": seedvr2_vae,
        "resolution": resolution,
        "max_resolution": max_resolution,
        "color_correction": cc,
        "input_noise_scale": input_noise_scale,
        "latent_noise_scale": latent_noise_scale,
        "blocks_to_swap": blocks_to_swap,
        "swap_io_components": swap_io_components,
        "offload_device": offload_device,
        "encode_tiled": encode_tiled,
        "encode_tile_size": encode_tile_size,
        "encode_tile_overlap": encode_tile_overlap,
        "decode_tiled": decode_tiled,
        "decode_tile_size": decode_tile_size,
        "decode_tile_overlap": decode_tile_overlap,
        "attention_mode": attention_mode,
        "uniform_batch_size": uniform_batch_size,
    }
    if is_video:
        normalized.update(
            frame_batch_size=fbs,
            temporal_overlap=temporal_overlap,
            prepend_frames=prepend_frames,
            video_crf=video_crf,
            free_gpu_before_run=free_gpu_before_run,
        )
    else:
        if free_gpu_before_run:
            normalized["free_gpu_before_run"] = True

    p.update(normalized)
    preset_id = pick("seedvr2_preset")
    if preset_id:
        p["seedvr2_preset"] = str(preset_id)
    p["seedvr2"] = copy.deepcopy(normalized)
    p["model"] = dit_model
    if is_video:
        p["n"] = 1
        p["batch_size"] = 1
    return normalized


def compose_ai_refinement(
    store,
    prompt: dict,
    p: dict,
    *,
    ident: str,
    required: list,
    models=None,
    resolver=None,
) -> None:
    """Stitch a secondary AI refinement workflow (e.g. SeedVR2) onto base SaveImage output."""
    up = p.get("upscale", {})
    if not (
        isinstance(up, dict)
        and up.get("enabled")
        and up.get("mode") == "ai"
        and p["mode"] not in ("seedvr2", "video_seedvr2", "supir", "upscale")
    ):
        return
    advanced_id = up.get("workflow") or "seedvr2"
    if advanced_id == ident:
        raise WorkflowError("精修工作流不能引用自身")
    up_seedvr2 = copy.deepcopy(up.get("seedvr2")) if isinstance(up.get("seedvr2"), dict) else {}
    for sk in SEEDVR2_PARAM_KEYS:
        if sk in up and up[sk] not in (None, "") and sk not in up_seedvr2:
            up_seedvr2[sk] = copy.deepcopy(up[sk])
    if "resolution" not in up_seedvr2 and up.get("height") not in (None, ""):
        up_seedvr2["resolution"] = up["height"]
    advanced_params = {
        **p,
        "workflow_id": advanced_id,
        "workflow": advanced_id,
        "image": "__generated__.png",
        "seed": p["seed"] % (2 ** 32),
        "upscale": {"enabled": False},
        "n": 1,
        "batch_size": 1,
        "resolution": up_seedvr2.get("resolution", up.get("resolution", up.get("height") or 2048)),
    }
    if up_seedvr2:
        advanced_params["seedvr2"] = up_seedvr2
    advanced = store.build(advanced_params, models=models, resolver=resolver)
    if advanced["params"].get("free_gpu_before_run"):
        p["free_gpu_before_run"] = True
    base_outputs = [key for key, node in prompt.items() if node["class_type"] == "SaveImage"]
    if not base_outputs:
        raise WorkflowError("基础工作流缺少 SaveImage，无法连接精修")
    image_link = prompt[base_outputs[-1]]["inputs"]["images"]
    secondary = advanced["prompt"]
    loads = {
        key
        for key, node in secondary.items()
        if node["class_type"] == "LoadImage" and node["inputs"].get("image") == "__generated__.png"
    }
    if not loads:
        raise WorkflowError("精修工作流需将 image 字段映射到 LoadImage.image")
    for key in base_outputs:
        del prompt[key]
    for key, node in secondary.items():
        if key in loads:
            continue
        node = copy.deepcopy(node)
        for field, value in list(node["inputs"].items()):
            if isinstance(value, list) and len(value) == 2 and str(value[0]) in secondary:
                if str(value[0]) in loads:
                    if value[1] != 0:
                        raise WorkflowError("精修工作流使用了输入 alpha mask，请直接导入组合 API 工作流")
                    node["inputs"][field] = copy.deepcopy(image_link)
                else:
                    node["inputs"][field] = ["refine_" + str(value[0]), value[1]]
        prompt["refine_" + key] = node
    for model in advanced["required_models"]:
        if model not in required:
            required.append(model)
    p["refinement_workflow"] = {"id": advanced_id, "version": advanced["workflow_version"]}
