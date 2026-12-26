"""Built-in ComfyUI workflow definitions (SDXL, MOSS, ESRGAN, SeedVR2 single-image & video)."""
from __future__ import annotations

from .node_adapters import WorkflowError, _path
from .seedvr2 import SEEDVR2_DEFAULT_DIT, SEEDVR2_DEFAULT_VAE

BUILTINS = [
    ("sdxl-txt2img", "SDXL 文生图 / 多 LoRA", "txt2img"),
    ("sdxl-img2img", "SDXL 图生图", "img2img"),
    ("sdxl-inpaint", "SDXL 局部修复", "inpaint"),
    ("sdxl-hires", "SDXL Latent 高清重绘", "hires"),
    ("esrgan", "ESRGAN 独立超分", "upscale"),
    ("seedvr2", "SeedVR2 单图 AI 精修", "seedvr2"),
    ("video-seedvr2", "SeedVR2 视频 AI 精修", "video_seedvr2"),
    ("supir", "SUPIR（导入 API 工作流）", "supir"),
]

BUILTIN_WORKFLOWS = BUILTINS


def build_builtin_workflow(p: dict, resolve, catalog=None) -> dict:
    """Construct native ComfyUI API graph for built-in modes."""
    graph: dict = {}

    def add(cls, **inputs):
        key = str(len(graph) + 1)
        graph[key] = {"class_type": cls, "inputs": inputs}
        return [key, 0]

    def save(image):
        add("SaveImage", images=image, filename_prefix="DrawingStudio")
        return graph

    mode = p["mode"]
    up = p.get("upscale", {})
    up = up if isinstance(up, dict) else {}
    if p.get("face_restore"):
        raise WorkflowError("基础 SDXL 工作流未连接修脸节点；请导入带 FaceDetailer/修脸节点的 API 工作流并映射参数")
    if mode == "supir":
        raise WorkflowError(
            "SUPIR 节点版本和模型组合不同；请安装 ComfyUI-SUPIR 并导入其官方 API 工作流，映射 image/prompt/seed 等字段"
        )

    def esrgan(image, options):
        source = image
        model = add(
            "UpscaleModelLoader",
            model_name=resolve(options.get("model") or p.get("upscale_model"), "upscale_models"),
        )
        image = add("ImageUpscaleWithModel", upscale_model=model, image=image)
        width = options.get("width", p.get("target_width"))
        if width:
            image = add(
                "ImageScale",
                image=image,
                upscale_method="lanczos",
                width=int(width),
                height=int(options.get("height", p.get("target_height", 0))),
                crop="disabled",
            )
        elif options.get("scale", p.get("scale")) is not None:
            scaled = add(
                "ImageScaleBy",
                image=source,
                upscale_method="lanczos",
                scale_by=float(options.get("scale", p.get("scale"))),
            )
            size = add("GetImageSize", image=scaled)
            image = add(
                "ImageScale",
                image=image,
                upscale_method="lanczos",
                width=size,
                height=[size[0], 1],
                crop="disabled",
            )
        return image

    if mode == "video_seedvr2":
        video = add("LoadVideo", file=_path(p.get("source_video", "")))
        components = add("GetVideoComponents", video=video)
        dit = add(
            "SeedVR2LoadDiTModel",
            model=resolve(p.get("dit_model", SEEDVR2_DEFAULT_DIT), "seedvr2"),
            device="cuda:0",
            blocks_to_swap=int(p.get("blocks_to_swap", 0)),
            swap_io_components=bool(p.get("swap_io_components", False)),
            offload_device=str(p.get("offload_device", "cpu")),
            cache_model=False,
            attention_mode=str(p.get("attention_mode", "sdpa")),
        )
        vae = add(
            "SeedVR2LoadVAEModel",
            model=resolve(p.get("seedvr2_vae", SEEDVR2_DEFAULT_VAE), "seedvr2"),
            device="cuda:0",
            encode_tiled=bool(p.get("encode_tiled", True)),
            encode_tile_size=int(p.get("encode_tile_size", 1024)),
            encode_tile_overlap=int(p.get("encode_tile_overlap", 128)),
            decode_tiled=bool(p.get("decode_tiled", True)),
            decode_tile_size=int(p.get("decode_tile_size", 768)),
            decode_tile_overlap=int(p.get("decode_tile_overlap", 128)),
            tile_debug="false",
            offload_device=str(p.get("offload_device", "cpu")),
            cache_model=False,
        )
        upscaled = add(
            "SeedVR2VideoUpscaler",
            image=[components[0], 0],
            dit=dit,
            vae=vae,
            seed=p["seed"],
            resolution=int(p.get("resolution", 1080)),
            max_resolution=int(p.get("max_resolution", 0)),
            batch_size=int(p.get("frame_batch_size", 5)),
            uniform_batch_size=bool(p.get("uniform_batch_size", True)),
            color_correction=str(p.get("color_correction", "lab")),
            temporal_overlap=int(p.get("temporal_overlap", 2)),
            prepend_frames=int(p.get("prepend_frames", 0)),
            input_noise_scale=float(p.get("input_noise_scale", 0.0)),
            latent_noise_scale=float(p.get("latent_noise_scale", 0.0)),
            offload_device=str(p.get("offload_device", "cpu")),
            enable_debug=False,
        )
        created = add("CreateVideo", images=upscaled, fps=[components[0], 2], audio=[components[0], 1])
        add("SaveVideo", video=created, filename_prefix="video/SeedVR2", format="auto", **{"format.codec": "auto"})
        return graph

    if mode in ("upscale", "seedvr2"):
        image = add("LoadImage", image=_path(p.get("image", "")))
        if int(p["batch_size"]) != 1:
            image = add("RepeatImageBatch", image=image, amount=int(p["batch_size"]))
        if mode == "seedvr2":
            dit = add(
                "SeedVR2LoadDiTModel",
                model=resolve(p.get("dit_model", SEEDVR2_DEFAULT_DIT), "seedvr2"),
                device="cuda:0",
                blocks_to_swap=int(p.get("blocks_to_swap", 32)),
                swap_io_components=bool(p.get("swap_io_components", False)),
                offload_device=str(p.get("offload_device", "cpu")),
                cache_model=False,
                attention_mode=str(p.get("attention_mode", "sdpa")),
            )
            vae = add(
                "SeedVR2LoadVAEModel",
                model=resolve(p.get("seedvr2_vae", SEEDVR2_DEFAULT_VAE), "seedvr2"),
                device="cuda:0",
                encode_tiled=bool(p.get("encode_tiled", True)),
                encode_tile_size=int(p.get("encode_tile_size", 1024)),
                encode_tile_overlap=int(p.get("encode_tile_overlap", 128)),
                decode_tiled=bool(p.get("decode_tiled", True)),
                decode_tile_size=int(p.get("decode_tile_size", 768)),
                decode_tile_overlap=int(p.get("decode_tile_overlap", 128)),
                tile_debug="false",
                offload_device=str(p.get("offload_device", "cpu")),
                cache_model=False,
            )
            image = add(
                "SeedVR2VideoUpscaler",
                image=image,
                dit=dit,
                vae=vae,
                seed=p["seed"],
                resolution=int(p.get("resolution", 2048)),
                max_resolution=int(p.get("max_resolution", 0)),
                batch_size=1,
                uniform_batch_size=bool(p.get("uniform_batch_size", True)),
                color_correction=str(p.get("color_correction", "lab")),
                temporal_overlap=0,
                prepend_frames=0,
                input_noise_scale=float(p.get("input_noise_scale", 0.0)),
                latent_noise_scale=float(p.get("latent_noise_scale", 0.0)),
                offload_device=str(p.get("offload_device", "cpu")),
                enable_debug=False,
            )
        else:
            image = esrgan(image, up)
        return save(image)

    if mode in ("img2img", "inpaint") and not p.get("image"):
        raise WorkflowError("图生图 / 局部修复需要先上传或选择参考底图")

    model_ref = p.get("model") or p.get("checkpoint")
    matched_model = next(
        (
            m
            for m in (catalog or [])
            if model_ref in (m.get("id"), m.get("name"), m.get("filename"), m.get("comfy_name"))
        ),
        None,
    )
    matched_kind = str((matched_model or {}).get("kind") or "")
    matched_name = str((matched_model or {}).get("filename") or (matched_model or {}).get("name") or model_ref or "")
    is_moss = (matched_kind in ("diffusion_models", "unet") and "moss" in matched_name.lower()) or (
        isinstance(model_ref, str) and "moss_image" in model_ref.lower()
    )

    if is_moss:
        unet_name = resolve(model_ref, "diffusion_models")
        unet = add("UNETLoader", unet_name=unet_name, weight_dtype="default")
        shift_val = float(p["shift"]) if p.get("shift") is not None else (3.5 if "sft" in unet_name.lower() else 5.0)
        p["shift"] = shift_val
        model = add("ModelSamplingAuraFlow", model=unet, shift=shift_val, sampling="flow")
        for lora in p["loras"]:
            if isinstance(lora, str):
                lora = {"name": lora}
            if lora.get("enabled", True) is False:
                continue
            strength = float(lora.get("strength_model", lora.get("strength", lora.get("weight", 0.8))))
            model = add(
                "LoraLoaderModelOnly",
                model=model,
                lora_name=resolve(lora.get("id") or lora.get("name"), "loras"),
                strength_model=strength,
            )
        clip = add(
            "CLIPLoader",
            clip_name=resolve(p.get("clip_model") or "qwen3.5_9b_int8_convrot.safetensors", "text_encoders"),
            type="moss_image",
            device="default",
        )
        vae = add("VAELoader", vae_name=resolve(p.get("vae") or "flux2-vae.safetensors", "vae"))
    else:
        checkpoint = add("CheckpointLoaderSimple", ckpt_name=resolve(model_ref, "checkpoints"))
        model, clip, vae = checkpoint, [checkpoint[0], 1], [checkpoint[0], 2]
        for lora in p["loras"]:
            if isinstance(lora, str):
                lora = {"name": lora}
            if lora.get("enabled", True) is False:
                continue
            strength = float(lora.get("strength", lora.get("weight", 1.0)))
            model = add(
                "LoraLoader",
                model=model,
                clip=clip,
                lora_name=resolve(lora.get("id") or lora.get("name"), "loras"),
                strength_model=float(lora.get("strength_model", strength)),
                strength_clip=float(lora.get("strength_clip", strength)),
            )
            clip = [model[0], 1]
        if p.get("vae"):
            vae = add("VAELoader", vae_name=resolve(p["vae"], "vae"))

    positive = add("CLIPTextEncode", text=p["prompt"], clip=clip)
    negative = add("CLIPTextEncode", text=p["negative_prompt"], clip=clip)
    source_image = None
    mask = None
    if mode in ("img2img", "inpaint") or (mode == "hires" and p.get("image")):
        source_image = add("LoadImage", image=_path(p.get("image", "")))
        if mode == "inpaint":
            if p.get("mask"):
                mask_image = add("LoadImage", image=_path(p["mask"]))
                mask = add("ImageToMask", image=mask_image, channel=p.get("mask_channel", "red"))
            else:
                mask = [source_image[0], 1]
            if is_moss:
                encoded = add("VAEEncode", pixels=source_image, vae=vae)
                grow = int(p.get("grow_mask_by", 8))
                if grow != 0:
                    mask = add("GrowMask", mask=mask, expand=grow, tapered_corners=True)
                latent = add("SetLatentNoiseMask", samples=encoded, mask=mask)
            else:
                latent = add(
                    "VAEEncodeForInpaint",
                    pixels=source_image,
                    vae=vae,
                    mask=mask,
                    grow_mask_by=p.get("grow_mask_by", 6),
                )
        else:
            latent = add("VAEEncode", pixels=source_image, vae=vae)
        if int(p["batch_size"]) != 1:
            latent = add("RepeatLatentBatch", samples=latent, amount=int(p["batch_size"]))
    else:
        empty_cls = "EmptyFlux2LatentImage" if is_moss else "EmptyLatentImage"
        latent = add(empty_cls, width=int(p["width"]), height=int(p["height"]), batch_size=int(p["batch_size"]))

    def sample(latent, denoise, steps=None):
        return add(
            "KSampler",
            model=model,
            positive=positive,
            negative=negative,
            latent_image=latent,
            seed=p["seed"],
            steps=int(steps or p["steps"]),
            cfg=float(p["cfg"]),
            sampler_name=p["sampler"],
            scheduler=p["scheduler"],
            denoise=float(denoise),
        )

    latent = sample(latent, p["denoise"] if source_image else 1.0)
    if mode == "hires" or (up.get("enabled") and up.get("mode") in ("latent", "hires")):
        latent = add(
            "LatentUpscaleBy",
            samples=latent,
            upscale_method=up.get("method", "bislerp"),
            scale_by=float(up.get("scale", p.get("scale", 2.0))),
        )
        latent = sample(latent, up.get("denoise", p.get("hires_denoise", 0.35)), up.get("steps"))
    image = add("VAEDecode", samples=latent, vae=vae)
    if mode == "inpaint" and p.get("composite", True):
        image = add(
            "ImageCompositeMasked",
            destination=source_image,
            source=image,
            x=0,
            y=0,
            resize_source=is_moss,
            mask=mask,
        )
    if up.get("enabled") and up.get("mode", "standard") in ("standard", "esrgan", "fast"):
        image = esrgan(image, up)
    return save(image)


_builtin = build_builtin_workflow
