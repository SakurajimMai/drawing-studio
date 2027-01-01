<div align="center">

<img src="web/demo-assets/icon-512.png" width="96" height="96" alt="Drawing Studio Logo" />

# Drawing Studio

**ComfyUI Image & Video Studio · Comic / Doujinshi / Short Drama Creative Studio (Full-Auto Multi-Page + 4-Stage Pipeline) · Dedicated Manga Bookshelf & Immersive Reader · Civitai Full-Type Pull & Post Publishing · HuggingFace Hub Pull & Commit/LFS Upload · Private LLM Hosting (Qwen4 NInfer / Essay Humanizer v2.0) · Streamable HTTP MCP Gateway · 1-Click OAuth · Zero-Code Plugin Extensibility**

[简体中文](./README.md) · **English**

[![Repository](https://img.shields.io/badge/GitHub-SakurajimMai%2Fdrawing--studio-6366f1?style=flat-square&logo=github)](https://github.com/SakurajimMai/drawing-studio)
[![Live Preview](https://img.shields.io/badge/Demo-Interactive_Web_Preview-14b8a6.svg?style=flat-square)](https://sakurajimmai.github.io/drawing-studio/)
[![License: AGPL v3](https://img.shields.io/badge/License-AGPL_v3-blue.svg?style=flat-square)](./LICENSE)
[![Workflows](https://img.shields.io/badge/Workflows-45_Built--in_(37_JSON_%2B_8_Native)-0ea5e9.svg?style=flat-square)](#advanced-reference)
[![Platforms](https://img.shields.io/badge/Platform-Android%20%7C%20Windows%20%7C%20macOS%20%7C%20Linux%20%7C%20Termux-10b981.svg?style=flat-square)](#quick-start)

[Architecture & Philosophy](#design-philosophy) · [6 Workbenches](#6-workbenches) · [Creative Studio](#creative-studio-comic--doujinshi--ai-short-drama) · [UI Gallery](#ui-gallery) · [Quick Start](#quick-start) · [MCP & API](#api--cli-examples) · [Extensibility](#modular-architecture--plugin-extensibility)

<br />

<a href="https://sakurajimmai.github.io/drawing-studio/">
  <img src="docs/screenshots/hero-draw-dark.webp" alt="Drawing Studio Draw Workbench (Dark Desktop)" width="100%" />
</a>

> **[Try the Live Interactive Frontend Demo (GitHub Pages)](https://sakurajimmai.github.io/drawing-studio/)** (or `npm run build:demo` locally) — 100% browser-simulated, **zero compute cost**. Explore all **6 workbenches**, **45 built-in workflows**, **Automatic Multi-Page Comics (`Last Train`) & the 4-Stage Creative Studio**, **separated Gallery & Manga/Doujinshi Bookshelf with Immersive Reader**, **Civitai Direct-to-Drive Hub**, **1-Click OAuth Wizard**, **API Keys & MCP Panel**, and **LLM Studio**.

</div>

---

## Design Philosophy

**Keep a lightweight control plane always online on your own machine, store every asset and checkpoint in your own Google Drive, and rent a Google Colab GPU strictly on demand.**

| Principle | How It Works |
| :--- | :--- |
| **Decoupled Compute, Storage & Control** | Lightweight FastAPI + SQLite WAL + React/Vite control plane stays usable even when GPUs are off — manage galleries, pull Civitai LoRAs, or storyboard & typeset comics at **0 CU** cost. Colab and Drive support **separate Google accounts via 1-click link login**. |
| **Full Native ComfyUI + Dual Inference Engines** | Structured forms and dynamic `ui_schema` parameter panels abstract controls (supporting both ComfyUI API Format and LiteGraph JSON), with protected `/comfy/` access anytime. Integrated **LLM Studio** runs `NInfer` and `llama.cpp` on isolated Colab instances. |
| **End-to-End Comic & Drama Pipeline** | Character turnaround bible → 0-CU local / LLM storyboard breakdown → Regional attention anti-bleed & MOSS spatial multi-panel generation → Halftone screentone + speech-bubble typesetting published to the separated Manga Bookshelf / `.cbz` or MiniMax H3 vertical drama splicing → Google Drive archival. |
| **Modular & Zero-Invasion Extensibility** | Single `studio.sqlite3` database shared across the Web UI, Streamable HTTP `/mcp` (93 typed tools covering 100% of studio business domains), and OpenAI-compatible `/v1/*` APIs using the same `ds-` Bearer keys; domain-decoupled packages with hot-reloadable `data/extensions/*.json` manifests and `data/plugins/*.py` sandboxed plugins. |

---

## 6 Workbenches

| Workbench | Highlights |
| :--- | :--- |
| **🎨 Draw & Creative Studio** | SDXL / MOSS Base & SFT / Krea2 / Anima / Illustrious, MiniMax H3 dual-route video (`keyframes` & `continue`), SeedVR2 refinement; integrated **Full-Auto Multi-Page Comic Workshop** & **4-Stage Creative Studio**, recent outputs quick strip, MOSS visual coordinate composer, Markdown batch parser, mask painting, 1-tap LoRA trigger-word pills, and dynamic `ui_schema` custom parameter forms. |
| **⏳ Tasks** | Immutable graph snapshots at submission, server-paginated history, `.part` resumable sync progress on failed/canceled transfers, per-stage timing breakdown, collapsible global floating progress pill, and live SSE updates. |
| **📦 Models & Civitai Hub** | Scans 14 Drive model categories; built-in **Civitai LoRA search, arbitrary URL / Version ID / AIR (`urn:air:...`) resolver & 1-click pull to Google Drive** (`0600` token persistence), plus HuggingFace / `hf-mirror` / URL `8 MiB` bounded zero-disk streaming. |
| **🖼️ Gallery & Manga Bookshelf** | **Artwork, video and manga views**. **Artwork Gallery** (3-tier progressive pipeline: `512×768` thumbnails → `1600px` WebP previews in 512 MB LRU → lossless originals in 256 MB LRU + HTTP `206` video streaming, automatically isolating manga pages/strips by default, with Drive project folders, parameter reuse, pre-delete manga impact checks, frame extraction, video concat & 1-click batch-to-manga packaging) and **Manga & Doujinshi Bookshelf** (auto-materializing completed chapters grouped by project & chapter in contiguous `P01→Pn` order up to `300` pages/volume, full-screen immersive **Manga Reader** with Japanese RTL / LTR / desktop double-page spreads & cover/wide-CG offset / seamless Webtoon scroll, true layout-box zoom, cached page load preservation & bounded fallbacks, cross-device reading progress & bookmark sync, series chapter navigation, uncollected discovery, and roundtrip `ComicInfo.xml` `.cbz` import & export). |
| **🖥️ Machine & Quota** | Hot-swappable multi-account Colab OAuth slots, **concurrent multi-account GPU racing (first-hit-wins with zero ghost billing)**, anti-downgrade GPU queue hunting, `High-RAM` toggle, dual ComfyUI ports (`8188/8189`), and split image/LLM CU consumption tracking. |
| **🧠 LLM Studio** | Dual-engine runner for `NInfer` (`Qwen4-35B-A3B` L4 256K / G4 512K) & `llama.cpp` (`Essay Humanizer v2.0` 4B/9B / `Qwen3.8` GGUF), exposing OpenAI Chat / Completions / Embeddings / Responses APIs with Keep-Alive WS pooling, SSE heartbeats, and optional `frpc`. |

> **📱 Desktop & Mobile Responsive UX**: Mobile devices get a fixed safe-area bottom navigation bar (with live active-task badge and LLM ready indicator), Bottom-Sheet modal drawers, touch-friendly controls, and a unified **Settings → API keys and MCP** center (4 MCP client config formats, 0-CU live connection probe, interactive cURL / Python snippets, and plain-HTTP clipboard compatibility).

---

## Creative Studio (Comic · Doujinshi · AI Short Drama)

**[Automatic multi-page comics](docs/automatic-comics.md)** are available in both the Comic and Doujinshi workshops. Pick a cast, style and reading direction, then preview the storyboard or start production. The server queues missing panels, typesets pages and publishes each finished chapter to the bookshelf. You can pause and resume, replace individual panels with gallery images, redraw one frame, and download a CBZ. Editing dialogue alone reuses the existing artwork.

Launch **Comic · Webtoon**, **Doujinshi Booklet**, or **AI Short Drama** from the **Creative Studio** card at the top of the Draw workbench (opening in **Manual Panels** mode by default) for a guided 4-stage production pipeline (storyboarding, screentone typesetting, and `.cbz` packaging run locally at **0 CU** even while GPUs are off):

| Stage | Capabilities & Dedicated Workflows |
| :--- | :--- |
| **① Character Bible** | Lock multi-character appearance anchor tags, outfit descriptors, and character LoRA weights (with automatic trigger deduplication); generate front/side/back sheets in one click via `doujin-char-turnaround`. |
| **② Storyboard Director** | Choose **0-CU local rule-based breakdown** (extracts dialogue speakers, ECU/shot cues, and ending beats) or **LLM Studio** structured storyboarding for comic panels, doujinshi booklets, and `9:16` vertical drama shots. |
| **③ Shot Production** | Isolates per-workflow baked parameters and queues batch shots: `comic-illustrious-regional` (regional attention preventing two-character color bleed), `comic-manga-screentone`, `comic-moss-multipanel-hd`, `doujin-cover-cg`, and `drama-vertical-keyframe`. |
| **④ Finalizer & Packaging** | Built-in CJK typesetting (`fonts-wqy-microhei`) speech bubbles, halftone screentone filter, RTL/LTR reading order, **1-click publishing to the separated Manga & Doujinshi Bookshelf with instant immersive reading**, export to **`ComicInfo.xml`-compliant `.cbz` archives** or **long webtoon strips**, plus MiniMax H3 keyframe continuation & `ffmpeg` drama splicing. |

---

## Resuming projects and reading

- **Project Center** autosaves drafts by project and chapter in this browser, while the **Character Bible** is persisted on the studio server (`/api/studio/characters`) across devices — automatically migrating legacy browser entries on first open and caching locally for offline or demo use. Use **Versions** (`/api/studio/versions`) to save a server snapshot; restoring creates an independent draft copy. Snapshots reference existing assets by ID, so back up originals before deleting them. Demo snapshots stay in the browser.
- **Production** supports live per-shot generation progress, resuming interrupted shot batches, picking assets via visual thumbnails, dragging or swapping panels and speech bubbles, and adjusting layer order, cropping and font size. The video timeline supports per-clip start, end, original audio volume, subtitles, and **1-click `.srt` subtitle export**; burning in captions requires FFmpeg with `drawtext` and fonts for the target language.
- **Automatic publishing** groups images by project and chapter. At least two images and 75% of the group must have explicit contiguous page numbers starting at 1. Gaps, duplicates, and volumes over 300 pages require review, and exporting incomplete editions triggers a warning guard. Metadata edits preserve sync; changing page order switches to manual editing.
- **Reading** supports series collections, history, bookmarks, and unread updates. Devices connected to the same studio share reading progress, Webtoon scroll offsets, and bookmarks (up to 30 per volume). Deleting a published image previews affected volumes and page slots first. Both the studio and the bookshelf support CBZ volumes of up to 300 pages, and reimporting studio archives preserves chapter labels, edition type, and Webtoon/RTL/LTR reading direction.

## UI Gallery

### Dark & Light Theme Comparison

<table>
  <tr>
    <td width="50%" align="center">
      <img src="docs/screenshots/hero-draw-dark.webp" alt="Drawing Studio Dark Mode" />
      <br /><sub><b>Dark Mode (1440×900)</b></sub>
    </td>
    <td width="50%" align="center">
      <img src="docs/screenshots/hero-draw-light.webp" alt="Drawing Studio Light Mode" />
      <br /><sub><b>Light Mode (1440×900)</b></sub>
    </td>
  </tr>
</table>

### Desktop Workbenches

<table>
  <tr>
    <td width="50%" align="center">
      <img src="docs/screenshots/moss-layout-dark.webp" alt="MOSS Visual Coordinate Layout Editor" />
      <br /><sub><b>MOSS Visual Coordinate Composer (6 Built-in Presets)</b></sub>
    </td>
    <td width="50%" align="center">
      <img src="docs/screenshots/llm-studio-dark.webp" alt="LLM Studio Workbench" />
      <br /><sub><b>LLM Studio · Qwen4 NInfer + Essay Humanizer v2.0 + OpenAI API</b></sub>
    </td>
  </tr>
  <tr>
    <td width="50%" align="center">
      <img src="docs/screenshots/models-downloader-dark.webp" alt="Drive Model Downloader" />
      <br /><sub><b>Direct-to-Drive Model Downloader (Image / Video / LLM Packs)</b></sub>
    </td>
    <td width="50%" align="center">
      <img src="docs/screenshots/gallery-dark.webp" alt="3-Tier Progressive Gallery" />
      <br /><sub><b>3-Tier Progressive Gallery & Drive Project Folders</b></sub>
    </td>
  </tr>
</table>

<details>
<summary>🖥️ View GPU Machine & Multi-Account Scheduler Screenshot</summary>
<br />
<p align="center">
  <img src="docs/screenshots/machine-dark.webp" alt="Machine & Quota Workbench" width="100%" />
</p>
</details>

### Mobile Responsive Views (390×844)

<table>
  <tr>
    <td width="33%" align="center">
      <img src="docs/screenshots/mobile-draw-dark.webp" alt="Mobile Draw Workbench" />
      <br /><sub><b>Mobile · Draw & Workflows</b></sub>
    </td>
    <td width="33%" align="center">
      <img src="docs/screenshots/mobile-gallery-dark.webp" alt="Mobile Gallery" />
      <br /><sub><b>Mobile · Gallery</b></sub>
    </td>
    <td width="33%" align="center">
      <img src="docs/screenshots/mobile-llm-dark.webp" alt="Mobile LLM Studio" />
      <br /><sub><b>Mobile · LLM Studio</b></sub>
    </td>
  </tr>
</table>

---

## Quick Start

| Platform | Recommended Method | Notes |
| :--- | :--- | :--- |
| **Android APK** | Release APK or Docker build ([android/README.md](./android/README.md)) | Self-contained Python 3.12 + FastAPI + React + 45 built-in workflows, zero Termux setup needed |
| **Windows 10/11** | Double-click [ops/start-windows.bat](./ops/start-windows.bat) | Auto-creates `.venv`, installs deps, merges `NO_PROXY`, manages foreground `uvicorn` (`127.0.0.1:7860` by default) & opens browser |
| **macOS** | Double-click [ops/start-macos.command](./ops/start-macos.command) | Auto-detects Python 3.10+, sets up `.venv`, launches local UI |
| **Linux / Docker VPS** | `docker compose up -d --build` | Single container (bundles `ffmpeg` & `fonts-wqy-microhei`) on `127.0.0.1:8790` with `data/` and `config/` mounts |
| **Android Termux** | One-liner [ops/termux-oneclick.sh](./ops/termux-oneclick.sh) | Supports `--lan` sharing & Termux:Widget shortcuts; see [ops/README-TERMUX.md](./ops/README-TERMUX.md) |

> **Built-in Workflows Auto-Synced**: All **37 bundled public workflows (including 6 comic / doujinshi / short-drama workflows) + 8 code-native workflows (45 total)** are automatically synced into `data/workflows/` on startup without overwriting user edits.

### Docker VPS Quick Launch

```bash
mkdir -p data config/private
chmod 700 config/private
docker compose up -d --build
```

An initial random admin password is written to `data/admin-password` (`0600`) unless `DRAWING_PASSWORD` is provided. When placing behind a reverse proxy (Caddy/Nginx), ensure WebSockets pass through and SSE response buffering is disabled:

```caddyfile
drawing.example.com {
    reverse_proxy 127.0.0.1:8790 {
        flush_interval -1
    }
}
```

### Windows & Termux Commands

```powershell
# Windows with custom port and proxy (automatically preserves existing NO_PROXY entries)
powershell -ExecutionPolicy Bypass -File ops\start-windows.ps1 -Port 7860 -Proxy http://127.0.0.1:7890
```

```bash
# Android Termux one-click installer
curl -fsSL https://raw.githubusercontent.com/SakurajimMai/drawing-studio/main/ops/termux-oneclick.sh | bash
```

### 1-Click Google Colab & Google Drive OAuth Authorization

Open **Settings → Account Authorization** in the web UI:
- **Upload `client_secret.json` once globally**: Shared automatically across Google Drive and all multi-account Google Colab slots;
- **1-Click link login**: Ephemeral `127.0.0.1` loopback callback listener + live flow polling complete authorization in 1–2 seconds after clicking "Allow" (zero Redirect URI configuration or manual code copy-pasting on local hosts);
- **Remote VPS Smart Guide & 7-Day Expiry Bypass**: Automatically detects headless IP / cloud deployments to surface a dual-path Remote Smart Guide (callback-free **Device Flow** for Drive `drive.file` or 2-step callback URL paste binding with plain-HTTP clipboard support), plus **`drive.file` non-sensitive scope mode** (publish your GCP app to Production without Google review to permanently avoid 7-day Testing refresh-token expiry).
- Full step-by-step walkthrough: **[docs/OAUTH_SETUP.md](./docs/OAUTH_SETUP.md)**.

---

## GPU Performance & CU Reference

> Figures below come from built-in presets (`backend/llm_runtime.py` & `backend/cu_accounting.py`) and observed Colab runs. Actual throughput and CU burn vary with Colab allocation and are continuously measured per session by `CuLedger`.

| Preset / Workload | Target GPU | Engine & Quantization | Speed / Context Window | Est. CU Burn |
| :--- | :--- | :--- | :--- | :--- |
| **Qwen4-35B-A3B Uncensored (Value)** | `L4 24GB` | NInfer `sm_89` · `Heretic V2 IQ4_XS` + RAM Engram + DFlash2 | **~147 tok/s** · `2 × 256K` (`int8` KV) | `2.73 ~ 4.82 CU/h` |
| **Qwen4-35B-A3B Uncensored (Full)** | `G4 96GB` | NInfer `sm_120a` · `AllowA4 NVFP4` + Resident PLE + DFlash2 (`K=7`) | **~432 tok/s** · `12 × 512K` (`nvfp4` KV) | `~12.0 CU/h` (prior) |
| **Essay Humanizer v2.0 (4B / 9B)** | `T4 16GB` / `L4` | `llama.cpp` · 4B GRPO `Q8_0` (`4.61 GB`) / 9B `Q4_K_M` (`5.83 GB`) | `4 × 16K` · `52/52` human eval | `~1.96 CU/h` (T4) |
| **Qwen3.8-27B Abliterated (GGUF)** | `L4 24GB` / `A100` | `llama.cpp` · Unsloth `UD-Q4_K_XL` / `Q5_K_M` / `Q8_0` | `2 × 32K ~ 64K` (+ optional vision `mmproj`) | `4.82 ~ 11.77 CU/h` |
| **ComfyUI Image & Video** | `T4 / L4 / A100 / H100 / G4` | MOSS Base & SFT / Krea2 / SDXL / MiniMax H3 / SeedVR2 | Dual ports `8188 / 8189` concurrent / exclusive heavy | Live tracked per GPU |

---

## System Architecture

```mermaid
flowchart LR
    Client["Browser PWA / Mobile<br/>MCP Clients · Coding Agents · OpenAI SDK"]
    CP["Drawing Studio Control Plane (FastAPI + SQLite WAL)<br/>• Auth (Async scrypt + Persistent Sessions + ds- Keys)<br/>• Streamable HTTP MCP (/mcp · 93 Typed Tools)<br/>• Task Queue & Dual-Port / Dual-Engine Scheduler<br/>• 3-Tier Gallery & Manga Bookshelf (512M/256M LRU)<br/>• Bounded 8 MiB Streaming Downloader"]
    ColabImg["Google Colab · Image GPU<br/>ComfyUI Workers (:8188 / :8189)<br/>MOSS / SDXL / MiniMax H3 / SeedVR2 / RIFE"]
    ColabLlm["Google Colab · LLM GPU<br/>NInfer / llama-server (:18080)<br/>Keep-Alive WS Pool / SSE Heartbeat / Optional FRP"]
    Drive["Google Drive (Dedicated Storage Account)<br/>DrawingStudio/<br/>├── models/ (14 Folders incl. llm/)<br/>├── workflows/<br/>└── outputs/projects/<Project>/"]

    Client <-->|"HTTPS / SSE / /mcp / /v1/* / /comfy/*"| CP
    CP <-->|"Colab Tunnel + Authenticated Jupyter WS"| ColabImg
    CP <-->|"Colab Tunnel + Keep-Alive WS / Chunked Payloads"| ColabLlm
    ColabImg <-->|"Concurrent HTTP Range Sync / Archival"| Drive
    ColabLlm <-->|"Cached Weights / High-Speed Drive Upload"| Drive
    CP -->|"0 CU Streaming Resumable Upload"| Drive
```

---

## API & CLI Examples

### Connect an MCP client

The standard Docker image and Python 3.11+ installations using `requirements.txt` serve stateless Streamable HTTP at `/mcp` (with `/api/mcp` alias compatibility). MCP, REST, and the OpenAI-compatible API share the same `ds-` key. Revocation takes effect on the next request. The embedded Android and Termux dependency sets omit the MCP server.

1. In **Settings → API keys and MCP**, create a key or paste an existing one. Saved keys display only their prefix. Store a newly issued key before closing the dialog.
2. Select a client (Generic JSON `mcpServers`, Claude Code `.mcp.json`, VS Code `.vscode/mcp.json`, or Codex `~/.codex/config.toml`) and click **Test connection**. The test negotiates the protocol and lists tools without starting a GPU. The URL uses the current origin. Reverse proxies must forward `/mcp` and preserve the original host and scheme.
3. Copy the configuration. Keep JSON files containing keys out of version control. Codex reads the same key from the `DRAWING_API_KEY` environment variable.

Use this example for a local server. Use HTTPS or a protected tunnel for a remote server. Send the key only in the `Authorization: Bearer` header.

```toml
[mcp_servers.drawing-studio]
url = "http://127.0.0.1:8790/mcp"
bearer_token_env_var = "DRAWING_API_KEY"
```

Try asking the client to check the drawing runtime and list workflows. `create_comic` saves a draft. Use `edit_comic_panel` to bind existing artwork or edit dialogue with one-based page and panel numbers. `start_comic` queues GPU tasks for any missing artwork. Check storage and compute costs before requesting downloads or production.

<details>
<summary>🧰 View All 93 Built-in MCP Tools (100% Business Domain Coverage)</summary>

> Excluding high-risk credential/session endpoints (`/api/auth/*`, `/api/keys*`, `/api/oauth/*`, and raw token writes), every capability in the web app is accessible over MCP with the same `ds-` key, stripping all host filesystem paths (`local_path`) and secrets.

| Business Domain | Tool Names | Annotations & Capabilities |
| :--- | :--- | :--- |
| **1. Image GPU Runtime & CU Ledger (9)** | `studio_status`, `list_colab_accounts`, `list_runtime_gpus`, `get_cu_summary`, `get_runtime_logs`, `start_runtime`, `race_runtime_gpus`, `stop_runtime`, `manage_runtime` | `READ` sanitized runtime state (`account_id`, `race_status`, `winning_account`, `winning_gpu`), configured Colab account slots & occupancy (zero email/path leaks), GPU eligibility/balance, split CU ledger, and log tail; `WRITE`/`EDIT` start (`single`/`fallback`/`race`), 1-call multi-account GPU racing (`race_runtime_gpus` — grab-first-and-stop with automatic extra-instance release), stop, and `restart`/`recover`/`reset` |
| **2. Colab LLM Runtime & Chat (9)** | `llm_status`, `list_llm_presets`, `get_llm_logs`, `update_llm_config`, `start_llm_runtime`, `race_llm_gpus`, `stop_llm_runtime`, `manage_llm_runtime`, `llm_chat` | `READ` LLM status (incl. multi-account race status), presets & logs; `EDIT` safe config updates (preset, context window, engine, race targets, thinking/vision toggles — never reading/writing `hf_token`/`frp_token`); `WRITE`/`EDIT` 1-call multi-account LLM GPU racing (`race_llm_gpus`), start/stop/restart/reset LLM GPU, and call non-streaming `llm_chat` (`/v1/chat/completions`, `stream=False`) |
| **3. Workflows (`ui_schema`), Presets & Tasks (13)** | `list_workflows`, `get_workflow`, `save_workflow`, `delete_workflow`, `sync_default_workflows`, `list_seedvr2_catalog`, `list_presets`, `save_preset`, `delete_preset`, `submit_task`, `list_tasks`, `get_task`, `cancel_task` | `get_workflow` aggregates `ui_schema` controls, mappable keys & missing model diagnosis; workflow/preset CRUD, default sync & SeedVR2 catalog; full-parameter `submit_task` (`cfg`, `sampler`, `scheduler`, `denoise`, `batch_size`, `auto_trigger_words`, `input_image`, `ref_images`, `keyframes`, `continue_frames`, `upscale`, `custom_params`), filtered `list_tasks`, diagnostic `get_task` (`cu_cost`) & `cancel_task` |
| **4. Model Registry, Catalog, Downloads & GPU Sync (11)** | `list_models`, `update_model`, `delete_model`, `scan_drive_models`, `list_model_catalog`, `list_downloads`, `enqueue_model_download`, `manage_model_download`, `sync_models_to_gpu`, `cancel_model_sync`, `clear_model_gpu_cache` | Filter models by favorite/status with trigger words & Civitai IDs, edit metadata, scan Drive, browse verified catalog & `packs`, enqueue downloads by `item_id`/`pack_id`/`workflow_id`/URL, `cancel`/`retry`/`delete` jobs, batch-sync to GPU & clear GPU cache |
| **5. Civitai & HuggingFace Hub (13)** | `integrations_status`, `search_civitai`, `resolve_civitai`, `pull_civitai_lora`, `pull_civitai_model`, `upload_civitai_image`, `create_civitai_post`, `publish_civitai_post`, `get_civitai_post`, `search_huggingface`, `resolve_huggingface`, `pull_huggingface_model`, `upload_to_huggingface` | `READ` sanitized token/mirror status; `LOOKUP` Civitai models/posts & HF repos; `WRITE`/`PUBLISH` zero-disk Drive pull, lossless PNG A1111/`Civitai resources` injection + Civitai post publishing, and controlled HF HTTP Commit + LFS uploads |
| **6. Gallery, Projects & Video Post-Processing (13)** | `list_gallery`, `get_gallery_item`, `update_gallery_item`, `batch_gallery_items`, `delete_gallery_item`, `sync_gallery_drive`, `retry_gallery_archive`, `list_projects`, `create_project`, `rename_project`, `delete_project`, `concat_gallery_videos`, `extract_video_frame` | Rich gallery filters & manga isolation, full generation `params` & relative download URL inspection, single/batch project move, favorite, tag & delete (with HTTP `409` manga missing-page guard & `confirm_manga`), Drive sync/archive retry, project CRUD, FFmpeg video splicing & first/last frame extraction |
| **7. Manga & Doujinshi Bookshelf (5)** | `list_manga_books`, `get_manga_book`, `save_manga_book`, `update_manga_progress`, `delete_manga_book` | Browse bookshelf + uncollected pages/suggested projects, inspect sibling chapters & missing slots, create/update volumes, sync reading progress & bookmarks, and remove volumes (`delete_pages` optional) |
| **8. 4-Stage Creative Studio & Multi-Page Comics (18)** | `list_studio_blueprints`, `list_studio_characters`, `save_studio_character`, `delete_studio_character`, `list_studio_versions`, `get_studio_version`, `save_studio_version`, `delete_studio_version`, `compose_manga_page`, `export_webtoon_strip`, `storyboard`, `create_comic`, `list_comics`, `get_comic`, `start_comic`, `edit_comic_panel`, `pause_comic`, `delete_comic` | Blueprints/templates/styles lookup, Character Bible CRUD, studio version snapshot CRUD, 0-CU screentone + speech-bubble page typesetting & webtoon long-strip export, `storyboard` with `use_llm` & `characters`, and full multi-page comic lifecycle (1-based `redraw_page`+`redraw_panel`, `new_edition_chapter`, `visual`/`speaker` panel edits & `delete_comic`) |
| **9. Plugins & Declarative Extensions (2)** | `list_extensions`, `reload_extensions` | Inspect loaded JSON manifests, Python plugins, workflow mutators & loader mappings (host paths stripped), and hot-reload `extensions/*.json` without restart |

</details>

### 1. OpenAI SDK — LLM Studio (`/v1/chat/completions` & `/v1/responses`)

```python
from openai import OpenAI

client = OpenAI(
    api_key="ds-your-api-key",
    base_url="https://your-domain.example/api/llm/v1",  # /v1 also works
)

resp = client.chat.completions.create(
    model="qwen4-35b-a3b-uncensored",
    messages=[{"role": "user", "content": "Summarize why KV-cache quantization helps 256K context."}],
    stream=True,
)
for chunk in resp:
    print(chunk.choices[0].delta.content or "", end="", flush=True)
```

> Also supports `POST /v1/responses`, `POST /v1/responses/input_tokens`, `GET /v1/models/{model_id}` (returning `capabilities`, `supported_parameters`, `supported_reasoning_efforts`), single-model alias fallback rewriting, and safe `reasoning` sanitization across `llama.cpp` and `ninfer`.

### 2. OpenAI SDK — Image Generation & Automatic LoRA / Trigger Mounting (`/v1/images/generations` & `/v1/images/edits`)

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
        "project": "Character Design",
        # Supports "name:weight", "<lora:name:weight>", or {"civitai_version_id": ...}
        "loras": ["anima_hsr_cg.safetensors:0.85"],
        "auto_trigger_words": True,  # Automatically injects recorded LoRA trigger words
        "comfy": {
            "workflow_id": "pack-illustrious-seedvr2",
            "steps": 28,
            "cfg": 5.5,
        },
    },
)
```

> **Settings → API keys and MCP** includes an **interactive cURL & Python API snippet generator** (pre-filled with your active or pasted `ds-...` key across Civitai pull, OpenAI `/v1/images/generations`, and native `/api/tasks` LoRA generation).

### 3. Civitai Direct Pull, Zero-Dependency CLI & Async Task Queue

```bash
export DRAWING_URL="http://127.0.0.1:8790"
export DRAWING_API_KEY="ds-your-api-key"

# 1. Resolve any Civitai URL / Version ID / AIR URN and stream directly to Google Drive
python3 ops/download_models.py --civitai "https://civitai.com/models/123456" --wait
python3 ops/download_models.py --civitai "urn:air:sdxl:lora:civitai:123456@789012" --wait

# 2. Stream missing workflow models or preset packs directly into Google Drive
python3 ops/download_models.py --workflow moss-sft --mode auto --wait
python3 ops/download_models.py --pack qwen4-l4-ninfer --hf-mirror --wait

# 3. Deploy Qwen4 NInfer or Essay Humanizer v2.0 + run smoke test
python3 ops/deploy_llm.py --preset qwen4-35b-a3b-g4-ninfer --gpu G4 --smoke-test

# 4. Pull a Civitai LoRA or enqueue a LoRA-enabled task via REST
curl -sS -X POST "$DRAWING_URL/api/civitai/pull" \
  -H "Authorization: Bearer $DRAWING_API_KEY" \
  -H "Content-Type: application/json" \
  -d '{"input": "https://civitai.com/models/123456", "mode": "auto"}'

curl -sS -X POST "$DRAWING_URL/api/tasks" \
  -H "Authorization: Bearer $DRAWING_API_KEY" \
  -H "Content-Type: application/json" \
  -d '{
    "workflow_id": "moss-base",
    "project": "Poster Collection",
    "prompt": "1girl, dramatic chiaroscuro rim light, painterly illustration",
    "loras": ["moss_oblivion_cgi_v1.safetensors:0.85"],
    "auto_trigger_words": true,
    "width": 896, "height": 1344, "steps": 36, "cfg": 3.2, "shift": 5.0
  }'
```

---

## Modular Architecture & Plugin Extensibility

Drawing Studio is organized into domain-focused packages with a **dual-track, zero-core-invasion extension engine**:

- **Backend Domain Packages**: `backend/routers/` (11 domain route modules incl. `/api/manga*` & `/api/studio/comics*`), `backend/mcp_gateway.py` + `backend/mcp_tools.py` + `backend/mcp_domains/` (stateless Streamable HTTP MCP gateway & 93 typed tools across all 8 studio business domains), `backend/civitai.py` + `backend/civitai_publish.py` (full-type Civitai search/pull, lossless A1111/`Civitai resources` PNG chunk injection & official Civitai MCP image upload/post publishing), `backend/huggingface.py` (pure-`httpx` HuggingFace Hub search/resolve/pull & controlled HTTP Commit + LFS uploader), `backend/manga.py` (gallery/manga separation, chapter-contiguous publishing & safe `.cbz` import/export), `backend/workflow_engine/` (`ui_schema` inference & coercion, dynamic loader registry, `WorkflowMutator`, regional attention & H3/SeedVR2 compilers), `backend/studio_engine/` (blueprint & page-template registries, storyboarder, `comic_plan`/`comic_runs` multi-page automation, screentone/bubble compositor, `.cbz` exporter), and `backend/extensions.py`.
- **Frontend Domain Packages**: `web/src/domain/` (priority-weighted workflow category registry & sync state), `web/src/components/{MangaBookshelf,MangaReader}.jsx` + `web/src/mangaUtils.js` (dedicated Manga & Doujinshi Bookshelf and immersive reader), `web/src/components/AgentAccess.jsx` + `web/src/clipboard.js` (unified API keys & MCP access panel with plain-HTTP clipboard fallback), `web/src/components/{draw,pickers,studio}/` (dynamic custom parameter panel, pickers, full-auto `ComicWorkshop` & 4-stage Creative Studio), and `web/src/demo/` (pluggable client router).
- **Zero-Code JSON Manifests (`data/extensions/*.json`)**: Register catalog models, download packs, third-party ComfyUI loader node mappings, Creative Studio blueprints, and comic page templates — hot-reloadable anytime via `POST /api/extensions/reload`.
- **Sandboxed Python Plugins (`data/plugins/*.py`)**: Mount authenticated FastAPI sub-routers (`/api/ext/<plugin_id>/*`), `WorkflowMutator` graph hooks, and lifecycle listeners via `register(ctx)` with automatic fault isolation and rollback.
- Full developer guide & runnable templates: **[docs/EXTENSIBILITY.md](./docs/EXTENSIBILITY.md)**.

---

## Advanced Reference

<details>
<summary>📦 45 Built-in Workflows (8 Code-Native + 37 Public Bundled Graphs)</summary>

| Category | Count | Workflow IDs | Purpose |
| :--- | :---: | :--- | :--- |
| **Core Built-ins** | 8 | `sdxl-txt2img`, `sdxl-img2img`, `sdxl-inpaint`, `sdxl-hires`, `esrgan`, `seedvr2`, `video-seedvr2`, `supir` | Auto-detects SDXL Checkpoints & MOSS UNETs; includes ESRGAN & SeedVR2 image/video refiner graphs |
| **Comic / Doujin / Short Drama** | 6 | `comic-illustrious-regional`, `comic-manga-screentone`, `comic-moss-multipanel-hd`, `doujin-char-turnaround`, `doujin-cover-cg`, `drama-vertical-keyframe` | Regional attention anti-color-bleed, B&W manga screentone lineart, MOSS 2K multi-panel, character turnaround sheet, doujin cover CG & 9:16 vertical drama keyframes |
| **MOSS Image & Dual-Sample** | 3 | `moss-base`, `moss-sft`, `krea2-moss-dual` | MOSS Base (BF16), MOSS SFT (INT8), Krea2 Turbo + MOSS dual sampling |
| **MOSS Civitai Styles** | 6 | `moss-civitai-3415950`, `3426609`, `3430983`, `3433283`, `3436193`, `3441491` | Oblivion CGI, 3D Character Render, 2.5D/3D, Blender 3D V2 |
| **Anima / Illustrious** | 6 | `anima-base`, `pack-anima-seedvr2`, `pack-illustrious-seedvr2`, `hsr-style-1852115`, `3066017`, `3069004` | Clean `anima-base` preset + SeedVR2 refinement chains |
| **MiniMax H3 Video Suite** | 16 | `h3-fl2va-keyframes-*` (4), `h3-fl2va-continue-*` (4), `h3-studio-*-mystic-v5*` (6), `h3-full-mystic-v5-*` (2) | Route A multi-keyframe & Route B tail continuation across BF16/INT8 & 8-step Turbo/20-step HQ |

</details>

<details>
<summary>🗂️ Google Drive 14-Folder Layout (DrawingStudio/models/)</summary>

`backend/drive.py` indexes 14 standardized folders (`checkpoints/`, `loras/`, `vae/`, `embeddings/`, `controlnet/`, `upscale_models/`, `diffusion_models/`, `text_encoders/`, `clip/`, `clip_vision/`, `seedvr2/`, `latent_upscale_models/`, `vfi_models/`, `llm/`):

| Subdirectory | Example Weights | Public Sources |
| :--- | :--- | :--- |
| `diffusion_models/` | `moss_image_base_bf16.safetensors`, `moss_image_sft_int8_convrot.safetensors`, `krea2_turbo_fp8.safetensors`, `anima-base-v1.0.safetensors` | OpenMOSS / Comfy-Org / HF |
| `diffusion_models/` | `minimax_h3_fl2va_*`, `minimax_h3_ref2va_*` (BF16 / INT8) | `Comfy-Org/MiniMax-H3` |
| `checkpoints/` | `wai_illustrious_sdxl_v17.safetensors`, `sd_xl_base_1.0.safetensors` | Civitai / HuggingFace |
| `text_encoders/` | `qwen3.5_9b_int8_convrot.safetensors`, `qwen3vl_32b_minimax_h3_nvfp4_awq.safetensors`, `qwen3vl_4b_fp8_scaled.safetensors` | HuggingFace |
| `vae/` | `flux2-vae.safetensors`, `qwen_image_vae.safetensors`, `minimax_h3_*_vae_*` | HuggingFace |
| `loras/` | `minimax_h3_*_turbo_8step_*`, Civitai MOSS / Anima / Illustrious LoRAs | `lightx2v` / Civitai |
| `seedvr2/` | `seedvr2_ema_7b_sharp_*`, `seedvr2_ema_3b_*`, `ema_vae_fp16.safetensors` | `numz` / `AInVFX` |
| `latent_upscale_models/` | `minimax_h3_latent_upscaler_3d_conv_v1_fp16.safetensors` | HuggingFace |
| `vfi_models/` | `rife49.pth` | `Fannovel16/ComfyUI-Frame-Interpolation` |
| `llm/` | `Qwen4-35B-A3B-*.ninfer`, `Qwen4-Engram-IQ4_NL.ninfer`, `Qwen3.5-*.gguf`, `Qwen3.8-*.gguf` | `SPK1337` / `Gabt123` / `HiggsQi` / `huihui-ai` |

</details>

<details>
<summary>⚙️ Streaming Buffers, Security & Development Tests</summary>

- **Bounded Streaming Downloads (`8 MiB`)**: Server-side transfers stream via a bounded chunk queue (`DEFAULT_UPLOAD_CHUNK_BYTES = 8 * 1024 * 1024`, configurable via `DRAWING_DOWNLOAD_CHUNK_MB`), preventing heap fragmentation and memory growth on constrained hosts. URL validation supports TUN/Fake-IP proxies (`198.18.0.0/15`) while blocking SSRF to private loopback/RFC1918 targets.
- **Persistent Sessions & Async Auth**: All `/api/*`, `/v1/*`, and `/comfy/*` endpoints (except `/api/health`, `/api/auth/status`, `/api/auth/login`, and OAuth callbacks) require SQLite-persisted session cookies (`scrypt` hashed off the event loop) or revocable `ds-...` keys, while `/mcp` and `/api/mcp` require `Bearer ds-...` keys exclusively and verify same-origin `Host`/`Origin` headers; login brute-force attempts trigger `429 Retry-After` throttling.
- **Transport Resilience**: LLM proxy payloads compress automatically via `zlib` (`>= 4 KiB`) and stage via chunked temp files above `1.5 MB` to stay well inside Jupyter/Tornado WS limits; SSE keep-alive heartbeats (`: keep-alive`) run every `15s` during long prefill pauses.
- **Full Handover Reference**: See [HANDOVER.md](./HANDOVER.md) for route tables, SQLite schemas, and backup workflows.

```bash
# Frontend tests & production build
node --test web/src/*.test.js
cd web && npm ci && npm run build

# Backend unit & regression suite
python3 -m unittest discover -s backend -t . -p "test_*.py" -v
```

</details>

---

## Community & License

- **[LINUX DO](https://linux.do/)** — Sincere, friendly, united, and professional tech community
- **[ComfyUI](https://github.com/comfyanonymous/ComfyUI)** — Modular diffusion inference node engine
- **[OpenMOSS](https://github.com/OpenMOSS)** — Open MOSS Image generation ecosystem

Released under the **[GNU Affero General Public License v3.0 (AGPL-3.0)](./LICENSE)**. Modified versions distributed or exposed as a network service (Web / SaaS / API) must release corresponding complete source code under AGPL-3.0. See [LICENSE](./LICENSE) for details.
