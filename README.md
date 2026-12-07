# MiniMax H3 × ComfyUI on Google Colab（Toybox 定制版）

在 Google Colab 上使用 L4 GPU 运行 **MiniMax H3**（音画同步生成的视频模型）与 **Anima**（二次元文生图模型），无需本地显卡。
只要有 **Google AI Pro** 订阅（附带 Colab 计算单元）即可上手。

| 笔记本 | 用途 | 一键打开 |
|---|---|---|
| **H3_Toybox** 🧸 *(主力推荐)* | 网页前端工作台：参考生成／首尾帧／纯文字／延伸视频＋提示词改写与剩余时间；🎨 **Anima 生图**（支持 Google Drive 自定义 LoRA）；🖼 **P-H3-Image**；🤖 **短片 Agent**（支持 DeepSeek / OpenAI 兼容端点）；🛡 **L4 24GB 三层显存保护**与浏览器直接下载。只开网页，不用碰 ComfyUI 界面 | [![Open In Colab](https://colab.research.google.com/assets/colab-badge.svg)](https://colab.research.google.com/github/normanzhou1/minimax-h3-colab-customed/blob/main/H3_Toybox.ipynb) |
| **H3_Basic_ComfyUI** | 基础学习（原版）：装好 ComfyUI＋H3 模型组，**不带工作流**，自己拉节点 | [![Open In Colab](https://colab.research.google.com/assets/colab-badge.svg)](https://colab.research.google.com/github/normanzhou1/minimax-h3-colab-customed/blob/main/H3_Basic_ComfyUI.ipynb) |
| **H3_Digital_Human** | 数字人（原版）：一张人物照＋一段提示词 → 会说话的视频 | [![Open In Colab](https://colab.research.google.com/assets/colab-badge.svg)](https://colab.research.google.com/github/normanzhou1/minimax-h3-colab-customed/blob/main/H3_Digital_Human.ipynb) |

> 一律从上面的按钮打开：仓库更新后，按钮永远打开最新版，不必再保存新的分享链接。更多二次开发功能与本地 `--mock` 调试说明请见 [README_CUSTOM.md](README_CUSTOM.md)。

---

## 需要准备

- **L4 GPU（完整模式）**：推荐 Google AI Pro / Colab Pro，L4 约每小时 1.5 个计算单元。A100 也能跑但较耗点数。
- **T4 GPU（免费版 Colab 兼容模式）**：在 Cell ① 选择 `T4_COMPAT_MODE = "auto"`（默认）或 `"on"` 即可自动适配 **T4 15GB**：跳过约 50 GB 的 MiniMax H3 视频模型与 CUDA 13 升级，以 `--lowvram --fp16-unet` 启动 ComfyUI，**仅启用 Anima 生图**（禁用 H3 生视频、P-H3-Image 与短片 Agent）。
- （建议）**Hugging Face 只读令牌**：可在笔记本第 ② 格的 **`HF_TOKEN_INPUT`** 输入框直接粘贴，或在 Colab 左侧栏「🔑 密钥」新增 `HF_TOKEN` 并开启「笔记本访问权限」。不填也能下载，只是高峰期可能被限速。

## L4 实测参考时间

| 步骤 | 时间 |
|---|---|
| ① 检查环境＋安装 ComfyUI | 约 45 秒 |
| ② 下载模型（H3 约 50 GB，含 Anima 额外约 4–5 GB） | 约 1–3 分钟 |
| ③ 启动 ComfyUI＋H3 Toybox | 约 30 秒 |
| 生成 10 秒视频（0.4 百万像素） | 约 4 分钟 |

---

## 操作步骤（H3 Toybox）

### 1. 打开笔记本

点击上方表格的 **Open in Colab**。也可以在 Colab 首页点击「打开笔记本 → GitHub」，搜索 `normanzhou1/minimax-h3-colab-customed`。

![Colab 首页](docs/images/01_colab_home.png)
![从 GitHub 打开](docs/images/02_open_from_github.png)

打开后先到「代码执行程序 → 更改运行时类型」选择 **L4 GPU**。

### 2. 由上往下执行 ①②③

- **① 检查环境＋安装**：先检查 GPU 与驱动（不符直接停下），通过后从本 Fork 仓库克隆代码并安装 ComfyUI（CUDA 13 版 PyTorch 与 H3 节点组）。
- **② 下载模型**：支持手动输入 `HF_TOKEN_INPUT`、开关控制 **`ENABLE_ANIMA`**（默认开启）、可选 **`INCLUDE_REWRITER`** 与 **`INSTALL_IMAGE`**。`USE_DRIVE_CACHE` 默认不勾，直接从 Hugging Face 下载最快。
- **③ 启动＋打开网页**：自动挂载 Google Drive（保存作品到 `我的云端硬盘/H3Toybox`，并将 `我的云端硬盘/H3_LoRAs` 挂载至自定义 LoRA 目录），后台启动 ComfyUI 与 H3 Toybox，并用 Colab 内置代理打开网页。下方链接显示成 `localhost` 也无需担心，**直接点击即可**。

![① ② ③ 执行结果](docs/images/03_cells_1_to_3.png)

> ③ 需要浏览器登录**与 Colab 相同的 Google 账号**。账号不同时，改用 **③-b**（cloudflare 链接）。
> ⚠️ ③-b 的链接没有密码，拿到的人都能使用你的 GPU，请勿发到公开场合。

---

## H3 Toybox 网页功能亮点

详细使用与排查说明请阅读 [README_CUSTOM.md](README_CUSTOM.md) 与 [toybox/README.md](toybox/README.md)：

- **🎨 Anima 生图**：内置 Anima Base v1 工作流与节点自检，支持加载 Google Drive 自定义 LoRA，生图后可直接浏览器下载或一键「发送到 H3 图生视频」。
- **🛡 L4 24GB 显存保护**：顶部状态栏实时显示显存占用与「清理显存」按钮；跨模型切换自动 `/free` 卸载；同一时间只允许一个推理任务，防止并发 OOM。
- **🤖 短片 Agent（DeepSeek / OpenAI 兼容）**：在网页右上角 `⚙ 设置` 填写 `https://api.deepseek.com/v1`、`deepseek-chat` 与 API 密钥即可自动规划多段短片。
- **⬇ 浏览器直接下载**：所有图片、视频及短片 Agent 成片均提供直接下载按钮。

---

## 模型说明

| 文件 | 来源 | 大小 |
|---|---|---|
| `Minimax-h3_Singularity_x_10Eros-Max_PRISM_int8` | [OliviaRossi/Minimax-h3_Singularity-x-10Eros-Max_PRISM](https://huggingface.co/OliviaRossi/Minimax-h3_Singularity-x-10Eros-Max_PRISM) | 18.9 GB |
| `qwen3vl_32b_minimax_h3_nvfp4_awq` | [Comfy-Org/MiniMax-H3](https://huggingface.co/Comfy-Org/MiniMax-H3) | 14.6 GB |
| `minimax_h3_video_vae_int8_convrot` | Comfy-Org/MiniMax-H3 | 2.6 GB |
| `minimax_h3_audio_vae_fp32` | Comfy-Org/MiniMax-H3 | 0.6 GB |
| `anima-base-v1.0` + `qwen_3_06b_base` + `qwen_image_vae` | [circlestone-labs/Anima](https://huggingface.co/circlestone-labs/Anima) | 约 4.5 GB |

H3 主模型是 int8 融合模型，加速已融合，6 步出片。各模型授权依照其来源仓库。

## 常见踩坑（笔记本已内置处理）

| 症状 | 原因 | 处理 |
|---|---|---|
| cloudflare 链接打开显示「访问被拒绝」403 | 浏览器 Origin 与转发进来的 Host 对不上 | 启动加 `--enable-cors-header` |
| cloudflare 链接卡在加载画面 | 通道输出接 PIPE 没人读，塞满就阻塞 | 输出改写进日志文件 |
| 驱动版本太旧 | int8 ConvRot 需要 CUDA 13（驱动 580 以上） | ① 先检查，不符直接停下 |
| H3 与 Anima 切换爆显存 | 前序模型常驻显存未卸载 | 后端自动 `/free` 卸载 + 全局并发互斥锁 |
