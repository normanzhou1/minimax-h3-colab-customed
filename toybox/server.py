"""H3 Toybox - a cute web frontend for MiniMax H3 on top of a running ComfyUI.

Modes
  ref     Ref2VA: up to 9 images / 3 videos / 3 audios as references (@图片1 ...).
          One tray video can be marked "extend": its tail is pinned into the head of the
          new clip (H3 Motion Context) and the result is joined back onto the source.
  frames  I2VA / FL2VA / L2VA: first frame, last frame, or both (MiniMaxH3ImageToVideo).
  text    T2VA: text only.

Run with ComfyUI's embedded python (stdlib + PIL + av, all already installed):
    F:\\CUI\\python_embeded\\python.exe -I server.py
then open http://127.0.0.1:8190
"""
import argparse
import base64
import copy
import io
import json
import mimetypes
import os
import random
import re
import shutil
import socket
import struct
import subprocess
import sys
import threading
import time
import urllib.error
import urllib.parse
import urllib.request
import uuid
import zipfile
import zlib
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path

try:
    import av
except ImportError:
    av = None

try:
    from PIL import Image, ImageOps
except ImportError:
    Image = None
    ImageOps = None

MOCK_MODE = "--mock" in sys.argv
T4_COMPAT_MODE = ("--t4-compat" in sys.argv) or (
    os.environ.get("H3_T4_COMPAT", "").strip().lower() in ("1", "true", "yes", "on")
)
COMFY_DIR = Path(os.environ.get("COMFY_DIR", "")) if os.environ.get("COMFY_DIR") else None


def is_t4_compat(cfg=None):
    return bool(T4_COMPAT_MODE or (cfg or {}).get("t4_compat"))

ROOT = Path(__file__).resolve().parent
STATIC = ROOT / "static"
TEMPLATE_PATH = ROOT / "WF.json"
# Everything the user makes lives under DATA (Colab points it at Google Drive so a dropped runtime loses nothing).
DATA = Path(os.environ.get("H3TOYBOX_DATA") or ROOT)
LIBRARY = DATA / "library"
OUTPUTS = DATA / "outputs"
CONFIG_PATH = DATA / "config.json"
JOBS_PATH = DATA / "jobs.json"
FOLDERS_PATH = LIBRARY / "folders.json"
STATS_PATH = DATA / "stats.json"
# API keys are kept apart from the settings, so settings can sync to Drive while keys stay local.
SECRETS_PATH = Path(os.environ.get("H3TOYBOX_SECRETS") or DATA / "secrets.json")
PORT = int(os.environ.get("H3TOYBOX_PORT", 8190))
FPS = 24

IMAGE_EXT = {".png", ".jpg", ".jpeg", ".webp", ".bmp"}
VIDEO_EXT = {".mp4", ".mov", ".webm", ".mkv", ".avi"}
AUDIO_EXT = {".wav", ".mp3", ".flac", ".ogg", ".m4a", ".aac"}

DEFAULT_CONFIG = {
    "comfy_url": os.environ.get("COMFY_URL", "http://127.0.0.1:8188"),
    "comfy_input_dir": str(COMFY_DIR / "input") if COMFY_DIR else r"F:\CUI\ComfyUI\input",
    "guides": {
        "ref": str(ROOT / "guides" / "VIDEO_PROMPT_WRITING_GUIDE_ref_en.md"),
        "base": str(ROOT / "guides" / "VIDEO_PROMPT_WRITING_GUIDE_base_en.md"),
    },
    "skills_dir": (
        str(COMFY_DIR / "custom_nodes" / "minimax-h3-seedance-music3-prompt-enhancer-t8" / "directional_skills")
        if COMFY_DIR
        else r"F:\CUI\ComfyUI\custom_nodes\minimax-h3-seedance-music3-prompt-enhancer-t8\directional_skills"
    ),
    "rewriter": {
        "model": "minimax_h3_rewriter_ref2va_qwen3.5_9b_w4a8.safetensors",
        "thinking": False,
        "mtp": "auto",
        "max_length": 8192,
        "temperature": 0.7,
        "top_p": 0.8,
        "top_k": 20,
        "image_side": 768,
        "video_frames": 8,
        # local = the quantized H3 rewriter inside ComfyUI; gemini / openai = remote endpoints
        "provider": "local",
        "gemini": {"api_key": "", "model": "gemini-3.8-flash"},
        "openai": {"base_url": "", "api_key": "", "model": ""},
    },
    "rewriters": {
        "active": "qwen3_5_9b",
        "qwen3_5_9b": {
            "label": "Qwen3.5 9B w4a8（轻量极速 · Ref2VA）",
            "model": "minimax_h3_rewriter_ref2va_qwen3.5_9b_w4a8.safetensors",
            "type": "local",
            "precision": "w4a8",
        },
        "gemma4_12b_pe_abliterated": {
            "label": "Gemma4 12B H3-PE 去审查版（全模式 · 细节更强）",
            "model": os.environ.get("H3_GEMMA4_PE_FILE") or "gemma4_12b_it_Abliterated_h3_pe_int8.safetensors",
            "type": "local",
            "precision": os.environ.get("H3_GEMMA4_PE_PRECISION") or "int8",
            "workflows": {
                "fl2va": str(ROOT / "workflows" / "minimax_h3_gemma4_pe_fl2va.json"),
                "ref2va": str(ROOT / "workflows" / "minimax_h3_gemma4_pe_ref2va.json"),
            },
        },
        "openai_api": {
            "label": "外部 API / 本地 Ollama",
            "type": "openai",
        },
    },
    # 快速模式 (default on): fewer SelfLift steps, half at low resolution and half at high
    "steps": {"normal": [12, 6], "fast": [8, 4]},
    # LoRA node ids in WF.json. "drama" LoRAs always apply; "action" LoRAs apply only
    # when motion intensity is on, with strength = template strength * multiplier.
    "loras": {
        "drama": ["53", "400", "404"],
        "action": ["342", "344", "343"],
        "style_anime": ["405"],
        "anti_burn": ["406"],
    },
    "long_video": {"anti_burn_strength": 0.5, "audio_crossfade": 0.15},
    "intensity_multipliers": {"low": 0.6, "mid": 1.0, "high": 1.3},
    # extension (H3 Motion Context): frames of the source tail pinned into the new clip
    "extend": {
        "context_length": "22",
        "audio_context_length": 18,
        "tail_seconds": 3.0,
        "hold": "pinned",
        "geiru_drop": False,
        "sound_release": 12,
    },
    # Colab: unload the 9B rewriter right after it answers, so it never sits in RAM next to the H3 models
    "free_after_rewrite": False,
    # 🤖 短片 Agent: the planner that turns refs + one instruction into a segment contract.
    # openai = any OpenAI-compatible server (the local MoE on llama.cpp by default);
    # gemini = Google API, key read from key_file at call time (never copied into config or the browser)
    "agent": {
        "provider": "openai",
        "director_backend": "openai",
        "segment_rewriter": "qwen3_5_9b",
        "base_url": "https://api.deepseek.com/v1",
        "api_key": "",
        "model": "deepseek-chat",
        "supports_vision": False,
        "use_rewriter_openai": False,
        "gemini_model": "gemini-3.5-flash-lite",
        "gemini_key_file": "",
        "temperature": 0.6,
        "max_seconds": 60,
    },
    "anima": {
        "workflow_path": os.environ.get("ANIMA_WORKFLOW") or str(ROOT.parent / "workflows" / "anima_api.json"),
        "unet": os.environ.get("ANIMA_UNET", "anima-base-v1.0.safetensors"),
        "clip": os.environ.get("ANIMA_CLIP", "qwen_3_06b_base.safetensors"),
        "clip_type": "stable_diffusion",
        "vae": os.environ.get("ANIMA_VAE", "qwen_image_vae.safetensors"),
        "sampler": "er_sde",
        "scheduler": "simple",
        "turbo_lora": os.environ.get("ANIMA_TURBO_LORA_REL", "anima/anima-turbo-lora-v0.2.safetensors"),
        "turbo_steps": 10,
        "turbo_cfg": 1.0,
        "turbo_sampler": "euler",
        "turbo_scheduler": "simple",
        "lora_dir": os.environ.get("H3_LORA_DIR", ""),
    },
    # 🖼 图片 tab: Qwen-Image 2.1 with ComfyUI's own template wiring (TextEncodeQwenImage21 + KSampler, cfg 1)
    "image": {
        # qwen = Qwen-Image 2.1 (desktop); ph3 = P-H3-Image, a LoRA on the H3 model (Colab: +10 GB instead of +20 GB)
        "engine": "qwen",
        "ph3": {
            "unet": "Minimax-h3_Singularity_x_10Eros-Max_PRISM_int8.safetensors",
            "lora": "p-h3-image_lora_bf16.safetensors",
            "clip": "p-h3-image_text_encoder_int8_convrot.safetensors",
            "vae": "p-h3-image_vae_int8_convrot.safetensors",
            "sigmas": "1.0, 0.984753, 0.967905, 0.951688, 0.925372, 0.881923, 0.810083, 0.528718, 0.0",
            "spec": str(ROOT / "guides" / "p_h3_image_spec.txt"),
        },
        "unet": "qwen_image_2.1_int8_convrot.safetensors",
        "clip": "qwen3vl_8b_int8_convrot.safetensors",
        "vae": "qwen_image_2.1_vae_bf16.safetensors",
        "steps": 25,
        "cfg": 1.0,
        "spec_t2i": str(ROOT / "guides" / "qwen_image_2.1_t2i_spec.txt"),
        "spec_edit": str(ROOT / "guides" / "qwen_image_2.1_edit_spec.txt"),
    },
    "t4_compat": False,
    "gpu_tier": os.environ.get("H3_GPU_TIER", "t4" if T4_COMPAT_MODE else "l4"),
    "h3_unet": os.environ.get("H3_UNET_NAME", "Minimax-h3_Singularity_x_10Eros-Max_PRISM_int8.safetensors"),
    "h3_video_vae": os.environ.get("H3_VIDEO_VAE_NAME", "minimax_h3_video_vae_int8_convrot.safetensors"),
    "h3_use_ck_attention": os.environ.get("H3_USE_CK_ATTN", "0").strip().lower() in ("1", "true", "yes", "on"),
}
# long side of a generated picture, per size button
IMAGE_SIZES = {"1K": 1024, "1.3K": 1344, "1.6K": 1664, "2K": 2048, "2.7K": 2720}  # P-H3 is best at 2K+

# Node ids in WF.json that the server rewires
N_COND, N_SAMPLER, N_SCHED, N_SHIFT, N_BRIDGE = "265", "397", "261", "333", "402"
N_UNET, N_ATTN = "192", "331"
N_VAE, N_AVAE, N_CLIP, N_LEN, N_SECONDS = "36", "37", "38", "250", "259"
N_DECODE, N_ADECODE = "253", "254"
PREVIEW_ONLY = ("401", "329", "364", "51", "252")  # ChunkFeedForward + preview override + VHS + sample inputs
N_IMG_ENC, N_IMG_SAMPLER, N_IMG_SAVE = "ienc", "isamp", "isave"  # node ids of the 🖼 图片 graph
N_ANIMA_SAMPLER, N_ANIMA_SAVE = "8", "10"  # node ids of the 🎨 Anima graph

SYSTEM_REF = (
    "You enhance prompts for reference-conditioned video and audio generation (Ref2VA). "
    "Infer reference roles from the user's prompt and supplied media. "
    "Preserve intent and explicit constraints while adding relevant visual and sound details. "
    "Follow the guide below and return only its six sections in order, "
    "with plain-text headers on separate lines and no Markdown fences.\n\n"
)
SYSTEM_BASE = (
    "You enhance prompts for video and audio generation ({task}). "
    "Preserve intent and explicit constraints while adding relevant visual and sound details. "
    "Follow the guide below. Return the alignment instruction line if the task has one, then only the three core "
    "sections integrated_multimodal_description, overall_soundscape and non_diegetic_music, "
    "with plain-text headers and no Markdown fences.\n\n"
)
LABEL = {"image": "Picture", "video": "Video", "audio": "Audio"}
CHINESE_NAME = {"image": "图片", "video": "视频", "audio": "音频"}
# @图片1 / @视频1 / @音频1, plus H3Easy-style @Image1 / @Video1 / @Audio1
MENTION_RE = re.compile(r"@(圖片|图片|Image|影片|视频|Video|音訊|音频|Audio)\s?(\d+)", re.IGNORECASE)
MENTION_KIND = {"图片": "image", "图片": "image", "image": "image", "视频": "video", "视频": "video",
                "video": "video", "音频": "audio", "音频": "audio", "audio": "audio"}
ASPECTS = {"16:9": (16, 9), "9:16": (9, 16), "1:1": (1, 1), "4:3": (4, 3), "3:4": (3, 4), "21:9": (21, 9)}
VISION = "<|vision_start|><|image_pad|><|vision_end|>"
# Display names follow the T8 enhancer's docs/directional-skills.md
SKILL_NAMES = {
    "wushu_combat": "Jojocodex-武術打鬥", "high_density_combat": "土豆-高密度连续攻防",
    "continuous_combat": "Fisher-连续戰鬥长镜头", "cinematic_gunfight": "兔子-电影枪戰导演",
    "ning_wenwu": "寧版-文武双全", "drama_scene": "戏剧场面｜关係与潛台词",
    "situational_drama": "情境戏剧｜处境与铺墊回收", "zhenzhen_pov": "貞貞-POV剧情导演",
}

lock = threading.Lock()


def load_json(path, default):
    if path.exists():
        return json.loads(path.read_text(encoding="utf-8"))
    return copy.deepcopy(default)


def save_json(path, data):
    tmp = path.with_suffix(".tmp")
    tmp.write_text(json.dumps(data, ensure_ascii=False, indent=1), encoding="utf-8")
    tmp.replace(path)


def deep_merge(base, extra):
    for k, v in extra.items():
        if isinstance(v, dict) and isinstance(base.get(k), dict):
            deep_merge(base[k], v)
        else:
            base[k] = v
    return base


API_KEYS = (("rewriter", "gemini"), ("rewriter", "openai"))


def _get_secret_refs(cfg):
    return [
        ("gemini", cfg.get("rewriter", {}).get("gemini", {})),
        ("openai", cfg.get("rewriter", {}).get("openai", {})),
        ("agent_openai", cfg.get("agent", {})),
    ]


def load_config():
    saved = load_json(CONFIG_PATH, {})
    saved.pop("guide_path", None)  # H3 Studio's single-guide key
    cfg = deep_merge(copy.deepcopy(DEFAULT_CONFIG), saved)
    secrets = load_json(SECRETS_PATH, {})
    for secret_key, sect in _get_secret_refs(cfg):
        if isinstance(sect, dict) and secrets.get(secret_key):
            sect["api_key"] = secrets[secret_key]
    return cfg


def public_config(cfg):
    """Config for the browser: API keys are never sent back, only whether one is stored."""
    out = copy.deepcopy(cfg)
    for _, sect in _get_secret_refs(out):
        if isinstance(sect, dict):
            sect["has_key"] = bool(sect.get("api_key"))
            sect["api_key"] = ""
    return out


def save_config(new):
    """An empty api_key from the form keeps the stored key; "__CLEAR__" removes it."""
    old = load_config()
    new = {k: new[k] for k in DEFAULT_CONFIG if k in new}
    secrets = {}
    old_map = dict(_get_secret_refs(old))
    for secret_key, sect in _get_secret_refs(new):
        if isinstance(sect, dict):
            sect.pop("has_key", None)
            key = sect.get("api_key", "")
            resolved = "" if key == "__CLEAR__" else key.strip() or old_map[secret_key].get("api_key", "")
            sect.pop("api_key", None)
        else:
            resolved = old_map[secret_key].get("api_key", "")
        if resolved:
            secrets[secret_key] = resolved
    stored = deep_merge(load_json(CONFIG_PATH, {}), new)
    for _, sect in _get_secret_refs(stored):  # keys written by older versions into config.json
        if isinstance(sect, dict):
            sect.pop("api_key", None)
    save_json(CONFIG_PATH, stored)
    if secrets or SECRETS_PATH.exists():
        SECRETS_PATH.parent.mkdir(parents=True, exist_ok=True)
        save_json(SECRETS_PATH, secrets)


def restore_inputs(cfg):
    """Library assets also live in ComfyUI's input folder. A fresh runtime (or a new ComfyUI) starts with
    that folder empty while the library on Drive is intact, so put the copies back before the first job."""
    inp = Path(cfg["comfy_input_dir"])
    if not inp.is_dir():
        return 0
    restored = 0
    for item in library_index():
        dest, src = inp / item["comfy_name"], LIBRARY / item["file"]
        if not dest.exists() and src.exists():
            shutil.copyfile(src, dest)
            restored += 1
    return restored


# ---------------------------------------------------------------- ComfyUI client

def comfy(cfg, path, payload=None, timeout=60):
    url = cfg["comfy_url"].rstrip("/") + path
    data = None if payload is None else json.dumps(payload).encode("utf-8")
    req = urllib.request.Request(url, data=data, headers={"Content-Type": "application/json"})
    with urllib.request.urlopen(req, timeout=timeout) as r:
        return json.load(r)


def queue_prompt(cfg, wf):
    try:
        return comfy(cfg, "/prompt", {"prompt": wf, "client_id": MONITOR.client_id})["prompt_id"]
    except urllib.error.HTTPError as e:
        raise RuntimeError("ComfyUI 拒絕了工作流：" + e.read().decode("utf-8", "replace")[:2000])


def history_entry(cfg, prompt_id):
    return comfy(cfg, f"/history/{prompt_id}").get(prompt_id)


def wait_prompt(cfg, prompt_id, timeout=1800):
    t0 = time.time()
    while time.time() - t0 < timeout:
        entry = history_entry(cfg, prompt_id)
        if entry:
            if entry["status"].get("status_str") == "error":
                raise RuntimeError(execution_error(entry))
            return entry
        time.sleep(1.0)
    raise RuntimeError("等待 ComfyUI 逾时")


def execution_error(entry):
    for name, msg in entry["status"].get("messages", []):
        if name == "execution_error":
            return f"{msg.get('node_type')}: {msg.get('exception_message', '').strip()}"
    return "ComfyUI 执行失败"


def comfy_download(cfg, fileinfo, dest):
    q = urllib.parse.urlencode({"filename": fileinfo["filename"], "subfolder": fileinfo.get("subfolder", ""),
                                "type": fileinfo.get("type", "output")})
    with urllib.request.urlopen(cfg["comfy_url"].rstrip("/") + "/view?" + q, timeout=600) as r, open(dest, "wb") as f:
        shutil.copyfileobj(r, f)


# ---------------------------------------------------------------- progress monitor (stdlib websocket)

class Monitor(threading.Thread):
    """Listens to ComfyUI's websocket so jobs can show their stage, step and a time estimate.

    Prompts are queued with this client id, so ComfyUI sends their progress events here.
    """

    def __init__(self):
        super().__init__(daemon=True)
        self.client_id = "h3toybox-" + uuid.uuid4().hex[:8]
        self.state = {}          # prompt_id -> live state
        self.connected = False
        self.mutex = threading.Lock()

    def run(self):
        while True:
            try:
                self.listen(load_config()["comfy_url"])
            except Exception:
                pass
            self.connected = False
            time.sleep(3)

    def listen(self, comfy_url):
        u = urllib.parse.urlparse(comfy_url)
        host, port = u.hostname, u.port or (443 if u.scheme == "https" else 80)
        sock = socket.create_connection((host, port), timeout=30)
        if u.scheme == "https":
            import ssl
            sock = ssl.create_default_context().wrap_socket(sock, server_hostname=host)
        key = base64.b64encode(os.urandom(16)).decode()
        sock.sendall((f"GET {u.path.rstrip('/')}/ws?clientId={self.client_id} HTTP/1.1\r\nHost: {host}:{port}\r\n"
                      f"Upgrade: websocket\r\nConnection: Upgrade\r\nSec-WebSocket-Key: {key}\r\n"
                      "Sec-WebSocket-Version: 13\r\n\r\n").encode())
        head = b""
        while b"\r\n\r\n" not in head:
            chunk = sock.recv(1024)
            if not chunk:
                raise ConnectionError("websocket handshake failed")
            head += chunk
        if b" 101 " not in head.split(b"\r\n", 1)[0]:
            raise ConnectionError("websocket refused")
        buf = head.split(b"\r\n\r\n", 1)[1]
        sock.settimeout(None)
        self.connected = True

        def read(n):
            nonlocal buf
            while len(buf) < n:
                chunk = sock.recv(65536)
                if not chunk:
                    raise ConnectionError("websocket closed")
                buf += chunk
            out, buf = buf[:n], buf[n:]
            return out

        while True:
            b1, b2 = read(2)
            opcode, length = b1 & 0x0F, b2 & 0x7F
            if length == 126:
                length = struct.unpack(">H", read(2))[0]
            elif length == 127:
                length = struct.unpack(">Q", read(8))[0]
            mask = read(4) if b2 & 0x80 else None
            payload = read(length)
            if mask:
                payload = bytes(c ^ mask[i % 4] for i, c in enumerate(payload))
            if opcode == 8:
                raise ConnectionError("websocket closed")
            if opcode == 9:  # ping -> masked pong
                m = os.urandom(4)
                sock.sendall(bytes([0x8A, 0x80 | len(payload)]) + m + bytes(c ^ m[i % 4] for i, c in enumerate(payload)))
            elif opcode == 1:
                try:
                    self.handle(json.loads(payload))
                except Exception:
                    pass

    def handle(self, msg):
        kind, data = msg.get("type"), msg.get("data") or {}
        pid = data.get("prompt_id")
        if not pid:
            return
        now = time.time()
        with self.mutex:
            st = self.state.setdefault(pid, {"started": None, "node": None, "node_since": None, "steps": [],
                                             "max": 0, "nodes_seen": {}, "done": False})
            if kind == "execution_start":
                st["started"] = now
            elif kind == "executing":
                node = data.get("node")
                if st["node"] is not None and st["node_since"]:
                    st["nodes_seen"][st["node"]] = now - st["node_since"]
                st["node"], st["node_since"] = node, now
                if node is None:
                    st["done"] = True
            elif kind == "progress":
                if data.get("node") in (N_SAMPLER, N_IMG_SAMPLER, N_ANIMA_SAMPLER):
                    st["max"] = data.get("max", 0)
                    if not st["steps"] or st["steps"][-1][1] != data.get("value"):
                        st["steps"].append((now, data.get("value")))
            elif kind in ("execution_success", "execution_error", "execution_interrupted"):
                st["done"] = True
                st["finished"] = now

    def snapshot(self, pid):
        with self.mutex:
            st = self.state.get(pid)
            return copy.deepcopy(st) if st else None


