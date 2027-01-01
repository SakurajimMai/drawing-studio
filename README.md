<div align="center">

<img src="web/demo-assets/icon-512.png" width="96" height="96" alt="Drawing Studio Logo" />

# Drawing Studio

**ComfyUI AI 绘图/视频 · 漫画/同人志/AI 短剧创作工坊（全自动多页 + 四阶段精修）· 独立漫画书架与沉浸式阅读器 · Civitai 全类型直拉与一键发帖 · HuggingFace Hub 拉取与 Commit/LFS 发布 · 私有大模型 LLM 托管（Qwen4 NInfer / Essay Humanizer v2.0）· Streamable HTTP MCP 接入 · 极简一键 OAuth 登录 · 零侵入插件热扩展**

**简体中文** · [English](./README_EN.md)

[![Repository](https://img.shields.io/badge/GitHub-SakurajimMai%2Fdrawing--studio-6366f1?style=flat-square&logo=github)](https://github.com/SakurajimMai/drawing-studio)
[![Live Preview](https://img.shields.io/badge/Demo-%E5%9C%A8%E7%BA%BF%E5%89%8D%E7%AB%AF%E9%A2%84%E8%A7%88-14b8a6.svg?style=flat-square)](https://sakurajimmai.github.io/drawing-studio/)
[![License: AGPL v3](https://img.shields.io/badge/License-AGPL_v3-blue.svg?style=flat-square)](./LICENSE)
[![Workflows](https://img.shields.io/badge/Workflows-45_Built--in_(37_JSON_%2B_8_Native)-0ea5e9.svg?style=flat-square)](#进阶参考与技术细节)
[![Platforms](https://img.shields.io/badge/Platform-Android%20%7C%20Windows%20%7C%20macOS%20%7C%20Linux%20%7C%20Termux-10b981.svg?style=flat-square)](#快速部署)

[核心理念](#设计理念) · [6 大工作台](#6-大工作台) · [创作工坊](#创作工坊漫画--同人志--ai-短剧) · [界面预览](#界面预览) · [快速部署](#快速部署) · [MCP 与 API](#api-与-cli-使用示例) · [模块化与插件扩展](#模块化架构与插件扩展)

<br />

<a href="https://sakurajimmai.github.io/drawing-studio/">
  <img src="docs/screenshots/hero-draw-dark.webp" alt="Drawing Studio 绘图工作台（深色桌面版）" width="100%" />
</a>

> **[体验在线交互前端 Demo（GitHub Pages）](https://sakurajimmai.github.io/drawing-studio/)**（或本地 `npm run build:demo`）— 纯浏览器本地模拟，**零算力消耗**，开箱体验 **6 大工作台**、**45 个内置工作流**、**全自动多页漫画《准点》与四阶段创作工坊**、**画廊与漫画/同人志分离书架及沉浸式阅读器**、**Civitai 在线拉取**、**一键 OAuth 向导**、**API 密钥与 MCP 面板**及 **LLM Studio**。

</div>

---

## 设计理念

**让轻量化控制面常驻你自己的设备，让资产和权重留在你自己的 Google Drive，只在真正推理时向 Google Colab 按需借用一块 GPU。**

| 原则 | 实现方式 |
| :--- | :--- |
| **算力、存储、控制面解耦** | 控制面仅需 FastAPI + SQLite WAL + React/Vite；Colab 关机状态下依然随时管图库、搜 Civitai 下模、0 CU 拆镜拼版；Colab 与 Drive 支持**独立账号极简一键链接登录**。 |
| **100% 保留原生 ComfyUI + 双推理引擎** | 常驻表单与 `ui_schema` 动态参数面板映射高频控制（支持 API Format & LiteGraph JSON 导入），魔改连线一键直达 `/comfy/`；内建 **LLM Studio** 托管 `NInfer` 与 `llama.cpp`，双实例隔离。 |
| **漫剧与短剧全链路闭环** | 角色设定表锁定 → 0 CU 本地 / LLM 剧本拆镜 → 分区注意力防串色 / MOSS 坐标多格生图 → 半色调网点 + 对白气泡拼版上架独立「漫画 · 同人志」书架沉浸阅读或导出 `.cbz` / MiniMax H3 竖屏短剧拼接成片 → 归档 Google Drive。 |
| **高内聚模块化、零侵入热扩展** | 单库 `studio.sqlite3` 持久化，网页 UI、Streamable HTTP `/mcp`（93 个类型化工具，全站八大业务域 100% 覆盖）与 OpenAI 兼容 `/v1/*` 共用同一把 `ds-` 密钥、任务队列与模型库；前后端分层解耦，支持 `data/extensions/*.json` 声明式热重载扩展与 `data/plugins/*.py` 插件沙箱。 |

---

## 6 大工作台

| 工作台 | 核心能力 |
| :--- | :--- |
| **🎨 绘图 (`Draw`) & 创作工坊** | SDXL / MOSS Base & SFT / Krea2 / Anima / Illustrious、MiniMax H3 双路线视频、SeedVR2 精修；内置**全自动多页漫画工坊**与**四阶段「创作工坊」**、最近产出快捷条、MOSS 坐标排版、混排分镜批量解析、涂鸦蒙版、多 LoRA 触发词胶囊一键插入及 `ui_schema` 动态扩展参数面板。 |
| **⏳ 任务 (`Tasks`)** | 提交即冻结计算图快照，支持服务端分页历史、失败/取消保留 `.part` 续传进度条、多维度耗时长统计、全局可收起悬浮任务卡与 SSE 实时推送。 |
| **📦 模型 (`Models`) & Civitai 中心** | 自动扫描 Google Drive 14 类目录；内置 **Civitai LoRA 在线搜索、任意链接 / Version ID / AIR (`urn:air:...`) 解析与一键拉取至 Drive**（`0600` Token 持久化），以及 HuggingFace / `hf-mirror` / URL `8 MiB` 零盘流式直传。 |
| **🖼️ 图库 & 漫画书架 (`Gallery & Manga`)** | **画廊、视频、漫画三个视图**。画廊默认自动隔离漫画页与拼版原稿，提供三层分级加载（`512×768` 缩略图 → `1600px` 预览 512 MB LRU → 无损原片 256 MB LRU & HTTP 206 视频流）、项目归档、参数复用、删图前刊物缺页影响预检、抽帧/视频裁剪拼接与一键编入漫画册；「漫画 · 章节与同人志」书架支持按项目与话号将从 `P01` 连续编号的多页作品智能成册上架（单册最高 `300` 页），内置全屏沉浸式阅读器（支持日漫右翻 `RTL` / 国漫左翻 `LTR` / 宽屏双页跨页与封面独立偏移 / 条漫竖屏无缝卷轴、真实布局框无裁剪缩放、已缓存页面保活与有界回退、跨设备阅读进度与书签同步、兼容中文数字话数的同系列上下话直跳、未成册项目发现及完整保留话号/阅读偏好的标准 `.cbz` 导入/导出）。 |
| **🖥️ 机器与额度 (`Machine`)** | 多 Colab 账号槽位热切换、**多账号并发抢 GPU 竞速（抢到即停 + 零幽灵双开计费）**、原生排队抢卡防降级、`High-RAM` 切换、ComfyUI 双端口 `8188/8189` 并发与生图/LLM 分账 CU 消耗账本。 |
| **🧠 大模型 (`LLM Studio`)** | NInfer（Qwen4 35B-A3B L4 256K / G4 512K 满血）+ llama.cpp（Essay Humanizer v2.0 论文去 AI 味 / Qwen3.8 GGUF），OpenAI Chat / Completions / Embeddings / Responses API，Keep-Alive WS 代理池、长 Prefill SSE 心跳与可选 FRP 直连。 |

> **📱 全站桌面端与移动端响应式体验**：移动端自动启用底部固定安全区主导航（含运行任务角标与 LLM 在线呼吸灯）、Bottom-Sheet 抽屉弹窗、44px+ 触控热区适配，以及统一 **「设置 → API 密钥与 MCP」** 接入中心（支持 4 类 MCP 客户端配置生成、0 CU 在线握手测试、交互式 `cURL` / `Python` 代码生成器与纯 HTTP 环境剪贴板兼容）。

---

## 创作工坊（漫画 · 同人志 · AI 短剧）

**[全自动多页漫画](docs/automatic-comics.md)** 可从「绘图 → 漫画·条漫」或「同人志成册」进入。选择「全自动多页」，输入剧情并选择角色、画风和阅读方向，可先预览分镜，也可以直接制作。后台逐格出图、拼版嵌字，按话上架，支持暂停续做、单格重绘和 CBZ 下载。使用已有图库图可跳过对应生图任务。

从绘图台顶部的 **「剧集与漫本创作工坊」** 卡片点击 **「漫画·条漫」 / 「同人志成册」 / 「AI 短剧」**（默认进入「手动分格」模式）即可使用可视化四阶段工业流水线（无需启动 GPU 即可在 **0 CU** 下完成剧本拆镜、网点拼版嵌字与电子书打包）：

| 阶段 | 核心能力与内置工作流 |
| :--- | :--- |
| **① 角色设定 (`Character Bible`)** | 锁定多角色外观锚点 Tag、服装特征与专属人物 LoRA 权重（自动去重合并触发词）；支持一键调用 `doujin-char-turnaround` 生成正/侧/背标准三视图设定表。 |
| **② 剧本拆镜 (`Storyboard Director`)** | 支持 **0 CU 本地结构化规则拆镜**（自动识别角色对白、景别特写与结局高潮节拍）或调用 **LLM Studio** 智能拆解漫画分格、同人志页码与 `9:16` 竖屏短剧镜头表。 |
| **③ 分镜出图 (`Shot Production`)** | 自动隔离各工作流烘焙参数并批量排入队列：双人同框走 `comic-illustrious-regional` 分区注意力防串色、黑白日漫走 `comic-manga-screentone`、单张多格走 `comic-moss-multipanel-hd`、封面走 `doujin-cover-cg`、竖屏短剧走 `drama-vertical-keyframe`。 |
| **④ 拼版成册 & 短剧成片 (`Finalizer`)** | 内置中文字体（`fonts-wqy-microhei`）对白气泡自动排版、半色调网点滤镜（Screentone）、阅读顺序切换（日漫右起 `RTL` / 条漫左起 `LTR`），支持**一键上架至独立「漫画 · 同人志」书架立即开启沉浸阅读**、导出含 `ComicInfo.xml` 元数据的标准 **`.cbz` 漫画书**、**高清条漫长图**，或串联 MiniMax H3 关键帧续写与 `ffmpeg` 拼接导出完整竖屏短剧。 |

---

## 项目续作与阅读

- **项目中心**按作品和章节在当前浏览器自动保存草稿；**角色库**默认保存在工作室服务器（`/api/studio/characters`）跨设备共享，首次打开会自动迁移旧版浏览器本机角色，并在离线或演示模式下回退本机缓存。使用「版本」（`/api/studio/versions`）手动在服务器保存快照，恢复时会创建独立草稿副本。快照记录素材编号，清理原图前请另行备份。演示版的版本仅存于浏览器。
- **分镜与成片**支持实时查看单镜生图进度并按镜头续交未完成的批次，通过可视化缩略图选图，拖动或互换分格与气泡，调整图层、裁切和字号。短剧时间轴可以设置每段的起止秒数、原声音量和字幕，并支持**一键导出 `.srt` 外挂字幕**；烧录内嵌字幕需要带 `drawtext` 的 FFmpeg 及对应语言的字体。
- **成册**按项目和话号分组。每组至少有两张明确编号的图片，且占比达到 75%，才会按从第 1 页开始的连续页码自动上架。缺号、重号或超过 300 页时请手动核对；导出缺页残本前会拦截提醒。修改简介、收藏和封面会保留自动同步，重排页序会切换为手动编排。
- **阅读**可按系列、最近阅读、书签和未读更新筛选。连接同一工作室的设备共享阅读进度、条漫滚动位置和书签（单册最多 30 条）。删除已成册原图前会列出受影响的刊物与页码。工坊和书架均支持单册最多 300 页的 CBZ，导入本应用导出的包可完整恢复话号、刊物类型与条漫/左右翻阅读方向。

## 界面预览

### 深色 & 浅色双主题对比

<table>
  <tr>
    <td width="50%" align="center">
      <img src="docs/screenshots/hero-draw-dark.webp" alt="Drawing Studio 深色主题" />
      <br /><sub><b>深色主题（Dark Mode · 1440×900）</b></sub>
    </td>
    <td width="50%" align="center">
      <img src="docs/screenshots/hero-draw-light.webp" alt="Drawing Studio 浅色主题" />
      <br /><sub><b>浅色主题（Light Mode · 1440×900）</b></sub>
    </td>
  </tr>
</table>

### 桌面端核心工作台

<table>
  <tr>
    <td width="50%" align="center">
      <img src="docs/screenshots/moss-layout-dark.webp" alt="MOSS 可视化坐标排版器" />
      <br /><sub><b>MOSS 可视化 JSON 坐标排版（6 套排版预设）</b></sub>
    </td>
    <td width="50%" align="center">
      <img src="docs/screenshots/llm-studio-dark.webp" alt="LLM Studio Qwen4 与论文去 AI 味工作台" />
      <br /><sub><b>LLM Studio · Qwen4 NInfer + Essay Humanizer v2.0 + OpenAI API</b></sub>
    </td>
  </tr>
  <tr>
    <td width="50%" align="center">
      <img src="docs/screenshots/models-downloader-dark.webp" alt="一键下模直达 Google Drive" />
      <br /><sub><b>一键下模直达 Drive（生图 / 视频 / LLM 套装 + 0 CU 流式上传）</b></sub>
    </td>
    <td width="50%" align="center">
      <img src="docs/screenshots/gallery-dark.webp" alt="三层分级图库与项目文件夹" />
      <br /><sub><b>三层分级图库（项目筛选 + 206 视频流 + 旁车回溯）</b></sub>
    </td>
  </tr>
</table>

<details>
<summary>🖥️ 查看机器与多账号算力调度台截图（Machine Workbench）</summary>
<br />
<p align="center">
  <img src="docs/screenshots/machine-dark.webp" alt="机器与额度工作台" width="100%" />
</p>
</details>

### 移动端响应式视图（390×844）

<table>
  <tr>
    <td width="33%" align="center">
      <img src="docs/screenshots/mobile-draw-dark.webp" alt="手机端绘图工作台" />
      <br /><sub><b>手机端 · 绘图与工作流</b></sub>
    </td>
    <td width="33%" align="center">
      <img src="docs/screenshots/mobile-gallery-dark.webp" alt="手机端分级图库" />
      <br /><sub><b>手机端 · 分级图库</b></sub>
    </td>
    <td width="33%" align="center">
      <img src="docs/screenshots/mobile-llm-dark.webp" alt="手机端 LLM Studio" />
      <br /><sub><b>手机端 · 大模型状态与控台</b></sub>
    </td>
  </tr>
</table>

---

## 快速部署

| 运行环境 | 推荐方式 | 说明 |
| :--- | :--- | :--- |
| **Android 手机** | Release APK 或按 [android/README.md](./android/README.md) 编译 | 一体化内置 Python 3.12 + FastAPI + React + `45` 个内置工作流，开箱免配环境 |
| **Windows 10/11** | 双击 [ops/start-windows.bat](./ops/start-windows.bat) | 自动建 `.venv`、装依赖、合并 `NO_PROXY` 前台托管 `uvicorn`（默认监听 `127.0.0.1:7860`）与自动弹窗 |
| **macOS** | 双击 [ops/start-macos.command](./ops/start-macos.command) | 自动检测 Python 3.10+、装依赖、拉起浏览器控制台 |
| **Linux / VPS** | `docker compose up -d --build` | 单容器常驻（内置 `ffmpeg` 与 `fonts-wqy-microhei` 嵌字字体），默认监听 `127.0.0.1:8790` |
| **Android Termux** | 一行脚本 [ops/termux-oneclick.sh](./ops/termux-oneclick.sh) | 支持 `--lan` 局域网与 Termux:Widget 桌面图标，详见 [ops/README-TERMUX.md](./ops/README-TERMUX.md) |

> **自动内置工作流**：后端启动时自动将仓库预置的 **37 个公开工作流 JSON（含 6 套漫画/同人志/AI 短剧专精工作流）+ 8 个代码原生工作流（共 45 个）** 增量同步至 `data/workflows/`，绝不覆盖用户修改，**无需手动执行导入脚本**。

### Docker VPS 启动示例

```bash
mkdir -p data config/private
chmod 700 config/private
docker compose up -d --build
```

首次启动若未指定 `DRAWING_PASSWORD` 环境变量，随机管理员密码会自动生成于 `data/admin-password`（权限 `0600`）。建议置于 HTTPS 反向代理后并关闭 SSE 缓冲：

```caddyfile
drawing.example.com {
    reverse_proxy 127.0.0.1:8790 {
        flush_interval -1
    }
}
```

### Windows / Termux 一键命令

```powershell
# Windows 本地运行（支持自定义端口与代理，自动保留已有 NO_PROXY）
powershell -ExecutionPolicy Bypass -File ops\start-windows.ps1 -Port 7860 -Proxy http://127.0.0.1:7890
```

```bash
# Android Termux 一行部署
curl -fsSL https://raw.githubusercontent.com/SakurajimMai/drawing-studio/main/ops/termux-oneclick.sh | bash
```

### 配置 Google Colab 与 Google Drive 极简一键授权

登录后进入右上角 **设置 → 账号授权**：
- **全局仅需上传一次 `client_secret.json`**：Google Drive 与所有 Google Colab 多账号槽位自动共享客户端凭证；
- **点开链接即完成登录**：支持本机 `127.0.0.1` 自动回环回调监听与前端自动轮询（点「允许」后 1～2 秒自动绑定为 `0600` 私有凭据，免填 Redirect URI、免粘贴授权码）；
- **远程 VPS 智能引导与免 7 天过期支持**：纯 IP / 云主机访问时自动弹出远程环境智能授权引导（支持 Drive `drive.file` 免回调设备码与 Colab/完整网盘 2 步回调链接粘贴绑定，兼容纯 HTTP 剪贴板）；Drive 切换 **`drive.file` 非敏感权限模式**后可在 GCP 免人工审核发布正式版，彻底告别 Testing 模式 7 天 Token 过期。
- 完整图文指引见 👉 **[docs/OAUTH_SETUP.md · GCP OAuth 一键授权配置指南](./docs/OAUTH_SETUP.md)**。

---

## 算力与性能参考

> 以下数据基于仓库预设配置（`backend/llm_runtime.py` & `backend/cu_accounting.py`）及线上实测整理，实际速率与 Colab 当期分配机型有关；系统会实时采样 `CuLedger` 记录每小时精确耗时与 CU 消耗。

| 场景 / 预设 | 推荐显卡 | 架构 / 量化 | 实测速度 / 上下文 | CU 参考费率 |
| :--- | :--- | :--- | :--- | :--- |
| **Qwen4-35B-A3B 无审核（性价比版）** | `L4 24GB` | NInfer `sm_89` · `Heretic V2 IQ4_XS` + RAM Engram + DFlash2 | **~147 tok/s** · `2 × 256K`（KV `int8`） | `2.73 ~ 4.82 CU/h` |
| **Qwen4-35B-A3B 无审核（满血版）** | `G4 96GB` | NInfer `sm_120a` · `AllowA4 NVFP4` + PLE 驻显 + DFlash2 (`K=7`) | **~432 tok/s** · `12 × 512K`（KV `nvfp4`） | `~12.0 CU/h`（先验） |
| **Essay Humanizer v2.0（4B / 9B 去 AI 味）** | `T4 16GB` / `L4` | `llama.cpp` · 4B GRPO `Q8_0` (`4.61 GB`) / 9B `Q4_K_M` (`5.83 GB`) | `4 × 16K` · 52/52 人工判定 | `~1.96 CU/h` (T4) |
| **Qwen3.8-27B 无审核（通用 GGUF）** | `L4 24GB` / `A100` | `llama.cpp` · Unsloth Dynamic `UD-Q4_K_XL` / `Q5_K_M` / `Q8_0` | `2 × 32K ~ 64K`（可选视觉 mmproj） | `4.82 ~ 11.77 CU/h` |
| **ComfyUI 生图与视频** | `T4 / L4 / A100 / H100 / G4` | MOSS Base & SFT / Krea2 / SDXL / MiniMax H3 / SeedVR2 | 支持双端口 `8188 / 8189` 并发与重任务独占 | 按实际卡型自动追踪 |

---

## 系统架构

```mermaid
flowchart LR
    Client["浏览器 PWA / 移动端<br/>MCP 客户端 · Coding Agent · OpenAI SDK"]
    CP["Drawing Studio 控制面 (FastAPI + SQLite WAL)<br/>• Auth (scrypt + 持久化 Session + ds- API Key)<br/>• Streamable HTTP MCP (/mcp · 93 个工具)<br/>• 任务队列 & 双端口/双引擎隔离调度<br/>• 三层分级图库 & 漫画书架 (512M/256M LRU)<br/>• 模型流式上传器 (8 MiB 有界缓冲)"]
    ColabImg["Google Colab · 生图实例<br/>ComfyUI Workers (:8188 / :8189)<br/>MOSS / SDXL / MiniMax H3 / SeedVR2 / RIFE"]
    ColabLlm["Google Colab · 大模型实例<br/>NInfer / llama-server (:18080)<br/>WS Keep-Alive 池 / SSE Heartbeat / 可选 FRP"]
    Drive["Google Drive (独立存储账号)<br/>DrawingStudio/<br/>├── models/ (14 类标准目录含 llm/)<br/>├── workflows/<br/>└── outputs/projects/<项目名>/"]

    Client <-->|"HTTPS / SSE / /mcp / /v1/* / /comfy/*"| CP
    CP <-->|"Colab Tunnel + Authenticated Jupyter WS"| ColabImg
    CP <-->|"Colab Tunnel + Keep-Alive WS / 分片 Payload"| ColabLlm
    ColabImg <-->|"OAuth Range 并发断点续传 / 原片归档"| Drive
    ColabLlm <-->|"缓存权重读取 / 高速直传 Drive"| Drive
    CP -->|"0 CU 流式 Resumable 上传"| Drive
```

---

## API 与 CLI 使用示例

### MCP 接入

标准 Docker 镜像和安装了 `requirements.txt` 的 Python 3.11+ 服务在 `/mcp`（同时兼容 `/api/mcp`）提供无状态 Streamable HTTP。MCP、原生 API 和 OpenAI 兼容 API 共用 `ds-` 密钥，撤销后下一次请求即失效。Android 内置后端和 Termux 的精简依赖不包含 MCP 服务端。

1. 打开 **设置 → API 密钥与 MCP**，创建密钥或粘贴已有密钥。已保存的密钥只显示前缀，页面关闭后无法再取回原文。
2. 选择客户端（通用 JSON `mcpServers`、Claude Code `.mcp.json`、VS Code `.vscode/mcp.json` 或 Codex `~/.codex/config.toml`），点击 **测试连接**。测试只做握手和工具发现，不申请 GPU。正式地址由当前站点生成，反向代理需要转发 `/mcp` 并保留原始主机名与协议。
3. 复制配置。通用 JSON、Claude Code 和 VS Code 的带密钥配置需要妥善保管，避免提交到仓库。Codex 配置从环境变量 `DRAWING_API_KEY` 读取同一把密钥。

只在同机使用时可以采用下面的本地地址。跨网络接入请使用 HTTPS 或受保护的本地隧道。密钥只通过 `Authorization: Bearer` 请求头传入。

```toml
[mcp_servers.drawing-studio]
url = "http://127.0.0.1:8790/mcp"
bearer_token_env_var = "DRAWING_API_KEY"
```

可以用「查看绘图服务状态并列出工作流」试连。使用 `create_comic` 只保存草稿，`edit_comic_panel` 可绑定图库原图或修改对白，页和格从 1 开始编号。确认后调用 `start_comic`，缺图的格子会提交 GPU 任务。下载 LoRA、提交绘图和制作漫画前请核对存储和算力用量。

<details>
<summary>🧰 查看内置 93 个 MCP 全站业务工具清单（按业务域与权限注解分组）</summary>

> 除管理员改密/会话（`/api/auth/*`）、`ds-` 密钥签发吊销（`/api/keys*`）、Google OAuth 凭据（`/api/oauth/*`）与原始第三方 Token 写入外，Web 端所有八大业务域功能均可通过同一把 `ds-` 密钥在 MCP 中完成，全链路剥离 `local_path` 与明文凭据。

| 业务域 | 工具名称 | 权限注解与能力说明 |
| :--- | :--- | :--- |
| **1. 绘图 GPU 运行时与 CU 账本（9）** | `studio_status` / `list_colab_accounts` / `list_runtime_gpus` / `get_cu_summary` / `get_runtime_logs` / `start_runtime` / `race_runtime_gpus` / `stop_runtime` / `manage_runtime` | `READ` 查询脱敏运行时状态（`account_id` / `race_status` / `winning_account` / `winning_gpu`）、已配置 Colab 账号槽位与占用状态（零邮箱/路径泄露）、可用卡型与余额、分账 CU 账本及脱敏日志；`WRITE`/`EDIT` 支持 `single`/`fallback`/`race` 开机、一键跨账号并发抢 GPU（`race_runtime_gpus`，抢到即停且自动释放并发冗余实例）、关机及 `restart`/`recover`/`reset` |
| **2. 大模型（LLM）运行时与对话（9）** | `llm_status` / `list_llm_presets` / `get_llm_logs` / `update_llm_config` / `start_llm_runtime` / `race_llm_gpus` / `stop_llm_runtime` / `manage_llm_runtime` / `llm_chat` | `READ` 查看 LLM 状态（含多账号竞速状态）、内置预设与推理日志；`EDIT` 安全修改预设/上下文/引擎/竞速策略与目标（严禁读写 `hf_token`/`frp_token`）；`WRITE`/`EDIT` 支持一键跨账号并发抢 LLM GPU（`race_llm_gpus`）、启停或重启复位，并通过 `llm_chat`（强制 `stream=False`）直调 `/v1/chat/completions` |
| **3. 工作流 `ui_schema`、预设与生图任务（13）** | `list_workflows` / `get_workflow` / `save_workflow` / `delete_workflow` / `sync_default_workflows` / `list_seedvr2_catalog` / `list_presets` / `save_preset` / `delete_preset` / `submit_task` / `list_tasks` / `get_task` / `cancel_task` | `get_workflow` 聚合 `ui_schema` 可映射参数与缺失模型诊断；支持工作流与预设 CRUD、同步官方预设、查询 SeedVR2 目录；`submit_task` 支持 `cfg`/`sampler`/`scheduler`/`denoise`/`batch_size`/`auto_trigger_words`/`input_image`/`ref_images`/`keyframes`/`continue_frames`/`upscale`/`custom_params` 全参数生图与视频续拍；`list_tasks`/`get_task` 支持多维过滤与 `cu_cost` 脱敏诊断 |
| **4. 模型库、官方目录、下载与 GPU 同步（11）** | `list_models` / `update_model` / `delete_model` / `scan_drive_models` / `list_model_catalog` / `list_downloads` / `enqueue_model_download` / `manage_model_download` / `sync_models_to_gpu` / `cancel_model_sync` / `clear_model_gpu_cache` | 支持收藏/状态筛选与触发词/推荐权重/Civitai ID 查询、元数据编辑、Drive 扫描、官方目录与一键套装 `packs` 查询、按 `item_id`/`pack_id`/`workflow_id`/URL 入队下载及 `cancel`/`retry`/`delete` 管理、批量预同步至 GPU 与清缓存 |
| **5. Civitai & HuggingFace Hub（13）** | `integrations_status` / `search_civitai` / `resolve_civitai` / `pull_civitai_lora` / `pull_civitai_model` / `upload_civitai_image` / `create_civitai_post` / `publish_civitai_post` / `get_civitai_post` / `search_huggingface` / `resolve_huggingface` / `pull_huggingface_model` / `upload_to_huggingface` | `READ` 脱敏查询 Token 与 HF 镜像状态；`LOOKUP` 在线检索解析 Civitai 全类型模型与 HF 仓库权重；`WRITE`/`PUBLISH` 零盘直拉至 Drive、无损注入 PNG A1111/`Civitai resources` 元数据上传发帖、经 HF HTTP Commit + LFS 上传受控作品或漫画 `.cbz` |
| **6. 图库、项目管理与视频拼接/抽帧（13）** | `list_gallery` / `get_gallery_item` / `update_gallery_item` / `batch_gallery_items` / `delete_gallery_item` / `sync_gallery_drive` / `retry_gallery_archive` / `list_projects` / `create_project` / `rename_project` / `delete_project` / `concat_gallery_videos` / `extract_video_frame` | 多维筛选图库与漫画隔离、查看完整生成参数与下载相对路径、单张/批量改项目/收藏/打标/删除（含 `409` 漫画缺页保护与 `confirm_manga`）、Drive 旁车同步与归档重试、项目文件夹 CRUD、FFmpeg 多段短剧拼接成片入库与首/尾帧提取 |
| **7. 漫画书架与同人志刊物管理（5）** | `list_manga_books` / `get_manga_book` / `save_manga_book` / `update_manga_progress` / `delete_manga_book` | 查看书架与未成册页/建议项目、读取上下话与缺页诊断、新建或更新刊物编排、同步跨设备阅读页码/条漫滚动比例/书签、安全移出书架（可选 `delete_pages`） |
| **8. 四阶段创作工坊与全自动多页漫画（18）** | `list_studio_blueprints` / `list_studio_characters` / `save_studio_character` / `delete_studio_character` / `list_studio_versions` / `get_studio_version` / `save_studio_version` / `delete_studio_version` / `compose_manga_page` / `export_webtoon_strip` / `storyboard` / `create_comic` / `list_comics` / `get_comic` / `start_comic` / `edit_comic_panel` / `pause_comic` / `delete_comic` | 流水线蓝图/拼版模板/气泡画风查询、角色设定圣经 CRUD、工坊版本快照 CRUD、0 CU 半色调网点+气泡单页拼版与条漫长图导出、支持 `use_llm` 与 `characters` 注入的分镜拆解，以及支持单格重绘（1-based `redraw_page`+`redraw_panel`）、章节另存新册（`new_edition_chapter`）、`visual`/`speaker` 分格编辑与作业删除的多页漫画全控 |
| **9. 插件与声明式扩展热重载（2）** | `list_extensions` / `reload_extensions` | 0 路径泄露查看已加载 JSON 扩展清单、Python 插件、Mutator 与加载器映射，并支持免重启在线热重载 `extensions/*.json` |

</details>

### 1. OpenAI SDK 调用 LLM Studio（支持 `/v1/chat/completions` 与 `/v1/responses`）

```python
from openai import OpenAI

client = OpenAI(
    api_key="ds-your-api-key",
    base_url="https://your-domain.example/api/llm/v1",  # 亦兼容统一前缀 /v1
)

resp = client.chat.completions.create(
    model="qwen4-35b-a3b-uncensored",
    messages=[{"role": "user", "content": "用三点概括为什么要在推理引擎中压缩 KV Cache"}],
    stream=True,
)
for chunk in resp:
    delta = chunk.choices[0].delta.content or ""
    print(delta, end="", flush=True)
```

> 同时兼容 `POST /v1/responses`、`POST /v1/responses/input_tokens`、`GET /v1/models/{model_id}`（返回 `capabilities` / `supported_reasoning_efforts` 能力元数据）及单模型占位别名自动兜底重写。

### 2. OpenAI SDK 同步生图与 LoRA / 触发词自动挂载（`/v1/images/generations` & `/v1/images/edits`）

```python
from openai import OpenAI

client = OpenAI(
    api_key="ds-your-api-key",
    base_url="https://your-domain.example/v1",
)

result = client.images.generate(
    model="wai_illustrious_sdxl_v17.safetensors",
    prompt="1girl, ink wash anime editorial illustration, lantern courtyard",
    size="832x1248",
    extra_body={
        "project": "角色设定",
        # 支持文件名简写、"name:weight"、"<lora:name:weight>" 或 {"civitai_version_id": ...}
        "loras": ["anima_hsr_cg.safetensors:0.85"],
        "auto_trigger_words": True,  # 自动从模型库补全已记录的 LoRA 触发词
        "comfy": {
            "workflow_id": "pack-illustrious-seedvr2",
            "steps": 28,
            "cfg": 5.5,
        },
    },
)
```

> **设置 → API 密钥与 MCP** 内置**交互式 API 调用示例生成器**（支持一键切换 `cURL` / `Python` 并自动填入当前创建或粘贴的 `ds-...` 密钥，涵盖 Civitai 拉取、OpenAI `/v1/images/generations` 与原生 `/api/tasks` LoRA 生图）。

### 3. Civitai 一键拉取、异步队列 & 纯标准库 CLI 工具

```bash
export DRAWING_URL="http://127.0.0.1:8790"
export DRAWING_API_KEY="ds-your-api-key"

# 1. 一键解析 Civitai 任意模型链接 / Version ID / AIR URN 并直传 Google Drive
python3 ops/download_models.py --civitai "https://civitai.com/models/123456" --wait
python3 ops/download_models.py --civitai "urn:air:sdxl:lora:civitai:123456@789012" --wait

# 2. 一键按工作流缺模或套装直接下模到 Google Drive（支持断点/镜像/SHA-256 校验）
python3 ops/download_models.py --workflow moss-sft --mode auto --wait
python3 ops/download_models.py --pack qwen4-l4-ninfer --hf-mirror --wait

# 3. 部署 Qwen4 NInfer 或 Essay Humanizer v2.0 并做冒烟测试
python3 ops/deploy_llm.py --preset qwen4-35b-a3b-g4-ninfer --gpu G4 --smoke-test

# 4. 通过 REST 在线拉取 Civitai LoRA 或提交带 LoRA 的异步绘图任务
curl -sS -X POST "$DRAWING_URL/api/civitai/pull" \
  -H "Authorization: Bearer $DRAWING_API_KEY" \
  -H "Content-Type: application/json" \
  -d '{"input": "https://civitai.com/models/123456", "mode": "auto"}'

curl -sS -X POST "$DRAWING_URL/api/tasks" \
  -H "Authorization: Bearer $DRAWING_API_KEY" \
  -H "Content-Type: application/json" \
  -d '{
    "workflow_id": "moss-base",
    "project": "海报合集",
    "prompt": "1girl, dramatic chiaroscuro rim light, painterly illustration",
    "loras": ["moss_oblivion_cgi_v1.safetensors:0.85"],
    "auto_trigger_words": true,
    "width": 896, "height": 1344, "steps": 36, "cfg": 3.2, "shift": 5.0
  }'
```

---

## 模块化架构与插件扩展

前后端采用高内聚领域模块化拆分，并提供**双轨零侵入扩展机制**（升级主仓库不冲突、在线热重载即时生效）：

- **后端领域包**：`backend/routers/`（11 大领域路由模块，含 `/api/manga*` 漫画书架与 `/api/studio/comics*` 全自动多页漫画路由）、`backend/mcp_gateway.py` + `backend/mcp_tools.py` + `backend/mcp_domains/`（无状态 Streamable HTTP MCP 网关与覆盖全站八大业务域的 93 个类型化工具）、`backend/civitai.py` + `backend/civitai_publish.py`（Civitai 全类型检索拉取、A1111/`Civitai resources` PNG 元数据无损注入与官方 MCP 图片上传发帖）、`backend/huggingface.py`（纯 `httpx` HuggingFace Hub 检索/解析/拉取与 HTTP Commit + LFS 受控上传）、`backend/manga.py`（画廊/漫画分离索引、按话连续页码校验与安全 `.cbz` 导入导出）、`backend/workflow_engine/`（`ui_schema` 推导与校验、动态加载器注册表、`WorkflowMutator`、分区注意力与 H3/SeedVR2 编译）、`backend/studio_engine/`（蓝图与拼版版式注册表、拆镜引擎、全自动多页规划与持久化编排 `comic_plan`/`comic_runs`、网点气泡嵌字、`.cbz` 导出）、`backend/extensions.py`（扩展与插件沙箱中心）。
- **前端领域包**：`web/src/domain/`（数据驱动工作流分类注册表与模型同步状态）、`web/src/components/{MangaBookshelf,MangaReader}.jsx` + `web/src/mangaUtils.js`（独立漫画/同人志书架与沉浸式阅读器）、`web/src/components/AgentAccess.jsx` + `web/src/clipboard.js`（统一 API 密钥与 MCP 接入面板及纯 HTTP 剪贴板兼容）、`web/src/components/{draw,pickers,studio}/`（绘图台动态扩展表单、选择器套件、全自动多页 `ComicWorkshop` 与四车间创作工坊）、`web/src/demo/`（可插拔权重路由表离线 Demo）。
- **零代码 JSON 扩展 (`data/extensions/*.json`)**：免改代码注册公开模型目录、一键资源包、第三方 ComfyUI 加载器节点映射、创作工坊蓝图与漫画分格模板，调用 `POST /api/extensions/reload` 即刻热重载。
- **Python 插件沙箱 (`data/plugins/*.py`)**：通过 `register(ctx)` 挂载自定义鉴权 API（`/api/ext/<plugin_id>/*`）、节点图改写器（`WorkflowMutator`）与生命周期钩子，单插件异常自动隔离回滚。
- 完整开发手册与可直接运行的示例见 👉 **[docs/EXTENSIBILITY.md · 模块化架构与插件扩展开发指南](./docs/EXTENSIBILITY.md)**。

---

## 进阶参考与技术细节

<details>
<summary>📦 预置 45 个工作流清单（8 个代码原生 + 37 个开源工作流）</summary>

| 类别 | 数量 | 工作流 ID | 说明 |
| :--- | :---: | :--- | :--- |
| **代码内置基础工作流** | 8 | `sdxl-txt2img` / `sdxl-img2img` / `sdxl-inpaint` / `sdxl-hires` / `esrgan` / `seedvr2` / `video-seedvr2` / `supir` | 自动识别 SDXL Checkpoint 与 MOSS UNET；支持 ESRGAN 与 SeedVR2 单图/视频精修 |
| **漫画 / 同人志 / 短剧专精** | 6 | `comic-illustrious-regional` / `comic-manga-screentone` / `comic-moss-multipanel-hd` / `doujin-char-turnaround` / `doujin-cover-cg` / `drama-vertical-keyframe` | 分区注意力防双人串色、黑白日漫网点线稿、MOSS 2K 多格直出、正侧背三视图设定表、同人志封面 CG 与 9:16 竖屏短剧关键帧 |
| **MOSS Image & 双采** | 3 | `moss-base` / `moss-sft` / `krea2-moss-dual` | MOSS Base (BF16)、MOSS SFT (INT8)、Krea2 Turbo + MOSS 双采 |
| **MOSS Civitai 风格** | 6 | `moss-civitai-3415950` / `3426609` / `3430983` / `3433283` / `3436193` / `3441491` | Oblivion CGI、3D Character Render、2.5D/3D、Blender 3D V2 等公开风格 |
| **Anima / Illustrious** | 6 | `anima-base` / `pack-anima-seedvr2` / `pack-illustrious-seedvr2` / `hsr-style-1852115` / `3066017` / `3069004` | 纯净 `anima-base` 基础 preset 与串联 SeedVR2 精修画风 |
| **MiniMax H3 视频全套** | 16 | `h3-fl2va-keyframes-*` (4) / `h3-fl2va-continue-*` (4) / `h3-studio-*-mystic-v5*` (6) / `h3-full-mystic-v5-*` (2) | 路线 A 关键帧、路线 B 尾段续写、Ref2V；提供 BF16/INT8 与 8 步 Turbo/20 步高画质 |

</details>

<details>
<summary>🗂️ Google Drive 14 类模型标准目录结构（DrawingStudio/models/）</summary>

`backend/drive.py` 标准目录涵盖：`checkpoints/`、`loras/`、`vae/`、`embeddings/`、`controlnet/`、`upscale_models/`、`diffusion_models/`、`text_encoders/`、`clip/`、`clip_vision/`、`seedvr2/`、`latent_upscale_models/`、`vfi_models/` 与 `llm/`：

| Drive 子目录 | 核心权重示例 | 公开来源 |
| :--- | :--- | :--- |
| `diffusion_models/` | `moss_image_base_bf16.safetensors` / `moss_image_sft_int8_convrot.safetensors` / `krea2_turbo_fp8.safetensors` / `anima-base-v1.0.safetensors` | OpenMOSS / Comfy-Org / HF |
| `diffusion_models/` | `minimax_h3_fl2va_*` / `minimax_h3_ref2va_*`（BF16 / pruned INT8） | `Comfy-Org/MiniMax-H3` |
| `checkpoints/` | `wai_illustrious_sdxl_v17.safetensors` / `sd_xl_base_1.0.safetensors` | Civitai / HuggingFace |
| `text_encoders/` | `qwen3.5_9b_int8_convrot.safetensors` / `qwen3vl_32b_minimax_h3_nvfp4_awq.safetensors` / `qwen3vl_4b_fp8_scaled.safetensors` | HuggingFace |
| `vae/` | `flux2-vae.safetensors` / `qwen_image_vae.safetensors` / `minimax_h3_*_vae_*` | HuggingFace |
| `loras/` | `minimax_h3_*_turbo_8step_*`、Civitai MOSS / Anima / Illustrious 系列 LoRA | `lightx2v` / Civitai |
| `seedvr2/` | `seedvr2_ema_7b_sharp_*` / `seedvr2_ema_3b_*` / `ema_vae_fp16.safetensors` | `numz` / `AInVFX` |
| `latent_upscale_models/` | `minimax_h3_latent_upscaler_3d_conv_v1_fp16.safetensors` | HuggingFace |
| `vfi_models/` | `rife49.pth` | `Fannovel16/ComfyUI-Frame-Interpolation` |
| `llm/` | `Qwen4-35B-A3B-*.ninfer` / `Qwen4-Engram-IQ4_NL.ninfer` / `Qwen3.5-*.gguf` / `Qwen3.8-*.gguf` | `SPK1337` / `Gabt123` / `HiggsQi` / `huihui-ai` |

</details>

<details>
<summary>⚙️ 传输内存管控、安全控制与开发测试命令</summary>

- **有界流式下载缓冲**：服务端 `server` 模式通过双阶段环形流队列 + **默认 `8 MiB`（`DEFAULT_UPLOAD_CHUNK_BYTES = 8 * 1024 * 1024`，可通过 `DRAWING_DOWNLOAD_CHUNK_MB` 调整）** 分块传输至 Drive，极低内存与堆碎片占用；URL 校验兼容 Proxy / TUN Fake-IP（`198.18.0.0/15`）同时阻断私网回环与重绑定攻击。
- **鉴权与会话持久化**：除 `/api/health`、`/api/auth/status`、`/api/auth/login` 与 OAuth 回调外，全站 `/api/*`、`/v1/*`、`/comfy/*` 受异步 `scrypt` 认证与持久化 SQLite Session / 可吊销 `ds-...` Key 保护（`/mcp` 与 `/api/mcp` 仅接受 `Bearer ds-...` 密钥并校验同源 `Host`/`Origin` 防跨站调用），登录失败限流触发 HTTP `429 Retry-After`。
- **大请求与流式稳态保护**：LLM 代理超过 4 KB 自动启用 `zlib` 压缩、超过 1.5 MB 自动通过分片写入远端临时文件突破 Jupyter WS 帧限制；长上下文 Prefill 期间每 15s 自动输出 `: keep-alive` SSE 心跳。
- **完整交接文档**：数据库索引、全量接口路由与备份恢复参见 [HANDOVER.md](./HANDOVER.md)。

```bash
# 前端单元测试 & 构建
node --test web/src/*.test.js
cd web && npm ci && npm run build

# 后端单元测试
python3 -m unittest discover -s backend -t . -p "test_*.py" -v
```

</details>

---

## 友情链接 & 开源协议

- **[LINUX DO](https://linux.do/)** — 真诚、友善、团结、专业的新理想型技术社区
- **[ComfyUI](https://github.com/comfyanonymous/ComfyUI)** — 模块化扩散模型节点推理引擎
- **[OpenMOSS](https://github.com/OpenMOSS)** — MOSS Image 开源图像生成生态

本项目基于 **[GNU Affero General Public License v3.0 (AGPL-3.0)](./LICENSE)** 开源发布。任何衍生版本或基于修改版向第三方提供网络服务（Web / SaaS / API）时，均须按 AGPL-3.0 条款公开对应完整源代码，详情参阅 [LICENSE](./LICENSE)。
