#!/usr/bin/env python3
"""Four-tier GPU VRAM detection and model precision selection for MiniMax H3 Colab."""

INT8_UNET = "Minimax-h3_Singularity_x_10Eros-Max_PRISM_int8.safetensors"
INT8_UNET_REPO = "OliviaRossi/Minimax-h3_Singularity-x-10Eros-Max_PRISM"

BF16_UNET = "minimax_h3_ref2va_pruned_bf16.safetensors"
BF16_UNET_PATH = f"diffusion_models/{BF16_UNET}"
COMFY_H3_REPO = "Comfy-Org/MiniMax-H3"

VAE_INT8 = "minimax_h3_video_vae_int8_convrot.safetensors"
VAE_INT8_PATH = f"vae/{VAE_INT8}"

VAE_FP16 = "minimax_h3_video_vae_fp16.safetensors"
VAE_FP16_PATH = f"vae/{VAE_FP16}"

VALID_TIERS = ("t4", "l4", "a100_40g", "a100_80g")


def detect_gpu_tier(cap, vram_gb: float, drv_major: int, free_gb: float, override: str = "auto") -> dict:
    ov = (override or "auto").strip().lower()
    if ov in VALID_TIERS:
        tier = ov
    else:
        if tuple(cap) < (8, 0) or float(vram_gb) < 20.0 or int(drv_major) < 580:
            tier = "t4"
        elif float(vram_gb) < 38.0:
            tier = "l4"
        elif float(vram_gb) < 70.0:
            tier = "a100_40g"
        else:
            tier = "a100_80g"

    downgraded = False
    warning = ""
    if tier == "a100_80g" and float(free_gb) < 100.0:
        tier = "a100_40g"
        downgraded = True
        warning = f"⚠️ A100 80GB 可用磁盘仅 {free_gb} GiB (< 100 GiB)，已自动降级为 a100_40g（int8_convrot + fp16 VAE）"

    if tier == "t4":
        return {
            "tier": "t4",
            "is_t4": True,
            "downgraded": downgraded,
            "warning": warning,
            "unet": "",
            "video_vae": "",
            "use_ck_attention": False,
            "precision_label": "仅 Anima",
            "default_resolution": "720P",
            "default_fast": True,
        }
    if tier == "l4":
        return {
            "tier": "l4",
            "is_t4": False,
            "downgraded": downgraded,
            "warning": warning,
            "unet": INT8_UNET,
            "video_vae": VAE_INT8,
            "use_ck_attention": False,
            "precision_label": "INT8",
            "default_resolution": "720P",
            "default_fast": True,
        }
    if tier == "a100_40g":
        return {
            "tier": "a100_40g",
            "is_t4": False,
            "downgraded": downgraded,
            "warning": warning,
            "unet": INT8_UNET,
            "video_vae": VAE_FP16,
            "use_ck_attention": False,
            "precision_label": "INT8+FP16",
            "default_resolution": "1344x768",
            "default_fast": False,
        }
    return {
        "tier": "a100_80g",
        "is_t4": False,
        "downgraded": downgraded,
        "warning": warning,
        "unet": BF16_UNET,
        "video_vae": VAE_FP16,
        "use_ck_attention": True,
        "precision_label": "BF16+CK",
        "default_resolution": "1344x768",
        "default_fast": False,
    }


def tier_download_specs(tier: str) -> list[tuple[str, str, str]]:
    t = (tier or "l4").strip().lower()
    if t == "t4":
        return []
    if t == "a100_80g":
        return [
            (COMFY_H3_REPO, BF16_UNET_PATH, "diffusion_models"),
            (COMFY_H3_REPO, VAE_FP16_PATH, "vae"),
        ]
    if t == "a100_40g":
        return [
            (INT8_UNET_REPO, INT8_UNET, "diffusion_models"),
            (COMFY_H3_REPO, VAE_FP16_PATH, "vae"),
        ]
    return [
        (INT8_UNET_REPO, INT8_UNET, "diffusion_models"),
        (COMFY_H3_REPO, VAE_INT8_PATH, "vae"),
    ]
