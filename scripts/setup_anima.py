#!/usr/bin/env python3
"""Download Anima base model, text encoder, VAE, and optional Turbo LoRA into ComfyUI/models/.

Controlled by ENABLE_ANIMA env var (default "1") or --force CLI flag.
Supports resuming interrupted downloads, skipping existing non-empty files,
and optional Google Drive cache copying/syncing.
Can be imported and called directly in Colab via download_anima_models() so
huggingface_hub displays native tqdm progress bars.
"""

import argparse
import os
import shutil
import sys
from pathlib import Path


def _is_enabled(val: str) -> bool:
    return val.strip().lower() not in ("0", "false", "no", "off", "")


def _resolve_repo_file(
    api,
    repos: list[str],
    preferred_paths: list[str],
    basename: str,
    repo_files_cache: dict[str, list[str]],
) -> tuple[str, str]:
    for repo_id in repos:
        if repo_id not in repo_files_cache:
            try:
                repo_files_cache[repo_id] = api.list_repo_files(repo_id=repo_id)
            except Exception as e:
                print(f"[setup_anima] Warning: could not list files in {repo_id}: {e}", file=sys.stderr, flush=True)
                repo_files_cache[repo_id] = []
        files = repo_files_cache[repo_id]
        for candidate in preferred_paths:
            if candidate in files:
                return repo_id, candidate
        for f in files:
            if Path(f).name == basename:
                return repo_id, f
    return repos[0], preferred_paths[0]


def download_anima_models(
    comfy_dir: str | Path = "/content/ComfyUI",
    drive_cache: str | Path = "",
    force: bool = False,
    include_turbo: bool = True,
) -> int:
    if not force and not _is_enabled(os.environ.get("ENABLE_ANIMA", "1")):
        print("[setup_anima] ENABLE_ANIMA is disabled; skipping Anima model download.", flush=True)
        return 0

    try:
        from huggingface_hub import HfApi, hf_hub_download
    except ImportError:
        print("[setup_anima] Error: huggingface_hub is required. Install via: pip install huggingface_hub", file=sys.stderr, flush=True)
        return 1

    comfy_path = Path(comfy_dir)
    cache_dir = Path(drive_cache) if drive_cache else None
    if cache_dir:
        cache_dir.mkdir(parents=True, exist_ok=True)

    repo_id = os.environ.get("ANIMA_REPO", "circlestone-labs/Anima")
    turbo_repo = os.environ.get("ANIMA_TURBO_REPO", "circlestone-labs/Anima-Official-LoRAs")
    hf_token = os.environ.get("HF_TOKEN") or None

    unet_name = os.environ.get("ANIMA_UNET", "anima-base-v1.0.safetensors")
    clip_name = os.environ.get("ANIMA_CLIP", "qwen_3_06b_base.safetensors")
    vae_name = os.environ.get("ANIMA_VAE", "qwen_image_vae.safetensors")
    turbo_name = os.environ.get("ANIMA_TURBO_LORA", "anima-turbo-lora-v0.2.safetensors")

    specs = [
        {
            "filename": unet_name,
            "folder": "diffusion_models",
            "repos": [repo_id],
            "candidates": [f"split_files/diffusion_models/{unet_name}", unet_name],
        },
        {
            "filename": clip_name,
            "folder": "text_encoders",
            "repos": [repo_id],
            "candidates": [f"split_files/text_encoders/{clip_name}", clip_name],
        },
        {
            "filename": vae_name,
            "folder": "vae",
            "repos": [repo_id],
            "candidates": [f"split_files/vae/{vae_name}", vae_name],
        },
    ]
    if include_turbo:
        specs.append({
            "filename": turbo_name,
            "folder": "loras/anima",
            "repos": [turbo_repo, "watanbe4112/Anima_Turbo_LoRA", repo_id],
            "candidates": [turbo_name, f"loras/{turbo_name}", f"split_files/loras/{turbo_name}"],
        })

    api = HfApi(token=hf_token)
    repo_files_cache: dict[str, list[str]] = {}
    hf_staging = comfy_path.parent / "hf_anima_cache"
    total = len(specs)

    for idx, spec in enumerate(specs, 1):
        fname = spec["filename"]
        target = comfy_path / "models" / spec["folder"] / fname
        target.parent.mkdir(parents=True, exist_ok=True)

        if target.is_file() and target.stat().st_size > 0:
            size_gb = target.stat().st_size / (1024 ** 3)
            print(f"[setup_anima] [{idx}/{total}] Skip existing {spec['folder']}/{fname} ({size_gb:.2f} GiB)", flush=True)
            continue

        cached = (cache_dir / fname) if cache_dir else None
        if cached and cached.is_file() and cached.stat().st_size > 0:
            print(f"[setup_anima] [{idx}/{total}] Copying from Drive cache: {cached}", flush=True)
            shutil.copy2(str(cached), str(target))
        else:
            chosen_repo, repo_path = _resolve_repo_file(
                api, spec["repos"], spec["candidates"], fname, repo_files_cache
            )
            print(f"[setup_anima] [{idx}/{total}] Downloading {chosen_repo}:{repo_path} -> {target}", flush=True)
            downloaded = Path(
                hf_hub_download(
                    repo_id=chosen_repo,
                    filename=repo_path,
                    local_dir=str(hf_staging),
                    token=hf_token,
                )
            )
            shutil.move(str(downloaded), str(target))

        if cached and not cached.is_file() and target.is_file():
            print(f"[setup_anima] [{idx}/{total}] Saving copy to Drive cache: {cached}", flush=True)
            shutil.copy2(str(target), str(cached))

        size_gb = target.stat().st_size / (1024 ** 3)
        print(f"[setup_anima] [{idx}/{total}] Ready: {spec['folder']}/{fname} ({size_gb:.2f} GiB)", flush=True)

    print("[setup_anima] All Anima model files ready.", flush=True)
    return 0


def main() -> int:
    parser = argparse.ArgumentParser(description="Setup Anima models for ComfyUI")
    parser.add_argument("--comfy-dir", default=os.environ.get("COMFY_DIR", "/content/ComfyUI"), help="Path to ComfyUI root")
    parser.add_argument("--drive-cache", default=os.environ.get("ANIMA_DRIVE_CACHE", ""), help="Optional Drive cache folder")
    parser.add_argument("--force", action="store_true", help="Run even if ENABLE_ANIMA=0")
    parser.add_argument("--no-turbo", action="store_true", help="Skip downloading Anima Turbo LoRA")
    args = parser.parse_args()
    return download_anima_models(
        comfy_dir=args.comfy_dir,
        drive_cache=args.drive_cache,
        force=args.force,
        include_turbo=not args.no_turbo,
    )


if __name__ == "__main__":
    raise SystemExit(main())
