#!/usr/bin/env python3
"""Download Anima base model, text encoder, and VAE into ComfyUI/models/.

Controlled by ENABLE_ANIMA env var (default "1") or --force CLI flag.
Supports resuming interrupted downloads, skipping existing non-empty files,
and optional Google Drive cache copying/syncing.
"""

import argparse
import os
import shutil
import sys
from pathlib import Path


def _is_enabled(val: str) -> bool:
    return val.strip().lower() not in ("0", "false", "no", "off", "")


def _resolve_repo_file(api, repo_id: str, preferred_paths: list[str], basename: str, repo_files: list[str] | None) -> tuple[str, list[str] | None]:
    if repo_files is None:
        try:
            repo_files = api.list_repo_files(repo_id=repo_id)
        except Exception as e:
            print(f"[setup_anima] Warning: could not list files in {repo_id}: {e}", file=sys.stderr)
            return preferred_paths[0], None
    for candidate in preferred_paths:
        if candidate in repo_files:
            return candidate, repo_files
    for f in repo_files:
        if Path(f).name == basename:
            return f, repo_files
    return preferred_paths[0], repo_files


def main() -> int:
    parser = argparse.ArgumentParser(description="Setup Anima models for ComfyUI")
    parser.add_argument("--comfy-dir", default=os.environ.get("COMFY_DIR", "/content/ComfyUI"), help="Path to ComfyUI root")
    parser.add_argument("--drive-cache", default=os.environ.get("ANIMA_DRIVE_CACHE", ""), help="Optional Drive cache folder")
    parser.add_argument("--force", action="store_true", help="Run even if ENABLE_ANIMA=0")
    args = parser.parse_args()

    if not args.force and not _is_enabled(os.environ.get("ENABLE_ANIMA", "1")):
        print("[setup_anima] ENABLE_ANIMA is disabled; skipping Anima model download.")
        return 0

    try:
        from huggingface_hub import HfApi, hf_hub_download
    except ImportError:
        print("[setup_anima] Error: huggingface_hub is required. Install via: pip install huggingface_hub", file=sys.stderr)
        return 1

    comfy_dir = Path(args.comfy_dir)
    cache_dir = Path(args.drive_cache) if args.drive_cache else None
    if cache_dir:
        cache_dir.mkdir(parents=True, exist_ok=True)

    repo_id = os.environ.get("ANIMA_REPO", "circlestone-labs/Anima")
    hf_token = os.environ.get("HF_TOKEN") or None

    specs = [
        {
            "filename": os.environ.get("ANIMA_UNET", "anima-base-v1.0.safetensors"),
            "folder": "diffusion_models",
            "candidates": [
                f"split_files/diffusion_models/{os.environ.get('ANIMA_UNET', 'anima-base-v1.0.safetensors')}",
                os.environ.get("ANIMA_UNET", "anima-base-v1.0.safetensors"),
            ],
        },
        {
            "filename": os.environ.get("ANIMA_CLIP", "qwen_3_06b_base.safetensors"),
            "folder": "text_encoders",
            "candidates": [
                f"split_files/text_encoders/{os.environ.get('ANIMA_CLIP', 'qwen_3_06b_base.safetensors')}",
                os.environ.get("ANIMA_CLIP", "qwen_3_06b_base.safetensors"),
            ],
        },
        {
            "filename": os.environ.get("ANIMA_VAE", "qwen_image_vae.safetensors"),
            "folder": "vae",
            "candidates": [
                f"split_files/vae/{os.environ.get('ANIMA_VAE', 'qwen_image_vae.safetensors')}",
                os.environ.get("ANIMA_VAE", "qwen_image_vae.safetensors"),
            ],
        },
    ]

    api = HfApi(token=hf_token)
    repo_files: list[str] | None = None
    hf_staging = comfy_dir.parent / "hf_anima_cache"

    for spec in specs:
        fname = spec["filename"]
        target = comfy_dir / "models" / spec["folder"] / fname
        target.parent.mkdir(parents=True, exist_ok=True)

        if target.is_file() and target.stat().st_size > 0:
            size_gb = target.stat().st_size / (1024 ** 3)
            print(f"[setup_anima] Skip existing {spec['folder']}/{fname} ({size_gb:.2f} GiB)")
            continue

        cached = (cache_dir / fname) if cache_dir else None
        if cached and cached.is_file() and cached.stat().st_size > 0:
            print(f"[setup_anima] Copying from Drive cache: {cached}")
            shutil.copy2(str(cached), str(target))
        else:
            repo_path, repo_files = _resolve_repo_file(api, repo_id, spec["candidates"], fname, repo_files)
            print(f"[setup_anima] Downloading {repo_id}:{repo_path} -> {target}")
            downloaded = Path(
                hf_hub_download(
                    repo_id=repo_id,
                    filename=repo_path,
                    local_dir=str(hf_staging),
                    token=hf_token,
                )
            )
            shutil.move(str(downloaded), str(target))

        if cached and not cached.is_file() and target.is_file():
            print(f"[setup_anima] Saving copy to Drive cache: {cached}")
            shutil.copy2(str(target), str(cached))

        size_gb = target.stat().st_size / (1024 ** 3)
        print(f"[setup_anima] Ready: {spec['folder']}/{fname} ({size_gb:.2f} GiB)")

    print("[setup_anima] All Anima model files ready.")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