MONITOR = Monitor()

# Defaults measured on an RTX 5090 at 1664x928, 124 frames, 6 low + 6 high SelfLift steps.
REF_WORK = 1664 * 928 * 124
DEFAULT_STATS = {"pre": 12.0, "low_step": 3.4, "high_step": 8.9, "transition": 1.6, "post": 16.0,
                 "rewrite": 25.0, "runs": 0}


def work_of(job):
    return max(1.0, job.get("width", 1280) * job.get("height", 720) * (float(job.get("seconds", 5)) * FPS + 1))


def scales(job):
    r = work_of(job) / REF_WORK
    return r ** 1.0, r ** 1.25  # linear parts (load/decode), attention-ish parts (sampling)


def sampler_steps(job):
    total = int(job.get("steps", 12))
    low = int(job.get("transition_step", 6))
    return low, total - low


def estimate(job, st, stats):
    """Returns (stage, percent 0-100, eta seconds or None)."""
    lin, att = scales(job)
    n_low, n_high = sampler_steps(job)
    pre = stats["pre"] * lin
    low_step, high_step = stats["low_step"] * att, stats["high_step"] * att
    post = stats["post"] * lin + (12 if job.get("extend") else 0)
    full = pre + n_low * low_step + stats["transition"] + n_high * high_step + post
    now = time.time()
    if not st or not st.get("started"):
        return "queued", 0, full
    elapsed = now - st["started"]
    steps = st["steps"]
    node = st.get("node")
    if not steps:
        if node in (N_DECODE, N_ADECODE) or (node and st["nodes_seen"].get(N_SAMPLER)):
            remain = max(2.0, post - (now - (st["node_since"] or now)))
            stage = "decode"
        else:
            remain = max(3.0, pre - elapsed) + n_low * low_step + stats["transition"] + n_high * high_step + post
            stage = "prepare"
    else:
        v = steps[-1][1]
        durs = [steps[i][0] - steps[i - 1][0] for i in range(1, len(steps))]
        low_durs = [d for (t, s), d in zip(steps[1:], durs) if s <= n_low]
        high_durs = [d for (t, s), d in zip(steps[1:], durs) if s > n_low + 1]
        if low_durs:
            low_step = sorted(low_durs)[len(low_durs) // 2]
            high_step = low_step * stats["high_step"] / stats["low_step"]
        if high_durs:
            high_step = sorted(high_durs)[len(high_durs) // 2]
        since = now - steps[-1][0]
        if node == N_SAMPLER and v < n_low + n_high:
            stage = "low" if v < n_low else "high"
            if v < n_low:
                remain = max(0.0, (n_low - v) * low_step - since) + stats["transition"] + n_high * high_step + post
            else:
                remain = max(0.0, (n_low + n_high - v) * high_step - since) + post
        else:
            stage = "decode"
            remain = max(2.0, post - (now - (st["node_since"] or now)))
    percent = max(1, min(99, int(100 * elapsed / (elapsed + remain))))
    return stage, percent, remain


def learn(job, st):
    """Fold a finished job's measured stage times into stats.json (exponential moving average)."""
    steps = st.get("steps") or []
    if not st.get("started") or len(steps) < 3:
        return
    lin, att = scales(job)
    n_low, n_high = sampler_steps(job)
    first_step = steps[0][0]
    durs = [(steps[i][1], steps[i][0] - steps[i - 1][0]) for i in range(1, len(steps))]
    low = [d for s, d in durs if s <= n_low]
    high = [d for s, d in durs if s > n_low + 1]
    end = st.get("finished") or time.time()
    sample = {"pre": max(0.0, first_step - st["started"]) / lin, "post": max(0.0, end - steps[-1][0]) / lin}
    if low:
        sample["low_step"] = sorted(low)[len(low) // 2] / att
    if high:
        sample["high_step"] = sorted(high)[len(high) // 2] / att
    if job.get("extend"):
        sample["post"] = max(0.0, sample["post"] - 12 / lin)
    with lock:
        stats = load_json(STATS_PATH, DEFAULT_STATS)
        for k, v in sample.items():
            stats[k] = round(stats[k] * 0.6 + v * 0.4, 3) if stats.get("runs") else round(v, 3)
        stats["runs"] = stats.get("runs", 0) + 1
        save_json(STATS_PATH, stats)


# ---------------------------------------------------------------- asset library

def library_index():
    return load_json(LIBRARY / "library.json", [])


def probe_video(path):
    with av.open(str(path)) as c:
        stream = c.streams.video[0]
        duration = float(stream.duration * stream.time_base) if stream.duration else float(c.duration or 0) / av.time_base
        fps = float(stream.average_rate or 0)
        return duration, fps, len(c.streams.audio) > 0, stream.codec_context.width, stream.codec_context.height


def video_frames(path, count):
    """Sample frames uniformly like post_vllm.sample_video; returns [(timestamp, PIL.Image)]."""
    duration, fps, *_ = probe_video(path)
    last = max(0.0, duration - max(0.1, 1 / fps if fps > 0 else 0.1))
    if fps > 0:
        count = max(1, min(count, round(duration * fps)))
    stamps = [round(last * i / (count - 1), 6) for i in range(count)] if count > 1 else [0.0]
    out = []
    with av.open(str(path)) as c:
        stream = c.streams.video[0]
        for ts in stamps:
            c.seek(int(ts / stream.time_base), stream=stream, backward=True)
            frame = None
            for f in c.decode(stream):
                frame = f
                if f.time is not None and f.time >= ts:
                    break
            if frame is not None:
                out.append((ts, frame.to_image()))
    return duration, out


def last_frame(path):
    """The final decodable frame of a video."""
    frame = None
    with av.open(str(path)) as c:
        stream = c.streams.video[0]
        duration = probe_video(path)[0]
        c.seek(int(max(0.0, duration - 1.5) / stream.time_base), stream=stream, backward=True)
        for f in c.decode(stream):
            frame = f
    if frame is None:
        raise ValueError("读不到延伸视频的最后一格")
    return frame.to_image()


def add_asset(cfg, filename, body, folder=None):
    ext = Path(filename).suffix.lower()
    kind = "image" if ext in IMAGE_EXT else "video" if ext in VIDEO_EXT else "audio" if ext in AUDIO_EXT else None
    if kind is None:
        raise ValueError(f"不支援的文件格式：{ext}")
    asset_id = uuid.uuid4().hex[:10]
    LIBRARY.mkdir(exist_ok=True)
    stored = LIBRARY / f"{asset_id}{ext}"
    stored.write_bytes(body)
    item = {"id": asset_id, "name": Path(filename).name, "kind": kind, "file": stored.name,
            "comfy_name": f"h3fe_{asset_id}{ext}", "created": time.time(), "folder": folder or None}
    thumb = LIBRARY / f"{asset_id}_thumb.jpg"
    if kind == "image":
        if Image is not None:
            with Image.open(stored) as im:
                im = ImageOps.exif_transpose(im).convert("RGB")
                item["width"], item["height"] = im.size
                im.thumbnail((360, 360))
                im.save(thumb, quality=85)
            item["thumb"] = thumb.name
        else:
            if body[:8] == b"\x89PNG\r\n\x1a\n" and len(body) >= 24:
                item["width"], item["height"] = struct.unpack(">II", body[16:24])
            item["thumb"] = stored.name
    elif kind == "video":
        if av is None or Image is None:
            raise RuntimeError("需要 av 与 Pillow 套件才能解析视频素材")
        duration, fps, has_audio, w, h = probe_video(stored)
        item.update(duration=round(duration, 2), fps=round(fps, 2), has_audio=has_audio, width=w, height=h)
        frames = video_frames(stored, 1)[1]
        if frames:
            im = frames[0][1].convert("RGB")
            im.thumbnail((360, 360))
            im.save(thumb, quality=85)
            item["thumb"] = thumb.name
    inp_dir = Path(cfg["comfy_input_dir"])
    if inp_dir.is_dir():
        shutil.copyfile(stored, inp_dir / item["comfy_name"])
    with lock:
        index = library_index()
        index.insert(0, item)
        save_json(LIBRARY / "library.json", index)
    return item


def add_output_to_library(cfg, job_id, folder=None):
    job = next((j for j in load_json(JOBS_PATH, []) if j["id"] == job_id), None)
    if not job or job.get("status") != "done":
        raise ValueError("这个工作还没有完成的视频")
    if job.get("mock_output"):
        known = next((i for i in library_index() if i.get("from_job") == job_id), None)
        if known:
            return known
        src_path = OUTPUTS / job["mock_output"]
        body = src_path.read_bytes()
        item = add_asset(cfg, src_path.name, body, folder)
        with lock:
            index = library_index()
            for i in index:
                if i["id"] == item["id"]:
                    i["from_job"] = job_id
            save_json(LIBRARY / "library.json", index)
        return dict(item, from_job=job_id)
    if job.get("image"):
        # 🎬 变成视频 and ＋加入素材库 on the same picture must not stack up copies in the library
        known = next((i for i in library_index() if i.get("from_job") == job_id), None)
        if known:
            return known
        tmp = OUTPUTS / f"_lib_{job_id}.png"
        comfy_download(cfg, job["image"], tmp)
        body = tmp.read_bytes()
        tmp.unlink(missing_ok=True)
        item = add_asset(cfg, job["image"]["filename"], body, folder)
        with lock:
            index = library_index()
            for i in index:
                if i["id"] == item["id"]:
                    i["from_job"] = job_id
            save_json(LIBRARY / "library.json", index)
        return dict(item, from_job=job_id)
    if job.get("full_video"):
        body, name = (OUTPUTS / job["full_video"]).read_bytes(), job["full_video"]
    else:
        v = job["video"]
        tmp = OUTPUTS / f"_lib_{job_id}.mp4"
        comfy_download(cfg, v, tmp)
        body, name = tmp.read_bytes(), v["filename"]
        tmp.unlink(missing_ok=True)
    return add_asset(cfg, name, body, folder)


def delete_asset(cfg, asset_id):
    with lock:
        index = library_index()
        item = next((i for i in index if i["id"] == asset_id), None)
        if item is None:
            return
        index.remove(item)
        save_json(LIBRARY / "library.json", index)
    for name in (item["file"], item.get("thumb")):
        if name:
            (LIBRARY / name).unlink(missing_ok=True)
    (Path(cfg["comfy_input_dir"]) / item["comfy_name"]).unlink(missing_ok=True)


def folder_action(b):
    """Create / rename / delete a library folder. Deleting a folder moves its assets back to the top level."""
    with lock:
        folders = load_json(FOLDERS_PATH, [])
        act = b.get("action")
        if act == "create":
            name = (b.get("name") or "").strip() or "新文件夹"
            folders.append({"id": uuid.uuid4().hex[:8], "name": name[:40], "created": time.time()})
        elif act == "rename":
            for f in folders:
                if f["id"] == b.get("id"):
                    f["name"] = ((b.get("name") or "").strip() or f["name"])[:40]
        elif act == "delete":
            folders = [f for f in folders if f["id"] != b.get("id")]
            index = library_index()
            for item in index:
                if item.get("folder") == b.get("id"):
                    item["folder"] = None
            save_json(LIBRARY / "library.json", index)
        else:
            raise ValueError("未知的文件夹动作")
        save_json(FOLDERS_PATH, folders)
        return folders


def move_assets(ids, folder):
    with lock:
        if folder and folder not in {f["id"] for f in load_json(FOLDERS_PATH, [])}:
            raise ValueError("文件夹不存在")
        index = library_index()
        for item in index:
            if item["id"] in ids:
                item["folder"] = folder or None
        save_json(LIBRARY / "library.json", index)
        return index


# ---------------------------------------------------------------- references

def asset(asset_id):
    item = next((i for i in library_index() if i["id"] == asset_id), None)
    if item is None:
        raise ValueError("素材已经不在素材库里了")
    return item


def resolve_mentions(text, tray):
    """Map @图片N mentions (N = position among tray items of that kind) to compact H3 tags.

    The extension source video is not a reference, so it is skipped when numbering.
    Only mentioned assets are used, numbered by first mention, like H3Easy's per-segment binding.
    Returns (text_with_tags, {"image": [...], "video": [...], "audio": [...]}).
    """
    index = {i["id"]: i for i in library_index()}
    by_kind = {"image": [], "video": [], "audio": []}
    for entry in tray:
        item = index.get(entry["id"])
        if item and not entry.get("extend"):
            by_kind[item["kind"]].append(dict(item, use_audio=entry.get("use_audio", True)))
    chosen = {"image": [], "video": [], "audio": []}
    assigned = {}

    def repl(m):
        kind = MENTION_KIND[m.group(1).lower() if m.group(1).isascii() else m.group(1)]
        n = int(m.group(2))
        pool = by_kind[kind]
        if not 1 <= n <= len(pool):
            raise ValueError(f"找不到参考素材 {m.group(0)}")
        key = (kind, n)
        if key not in assigned:
            chosen[kind].append(pool[n - 1])
            assigned[key] = len(chosen[kind])
        return f"<{LABEL[kind]} {assigned[key]}>"

    return MENTION_RE.sub(repl, text), chosen


def extend_source(req):
    """The tray video marked for extension (ref mode only), or None."""
    if req.get("mode", "ref") != "ref":
        return None
    marked = [t for t in req.get("tray", []) if t.get("extend")]
    if len(marked) > 1:
        raise ValueError("一次只能标记一支视频作为延伸")
    if not marked:
        return None
    item = asset(marked[0]["id"])
    if item["kind"] != "video":
        raise ValueError("只有视频可以标记为延伸")
    return item


def extend_last_frame(cfg, src):
    """Save the source's last frame into ComfyUI's input folder; the new clip continues from it."""
    name = f"h3t_last_{src['id']}.jpg"
    path = Path(cfg["comfy_input_dir"]) / name
    if not path.exists():
        last_frame(LIBRARY / src["file"]).convert("RGB").save(path, quality=95)
    return {"id": f"last_{src['id']}", "name": "延伸来源最后一格", "kind": "image", "comfy_name": name,
            "path": str(path), "extend_frame": True}


def collect(cfg, req, text):
    """Resolve the request into (tagged_text, chosen media, task, extend source)."""
    mode = req.get("mode", "ref")
    if mode == "ref":
        tagged, chosen = resolve_mentions(text, req.get("tray", []))
        src = extend_source(req)
        if src:
            chosen["image"].append(extend_last_frame(cfg, src))
        return tagged, chosen, "Ref2VA", src
    chosen = {"image": [], "video": [], "audio": []}
    if mode == "frames":
        first, last = req.get("first_id"), req.get("last_id")
        if not first and not last:
            raise ValueError("首尾帧模式至少要放一张首帧或尾帧")
        for asset_id in (first, last):
            if asset_id:
                item = asset(asset_id)
                if item["kind"] != "image":
                    raise ValueError("首帧与尾帧必须是图片")
                chosen["image"].append(item)
        task = "FL2VA" if first and last else "I2VA" if first else "L2VA"
        return text, chosen, task, None
    return text, chosen, "T2VA", None


def media_path(item):
    return Path(item["path"]) if item.get("path") else LIBRARY / item["file"]


# ---------------------------------------------------------------- prompt rewriting

def load_skills(cfg):
    skills = []
    base = Path(cfg["skills_dir"])
    if base.is_dir():
        for d in sorted(base.iterdir()):
            if (d / "SKILL.md").is_file():
                skills.append({"id": d.name, "title": SKILL_NAMES.get(d.name, d.name)})
    return skills


def skill_text(cfg, skill_id):
    if not skill_id:
        return ""
    path = Path(cfg["skills_dir"]) / skill_id / "SKILL.md"
    if path.parent.parent != Path(cfg["skills_dir"]) or not path.is_file():
        raise ValueError(f"找不到导演 Skill：{skill_id}")
    return re.sub(r"^---\n.*?\n---\n", "", path.read_text(encoding="utf-8"), flags=re.S).strip()


def pad_square(im, side):
    im = ImageOps.exif_transpose(im).convert("RGB")
    im.thumbnail((side, side))
    canvas = Image.new("RGB", (side, side), "white")
    canvas.paste(im, ((side - im.width) // 2, (side - im.height) // 2))
    return canvas


def alignment_line(task, duration, last_shot=1):
    """The fixed first line the base guide requires for keyframe tasks (section 2.1)."""
    end = f"{duration:.2f}"
    if task == "I2VA":
        return "For the target video, at 0.00 seconds into the target video, <Picture 1> (from [Shot 1]) is fully referenced."
    if task == "FL2VA":
        return ("How the reference pictures align with the target video — Picture 1 (from Shot 1) aligns with the "
                f"0.00-second mark of the target video; Picture 2 (from Shot {last_shot}) aligns with the "
                f"{end}-second mark of the target video.")
    if task == "L2VA":
        return ("How the reference pictures align with the target video — <Picture 1> (from "
                f"[Shot {last_shot}]) aligns with the {end}-second mark of the target video.")
    return ""


BASE_SECTIONS = ("integrated_multimodal_description", "overall_soundscape", "non_diegetic_music")
REF_SECTIONS = ("subject_definitions", "summary", "retention_analysis", "detailed_description") + BASE_SECTIONS[1:]


def normalize_base(text, task, duration):
    """Bring the rewriter's answer into the base guide's format.

    The rewriter was trained on Ref2VA, so for T2VA/I2VA/FL2VA/L2VA it sometimes answers in the
    six Ref2VA sections. Keep its description, map <Subject N> back to plain words, and rebuild the
    alignment line, which is formulaic anyway.
    """
    text = re.sub(r"^```\w*\n|\n```$", "", text.strip())
    keys = "|".join(REF_SECTIONS + BASE_SECTIONS[:1])
    parts = {}
    for m in re.finditer(rf"^\s*({keys})\s*:\s*(.*?)(?=^\s*(?:{keys})\s*:|\Z)", text, flags=re.S | re.M):
        parts[m.group(1)] = m.group(2).strip()
    body = parts.get("integrated_multimodal_description") or parts.get("detailed_description")
    if not body:
        body = text
        for line in text.splitlines():  # drop a stray alignment line; it is rebuilt below
            if line.startswith(("How the reference pictures", "For the target video")):
                body = text.replace(line, "", 1).strip()
    subjects = {}
    for m in re.finditer(r"<Subject (\d+)>\s+is\s+(.+)", parts.get("subject_definitions", "")):
        subjects[m.group(1)] = m.group(2).split(",")[0].strip().rstrip(".")
    body = re.sub(r"<Subject (\d+)>", lambda m: subjects.get(m.group(1), "the character"), body)
    shots = [int(n) for n in re.findall(r"\[Shot (\d+)\]", body)]
    out = []
    head = alignment_line(task, duration, max(shots) if shots else 1)
    if head:
        out += [head, ""]
    out.append("integrated_multimodal_description: " + body)
    out.append("\noverall_soundscape: " + (parts.get("overall_soundscape") or "N/A"))
    out.append("\nnon_diegetic_music: " + (parts.get("non_diegetic_music") or "N/A"))
    return "\n".join(out)


def raw_prompt(text, task, duration, chosen, src):
    """Final prompt when the rewriter is off."""
    if task == "Ref2VA":
        if src:
            k = len(chosen["image"])
            text += (f"\n<Picture {k}> is the last frame of the previous clip; the video continues directly from it.")
        return text
    head = alignment_line(task, duration)
    return (head + "\n\n" if head else "") + text


def rewrite_message(cfg, tagged_text, chosen, task, duration, skill_id, src):
    """The rewriter's input as (system text, user parts), parts = [("text", str) | ("image", PIL.Image)].

    Order and wording follow post_vllm.build_messages, so every backend sees the same message.
    """
    rw = cfg["rewriter"]
    side = int(rw["image_side"])
    names = ({"Subject": "主体", "Picture": "图片", "Video": "视频", "Audio": "音频"}
             if re.search(r"[㐀-鿿]", tagged_text) else
             {"Subject": "subject ", "Picture": "image ", "Video": "video ", "Audio": "audio "})
    original = re.sub(r"<(Subject|Picture|Video|Audio)\s+(\d+)>", lambda m: names[m[1]] + m[2], tagged_text.strip())

    text = f"Target video duration: {duration:.6f} seconds.\n"
    if task == "Ref2VA":
        if chosen["image"]:
            text += "Inspect the reference images labeled <Picture N> and use them according to the user's instructions.\n"
        if src:
            k = len(chosen["image"])
            text += (f"<Picture {k}> is the last frame of the previous clip. The target video is its direct continuation: "
                     f"it starts exactly from <Picture {k}> and carries the same scene, characters and motion forward.\n")
        if chosen["video"]:
            text += "Video frames are sparse samples of their labeled <Video N>; timestamps refer to source time, not target cuts.\n"
        if chosen["audio"]:
            text += ("The user has also provided reference audio, but you do not know its actual content and should not guess. "
                     "Enhance the prompt according to the user's instructions.\n")
    else:
        text += f"Task: {task}.\n"
        if task == "I2VA":
            text += "<Picture 1> is the actual first frame of the video at 0.00 seconds.\n"
        elif task == "FL2VA":
            text += f"<Picture 1> is the first frame at 0.00 seconds and <Picture 2> is the last frame at {duration:.2f} seconds.\n"
        elif task == "L2VA":
            text += f"<Picture 1> is the final frame of the video at {duration:.2f} seconds.\n"
    text += ("Choose shots that best express the original intent. "
             "Allocate shot durations and cut timing within the target duration according to content and pacing. "
             "Respect explicit shot requests, reference constraints and the guide's transition rules.\n")
    skill = skill_text(cfg, skill_id)
    if skill:
        text += ("Directing method for choreography and shot planning only; it never changes the guide's "
                 f"output format, reference labels, dialogue or duration:\n{skill}\n")
    text += f"Original prompt:\n{original}\n"

    parts = []
    for kind in ("image", "video", "audio"):
        for i, item in enumerate(chosen[kind], start=1):
            label = f"<{LABEL[kind]} {i}>"
            text += f"{CHINESE_NAME[kind]}{i} / reference {kind} {i}: {label}."
            if kind == "image":
                with Image.open(media_path(item)) as im:
                    parts += [("text", text), ("image", pad_square(im, side))]
                text = ""
            elif kind == "video":
                src_duration, frames = video_frames(media_path(item), int(rw["video_frames"]))
                text += f"{label} duration: {src_duration:.6f}s. Frames follow in source order."
                for ts, im in frames:
                    text += f"{label} frame near source time {ts:.6f}s."
                    parts += [("text", text), ("image", pad_square(im, side))]
                    text = ""
    if text:
        parts.append(("text", text))

    if task == "Ref2VA":
        system = SYSTEM_REF + Path(cfg["guides"]["ref"]).read_text(encoding="utf-8")
    else:
        system = SYSTEM_BASE.format(task=task) + Path(cfg["guides"]["base"]).read_text(encoding="utf-8")
    return system.strip(), parts


def jpeg_b64(im):
    buf = io.BytesIO()
    im.save(buf, format="JPEG", quality=90)
    return base64.b64encode(buf.getvalue()).decode()


def free_comfy_vram(cfg, reason=""):
    """Force ComfyUI to unload cached models and free GPU VRAM."""
    global ACTIVE_MODEL
    with VRAM_STATE_LOCK:
        if MOCK_MODE:
            MOCK_VRAM["used_gb"] = 0.8 if is_t4_compat(cfg) else 1.2
        else:
            try:
                comfy(cfg, "/free", {"unload_models": True, "free_memory": True}, timeout=30)
                time.sleep(0.3)
            except Exception as e:
                print(f"[vram] Warning: /free failed ({reason}): {e}")
        ACTIVE_MODEL = None
        if reason:
            print(f"[vram] Unloaded ComfyUI models ({reason})")


def get_rewriter_status(cfg):
    """Return availability & precision info for each registered prompt rewriter."""
    rws = cfg.get("rewriters") or {}
    env_avail = os.environ.get("H3_AVAILABLE_REWRITERS", "").strip()
    env_set = {x.strip() for x in env_avail.split(",") if x.strip()} if env_avail else None
    t4 = is_t4_compat(cfg)

    def _local_ok(key, model_name):
        if t4:
            return False
        if env_set is not None:
            return key in env_set
        if MOCK_MODE:
            return True
        if COMFY_DIR:
            return (COMFY_DIR / "models" / "text_encoders" / model_name).is_file()
        return False

    q_cfg = rws.get("qwen3_5_9b") or {}
    g_cfg = rws.get("gemma4_12b_pe_abliterated") or {}
    q_model = q_cfg.get("model") or cfg.get("rewriter", {}).get("model", "minimax_h3_rewriter_ref2va_qwen3.5_9b_w4a8.safetensors")
    g_model = os.environ.get("H3_GEMMA4_PE_FILE") or cfg.get("gemma4_pe_file") or g_cfg.get("model", "gemma4_12b_it_Abliterated_h3_pe_int8.safetensors")
    g_prec = os.environ.get("H3_GEMMA4_PE_PRECISION") or cfg.get("gemma4_pe_precision") or g_cfg.get("precision", "int8")
    return {
        "qwen3_5_9b": {
            "key": "qwen3_5_9b",
            "label": q_cfg.get("label", "Qwen3.5 9B w4a8（轻量极速 · Ref2VA）"),
            "type": "local",
            "model": q_model,
            "precision": q_cfg.get("precision", "w4a8"),
            "available": _local_ok("qwen3_5_9b", q_model),
        },
        "gemma4_12b_pe_abliterated": {
            "key": "gemma4_12b_pe_abliterated",
            "label": g_cfg.get("label", "Gemma4 12B H3-PE 去审查版（全模式 · 细节更强）"),
            "type": "local",
            "model": g_model,
            "precision": g_prec,
            "available": _local_ok("gemma4_12b_pe_abliterated", g_model),
        },
        "openai_api": {
            "key": "openai_api",
            "label": (rws.get("openai_api") or {}).get("label", "外部 API / 本地 Ollama"),
            "type": "openai",
            "model": cfg.get("rewriter", {}).get("openai", {}).get("model", ""),
            "precision": "API",
            "available": True,
        },
    }


def rewrite_local(cfg, system, parts, job_id):
    """ComfyUI TextGenerate with the quantized H3 rewriter: raw Qwen3.5 chat text + vision images."""
    ensure_model_vram(cfg, "rewriter:qwen3_5_9b")
    rw = cfg["rewriter"]
    body = "".join(p if kind == "text" else VISION for kind, p in parts)
    raw = (f"<|im_start|>system\n{system}<|im_end|>\n"
           f"<|im_start|>user\n{body.strip()}<|im_end|>\n<|im_start|>assistant\n")
    raw += "<think>\n" if rw["thinking"] else "<think>\n\n</think>\n\n"
    inp = Path(cfg["comfy_input_dir"])
    wf = {"1": {"class_type": "CLIPLoader", "inputs": {"clip_name": rw["model"], "type": "stable_diffusion", "device": "default"}}}
    batch, names = None, []
    for n, im in enumerate(p for kind, p in parts if kind == "image"):
        name = f"h3fe_rw_{job_id}_{n}.jpg"
        im.save(inp / name, quality=92)
        names.append(name)
        wf[f"i{n}"] = {"class_type": "LoadImage", "inputs": {"image": name}}
        if batch is None:
            batch = [f"i{n}", 0]
        else:
            wf[f"b{n}"] = {"class_type": "ImageBatch", "inputs": {"image1": batch, "image2": [f"i{n}", 0]}}
            batch = [f"b{n}", 0]
    gen = {"clip": ["1", 0], "prompt": raw, "max_length": int(rw["max_length"]),
           "sampling_mode": "on", "sampling_mode.temperature": float(rw["temperature"]),
           "sampling_mode.top_k": int(rw["top_k"]), "sampling_mode.top_p": float(rw["top_p"]),
           "sampling_mode.min_p": 0.0, "sampling_mode.repetition_penalty": 1.0,
           "sampling_mode.seed": random.randint(0, 2**31 - 1), "sampling_mode.presence_penalty": 0.0,
           "thinking": bool(rw["thinking"]), "use_default_template": True, "mtp": rw["mtp"]}
    if batch:
        gen["image"] = batch
    wf["2"] = {"class_type": "TextGenerate", "inputs": gen}
    wf["3"] = {"class_type": "PreviewAny", "inputs": {"source": ["2", 0]}}
    try:
        entry = wait_prompt(cfg, queue_prompt(cfg, wf))
    finally:
        for name in names:
            (inp / name).unlink(missing_ok=True)
        free_comfy_vram(cfg, "post-qwen-rewrite")
    return "".join(entry["outputs"].get("3", {}).get("text", [])).strip()


GEMMA4_VISION = "<|image><|image|><|image|>"


GEMMA4_ANIME_SPECIALIZATION = """[二次元动画生成特化规范 / 2D Anime Specialization]
- 画风质感：默认强化 2D 日式赛璐璐（cel-shaded）与剧场版动画电影画风，明确要求线条利落、色块分层通透、赛璐璐高光与柔和环境光影，严禁出现 3D CGI 塑料质感或写实真人皮肤纹理。
- 角色演绎与微表情：细致刻画动漫角色的高光眼神、瞳孔变化、微风拂动发丝（hair physics）、服饰褶皱飘动与配饰反光，保证多镜头间服装、发色、配饰高度一致。
- 作画运镜与特效（Sakuga）：善用动态推镜、低角度仰拍、跟随追踪、速度线、动态模糊、逆光轮廓光（rim light）、丁达尔效应光束，以及花瓣、光粒、能量流等二次元氛围特效。
- 听觉匹配：搭配清脆真实的二次元拟音（衣料摩挲、脚步、兵器/魔法碰撞特效）与日系动画配乐氛围。"""


def build_gemma4_rewrite_wf(cfg, system, parts, task, job_id):
    """Build ComfyUI API workflow for Wuli-art Gemma4-12B-Abliterated H3-PE (FL2VA or Ref2VA)."""
    g_cfg = cfg.get("rewriters", {}).get("gemma4_12b_pe_abliterated", {})
    wfs = g_cfg.get("workflows") or {}
    wf_key = "ref2va" if task == "Ref2VA" else "fl2va"
    wf_path = Path(wfs.get(wf_key) or (ROOT / "workflows" / f"minimax_h3_gemma4_pe_{wf_key}.json"))
    wf = json.loads(wf_path.read_text(encoding="utf-8"))
    model_file = os.environ.get("H3_GEMMA4_PE_FILE") or cfg.get("gemma4_pe_file") or g_cfg.get("model", "gemma4_12b_it_Abliterated_h3_pe_int8.safetensors")
    wf["1"]["inputs"]["clip_name"] = model_file

    body_parts = []
    imgs = []
    for kind, p in parts:
        if kind == "text":
            body_parts.append(p)
        elif kind == "image":
            imgs.append(p)
    vision_prefix = GEMMA4_VISION * len(imgs)
    user_text = f"{vision_prefix}{''.join(body_parts).strip()}"
    sys_full = f"{system}\n\n{GEMMA4_ANIME_SPECIALIZATION}"
    prompt = f"<|turn>system\n{sys_full}<turn|>\n<|turn>user\n{user_text}<turn|>\n<|turn>model\n"
    wf["2"]["inputs"]["prompt"] = prompt
    wf["2"]["inputs"]["sampling_mode.seed"] = random.randint(0, 2**31 - 1)

    names = []
    inp = Path(cfg["comfy_input_dir"])
    for idx, im in enumerate(imgs, 1):
        name = f"h3fe_g4_{job_id}_{idx}.jpg"
        if not MOCK_MODE:
            inp.mkdir(parents=True, exist_ok=True)
            im.save(inp / name, quality=92)
        names.append(name)
        nid = f"gi{idx}"
        wf[nid] = {"class_type": "LoadImage", "inputs": {"image": name}}
        wf["2"]["inputs"][f"images.image{idx}"] = [nid, 0]
    return wf, names, wf_path.name


def rewrite_local_gemma4(cfg, system, parts, task, job_id):
    """Run Wuli-art Gemma4-12B-Abliterated H3-PE inside ComfyUI with mandatory VRAM unload."""
    ensure_model_vram(cfg, "rewriter:gemma4_12b_pe_abliterated")
    wf, names, _ = build_gemma4_rewrite_wf(cfg, system, parts, task, job_id)
    inp = Path(cfg["comfy_input_dir"])
    try:
        entry = wait_prompt(cfg, queue_prompt(cfg, wf))
    finally:
        for name in names:
            (inp / name).unlink(missing_ok=True)
        free_comfy_vram(cfg, "post-gemma4-rewrite")
    return "".join(entry["outputs"].get("3", {}).get("text", [])).strip()


def http_json(url, payload=None, headers=None, timeout=600, retries=2):
    """JSON request; transient server errors (500/502/503, common on free Gemini/Gemma tiers) are retried."""
    data = None if payload is None else json.dumps(payload).encode("utf-8")
    req = urllib.request.Request(url, data=data, method="POST" if data else "GET",
                                 headers={"Content-Type": "application/json", **(headers or {})})
    try:
        with urllib.request.urlopen(req, timeout=timeout) as r:
            return json.load(r)
    except urllib.error.HTTPError as e:
        if e.code in (500, 502, 503) and retries > 0:
            time.sleep(3)
            return http_json(url, payload, headers, timeout, retries - 1)
        detail = e.read().decode("utf-8", "replace")
        try:
            parsed = json.loads(detail)
            if isinstance(parsed, list) and parsed:  # Google's OpenAI-compatible endpoint wraps errors in a list
                parsed = parsed[0]
            err = parsed.get("error", detail)
            detail = err.get("message", err) if isinstance(err, dict) else err
        except (ValueError, AttributeError):
            pass
        detail_str = str(detail)
        if any(tok in detail_str.lower() for tok in ("content_filter", "prohibited_content", "content_management_policy", "data_inspection_failed", "safety")):
            raise ContentBlockedError(f"上游 API 触发内容安全拦截（HTTP {e.code}），已立即中止：{detail_str[:300]}")
        raise RuntimeError(f"HTTP {e.code}：{detail_str[:600]}")
    except urllib.error.URLError as e:
        raise RuntimeError(f"连不上端点：{e.reason}")


GEMINI_BASE = "https://generativelanguage.googleapis.com/v1beta"


def rewrite_gemini(gm, rw, system, parts, max_tokens=None):
    if not gm.get("api_key"):
        raise ValueError("还没有填 Gemini API 密钥")
    model = (gm.get("model") or "gemini-3.8-flash").strip()
    contents = [{"text": p} if kind == "text" else {"inline_data": {"mime_type": "image/jpeg", "data": jpeg_b64(p)}}
                for kind, p in parts]
    payload = {"contents": [{"role": "user", "parts": contents}],
               "generationConfig": {"temperature": float(rw["temperature"]), "topP": float(rw["top_p"]),
                                    "maxOutputTokens": int(max_tokens or rw["max_length"])}}
    if system:
        payload["system_instruction"] = {"parts": [{"text": system}]}
    out = http_json(f"{GEMINI_BASE}/models/{urllib.parse.quote(model)}:generateContent", payload,
                    {"x-goog-api-key": gm["api_key"]})
    block_reason = (out.get("promptFeedback") or {}).get("blockReason")
    if block_reason:
        raise ContentBlockedError(f"Gemini 触发内容安全拦截（{block_reason}），已立即中止")
    cand0 = (out.get("candidates") or [{}])[0]
    if cand0.get("finishReason") in ("SAFETY", "PROHIBITED_CONTENT", "BLOCKLIST", "SPII"):
        raise ContentBlockedError(f"Gemini 触发内容安全拦截（{cand0.get('finishReason')}），已立即中止")
    try:
        return "".join(p.get("text", "") for p in out["candidates"][0]["content"]["parts"] if not p.get("thought")).strip()
    except (KeyError, IndexError):
        raise RuntimeError("Gemini 没有回传内容：" + json.dumps(out, ensure_ascii=False)[:400])


def openai_url(base):
    base = (base or "").strip().rstrip("/")
    if not base:
        raise ValueError("还没有填 OpenAI 兼容端点网址")
    return base if base.endswith("/chat/completions") else base + "/chat/completions"


def rewrite_openai(oa, rw, system, parts, max_tokens=None):
    has_images = any(kind != "text" for kind, _ in parts)
    if has_images:
        content = [{"type": "text", "text": p} if kind == "text" else
                   {"type": "image_url", "image_url": {"url": "data:image/jpeg;base64," + jpeg_b64(p)}} for kind, p in parts]
    else:
        content = "\n".join(str(p) for _, p in parts)
    messages = ([{"role": "system", "content": system}] if system else []) + [{"role": "user", "content": content}]
    base_url = oa.get("base_url") or ""
    payload = {"model": (oa.get("model") or "").strip() or "default", "messages": messages,
               "temperature": float(rw["temperature"]), "top_p": float(rw["top_p"]),
               "max_tokens": int(max_tokens or rw["max_length"])}
    if "127.0.0.1:11434" in base_url or "localhost:11434" in base_url:
        payload["keep_alive"] = 0
        payload["options"] = {"num_ctx": 16384}
    headers = {"Authorization": "Bearer " + oa["api_key"]} if oa.get("api_key") else {}
    try:
        out = http_json(openai_url(oa.get("base_url")), payload, headers)
    except RuntimeError as e:
        if has_images and "HTTP 400" in str(e):
            text_only = [(k, p) for k, p in parts if k == "text"]
            return rewrite_openai(oa, rw, system, text_only, max_tokens=max_tokens)
        raise
    try:
        choice0 = out["choices"][0]
        if choice0.get("finish_reason") == "content_filter":
            raise ContentBlockedError("上游 API 返回 content_filter 内容安全拦截，已立即中止")
        msg = choice0.get("message") or {}
        if msg.get("refusal"):
            raise ContentBlockedError(f"上游 API 拒绝生成：{str(msg.get('refusal'))[:300]}")
        text = msg["content"]
    except ContentBlockedError:
        raise
    except (KeyError, IndexError, TypeError):
        raise RuntimeError("端点没有回传内容：" + json.dumps(out, ensure_ascii=False)[:400])
    if isinstance(text, list):
        text = "".join(c.get("text", "") for c in text)
    return re.sub(r"<think>.*?</think>", "", text or "", flags=re.S).strip()


def rewrite(cfg, req):
    tagged, chosen, task, src = collect(cfg, req, req["prompt"])
    duration = float(req["seconds"])
    system, parts = rewrite_message(cfg, tagged, chosen, task, duration, req.get("skill"), src)
    rw = cfg["rewriter"]
    rewriter_key = (req.get("rewriter_key") or "").strip()
    provider = rw.get("provider", "local")
    status_map = get_rewriter_status(cfg)
    t0 = time.time()

    if rewriter_key:
        if rewriter_key == "openai_api":
            text = rewrite_openai(rw["openai"], rw, system, parts)
            used_mode = "openai_api"
        elif rewriter_key in ("qwen3_5_9b", "gemma4_12b_pe_abliterated"):
            st = status_map.get(rewriter_key) or {}
            if not st.get("available"):
                raise ValueError(f"改写模型 {st.get('label', rewriter_key)} 未在启动时下载，无法调用")
            if rewriter_key == "gemma4_12b_pe_abliterated":
                text = rewrite_local_gemma4(cfg, system, parts, task, uuid.uuid4().hex[:8])
            else:
                text = rewrite_local(cfg, system, parts, uuid.uuid4().hex[:8])
            used_mode = rewriter_key
        else:
            raise ValueError(f"未知的提示词改写模型：{rewriter_key}")
    elif provider == "gemini":
        text = rewrite_gemini(rw["gemini"], rw, system, parts)
        used_mode = "gemini"
    elif provider == "openai":
        text = rewrite_openai(rw["openai"], rw, system, parts)
        used_mode = "openai"
    else:
        active_local = (cfg.get("rewriters") or {}).get("active", "qwen3_5_9b")
        if active_local == "gemma4_12b_pe_abliterated" and (status_map.get("gemma4_12b_pe_abliterated") or {}).get("available"):
            text = rewrite_local_gemma4(cfg, system, parts, task, uuid.uuid4().hex[:8])
            used_mode = "gemma4_12b_pe_abliterated"
        else:
            text = rewrite_local(cfg, system, parts, uuid.uuid4().hex[:8])
            used_mode = "qwen3_5_9b"
    text = re.sub(r"^```\w*\n|\n```$", "", text.strip())
    if task != "Ref2VA":
        text = normalize_base(text, task, duration)
    used = round(time.time() - t0, 1)
    with lock:
        stats = load_json(STATS_PATH, DEFAULT_STATS)
        stats["rewrite"] = round(stats["rewrite"] * 0.6 + used * 0.4, 1)
        save_json(STATS_PATH, stats)
    return {"prompt": text, "seconds_used": used, "task": task, "provider": used_mode}


def test_rewriter(cfg, body):
    """Settings' 验证 button: a tiny POST to the chosen endpoint, plus its model list when it offers one.

    An empty api_key in the form means "keep the stored key" (the browser never receives stored keys).
    """
    provider = body.get("provider")
    if provider not in ("gemini", "openai"):
        raise ValueError("本地小模型不需要验证")
    conf = dict(cfg["rewriter"].get(provider, {}))
    conf.update({k: v for k, v in (body.get("conf") or {}).items() if v not in ("", None)})
    rw = dict(cfg["rewriter"], temperature=0.2, top_p=0.9)
    ping = [("text", "Reply with the single word OK.")]
    t0 = time.time()
    models = []
    if provider == "gemini":
        reply = rewrite_gemini(conf, rw, "", ping, max_tokens=512)
        try:
            listed = http_json(f"{GEMINI_BASE}/models?pageSize=200", headers={"x-goog-api-key": conf["api_key"]}, timeout=30)
            models = [m["name"].split("/", 1)[-1] for m in listed.get("models", [])
                      if "generateContent" in m.get("supportedGenerationMethods", []) and "gemini" in m["name"]]
        except Exception:
            pass
    else:
        reply = rewrite_openai(conf, rw, "", ping, max_tokens=512)
        try:
            base = openai_url(conf.get("base_url")).rsplit("/chat/completions", 1)[0]
            headers = {"Authorization": "Bearer " + conf["api_key"]} if conf.get("api_key") else {}
            models = [m["id"] for m in http_json(base + "/models", headers=headers, timeout=20).get("data", [])]
        except Exception:
            pass
    return {"ok": True, "reply": reply[:80], "ms": int((time.time() - t0) * 1000), "models": models}


# ---------------------------------------------------------------- video generation

def round32(x):
    return max(32, int(round(x / 32)) * 32)


def dims(aspect, resolution, auto_size=None):
    """aspect "auto" follows auto_size (first frame / extension source) and falls back to 16:9."""
    if str(resolution).lower() == "1344x768":
        if aspect == "auto" and auto_size:
            a, b = auto_size
        else:
            a, b = ASPECTS.get(aspect, (16, 9))
        target_px = 1344 * 768
        w = (target_px * (a / b)) ** 0.5
        h = w * (b / a)
        return round32(w), round32(h)
    short = int(resolution.rstrip("pP"))
    if aspect == "auto" and auto_size:
        a, b = auto_size
    else:
        a, b = ASPECTS.get(aspect, (16, 9))
    w, h = (short * a / b, short) if a >= b else (short, short * b / a)
    return round32(w), round32(h)


def ffmpeg_exe():
    exe = shutil.which("ffmpeg")
    if exe:
        return exe
    try:
        import imageio_ffmpeg
        return imageio_ffmpeg.get_ffmpeg_exe()
    except ImportError:
        raise RuntimeError("找不到 ffmpeg：延伸视频需要 ffmpeg")


def conform(src_path, dest, width, height, has_audio, tail=None):
    """Re-encode (the tail of) a video at 24 fps and the generation size, always with a stereo track."""
    cmd = [ffmpeg_exe(), "-y", "-loglevel", "error"]
    if tail:
        cmd += ["-sseof", f"-{tail}"]
    cmd += ["-i", str(src_path)]
    if not has_audio:
        cmd += ["-f", "lavfi", "-i", "anullsrc=channel_layout=stereo:sample_rate=48000"]
    cmd += ["-vf", f"fps={FPS},scale={width}:{height}:force_original_aspect_ratio=increase,crop={width}:{height},setsar=1",
            "-map", "0:v:0", "-map", "0:a:0" if has_audio else "1:a:0", "-shortest",
            "-c:v", "libx264", "-crf", "12", "-preset", "veryfast", "-pix_fmt", "yuv420p",
            "-c:a", "aac", "-b:a", "192k", "-ar", "48000", "-ac", "2", str(dest)]
    subprocess.run(cmd, check=True, capture_output=True)


def join_clips(first, second, dest):
    cmd = [ffmpeg_exe(), "-y", "-loglevel", "error", "-i", str(first), "-i", str(second), "-filter_complex",
           "[0:a]aresample=48000,aformat=channel_layouts=stereo[a0];[1:a]aresample=48000,aformat=channel_layouts=stereo[a1];"
           "[0:v][a0][1:v][a1]concat=n=2:v=1:a=1[v][a]",
           "-map", "[v]", "-map", "[a]", "-c:v", "libx264", "-crf", "17", "-preset", "veryfast",
           "-pix_fmt", "yuv420p", "-c:a", "aac", "-b:a", "192k", "-movflags", "+faststart", str(dest)]
    subprocess.run(cmd, check=True, capture_output=True)


def bypass(wf, node_id, port="model"):
    """Remove a pass-through node and wire its consumers to its input."""
    upstream = wf[node_id]["inputs"][port]
    for other in wf.values():
        for k, v in other["inputs"].items():
            if v == [node_id, 0]:
                other["inputs"][k] = upstream
    del wf[node_id]


def _autofill_node_defaults(cfg, wf, node_id):
    """Best-effort fill any newly added required widget defaults from ComfyUI /object_info."""
    if MOCK_MODE or node_id not in wf:
        return
    try:
        ctype = wf[node_id].get("class_type")
        info = get_object_info(cfg).get(ctype, {})
        req_inputs = info.get("input", {}).get("required", {})
        cur_inputs = wf[node_id].setdefault("inputs", {})
        for k, spec in req_inputs.items():
            if k in cur_inputs:
                continue
            if isinstance(spec, list) and len(spec) >= 2 and isinstance(spec[1], dict) and "default" in spec[1]:
                cur_inputs[k] = spec[1]["default"]
    except Exception:
        pass


def build_generate(cfg, final_text, chosen, task, req, size, src_job=None):
    wf = json.loads(TEMPLATE_PATH.read_text(encoding="utf-8"))
    if N_UNET in wf and cfg.get("h3_unet"):
        wf[N_UNET]["inputs"]["unet_name"] = cfg["h3_unet"]
    if N_VAE in wf and cfg.get("h3_video_vae"):
        wf[N_VAE]["inputs"]["vae_name"] = cfg["h3_video_vae"]
    if N_ATTN in wf:
        if cfg.get("h3_use_ck_attention"):
            wf[N_ATTN]["inputs"]["attention"] = "comfy kitchen attention"
        else:
            bypass(wf, N_ATTN)
    # preview-only nodes are not needed behind a web frontend
    for node_id in ("329", "401"):
        if node_id in wf:
            bypass(wf, node_id)
    for node_id in PREVIEW_ONLY:
        wf.pop(node_id, None)
    width, height = size

    if task == "Ref2VA":
        ref = wf[N_COND]["inputs"]
        for k in [k for k in ref if k.startswith("ref_") and "." in k]:  # autogrow slots only
            del ref[k]
        for i, item in enumerate(chosen["image"]):
            wf[f"ri{i}"] = {"class_type": "LoadImage", "inputs": {"image": item["comfy_name"]}}
            ref[f"ref_images.ref_image_{i}"] = [f"ri{i}", 0]
        for i, item in enumerate(chosen["video"]):
            wf[f"rv{i}"] = {"class_type": "LoadVideo", "inputs": {"file": item["comfy_name"]}}
            wf[f"rc{i}"] = {"class_type": "GetVideoComponents", "inputs": {"video": [f"rv{i}", 0]}}
            ref[f"ref_videos.ref_video_{i}"] = [f"rc{i}", 0]
            if item.get("has_audio") and item.get("use_audio", True):
                ref[f"ref_video_audios.ref_video_audio_{i}"] = [f"rc{i}", 1]
        for i, item in enumerate(chosen["audio"]):
            wf[f"ra{i}"] = {"class_type": "LoadAudio", "inputs": {"audio": item["comfy_name"]}}
            ref[f"ref_audios.ref_audio_{i}"] = [f"ra{i}", 0]
        ref["prompt"] = final_text
        ref["width"], ref["height"] = width, height
    else:  # T2VA / I2VA / FL2VA / L2VA share the stock image-to-video conditioning
        old = wf[N_COND]["inputs"]
        node = {"clip": [N_CLIP, 0], "vae": [N_VAE, 0], "prompt": final_text, "width": width, "height": height,
                "length": old["length"]}
        frames = chosen["image"]
        slots = {"I2VA": ["first_frame"], "FL2VA": ["first_frame", "last_frame"], "L2VA": ["last_frame"]}.get(task, [])
        for i, (slot, item) in enumerate(zip(slots, frames)):
            wf[f"kf{i}"] = {"class_type": "LoadImage", "inputs": {"image": item["comfy_name"]}}
            wf[f"ks{i}"] = {"class_type": "ImageScale", "inputs": {"image": [f"kf{i}", 0], "upscale_method": "lanczos",
                                                                    "width": width, "height": height, "crop": "center"}}
            node[slot] = [f"ks{i}", 0]
        wf[N_COND] = {"class_type": "MiniMaxH3ImageToVideo", "inputs": node}

    wf[N_SECONDS]["inputs"]["value"] = float(req["seconds"])
    total, low = cfg["steps"]["fast" if req.get("fast", True) else "normal"]
    wf[N_SCHED]["inputs"]["steps"], wf[N_SAMPLER]["inputs"]["transition_step"] = int(total), int(low)
    seed = req.get("seed")
    wf[N_SAMPLER]["inputs"]["seed"] = int(seed) if seed not in (None, "", -1) else random.randint(0, 2**48)

    images, audio = [N_DECODE, 0], [N_ADECODE, 0]
    if src_job:  # pin the source tail into the head of the clip, then cut the pinned frames off again
        ext = cfg["extend"]
        wf["ev"] = {"class_type": "LoadVideo", "inputs": {"file": src_job["tail_name"]}}
        wf["ec"] = {"class_type": "GetVideoComponents", "inputs": {"video": ["ev", 0]}}
        wf["mc"] = {"class_type": "MiniMaxH3MotionContext", "inputs": {
            "conditioning": [N_BRIDGE, 0], "vae": [N_VAE, 0], "latent": [N_COND, 1],
            "context_length": str(ext.get("context_length", "22")),
            "audio_context_length": int(ext.get("audio_context_length", 18)),
            "hold": str(ext.get("hold", "pinned")),
            "geiru_drop": bool(ext.get("geiru_drop", False)),
            "sound_release": int(ext.get("sound_release", 12)),
            "context_frames": ["ec", 0], "audio_vae": [N_AVAE, 0], "context_audio": ["ec", 1]}}
        _autofill_node_defaults(cfg, wf, "mc")
        wf[N_SAMPLER]["inputs"]["positive"] = ["mc", 0]
        wf["mt"] = {"class_type": "MiniMaxH3MotionContextTrim", "inputs": {
            "images": images, "trim_frames": ["mc", 1], "audio": audio, "fps": float(FPS), "match_tail": True}}
        images, audio = ["mt", 0], ["mt", 1]

    wf["cv"] = {"class_type": "CreateVideo", "inputs": {"images": images, "audio": audio, "fps": float(FPS)}}
    wf["sv"] = {"class_type": "SaveVideo", "inputs": {"video": ["cv", 0], "filename_prefix": "H3Toybox/h3t",
                                                      "format": "mp4", "format.codec": "h264"}}

    intensity = req.get("intensity", "off")
    mult = cfg["intensity_multipliers"].get(intensity)
    for node_id in cfg["loras"]["action"]:
        node = wf.get(node_id)
        if node is None:
            continue
        if mult is None:  # intensity off: bypass by rewiring consumers to this LoRA's input model
            bypass(wf, node_id)
        else:
            node["inputs"]["strength_model"] = round(node["inputs"]["strength_model"] * mult, 4)

    anime_style = bool(req.get("anime_style", False))
    anime_strength = float(req.get("anime_strength") if req.get("anime_strength") not in (None, "") else 1.0)
    for node_id in cfg["loras"].get("style_anime", []):
        node = wf.get(node_id)
        if node is None:
            continue
        if not anime_style or anime_strength == 0:
            bypass(wf, node_id)
        else:
            node["inputs"]["strength_model"] = round(anime_strength, 4)

    anti_burn = float(req.get("anti_burn_strength") or 0.0)
    for node_id in cfg["loras"].get("anti_burn", []):
        node = wf.get(node_id)
        if node is None:
            continue
        if anti_burn <= 0:
            bypass(wf, node_id)
        else:
            node["inputs"]["strength_model"] = round(anti_burn, 4)
    return wf, wf[N_SAMPLER]["inputs"]["seed"]


class BusyError(Exception):
    """Raised when a GPU generation task is already running (returns HTTP 429)."""


class ForbiddenError(Exception):
    """Raised when an endpoint is disabled under T4 compatibility mode (returns HTTP 403)."""


class ContentBlockedError(RuntimeError):
    """Raised when an upstream LLM API returns a safety filter / content block error."""


def require_full_mode(cfg):
    if is_t4_compat(cfg):
        raise ForbiddenError("当前为 Colab T4 兼容模式，已禁用 MiniMax H3 生视频、P-H3-Image 与短片 Agent，仅支持 Anima 生图")


GEN_LOCK = threading.Lock()
VRAM_STATE_LOCK = threading.Lock()
ACTIVE_MODEL = None  # None | "h3" | "anima" | "ph3"
MOCK_VRAM = {"gpu": "NVIDIA L4 (Mock)", "total_gb": 24.0, "used_gb": 1.2}
_MOCK_USAGE_BY_MODEL = {"anima": 9.6, "h3": 18.4, "ph3": 14.2}
_MOCK_USAGE_T4 = {"anima": 7.4}
_OBJECT_INFO_CACHE = None


def _make_mock_png(width=256, height=256):
    """Generate a valid solid-gradient PNG using stdlib only (no PIL required)."""
    raw_rows = bytearray()
    for y in range(height):
        raw_rows.append(0)
        for x in range(width):
            r = int(120 + 110 * (x / max(1, width - 1)))
            g = int(140 + 90 * (y / max(1, height - 1)))
            b = 220
            raw_rows.extend((r, g, b))
    compressed = zlib.compress(bytes(raw_rows), 6)

    def chunk(tag, data):
        return struct.pack(">I", len(data)) + tag + data + struct.pack(">I", zlib.crc32(tag + data) & 0xFFFFFFFF)

    ihdr = struct.pack(">IIBBBBB", width, height, 8, 2, 0, 0, 0)
    return b"\x89PNG\r\n\x1a\n" + chunk(b"IHDR", ihdr) + chunk(b"IDAT", compressed) + chunk(b"IEND", b"")


ANIMA_BATCH_PATH = DATA / "anima_batches.json"
ANIMA_BATCH_LOCK = threading.Lock()
ANIMA_BATCH_CANCEL = set()

LONG_VIDEOS_PATH = DATA / "long_videos.json"
LONG_VIDEO_LOCK = threading.Lock()
LONG_VIDEO_CANCEL = set()


MOCK_CANCEL = set()


def _comfy_interrupt_and_dequeue(cfg, prompt_ids=None):
    """Best-effort ComfyUI /queue delete + /interrupt to abort active/queued jobs."""
    if MOCK_MODE:
        return
    ids = [str(p) for p in (prompt_ids or []) if p]
    if ids:
        try:
            comfy(cfg, "/queue", {"delete": ids}, timeout=10)
        except Exception:
            pass
    try:
        comfy(cfg, "/interrupt", {}, timeout=10)
    except Exception:
        pass


def active_job_count():
    with lock:
        jobs = load_json(JOBS_PATH, [])
    count = sum(1 for j in jobs if j.get("status") in ("queued", "running", "joining"))
    with ANIMA_BATCH_LOCK:
        batches = load_json(ANIMA_BATCH_PATH, [])
    if any(b.get("status") == "running" for b in batches):
        count = max(1, count)
    with LONG_VIDEO_LOCK:
        lvs = load_json(LONG_VIDEOS_PATH, [])
    if any(r.get("status") == "running" for r in lvs):
        count = max(1, count)
    with AGENT_LOCK:
        runs = load_json(AGENT_PATH, [])
    if any(r.get("status") in ("queued", "planning", "generating") for r in runs):
        count = max(1, count)
    return count


def has_active_comfy_job():
    with lock:
        jobs = load_json(JOBS_PATH, [])
    return any(j.get("status") in ("queued", "running", "joining") for j in jobs)


def has_active_job():
    return active_job_count() > 0


def reconcile_stale_runs():
    """Mark leftover running/generating records from a dead process as cancelled on startup."""
    now = time.time()
    for p_lock, path, active_states in (
        (ANIMA_BATCH_LOCK, ANIMA_BATCH_PATH, ("running",)),
        (LONG_VIDEO_LOCK, LONG_VIDEOS_PATH, ("running",)),
        (AGENT_LOCK, AGENT_PATH, ("queued", "planning", "generating")),
    ):
        with p_lock:
            if not path.exists():
                continue
            rows = load_json(path, [])
            changed = False
            for r in rows:
                if r.get("status") in active_states:
                    r["status"] = "cancelled"
                    r["error"] = "服务重启，前次后台任务已中止"
                    r["finished"] = now
                    changed = True
            if changed:
                save_json(path, rows)


def is_generation_busy():
    if GEN_LOCK.locked():
        return True
    return has_active_job()


def ensure_model_vram(cfg, target_model):
    """Unload previous model via ComfyUI /free if switching models to protect GPU VRAM."""
    global ACTIVE_MODEL
    t4 = is_t4_compat(cfg)
    idle_gb = 0.8 if t4 else 1.2
    with VRAM_STATE_LOCK:
        if ACTIVE_MODEL is not None and ACTIVE_MODEL != target_model:
            if MOCK_MODE:
                MOCK_VRAM["used_gb"] = idle_gb
            else:
                try:
                    comfy(cfg, "/free", {"unload_models": True, "free_memory": True}, timeout=30)
                    time.sleep(0.5)
                except Exception as e:
                    print(f"[vram] Warning: /free failed before switching {ACTIVE_MODEL} -> {target_model}: {e}")
            print(f"[vram] Unloaded ComfyUI models (switch {ACTIVE_MODEL} -> {target_model})")
        ACTIVE_MODEL = target_model
        if MOCK_MODE:
            usage_map = _MOCK_USAGE_T4 if t4 else _MOCK_USAGE_BY_MODEL
            MOCK_VRAM["used_gb"] = usage_map.get(target_model, idle_gb)


def _tier_precision_label(cfg, tier):
    if tier == "t4" or is_t4_compat(cfg):
        return "仅 Anima"
    if cfg.get("h3_use_ck_attention") or "bf16" in str(cfg.get("h3_unet", "")).lower():
        return "BF16+CK"
    if "fp16" in str(cfg.get("h3_video_vae", "")).lower():
        return "INT8+FP16"
    return "INT8"


def get_vram_stats(cfg):
    qcount = active_job_count()
    busy = GEN_LOCK.locked() or (qcount > 0)
    t4 = is_t4_compat(cfg)
    tier = "t4" if t4 else cfg.get("gpu_tier", "l4")
    prec = _tier_precision_label(cfg, tier)
    if MOCK_MODE:
        total = 15.0 if t4 else round(float(MOCK_VRAM["total_gb"]), 2)
        used = round(float(MOCK_VRAM["used_gb"]), 2)
        if t4 and ACTIVE_MODEL is None and used == 1.2:
            used = 0.8
        pct = round(min(100.0, (used / total) * 100.0), 1) if total > 0 else 0.0
        return {
            "gpu": "NVIDIA Tesla T4 (Mock)" if t4 else MOCK_VRAM["gpu"],
            "used_gb": used,
            "total_gb": total,
            "percent": pct,
            "active_model": ACTIVE_MODEL,
            "busy": busy,
            "queue_count": qcount,
            "gpu_tier": tier,
            "precision": prec,
            "t4_compat": t4,
            "mock": True,
        }
    stats = comfy(cfg, "/system_stats", timeout=10)
    devices = stats.get("devices") or []
    if not devices:
        return {"gpu": "Unknown GPU", "used_gb": 0.0, "total_gb": 0.0, "percent": 0.0,
                "active_model": ACTIVE_MODEL, "busy": busy, "queue_count": qcount,
                "gpu_tier": tier, "precision": prec, "t4_compat": t4, "mock": False}
    dev = devices[0]
    total_b = float(dev.get("vram_total") or 0)
    free_b = float(dev.get("vram_free") or 0)
    used_b = max(0.0, total_b - free_b)
    gib = 1024 ** 3
    used_gb = round(used_b / gib, 2)
    total_gb = round(total_b / gib, 2)
    pct = round(min(100.0, (used_b / total_b) * 100.0), 1) if total_b > 0 else 0.0
    return {
        "gpu": dev.get("name", "GPU"),
        "used_gb": used_gb,
        "total_gb": total_gb,
        "percent": pct,
        "active_model": ACTIVE_MODEL,
        "busy": busy,
        "queue_count": qcount,
        "gpu_tier": tier,
        "precision": prec,
        "t4_compat": t4,
        "mock": False,
    }


def clear_vram(cfg, force=False):
    global ACTIVE_MODEL
    if force:
        interrupt_all(cfg)
        free_comfy_vram(cfg, "force-clear-vram")
        return {"ok": True, "forced": True, "active_model": None, "vram": get_vram_stats(cfg)}
    if is_generation_busy():
        raise BusyError("目前有任务正在推理，请完成后再清理显存（如异常卡死可使用强制清理）")
    if not GEN_LOCK.acquire(blocking=False):
        raise BusyError("目前有任务正在推理，请完成后再清理显存（如异常卡死可使用强制清理）")
    try:
        with VRAM_STATE_LOCK:
            if MOCK_MODE:
                MOCK_VRAM["used_gb"] = 0.8 if is_t4_compat(cfg) else 1.2
            else:
                comfy(cfg, "/free", {"unload_models": True, "free_memory": True}, timeout=30)
            ACTIVE_MODEL = None
        return {"ok": True, "forced": False, "active_model": None, "vram": get_vram_stats(cfg)}
    finally:
        GEN_LOCK.release()


def list_loras(cfg):
    if MOCK_MODE:
        return [
            "None",
            "custom_drive/anime_style_v1.safetensors",
            "custom_drive/cel_shading_fix.safetensors",
            "custom_drive/character_demo.safetensors",
        ]
    names = []
    try:
        info = comfy(cfg, "/object_info/LoraLoader", timeout=15)
        raw = info["LoraLoader"]["input"]["required"]["lora_name"][0]
        if isinstance(raw, list):
            names = [n for n in raw if str(n).lower().endswith(".safetensors")]
    except Exception:
        candidates = []
        lora_dir = cfg.get("anima", {}).get("lora_dir")
        if lora_dir:
            candidates.append(Path(lora_dir))
        if COMFY_DIR:
            candidates.append(COMFY_DIR / "models" / "loras")
        for base in candidates:
            if base.is_dir():
                for p in sorted(base.rglob("*.safetensors")):
                    if p.is_file():
                        names.append(str(p.relative_to(base)).replace("\\", "/"))
    deduped = ["None"]
    seen = {"None"}
    for n in names:
        if n and n not in seen:
            seen.add(n)
            deduped.append(n)
    return deduped


def generate(cfg, req, internal=False):
    busy = has_active_comfy_job() if internal else has_active_job()
    if busy:
        raise BusyError("目前已有生成任务正在运行，为防止 L4 24GB 显存溢出，请等待当前任务完成后再试")
    if not GEN_LOCK.acquire(blocking=False):
        raise BusyError("目前已有生成任务正在运行，为防止 L4 24GB 显存溢出，请等待当前任务完成后再试")
    try:
        ensure_model_vram(cfg, "h3")
        mode = req.get("mode", "ref")
        if mode not in ("ref", "frames", "text"):
            raise ValueError("未知的模式")
        duration = float(req["seconds"])
        tagged, chosen, task, src = collect(cfg, req, req["prompt"])
        final_text = req.get("final_prompt") or raw_prompt(tagged, task, duration, chosen, src)

        auto_size = None
        if src:
            auto_size = (src["width"], src["height"])
        elif task in ("I2VA", "FL2VA", "L2VA"):
            first = chosen["image"][0]
            auto_size = (first.get("width"), first.get("height")) if first.get("width") else None
        size = dims(req["aspect"], req["resolution"], auto_size)

        job_id = uuid.uuid4().hex[:12]
        src_job = None
        if src:
            tail = f"h3t_tail_{job_id}.mp4"
            conform(LIBRARY / src["file"], Path(cfg["comfy_input_dir"]) / tail, *size, src.get("has_audio"),
                    tail=cfg["extend"]["tail_seconds"])
            src_job = {"tail_name": tail}
        wf, seed = build_generate(cfg, final_text, chosen, task, req, size, src_job)
        prompt_id = queue_prompt(cfg, wf)
        job = {"id": prompt_id, "created": time.time(), "status": "queued", "mode": mode, "task": task,
               "prompt": req["prompt"], "final_prompt": final_text, "seed": seed, "aspect": req["aspect"],
               "resolution": req["resolution"], "width": size[0], "height": size[1], "seconds": req["seconds"],
               "intensity": req.get("intensity", "off"), "skill": req.get("skill") or "", "tray": req.get("tray", []),
               "first_id": req.get("first_id"), "last_id": req.get("last_id"),
               "fast": bool(req.get("fast", True)), "steps": wf[N_SCHED]["inputs"]["steps"],
               "transition_step": wf[N_SAMPLER]["inputs"]["transition_step"]}
        if src:
            job["extend"] = {"source_id": src["id"], "source_name": src["name"], "tail": src_job["tail_name"],
                             "has_audio": src.get("has_audio", False)}
        with lock:
            jobs = load_json(JOBS_PATH, [])
            jobs.insert(0, job)
            save_json(JOBS_PATH, jobs)
        return job
    finally:
        GEN_LOCK.release()


# ---------------------------------------------------------------- 🖼 picture generation (Qwen-Image 2.1)

def image_dims(aspect, size_key, refs):
    """Picture size from the long-side button; aspect "auto" follows the first reference (1:1 without one)."""
    long_side = IMAGE_SIZES.get(size_key, 1344)
    if aspect == "auto":
        a, b = (refs[0]["width"], refs[0]["height"]) if refs and refs[0].get("width") else (1, 1)
    else:
        a, b = ASPECTS.get(aspect, (1, 1))
    w, h = (long_side, long_side * b / a) if a >= b else (long_side * a / b, long_side)
    return round32(w), round32(h)


def image_refs(req, text):
    """Reference pictures for Qwen and the prompt with @图片N turned into Qwen's own tags.

    Qwen's official edit spec: with two or more inputs the prompt must name them <image1>, <image2> ...;
    with a single input it must not tag it at all. Without any @ mention every tray picture is used, in order."""
    index = {i["id"]: i for i in library_index()}
    tray = [t for t in req.get("tray", []) if index.get(t["id"], {}).get("kind") == "image"]
    if MENTION_RE.search(text):
        tagged, chosen = resolve_mentions(text, tray)
        refs = chosen["image"]
    else:
        tagged, refs = text, [index[t["id"]] for t in tray]
    if len(refs) > 9:
        raise ValueError("参考图最多 9 张")
    if ph3_mode(load_config()):  # P-H3 reads <Picture N> itself, up to 8 pictures (image_1 = the one edited)
        if len(refs) > 8:
            raise ValueError("P-H3 编辑最多 8 张图（第 1 张是要改的那张）")
        return tagged, refs
    if len(refs) == 1:
        word = "图片" if re.search(r"[㐀-鿿]", tagged) else "the image"
        tagged = re.sub(r"<Picture\s+1>", word, tagged)
    else:
        tagged = re.sub(r"<Picture\s+(\d+)>", r"<image\1>", tagged)
    return tagged, refs


def ph3_mode(cfg):
    return cfg["image"].get("engine", "qwen") == "ph3"


def ph3_graph(cfg, prompt, w, h, refs, seed):
    """PrunaAI's p-h3-image_lora_* workflows: the LoRA bypass-loaded on the H3 model, SigmaShift 1/1, the 8-step
    grid, BasicGuider, euler. Same node ids as the Qwen graph for the encoder, sampler and saver."""
    p = cfg["image"]["ph3"]
    g = {"iu": {"class_type": "UNETLoader", "inputs": {"unet_name": p["unet"], "weight_dtype": "default"}},
         "ilo": {"class_type": "LoraLoaderBypassModelOnly", "inputs": {"model": ["iu", 0], "lora_name": p["lora"],
                                                                       "strength_model": 1.0}},
         "ish": {"class_type": "MiniMaxH3SigmaShift", "inputs": {"model": ["ilo", 0], "shift_video": 1.0, "shift_audio": 1.0}},
         "il": {"class_type": "CLIPLoader", "inputs": {"clip_name": p["clip"], "type": "minimax", "device": "default"}},
         "iv": {"class_type": "VAELoader", "inputs": {"vae_name": p["vae"]}},
         N_IMG_ENC: {"class_type": "PH3ImageConditioning", "inputs": {"clip": ["il", 0], "vae": ["iv", 0], "prompt": prompt,
                                                                      "width": w, "height": h}},
         "ig": {"class_type": "BasicGuider", "inputs": {"model": ["ish", 0], "conditioning": [N_IMG_ENC, 0]}},
         "in": {"class_type": "RandomNoise", "inputs": {"noise_seed": seed}},
         "is": {"class_type": "KSamplerSelect", "inputs": {"sampler_name": "euler"}},
         "im": {"class_type": "ManualSigmas", "inputs": {"sigmas": p["sigmas"]}},
         N_IMG_SAMPLER: {"class_type": "SamplerCustomAdvanced", "inputs": {
             "noise": ["in", 0], "guider": ["ig", 0], "sampler": ["is", 0], "sigmas": ["im", 0],
             "latent_image": [N_IMG_ENC, 1]}},
         "id": {"class_type": "VAEDecode", "inputs": {"samples": [N_IMG_SAMPLER, 0], "vae": ["iv", 0]}},
         N_IMG_SAVE: {"class_type": "SaveImage", "inputs": {"images": ["id", 0], "filename_prefix": "H3Toybox/img"}}}
    for i, item in enumerate(refs, 1):  # image_1 is the picture edited, the rest are references, in order
        g[f"ir{i}"] = {"class_type": "LoadImage", "inputs": {"image": item["comfy_name"]}}
        g[N_IMG_ENC]["inputs"][f"images.image_{i}"] = [f"ir{i}", 0]
    return g


def image_graph(cfg, prompt, w, h, refs, seed):
    if ph3_mode(cfg):
        return ph3_graph(cfg, prompt, w, h, refs, seed)
    im = cfg["image"]
    g = {"iu": {"class_type": "UNETLoader", "inputs": {"unet_name": im["unet"], "weight_dtype": "default"}},
         "ic": {"class_type": "QwenImage21Cache", "inputs": {"model": ["iu", 0], "device": "auto", "dtype": "default"}},
         "il": {"class_type": "CLIPLoader", "inputs": {"clip_name": im["clip"], "type": "qwen_image", "device": "default"}},
         "iv": {"class_type": "VAELoader", "inputs": {"vae_name": im["vae"]}},
         N_IMG_ENC: {"class_type": "TextEncodeQwenImage21", "inputs": {"clip": ["il", 0], "prompt": prompt,
                                                                      "negative_prompt": "", "resolution": 1024,
                                                                      "vae": ["iv", 0]}},
         "ie": {"class_type": "EmptyLatentImage", "inputs": {"width": w, "height": h, "batch_size": 1}},
         N_IMG_SAMPLER: {"class_type": "KSampler", "inputs": {
             "model": ["ic", 0], "positive": [N_IMG_ENC, 0], "negative": [N_IMG_ENC, 1], "latent_image": ["ie", 0],
             "seed": seed, "steps": int(im["steps"]), "cfg": float(im["cfg"]), "sampler_name": "euler",
             "scheduler": "simple", "denoise": 1.0}},
         "id": {"class_type": "VAEDecode", "inputs": {"samples": [N_IMG_SAMPLER, 0], "vae": ["iv", 0]}},
         N_IMG_SAVE: {"class_type": "SaveImage", "inputs": {"images": ["id", 0], "filename_prefix": "H3Toybox/img"}}}
    for i, item in enumerate(refs, 1):  # the encoder's dynamic input: slot N must carry reference N
        g[f"ir{i}"] = {"class_type": "LoadImage", "inputs": {"image": item["comfy_name"]}}
        g[N_IMG_ENC]["inputs"][f"images.image_{i}"] = [f"ir{i}", 0]
    return g


def check_image_wiring(entry, refs):
    """Read back the graph ComfyUI really ran. A LoadImage that exists but is not wired into the encoder's
    dynamic `images` input passes every other check and silently turns an edit into plain text-to-image."""
    ran = (entry.get("prompt") or [None, None, {}])[2]
    enc = ran.get(N_IMG_ENC, {})
    for i, item in enumerate(refs, 1):
        link = enc.get("inputs", {}).get(f"images.image_{i}")
        src = ran.get(link[0], {}) if isinstance(link, list) else {}
        if src.get("class_type") != "LoadImage" or src.get("inputs", {}).get("image") != item["comfy_name"]:
            return f"参考图第 {i} 张没有接进 {enc.get('class_type', '编码节点')} 的 images.image_{i}"
    return None


def rewrite_image_prompt(cfg, tagged, refs):
    """Optional: rewrite with Qwen-Image's official rewriter spec (remote providers only; the local 9B is
    trained for H3 video prompts, not pictures). The spec answers in JSON; only the prompt goes to Qwen."""
    rw = cfg["rewriter"]
    provider = rw.get("provider", "local")
    if provider not in ("gemini", "openai"):
        raise ValueError("图片的提示词改写要用 Gemini 或 OpenAI 端点（本地 9B 是视频专用的改写模型）")
    spec = Path(cfg["image"]["ph3"]["spec"] if ph3_mode(cfg) else cfg["image"]["spec_edit" if refs else "spec_t2i"]
                ).read_text(encoding="utf-8")
    system = spec + "\n\nReturn only the final rewritten prompt, nothing else."
    parts = [("text", f"User input: {tagged}\nNumber of input images: {len(refs)}")]
    for i, item in enumerate(refs, 1):
        with Image.open(media_path(item)) as im:
            im = ImageOps.exif_transpose(im).convert("RGB")
            im.thumbnail((int(rw["image_side"]),) * 2)  # keep its real shape: the spec reads the ratio off it
            parts += [("text", f"<Picture {i}>:" if ph3_mode(cfg) else f"<image{i}>:"), ("image", im)]
    out = (rewrite_gemini(rw["gemini"], rw, system, parts) if provider == "gemini"
           else rewrite_openai(rw["openai"], rw, system, parts))
    out = re.sub(r"^```\w*\n|\n```$", "", out.strip())
    m = re.search(r"\{.*\}", out, flags=re.S)
    if m:
        try:
            data = json.loads(m.group(0))
            out = str(data.get("rewritten_prompt") or data.get("prompt") or out).strip()
        except ValueError:
            pass
    return out


def generate_image(cfg, req):
    if not req.get("prompt", "").strip():
        raise ValueError("请先写一段描述哦")
    if not cfg["image"].get("installed", True):  # Colab: the picture models are an optional download
        raise ValueError("这台还没有安装生图模型：回到 Colab 第 ② 格勾选「INSTALL_IMAGE」再执行一次，然后重跑 ③")
    if has_active_job():
        raise BusyError("目前已有生成任务正在运行，为防止 L4 24GB 显存溢出，请等待当前任务完成后再试")
    if not GEN_LOCK.acquire(blocking=False):
        raise BusyError("目前已有生成任务正在运行，为防止 L4 24GB 显存溢出，请等待当前任务完成后再试")
    try:
        ensure_model_vram(cfg, "ph3" if ph3_mode(cfg) else "image")
        tagged, refs = image_refs(req, req["prompt"])
        final_text = req.get("final_prompt") or tagged
        w, h = image_dims(req.get("aspect", "auto"), req.get("image_size", "1.3K"), refs)
        seed = req.get("seed")
        seed = int(seed) if seed not in (None, "", -1) else random.randint(0, 2**48)
        prompt_id = queue_prompt(cfg, image_graph(cfg, final_text, w, h, refs, seed))
        job = {"id": prompt_id, "created": time.time(), "status": "queued", "mode": "image",
               "task": "Edit" if refs else "T2I", "prompt": req["prompt"], "final_prompt": final_text, "seed": seed,
               "aspect": req.get("aspect", "auto"), "image_size": req.get("image_size", "1.3K"), "width": w, "height": h,
               "tray": req.get("tray", []), "refs": [r["comfy_name"] for r in refs],
               "engine": cfg["image"].get("engine", "qwen"),
               "steps": 8 if ph3_mode(cfg) else int(cfg["image"]["steps"])}
        with lock:
            jobs = load_json(JOBS_PATH, [])
            jobs.insert(0, job)
            save_json(JOBS_PATH, jobs)
        return job
    finally:
        GEN_LOCK.release()


# ---------------------------------------------------------------- 🎨 Anima T2I

def get_object_info(cfg, refresh=False):
    global _OBJECT_INFO_CACHE
    if _OBJECT_INFO_CACHE is None or refresh:
        _OBJECT_INFO_CACHE = comfy(cfg, "/object_info", timeout=20)
    return _OBJECT_INFO_CACHE


def validate_and_adapt_anima_workflow(cfg, wf):
    """Validate anima_api.json node classes & input fields against ComfyUI /object_info."""
    info = get_object_info(cfg)
    missing_nodes = []
    missing_fields = []
    for nid, node in wf.items():
        ctype = node.get("class_type")
        if ctype not in info:
            missing_nodes.append(f"node {nid} ({ctype})")
            continue
        req_inputs = info[ctype].get("input", {}).get("required", {})
        opt_inputs = info[ctype].get("input", {}).get("optional", {})
        allowed = set(req_inputs) | set(opt_inputs)
        for field in (node.get("inputs") or {}):
            if field not in allowed:
                missing_fields.append(f"node {nid} ({ctype}).{field}")
    if missing_nodes or missing_fields:
        parts = []
        if missing_nodes:
            parts.append("缺失节点类别: " + ", ".join(missing_nodes))
        if missing_fields:
            parts.append("缺失或不兼容输入字段: " + ", ".join(missing_fields))
        raise RuntimeError("Anima 工作流与目前 ComfyUI 版本不兼容 — " + "；".join(parts))

    # Auto-adapt CLIPLoader.type if current ComfyUI prefers qwen_image over stable_diffusion
    clip_req = info.get("CLIPLoader", {}).get("input", {}).get("required", {})
    clip_types = clip_req.get("type", [[]])[0]
    if isinstance(clip_types, list) and "2" in wf:
        cur_type = wf["2"]["inputs"].get("type")
        if cur_type not in clip_types:
            for alt in ("qwen_image", "stable_diffusion", "sd3"):
                if alt in clip_types:
                    wf["2"]["inputs"]["type"] = alt
                    break

    # Auto-adapt KSampler sampler_name if er_sde is unavailable in older ComfyUI
    ksampler_req = info.get("KSampler", {}).get("input", {}).get("required", {})
    samplers = ksampler_req.get("sampler_name", [[]])[0]
    if isinstance(samplers, list) and "8" in wf:
        cur_sampler = wf["8"]["inputs"].get("sampler_name")
        if cur_sampler not in samplers:
            for alt in ("er_sde", "euler_ancestral", "euler"):
                if alt in samplers:
                    wf["8"]["inputs"]["sampler_name"] = alt
                    break


def _mock_anima_worker(job_id, w, h):
    for _ in range(5):
        if job_id in MOCK_CANCEL:
            MOCK_CANCEL.discard(job_id)
            return
        time.sleep(0.2)
    with lock:
        jobs = load_json(JOBS_PATH, [])
        for j in jobs:
            if j["id"] == job_id and j["status"] == "running":
                j["progress"] = {"stage": "draw", "percent": 55, "eta": 1, "live": True}
        save_json(JOBS_PATH, jobs)
    for _ in range(5):
        if job_id in MOCK_CANCEL:
            MOCK_CANCEL.discard(job_id)
            return
        time.sleep(0.2)
    if job_id in MOCK_CANCEL:
        MOCK_CANCEL.discard(job_id)
        return
    fname = f"anima_mock_{job_id}.png"
    OUTPUTS.mkdir(parents=True, exist_ok=True)
    (OUTPUTS / fname).write_bytes(_make_mock_png(min(512, w), min(512, h)))
    with lock:
        jobs = load_json(JOBS_PATH, [])
        for j in jobs:
            if j["id"] == job_id:
                if j.get("status") == "cancelled" or job_id in MOCK_CANCEL:
                    MOCK_CANCEL.discard(job_id)
                    return
                j.update(status="done", finished=time.time(), mock_output=fname)
                j.pop("progress", None)
        save_json(JOBS_PATH, jobs)


def build_anima_workflow(cfg, req, wf=None):
    """Build and patch the Anima workflow graph, supporting dual-LoRA (Drive custom + Turbo)."""
    anima_cfg = cfg["anima"]
    if wf is None:
        wf_path = Path(anima_cfg["workflow_path"])
        if not wf_path.is_file():
            raise RuntimeError(f"找不到 Anima 工作流模板：{wf_path}")
        wf = json.loads(wf_path.read_text(encoding="utf-8"))
    else:
        wf = copy.deepcopy(wf)

    prompt = (req.get("prompt") or "").strip()
    w = max(256, min(2048, int(req.get("width") or 1024)))
    h = max(256, min(2048, int(req.get("height") or 1024)))
    if is_t4_compat(cfg):
        # Clamp oversized resolutions on 15GB T4 to avoid OOM
        w = min(1280, w)
        h = min(1280, h)
        if w * h > 1280 * 1024:
            scale = (1280 * 1024 / (w * h)) ** 0.5
            w = max(256, (int(w * scale) // 64) * 64)
            h = max(256, (int(h * scale) // 64) * 64)

    turbo = bool(req.get("turbo", False))
    if turbo:
        steps = max(8, min(12, int(req.get("steps") or anima_cfg.get("turbo_steps", 10))))
        cfg_val = float(anima_cfg.get("turbo_cfg", 1.0))
        sampler_name = anima_cfg.get("turbo_sampler", "euler")
        scheduler = anima_cfg.get("turbo_scheduler", "simple")
    else:
        steps = max(1, min(100, int(req.get("steps") or 30)))
        cfg_val = float(req.get("cfg") if req.get("cfg") not in (None, "") else 4.5)
        sampler_name = (req.get("sampler") or anima_cfg.get("sampler", "er_sde")).strip()
        scheduler = (req.get("scheduler") or anima_cfg.get("scheduler", "simple")).strip()

    raw_seed = req.get("seed")
    seed = int(raw_seed) if raw_seed not in (None, "", -1) else random.randint(0, 2**48)
    neg = (req.get("negative_prompt") or "worst quality, low quality, score_1, score_2, score_3").strip()
    lora_name = (req.get("lora_name") or "None").strip()
    lora_strength = float(req.get("lora_strength") if req.get("lora_strength") not in (None, "") else 0.8)
    has_custom_lora = not (lora_name in ("", "None") or lora_strength <= 0)

    batch_size = int(req.get("batch_size") or 1)
    if is_t4_compat(cfg):
        batch_size = 1
    else:
        batch_size = max(1, min(4, batch_size))

    wf["1"]["inputs"]["unet_name"] = anima_cfg.get("unet", "anima-base-v1.0.safetensors")
    wf["2"]["inputs"]["clip_name"] = anima_cfg.get("clip", "qwen_3_06b_base.safetensors")
    wf["3"]["inputs"]["vae_name"] = anima_cfg.get("vae", "qwen_image_vae.safetensors")
    wf["5"]["inputs"]["text"] = prompt
    wf["6"]["inputs"]["text"] = neg
    wf["7"]["inputs"]["width"] = w
    wf["7"]["inputs"]["height"] = h
    wf["7"]["inputs"]["batch_size"] = batch_size
    wf["8"]["inputs"]["seed"] = seed
    wf["8"]["inputs"]["steps"] = steps
    wf["8"]["inputs"]["cfg"] = cfg_val
    wf["8"]["inputs"]["sampler_name"] = sampler_name
    wf["8"]["inputs"]["scheduler"] = scheduler

    if has_custom_lora:
        wf["4"]["inputs"]["model"] = ["1", 0]
        wf["4"]["inputs"]["clip"] = ["2", 0]
        wf["4"]["inputs"]["lora_name"] = lora_name
        wf["4"]["inputs"]["strength_model"] = lora_strength
        wf["4"]["inputs"]["strength_clip"] = lora_strength
    else:
        wf.pop("4", None)

    if turbo and "11" in wf:
        wf["11"]["inputs"]["lora_name"] = anima_cfg.get("turbo_lora", "anima/anima-turbo-lora-v0.2.safetensors")
        wf["11"]["inputs"]["strength_model"] = 1.0
        wf["11"]["inputs"]["strength_clip"] = 1.0
        wf["11"]["inputs"]["model"] = ["4", 0] if has_custom_lora else ["1", 0]
        wf["11"]["inputs"]["clip"] = ["4", 1] if has_custom_lora else ["2", 0]
        wf["5"]["inputs"]["clip"] = ["11", 1]
        wf["6"]["inputs"]["clip"] = ["11", 1]
        wf["8"]["inputs"]["model"] = ["11", 0]
    else:
        wf.pop("11", None)
        wf["5"]["inputs"]["clip"] = ["4", 1] if has_custom_lora else ["2", 0]
        wf["6"]["inputs"]["clip"] = ["4", 1] if has_custom_lora else ["2", 0]
        wf["8"]["inputs"]["model"] = ["4", 0] if has_custom_lora else ["1", 0]

    params = {
        "prompt": prompt, "negative_prompt": neg, "width": w, "height": h,
        "steps": steps, "cfg": cfg_val, "sampler": sampler_name, "scheduler": scheduler,
        "seed": seed, "lora_name": lora_name, "lora_strength": lora_strength,
        "turbo": turbo, "batch_size": batch_size,
    }
    return wf, params


def _submit_single_anima(cfg, req, batch_id=None):
    with GEN_LOCK:
        ensure_model_vram(cfg, "anima")
        wf, p = build_anima_workflow(cfg, req)
        if MOCK_MODE:
            job_id = uuid.uuid4().hex[:12]
            job = {
                "id": job_id, "created": time.time(), "status": "running", "mode": "image",
                "task": "Anima", "prompt": p["prompt"], "final_prompt": p["prompt"],
                "negative_prompt": p["negative_prompt"], "seed": p["seed"],
                "width": p["width"], "height": p["height"], "steps": p["steps"], "cfg": p["cfg"],
                "sampler": p["sampler"], "scheduler": p["scheduler"], "turbo": p["turbo"],
                "lora_name": p["lora_name"], "lora_strength": p["lora_strength"],
                "batch_size": p["batch_size"], "batch_id": batch_id, "starred": False,
                "engine": "anima",
                "progress": {"stage": "draw", "percent": 15, "eta": 2, "live": True},
            }
            with lock:
                jobs = load_json(JOBS_PATH, [])
                jobs.insert(0, job)
                save_json(JOBS_PATH, jobs)
            threading.Thread(target=_mock_anima_worker, args=(job_id, p["width"], p["height"]), daemon=True).start()
            return job

        validate_and_adapt_anima_workflow(cfg, wf)
        prompt_id = queue_prompt(cfg, wf)
        job = {
            "id": prompt_id, "created": time.time(), "status": "queued", "mode": "image",
            "task": "Anima", "prompt": p["prompt"], "final_prompt": p["prompt"],
            "negative_prompt": p["negative_prompt"], "seed": p["seed"],
            "width": p["width"], "height": p["height"], "steps": p["steps"], "cfg": p["cfg"],
            "sampler": p["sampler"], "scheduler": p["scheduler"], "turbo": p["turbo"],
            "lora_name": p["lora_name"], "lora_strength": p["lora_strength"],
            "batch_size": p["batch_size"], "batch_id": batch_id, "starred": False,
            "engine": "anima",
        }
        with lock:
            jobs = load_json(JOBS_PATH, [])
            jobs.insert(0, job)
            save_json(JOBS_PATH, jobs)
        return job


def generate_anima(cfg, req):
    prompt = (req.get("prompt") or "").strip()
    if not prompt:
        raise ValueError("请先输入 Anima 生图提示词")
    if is_generation_busy():
        raise BusyError("目前已有生成任务正在运行，为防止显存溢出，请等待当前任务完成后再试")
    job = _submit_single_anima(cfg, req)
    return {"ok": True, "job": job, "vram": get_vram_stats(cfg)}


def _update_batch(batch_id, **fields):
    with ANIMA_BATCH_LOCK:
        batches = load_json(ANIMA_BATCH_PATH, [])
        for b in batches:
            if b["id"] == batch_id:
                b.update(fields)
                out = dict(b)
                break
        else:
            out = None
        save_json(ANIMA_BATCH_PATH, batches)
    return out


def _anima_batch_worker(cfg, batch_id, items):
    job_ids = []
    completed = 0
    failed = 0
    cancelled = False
    try:
        for idx, item_req in enumerate(items, 1):
            if batch_id in ANIMA_BATCH_CANCEL:
                cancelled = True
                break
            _update_batch(batch_id, current_index=idx)
            job = _submit_single_anima(cfg, item_req, batch_id=batch_id)
            job_ids.append(job["id"])
            _update_batch(batch_id, job_ids=list(job_ids))
            while True:
                if MOCK_MODE:
                    with lock:
                        cur = next((j for j in load_json(JOBS_PATH, []) if j["id"] == job["id"]), None)
                    time.sleep(0.15)
                else:
                    cur = next((j for j in refresh_jobs(cfg) if j["id"] == job["id"]), None)
                    time.sleep(0.8)
                if cur is None or cur["status"] in ("done", "error", "cancelled"):
                    if cur and cur["status"] == "done":
                        completed += 1
                    elif cur and cur["status"] == "cancelled":
                        cancelled = True
                    else:
                        failed += 1
                    _update_batch(batch_id, completed=completed, failed=failed, job_ids=list(job_ids))
                    break
            if batch_id in ANIMA_BATCH_CANCEL:
                cancelled = True
                break
        _update_batch(
            batch_id,
            status="cancelled" if cancelled else "done",
            completed=completed,
            failed=failed,
            job_ids=list(job_ids),
            finished=time.time(),
        )
    except Exception as e:
        _update_batch(batch_id, status="error", error=str(e), finished=time.time())
    finally:
        ANIMA_BATCH_CANCEL.discard(batch_id)


def start_anima_batch(cfg, req):
    if is_generation_busy():
        raise BusyError("目前已有生成任务正在运行，为防止显存溢出，请等待当前任务完成后再试")
    batch_mode = (req.get("batch_mode") or "random").strip()
    if batch_mode not in ("random", "prompts"):
        raise ValueError("未知的批量抽卡模式")

    seed_mode = (req.get("seed_mode") or "random").strip()
    raw_seed = req.get("seed")
    base_seed = int(raw_seed) if raw_seed not in (None, "", -1) else random.randint(0, 2**48)

    items = []
    if batch_mode == "random":
        prompt = (req.get("prompt") or "").strip()
        if not prompt:
            raise ValueError("请先输入 Anima 生图提示词")
        count = max(1, min(50, int(req.get("batch_count") or 1)))
        for i in range(count):
            item = dict(req)
            item["prompt"] = prompt
            item["seed"] = (base_seed + i) if seed_mode == "increment" else random.randint(0, 2**48)
            items.append(item)
    else:
        raw_prompts = req.get("prompts") or ""
        if isinstance(raw_prompts, str):
            lines = [ln.strip() for ln in raw_prompts.splitlines() if ln.strip()]
        elif isinstance(raw_prompts, list):
            lines = [str(ln).strip() for ln in raw_prompts if str(ln).strip()]
        else:
            lines = []
        if not lines:
            raise ValueError("请至少输入一行提示词")
        lines = lines[:50]
        for i, ln in enumerate(lines):
            item = dict(req)
            item["prompt"] = ln
            item["seed"] = (base_seed + i) if seed_mode == "increment" else random.randint(0, 2**48)
            items.append(item)

    batch_id = "ab_" + uuid.uuid4().hex[:10]
    batch = {
        "id": batch_id,
        "created": time.time(),
        "status": "running",
        "batch_mode": batch_mode,
        "total": len(items),
        "completed": 0,
        "failed": 0,
        "current_index": 0,
        "job_ids": [],
        "error": None,
    }
    with ANIMA_BATCH_LOCK:
        batches = load_json(ANIMA_BATCH_PATH, [])
        batches.insert(0, batch)
        save_json(ANIMA_BATCH_PATH, batches[:30])
    threading.Thread(target=_anima_batch_worker, args=(cfg, batch_id, items), daemon=True).start()
    return {"ok": True, "batch": batch}


def cancel_job(cfg, job_id):
    if not job_id:
        raise ValueError("缺少 job id")
    MOCK_CANCEL.add(job_id)
    batch_id = None
    with lock:
        jobs = load_json(JOBS_PATH, [])
        found = None
        for j in jobs:
            if j["id"] == job_id:
                found = j
                batch_id = j.get("batch_id")
                if j.get("status") in ("queued", "running", "joining"):
                    j["status"] = "cancelled"
                    j["error"] = "已手动中断"
                    j["finished"] = time.time()
                    j.pop("progress", None)
                break
        if found is None:
            raise ValueError("找不到该任务")
        save_json(JOBS_PATH, jobs)
    if batch_id:
        ANIMA_BATCH_CANCEL.add(batch_id)
        _update_batch(batch_id, cancel_requested=True)
    _comfy_interrupt_and_dequeue(cfg, [job_id])
    if not MOCK_MODE:
        time.sleep(0.3)
    free_comfy_vram(cfg, "post-cancel-job")
    return {"ok": True, "id": job_id, "vram": get_vram_stats(cfg)}


def interrupt_all(cfg):
    active_ids = []
    with lock:
        jobs = load_json(JOBS_PATH, [])
        for j in jobs:
            if j.get("status") in ("queued", "running", "joining"):
                active_ids.append(j["id"])
                MOCK_CANCEL.add(j["id"])
                j["status"] = "cancelled"
                j["error"] = "已手动中断"
                j["finished"] = time.time()
                j.pop("progress", None)
        save_json(JOBS_PATH, jobs)
    with ANIMA_BATCH_LOCK:
        batches = load_json(ANIMA_BATCH_PATH, [])
        for b in batches:
            if b.get("status") == "running":
                ANIMA_BATCH_CANCEL.add(b["id"])
                b["status"] = "cancelled"
                b["cancel_requested"] = True
                b["finished"] = time.time()
        save_json(ANIMA_BATCH_PATH, batches)
    with LONG_VIDEO_LOCK:
        lvs = load_json(LONG_VIDEOS_PATH, [])
        for r in lvs:
            if r.get("status") == "running":
                LONG_VIDEO_CANCEL.add(r["id"])
                r["status"] = "cancelled"
                r["cancel_requested"] = True
                r["finished"] = time.time()
        save_json(LONG_VIDEOS_PATH, lvs)
    with AGENT_LOCK:
        runs = load_json(AGENT_PATH, [])
        for r in runs:
            if r.get("status") in ("queued", "planning", "generating"):
                AGENT_CANCEL.add(r["id"])
                r["status"] = "cancelled"
                r["error"] = "已手动中断"
        save_json(AGENT_PATH, runs)
    _comfy_interrupt_and_dequeue(cfg, active_ids)
    if not MOCK_MODE:
        time.sleep(0.3)
    free_comfy_vram(cfg, "post-interrupt-all")
    return {"ok": True, "cancelled_jobs": active_ids, "vram": get_vram_stats(cfg)}


def cancel_anima_batch(batch_id, cfg=None):
    if not batch_id:
        raise ValueError("缺少 batch id")
    ANIMA_BATCH_CANCEL.add(batch_id)
    b = _update_batch(batch_id, cancel_requested=True)
    if b is None:
        raise ValueError("找不到批量任务")
    active_ids = []
    with lock:
        jobs = load_json(JOBS_PATH, [])
        for j in jobs:
            if j.get("batch_id") == batch_id and j.get("status") in ("queued", "running"):
                active_ids.append(j["id"])
                MOCK_CANCEL.add(j["id"])
                j["status"] = "cancelled"
                j["error"] = "已手动中断"
                j["finished"] = time.time()
                j.pop("progress", None)
        save_json(JOBS_PATH, jobs)
    if cfg and active_ids:
        _comfy_interrupt_and_dequeue(cfg, active_ids)
        if not MOCK_MODE:
            time.sleep(0.3)
        free_comfy_vram(cfg, "post-cancel-anima-batch")
    return {"ok": True, "batch": b}


def star_anima_job(job_id, starred=True):
    with lock:
        jobs = load_json(JOBS_PATH, [])
        found = None
        for j in jobs:
            if j["id"] == job_id:
                j["starred"] = bool(starred)
                found = j
                break
        if found is None:
            raise ValueError("找不到该生图任务")
        save_json(JOBS_PATH, jobs)
    return {"ok": True, "id": job_id, "starred": bool(starred)}


def build_anima_zip(cfg, job_ids):
    if not job_ids:
        raise ValueError("请先勾选至少一张图片")
    with lock:
        jobs_map = {j["id"]: j for j in load_json(JOBS_PATH, [])}
    buf = io.BytesIO()
    added = 0
    with zipfile.ZipFile(buf, "w", compression=zipfile.ZIP_DEFLATED) as zf:
        for idx, jid in enumerate(job_ids, 1):
            job = jobs_map.get(jid)
            if not job or job.get("status") != "done":
                continue
            img_bytes = None
            if job.get("mock_output"):
                p = OUTPUTS / job["mock_output"]
                if p.is_file():
                    img_bytes = p.read_bytes()
            elif job.get("image"):
                tmp = OUTPUTS / f"_zip_{jid}.png"
                try:
                    comfy_download(cfg, job["image"], tmp)
                    img_bytes = tmp.read_bytes()
                finally:
                    tmp.unlink(missing_ok=True)
            if not img_bytes:
                continue
            stem = f"{idx:03d}_{jid}"
            zf.writestr(f"{stem}.png", img_bytes)
            meta = {
                "id": jid,
                "prompt": job.get("prompt", ""),
                "negative_prompt": job.get("negative_prompt", ""),
                "seed": job.get("seed"),
                "width": job.get("width"),
                "height": job.get("height"),
                "steps": job.get("steps"),
                "cfg": job.get("cfg"),
                "sampler": job.get("sampler"),
                "scheduler": job.get("scheduler"),
                "turbo": bool(job.get("turbo", False)),
                "lora_name": job.get("lora_name", "None"),
                "lora_strength": job.get("lora_strength"),
                "starred": bool(job.get("starred", False)),
            }
            zf.writestr(f"{stem}.json", json.dumps(meta, ensure_ascii=False, indent=2))
            added += 1
    if added == 0:
        raise ValueError("所选图片尚未完成或文件不存在")
    return buf.getvalue()


def saved_image(entry):
    outputs = entry.get("outputs", {})
    ordered = [outputs[k] for k in (N_IMG_SAVE, N_ANIMA_SAVE) if k in outputs] + list(outputs.values())
    for node_out in ordered:
        for f in node_out.get("images", []) or []:
            if isinstance(f, dict) and f.get("type", "output") == "output":
                return f
    return None


def image_estimate(job, st, stats):
    """(stage, percent, eta): model loading first, then KSampler steps at the measured median pace."""
    n = int(job.get("steps", 25))
    step = stats.get("img_step", 1.2)
    pre = stats.get("img_pre", 20.0)
    if not st or not st.get("started"):
        return "queued", 0, pre + n * step
    elapsed = time.time() - st["started"]
    steps = st["steps"]
    if not steps:
        return "prepare", max(1, min(30, int(100 * elapsed / (elapsed + pre + n * step)))), max(3.0, pre - elapsed) + n * step
    durs = [steps[i][0] - steps[i - 1][0] for i in range(1, len(steps))]
    if durs:
        step = sorted(durs)[len(durs) // 2]
    v = steps[-1][1]
    if v >= n:
        return "decode", 97, 3
    remain = (n - v) * step + 3
    return "draw", max(1, min(99, int(100 * elapsed / (elapsed + remain)))), remain


def learn_image(st):
    steps = (st or {}).get("steps") or []
    if not st or not st.get("started") or len(steps) < 3:
        return
    durs = [steps[i][0] - steps[i - 1][0] for i in range(1, len(steps))]
    sample = {"img_pre": max(0.0, steps[0][0] - st["started"]), "img_step": sorted(durs)[len(durs) // 2]}
    with lock:
        stats = load_json(STATS_PATH, DEFAULT_STATS)
        for k, v in sample.items():
            stats[k] = round(stats[k] * 0.6 + v * 0.4, 3) if k in stats else round(v, 3)
        save_json(STATS_PATH, stats)


def saved_video(entry):
    """The video our SaveVideo node wrote.

    LoadVideo also reports its input file as a UI output (type "input"), so only files of
    type "output" count, and the save node ("sv"; "364" for H3 Studio's VHS jobs) is preferred.
    """
    outputs = entry.get("outputs", {})
    ordered = [outputs[k] for k in ("sv", "364") if k in outputs] + list(outputs.values())
    for node_out in ordered:
        for key in ("images", "gifs", "videos", "video"):
            for f in node_out.get(key, []) or []:
                if (isinstance(f, dict) and f.get("type", "output") == "output"
                        and str(f.get("filename", "")).lower().endswith((".mp4", ".webm", ".mkv", ".mov"))):
                    return f
    return None


def align_h3_seconds(seconds, fps=FPS):
    """Align requested duration to H3's 17k + 5 frame grid at 24 fps."""
    raw = max(5, round(float(seconds) * fps))
    aligned = raw + (5 - (raw % 17)) % 17
    return aligned, round(aligned / fps, 3)


def stitch_clips(clip_paths, dest, crossfade=0.15):
    """Concatenate mp4 segments via ffmpeg, applying audio crossfade between adjacent clips."""
    paths = [Path(p) for p in clip_paths if Path(p).is_file()]
    if not paths:
        raise RuntimeError("没有可拼接的视频片段")
    if len(paths) == 1:
        shutil.copyfile(paths[0], dest)
        return dest
    exe = ffmpeg_exe()
    cmd = [exe, "-y", "-loglevel", "error"]
    for p in paths:
        cmd += ["-i", str(p)]
    n = len(paths)
    v_inputs = "".join(f"[{i}:v]" for i in range(n))
    if crossfade and float(crossfade) > 0:
        d = round(float(crossfade), 3)
        a_parts = [f"[{i}:a]aresample=48000,aformat=channel_layouts=stereo[a{i}]" for i in range(n)]
        cur_a = "a0"
        for i in range(1, n):
            nxt = f"ax{i}" if i < n - 1 else "a"
            a_parts.append(f"[{cur_a}][a{i}]acrossfade=d={d}:c1=tri:c2=tri[{nxt}]")
            cur_a = nxt
        fc = ";".join(a_parts) + f";{v_inputs}concat=n={n}:v=1:a=0[v]"
    else:
        a_inputs = "".join(f"[{i}:a]" for i in range(n))
        fc = f"{v_inputs}concat=n={n}:v=1:a=0[v];{a_inputs}concat=n={n}:v=0:a=1[a]"
    cmd += [
        "-filter_complex", fc,
        "-map", "[v]", "-map", "[a]",
        "-c:v", "libx264", "-crf", "17", "-preset", "veryfast", "-pix_fmt", "yuv420p",
        "-c:a", "aac", "-b:a", "192k", "-movflags", "+faststart", str(dest),
    ]
    subprocess.run(cmd, check=True, capture_output=True)
    return dest


def _lv_update(run_id, **fields):
    with LONG_VIDEO_LOCK:
        runs = load_json(LONG_VIDEOS_PATH, [])
        out = None
        for r in runs:
            if r["id"] == run_id:
                r.update(fields)
                out = dict(r)
                break
        save_json(LONG_VIDEOS_PATH, runs)
    return out


def _build_auto_extend_segments(total_seconds, step_seconds, prompt, anti_burn_strength):
    total = max(16.0, min(60.0, float(total_seconds or 20)))
    step = max(4.0, min(15.0, float(step_seconds or 5)))
    durations = []
    rem = total
    while rem > 0.01:
        if rem <= step:
            if durations and rem < 4.0:
                durations[-1] = min(15.0, durations[-1] + rem)
            else:
                durations.append(max(4.0, rem))
            break
        durations.append(step)
        rem -= step
    segs = []
    for idx, dur in enumerate(durations):
        _, aligned_sec = align_h3_seconds(dur)
        segs.append({
            "index": idx + 1,
            "prompt": prompt,
            "seconds": aligned_sec,
            "extend": idx > 0,
            "anti_burn_strength": 0.0 if idx == 0 else float(anti_burn_strength),
        })
    return segs


def _long_video_worker(cfg, run_id, req, seg_specs):
    OUTPUTS.mkdir(parents=True, exist_ok=True)
    completed_files = []
    prev_asset_id = None
    cancelled = False
    try:
        for idx, seg in enumerate(seg_specs):
            if run_id in LONG_VIDEO_CANCEL:
                cancelled = True
                break
            _lv_update(run_id, current_segment=idx + 1)
            seg_fname = f"lv_{run_id}_seg{idx + 1}.mp4"
            seg_path = OUTPUTS / seg_fname

            if MOCK_MODE:
                time.sleep(0.35)
                seg_path.write_bytes(b"MOCK_MP4_SEGMENT")
                completed_files.append(seg_fname)
                _lv_update(run_id, completed_segments=len(completed_files), segment_files=list(completed_files))
                continue

            tray = list(req.get("tray") or [])
            if seg.get("extend") and prev_asset_id:
                tray = [t for t in tray if not t.get("extend")]
                tray.append({"id": prev_asset_id, "use_audio": True, "extend": True})
            else:
                tray = [dict(t, extend=False) for t in tray]

            seg_req = {
                "mode": "ref" if tray else "text",
                "prompt": seg["prompt"],
                "tray": tray,
                "seconds": seg["seconds"],
                "aspect": req.get("aspect", "16:9"),
                "resolution": req.get("resolution", "720P"),
                "intensity": req.get("intensity", "off"),
                "anime_style": bool(req.get("anime_style", False)),
                "anime_strength": req.get("anime_strength", 1.0),
                "anti_burn_strength": seg.get("anti_burn_strength", 0.0),
                "skill": req.get("skill", ""),
                "fast": bool(req.get("fast", True)),
                "seed": None,
            }
            job = generate(cfg, seg_req, internal=True)
            _lv_update(run_id, active_job_id=job["id"])
            while True:
                if run_id in LONG_VIDEO_CANCEL:
                    cancelled = True
                    break
                cur = next((j for j in refresh_jobs(cfg) if j["id"] == job["id"]), None)
                if cur is None:
                    raise RuntimeError("长视频片段任务丢失")
                if cur["status"] == "cancelled":
                    cancelled = True
                    break
                if cur["status"] == "error":
                    raise RuntimeError(cur.get("error") or "片段生成失败")
                if cur["status"] == "done":
                    if cur.get("video"):
                        comfy_download(cfg, cur["video"], seg_path)
                    elif cur.get("full_video"):
                        shutil.copyfile(OUTPUTS / cur["full_video"], seg_path)
                    completed_files.append(seg_fname)
                    _lv_update(run_id, completed_segments=len(completed_files), segment_files=list(completed_files))
                    if seg_specs[idx + 1]["extend"] if idx + 1 < len(seg_specs) else False:
                        item = add_output_to_library(cfg, cur["id"], req.get("folder"))
                        prev_asset_id = item["id"]
                    break
                time.sleep(2.0)

        final_name = None
        if completed_files and not cancelled:
            final_name = f"lv_{run_id}_final.mp4"
            if MOCK_MODE:
                (OUTPUTS / final_name).write_bytes(b"MOCK_FINAL_MP4")
            else:
                crossfade = cfg.get("long_video", {}).get("audio_crossfade", 0.15) if req.get("long_mode") == "auto_extend" else (
                    cfg.get("long_video", {}).get("audio_crossfade", 0.15) if req.get("audio_crossfade", True) else 0.0
                )
                stitch_clips([OUTPUTS / f for f in completed_files], OUTPUTS / final_name, crossfade=crossfade)
        _lv_update(
            run_id,
            status="cancelled" if cancelled else "done",
            completed_segments=len(completed_files),
            segment_files=list(completed_files),
            final_video=final_name,
            finished=time.time(),
        )
    except Exception as e:
        _lv_update(
            run_id,
            status="error",
            error=str(e),
            completed_segments=len(completed_files),
            segment_files=list(completed_files),
            finished=time.time(),
        )
    finally:
        LONG_VIDEO_CANCEL.discard(run_id)


def start_long_video(cfg, req):
    if is_generation_busy():
        raise BusyError("目前已有生成任务正在运行，为防止显存溢出，请等待当前任务完成后再试")
    long_mode = (req.get("long_mode") or "auto_extend").strip()
    if long_mode not in ("auto_extend", "multi_shot"):
        raise ValueError("未知的长视频模式")

    if long_mode == "auto_extend":
        prompt = (req.get("prompt") or "").strip()
        if not prompt:
            raise ValueError("请先输入长视频描述")
        total_sec = float(req.get("total_seconds") or 20)
        step_sec = float(req.get("step_seconds") or 5)
        ab_default = cfg.get("long_video", {}).get("anti_burn_strength", 0.5)
        ab_strength = float(req.get("anti_burn_strength") if req.get("anti_burn_strength") not in (None, "") else ab_default)
        seg_specs = _build_auto_extend_segments(total_sec, step_sec, prompt, ab_strength)
    else:
        raw_shots = req.get("shots") or []
        if not isinstance(raw_shots, list) or not raw_shots:
            raise ValueError("多短镜头模式至少需要一个镜头")
        seg_specs = []
        for i, s in enumerate(raw_shots[:12], 1):
            p = (s.get("prompt") if isinstance(s, dict) else str(s)).strip()
            if not p:
                continue
            dur = float(s.get("seconds", 5)) if isinstance(s, dict) else 5.0
            dur = max(4.0, min(15.0, dur))
            _, aligned_sec = align_h3_seconds(dur)
            seg_specs.append({
                "index": i,
                "prompt": p,
                "seconds": aligned_sec,
                "extend": False,
                "anti_burn_strength": 0.0,
            })
        if not seg_specs:
            raise ValueError("请至少填写一个有效的镜头提示词")

    run_id = uuid.uuid4().hex[:10]
    run = {
        "id": run_id,
        "created": time.time(),
        "status": "running",
        "long_mode": long_mode,
        "total_segments": len(seg_specs),
        "completed_segments": 0,
        "current_segment": 0,
        "segment_files": [],
        "final_video": None,
        "error": None,
    }
    with LONG_VIDEO_LOCK:
        runs = load_json(LONG_VIDEOS_PATH, [])
        runs.insert(0, run)
        save_json(LONG_VIDEOS_PATH, runs[:20])
    threading.Thread(target=_long_video_worker, args=(cfg, run_id, req, seg_specs), daemon=True).start()
    return {"ok": True, "run": run, "segments": seg_specs}


def cancel_long_video(run_id, cfg=None):
    if not run_id:
        raise ValueError("缺少 run id")
    LONG_VIDEO_CANCEL.add(run_id)
    r = _lv_update(run_id, cancel_requested=True)
    if r is None:
        raise ValueError("找不到长视频任务")
    ajid = r.get("active_job_id")
    if cfg and ajid:
        try:
            cancel_job(cfg, ajid)
        except Exception:
            _comfy_interrupt_and_dequeue(cfg, [ajid])
            free_comfy_vram(cfg, "post-cancel-long-video")
    elif cfg:
        free_comfy_vram(cfg, "post-cancel-long-video")
    return {"ok": True, "run": r}


LONG_SHOT_SPLIT_SYSTEM = """你是专业的 MiniMax-H3 视频导演兼分镜师。请将用户的长视频创意合理拆分为 {n} 个连续短镜头（总时长约 {total} 秒，每段 4 到 15 秒）。
你不仅要拆分镜头，还必须为每一个分镜详细设计可直接用于 H3 生视频的具体画面细节：
1. 景别与运镜（如特写推镜、低角度跟拍、缓慢拉远等）；
2. 光影色调与环境氛围；
3. 主体外观、服装动作与前后镜头的连贯衔接；
4. 同步环境音效、动作拟音与（如有需要）简短台词。

只输出一个合法 JSON 数组，不要任何解释或 Markdown 代码块：
[{{"seconds": 5, "prompt": "【景别与运镜】...【画面与动作细节】...【光影与音效】..."}}]"""


def split_long_video_shots(cfg, body):
    text = (body.get("prompt") or "").strip()
    if not text:
        raise ValueError("请先输入需要拆分的长视频描述")
    total = max(16, min(60, int(body.get("total_seconds") or 20)))
    n = max(2, min(8, -(-total // 10)))
    use_local_gemma = bool(body.get("use_local_gemma", False))
    director_used = "local_gemma4_12b_pe" if use_local_gemma else "api"

    if MOCK_MODE:
        if use_local_gemma:
            st = get_rewriter_status(cfg).get("gemma4_12b_pe_abliterated") or {}
            if not st.get("available"):
                raise ValueError("本地 Gemma4 12B H3-PE 去审查版未在启动时下载，无法作为分镜指导模型")
        dur = round(max(4.0, min(15.0, total / n)), 1)
        shots = [
            {
                "prompt": f"【第{i}镜·中景跟拍】{text}；镜头稳定推进，光影层次分明，角色动作连贯自然，伴随细腻环境音与拟音。",
                "seconds": dur,
            }
            for i in range(1, n + 1)
        ]
        return {"shots": shots, "director": director_used}

    sys_p = LONG_SHOT_SPLIT_SYSTEM.format(n=n, total=total)
    if use_local_gemma:
        sys_p = f"{sys_p}\n\n{GEMMA4_ANIME_SPECIALIZATION}"
    user_parts = [("text", f"长视频总创意（总时长 {total} 秒，拆分为 {n} 个详细分镜）：\n{text}")]
    if use_local_gemma:
        raw = agent_chat_local_comfy(cfg, "local_gemma4_12b_pe", sys_p, user_parts)
    else:
        raw = agent_chat(cfg, sys_p, user_parts)
    cleaned = re.sub(r"<think>.*?</think>", "", raw or "", flags=re.S).strip()
    m = re.search(r"\[.*\]", cleaned, flags=re.S)
    if not m:
        raise RuntimeError("模型未能拆分出合法的分镜列表")
    arr_str = m.group(0)
    try:
        arr = json.loads(arr_str)
    except ValueError:
        arr = json.loads(re.sub(r",\s*([}\]])", r"\1", arr_str))
    shots = []
    for item in arr:
        if isinstance(item, dict) and str(item.get("prompt", "")).strip():
            shots.append({"prompt": str(item["prompt"]).strip(), "seconds": max(4, min(15, float(item.get("seconds", 5))))})
    if not shots:
        raise RuntimeError("模型未返回有效分镜内容")
    return {"shots": shots, "director": director_used}


def finish_extend(cfg, job):
    """Join the conformed source and the new clip into one longer video."""
    src = asset(job["extend"]["source_id"])
    OUTPUTS.mkdir(exist_ok=True)
    part = OUTPUTS / f"{job['id']}_part.mp4"
    comfy_download(cfg, job["video"], part)
    full_src = OUTPUTS / f"{job['id']}_src.mp4"
    conform(LIBRARY / src["file"], full_src, job["width"], job["height"], src.get("has_audio"))
    name = f"{job['id']}_full.mp4"
    join_clips(full_src, part, OUTPUTS / name)
    for p in (part, full_src):
        p.unlink(missing_ok=True)
    (Path(cfg["comfy_input_dir"]) / job["extend"]["tail"]).unlink(missing_ok=True)
    return name


def refresh_jobs(cfg):
    # the browser poll and the 🤖 Agent worker both refresh; serialized so a finished extension
    # is never handed to two join workers
    with REFRESH_LOCK:
        return _refresh_jobs(cfg)


def _refresh_jobs(cfg):
    with lock:
        jobs = load_json(JOBS_PATH, [])
    pending = [j for j in jobs if j["status"] in ("queued", "running", "joining")]
    if pending:
        try:
            q = comfy(cfg, "/queue")
        except OSError:
            return jobs
        running = {item[1] for item in q.get("queue_running", [])}
        for job in pending:
            if job["status"] in ("joining", "cancelled"):
                continue
            entry = history_entry(cfg, job["id"])
            if entry and job.get("mode") == "image":
                learn_image(MONITOR.snapshot(job["id"]))
                if entry["status"].get("status_str") == "error":
                    job.update(status="error", error=execution_error(entry))
                    continue
                img_out = saved_image(entry)
                if not img_out:
                    job.update(status="error", error="生图完成但未找到输出图片")
                    continue
                miswired = check_image_wiring(entry, [{"comfy_name": n} for n in job.get("refs", [])]) if job.get("refs") else None
                job.update(image=img_out, finished=time.time(), status="done")
                if miswired:
                    job.update(status="error", error=miswired)
                if job.get("engine") == "anima" and is_t4_compat(cfg):
                    try:
                        comfy(cfg, "/free", {"unload_models": False, "free_memory": True}, timeout=15)
                    except Exception:
                        pass
                continue
            if entry:
                st = MONITOR.snapshot(job["id"])
                if st:
                    learn(job, st)
                if entry["status"].get("status_str") == "error":
                    job.update(status="error", error=execution_error(entry))
                    continue
                job.update(video=saved_video(entry), finished=time.time())
                if job.get("extend") and job["video"]:
                    job["status"] = "joining"
                    threading.Thread(target=join_worker, args=(cfg, dict(job)), daemon=True).start()
                else:
                    job["status"] = "done"
            elif job["id"] in running:
                job["status"] = "running"
        with lock:
            stored = {j["id"]: j for j in load_json(JOBS_PATH, [])}
            stored.update({j["id"]: j for j in pending})
            jobs = sorted(stored.values(), key=lambda j: -j["created"])
            save_json(JOBS_PATH, jobs)
    stats = load_json(STATS_PATH, DEFAULT_STATS)
    for job in jobs:
        if job["status"] in ("queued", "running"):
            est = image_estimate if job.get("mode") == "image" else estimate
            stage, percent, eta = est(job, MONITOR.snapshot(job["id"]), stats)
            job["progress"] = {"stage": stage, "percent": percent, "eta": round(eta) if eta is not None else None,
                               "live": MONITOR.connected}
        elif job["status"] == "joining":
            job["progress"] = {"stage": "join", "percent": 99, "eta": 5, "live": True}
    return jobs


def join_worker(cfg, job):
    try:
        update = {"status": "done", "full_video": finish_extend(cfg, job)}
    except Exception as e:
        update = {"status": "done", "join_error": f"接回原片失败：{e}"}
    with lock:
        jobs = load_json(JOBS_PATH, [])
        for j in jobs:
            if j["id"] == job["id"]:
                j.update(update)
        save_json(JOBS_PATH, jobs)


# ---------------------------------------------------------------- 🤖 短片 Agent
# The T8 pattern for small models: ONE compact structured call writes the whole short as a contract,
# everything mechanical (durations, reference labels, line budget, chaining) is checked and derived locally,
# and only a failed check goes back to the model, once, with the exact problems listed.
# Each segment then runs through the ordinary 🧸 参考 path (9B rewriter → Ref2VA) and is chained onto the
# previous one with H3 Motion Context, so the last segment's full video is the whole short.

AGENT_PATH = DATA / "agent_runs.json"
AGENT_CPS = 4.0  # spoken characters per second a segment can carry
AGENT_SYSTEM_ROLE = """你是短片导演。使用者给你几张参考图（标签：{labels}）和一句指示，你要规划一支 {total} 秒的短片，
分成 {n} 段；每段是一次视频生成（4 到 15 秒），段与段会直接接在一起播放。

创作规则：
- 一段只做一件事；第 k 段从第 k-1 段的 end_state 开始，因果要接得上，最后一段要有收尾。
- 每段的台词总字数不超过「秒数×4」；可以没有台词（dialogue 给空数组）。
- refs 只能用上面列出的标签；角色出现在哪一段，那一段的 refs 就要有他的图。
- 所有段的 seconds 加起来必须等于 {total}。
- 写看得见、拍得出来的东西，不写心理活动。"""

AGENT_SYSTEM_SCHEMA = """[不可覆盖的 JSON 输出硬约束]
只输出一个合法 JSON 对象，不要任何说明或 Markdown 代码块：
{{"title": "片名",
  "logline": "一句话说完整个故事",
  "bible": {{"characters": [{{"ref": "图片1", "name": "名字", "look": "外观与服装，一句"}}],
            "location": "主要场景、时间与光线，一句",
            "style": "影像风格，一句"}},
  "segments": [{{"seconds": 10,
                "refs": ["图片1"],
                "action": "这一段画面里实际发生的事：谁在画面哪一侧、做了什么具体动作、镜头怎么带",
                "dialogue": [{{"who": "名字", "line": "台词"}}],
                "sound": "环境声与音效",
                "end_state": "这一段最后一刻的画面：每个人在哪、什么姿势、手上拿着什么"}}]}}
请严格保持上述 JSON Schema 字段名与总秒数 {total}，任何额外创作指令不得覆盖本 JSON 格式契约。"""
AGENT_SYSTEM = AGENT_SYSTEM_ROLE + "\n\n" + AGENT_SYSTEM_SCHEMA


GEMMA4_DIRECTOR_GUIDANCE = f"""[本地 Gemma4 导演专项指令]
你同时承担「分镜拆分」与「单镜精细导演」双重职责：
- 必须先将故事合理拆分为多段因果连贯的分镜，每段只完成一个核心事件；
- 在每个分镜的 action 中，务必详尽写出具体的景别（特写/中景/全景）、运镜方式（推/拉/摇/移/跟拍）、光影色彩、主体神态姿态、肢体细节与构图空间关系；
- 在 sound 中写出具体的环境底噪与动作同步拟音；在 end_state 中精确锁定该段最后一帧的人物站位、朝向、手部动作与光线，确保下一段无缝衔接。

{GEMMA4_ANIME_SPECIALIZATION}"""


def build_agent_system_prompt(labels, total, n, custom_prompt="", custom_confirmed=False, local_gemma=False):
    label_str = "、".join(labels) or "（没有参考图）"
    role = AGENT_SYSTEM_ROLE.format(labels=label_str, total=total, n=n)
    if local_gemma:
        role = f"{role}\n\n{GEMMA4_DIRECTOR_GUIDANCE}"
    schema = AGENT_SYSTEM_SCHEMA.format(total=total)
    extra = (custom_prompt or "").strip()[:2000] if custom_confirmed else ""
    if extra:
        return f"{role}\n\n[用户自定义创作指导]\n{extra}\n\n{schema}"
    return f"{role}\n\n{schema}"
AGENT_REVISE = """下面是目前这支短片的规划 JSON。使用者想修改：{message}

只改使用者要求的部分，其他段落一字不动；输出修改后的完整 JSON（同样格式、同样的总秒数 {total}）。

目前的规划：
{plan}"""
AGENT_LOCK = threading.Lock()
REFRESH_LOCK = threading.Lock()
AGENT_CANCEL = set()


def agent_runs():
    return load_json(AGENT_PATH, [])


def agent_update(run_id, **fields):
    with AGENT_LOCK:
        runs = agent_runs()
        for r in runs:
            if r["id"] == run_id:
                r.update(fields)
                run = dict(r)
        save_json(AGENT_PATH, runs)
    return run


def agent_log(run_id, text):
    with AGENT_LOCK:
        runs = agent_runs()
        for r in runs:
            if r["id"] == run_id:
                r.setdefault("log", []).append([round(time.time()), text])
        save_json(AGENT_PATH, runs)


def _resolve_agent_openai(cfg):
    ag = cfg["agent"]
    if ag.get("use_rewriter_openai"):
        oa = cfg["rewriter"]["openai"]
        return {"base_url": oa.get("base_url", ""), "api_key": oa.get("api_key", ""), "model": oa.get("model", "")}
    return {"base_url": ag.get("base_url", ""), "api_key": ag.get("api_key", ""), "model": ag.get("model", "")}


def agent_chat_local_comfy(cfg, model_key, system, parts):
    """Use a local ComfyUI text model (Qwen3.5 9B or Gemma4 12B H3-PE) as the Short-Video Agent director."""
    rw_key = "gemma4_12b_pe_abliterated" if model_key == "local_gemma4_12b_pe" else "qwen3_5_9b"
    st = get_rewriter_status(cfg).get(rw_key) or {}
    if not st.get("available"):
        raise ValueError(f"本地导演模型 {st.get('label', rw_key)} 未在启动时下载，无法调用")
    ensure_model_vram(cfg, f"director:{rw_key}")
    try:
        if MOCK_MODE:
            return json.dumps({
                "title": f"Local {rw_key} Mock 短片",
                "logline": "本地 ComfyUI 模型生成的两段式分镜规划",
                "bible": {"characters": [{"ref": "图片1", "name": "主角", "look": "动漫风格少女"}],
                          "location": "柔和夕阳下的街道", "style": "动画电影质感"},
                "segments": [
                    {"seconds": 10, "refs": ["图片1"], "action": "主角站在街角望向远方，微风吹动头发，镜头缓缓推进。",
                     "dialogue": [], "sound": "微风与远处城市环境音", "end_state": "主角转身看向镜头微笑"},
                    {"seconds": 10, "refs": ["图片1"], "action": "主角向前迈步走进夕阳的光晕中，镜头跟随拉远。",
                     "dialogue": [], "sound": "轻快脚步声", "end_state": "主角背影渐渐融入金色夕阳"},
                ],
            }, ensure_ascii=False)
        job_id = uuid.uuid4().hex[:8]
        if rw_key == "gemma4_12b_pe_abliterated":
            return rewrite_local_gemma4(cfg, system, parts, "Ref2VA", job_id)
        return rewrite_local(cfg, system, parts, job_id)
    finally:
        free_comfy_vram(cfg, f"post-director-{rw_key}")


def agent_chat(cfg, system, parts):
    """The planner: OpenAI-compatible (DeepSeek / Ollama), Gemini, or local ComfyUI models."""
    ag = cfg["agent"]
    backend = ag.get("director_backend") or ag.get("provider") or "openai"
    if backend in ("local_qwen3_5_9b", "local_gemma4_12b_pe"):
        return agent_chat_local_comfy(cfg, backend, system, parts)
    knobs = {"temperature": float(ag["temperature"]), "top_p": 0.9, "max_length": 4096}
    if backend == "gemini":
        key_file = Path(ag.get("gemini_key_file") or "")
        key = key_file.read_text(encoding="utf-8").strip() if key_file.is_file() else cfg["rewriter"]["gemini"].get("api_key", "")
        return rewrite_gemini({"api_key": key, "model": ag.get("gemini_model")}, knobs, system, parts, max_tokens=8192)
    oa = _resolve_agent_openai(cfg)
    if MOCK_MODE and not oa.get("api_key") and "127.0.0.1" not in (oa.get("base_url") or "") and "localhost" not in (oa.get("base_url") or ""):
        return json.dumps({
            "title": "Mock 短片测试",
            "logline": "用于本地 Mock 验证的两段式短片计画",
            "bible": {"characters": [{"ref": "图片1", "name": "主角", "look": "动漫风格少女"}],
                      "location": "柔和夕陽下的街道", "style": "动画电影质感"},
            "segments": [
                {"seconds": 10, "refs": ["图片1"], "action": "主角站在街角望向远方，微风吹动头发，镜头缓缓推进。",
                 "dialogue": [{"who": "主角", "line": "今天的天气真好啊"}], "sound": "微风与远处城市环境音",
                 "end_state": "主角转身看向镜头微笑"},
                {"seconds": 10, "refs": ["图片1"], "action": "主角向前邁步走进夕陽的光暈中，镜头跟随拉远。",
                 "dialogue": [], "sound": "轻快脚步声", "end_state": "主角背影漸漸融入金色夕陽"},
            ],
        }, ensure_ascii=False)
    return rewrite_openai(oa, knobs, system, parts, max_tokens=4096)


def test_agent(cfg, body):
    ag_in = body.get("conf") or {}
    merged_cfg = copy.deepcopy(cfg)
    merged_cfg["agent"].update({k: v for k, v in ag_in.items() if v not in ("", None) or isinstance(v, bool)})
    oa = _resolve_agent_openai(merged_cfg)
    knobs = {"temperature": 0.2, "top_p": 0.9, "max_length": 512}
    t0 = time.time()
    reply = rewrite_openai(oa, knobs, "", [("text", "Reply with the single word OK.")], max_tokens=128)
    models = []
    try:
        base = openai_url(oa.get("base_url")).rsplit("/chat/completions", 1)[0]
        headers = {"Authorization": "Bearer " + oa["api_key"]} if oa.get("api_key") else {}
        models = [m["id"] for m in http_json(base + "/models", headers=headers, timeout=20).get("data", [])]
    except Exception:
        pass
    return {"ok": True, "reply": reply[:80], "ms": int((time.time() - t0) * 1000), "models": models}


def parse_contract(text):
    text = re.sub(r"<think>.*?</think>", "", text or "", flags=re.S).strip()
    text = re.sub(r"^```\w*\n|\n```$", "", text)
    m = re.search(r"\{.*\}", text, flags=re.S)
    if not m:
        return None
    try:
        return json.loads(m.group(0))
    except ValueError:
        try:  # the most common small-model slip: a trailing comma before } or ]
            return json.loads(re.sub(r",\s*([}\]])", r"\1", m.group(0)))
        except ValueError:
            return None


def spoken(seg):
    return "".join(str(d.get("line", "")) for d in seg.get("dialogue") or [] if isinstance(d, dict))


def check_contract(plan, labels, total):
    """Local contract checks. Mechanical slips (durations) are fixed here; content problems are returned
    as a list for one correction round, the way T8's quality layer sends a prompt back."""
    errors, fixes = [], []
    segs = plan.get("segments") if isinstance(plan, dict) else None
    if not isinstance(segs, list) or not segs:
        return plan, ["没有 segments 陣列"], fixes
    for k, seg in enumerate(segs, 1):
        if not isinstance(seg, dict):
            errors.append(f"第 {k} 段不是物件")
            continue
        try:
            sec = float(seg.get("seconds", 0))
        except (TypeError, ValueError):
            sec = 0
        if not 4 <= sec <= 15:
            fixes.append(f"第 {k} 段 {sec:g} 秒 → 夹到 4–15")
            sec = min(15.0, max(4.0, sec or 8.0))
        seg["seconds"] = sec
        bad = [r for r in seg.get("refs") or [] if r not in labels]
        if bad:
            errors.append(f"第 {k} 段的 refs 用了不存在的标签 {bad}（只能用 {labels}）")
        seg["refs"] = [r for r in seg.get("refs") or [] if r in labels]
        if len(str(seg.get("action", ""))) < 15:
            errors.append(f"第 {k} 段的 action 太短，要写出看得见的具体动作与镜头")
        if not str(seg.get("end_state", "")).strip():
            errors.append(f"第 {k} 段缺 end_state（下一段要从这里接）")
        n_chars = len(re.sub(r"[\s，。！？、,.!?…「」\"']", "", spoken(seg)))
        if n_chars > sec * AGENT_CPS * 1.25:
            errors.append(f"第 {k} 段台词 {n_chars} 字，{sec:g} 秒最多约 {int(sec * AGENT_CPS)} 字：删短或拆段")
    secs = [s["seconds"] for s in segs if isinstance(s, dict)]
    if secs and abs(sum(secs) - total) > 0.5:  # rescale, then let the last segment absorb rounding
        scale = total / sum(secs)
        for s in segs[:-1]:
            s["seconds"] = float(min(15, max(4, round(s["seconds"] * scale))))
        segs[-1]["seconds"] = float(min(15, max(4, total - sum(s["seconds"] for s in segs[:-1]))))
        fixes.append(f"总秒数 {sum(secs):g} → 依比例调成 {sum(s['seconds'] for s in segs):g}")
    return plan, errors, fixes


def agent_plan(cfg, run, revise=None):
    """One planning call (+ at most one correction call). Returns the checked plan."""
    labels = [f"图片{i}" for i in range(1, len(run["images"]) + 1)]
    total = int(run["total"])
    n = max(1, -(-total // 15))  # ceil(total / 15): fewest segments that fit, each ≤ 15 s
    ag = cfg["agent"]
    is_gemma_dir = (ag.get("director_backend") or ag.get("provider")) == "local_gemma4_12b_pe"
    system = build_agent_system_prompt(
        labels, total, n,
        custom_prompt=run.get("custom_system_prompt", ""),
        custom_confirmed=bool(run.get("custom_system_confirmed", False)),
        local_gemma=is_gemma_dir,
    )
    parts = []
    ag = cfg["agent"]
    oa = _resolve_agent_openai(cfg)
    base_url_l = (oa.get("base_url") or "").lower()
    send_images = bool(ag.get("supports_vision")) and ("deepseek" not in base_url_l) and (Image is not None)
    for label, aid in zip(labels, run["images"]):
        info = asset(aid)
        if send_images:
            with Image.open(media_path(info)) as im:
                im = ImageOps.exif_transpose(im).convert("RGB")
                im.thumbnail((512, 512))
                parts += [("text", f"{label}："), ("image", im)]
        else:
            parts.append(("text", f"{label}（参考图文件名：{info['name']}）"))
    if revise:
        parts.append(("text", AGENT_REVISE.format(message=revise, total=total,
                                                  plan=json.dumps(run["plan"], ensure_ascii=False, indent=1))))
    else:
        parts.append(("text", f"指示：{run['instruction']}"))
    t0 = time.time()
    raw = agent_chat(cfg, system, parts)
    if not str(raw or "").strip():
        raise ContentBlockedError("上游 API 返回空响应（可能触发安全拦截），已立即中止规划")
    plan = parse_contract(raw)
    errors = ["输出不是合法的 JSON"] if plan is None else check_contract(plan, labels, total)[1]
    rounds = 1
    if errors:  # one correction round with the exact problems, like T8's correction_messages
        agent_log(run["id"], "契约检查没过，送回修正：" + "；".join(errors))
        fix = parts + [("text", "你上一版的输出：\n" + raw[:6000] + "\n\n有这些问题，只修正它们，输出完整 JSON：\n- "
                        + "\n- ".join(errors))]
        raw2 = agent_chat(cfg, system, fix)
        plan2 = parse_contract(raw2)
        rounds = 2
        if plan2 is not None:
            plan, raw = plan2, raw2
    if plan is None:
        raise RuntimeError("规划模型没有给出合法的 JSON：" + raw[:300])
    plan, errors, fixes = check_contract(plan, labels, total)
    return plan, {"seconds": round(time.time() - t0, 1), "rounds": rounds, "errors": errors, "fixes": fixes}


def segment_prompt(plan, k):
    """A 🧸 参考 prompt for segment k: bible facts the segment needs, then what happens, all in plain Chinese
    with @图片N tags. The 9B rewriter turns it into the official Ref2VA prompt."""
    seg, bible = plan["segments"][k], plan.get("bible") or {}
    refs = seg.get("refs") or []
    lines = [x for x in (bible.get("style"), bible.get("location")) if x]
    used = set()
    for c in bible.get("characters") or []:
        if isinstance(c, dict) and c.get("ref") in refs:
            lines.append(f"{c.get('name', '')}（@{c['ref']}）：{c.get('look', '')}")
            used.add(c["ref"])
    for r in refs:
        if r not in used:
            lines.append(f"参考 @{r}")
    if k > 0:
        lines.append("緊接上一段的最后一刻：" + str(plan["segments"][k - 1].get("end_state", "")))
    lines.append(str(seg.get("action", "")))
    for d in seg.get("dialogue") or []:
        if isinstance(d, dict) and d.get("line"):
            lines.append(f"{d.get('who', '')}说：「{d['line']}」")
    if seg.get("sound"):
        lines.append("声音：" + str(seg["sound"]))
    lines.append("这一段结束在：" + str(seg.get("end_state", "")))
    return "\n".join(lines)


def wait_job(cfg, job_id, run_id):
    while True:
        if run_id in AGENT_CANCEL:
            raise InterruptedError("已手动中断")
        job = next((j for j in refresh_jobs(cfg) if j["id"] == job_id), None)
        if job is None:
            raise RuntimeError("工作不见了（被移除了？）")
        if job["status"] == "cancelled":
            raise InterruptedError("已手动中断")
        if job["status"] == "error":
            raise RuntimeError(job.get("error") or "生成失败")
        if job["status"] == "done":
            return job
        time.sleep(4)


def agent_worker(cfg, run_id, start=0, revise=None, execute=False):
    try:
        run = next(r for r in agent_runs() if r["id"] == run_id)
        cfg = copy.deepcopy(cfg)
        director = run.get("director_backend") or run.get("planner") or cfg["agent"].get("director_backend") or cfg["agent"]["provider"]
        cfg["agent"]["director_backend"] = director
        cfg["agent"]["provider"] = director
        if not execute or revise is not None or not run.get("plan"):
            agent_update(run_id, status="planning")
            plan, meta = agent_plan(cfg, run, revise)
            if revise is not None:  # first segment whose contract changed; everything after it re-chains
                old = run.get("plan") or {}
                same_bible = old.get("bible") == plan.get("bible")
                start = 0
                if same_bible:
                    olds = old.get("segments") or []
                    while start < min(len(olds), len(plan["segments"])) and olds[start] == plan["segments"][start]:
                        start += 1
                agent_log(run_id, f"修改：{revise} → 从第 {start + 1} 段开始重做")
            segs = (run.get("segments") or [])[:start] + [{"status": "waiting"} for _ in plan["segments"][start:]]
            run = agent_update(
                run_id, plan=plan, plan_meta=meta, segments=segs,
                status="generating" if execute else "awaiting_confirm",
                confirm_start=start, final=None, error=None,
            )
            agent_log(run_id, f"规划完成（{meta['seconds']} 秒，{meta['rounds']} 轮）" +
                      (f"；仍有提醒：{'；'.join(meta['errors'])}" if meta["errors"] else "") +
                      ("" if execute else " — 请确认分镜后开始生成"))
            if not execute:
                return
        plan = run["plan"]
        prev_asset = run["segments"][start - 1].get("asset") if start > 0 else None
        for k in range(start, len(plan["segments"])):
            if run_id in AGENT_CANCEL:
                agent_update(run_id, status="cancelled", error="已手动中断")
                agent_log(run_id, "已手动中断 ⏹")
                return
            seg = plan["segments"][k]
            tray = [{"id": aid, "use_audio": True, "extend": False} for aid in run["images"]]
            if prev_asset and run.get("chain", True):
                tray.append({"id": prev_asset, "use_audio": True, "extend": True})
            req = {"mode": "ref", "prompt": segment_prompt(plan, k), "tray": tray, "seconds": seg["seconds"],
                   "aspect": run["aspect"], "resolution": run["resolution"], "intensity": run.get("intensity", "off"),
                   "anime_style": bool(run.get("anime_style", False)),
                   "anime_strength": run.get("anime_strength", 1.0),
                   "skill": run.get("skill", ""), "fast": True, "seed": None}
            segs = agent_runs_get(run_id)["segments"]
            segs[k] = {"status": "rewriting", "prompt": req["prompt"]}
            agent_update(run_id, segments=segs)
            if run_id in AGENT_CANCEL:
                agent_update(run_id, status="cancelled", error="已手动中断")
                agent_log(run_id, "已手动中断 ⏹")
                return
            seg_rw = run.get("segment_rewriter") or cfg["agent"].get("segment_rewriter") or "qwen3_5_9b"
            if seg_rw == "none":
                req["final_prompt"] = req["prompt"]
            else:
                req["rewriter_key"] = seg_rw
                req["final_prompt"] = rewrite(cfg, req)["prompt"]
            job = generate(cfg, req, internal=True)
            segs[k].update(status="generating", job=job["id"])
            agent_update(run_id, segments=segs)
            job = wait_job(cfg, job["id"], run_id)
            item = add_output_to_library(cfg, job["id"], run.get("folder"))
            prev_asset = item["id"]
            segs[k].update(status="done", asset=item["id"], video=job.get("full_video") or None)
            agent_update(run_id, segments=segs)
        last = agent_runs_get(run_id)["segments"][-1]
        final_job = next((j for j in load_json(JOBS_PATH, []) if j["id"] == last.get("job")), {})
        agent_update(run_id, status="done", final={"full_video": final_job.get("full_video"), "video": final_job.get("video")})
        agent_log(run_id, "完成 🎬")
    except InterruptedError:
        agent_update(run_id, status="cancelled", error="已手动中断")
        agent_log(run_id, "已手动中断 ⏹")
    except Exception as e:
        agent_update(run_id, status="error", error=f"{type(e).__name__}: {e}")
    finally:
        AGENT_CANCEL.discard(run_id)


def agent_runs_get(run_id):
    return next(r for r in agent_runs() if r["id"] == run_id)


def agent_start(cfg, b):
    images = [i for i in b.get("images", []) if asset(i)["kind"] == "image"]
    if not b.get("instruction", "").strip():
        raise ValueError("请写一句你想要的短片")
    total = int(b.get("total", 30))
    if not 8 <= total <= int(cfg["agent"]["max_seconds"]):
        raise ValueError(f"短片长度要在 8 到 {cfg['agent']['max_seconds']} 秒之间")
    run_id = uuid.uuid4().hex[:10]
    folder = folder_action({"action": "create", "name": "🤖 " + b["instruction"][:12]})[-1]["id"]
    custom_confirmed = bool(b.get("custom_system_confirmed", False))
    custom_prompt = str(b.get("custom_system_prompt") or "").strip()[:2000] if custom_confirmed else ""
    director = b.get("director_backend") or b.get("planner") or cfg["agent"].get("director_backend") or cfg["agent"]["provider"]
    if director not in ("openai", "gemini", "local_qwen3_5_9b", "local_gemma4_12b_pe"):
        director = cfg["agent"]["provider"]
    seg_rw = b.get("segment_rewriter") or cfg["agent"].get("segment_rewriter") or "qwen3_5_9b"
    if seg_rw not in ("qwen3_5_9b", "gemma4_12b_pe_abliterated", "openai_api", "none"):
        seg_rw = "qwen3_5_9b"
    run = {"id": run_id, "created": time.time(), "status": "queued", "instruction": b["instruction"], "images": images,
           "total": total, "aspect": b.get("aspect", "9:16") if b.get("aspect") != "auto" else "9:16",
           "resolution": b.get("resolution", "720P"), "intensity": b.get("intensity", "off"),
           "anime_style": bool(b.get("anime_style", False)),
           "anime_strength": float(b.get("anime_strength") if b.get("anime_strength") not in (None, "") else 1.0),
           "custom_system_confirmed": custom_confirmed,
           "custom_system_prompt": custom_prompt,
           "skill": b.get("skill", ""),
           "chain": bool(b.get("chain", True)), "folder": folder,
           "planner": director,
           "director_backend": director,
           "segment_rewriter": seg_rw,
           "log": []}
    with AGENT_LOCK:
        runs = agent_runs()
        runs.insert(0, run)
        save_json(AGENT_PATH, runs)
    threading.Thread(target=agent_worker, args=(cfg, run_id), daemon=True).start()
    return run


def agent_confirm(cfg, b):
    run = agent_runs_get(b["id"])
    if run["status"] not in ("awaiting_confirm", "cancelled", "error"):
        raise ValueError("当前短片不在待确认状态")
    if not run.get("plan"):
        raise ValueError("还没有规划可以确认")
    AGENT_CANCEL.discard(run["id"])
    start = int(run.get("confirm_start") or 0)
    if b.get("plan"):
        agent_update(run["id"], plan=b["plan"])
    agent_log(run["id"], "已确认规划，开始逐段生成 🎬")
    threading.Thread(target=agent_worker, args=(cfg, run["id"], start), kwargs={"execute": True}, daemon=True).start()
    return agent_update(run["id"], status="generating", error=None)


def agent_stop(cfg, run_id):
    AGENT_CANCEL.add(run_id)
    run = agent_runs_get(run_id)
    for seg in run.get("segments") or []:
        if seg.get("status") == "generating" and seg.get("job"):
            try:
                cancel_job(cfg, seg["job"])
            except Exception:
                _comfy_interrupt_and_dequeue(cfg, [seg["job"]])
    free_comfy_vram(cfg, "post-agent-stop")
    if run["status"] in ("awaiting_confirm", "queued", "planning"):
        return agent_update(run_id, status="cancelled", error="已手动中断")
    return run


def agent_revise(cfg, b):
    run = agent_runs_get(b["id"])
    if run["status"] in ("planning", "generating"):
        raise ValueError("这支短片还在做，等它好了再改（或先停止）")
    if not run.get("plan"):
        raise ValueError("还没有规划可以改")
    threading.Thread(target=agent_worker, args=(cfg, run["id"]), kwargs={"revise": b["message"], "execute": False}, daemon=True).start()
    return agent_update(run["id"], status="planning")


# ---------------------------------------------------------------- HTTP

class Handler(BaseHTTPRequestHandler):
    def log_message(self, fmt, *args):
        pass

    def send_json(self, data, code=200):
        body = json.dumps(data, ensure_ascii=False).encode("utf-8")
        self.send_response(code)
        self.send_header("Content-Type", "application/json; charset=utf-8")
        self.send_header("Content-Length", str(len(body)))
        self.end_headers()
        self.wfile.write(body)

    def send_file(self, path, download=False):
        if not path.is_file():
            return self.send_error(404)
        data = path.read_bytes()
        self.send_response(200)
        self.send_header("Content-Type", mimetypes.guess_type(path.name)[0] or "application/octet-stream")
        self.send_header("Content-Length", str(len(data)))
        self.send_header("Cache-Control", "no-cache")
        if download:
            ascii_name = path.name.encode("ascii", "ignore").decode("ascii") or "download"
            utf8_name = urllib.parse.quote(path.name)
            self.send_header("Content-Disposition", f'attachment; filename="{ascii_name}"; filename*=UTF-8\'\'{utf8_name}')
        self.end_headers()
        self.wfile.write(data)

    def body_json(self):
        return json.loads(self.rfile.read(int(self.headers.get("Content-Length", 0))) or b"{}")

    def do_GET(self):
        url = urllib.parse.urlparse(self.path)
        qs = dict(urllib.parse.parse_qsl(url.query))
        dl = qs.get("download", "").lower() in ("1", "true", "yes")
        cfg = load_config()
        try:
            if url.path == "/":
                return self.send_file(STATIC / "index.html")
            if url.path.startswith("/static/"):
                return self.send_file(safe_child(STATIC, url.path[len("/static/"):]))
            if url.path.startswith("/library/"):
                return self.send_file(safe_child(LIBRARY, url.path[len("/library/"):]), download=dl)
            if url.path.startswith("/outputs/"):
                return self.send_file(safe_child(OUTPUTS, url.path[len("/outputs/"):]), download=dl)
            if url.path == "/api/folders":
                return self.send_json(load_json(FOLDERS_PATH, []))
            if url.path == "/api/library":
                return self.send_json(library_index())
            if url.path == "/api/jobs":
                if MOCK_MODE:
                    return self.send_json(load_json(JOBS_PATH, []))
                return self.send_json(refresh_jobs(cfg))
            if url.path == "/api/vram":
                return self.send_json(get_vram_stats(cfg))
            if url.path == "/api/loras":
                return self.send_json(list_loras(cfg))
            if url.path == "/api/anima/batch":
                return self.send_json(load_json(ANIMA_BATCH_PATH, [])[:10])
            if url.path == "/api/agent/runs":
                return self.send_json(agent_runs())
            if url.path == "/api/long_video/runs":
                return self.send_json(load_json(LONG_VIDEOS_PATH, [])[:10])
            if url.path == "/api/config":
                wf = json.loads(TEMPLATE_PATH.read_text(encoding="utf-8"))
                loras = [{"id": k, "name": v["inputs"]["lora_name"], "strength": v["inputs"]["strength_model"]}
                         for k, v in wf.items() if v["class_type"] == "LoraLoaderModelOnly"]
                stats = load_json(STATS_PATH, DEFAULT_STATS)
                tier = "t4" if is_t4_compat(cfg) else cfg.get("gpu_tier", "l4")
                return self.send_json({"config": public_config(cfg), "skills": load_skills(cfg), "aspects": list(ASPECTS), "image_sizes": list(IMAGE_SIZES),
                                       "lora_nodes": loras, "rewrite_seconds": stats["rewrite"], "mock": MOCK_MODE, "t4_compat": is_t4_compat(cfg),
                                       "gpu_tier": tier,
                                       "precision": _tier_precision_label(cfg, tier),
                                       "rewriter_status": get_rewriter_status(cfg),
                                       "queue_count": active_job_count()})
            if url.path == "/api/models":
                if MOCK_MODE:
                    return self.send_json([])
                info = comfy(cfg, "/object_info/CLIPLoader")
                names = info["CLIPLoader"]["input"]["required"]["clip_name"][0]
                return self.send_json([n for n in names if "qwen3.5" in n.lower() or "rewriter" in n.lower()])
            if url.path == "/api/view":
                fwd_qs = {k: v for k, v in qs.items() if k != "download"}
                q = urllib.parse.urlencode(fwd_qs)
                with urllib.request.urlopen(cfg["comfy_url"].rstrip("/") + "/view?" + q) as r:
                    data = r.read()
                    ctype = r.headers.get("Content-Type", "video/mp4")
                self.send_response(200)
                self.send_header("Content-Type", ctype)
                self.send_header("Content-Length", str(len(data)))
                if dl:
                    fname = Path(qs.get("filename", "output")).name
                    ascii_name = fname.encode("ascii", "ignore").decode("ascii") or "download"
                    utf8_name = urllib.parse.quote(fname)
                    self.send_header("Content-Disposition", f'attachment; filename="{ascii_name}"; filename*=UTF-8\'\'{utf8_name}')
                self.end_headers()
                return self.wfile.write(data)
            self.send_error(404)
        except Exception as e:
            self.send_json({"error": str(e)}, 500)

    def do_POST(self):
        url = urllib.parse.urlparse(self.path)
        cfg = load_config()
        try:
            if url.path == "/api/upload":
                name = urllib.parse.unquote(self.headers.get("X-Filename", "upload"))
                body = self.rfile.read(int(self.headers.get("Content-Length", 0)))
                folder = urllib.parse.unquote(self.headers.get("X-Folder", "")) or None
                return self.send_json(add_asset(cfg, name, body, folder))
            if url.path == "/api/library/delete":
                delete_asset(cfg, self.body_json()["id"])
                return self.send_json({"ok": True})
            if url.path == "/api/library/from_job":
                b = self.body_json()
                return self.send_json(add_output_to_library(cfg, b["id"], b.get("folder")))
            if url.path == "/api/folders":
                return self.send_json(folder_action(self.body_json()))
            if url.path == "/api/library/move":
                b = self.body_json()
                return self.send_json(move_assets(b["ids"], b.get("folder")))
            if url.path == "/api/rewriter/test":
                return self.send_json(test_rewriter(cfg, self.body_json()))
            if url.path == "/api/rewrite":
                require_full_mode(cfg)
                b = self.body_json()
                if b.get("mode") == "image":
                    t0 = time.time()
                    tagged, refs = image_refs(b, b.get("prompt", ""))
                    return self.send_json({"prompt": rewrite_image_prompt(cfg, tagged, refs), "task": "Edit" if refs else "T2I",
                                           "seconds_used": round(time.time() - t0, 1)})
                return self.send_json(rewrite(cfg, b))
            if url.path == "/api/generate":
                require_full_mode(cfg)
                b = self.body_json()
                return self.send_json(generate_image(cfg, b) if b.get("mode") == "image" else generate(cfg, b))
            if url.path == "/api/anima":
                return self.send_json(generate_anima(cfg, self.body_json()))
            if url.path == "/api/anima/batch":
                return self.send_json(start_anima_batch(cfg, self.body_json()))
            if url.path == "/api/anima/batch/cancel":
                return self.send_json(cancel_anima_batch(self.body_json().get("id"), cfg))
            if url.path == "/api/anima/star":
                b = self.body_json()
                return self.send_json(star_anima_job(b["id"], b.get("starred", True)))
            if url.path == "/api/anima/zip":
                b = self.body_json()
                zbytes = build_anima_zip(cfg, b.get("job_ids") or [])
                self.send_response(200)
                self.send_header("Content-Type", "application/zip")
                self.send_header("Content-Length", str(len(zbytes)))
                self.send_header("Content-Disposition", 'attachment; filename="anima_batch.zip"')
                self.end_headers()
                return self.wfile.write(zbytes)
            if url.path == "/api/vram/clear":
                b = self.body_json()
                return self.send_json(clear_vram(cfg, force=bool(b.get("force", False))))
            if url.path == "/api/agent/test":
                return self.send_json(test_agent(cfg, self.body_json()))
            if url.path == "/api/agent/start":
                require_full_mode(cfg)
                return self.send_json(agent_start(cfg, self.body_json()))
            if url.path == "/api/agent/revise":
                require_full_mode(cfg)
                return self.send_json(agent_revise(cfg, self.body_json()))
            if url.path == "/api/agent/confirm":
                require_full_mode(cfg)
                return self.send_json(agent_confirm(cfg, self.body_json()))
            if url.path == "/api/agent/stop":
                return self.send_json(agent_stop(cfg, self.body_json()["id"]))
            if url.path == "/api/long_video/start":
                require_full_mode(cfg)
                return self.send_json(start_long_video(cfg, self.body_json()))
            if url.path == "/api/long_video/split":
                require_full_mode(cfg)
                return self.send_json(split_long_video_shots(cfg, self.body_json()))
            if url.path == "/api/long_video/cancel":
                require_full_mode(cfg)
                return self.send_json(cancel_long_video(self.body_json().get("id"), cfg))
            if url.path == "/api/jobs/cancel":
                return self.send_json(cancel_job(cfg, self.body_json().get("id")))
            if url.path == "/api/interrupt":
                return self.send_json(interrupt_all(cfg))
            if url.path == "/api/jobs/delete":
                job_id = self.body_json()["id"]
                with lock:
                    save_json(JOBS_PATH, [j for j in load_json(JOBS_PATH, []) if j["id"] != job_id])
                return self.send_json({"ok": True})
            if url.path == "/api/config":
                new = self.body_json()
                save_config(new)
                return self.send_json({"ok": True})
            self.send_error(404)
        except BusyError as e:
            self.send_json({"error": str(e)}, 429)
        except ForbiddenError as e:
            self.send_json({"error": str(e)}, 403)
        except subprocess.CalledProcessError as e:
            self.send_json({"error": "ffmpeg 失败：" + (e.stderr or b"").decode("utf-8", "replace")[-800:]}, 400)
        except (ValueError, RuntimeError, KeyError) as e:
            self.send_json({"error": str(e)}, 400)
        except Exception as e:
            self.send_json({"error": f"{type(e).__name__}: {e}"}, 500)


def safe_child(base, rel):
    path = (base / urllib.parse.unquote(rel)).resolve()
    if base.resolve() not in path.parents:
        raise ValueError("invalid path")
    return path


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description="H3 Toybox server")
    parser.add_argument("--mock", action="store_true", help="Run without ComfyUI/GPU using mock responses")
    parser.add_argument("--t4-compat", action="store_true", help="Run in Colab T4 compatibility mode (Anima-only, H3 disabled)")
    parser.add_argument("--port", type=int, default=PORT, help="HTTP port (default from H3TOYBOX_PORT or 8190)")
    cli_args = parser.parse_args()
    MOCK_MODE = bool(cli_args.mock)
    T4_COMPAT_MODE = T4_COMPAT_MODE or bool(cli_args.t4_compat)
    PORT = int(cli_args.port)

    LIBRARY.mkdir(parents=True, exist_ok=True)
    OUTPUTS.mkdir(parents=True, exist_ok=True)
    reconcile_stale_runs()
    if not MOCK_MODE:
        n = restore_inputs(load_config())
        if n:
            print(f"Restored {n} library files into ComfyUI's input folder")
        MONITOR.start()
    # Windows lets a second process bind the same port when SO_REUSEADDR is set; an old server
    # would then keep answering. Refuse instead, so a double start fails loudly.
    ThreadingHTTPServer.allow_reuse_address = os.name != "nt"
    httpd = ThreadingHTTPServer(("127.0.0.1", PORT), Handler)
    mode_tag = (" [MOCK MODE]" if MOCK_MODE else "") + (" [T4 COMPAT]" if T4_COMPAT_MODE else "")
    print(f"H3 Toybox running at http://127.0.0.1:{PORT}{mode_tag}  (data: {DATA})")
    httpd.serve_forever()
