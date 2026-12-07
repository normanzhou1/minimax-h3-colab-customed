#!/usr/bin/env python3
"""Safely mount Google Drive custom LoRA folder into ComfyUI without overwriting built-in H3 LoRAs."""

import argparse
import os
import sys
from pathlib import Path


def _count_safetensors(folder: Path) -> int:
    if not folder.is_dir():
        return 0
    return sum(1 for p in folder.rglob("*.safetensors") if p.is_file())


def _mount_symlink(drive_lora_dir: Path, comfy_dir: Path, subdir: str) -> None:
    loras_root = comfy_dir / "models" / "loras"
    loras_root.mkdir(parents=True, exist_ok=True)
    link_path = loras_root / subdir

    if link_path.is_symlink():
        link_path.unlink()
    elif link_path.exists():
        # Never delete a real directory that might contain user files.
        print(
            f"[mount_loras] Warning: {link_path} already exists as a real path (not symlink); skipping.",
            file=sys.stderr,
        )
        return

    os.symlink(str(drive_lora_dir), str(link_path), target_is_directory=True)
    print(f"[mount_loras] Symlinked {link_path} -> {drive_lora_dir}")


def _mount_yaml(drive_lora_dir: Path, comfy_dir: Path) -> None:
    yaml_path = comfy_dir / "extra_model_paths.yaml"
    block_header = "h3_custom_loras:"
    block = (
        f"{block_header}\n"
        f"  base_path: {drive_lora_dir.parent}\n"
        f"  loras: {drive_lora_dir.name}\n"
    )
    if yaml_path.is_file():
        existing = yaml_path.read_text(encoding="utf-8")
        if block_header in existing:
            print(f"[mount_loras] {yaml_path} already contains {block_header}; keeping existing entry.")
            return
        content = existing.rstrip() + "\n\n" + block
    else:
        content = block
    yaml_path.write_text(content, encoding="utf-8")
    print(f"[mount_loras] Updated {yaml_path} with custom LoRA path: {drive_lora_dir}")


def main() -> int:
    parser = argparse.ArgumentParser(description="Mount Google Drive custom LoRAs for ComfyUI")
    parser.add_argument(
        "--drive-lora-dir",
        default=os.environ.get("H3_LORA_DIR", "/content/drive/MyDrive/H3_LoRAs"),
        help="Google Drive directory containing custom .safetensors LoRAs",
    )
    parser.add_argument(
        "--comfy-dir",
        default=os.environ.get("COMFY_DIR", "/content/ComfyUI"),
        help="Path to ComfyUI root",
    )
    parser.add_argument("--subdir", default="custom_drive", help="Subdirectory name under ComfyUI/models/loras/")
    parser.add_argument("--mode", choices=("symlink", "yaml"), default="symlink", help="Mount mode")
    args = parser.parse_args()

    drive_lora_dir = Path(args.drive_lora_dir)
    comfy_dir = Path(args.comfy_dir)

    drive_root = Path("/content/drive/MyDrive")
    if str(drive_lora_dir).startswith("/content/drive/") and not drive_root.exists():
        print("[mount_loras] Google Drive is not mounted (/content/drive/MyDrive missing); skipping custom LoRA mount.")
        return 0

    drive_lora_dir.mkdir(parents=True, exist_ok=True)
    if args.mode == "symlink":
        _mount_symlink(drive_lora_dir, comfy_dir, args.subdir)
    else:
        _mount_yaml(drive_lora_dir, comfy_dir)

    count = _count_safetensors(drive_lora_dir)
    print(f"[mount_loras] Discovered {count} .safetensors file(s) in {drive_lora_dir}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
