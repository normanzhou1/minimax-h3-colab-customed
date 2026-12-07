# H3 Toybox

一个接在 ComfyUI 后面的 MiniMax H3 + Anima 网页前端。

本地启动（真实 ComfyUI 需在 8188 运行）：`py server.py`，打开 http://127.0.0.1:8190
本地无卡调试：`py server.py --mock --port 8190`

## 支持模式

| 模式 | 任务 | 条件节点 | 说明 |
|---|---|---|---|
| 🎨 Anima 生图 | T2I | `UNETLoader` + `CLIPLoader` + `LoraLoader` | 二次元文生图，支持 Drive 自定义 LoRA |
| 🖼 图片 | T2I / Edit | `PH3ImageConditioning` / `TextEncodeQwenImage21` | P-H3-Image 或 Qwen-Image 2.1 |
| 🧸 参考生成 | Ref2VA | `MiniMaxH3ReferenceToVideo`（图 9／视频 3／音频 3） | `guides/..._ref_en.md` |
| 🎞 首尾帧 | I2VA／FL2VA／L2VA | `MiniMaxH3ImageToVideo` | `guides/..._base_en.md` |
| ✏️ 纯文字 | T2VA | `MiniMaxH3ImageToVideo`（不接图） | `guides/..._base_en.md` |
| 🤖 短片 Agent | 多段规划+串联 | OpenAI 兼容端点（DeepSeek 等）或 Gemini | 自动分镜、逐段生成并接片 |

## 🧵 延伸视频（参考模式）

素材盘里的视频可以勾选「延伸这段视频」，此时它不是参考视频，而是要被接下去的原片：

1. ffmpeg 把原片最后 3 秒转为 24fps、生成尺寸（`h3t_tail_*.mp4`）
2. `MiniMaxH3MotionContext` 把尾巴 22 帧钉进新片段开头，接在语义桥之后、采样器之前
3. 原片最后一帧同时作为参考图，告诉改写模型「从这一帧接下去」
4. 解码后 `MiniMaxH3MotionContextTrim` 剪掉那 22 帧，再用 ffmpeg 把原片接上新片段 → `outputs/<job>_full.mp4`

## 🛡 L4 24GB 显存保护与直接下载

- **跨模型自动卸载**：H3、P-H3-Image、Anima 切换时自动调用 ComfyUI `POST /free` 卸载前序模型。
- **并发互斥锁**：同一时间只允许一个生成任务，并发请求返回 `HTTP 429`。
- **实时显存监控**：顶部状态栏每 5 秒轮询 `GET /api/vram`，并提供手动「清理显存」按钮。
- **直接下载**：所有 `/outputs/` 与 `/api/view` 链接支持 `?download=1`，附加 `Content-Disposition: attachment` 触发浏览器直接下载。

## 💾 数据存放位置

用户生成的文件都放在 `H3TOYBOX_DATA`（未设置时为 `toybox/` 本身）：`library/`（含 `folders.json`）、`outputs/`、`jobs.json`、`stats.json`、`config.json`。
API 密钥单独保存在 `H3TOYBOX_SECRETS`（默认 `DATA/secrets.json`），不写入 `config.json`，也不会传回浏览器。

Colab 版 ③ 默认开启 `SAVE_TO_DRIVE`：`DATA` 指向 `我的云端硬盘/H3Toybox`，ComfyUI 的 `output` 也直接指向该目录。
