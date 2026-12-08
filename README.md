# MiniMax H3 × ComfyUI on Google Colab（Toybox 定制版）

在 Google Colab 上运行 **MiniMax H3**（音画同步视频生成）与 **Anima**（二次元文生图）的全功能网页工作台，无需本地显卡，也无需手动操作 ComfyUI 节点界面。

| 笔记本 | 用途 | 一键打开 |
|---|---|---|
| **H3_Toybox** 🧸 *(主力推荐)* | 暗色调双层选项卡网页工作台：🎨 **Anima 生图**（Turbo 加速 / 批量抽卡画廊 / ZIP 打包 / Drive LoRA）；🎬 **H3 视频生成**（参考 / 首尾帧 / 纯文字 / `>15s` 长视频双模式 / 二次元画风特化 LoRA / P-H3 图片）；🤖 **短片 Agent**（DeepSeek / OpenAI 兼容 / Gemini）；🛡 **四档 GPU 自适应与显存保护** | [![Open In Colab](https://colab.research.google.com/assets/colab-badge.svg)](https://colab.research.google.com/github/normanzhou1/minimax-h3-colab-customed/blob/main/H3_Toybox.ipynb) |
| **H3_Basic_ComfyUI** | 基础学习（原版）：装好 ComfyUI＋H3 模型组，**不带工作流**，自己拉节点 | [![Open In Colab](https://colab.research.google.com/assets/colab-badge.svg)](https://colab.research.google.com/github/normanzhou1/minimax-h3-colab-customed/blob/main/H3_Basic_ComfyUI.ipynb) |
| **H3_Digital_Human** | 数字人（原版）：一张人物照＋一段提示词 → 会说话的视频 | [![Open In Colab](https://colab.research.google.com/assets/colab-badge.svg)](https://colab.research.google.com/github/normanzhou1/minimax-h3-colab-customed/blob/main/H3_Digital_Human.ipynb) |

> 一律从上面的按钮打开：仓库更新后，按钮永远打开最新版，不必再保存新的分享链接。更多技术细节与本地 `--mock` 调试指南请见 [README_CUSTOM.md](README_CUSTOM.md)。

---

## GPU 四档分级与运行模式（`H3_GPU_TIER`）

第 ① 格内置四档硬件自动探测（支持 `auto` / `t4` / `l4` / `a100_40g` / `a100_80g`）：

| 档位 | 触发条件 | 精度与模型策略 | 说明 |
|---|---|---|---|
| **T4 (`t4`)** | `cap < 8.0` / `VRAM < 20 GB` / `驱动 < 580` | 仅 **Anima**（`--lowvram --fp16-unet`） | 免费版 Colab 可用；跳过 CUDA 13 与 H3 视频模型，禁用视频/Agent 选项卡 |
| **L4 (`l4`)** | `20 GB <= VRAM < 38 GB` | `int8_convrot` DiT + `int8` Video VAE | 主力性价比档位，默认 `720P` + `fast [8, 4]` 步 |
| **A100 40GB (`a100_40g`)** | `38 GB <= VRAM < 70 GB` | `int8_convrot` DiT + `fp16` Video VAE | 避免 40GB 权重触发 offload，默认 `1344×768` + `normal [12, 6]` 步 |
| **A100 80GB (`a100_80g`)** | `VRAM >= 70 GB` 且可用磁盘 `>= 100 GiB` | `pruned_bf16` DiT + `fp16` Video VAE + `comfy kitchen attention` | 最高画质档位；若可用磁盘 `< 100 GiB` 自动降级为 `a100_40g` 并告警（严禁选用 `fp8_scaled`） |

- （建议）**Hugging Face 只读令牌**：可在笔记本第 ② 格的 **`HF_TOKEN_INPUT`** 输入框直接粘贴，或在 Colab 左侧栏「🔑 密钥」新增 `HF_TOKEN` 并开启「笔记本访问权限」。

---

## 操作步骤（H3 Toybox）

### 1. 打开笔记本

点击上方表格的 **Open in Colab**。也可以在 Colab 首页点击「打开笔记本 → GitHub」，搜索 `normanzhou1/minimax-h3-colab-customed`。

![Colab 首页](docs/images/01_colab_home.png)
![从 GitHub 打开](docs/images/02_open_from_github.png)

打开后到「代码执行程序 → 更改运行时类型」选择 **L4**（完整视频+生图）、**A100**（高配视频+生图）或 **T4**（仅 Anima 生图）。

### 2. 由上往下执行 ①②③

- **① 检查环境＋安装**：按 `H3_GPU_TIER` 自动分档探测 GPU/驱动/磁盘，克隆本 Fork 仓库，安装 ComfyUI 与对应节点。
- **② 下载模型**：支持手动输入 `HF_TOKEN_INPUT`、开关 **`ENABLE_ANIMA`**、可选 **`INCLUDE_REWRITER`** 与 **`INSTALL_IMAGE`**。Anima 模型与 H3 模型均在 Colab 内核进程直接拉取并**实时显示 Hugging Face 下载进度条**；每个 GPU 档位仅下载当前档位所需精度文件。
- **③ 启动＋打开网页**：自动挂载 Google Drive（作品存至 `我的云端硬盘/H3Toybox`，自定义 LoRA 放 `我的云端硬盘/H3_LoRAs`），后台启动 ComfyUI 与 H3 Toybox，点击输出链接即可打开网页。

![① ② ③ 执行结果](docs/images/03_cells_1_to_3.png)

> ③ 需要浏览器登录**与 Colab 相同的 Google 账号**。账号不同时，改用 **③-b**（cloudflare 链接；链接无密码，请勿发到公开场合）。

---

## H3 Toybox 核心功能总览

- **🎨 暗色调双层选项卡工作台**：零构建原生 HTML5 + CSS Variables + Vanilla JS，一级导航为 `Anima 生图`、`H3 视频生成`、`短片 Agent`、`系统与高级设置`，内置 `基础生成` / `高级参数` 二级选项卡与偏好记忆；顶部实时显示 GPU 档位、显存占用、队列任务数与一键 `🧹 清理显存`。
- **⚡ Anima Turbo 与批量抽卡画廊**：
  - `⚡ 快速出图 (Turbo)`：双 `LoraLoader` 串联 `anima-turbo-lora-v0.2.safetensors` 与 Google Drive 自定义 LoRA，自动联动 `8–12` 步 / CFG `1.0` / `euler` / `simple`。
  - **批量抽卡与画廊闭环**：支持同提示词随机/递增抽卡与多行提示词队列（1–50 张），默认队列顺序执行防 T4 OOM；右侧 2/3/4 列暗色画廊实时上屏，支持中止剩余任务、星标收藏、Seed 参数复用、打包下载 ZIP（含 `.png` 与 `.json` 元数据），以及单图/多图一键 `🎬 发送到 H3`。
- **🎬 MiniMax H3 增强（二次元特化 + >15s 长视频）**：
  - **二次元画风特化**：在 `H3 视频生成` 与 `短片 Agent` 高级参数中独立开关并调节 `H3_Ref2V_Anime_Slider_v1`（`-5.0 ~ +5.0`）。
  - **>15 秒长视频双模式**：
    - **模式 A（单镜头自动延伸）**：支持 `16–60` 秒与 `5/10` 秒步长（`17k+5` 帧网格对齐），第 2 段起自动衔接 Motion Context 并挂载 `H3-Anti-Burn-LoRA`（默认 `0.5`）抑制面部烧毁，最终由 `ffmpeg` 附带 `0.15s` audio crossfade 拼接。
    - **模式 B（多短镜头拼接）**：支持手动编辑或 AI 一键拆分 `<= 15s` 分镜，共享 Ref2VA 参考图并清空 Motion Context 硬切转场。
- **🤖 短片 Agent 与安全保护**：支持 DeepSeek / OpenAI 兼容端点与 Gemini，API 密钥隔离保存在 `secrets.json`；高级参数提供需**风险确认**才解锁的实验性系统指令附加（保护 JSON Schema 契约），检测到上游内容安全拦截（`content_filter` / `PROHIBITED_CONTENT` / `SAFETY`）时立即中止且不重试。

---

## 模型清单

| 文件 | 来源 | 用途 / 档位 |
|---|---|---|
| `Minimax-h3_Singularity_x_10Eros-Max_PRISM_int8` | [OliviaRossi/Minimax-h3_Singularity-x-10Eros-Max_PRISM](https://huggingface.co/OliviaRossi/Minimax-h3_Singularity-x-10Eros-Max_PRISM) | L4 / A100-40G 主模型 |
| `minimax_h3_ref2va_pruned_bf16` | [Comfy-Org/MiniMax-H3](https://huggingface.co/Comfy-Org/MiniMax-H3) | A100-80G 高配主模型 |
| `minimax_h3_video_vae_int8_convrot` / `_fp16` | Comfy-Org/MiniMax-H3 | 视频 VAE（L4 用 int8，A100 用 fp16） |
| `qwen3vl_32b_minimax_h3_nvfp4_awq` + `audio_vae_fp32` | Comfy-Org/MiniMax-H3 | H3 文本编码器与音频 VAE |
| `gemma4_12b_it_Abliterated_h3_pe_int8` / `_bf16` | [Wuli-art/Gemma4-for-MiniMax-H3-Prompt-Extend](https://huggingface.co/Wuli-art/Gemma4-for-MiniMax-H3-Prompt-Extend) | Gemma4 12B H3-PE 去审查版全模式改写器（严禁 FP8） |
| `H3_Ref2V_Anime_Slider_v1` | [adf99/H3_Ref2V_Anime_Slider_v1](https://huggingface.co/adf99/H3_Ref2V_Anime_Slider_v1) | H3 二次元画风特化 LoRA |
| `h3_antiburn_universal_v1` | [Imagineer13/H3-Anti-Burn-LoRA](https://huggingface.co/Imagineer13/H3-Anti-Burn-LoRA) | 长视频延伸防面部烧毁 LoRA |
| `anima-base-v1.0` + `qwen_3_06b_base` + `qwen_image_vae` | [circlestone-labs/Anima](https://huggingface.co/circlestone-labs/Anima) | Anima 文生图核心套件（约 4.5 GB） |
| `anima-turbo-lora-v0.2` | [circlestone-labs/Anima-Official-LoRAs](https://huggingface.co/circlestone-labs/Anima-Official-LoRAs) | Anima 8–12 步快速出图 LoRA |

---

## 本地无 GPU 调试（`--mock` 模式）

```powershell
# L4 / 完整模式 Mock
py toybox/server.py --mock --port 8190

# Colab T4 兼容模式 Mock（仅 Anima 生图）
py toybox/server.py --mock --t4-compat --port 8190
```

更多开发与实机排查说明请查看 [README_CUSTOM.md](README_CUSTOM.md)。
