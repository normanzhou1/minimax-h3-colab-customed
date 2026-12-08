#!/usr/bin/env python3
"""Dual prompt-rewriter download tiering & disk fallback for MiniMax H3 Colab.

Supports coexisting:
  - Qwen3.5 9B w4a8 (`qwen3_5_9b`)
  - Wuli-art Gemma4-12B-it-Abliterated H3-PE (`gemma4_12b_pe_abliterated`)
Never selects FP8 weights or non-abliterated Gemma4 weights.
"""

from pathlib import Path

QWEN_REWRITER_REPO = "dseditor/minimax-h3-studio-assets"
QWEN_REWRITER_PATH = "text_encoders/minimax_h3_rewriter_ref2va_qwen3.5_9b_w4a8.safetensors"
QWEN_REWRITER_FILE = "minimax_h3_rewriter_ref2va_qwen3.5_9b_w4a8.safetensors"

GEMMA4_PE_REPO = "Wuli-art/Gemma4-for-MiniMax-H3-Prompt-Extend"
GEMMA4_PE_INT8_PATH = "Gemma-4-12B-it-Abliterated/gemma4_12b_it_Abliterated_h3_pe_int8.safetensors"
GEMMA4_PE_BF16_PATH = "Gemma-4-12B-it-Abliterated/gemma4_12b_it_Abliterated_h3_pe_bf16.safetensors"
GEMMA4_PE_INT8_FILE = "gemma4_12b_it_Abliterated_h3_pe_int8.safetensors"
GEMMA4_PE_BF16_FILE = "gemma4_12b_it_Abliterated_h3_pe_bf16.safetensors"


def resolve_rewriter_downloads(
    gpu_tier: str,
    free_gb: float,
    include_rewriter: bool = True,
    enable_gemma4: bool = True,
    gemma4_precision: str = "auto",
) -> dict:
    tier = (gpu_tier or "l4").strip().lower()
    prec_req = (gemma4_precision or "auto").strip().lower()
    free = float(free_gb)
    warnings: list[str] = []

    if tier == "t4" or not include_rewriter:
        return {
            "specs": [],
            "available_keys": [],
            "gemma4_file": "",
            "gemma4_precision": "",
            "warnings": warnings,
        }

    specs: list[tuple[str, str, str]] = [
        (QWEN_REWRITER_REPO, QWEN_REWRITER_PATH, "text_encoders"),
    ]
    available_keys = ["qwen3_5_9b"]
    gemma4_file = ""
    gemma4_prec = ""

    if enable_gemma4:
        if tier in ("l4", "a100_40g"):
            if free >= 90.0:
                if prec_req == "bf16":
                    warnings.append(
                        f"⚠️ 当前档位 {tier.upper()} 显存有限，Gemma4-12B-Abliterated 已自动锁定为 INT8 量化版"
                    )
                specs.append((GEMMA4_PE_REPO, GEMMA4_PE_INT8_PATH, "text_encoders"))
                available_keys.append("gemma4_12b_pe_abliterated")
                gemma4_file = GEMMA4_PE_INT8_FILE
                gemma4_prec = "int8"
            else:
                warnings.append(
                    f"⚠️ 可用磁盘仅 {free:.1f} GiB (< 90 GiB)，已跳过 Gemma4-12B-Abliterated 下载，仅保留 Qwen3.5 9B w4a8"
                )
        elif tier == "a100_80g":
            if prec_req == "bf16" and free >= 125.0:
                specs.append((GEMMA4_PE_REPO, GEMMA4_PE_BF16_PATH, "text_encoders"))
                available_keys.append("gemma4_12b_pe_abliterated")
                gemma4_file = GEMMA4_PE_BF16_FILE
                gemma4_prec = "bf16"
            elif free >= 115.0:
                if prec_req == "bf16":
                    warnings.append(
                        f"⚠️ A100 80GB 可用磁盘仅 {free:.1f} GiB (< 125 GiB)，Gemma4-12B-Abliterated 已自动降级为 INT8 版"
                    )
                specs.append((GEMMA4_PE_REPO, GEMMA4_PE_INT8_PATH, "text_encoders"))
                available_keys.append("gemma4_12b_pe_abliterated")
                gemma4_file = GEMMA4_PE_INT8_FILE
                gemma4_prec = "int8"
            else:
                warnings.append(
                    f"⚠️ A100 80GB 可用磁盘仅 {free:.1f} GiB (< 115 GiB)，已跳过 Gemma4-12B-Abliterated 下载，仅保留 Qwen3.5 9B w4a8"
                )

    return {
        "specs": specs,
        "available_keys": available_keys,
        "gemma4_file": gemma4_file,
        "gemma4_precision": gemma4_prec,
        "warnings": warnings,
    }


def detect_installed_rewriters(comfy_dir: str | Path, gemma4_file: str = "") -> tuple[list[str], str]:
    te_dir = Path(comfy_dir) / "models" / "text_encoders"
    keys: list[str] = []
    if (te_dir / QWEN_REWRITER_FILE).is_file():
        keys.append("qwen3_5_9b")

    detected_gemma = ""
    candidates = [gemma4_file] if gemma4_file else []
    for c in (GEMMA4_PE_BF16_FILE, GEMMA4_PE_INT8_FILE):
        if c not in candidates:
            candidates.append(c)
    for cand in candidates:
        if cand and (te_dir / cand).is_file():
            detected_gemma = cand
            keys.append("gemma4_12b_pe_abliterated")
            break
    return keys, detected_gemma
