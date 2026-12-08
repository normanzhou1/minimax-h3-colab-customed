# H3 Toybox 二次开发说明（Anima 生图 + Drive LoRA + L4 显存保护 + DeepSeek Agent）

[![Open In Colab](https://colab.research.google.com/assets/colab-badge.svg)](https://colab.research.google.com/github/normanzhou1/minimax-h3-colab-customed/blob/main/H3_Toybox.ipynb)

本分支基于 `dseditor/minimax-h3-colab` 仓库，仅针对 **Toybox** 模块进行二次开发，适配 **Google Colab Pro (NVIDIA L4 / A100)**、**免费版 T4 兼容模式** 与本地 `--mock` 调试环境。

---

## 新增功能总览

1. **Anima 文生图 (`🎨 Anima 生图`)**
   - 独立下载脚本：[scripts/setup_anima.py](scripts/setup_anima.py)，受 `ENABLE_ANIMA=1` 控制，支持断点续传、已存在文件跳过与云端硬盘缓存同步。
   - ComfyUI API 工作流：[workflows/anima_api.json](workflows/anima_api.json)，并在后端首次提交前自动通过 `GET /object_info` 校验节点与字段兼容性。
   - 支持直接预览、**⬇ 直接下载**，以及 **🎬 发送到 H3 图生视频**（自动加入素材库并切入首帧图生视频）。

2. **Google Drive 自定义 LoRA 挂载**
   - 独立挂载脚本：[scripts/mount_loras.py](scripts/mount_loras.py)，自动将 `/content/drive/MyDrive/H3_LoRAs` 软链接到 `ComfyUI/models/loras/custom_drive/`（**不会覆盖** H3 原生内置 LoRA）。
   - 前端提供 LoRA 下拉选择与权重滑块（`0.0 ~ 2.0`，默认 `0.8`）；选择 `None` 或权重为 `0` 时后端自动绕过 LoRA 节点。

3. **L4 24GB 三层显存保护**
   - **跨模型自动卸载**：在 H3 / P-H3-Image / Anima 间切换时，自动向 ComfyUI 发送 `POST /free` 卸载前序模型并释放显存。
   - **全局并发互斥锁**：同一时间只允许一个生成任务执行，并发请求直接返回 `HTTP 429` 提示，防止排队撑爆 24GB 显存。
   - **实时监控与手动释放**：顶部状态栏每 5 秒轮询 `GET /api/vram` 展示显存占用进度条，并提供 **🧹 清理显存** 按钮。

4. **成品浏览器直接下载**
   - 所有图片（Anima / P-H3-Image）与视频（完整版 / 片段 / 短片 Agent 成片）卡片均提供 **⬇ 下载** 按钮，后端通过 `?download=1` 附加 `Content-Disposition: attachment` 响应头，直接触发浏览器下载。

5. **短片 Agent 适配 OpenAI 兼容格式（支持 DeepSeek）**
   - `⚙ 设置` 新增 **🤖 短片 Agent（OpenAI 兼容 / DeepSeek）** 独立配置与连通性测试，API 密钥保存在隔离的 `secrets.json`。
   - 针对 DeepSeek 纯文本模型默认关闭图片传输，并自动剔除推理模型（如 `deepseek-reasoner`）的 `<think>` 标签。

6. **暗色调简约风重构与双层选项卡架构**
   - `toybox/static/` 采用零构建原生 HTML5 + CSS Variables 暗色简约主题，顶部状态栏实时显示 GPU 档位、显存占用、队列任务数与 ComfyUI 连接状态。
   - 一级导航划分为 `🎨 Anima 生图`、`🎬 H3 视频生成`（含参考生成/首尾帧/纯文字/P-H3 图片）、`🤖 短片 Agent`、`⚙ 系统与高级设置`，每个主面板内置 `基础生成` / `高级参数` 二级选项卡，自动记忆用户界面偏好。

7. **Anima 快速出图 LoRA (`⚡ 快速出图 (Turbo)`) 与 Colab 下载进度条**
   - `scripts/setup_anima.py` 新增 `anima-turbo-lora-v0.2.safetensors`（约 149 MB）下载至 `ComfyUI/models/loras/anima/`，与 `custom_drive` 隔离；`H3_Toybox.ipynb` 第 ② 格改为在内核进程内直接调用 `download_anima_models()`，同步显示 Hugging Face 实时下载进度条。
   - `workflows/anima_api.json` 串联双 `LoraLoader`（节点 `4` 挂载 Drive 自定义 LoRA，节点 `11` 挂载 Turbo LoRA），开启 Turbo 时前后端自动联动 **8–12 步 / CFG `1.0` / `euler` / `simple`**，关闭后自动恢复用户原参数。

8. **Anima 批量抽卡与画廊闭环**
   - 新增 `/api/anima/batch`、`/api/anima/batch/cancel`、`/api/anima/star`、`/api/anima/zip`，默认采用队列顺序出图防 T4 OOM（非 T4 模式支持 `batch_size` 1/2/4），支持同提示词随机/递增抽卡与多行提示词队列（1–50 张）。
   - 右侧画廊支持 2/3/4 列切换、实时流式上屏、停止剩余任务、星标收藏、点击查看 Seed/参数详情并复用、批量打包下载 ZIP（含 `.png` 与 `.json` 元数据），以及单图/多图一键发送到 H3 视频生成。

9. **MiniMax H3 二次元画风特化 LoRA (`🎨 启用二次元画风`)**
   - 完整模式自动下载 `adf99/H3_Ref2V_Anime_Slider_v1`（`H3_Ref2V_Anime_Slider_v1.safetensors`）至 `ComfyUI/models/loras/`，并在 `toybox/WF.json` 节点 `405` 以动态 `LoraLoaderModelOnly` 挂载（不合并进量化底模）。
   - `DEFAULT_CONFIG["loras"]["style_anime"]` 与 `drama` / `action` 组完全解耦；在 `H3 视频生成` 与 `短片 Agent` 的 `高级参数` 中均可独立开关并调节 `-5.0 ~ +5.0` 强度（默认 `1.0`，关闭或 `0` 时自动绕过）。

10. **A100 显存四档分级探测与高配模型自动切换 (`scripts/gpu_tier.py`)**
    - `H3_Toybox.ipynb` 第 ① 格新增 `H3_GPU_TIER`（`auto / t4 / l4 / a100_40g / a100_80g`），按显存与磁盘空间自动分档：
      - `t4`：仅启用 Anima；
      - `l4`：`int8_convrot` DiT + `int8` Video VAE；
      - `a100_40g`：`int8_convrot` DiT + `fp16` Video VAE，默认 `1344×768` / `normal [12, 6]` 步；
      - `a100_80g`（且可用磁盘 `>= 100 GiB`）：升级加载 `pruned_bf16` 主模型 + `fp16` Video VAE 并启用 `comfy kitchen attention`；磁盘不足 `100 GiB` 自动降级为 `a100_40g` 并告警。
    - 严禁在 A100 分支选用 `fp8_scaled`；`server.py` 动态注入 `WF.json` 节点 `192` 与 `36` 并在顶部状态栏显示当前档位与精度。

11. **>15 秒长视频双模式 (`🎞 长视频 (>15s)`)**
    - 完整模式自动拉取 `Imagineer13/H3-Anti-Burn-LoRA`（`h3_antiburn_universal_v1.safetensors`）至 `ComfyUI/models/loras/`，并在 `toybox/WF.json` 节点 `406` 预留动态槽位。
    - **模式 A（单镜头自动延伸）**：支持 `16–60` 秒总时长与 `5 / 10` 秒步长（自动按 24fps `17k+5` 帧网格对齐），第 1 段正常生成，第 2 段起自动衔接 Motion Context 并挂载 Anti-Burn LoRA（默认 `0.5`）抑制面部烧毁，最终由 `ffmpeg` 附带 `0.15s` audio crossfade 拼接成片。
    - **模式 B（多短镜头拼接）**：支持手动编辑或 AI 一键拆分 `<= 15s` 分镜列表，各段共享 Ref2VA 参考图但清空上一段 Motion Context 实现硬切转场。
    - 逐段保存中间 `.mp4` 并在顶部实时上报进度，支持中途取消并保留已完成片段下载。

12. **短片 Agent 高级系统指令附加与安全拦截快速中止**
    - `短片 Agent -> 高级参数` 新增折叠项 **⚙ 高级系统指令附加（实验性）**（默认关闭，无内置违规/越狱模板），勾选启用时强制弹出风险确认弹窗，确认后解锁最多 2000 字符的自定义创作指导输入框。
    - 后端 `build_agent_system_prompt()` 仅在确认开启时将自定义指导插入创作规则之后、不可覆盖的 JSON Schema 硬约束之前；检测到上游 API 内容安全拦截（`content_filter` / `PROHIBITED_CONTENT` / `SAFETY` / 空拒绝响应）时立即抛出 `ContentBlockedError` 并中止规划，不触发重试。

13. **手动中断任务与改写/规划二次确认**
    - **手动中断协调**：顶部状态栏与运行中任务卡片新增 **⏹ 中断当前任务** / **⏹ 中断** 按钮（后端 `/api/interrupt` 与 `/api/jobs/cancel`），会同步向 ComfyUI 发送 `/queue` 删除与 `/interrupt` 中断，并联动取消运行中的 Anima 批量抽卡、长视频分段或短片 Agent 任务，释放并发锁。
    - **提示词改写确认**：开启 `✨ 提示词改写` 时，点击「生成视频/图片」或「改写预览」后会先展开改写结果框供用户检查或编辑，必须手动点击 **✅ 确认改写并开始生成** 才提交任务。
    - **短片 Agent 规划确认**：Agent 生成分镜规划后先进入 `待确认规划` 状态，需用户检查（或先通过一句话修改）后点击 **✅ 确认规划并开始生成** 才开始逐段生成视频。

14. **双改写器共存（Qwen3.5 9B w4a8 + Gemma4 12B H3-PE 去审查版）与短片导演解耦**
    - **模型与磁盘分级（`scripts/rewriter_tier.py`）**：保留原版 `minimax_h3_rewriter_ref2va_qwen3.5_9b_w4a8.safetensors`，并在完整模式下支持并行下载 `Wuli-art/Gemma4-for-MiniMax-H3-Prompt-Extend` 的 **Abliterated 去审查微调版**（`Gemma-4-12B-it-Abliterated/gemma4_12b_it_Abliterated_h3_pe_int8.safetensors` / `bf16`；全档位严禁选用 FP8）。
      - `l4` / `a100_40g`：要求可用磁盘 `>= 90 GiB`（自动锁定 INT8，不足 `90 GiB` 回退仅保留 Qwen3.5 9B）；
      - `a100_80g`：INT8 需 `>= 115 GiB`，`GEMMA4_H3_PE_PRECISION = "bf16"` 需 `>= 125 GiB`。
    - **显存强卸载与 Ollama 保护**：每次本地改写、切换改写器、本地导演规划完成以及进入 `WF.json` 生视频前，后端均强制调用 ComfyUI `POST /free` 卸载显存；当外部端点指向本地 Ollama（`127.0.0.1:11434` / `localhost:11434`）时自动注入 `keep_alive: 0` 与 `num_ctx: 16384`。
    - **推荐短片 Agent 解耦组合**：① 导演规划模型选用通用 LLM（如 DeepSeek / Gemini / 本地 Ollama）稳定输出多段 JSON 分镜；② 分段改写模型选用 `Gemma4 12B H3-PE 去审查版`（全模式细节更强）或 `Qwen3.5 9B w4a8`（轻量极速）逐段扩写 H3 提示词。

15. **本地 Gemma4 导演快捷开关、强制清理显存与中断即释放**
    - **快捷本地 Gemma4 指导开关**：`短片 Agent` 与 `>15s 长视频（多短镜头）` 操作栏均提供 **✨ 启用本地 Gemma4 指导** 开关（`gemma4_12b_pe_abliterated` 未下载时自动禁用）。专用提示词同时约束其完成**分镜拆分**与**每个分镜的景别/运镜/光影/连贯性/音效细节设计**，规划完成后立即卸载显存。
    - **强制清理显存（`💥 强制清理`）**：顶部显存条新增强制清理模式（`POST /api/vram/clear` 传 `force: true`），在异常卡死时可一键强行中断当前所有运行中任务并卸载全部 ComfyUI 模型以重置显存。
    - **任务中断后自动释放显存**：点击单任务中断、全局中断、取消批量抽卡/长视频/Agent 时，均会同步向 ComfyUI 发送 `/interrupt` 并调用 `/free` 释放显存。

---

## Colab 启动步骤

1. 点击上方 **Open In Colab** 打开 [H3_Toybox.ipynb](H3_Toybox.ipynb)，运行环境选择 **L4 GPU**。
2. **第 ① 格**：自动校验 GPU（L4 / A100）与 CUDA 13 驱动，并从本 Fork 仓库克隆代码、安装 ComfyUI 与节点。
3. **第 ② 格**：
   - 如未在 Colab 左侧「🔑 密钥」配置 `HF_TOKEN`，可直接将 Hugging Face Token 填入 **`HF_TOKEN_INPUT`** 输入框；
   - 保持 **`ENABLE_ANIMA = True`**，自动下载 Anima 底模（`anima-base-v1.0.safetensors`）、文本编码器（`qwen_3_06b_base.safetensors`）与 VAE（`qwen_image_vae.safetensors`）。
4. **第 ③ 格**：
   - 授权挂载 Google Drive，自定义 LoRA 请放入 **`我的云端硬盘/H3_LoRAs/`**（支持 `.safetensors` 文件）；
   - 点击输出的链接打开 H3 Toybox 网页。
5. **配置 DeepSeek 短片 Agent（可选）**：
   - 点击右上角 `⚙ 设置` → `🤖 短片 Agent（OpenAI 兼容 / DeepSeek）`：
     - 端点网址：`https://api.deepseek.com/v1`
     - API 密钥：填入你的 DeepSeek Key
     - 模型名称：`deepseek-chat`（或 `deepseek-reasoner`）
     - **发送参考图片**保持关闭 → 点击 `🔍 验证 Agent 连接` → 保存。

---

## 本地无 GPU 调试（`--mock` 模式）

本地无需 GPU、无需 ComfyUI（也不强依赖 `av` / `PIL`）即可验证前端交互、显存保护状态机、直接下载与 DeepSeek Agent 接口：

```powershell
# L4 完整模式 Mock
py toybox/server.py --mock --port 8190

# Colab T4 兼容模式 Mock（15GB 显存，仅启用 Anima 生图，禁用 H3 与 Agent）
py toybox/server.py --mock --t4-compat --port 8190
```

## Colab T4 兼容模式说明（免费版 T4 15GB）

- 在 [H3_Toybox.ipynb](H3_Toybox.ipynb) 第 ① 格中，`T4_COMPAT_MODE` 默认为 `"auto"`：检测到 T4（`compute capability < 8.0`、显存 `< 20 GiB` 或驱动 `< 580`）时会自动启用 T4 兼容模式（也可手动选 `"on"` 强制启用）。
- **环境与依赖**：保留 Colab 预装的 CUDA 12 PyTorch，不升级 CUDA 13，也不安装 H3 专用节点；磁盘门槛降至 15 GiB。
- **模型下载**：第 ② 格自动跳过约 50 GB 的 MiniMax H3 视频模型与 P-H3-Image，仅下载约 4.5 GB 的 Anima 生图模型。
- **显存优化与保护**：第 ③ 格以 `--lowvram --fp16-unet` 启动 ComfyUI；后端自动限制 Anima 单次分辨率上限（`<= 1280` 且总像素不超过 `1280×1024`），并在每次生图后自动清理 CUDA 碎片缓存；前端顶部显示 `⚡ T4 仅 Anima` 徽章并禁用 H3 视频/图片/Agent 标签页与对应 API（返回 `HTTP 403`）。

浏览器访问 `http://127.0.0.1:8190` 即可测试：
- `GET /api/loras` 返回模拟 LoRA 列表；
- `GET /api/vram` 与 `POST /api/vram/clear` 模拟 L4 显存变化；
- `POST /api/anima` 延迟 2 秒返回本地占位 PNG，并验证并发 `429` 互斥锁与 `?download=1` 直接下载。

---

## 首次 Colab 实机排查要点

- **Anima 工作流节点报错**：若 ComfyUI 版本更新导致节点或字段变化，后端会直接返回 `Anima 工作流与当前 ComfyUI 版本不兼容` 及缺失的节点/字段名，可对照 ComfyUI 节点信息微调 [workflows/anima_api.json](workflows/anima_api.json)。
- **看不到 Drive LoRA**：确认第 ③ 格输出中有 `[mount_loras] Symlinked .../custom_drive -> /content/drive/MyDrive/H3_LoRAs`，并在 Anima 面板点击 LoRA 旁的 `↻` 刷新按钮。
- **切换模型显存紧张**：如手动在 ComfyUI 后台跑过任务，可先点击顶部 **🧹 清理显存** 再切换模型。
- **磁盘空间不足**：同时开启 H3 全套模型 + Anima 时建议确认 Colab 临时盘剩余空间充足（必要时取消勾选第 ② 格中不需要的本地 9B 改写模型或 P-H3-Image）。
