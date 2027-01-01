# Drawing Studio (`v1.1.2+` 模块化增强版) 源码与架构交接文档

本文档面向接手维护、二次开发或独立部署 **Drawing Studio** 的工程师，基于 `v1.1.2` 模块化与漫剧工坊增强版源码编写，所有路由、字段、模块职责、工作流清单（**45 个内置工作流 = 37 个公开工作流 JSON + 8 个代码原生工作流**）与约束条件均与当前源码逐一对应。

---

## 1. 版本基线与演进历史

- **源码基线版本**：`1.1.2`（`backend/main.py` 中的 `FastAPI(..., version='1.1.2')`、`GET /api/health` 返回 `{"ok": true, "version": "1.1.2"}`、`web/package.json` 版本号 `1.1.2`、`android/app/build.gradle` `versionName "1.1.2"`）。
- **`1.1.2+` 最新增量升级（Streamable HTTP MCP 网关、全自动多页漫画流水线、跨设备角色/版本/阅读同步与书架成品保护）**：
  - **跨账号并发抢 GPU 竞速（Multi-Account GPU Race：抢到即停 + 零幽灵双开计费）**：在 [backend/runtime.py](./backend/runtime.py) `ColabRuntimeBase` 与 [backend/llm_runtime.py](./backend/llm_runtime.py) 新增 `gpu_strategy="race"`、`normalize_race_targets` 与 `_allocate_colab_race` 并发竞速引擎（支持 2~8 个不同已授权 Colab 账号并发争抢各自目标 GPU，如账号 1 抢 `A100`、账号 2 抢 `G4`，严禁同账号重复多路防 `429`；内置 `winner_lock` 原子夺冠、单路失败隔离、并发同时命中时在独立屏蔽任务中调用带 `account_id` 的 `_unassign_endpoint` 自动释放落败实例、在途 `POST /tun/m/assign` 被取消后的远端对账清理，以及 `stop()`/`reset()` 遍历 `race_baselines` 多账号兜底回收）；新增只读脱敏路由 `GET /api/runtime/accounts`（仅返回 `id`/`label`/`configured`/`active` 与双运行时占用，零邮箱与零宿主机路径泄露）及 MCP 工具 `list_colab_accounts`、`race_runtime_gpus`、`race_llm_gpus`；前端 [Machine.jsx](./web/src/pages/Machine.jsx)、[LlmStudio.jsx](./web/src/pages/LlmStudio.jsx) 与 [RaceOrchestrator.jsx](./web/src/components/RaceOrchestrator.jsx) 提供多账号并发抢卡编排与各路实时状态卡片；
  - **无状态 Streamable HTTP MCP 网关、全站八大业务域 93 个工具 100% 覆盖、Civitai 全类型拉取/发帖、HuggingFace Hub 全链路与统一「API 密钥与 MCP」面板**：新增 [backend/mcp_gateway.py](./backend/mcp_gateway.py)、[backend/mcp_tools.py](./backend/mcp_tools.py)、[backend/mcp_domains/](./backend/mcp_domains/)、[backend/civitai_publish.py](./backend/civitai_publish.py)、[backend/huggingface.py](./backend/huggingface.py)、[web/src/components/AgentAccess.jsx](./web/src/components/AgentAccess.jsx)、[web/src/agentAccess.js](./web/src/agentAccess.js) 与 [web/src/clipboard.js](./web/src/clipboard.js)；在 `/mcp` 与 `/api/mcp` 暴露 **93 个类型化 MCP 工具**（共用 `ds-...` API 密钥鉴权、拒绝浏览器 `drawing_session` Cookie 防跨站调用并校验同源 `Host`/`Origin`，内部经 `httpx.ASGITransport` 零网络开销直调 ASGI 路由并基于静态错误码白名单脱敏上游报错；Python 3.11+ 安装 `mcp>=2.4.1,<3` 自动启用，Android/Termux 精简环境按 `has_mcp_sdk()` 延迟导入自动降级为 `503` 且 `GET /api/settings` 暴露 `mcp_available: false`）：完整覆盖绘图 GPU 运行时与 CU 账本（含多账号并发抢卡）、Colab LLM 运行时与 `llm_chat` 对话推理（含多账号并发抢卡）、工作流 `ui_schema` 缺模诊断/预设/全参数任务队列、模型库/官方目录/下载队列/GPU 预同步、Civitai 全类型检索拉取与无损 PNG 元数据发帖、HuggingFace Hub 检索拉取与 HTTP Commit + LFS 受控上传、图库详情/批处理（含 `409` 漫画缺页保护）/项目管理/FFmpeg 视频拼接抽帧、漫画书架与跨设备阅读进度、四阶段创作工坊（蓝图/角色圣经/版本快照/网点气泡拼版/条漫长图/多页漫画全控）及扩展热重载（严禁暴露鉴权改密、API Key 签发吊销、OAuth 凭据与原始 Token 写入，全链路零 `local_path` 与零明文凭据泄露）；设置页整合「API 密钥与 MCP」中心（支持 4 类客户端配置生成、0 CU 在线握手测试、含 Civitai 发帖与 HF 上传的交互式 `cURL`/`Python` 示例及纯 HTTP 剪贴板回退）；
  - **全自动多页漫画流水线（`ComicWorkshop`）**：新增 [backend/routers/comic_routes.py](./backend/routers/comic_routes.py)（`/api/studio/comics*`）、[backend/studio_engine/comic_plan.py](./backend/studio_engine/comic_plan.py)、[backend/studio_engine/comic_runs.py](./backend/studio_engine/comic_runs.py)、[web/src/components/studio/ComicWorkshop.jsx](./web/src/components/studio/ComicWorkshop.jsx)、[web/src/components/studio/ComicPage.jsx](./web/src/components/studio/ComicPage.jsx)、[web/src/components/studio/useComicJob.js](./web/src/components/studio/useComicJob.js)、[web/src/demo/comicRoutes.js](./web/src/demo/comicRoutes.js) 与使用文档 [docs/automatic-comics.md](./docs/automatic-comics.md)；支持最多 `300` 页 / `100,000` 字剧本自动分话分页、可选 LLM 导演按页增强提示词与对白、SQLite `studio_comics` 持久化作业与乐观锁 `revision` 并发保护、后台逐格生图与拼版自动上架书架、暂停续做、单格重绘、手工改序后「另存新册（`new_edition`）」、服务重启 `comic_runs.restore()` 自动恢复，以及内置《准点》7 格原创 WebP 演示分格；
  - **创作工坊跨设备角色库、版本快照、可视化排版与短剧 `.SRT` 字幕**：在 [backend/creative_studio.py](./backend/creative_studio.py) 新增服务端角色库（`GET/POST/PATCH/DELETE /api/studio/characters*`，SQLite `studio_characters`，支持旧版浏览器 `localStorage` 角色自动批量迁移与离线本地缓存回退）和项目版本快照（`GET/POST/DELETE /api/studio/versions*`，SQLite `studio_versions`，单快照上限 `2 MB`），单册拼版导出上限 `MAX_BOOKLET_PAGES` 统一提升至 `300` 页；前端新增 [ProjectCenter.jsx](./web/src/components/studio/ProjectCenter.jsx) + [projectDrafts.js](./web/src/components/studio/projectDrafts.js)（按作品+章节保存草稿与固定镜头 ID）、[AssetThumbPicker.jsx](./web/src/components/studio/AssetThumbPicker.jsx)（可搜索翻页缩略图选图）、[PageLayoutEditor.jsx](./web/src/components/studio/PageLayoutEditor.jsx)（分格与对白气泡拖拽/互换/图层/字号可视化编辑）、[DrawRecentStrip.jsx](./web/src/components/draw/DrawRecentStrip.jsx)（绘图台最近产出快捷条）、分镜实时 SSE 进度与中断批次按镜续交，以及 [DramaVideoFinalizer.jsx](./web/src/components/studio/DramaVideoFinalizer.jsx) 分片段裁剪/原声音量/字幕时间轴与一键 `.SRT` 字幕导出；
  - **漫画书架成品完整性保护、跨设备阅读同步与远程 OAuth 智能引导**：[backend/manga.py](./backend/manga.py) 按「项目 + 话号」分组并校验从 `P01` 连续编号（至少 2 张且显式页码占比 ≥75%）后自动成册，修改简介/收藏/封面保留自动同步而重排页序切换手动编排；新增画廊删图前刊物缺页影响预检（`POST /api/gallery/delete-impact` 与 `confirm_manga` `409` 保护）与残本 CBZ 导出拦截（`GET /api/manga/{book_id}/cbz?allow_incomplete=false` 缺页/异常返回 `409`）；`ComicInfo.xml` 往返完整保留话号、刊物类型与条漫/左右翻阅读方向；新增服务端跨设备阅读进度与书签同步（`PUT/POST /api/manga/{book_id}/progress`，SQLite `reading_progress`，支持条漫 `scroll_ratio` 与单册最多 `30` 条书签）、系列目录/未读更新筛选、阅读器已缓存页面保活与有界回退；[OAuthPanel.jsx](./web/src/components/OAuthPanel.jsx) 新增远程 IP 访问自动识别（`deployment_hint`）与双路径智能授权引导。
- **`1.1.2` 全栈模块化与六大核心升级（画廊/漫画分离书架与沉浸式阅读器、漫剧创作工坊、Civitai 在线中心、极简一键 OAuth、响应式 UI、插件扩展体系）**：
  - **画廊与漫画/同人志分离书架及全屏沉浸式漫画阅读器**：新增 [backend/manga.py](./backend/manga.py)、[backend/routers/manga_routes.py](./backend/routers/manga_routes.py)、[web/src/components/MangaBookshelf.jsx](./web/src/components/MangaBookshelf.jsx)、[web/src/components/MangaReader.jsx](./web/src/components/MangaReader.jsx)、[web/src/mangaUtils.js](./web/src/mangaUtils.js) 与 [web/src/manga-reader.css](./web/src/manga-reader.css)，在 [Gallery.jsx](./web/src/pages/Gallery.jsx) 实现顶栏双视图隔离（「画廊 · 插画与视频」默认开启 `exclude_manga=true` 并读取基于 `gallery_index.is_manga` 二级索引的 `gallery_only` 项目统计，自动隔离带页码元数据 `params.page` / 拼版原稿 / 已归入书架的漫画页，同时支持 `hide_pages_in_gallery=false` 双向显隐与画廊多选一键编入漫画刊物；「漫画 · 章节与同人志」独立管理单册最高 `300` 页的漫画章节、同人志与条漫长卷，自动将带显式页码的已完成多页项目按 `P01→Pn` 智能页序同步上架并以第 1 页作为封面）；内置全屏沉浸式阅读器（支持日漫右翻 `rtl` / 国漫左翻 `ltr` / 宽屏双页跨页与首页独立封面及横版跨页 CG 自动识别 / 条漫竖屏无缝卷轴 `webtoon`、真实布局尺寸无裁剪缩放与双指捏合/拖拽平移、触控三区点按与左右滑屏翻页、`localStorage` 阅读进度记忆、兼容中文数字话数的同系列/同项目 `prev_book` / `next_book` 上下话直跳、护眼底色切换）、未成册漫画项目与散页智能发现、安全 `.cbz` 导入（含防 XXE 的 `ComicInfo.xml` 解析、防路径穿越与 `200 MB` / 单页 `40 MB` 解压炸弹限制及自然序页码排序）与自动回源 Drive 的标准 `.cbz` 导出，并与创作工坊 [FinalizerPanel.jsx](./web/src/components/studio/FinalizerPanel.jsx) 一键上架阅读及桌面/移动端筛选工具栏防竖排折行样式打通；
  - **Google Drive & Google Colab 极简一键授权链接登录**：重构 [backend/oauth_flow.py](./backend/oauth_flow.py)、[backend/routers/oauth_routes.py](./backend/routers/oauth_routes.py) 与 [web/src/components/OAuthPanel.jsx](./web/src/components/OAuthPanel.jsx)，支持**全局共享客户端凭证**（`POST /api/oauth/client`，仅需导入一次 `client_secret.json` 即可在 Drive 与多 Colab 账号间共用）、**`127.0.0.1` 临时回环回调监听**与前端流状态自动轮询（`GET /api/oauth/flows/{flow_id}`）、远程无域名剪贴板一键绑定、免回调设备码登录（Device Flow）以及免 7 天过期/免 Google 审核发布正式版的 `drive.file` 非敏感权限模式（详见 [docs/OAUTH_SETUP.md](./docs/OAUTH_SETUP.md)）；
  - **Civitai LoRA 在线搜索与一键直拉 Drive + 生图 API 增强**：新增 [backend/civitai.py](./backend/civitai.py)、[web/src/components/CivitaiPanel.jsx](./web/src/components/CivitaiPanel.jsx) 与 [web/src/civitaiHelpers.js](./web/src/civitaiHelpers.js)，支持关键词/类型/底模家族/排序/NSFW 在线检索（`GET /api/civitai/search`）、任意模型页 URL / Version ID / AIR URN（`urn:air:...`）智能解析（`POST /api/civitai/resolve`）与一键流式拉取至 Google Drive（`POST /api/civitai/pull`，自动记录触发词与底模家族），Civitai Token 以 `0600` 权限安全持久化；同时增强 `GET /api/loras`、`GET /v1/models`、`POST /v1/images/generations`、`POST /v1/images/edits`、`POST /api/tasks`（支持 `"name:0.8"`、`"<lora:name:0.8>"`、`{"civitai_version_id": ...}` 简写与 `auto_trigger_words` 触发词自动补全）及 [ops/download_models.py](./ops/download_models.py) `--civitai` CLI；
  - **全站桌面端与移动端 UI 响应式升级**：新增 [web/src/civitai-mobile.css](./web/src/civitai-mobile.css)，配备移动端底部固定安全区主导航（含运行中任务数角标与 LLM 在线呼吸灯）、Bottom-Sheet 抽屉弹窗、44px+ 触控热区适配、绘图页 LoRA 触发词胶囊一键插入（兼容普通文本与 MOSS 坐标 JSON），以及 [Settings.jsx](./web/src/pages/Settings.jsx) 内置交互式 `cURL` / `Python` API 调用示例生成器；
  - **漫画、同人志、AI 短剧 6 套专精工作流与四阶段可视化「创作工坊」**：新增 6 套公开工作流（`comic-illustrious-regional`、`comic-manga-screentone`、`comic-moss-multipanel-hd`、`doujin-char-turnaround`、`doujin-cover-cg`、`drama-vertical-keyframe`，总计 **37 个公开工作流 + 8 个代码原生 = 45 个内置工作流**），以及 [backend/creative_studio.py](./backend/creative_studio.py)、[backend/studio_engine/](./backend/studio_engine/)、[web/src/components/CreativeStudioModal.jsx](./web/src/components/CreativeStudioModal.jsx)、[web/src/components/studio/](./web/src/components/studio/) 与 [web/src/creativeStudio.js](./web/src/creativeStudio.js)，打通「角色设定锁定 & 三视图 → 0 CU 本地 / LLM 剧本拆镜 → 分区防串色 / MOSS 批量出图 → 半色调网点 + 中文字体（`fonts-wqy-microhei`）对白气泡拼版导出 `ComicInfo.xml` 标准 `.cbz` / 条漫长图 / H3 短剧拼接」完整闭环；
  - **全栈代码去重、领域模块化拆分与插件/JSON 热扩展体系**：将后端核心大文件拆分为 [backend/routers/](./backend/routers/)（11 大领域路由，含 `manga_routes.py` 与 `comic_routes.py`）、[backend/workflow_engine/](./backend/workflow_engine/)、[backend/studio_engine/](./backend/studio_engine/)，前端拆分为 [web/src/domain/](./web/src/domain/)、[web/src/components/draw/](./web/src/components/draw/)、[web/src/components/pickers/](./web/src/components/pickers/)、[web/src/components/studio/](./web/src/components/studio/)、[web/src/demo/](./web/src/demo/)；新增 [backend/extensions.py](./backend/extensions.py) 支持 `data/extensions/*.json` 零代码声明式在线热重载（`POST /api/extensions/reload`）、`data/plugins/*.py` 异常隔离沙箱插件、工作流 `ui_schema` 自动参数面板（`WorkflowCustomParamsPanel.jsx`）及开发手册 [docs/EXTENSIBILITY.md](./docs/EXTENSIBILITY.md)。
- **`1.1.1` → `1.1.2` 核心变更（OpenAI Responses API、LLM 传输硬化与 Issues #17–#20）**：
  - 支持 OpenAI `POST /v1/responses`、`POST /v1/responses/input_tokens`、`GET /v1/models/{model_id}` 能力元数据（`capabilities` / `supported_reasoning_efforts`）与单模型别名自动兜底重写；
  - LLM 代理大请求自动 `zlib` 压缩（`>= 4 KiB`）与 `> 1.5 MB` 远端临时文件分片写入、长上下文 Prefill 期间每 15s 输出 `: keep-alive` SSE 心跳；
  - SQLite 持久化会话（`sessions` 表）与异步 `scrypt` 认证下放线程池，避免事件循环阻塞。
- **`1.1.0` → `1.1.1` 核心变更（内存泄漏修复、PR #13 & Issues #10–#16）**：
  - **流式上传有界内存重构 + Fake-IP / 代理 DNS 修复（Issue #16）**：[backend/model_downloader.py](./backend/model_downloader.py) 将默认分片调为 8 MiB（`DRAWING_DOWNLOAD_CHUNK_MB` `[1, 32]` MiB）、单次预分配 `bytearray`/`memoryview` 复用缓冲区 + `_iter_memoryview_slices` 流式 PUT + 持久化 `httpx.AsyncClient` / `requests.Session` + `_trim_process_memory()`，彻底消除多 GB 上传期间原生堆碎片暴涨；同时在设置代理或 `resolve_dns=False` 时跳过本地 DNS 校验，放行域名解析到 `198.18.0.0/15`（TUN Fake-IP）并保留字面私有 IP 拦截；
  - **PR #13 & NInfer 架构校验 & LLM Keep-Alive WebSocket 池（Issues #11.1 / #14 / #15）**：同步 `SPK1337` 新文件名与 SHA-256（含自动迁移），新增 `validate_ninfer_gpu_compatibility()` 阻止架构错配；[backend/llm_runtime.py](./backend/llm_runtime.py) 将内核 HTTP 操作移出 `_proxy_pool_lock`、升级长连接 WS 池与就绪预热、加入发送前单次重试、修复 `open_stream()` EOF 取消竞态并复用空闲槽位读取日志；
  - **后端并发与安全加固（Issues #10 / #11）**：延后 `CuLedger` 会话至分配 `endpoint` 后绑定并清理未落成 0 CU 记录、`_alive()` 自动回收 Linux `Z` 僵尸进程、`Drive.download()` 增加路径锁与 `HTTP 416` 重试、`/api/events` 有界队列（256）；补充 `/comfy/ws` 同源 Origin 校验（4403）、改密注销旧会话、登录按 IP 限流（429）、`ALLOWED_GOOGLE_TOKEN_URIS` / ISO 8601 `parse_expires_at()` 及 `WRITABLE_SETTINGS_FIELDS` 白名单；
  - **前端样式/交互与 Windows 脚本修复（Issue #12）**：补全 `--accent`/`--ink`/`--radius` 与进度条样式、降低 `.global-task-float` `z-index`、完善 `LlmStudio` IME 防误发/多段 `<think>`/Abort/401/卸载中止、`HelpTip`/`Modal` 栈/`OAuthPanel` 弹窗源校验、跨平台 `build:demo`，以及 [ops/start-windows.ps1](./ops/start-windows.ps1) `NO_PROXY`、`requirements.txt` 哈希增量安装与前台初始密码输出；新增 [backend/test_v111_fixes.py](./backend/test_v111_fixes.py)。
- **`1.0.49` → `1.1.0` 核心变更**：
  - **全场景模型一键直下 Google Drive**：新增 [backend/model_catalog.py](./backend/model_catalog.py)（公开模型目录、9 套资源包、`SEEDVR2_MODELS`、`rife49.pth`、Qwen4 NInfer 与 Essay Humanizer v2.0、工作流缺模解析与 URL 识别）与 [backend/model_downloader.py](./backend/model_downloader.py)（`DriveModelDownloader` 支持 `server` 16 MiB 零本地落盘流式上传 0 CU、`colab` 机房高速中转与 `auto` 路由，具备重定向 SSRF 防护、精确字节 SHA-256 校验、去重与 SQLite 注册）；[backend/drive.py](./backend/drive.py) 扩展 `'llm'` 分类与 `.ninfer` 扩展名并支持分段 Resumable 上传；[backend/main.py](./backend/main.py) 暴露 `/api/models/catalog`、`/api/models/workflow-missing/{workflow_id}` 与 `/api/models/downloads*`；前端在 [Models.jsx](./web/src/pages/Models.jsx)（3 标签下载弹窗）、[Draw.jsx](./web/src/pages/Draw.jsx)（缺模横幅一键补齐）及 [LlmStudio.jsx](./web/src/pages/LlmStudio.jsx) 联动支持，并补充 [ops/download_models.py](./ops/download_models.py) 独立 CLI；
  - **Qwen4 L4 256K / G4 512K 双引擎 LLM 部署与线上热修复合入**：升级 [colab/llm_bootstrap.py](./colab/llm_bootstrap.py) 与 [backend/llm_runtime.py](./backend/llm_runtime.py) 为 `llama_cpp` + `ninfer` 双引擎（支持 L4 `SPK1337/Qwen4-35B-A3B-Uncensored-Unsloth-NInfer-v3` 与 G4 `Gabt123/Qwen4-35B-A3B-Heretic-NVFP4-NInfer-V3` `AllowA4`、`ctx_size <= 524288`、`f16`/`q8_0`/`q4_0`/`int8`/`fp8`/`nvfp4` KV Cache、`high_ram`、Drive 缓存优先拉取与可选 `frpc` 隧道）；合并线上 `'error'` 状态自愈、`_proxy_sem` 信号量防泄漏、`DELETE /api/kernels/{kid}` 内核清理与 [colab/bootstrap.py](./colab/bootstrap.py) `comfy_ref` 空值保护；暴露 `GET /api/llm/deploy-script` 与纯标准库 CLI [ops/deploy_llm.py](./ops/deploy_llm.py)；
  - **Essay Humanizer v2.0（`HiggsQi/essay-humanizer`）集成**：新增 `essay-humanizer-v2-4b-grpo-q8`（`4.61 GB`，T4/8G 可跑）与 `essay-humanizer-v2-9b-grpo-q4`（`5.83 GB`）预设，并在 [web/src/llmState.js](./web/src/llmState.js) 与 [LlmStudio.jsx](./web/src/pages/LlmStudio.jsx) 加入 Mode 1（`temp=0.65`）与 Mode 2（GB/T 6447，`temp=0.55`、`top_p=0.92`、`repeat_penalty=1.05`）一键快捷改写栏；新增 [backend/test_v110_features.py](./backend/test_v110_features.py) 与扩展后的 `web/src/llmState.test.js`。
- **`1.0.48` → `1.0.49` 核心变更**：
  - **GPU 已就绪模型置顶排序（Issue #3 追评）**：在 [web/src/taskData.js](./web/src/taskData.js) 新增 `sortModelsReadyFirst()` 并接入 [Models.jsx](./web/src/pages/Models.jsx) 筛选结果，将已同步就绪（`ready`）的模型稳定置顶，其后依次为下载/校验中、排队同步中与仅 Drive 模型；
  - **关掉 G4 / H100 高内存开关 + A100 High-RAM 80 GB 显存（Issue #7 追评）**：在 [backend/runtime.py](./backend/runtime.py) 与 [web/src/machineState.js](./web/src/machineState.js) 抽出 `HIGH_RAM_FIXED_GPUS`（`{'L4', 'G4', 'H100', 'V5E1', 'V6E1'}`）与 `effective_gpu_vram_gb` / `effectiveGpuVramGb`（`A100` 开启 High-RAM 时按 `80 GB` 显存计算），[Machine.jsx](./web/src/pages/Machine.jsx) 与 [backend/main.py](./backend/main.py) 锁定固定高内存机型开关并保留用户原有 `high_ram` 偏好；
  - **源码 `workflows/*.json` 启动增量同步 + 一键同步按钮（Issue #8）**：在 [backend/workflows.py](./backend/workflows.py) 新增 `WorkflowStore.sync_bundled()`，并于 [backend/main.py](./backend/main.py) `lifespan()` 启动时自动将缺失官方预设（如 `anima-base`）增量写入 `data/workflows/`（绝不覆盖用户自定义修改），同时暴露幂等接口 `POST /api/workflows/sync-defaults` 与 [Models.jsx](./web/src/pages/Models.jsx)「同步官方预设」按钮；
  - **Windows `.bat` CRLF 换行 + `.gitattributes` + PowerShell 5.1 兼容（Issue #9）**：新增 [.gitattributes](./.gitattributes) 强制 `*.bat` / `*.cmd` / `*.ps1` 使用 `eol=crlf`，将 [ops/start-windows.bat](./ops/start-windows.bat) 规范为无 BOM 严格 CRLF，[ops/start-windows.ps1](./ops/start-windows.ps1) 保持 UTF-8 BOM + 严格 CRLF 并在所有外部原生命令（Python 探测、`.venv` 创建、依赖检测、`pip install`、`uvicorn` 启动）前后切换 `$ErrorActionPreference = "Continue"` 配合 `$LASTEXITCODE` 判断；新增 [backend/test_issues_8_9.py](./backend/test_issues_8_9.py) 与前端回归用例。
- **`1.0.47` → `1.0.48` 核心变更**：
  - **独立子进程模型同步 + `start` 超时幂等重试 + 生图前缺模拦截与自动提交（Issue #3 追评）**：在 [backend/comfy.py](./backend/comfy.py) 新增 `SYNC_SUBPROCESS_BOOTSTRAP` 并改造 `SYNC_CONTROL`，将 Drive → GPU 下载工作器彻底隔离到独立 `subprocess.Popen` 子进程（通过受保护的临时目录 `status_<job_id>.json` / `lease_<job_id>.txt` / `cancel_<job_id>.flag` 通信、`stdin` 管道传入凭证不落盘、`start` 按 `path + fingerprint` 幂等重连），同时 `Comfy.sync_model()` 支持最多 `3` 次 `start` 瞬态超时重试与 `6` 次 `poll` 重试；在前端 [web/src/taskData.js](./web/src/taskData.js) 新增 `collectMissingWorkflowModels()`，并在 [Draw.jsx](./web/src/pages/Draw.jsx)、[Models.jsx](./web/src/pages/Models.jsx) 与 [App.jsx](./web/src/App.jsx) 实现点「生成」前置缺模检查弹窗、一键送入「模型」页队列（活动下载置顶 + 明确标记「待下载 / 排队中」）、内联预同步按钮以及全部就绪后自动触发本次生成；
  - **Windows UTF-8 编码兼容（Issue #5 追评）**：[ops/start-windows.bat](./ops/start-windows.bat) 与 [ops/start-windows.ps1](./ops/start-windows.ps1) 注入 `PYTHONUTF8=1`，并将 [runtime.py](./backend/runtime.py)、[main.py](./backend/main.py)、[gallery.py](./backend/gallery.py)、[drive.py](./backend/drive.py) 与 [comfy.py](./backend/comfy.py) 中文本读写补全显式 `encoding='utf-8'`；
  - **预设工作流分类分级、H3 三排快捷矩阵与就绪筛选（Issue #6）**：在 [taskData.js](./web/src/taskData.js) 新增 `h3VariantMeta()` / `findH3Workflow()` / `getH3Availability()` / `inspectWorkflowModels()` / `groupWorkflowsByBase()` / `workflowSupportsLora()`，修复 Ref2V BF16 工作流高亮误判，并在 [Draw.jsx](./web/src/pages/Draw.jsx) 呈现 **路线 × 精度 × 档位（8步极速 / 20步高质 / 8步+1.2×精修）** 3 排矩阵（不支持项自动置灰），放开 `moss-base` / `moss-sft` / `anima-base` 的自由叠 LoRA；[Pickers.jsx](./web/src/components/Pickers.jsx) `WorkflowPicker` 顶部增加「只看已就绪」过滤、细化缺模状态胶囊（如「底模就绪 · 缺 1 LoRA」），并按底模折叠归纳衍生 LoRA 预设；
  - **算力开关、顶栏去重与生态体验（Issue #7 全 5 项）**：后端 `Runtime.reserve_start()` / `start()` 与 `/api/runtime/start` 完整接收与持久化 `high_ram`，前端 [Machine.jsx](./web/src/pages/Machine.jsx) 暴露「启用高内存（High-RAM）」开关（自动排除已默认高内存的 `L4` / `V5E1` / `V6E1`）并修正隧道断开的计费警告文案；[App.jsx](./web/src/App.jsx) 左侧主导航移除重复的「大模型」并明确右上角胶囊标识 `LLM ·` / `绘图 ·`；新增纯净基础预设 [workflows/anima-base.json](./workflows/anima-base.json)（总计 31 个公开预置工作流 / 39 个总工作流）；在 [Settings.jsx](./web/src/pages/Settings.jsx) 与 [README.md](./README.md) 补充本地 Coding Agent 接入引导并在 [App.jsx](./web/src/App.jsx) 增加全局可折叠 SSE 悬浮任务进度条（`.global-task-float`）。
- **`1.0.46` → `1.0.47` 核心变更**：
  - **LLM Studio 独立 Colab 大模型工作台**：新增 `backend/llm_runtime.py`（`LlmRuntime`）、`colab/llm_bootstrap.py`、前端 `web/src/pages/LlmStudio.jsx` 与 `web/src/llmState.js`，支持按独立 Colab 账号/卡型一键部署量化 `llama-server`，内置预设、Think 内容拆分展示、OpenAI 兼容接口（`/v1/models`、`/v1/chat/completions`、`/api/llm/v1/*`）与生图/大模型跨运行时端点隔离保护；
  - **独立分账 CU 算力账本**：新增 `backend/cu_accounting.py`（`CuLedger`）及 `/api/cu/summary`、`/api/cu/reset-totals` 路由，拆分统计生图（`image`）与大模型（`llm`）会话耗电速率与累计消耗；
  - **修复 Issue #2（弹窗卡片纵向压扁）**：为 `web/src/styles.css` 中 `.picker-card` 和 `.picker-item` 补上 `flex-shrink: 0`，避免长列表下工作流/底模卡片被压缩截断；
  - **修复 Issue #3（高速并行模型同步、抗超时、状态一致性与进度可视）**：升级 `backend/comfy.py` `SYNC_WORKER` 为最多 6 路并发 HTTP `Range` (`206`) 分段断点续传（兼容旧 `.part` 迁移与 `200` 回退、420s 租约、`SyncPollTimeoutError` 控制通道连续 4 次瞬态超时重试）；在 `backend/main.py` 增加 `_reset_gpu_model_states()` 于关机/重置/超时自动关机/切换 `endpoint` 时清理残留 `ready` 状态；在 `backend/tasks.py` 与前端 `Draw.jsx`/`Tasks.jsx`/`ui.jsx`/`taskData.js` 保留失败/取消同步字节数并在绘制页展示实时同步进度条；
  - **修复 Issue #4（未入库工作流准确报错与扫描自动建目录）**：在 `backend/workflows.py` 标记 `unindexed: True`，在 `Tasks._sync()`、[backend/main.py](./backend/main.py) 与 [backend/comfy.py](./backend/comfy.py) 提前拦截未入库模型（杜绝写入空白幽灵模型卡与误报 `Drive文件ID无效`），并在 `Drive.scan(init_if_missing=True)` 自动初始化 `DrawingStudio/models/` 目录、`POST /api/models/scan` 自动清理旧幽灵卡、`web/src/pages/Draw.jsx` 提示未入库模型；
  - **修复 Issue #5（Windows 兼容、单测闭环与 GCP OAuth 配置指引）**：将 `backend/database.py` 的 `Database.connect()` 改为 `@contextmanager` 在 `finally:` 显式 `close()`（修复 Windows 下 25 处 `WinError 32`），在 `backend/test_oauth_flow.py` 放开 Windows NTFS 权限位差异，新增 [docs/OAUTH_SETUP.md](./docs/OAUTH_SETUP.md)、[OAuthPanel.jsx](./web/src/components/OAuthPanel.jsx) GCP 直跳链接及 [ops/start-windows.bat](./ops/start-windows.bat) / [ops/start-windows.ps1](./ops/start-windows.ps1)。
- **`1.0.45` → `1.0.46` 核心变更**：
  - **一体化独立全栈 Android APK（Chaquopy 17.2.0 + 前台服务）**：在 `android/` 集成 Python 3.12 + 纯 Python `pydantic==1.10.27` + `fastapi==0.115.14` + `uvicorn==0.34.0` + `Pillow==11.0.0`、`StudioServerService`（Android 前台服务保活、初次启动自动解压 `web/dist/` 并向 `DATA/workflows/` 种子预置 30 个公开工作流）与 `android/app/src/main/python/android_server.py`（后台线程启动 + `MediaMetadataRetriever` 视频缩略图与抽帧原生桥接）。`backend/main.py` 与 `backend/runtime.py` 支持 `DRAWING_ROOT` / `DRAWING_WEB_DIST` 环境变量及 `.webmanifest` MIME 映射，`backend/gallery.py` 支持无 `ffmpeg` 环境预览钩子与兜底缩略图；`MainActivity.java` 默认内置全栈模式（含局域网开关、本机初始密码一键填入、模式切换与外置浏览器 OAuth）。
  - **Termux 纯 Python 极速安装与一键脚本**：`requirements-termux.txt` 固定纯 Python `pydantic==1.10.27` 彻底绕过 Rust/`pydantic-core` 编译；新增 `ops/termux-oneclick.sh`（支持 `curl ... | bash` 全自动部署）与仓库/压缩包根目录 `run-termux.sh` + 独立中文说明 `.txt`。
  - **回归测试**：新增 `backend/test_android_embedded.py` 验证后台线程 Uvicorn 启动、工作流首次种子注入防覆盖与 `Gallery.video_preview` 无 ffmpeg 兜底逻辑。
- **`1.0.44` → `1.0.45` 核心变更**：
  - **动态 Colab 多账号槽位管理**：在 `backend/oauth_flow.py` 与 `backend/main.py` 移除历史硬编码账号限制，新增 `GET/POST /api/oauth/colab/accounts`、`DELETE /api/oauth/colab/accounts/{account_id}`、`POST /api/oauth/colab/active`（同时兼容历史 `colab-account3.json` 文件）；修复 `start_runtime()` 并发 409 冲突前过早覆盖 `active_colab_account` 的竞态缺陷；在 `web/src/components/OAuthPanel.jsx`、`web/src/pages/Machine.jsx` 与 `demoApi.js` 实现槽位增删切换 UI 与离线模拟。
  - **原生自动排队抢卡与显存安全降级策略**：在 `backend/runtime.py` 引入 `waiting_for_capacity` 运行时态、`normalize_start_policy()`、`GPU_VRAM_GB`（含 `G4: 96`）显存映射、`single`（严格单卡不降级）与 `fallback`（按候选序 + `min_vram_gb` 下限轮询）策略；每轮探测前向 Colab `/tun/m/assignments` 核对远端活跃实例防重开孤儿；`DRAWING_CAPACITY_MAX_RETRIES` 默认保持 `0` 关闭，遇到 401/403/429 或配额耗尽立即终止；`idle_watchdog_tick` 跳过 `waiting_for_capacity`；`stop()` 支持秒级唤醒终止队列。前端 `Machine.jsx` 与 `machineState.js` 增加策略选择、倒计时横幅与「停止抢卡」按钮。
  - **SeedVR2 Full-HD 高清增强面板**：新增 `web/src/components/SeedVR2Panel.jsx`、`web/src/components/HelpTip.jsx`、`web/src/seedvr2Config.js` 与 `backend/test_seedvr2_full_hd.py`，提供 `full_hd` / `balanced` / `low_vram` 预设与完整参数交互文档。
  - **Android Termux 原生版、PWA 与独立 Android APK**：新增 `requirements-termux.txt`、`ops/install-termux.sh`、`ops/start-termux.sh`、`ops/termux-widget-start.sh`、`ops/README-TERMUX.md`；补充 `web/public/manifest.webmanifest` 与图标；新增 `android/` 纯 SDK Java/Gradle 工程（`com.tizenry.drawingstudio`）与 `web/src/api.js` / `Gallery.jsx` / `Settings.jsx` / `App.jsx` 的 `window.DrawingStudioAndroid` Bridge 适配。
- **`1.0.43` → `1.0.44` 核心变更**：
  - 修复 Issue #1 空闲自动关机误触发：在 `backend/runtime.py` 中记录并持久化每次实例的 `ready_at` / `last_activity`（热升级旧 `runtime.json` 时于 `status()` 自动回填），并在 `backend/main.py` 将 `idle_watchdog` 空闲计时严格锚定于 `>= ready_at`，接入模型同步与 `/comfy/` 代理活动，增加异步窗口竞态二次复核与 `require_ready=True` 停机保护。
  - 修复单次运行的 `persistent` / `temporary` 模式覆盖：`idle_watchdog`（`_effective_runtime_mode`）与前端机器页 `web/src/pages/Machine.jsx` 均优先遵循当前活跃实例的 `runtime.mode`，不再被全局 `settings.mode` 覆盖。
  - 增强停机可观测性：`Runtime.stop()` 与 `Runtime.reset()` 保留最近 180 条历史 `logs`，并持久化 `stop_trigger`、`stop_reason` 与 `stopped_at`，写入完整关机原因与阈值日志；新增 `backend/test_idle_watchdog.py` 10 项回归测试。
- **`1.0.42` → `1.0.43` 核心变更**：
  - 采用 **GNU AGPL-3.0** 开源协议，并在 [Dockerfile](./Dockerfile) 与 [Dockerfile.release](./Dockerfile.release) 镜像构建阶段嵌入 [LICENSE](./LICENSE)。
  - 新增完整的 **Google Colab & Google Drive 独立 OAuth2 授权后端（[backend/oauth_flow.py](./backend/oauth_flow.py)）与前端向导面板（[web/src/components/OAuthPanel.jsx](./web/src/components/OAuthPanel.jsx)）**，支持 PKCE 手动复制授权码、同源 HTTPS 弹窗回调、凭据 JSON 验证导入、实时连通性测试与一键解绑。
  - 新增零依赖交互式前端预览模式（GitHub Pages Demo，构建生产镜像时经 `__DEMO_MODE__` 编译期裁剪彻底移除）。
  - 新增原生多架构发行支持：`linux/amd64`、`linux/arm64`（ARM64 服务器与 Apple Silicon Mac Docker），以及 macOS 原生一键启动脚本 [ops/start-macos.command](./ops/start-macos.command)。
- **`1.0.41` → `1.0.42` 核心变更**：
  - 增强 Colab 运行时断连与算力释放判定（`backend/runtime.py` 增加 `_mark_disconnected()`、冻结 `disconnected_at` 时刻的 `uptime` 计算、清空过期 `memory_used`/`memory_total` 并避免轮询时产生重复断连日志）。
  - 抽出独立前端状态机辅助模块 `web/src/machineState.js` 与测试 `web/src/machineState.test.js`，在 `web/src/pages/Machine.jsx` 中清晰区分「运行时已断开 / 停止计费」与「运行中 / 启动中 / 待重置」状态。
- **`1.0.27` → `1.0.42` 演进里程碑**：
  - `1.0.30 - 1.0.31`：并发模型同步控制（全局 `asyncio.Semaphore(2)` 并发与取消保留 `.part`）、Colab 配额（CU 余额、烧钱速率、本次实际/预估消耗）、任务按媒体类型拆分耗时指标（排队/准备/推理/上传）。
  - `1.0.32 - 1.0.36`：Krea2 Turbo + MOSS Base 双采工作流、MOSS Image Base/SFT 分支与参数防呆、SeedVR2 视频超分参数校验、MOSS 可视化坐标排版编辑器（`MossLayoutModal`）、混合提示词批量解析器（`promptParser.js`）。
  - `1.0.37 - 1.0.39`：图库 SQLite 二级索引与轻量 DTO 分页（`gallery_index`）、Google Drive 项目文件夹管理（Scheme A）、归档后自动瘦身本地原图（`prune_local_after_archive`）、三层分级取图（`512×768` 缩略图 / `1600px` q=88 高清 WebP 预览 + 512 MB LRU / 原图回源 + 256 MB 异步 LRU）。
  - `1.0.40 - 1.0.41`：任务列表 SQLite 二级索引分页（`tasks_index`）、SSE 实时任务更新、Comfy `/prompt` 状态合并轮询与双端口并发防撞调度。
  - `1.0.42`：Colab 运行时回收断连状态识别、计费冻结与前端 `Machine` 视图状态机抽离。

---

## 2. 完整功能清单（按页面与子系统）

### 2.1 绘图工作台（`web/src/pages/Draw.jsx`）

1. **三场景工作模式切换**：
   - **图像生成（`image`）**：支持内置 SDXL / MOSS 自动构图，以及已导入的 MOSS Base / MOSS SFT / Krea2+MOSS 双采 / Anima / Illustrious 等 API 工作流；支持 `txt2img`、`img2img`、`inpaint`（含独立 `MaskEditorModal` 涂鸦蒙版绘制）、`hires` 潜空间重绘与串联精修（`upscale.mode`: `off` / `standard` / `latent` / `ai`）。
   - **视频生成（`video`）**：支持 MiniMax H3 的 3 条路线快捷切换（`keyframes` 路线 A 多关键帧 / `continue` 路线 B 尾段续写 / `ref` 参考图或文生视频）与精度切换（`BF16` vs `INT8`、8 步 Turbo vs 20 步高画质）。
   - **AI 精修（`refine`）**：快捷进入 `video-seedvr2` 视频 AI 精修或 `seedvr2` 单图 AI 精修。
2. **MOSS Base vs SFT 专属适配**：
   - 在 `moss-base` 与 `moss-sft` 配对工作流间提供一键切换芯片（`switchMossVariant`），自动重置对应的 `shift` / `steps` / `cfg` / `sampler` / `scheduler` / 推荐分辨率，同时保留用户当前提示词、所选项目与额外挂载 LoRA。
   - 参数防呆提示（`getMossParamWarnings`）：在 MOSS Base 下若 `shift < 4.3`、`steps < 30`、`cfg < 2.9` 或像素积 `> 2,200,000` 发出预警；在 MOSS SFT 下若 `shift > 4.3` 或 `< 2.5` 发出预警。
3. **MOSS 可视化坐标排版编辑器（`web/src/components/MossLayoutModal.jsx` + `web/src/mossLayout.js`）**：
   - 将多区域视觉构图（`character` / `object` / `text`）编译为 OpenMOSS 规范的单行 JSON Layout 字符串（`bbox_coord_space: "abs_centralized"`, `bbox_format: "yxyx"`）。
   - 支持画布对齐 16 倍数（`snap16`）、6 套单页/多格漫画内置排版预设、越界检测与跨分辨率等比缩放（`rescaleCompiledMossLayout`）、在负向提示词中自动剥离与渲染文字冲突的关键词（如 `text`、`speech bubbles`）。
4. **混合提示词批量解析器（`web/src/components/Pickers.jsx` `PromptParserModal` + `web/src/promptParser.js`）**：
   - 支持从长篇 Markdown 笔记或大模型输出中自动拆分多个分镜/关键帧代码块，提取正向提示词、负向提示词、尺寸、步数、CFG、Sampler/Scheduler、`shift` 与 LoRA 权重，支持逐条微调并批量提交队列。
5. **H3 视频关键帧网格与参数控制（`web/src/components/KeyframeGrid.jsx` + `web/src/h3Video.js`）**：
   - 支持最多 9 张参考图/关键帧拖拽或按键排序、可选手动帧号指定、路线 B 续写重叠帧选择（`5` 帧 / `22` 帧）、补帧选项（`off` / `48` / `60` fps）与 `video_crf`（`0..30`）。
6. **LoRA 触发词胶囊、分区防串色与 `ui_schema` 动态扩展参数**：
   - 挂载带触发词的 LoRA 后，绘图页展示可点击触发词胶囊，一键切换写入/移除正向提示词（同时兼容普通文本与 MOSS JSON 排版结构）；
   - `RegionalComicSection.jsx` 支持双人/多区域漫画注意力分区提示词编排，搭配 `comic-illustrious-regional` 防止角色服饰发色串色；
   - `WorkflowCustomParamsPanel.jsx` 根据工作流显式声明的 `ui_schema` 或 `mapping` 非核心字段自动推导渲染滑块、下拉框、开关与数值控件。
7. **全自动多页漫画与四阶段可视化创作工坊（`CreativeStudioModal.jsx` + `ComicWorkshop.jsx` + `backend/creative_studio.py` + `backend/routers/comic_routes.py` + `backend/studio_engine/`）**：
   - **全自动多页模式（`ComicWorkshop` + `/api/studio/comics*`）**：在「漫画·条漫」与「同人志成册」流水线内支持输入整篇剧情或逐格剧本（上限 `100,000` 字 / `300` 页），先 0 CU 预览分镜或一键提交后台逐格出图、自动嵌字拼版并按话上架书架，支持暂停续做、图库换图、单格重绘与「另存新册」（详见 [docs/automatic-comics.md](./docs/automatic-comics.md)）；
   - **项目中心（`ProjectCenter`）**：按作品与章节在浏览器自动保存草稿，同时提供跨设备共享的**服务端角色设定库**（`/api/studio/characters*`，首次自动迁移旧本地角色并保留离线缓存）与**服务端版本快照**（`/api/studio/versions*`，恢复时创建独立草稿副本）；
   - **车间 ① 角色设定（`CharacterBiblePanel`）**：维护多角色外观锚点 Tag、参考图与专属人物 LoRA，一键提交 `doujin-char-turnaround` 生成三视图设定表；
   - **车间 ② 剧本拆镜（`StoryboardDirectorPanel`）**：提供 **0 CU 本地规则结构化拆镜**与 **LLM Studio 智能拆镜**双模式（明确标识拆镜来源与回退原因），覆盖漫画页、同人志本子与 `9:16` 竖屏短剧蓝图；
   - **车间 ③ 分镜出图（`ShotProductionPanel`）**：基于稳定镜头 ID 实时追踪 SSE 生图进度，自动隔离目标工作流烘焙参数，支持批量提交与**按镜头续交未完成批次**；
   - **车间 ④ 拼版成册 & 短剧成片（`FinalizerPanel` / `PageLayoutEditor` / `DramaVideoFinalizer`）**：提供可视化缩略图选图（`AssetThumbPicker`）与分格/对白气泡拖拽互换、裁切、字号调节；服务端基于 Pillow + `fonts-wqy-microhei` 渲染半色调网点与气泡嵌字（`POST /api/studio/compose-page`），导出单册最高 `300` 页的 `ComicInfo.xml` 标准 `.cbz` 或高清条漫长图（`POST /api/studio/export-booklet`）；短剧车间支持分片段起止秒数、原声音量、字幕时间轴编辑，可**一键导出 `.srt` 字幕文件**或串联 H3 关键帧续写与 `ffmpeg` 拼接成片。
8. **最近产出快捷条与预设管理**：`DrawRecentStrip.jsx` 在绘图台直接预览最近生成作品并快捷复用；支持保存、加载和删除常用参数组合（`/api/presets`），或从图库作品一键「复用参数」「局部重绘」「尾段续写」。

### 2.2 任务队列与实时监控（`web/src/pages/Tasks.jsx` + `backend/tasks.py`）

1. **持久化队列与恢复**：
   - 任务记录在 SQLite `records`（`kind='tasks'`）及 `tasks_index` 中。服务重启时，`Tasks.start()` 自动恢复 `queued` 任务、接管已下发但未完成的 `prompt_id` 避免重复生图，并将提交前中断的任务标记为可重试失败态。
2. **双端口并发调度（`8188 / 8189`）**：
   - 当 Colab 开启 `comfy_workers=2` 时，普通轻量出图任务可在双端口并行执行；任何 `media_kind == "video"` 或 `free_gpu_before_run == True`（如 SeedVR2 精修）的重任务会强制独占互斥执行。
3. **SSE 实时进度与计时统计**：
   - 通过 `/api/events` 推送采样步数（`sampling_step` / `total_steps`）、模型同步进度、分段耗时（`queue_seconds` / `prep_seconds` / `infer_seconds` / `upload_seconds`）与当次估算 CU 消耗，支持随时取消排队或运行中任务（向 ComfyUI 发 `/interrupt`）。
4. **分页与筛选**：支持按状态（`active` / `completed` / `failed` / `cancelled`）、媒体类型（`image` / `video`）与关键字分页检索（`tasks_index`）。

### 2.3 模型与工作流管理（`web/src/pages/Models.jsx` + `backend/workflows.py`）

1. **Drive 模型扫描与元信息编辑**：
   - `POST /api/models/scan` 扫描 Drive `DrawingStudio/models/<kind>/` 目录（支持 14 种标准目录：`checkpoints`、`loras`、`vae`、`embeddings`、`controlnet`、`upscale_models`、`diffusion_models`、`text_encoders`、`clip`、`clip_vision`、`seedvr2`、`latent_upscale_models`、`vfi_models`、`llm`），保留本地收藏、标签、家族（`family`）、触发词与备注。
2. **模型按需同步与断点续传**：
   - 同步通过 Colab Jupyter 控制通道在 GPU 内核侧直接向 Google Drive 下载，采用 `asyncio.Semaphore(2)` 限制并发数；写入 `.part` 临时文件并校验 MD5/字节数，取消时保留 `.part` 以备续传。
   - 在提交任务时，后端读取 ComfyUI `/object_info` 检查所有加载器声明的模型文件是否已在 GPU 就绪，仅同步缺失模型。
3. **Civitai 在线搜索、智能解析与一键拉取至 Google Drive（`backend/civitai.py` + `web/src/components/CivitaiPanel.jsx`）**：
   - 支持按关键词、模型类型（LoRA / Checkpoint / LyCORIS 等）、底模家族（Illustrious / SDXL / Pony / Anima / Flux / MOSS 等）、排序与 NSFW 等级在线浏览 Civitai；
   - 支持粘贴任意 Civitai 模型页链接、版本直链、数字 ID 或 AIR URN（`urn:air:...`）一键解析并流式拉取至对应 Drive 目录，自动提取写入 `trigger_words`、`family` 与封面元信息；
   - `GET /api/loras` 返回已入库 LoRA 列表、触发词与推荐权重，配合 `/v1/images/*` 与 `/api/tasks` 的 LoRA 简写与 `auto_trigger_words: true` 实现一行 API 自动挂载。
4. **自定义工作流导入与自动映射**：
   - 支持上传 ComfyUI **API Format JSON** 或 **LiteGraph UI Workflow JSON**（有就绪 GPU 时自动调用 `/object_info` 转换为 API 图）。
   - 支持动态 LoRA 槽位匹配（优先按 `node_id` 精确匹配，其次按文件名匹配；未命中槽位且已启用的 LoRA 自动串接追加到模型链尾部）。

### 2.4 图库、独立漫画书架、三层媒体与 Drive 项目文件夹（`web/src/pages/Gallery.jsx` + `web/src/components/MangaBookshelf.jsx` + `backend/gallery.py` + `backend/manga.py`）

1. **Google Drive Scheme A 目录结构**：
   - `DrawingStudio/outputs/projects/<项目名>/`：存放按项目归档的原始媒体文件与同名 `<id>.json` 元数据旁车；
   - `DrawingStudio/outputs/originals/` 与 `upscaled/`：存放未分类作品及旁车。
   - 支持新建项目、重命名项目、删除项目（可选先迁移为未分类）、跨项目移动单张或批量作品，同步维护 Drive 远端文件夹。
   - 支持 `POST /api/gallery/sync` 扫描 Drive 文件夹，在不下载大体积原图的前提下补充或纠偏本地数据库索引。
2. **三层媒体访问与缓存策略**：
   - `/api/gallery/{id}/thumbnail`：`512×768` WebP（质量 85），本地常驻；
   - `/api/gallery/{id}/preview`：长边上限 `1600px` WebP（质量 88，保留 RGBA 透明通道；视频回落原视频流），缺失时从 Drive 自动回源生成并纳入 `512 MB`（`PREVIEW_CACHE_MAX_BYTES`）LRU 缓存；
   - `/api/gallery/{id}/download`：带 `Content-Disposition` 附件下载原始 `.png` / `.mp4` / `.webm`，缺失时回源并纳入 `256 MB`（`LOCAL_CACHE_MAX_BYTES`）异步 LRU 缓存；
   - `/api/gallery/{id}/media`：内联媒体流，支持 HTTP Range 分片播放视频；
   - 所有 4 个媒体端点统一返回 `Cache-Control: private, max-age=31536000, immutable`。
3. **本地自动瘦身**：`prune_local_after_archive` 默认开启（`true`），在 Drive 归档上传校验通过后清理本地大体积原图和本地 `.json` 旁车（保留缩略图与预览），也可随时通过 `POST /api/gallery/prune-local` 手动触发清理。
4. **批处理与视频后处理**：
   - 批量操作（`POST /api/gallery/batch`）：打包下载 ZIP（含原图/原视频与 `.json` 旁车）、批量改项目、批量打标、批量收藏、批量删除（同步移入 Drive 回收站）。
   - 抽取关键帧（`POST /api/gallery/{id}/extract-frame`）：抽取视频首帧或尾帧为 PNG 存入 `/api/uploads/` 供图生图/视频续写直接引用。
   - 多段视频拼接（`POST /api/gallery/concat`）：通过 `ffmpeg` 按序合并多个图库视频，支持 `trim_overlap_frames`（`0..240`，以 24fps 为时间基准自动折算重叠裁剪）和 `video_crf` 控制，自动继承首段视频的项目归属。
5. **画廊与漫画/同人志分离书架及沉浸式漫画阅读模式（`MangaBookshelf.jsx` + `MangaReader.jsx` + `backend/manga.py`）**：
   - **三视图隔离与成品保护**：图库顶部提供「画廊 · 插画」「视频 · 短剧与片段」（含「短剧成片」标签快捷筛选）与「漫画 · 章节与同人志」三个视图切换器。画廊与视频视图默认传 `exclude_manga=true`（结合 `GET /api/gallery/projects` 的 `gallery_only` 索引统计），自动隐藏已上架且开启 `hide_pages_in_gallery` 的漫画页、`.cbz` 导入页及 `studio_compose` / `webtoon_strip` 拼版成品，也可随时点「含漫画原稿」临时检视；自动成册按「项目 + 话号」分组，仅在组内至少 2 张且 ≥75% 带从 `P01` 连续页码时自动上架（修改简介/收藏/封面保留自动同步，重排页序切换手动编排）；删除已成册原图前通过 `POST /api/gallery/delete-impact` 预检受影响刊物与页槽（未传 `confirm_manga=true` 时返回 `409` 阻止误删）；移出书架（默认 `delete_pages=false`）仅解除成册编排，不删原图并自动恢复画廊展示。
   - **沉浸式漫画阅读器与跨设备同步**：支持日漫/同人志右起翻页（`rtl`，双页并排遵循右早左晚视觉槽位、左侧点按/右滑翻下一页）、国漫左起翻页（`ltr`）、条漫竖屏无缝卷轴（`webtoon`，可切 `0px` / `12px` 间距）、宽屏双页跨页（首页独立封面开关 + 横版跨页 CG `w/h >= 1.18` 自动独占单跨页）、真实布局框缩放（`100%..225%` 按钮与移动端双指捏合缩放）、已缓存页面保活与有界回退（`thumbnail → preview → download`）、缩略图胶片跳页、同系列/同项目上下话直跳，以及基于 `PUT/POST /api/manga/{book_id}/progress` 的**跨设备阅读进度、条漫滚动比例（`scroll_ratio`）与书签（单册最多 `30` 条）服务端同步**，书架支持按系列合集、最近阅读、书签与未读更新筛选。
   - **未成册发现与 `.cbz` 闭环**：自动扫描未入册漫画候选页与缺号/重号待核对项目供一键速读或打包成册；支持导入外部 `.cbz` / `.zip`（单册最多 `300` 页，自动解析 `ComicInfo.xml` 标题/作者/系列/话号/类型与条漫或左右翻阅读方向、自然序排页并标记 `manga_only=True`）及导出标准 `.cbz`（存在缺页或页序异常时默认返回 `409` 提醒，传 `allow_incomplete=true` 可确认导出残本；本地瘦身后亦会自动从 Drive 回源原图打包）。

### 2.5 机器控制台与设置（`web/src/pages/Machine.jsx` + `web/src/pages/Settings.jsx` + `web/src/components/AgentAccess.jsx`）

1. **Colab 生命周期状态机**：
   - 状态枚举：`off` → `allocating` → `bootstrapping` → `syncing` → `starting` → `starting_comfy` → `ready`，异常/结束态包括 `stopping`、`disconnected`、`allocation_unknown`、`error`。
   - `start()` 前通过 `reserve_start()` 原子占位防止并发重复申请 GPU；若开机或释放遇到模棱两可的网络异常，切入 `allocation_unknown` 并保留句柄等待人工核对/重置，不盲目重开第二个实例。
2. **安全设置与极简一键 OAuth2 授权管理（`backend/oauth_flow.py` + `web/src/components/OAuthPanel.jsx`）**：
   - 管理员密码使用随机 16 字节盐 + 异步 `hashlib.scrypt(n=16384, r=8, p=1)` 存储；登录颁发 30 天有效 SQLite 持久化 `drawing_session` HttpOnly Strict Cookie。
   - 内置独立的 Google Colab（支持动态多账号槽位热切换）与 Google Drive 授权向导：全局仅需上传一次 `client_secret.json`（`POST /api/oauth/client`），支持 **`127.0.0.1` 临时回环监听一键自动回调登录**（配合 `GET /api/oauth/flows/{flow_id}` 自动轮询完成）、**远程访问环境智能授权引导**（`/api/oauth/status` 返回 `deployment_hint`，纯 IP / 云服务器访问自动展开双路径卡片并自动展开聚焦回调粘贴框）、**免回调设备码登录（Device Flow）**、**同源 HTTPS 弹窗回调**、**JSON 凭据导入验活**，以及 Drive **`drive.file` 非敏感权限模式**（发布 GCP 正式版免人工审核，消除 Testing 模式 7 天 `refresh_token` 过期，详见 [docs/OAUTH_SETUP.md](./docs/OAUTH_SETUP.md)）。
   - 凭据与 Civitai API Token 均通过 `private_json` / `0600` 权限落盘；`GET /api/settings`（含 `mcp_available` 探测位）与 `/api/oauth/*` 自动脱敏所有敏感字段，仅返回掩码预览与 `account_email`。
3. **统一「API 密钥与 MCP」接入中心（`AgentAccess.jsx` + `agentAccess.js` + `clipboard.js`）**：
   - 创建、查看前缀与即时吊销 `ds-...` API Key（由 MCP `/mcp`、原生 `/api/*` 与 OpenAI 兼容 `/v1/*` 共用）；
   - 一键生成通用 JSON（`mcpServers`）、Claude Code（`.mcp.json`）、VS Code（`.vscode/mcp.json`）与 Codex（`~/.codex/config.toml`，引用 `DRAWING_API_KEY` 环境变量）四类 MCP 配置，支持浏览器内直接发送 `initialize` + `tools/list` 进行 0 CU 在线握手测试（`credentials: 'omit'` 绝不影响当前登录会话），并保留交互式 `cURL` / `Python` API 调用示例生成器与 `/api/requests` 请求审计日志（涵盖 `/mcp`、`/v1/*`、`/api/llm/v1/*`）；
   - `clipboard.js` 针对纯 HTTP 非安全上下文（`!window.isSecureContext`）与受限 WebView 提供隐藏选区复制与手动复制弹窗兜底，确保无 HTTPS 域名时复制密钥、配置与回调操作同样可用。

### 2.6 无状态 Streamable HTTP MCP 网关（`backend/mcp_gateway.py` + `backend/mcp_tools.py` + `backend/mcp_domains/`）

1. **传输与鉴权边界**：
   - 在 `/mcp`、`/mcp/`、`/api/mcp`、`/api/mcp/` 提供无状态 JSON-RPC Streamable HTTP（`stateless_http=True`、`json_response=True`、请求体上限 `512 KiB`）。
   - 严格要求 `Authorization: Bearer ds-...` API Key（显式拒绝 `drawing_session` 浏览器 Cookie 返回 `401`，校验单一 `Host` 与同源 `Origin` 防跨站请求返回 `403`——反向代理须保留 `Host` 与 `X-Forwarded-Proto` 且 `uvicorn` 启用 `--proxy-headers`；在未安装 `mcp` 2.x SDK 的 Python <3.11 或 Android/Termux Pydantic v1 环境中仅延迟跳过 `mcp_tools`/`mcp_domains` 导入并优雅返回 `503`）。
   - 所有工具内部通过 `httpx.ASGITransport(app=app)` 直调进程内 FastAPI 路由，复用完全一致的参数校验、扩展钩子与密钥吊销逻辑，基于静态错误码白名单 `_SAFE_CODED_HINTS` 脱敏上游报错，递归拦截输入宿主机路径参数并剥离输出中的 `local_path`、`gpu_path`、`endpoint` 及明文凭据；严禁暴露 `/api/auth/*`、`/api/keys*`、`/api/oauth/*`、`POST /api/integrations/tokens` 及 `hf_token`/`frp_token` 写入。
2. **93 个类型化内置工具（按领域模块拆分）**：
   - **绘图 GPU 运行时与 CU 账本（`runtime_llm.py`，9 个）**：`studio_status`、`list_colab_accounts`、`list_runtime_gpus`、`get_cu_summary`、`get_runtime_logs`、`start_runtime`（支持 `single`/`fallback`/`race`）、`race_runtime_gpus`、`stop_runtime`、`manage_runtime`（`restart`/`recover`/`reset`）；
   - **Colab LLM 运行时与对话推理（`runtime_llm.py`，9 个）**：`llm_status`、`list_llm_presets`、`get_llm_logs`、`update_llm_config`（仅允许安全参数，禁读写 Token）、`start_llm_runtime`（支持 `single`/`fallback`/`race`）、`race_llm_gpus`、`stop_llm_runtime`、`manage_llm_runtime`（`restart`/`reset`）、`llm_chat`（强制 `stream=False` 直调 `/v1/chat/completions`）；
   - **工作流 `ui_schema`、预设与生图任务队列（`workflows_tasks.py`，13 个）**：`list_workflows`、`get_workflow`（聚合 `ui_schema`/可映射参数与缺模诊断）、`save_workflow`、`delete_workflow`、`sync_default_workflows`、`list_seedvr2_catalog`、`list_presets`、`save_preset`、`delete_preset`、`submit_task`（支持 `cfg`/`sampler`/`scheduler`/`denoise`/`batch_size`/`auto_trigger_words`/`input_image`/`ref_images`/`keyframes`/`continue_frames`/`upscale`/`custom_params` 等全参数生图与视频续拍）、`list_tasks`、`get_task`（含 `cu_cost` 与脱敏诊断）、`cancel_task`；
   - **模型库、官方目录/套装、下载与 GPU 同步（`models_hub.py`，11 个）**：`list_models`、`update_model`、`delete_model`、`scan_drive_models`、`list_model_catalog`、`list_downloads`、`enqueue_model_download`、`manage_model_download`（`cancel`/`retry`/`delete`）、`sync_models_to_gpu`、`cancel_model_sync`、`clear_model_gpu_cache`；
   - **Civitai & HuggingFace Hub 检索、拉取与发布（`models_hub.py`，13 个）**：`integrations_status`、`search_civitai`、`resolve_civitai`、`pull_civitai_lora`、`pull_civitai_model`、`upload_civitai_image`、`create_civitai_post`、`publish_civitai_post`、`get_civitai_post`、`search_huggingface`、`resolve_huggingface`、`pull_huggingface_model`、`upload_to_huggingface`；
   - **图库、项目管理、视频拼接/抽帧与 Drive 同步（`gallery_manga.py`，13 个）**：`list_gallery`、`get_gallery_item`、`update_gallery_item`、`batch_gallery_items`、`delete_gallery_item`（含 `409` 漫画缺页保护与 `confirm_manga`）、`sync_gallery_drive`、`retry_gallery_archive`、`list_projects`、`create_project`、`rename_project`、`delete_project`、`concat_gallery_videos`、`extract_video_frame`；
   - **漫画书架与同人志刊物管理（`gallery_manga.py`，5 个）**：`list_manga_books`、`get_manga_book`、`save_manga_book`、`update_manga_progress`、`delete_manga_book`；
   - **四阶段创作工坊与全自动多页漫画（`studio_extensions.py`，18 个）**：`list_studio_blueprints`、`list_studio_characters`、`save_studio_character`、`delete_studio_character`、`list_studio_versions`、`get_studio_version`、`save_studio_version`、`delete_studio_version`、`compose_manga_page`、`export_webtoon_strip`、`storyboard`（支持 `use_llm` 与 `characters`）、`create_comic`、`list_comics`、`get_comic`、`start_comic`（支持 1-based `redraw_page`+`redraw_panel` 与 `new_edition_chapter`）、`edit_comic_panel`（支持 `image_id`/`dialogue`/`visual`/`speaker`）、`pause_comic`、`delete_comic`；
   - **插件与声明式扩展热重载（`studio_extensions.py`，2 个）**：`list_extensions`、`reload_extensions`。

---

## 3. 模块化架构与插件扩展体系

自模块化重构起，Drawing Studio 前后端核心大文件已按单一职责原则拆分为高内聚领域子包，并内置**零代码 JSON 声明式扩展（`extensions/*.json`、`data/extensions/*.json`）**、**Python 插件沙箱（`plugins/*.py`、`data/plugins/*.py`）**、**工作流 `ui_schema` 自动参数面板**与**可插拔 Demo 路由表**：

- **完整扩展与插件开发手册**：详见 **[docs/EXTENSIBILITY.md](./docs/EXTENSIBILITY.md)**（含分层架构图、`catalog_items` / `model_packs` / `loader_mappings` / `studio_blueprints` JSON 清单模板、`ui_schema` 自动控件推导、`ExtensionContext` Python 插件示例及 `registerWorkflowCategoryRule` / `registerDemoRoute` 前端扩展接口）。

### 代码结构导航

| 路径 | 职责说明 |
| :--- | :--- |
| [backend/main.py](./backend/main.py) & [backend/routers/](./backend/routers/) | FastAPI 应用入口（生命周期 `lifespan`、中间件鉴权、状态容器与空闲看门狗），11 个领域路由模块：`auth_settings.py`、`extensions_routes.py`、`oauth_routes.py`、`runtime_routes.py`、`llm_routes.py`、`models_routes.py`、`tasks_workflows_routes.py`、`gallery_routes.py`、`manga_routes.py`、`comic_routes.py`、`openai_compat.py` |
| [backend/mcp_gateway.py](./backend/mcp_gateway.py)、[backend/mcp_tools.py](./backend/mcp_tools.py) & [backend/mcp_domains/](./backend/mcp_domains/) | 无状态 Streamable HTTP MCP 网关（`/mcp`、`/api/mcp`，Bearer `ds-...` 专属鉴权与同源校验）及按业务域拆分的 93 个类型化 MCP 工具（经内部 `ASGITransport` 转发，全链路剥离宿主机路径与明文凭据） |
| [backend/extensions.py](./backend/extensions.py) | `ExtensionManager` & `ExtensionContext`：声明式 JSON 清单热重载与 Python 插件加载、异常隔离回滚、自定义路由挂载及生命周期事件分发 |
| [backend/civitai.py](./backend/civitai.py) & [backend/civitai_publish.py](./backend/civitai_publish.py) | Civitai REST v1 全类型搜索、任意链接/Version ID/AIR URN 解析、一键流式拉取至 Google Drive、`0600` Token 持久化、无损 PNG A1111/`Civitai resources` 元数据块注入及官方 `https://mcp.civitai.com/mcp` 图片上传与帖子草稿/发布管理 |
| [backend/huggingface.py](./backend/huggingface.py) | 纯 `httpx` HuggingFace Hub 集成：模型检索（兼容 `huggingface.co` / `hf-mirror.com` 与私有库 Token）、仓库权重文件/尺寸/SHA-256/推荐 Drive 目录解析、零盘直拉 Drive 及受控图库作品/漫画 `.cbz` 的 HTTP Commit + `basic`/`multipart` Git LFS 上传 |
| [backend/auth.py](./backend/auth.py) | `Auth`：scrypt 密码校验、30 天 Session Cookie、可吊销 `ds-...` API Key |
| [backend/oauth_flow.py](./backend/oauth_flow.py) | `OAuthFlowManager`：Google Colab / Drive 全局共享客户端、自动回环监听、设备码、同源回调与凭据导入验活 |
| [backend/database.py](./backend/database.py) | `Database`：SQLite WAL 封装、主表 `records(kind, id, payload)`、二级索引 `gallery_index` 与 `tasks_index`、轻量摘要构造 |
| [backend/runtime.py](./backend/runtime.py) | `OAuth` 与 `Runtime`：Colab OAuth 自动刷新、隧道交互（`/tun/m/*`）、Jupyter Kernel WebSocket 命令执行、断连检测、CU 计费与显存探测 |
| [backend/comfy.py](./backend/comfy.py) | `Comfy`：在 Colab 内核侧执行 ComfyUI HTTP/WS 代理请求、多端口健康探测、Drive 模型独立子进程断点下载到 Colab 磁盘 |
| [backend/drive.py](./backend/drive.py) | `Drive`：Google Drive API v3 客户端、文件夹缓存与项目目录管理、分块上传（含 Resumable 会话）、`'llm'` 分类扫描与下载校验 |
| [backend/model_catalog.py](./backend/model_catalog.py) | 可扩展公开模型目录（`register_catalog_item` / `register_model_pack`）、`MODEL_PACKS`、工作流缺模映射与 URL 解析 |
| [backend/model_downloader.py](./backend/model_downloader.py) | `DriveModelDownloader`：`server` 零本地落盘流式直传与 `colab` 机房高速中转下载至 Drive（含 SHA-256 校验与 SSRF 防护） |
| [backend/llm_runtime.py](./backend/llm_runtime.py) & [colab/llm_bootstrap.py](./colab/llm_bootstrap.py) | `LlmRuntime` 与 GPU 启动器：支持 `llama_cpp` / `ninfer` 双引擎、Qwen4 L4 256K / G4 512K、Essay Humanizer v2.0、Drive 缓存优先与可选 `frpc` 隧道 |
| [backend/workflows.py](./backend/workflows.py) & [backend/workflow_engine/](./backend/workflow_engine/) | `WorkflowStore` 门面与子引擎：`schema.py`（`ui_schema` 推导与参数应用）、`registry.py`（动态加载器映射与 `WorkflowMutator`）、`ui_converter.py`、`regional.py`、`h3_video.py`、`seedvr2.py`、`node_adapters.py`、`builtins.py` |
| [backend/creative_studio.py](./backend/creative_studio.py) & [backend/studio_engine/](./backend/studio_engine/) | 漫画 / 同人志 / AI 短剧工业化流水线引擎：服务端角色库与版本快照、全自动多页剧本规划与持久化编排（`comic_plan.py` / `comic_runs.py`）、动态蓝图与拼版版式注册表、0-CU 本地与 LLM 结构化拆镜、半色调网点滤镜与气泡嵌字、`ComicInfo.xml` 标准 `.cbz` 成册与条漫长图导出 |
| [backend/tasks.py](./backend/tasks.py) | `Tasks`：持久化任务队列、双端口并发与重任务互斥调度、输入素材上传、ComfyUI 轮询与结果收集归档 |
| [backend/gallery.py](./backend/gallery.py) | `Gallery`：图库归档、WebP 缩略图与高清预览生成、Drive 同步与项目迁移（联动同步 `manga_books.project`）、256MB/512MB LRU 缓存修剪、`ffmpeg` 抽帧与视频拼接（支持分片段裁剪/音量/字幕烧录） |
| [backend/manga.py](./backend/manga.py) & [backend/routers/manga_routes.py](./backend/routers/manga_routes.py) | 漫画章节 / 同人志 / 条漫书架领域服务与 `/api/manga*` 路由：按项目+话号连续页码自动成册、删图影响预检与残本导出保护、跨设备阅读进度与书签同步、画廊与漫画页分离判定、同系列上下话关联、`ComicInfo.xml` 往返解析与 `.cbz` 导入导出 |
| [colab/bootstrap.py](./colab/bootstrap.py) | 注入 Colab GPU 执行的启动脚本：克隆/更新 ComfyUI、安装内置及 `extra_custom_nodes` GitHub 白名单节点、链接 RIFE 权重并启动 ComfyUI |
| [web/src/App.jsx](./web/src/App.jsx) | 应用壳层、登录态、导航（绘图/任务/模型/图库 + 机器/设置弹窗）、SSE 事件总线分发与草稿持久化 |
| [web/src/pages/Draw.jsx](./web/src/pages/Draw.jsx) & [web/src/components/draw/](./web/src/components/draw/) | 绘图/视频/精修工作台编排壳层，搭配 `DrawRecentStrip.jsx`（最近产出快捷条）、`WorkflowCustomParamsPanel.jsx`（`ui_schema` 动态控件）、`H3VideoMatrixSection.jsx`、`RegionalComicSection.jsx`、`LoraMountPanel.jsx`、`MissingModelsNotice.jsx` 等组件 |
| [web/src/components/CreativeStudioModal.jsx](./web/src/components/CreativeStudioModal.jsx) & [web/src/components/studio/](./web/src/components/studio/) | 全自动多页与四车间创作工坊套件：`ComicWorkshop.jsx`、`ComicPage.jsx`、`useComicJob.js`、`ProjectCenter.jsx`、`projectDrafts.js`、`PageLayoutEditor.jsx`、`AssetThumbPicker.jsx`、`useCreativeStudioState.js`、`studioActions.js`、`CharacterBiblePanel.jsx`、`StoryboardDirectorPanel.jsx`、`ShotProductionPanel.jsx`、`FinalizerPanel.jsx`、`DramaVideoFinalizer.jsx`、`OrderedAssetChecklist.jsx`（配合 [web/src/creativeStudio.js](./web/src/creativeStudio.js) 与 [web/src/creative-studio.css](./web/src/creative-studio.css)） |
| [web/src/components/AgentAccess.jsx](./web/src/components/AgentAccess.jsx) & [web/src/agentAccess.js](./web/src/agentAccess.js) & [web/src/clipboard.js](./web/src/clipboard.js) | 统一「API 密钥与 MCP」接入中心（4 类 MCP 客户端配置生成、0 CU 在线握手与工具探测、交互式 `cURL`/`Python` 代码示例、请求日志）及纯 HTTP 剪贴板兼容工具 |
| [web/src/components/CivitaiPanel.jsx](./web/src/components/CivitaiPanel.jsx) & [web/src/civitaiHelpers.js](./web/src/civitaiHelpers.js) | Civitai 在线搜索/解析/直拉面板、内嵌 `IntegrationsTokenBar`（Civitai / HuggingFace Token 配置）、触发词切换辅助、API 代码示例构建器及全站移动端响应式样式 [web/src/civitai-mobile.css](./web/src/civitai-mobile.css) |
| [web/src/components/Pickers.jsx](./web/src/components/Pickers.jsx) & [web/src/components/pickers/](./web/src/components/pickers/) | 模块化选择器套件：`WorkflowPicker.jsx`、`ModelPicker.jsx`、`LoraPicker.jsx`、`UpscalePicker.jsx`、`PromptParserModal.jsx`、`shared.jsx` |
| [web/src/domain/](./web/src/domain/) & [web/src/taskData.js](./web/src/taskData.js) | 前端领域逻辑与工作流分类规则注册表：`workflowRegistry.js`（`registerWorkflowCategoryRule`、`normalizeWorkflowUiSchema`）、`workflowInspection.js`、`taskFormatters.js`、`modelSyncState.js` |
| [web/src/demo/](./web/src/demo/) & [web/src/demoApi.js](./web/src/demoApi.js) | 可插拔离线 Demo 路由表分发器：`router.js`（`createDemoRouter` / `registerDemoRoute`）、`coreRoutes.js`、`galleryTaskRoutes.js`、`oauthRoutes.js`、`studioRoutes.js`、`comicRoutes.js` |
| [web/src/pages/Tasks.jsx](./web/src/pages/Tasks.jsx) | 任务列表、实时状态、任务详情快照、耗时/CU 拆解、取消与一键复用 |
| [web/src/pages/Models.jsx](./web/src/pages/Models.jsx) | 模型检索、家族/状态筛选、GPU 同步/批量同步/取消/清缓存、工作流管理与编辑器 |
| [web/src/pages/Gallery.jsx](./web/src/pages/Gallery.jsx) | 画廊（插画）、视频（短剧与片段）与漫画（章节与同人志）顶栏三视图切换、项目文件夹筛选、分页图库、详情弹窗（缩略图→高清预览→全屏原图）、删图缺页预检确认、批量操作（含多选一键编入漫画刊物）、导入与视频拼接弹窗 |
| [web/src/components/MangaBookshelf.jsx](./web/src/components/MangaBookshelf.jsx) & [web/src/components/MangaReader.jsx](./web/src/components/MangaReader.jsx) | 独立「漫画 · 章节与同人志」书架（刊物编排、页序调整、未成册发现、`.cbz` 导入导出）与全屏沉浸式漫画阅读器（右翻/左翻/双页跨页/条漫卷轴、真实布局缩放、进度记忆与上下话切换，配合 [web/src/mangaUtils.js](./web/src/mangaUtils.js) 与 [web/src/manga-reader.css](./web/src/manga-reader.css)） |
| [web/src/pages/Machine.jsx](./web/src/pages/Machine.jsx) | GPU 选择与开机/关机/重启/重置控制、CU 配额与显存进度、未授权快捷跳转与运行时日志 |
| [web/src/pages/Settings.jsx](./web/src/pages/Settings.jsx) | Android 客户端运行模式切换（内置/远程）、主题切换、内嵌 Colab/Drive OAuth 授权面板、Drive 根目录与自动瘦身、运行模式/并发数/空闲关机配置、内嵌 `AgentAccess`（API 密钥与 MCP 接入中心）、管理员密码修改 |
| [web/src/components/OAuthPanel.jsx](./web/src/components/OAuthPanel.jsx) | Google Colab & Drive 极简一键授权向导面板（全局共享客户端、`127.0.0.1` 自动回环回调、流状态轮询、远程剪贴板绑定、Device Flow、`drive.file` 权限模式、JSON 导入与连通性测试） |
| [web/src/oauthHelpers.js](./web/src/oauthHelpers.js) | GCP `client_secret*.json` 与已有凭据 JSON 解析校验辅助 |
| [web/src/machineState.js](./web/src/machineState.js) | 运行时状态判定与前端展示语义映射（`v1.0.42` 新增） |
| [web/src/mossLayout.js](./web/src/mossLayout.js) | MOSS 坐标排版预设、16 倍数吸附、编译/反编译、缩放与冲突负向词清理 |
| [web/src/promptParser.js](./web/src/promptParser.js) | 混排文档多提示词批量解析器（支持 Markdown/代码围栏/参数表与防笔记污染） |
| [web/src/promptBatchParams.js](./web/src/promptBatchParams.js) | 批量参数合并、MOSS Base/SFT 检测与参数警报规则 |
| [web/src/h3Video.js](./web/src/h3Video.js) | H3 视频模式识别、分辨率与帧率选项及提交载荷构建 |
| [ops/import_workflows.py](./ops/import_workflows.py) | 无第三方依赖的公开工作流批量导入脚本（支持 `--dry-run`） |
| [ops/download_models.py](./ops/download_models.py) & [ops/deploy_llm.py](./ops/deploy_llm.py) | 无第三方依赖的终端 CLI：批量下载模型到 Drive（支持 `--civitai` 链接/ID/AIR 解析直拉、工作流缺模、Pack 与 HF-Mirror）、一键部署 LLM 并校验 `/v1/chat/completions` |
| [ops/register_h3_ab.py](./ops/register_h3_ab.py) | 专项注册 H3 工作流并核对缺失 FL2VA 模型的脚本 |
| [ops/install_frame_interpolation.py](./ops/install_frame_interpolation.py) | 在就绪 GPU 上在线安装 `ComfyUI-Frame-Interpolation` 并重启 ComfyUI |
| [ops/h3_gpu_control.py](./ops/h3_gpu_control.py) | 容器内通过 stdin 向运行中 Colab GPU 内核发送受控诊断代码 |
| [ops/backup.sh](./ops/backup.sh) | 使用 SQLite Online Backup API 安全备份数据库、配置/凭据、扩展插件与工作流 |
| [ops/package-release.sh](./ops/package-release.sh) | 跨平台发行包构建器（生成 `prebuilt` / `windows` / `macos` / `android-termux` 压缩包、`termux-oneclick.sh` 与 `.sha256` 校验清单） |
| [ops/install-termux.sh](./ops/install-termux.sh) & [ops/termux-oneclick.sh](./ops/termux-oneclick.sh) | Android Termux 纯 Python 环境安装器、一行命令全自动部署启动脚本、唤醒锁与桌面 Widget 脚本 |
| [android/](./android/README.md) | 一体化全栈 Android APK 工程（`com.tizenry.drawingstudio`，Chaquopy Python 3.12 + FastAPI + React + 前台保活服务 + 原生下载/OAuth 桥） |

---

## 4. API 端点与数据结构摘要

### 4.1 公开与鉴权路由

- **公开路由**：`GET /api/health`、`GET /api/auth/status`、`POST /api/auth/login`；以及由一次性高熵 `state` 令牌防护的 Google OAuth 回调端点 `GET /api/oauth/colab/callback`、`GET /api/oauth/drive/callback`。
- **MCP 路由**（`GET/POST/DELETE /mcp`、`/mcp/`、`/api/mcp`、`/api/mcp/`）：仅接受 `Authorization: Bearer ds-...` API Key（拒绝 `drawing_session` Cookie 防跨站调用，并校验单一 `Host` 与同源 `Origin`），请求耗时与状态码同步写入 `requests` 审计表。
- **其余全部路由**（`/api/*`、`/v1/*`、`/comfy/*`、WS `/comfy/ws`）必须携带有效 `drawing_session` Cookie 或 `Authorization: Bearer ds-...`。

### 4.2 核心 API 分组

| 分组 | 端点 |
| :--- | :--- |
| 鉴权与设置 | `GET /api/health`、`GET /api/auth/status`、`POST /api/auth/login`、`POST /api/auth/logout`、`GET/PATCH /api/settings`（含 `mcp_available`）、`GET/POST /api/keys`、`DELETE /api/keys/{key_id}`、`GET /api/requests`、`GET /api/events` |
| MCP 网关 (`Streamable HTTP`) | `GET/POST/DELETE /mcp`、`GET/POST/DELETE /api/mcp`（93 个全站业务域工具：绘图运行时/多账号抢卡/CU 账本 9 个、Colab LLM 运行时/多账号抢卡与 `llm_chat` 9 个、工作流 `ui_schema`/预设/全参数任务 13 个、模型库/目录/下载/GPU 同步 11 个、Civitai & HuggingFace 检索拉取发帖上传 13 个、图库/项目/视频拼接抽帧 13 个、漫画书架与进度 5 个、四阶段创作工坊与全自动多页漫画 18 个、插件扩展自省与热重载 2 个） |
| OAuth 一键授权 | `GET /api/oauth/status`（含 `deployment_hint`）、`POST /api/oauth/client`、`GET /api/oauth/flows/{flow_id}`、`GET/POST /api/oauth/colab/accounts`、`DELETE /api/oauth/colab/accounts/{account_id}`、`POST /api/oauth/colab/active`、`POST /api/oauth/{purpose}/start`、`POST /api/oauth/{purpose}/exchange`、`GET /api/oauth/{purpose}/callback`、`POST /api/oauth/{purpose}/import`、`POST /api/oauth/{purpose}/test`、`DELETE /api/oauth/{purpose}` |
| 运行时与额度 | `GET /api/runtime`、`GET /api/runtime/accounts`、`GET /api/runtime/gpus`、`GET /api/runtime/logs`、`POST /api/runtime/start`、`POST /api/runtime/stop`、`POST /api/runtime/reset`、`POST /api/runtime/recover`、`POST /api/runtime/restart`、`GET /api/cu/summary`、`POST /api/cu/reset-totals` |
| LLM Studio | `GET /api/llm/presets`、`GET /api/llm/runtime`、`GET /api/llm/runtime/gpus`、`GET /api/llm/runtime/logs`、`PATCH /api/llm/config`、`POST /api/llm/runtime/{start,stop,reset,restart}`、`GET /api/llm/deploy-script`、`ANY /api/llm/v1/*` |
| 模型、Civitai、HuggingFace 与工作流 | `GET /api/models`、`GET /api/loras`、`GET/POST /api/integrations/tokens`、`GET/POST /api/civitai/config`、`GET /api/civitai/search`、`POST /api/civitai/resolve`、`POST /api/civitai/pull`、`POST /api/civitai/upload`、`POST /api/civitai/posts`、`GET /api/civitai/posts/{post_id}`、`POST /api/civitai/posts/{post_id}/publish`、`GET /api/huggingface/search`、`POST /api/huggingface/resolve`、`POST /api/huggingface/pull`、`POST /api/huggingface/upload`、`GET /api/models/catalog`、`GET /api/models/workflow-missing/{workflow_id}`、`GET/POST /api/models/downloads`、`POST /api/models/downloads/{job_id}/{cancel,retry}`、`DELETE /api/models/downloads/{job_id}`、`POST /api/models/scan`、`PATCH/DELETE /api/models/{model_id}`、`POST /api/models/{model_id}/sync`、`POST /api/models/sync-batch`、`POST /api/models/sync/cancel`、`DELETE /api/models/{model_id}/cache`、`GET/POST /api/workflows`、`POST /api/workflows/sync-defaults`、`GET/DELETE /api/workflows/{workflow_id}`、`GET /api/seedvr2/catalog`、`GET/POST /api/presets`、`DELETE /api/presets/{preset_id}` |
| 任务与上传 | `GET/POST /api/tasks`、`GET /api/tasks/{task_id}`、`POST /api/tasks/{task_id}/cancel`、`POST /api/uploads`、`GET /api/uploads/{filename}` |
| 图库与媒体 | `GET /api/gallery`（支持 `exclude_manga`）、`GET/POST /api/gallery/projects`（含 `gallery_only` 分离统计）、`PATCH/DELETE /api/gallery/projects/{project_name}`、`POST /api/gallery/sync`、`POST /api/gallery/prune-local`、`POST /api/gallery/import`、`POST /api/gallery/batch`（删除支持 `confirm_manga`）、`POST /api/gallery/delete-impact`、`POST /api/gallery/concat`、`GET/PATCH/DELETE /api/gallery/{id}`（删除支持 `confirm_manga`）、`GET /api/gallery/{id}/thumbnail`、`GET /api/gallery/{id}/preview`、`GET /api/gallery/{id}/download`、`GET /api/gallery/{id}/media`、`POST /api/gallery/{id}/extract-frame`、`POST /api/gallery/{id}/archive` |
| 漫画与同人志书架 | `GET/POST /api/manga`、`POST /api/manga/import-cbz`、`GET/PATCH/DELETE /api/manga/{book_id}`（兼容别名 `/api/manga/books/{book_id}`）、`PUT/POST /api/manga/{book_id}/progress`（兼容 `/api/manga/books/{book_id}/progress`）、`GET /api/manga/{book_id}/cbz`（支持 `allow_incomplete`） |
| OpenAI & ComfyUI | `GET /v1/models`、`GET /v1/models/{model_id}`、`POST /v1/chat/completions`、`POST /v1/completions`、`POST /v1/embeddings`、`POST /v1/responses`、`POST /v1/responses/input_tokens`、`POST /v1/images/generations`、`POST /v1/images/edits`、`ANY /comfy/{path}`、`WS /comfy/ws` |
| 创作工坊、全自动多页与插件扩展 | `GET/POST /api/studio/characters`、`PATCH/DELETE /api/studio/characters/{char_id}`、`GET/POST /api/studio/versions`、`GET/DELETE /api/studio/versions/{version_id}`、`GET/POST /api/studio/comics`、`GET/DELETE /api/studio/comics/{key}`、`PATCH /api/studio/comics/{key}/panels/{page}/{index}`（REST 路径 `page`/`index` 从 `0` 起始，MCP 工具从 `1` 起始）、`POST /api/studio/comics/{key}/pause`、`POST /api/studio/comics/{key}/start`、`GET /api/studio/blueprints`、`POST /api/studio/storyboard`、`POST /api/studio/stage-upload`、`POST /api/studio/compose-page`、`POST /api/studio/export-booklet`、`GET /api/extensions`、`POST /api/extensions/reload`、`ANY /api/ext/{plugin_id}/*` |

### 4.3 SQLite 存储结构（`data/studio.sqlite3`）

- **`records(kind, id, payload)`**：核心 JSON 文档表，共存放 14 类文档（`kind`）：`settings`、`sessions`、`keys`、`models`、`presets`、`projects`、`tasks`、`gallery`、`manga_books`、`reading_progress`、`studio_characters`、`studio_versions`、`studio_comics`、`requests`。
- **`gallery_index`**：由 `Database` 自动维护与回填的图库检索索引（含 `is_manga` 漫画页分离标记列，旧库启动时自动重建补齐），剥离庞大的 `api_workflow` / `model_snapshot`，加速按 `project`、`media_type`、`favorite`、`exclude_manga`、`model`、`lora`、`tag`、`date`、`q` 的分页查询与 `gallery_only` 统计。
- **`tasks_index`**：任务检索与状态计数索引，支持快速分页与活动任务统计。
- **工作流存储**：自定义与导入工作流以独立 `.json` 文件持久化在 `data/workflows/<id>.json`。

---

## 5. 参数硬约束速查

1. **MiniMax H3 视频**：
   - `width`、`height` 须为 **`32` 的正整数倍**（`32..16384`）。
   - 采样 `fps` 固定 **`24`**；`length`（`5..3600`）与 `duration_seconds` 自动向上对齐至 **`5 + 17k`**。
   - `continue_frames`（路线 B 尾段续写）须满足 `17k + 5` 且严格小于本段总 `length`。
   - `ref_images` / `keyframes` 最多 **9 张**。
2. **SeedVR2 视频精修（`video-seedvr2`）**：
   - `resolution` 为 `128..4096` 偶数（默认 `1080`）；`max_resolution` 为 `0` 或 `128..8192` 偶数。
   - `frame_batch_size` 须满足 **`4k + 1`**（`1..65`，默认 `5`）；`temporal_overlap`（`0..16`）须严格小于 `frame_batch_size`。
   - `color_correction` 允许值：`lab`、`wavelet`、`wavelet_adaptive`、`hsv`、`adain`、`none`。
3. **MOSS 排版与流调度**：
   - 坐标排版画布宽高推荐为 **`16` 的正整数倍**；`shift` 范围 `0..100`（MOSS Base 默认 `5.0`，MOSS SFT 默认 `3.5`）。
4. **项目名称校验**：
   - 长度 `<= 80` 字符，不允许包含 `/`、`\`、控制字符（`< 32`）以及保留值 `__none__`、`.`、`..`。
5. **漫画书架、全自动多页与工坊快照约束**：
   - 单册漫画/同人志与工坊打包页数上限：`300` 页（`MAX_BOOKLET_PAGES = 300`）；CBZ 导入包总体积上限 `200 MB`、单页解压上限 `40 MB`；单册书签最多保存 `30` 条，`scroll_ratio` 范围 `[0.0, 1.0]`。
   - 全自动多页漫画（`/api/studio/comics`）：剧本最多 `100,000` 字、每部作品最多 `16` 个固定角色、单次最多 `300` 页、每页 `1..5` 格、单页拼版最多 `12` 格、单格对白最多 `36` 字且不含换行；写操作与启动均执行乐观锁 `revision` 校验（版本不匹配或运行中修改返回 `HTTP 409`）。
   - 创作工坊角色库单次批量导入上限 `200` 个角色；项目版本快照（`/api/studio/versions`）序列化体积上限 `2 MB`（超限返回 `HTTP 413`）；MCP Streamable HTTP 请求体上限 `512 KiB`。

---

## 6. 公开版脱敏与清理记录

为确保代码仓库可安全分发与后续开源，本次整理已完成以下清理：

1. **彻底剔除两个自制私有 LoRA 及专属工作流**：
   - 剔除原私人画风 LoRA（古风绘本风格 LoRA 系列）及其 5 个绑定工作流（原 MOSS Base/SFT、Krea2+MOSS 双采、Anima/Illustrious SeedVR2 打包工作流），并替换为可直接基于公开底模运行的 5 个工作流：`moss-base.json`、`moss-sft.json`、`krea2-moss-dual.json`、`pack-anima-seedvr2.json`、`pack-illustrious-seedvr2.json`。
   - 确保不含自制游戏立绘 CG LoRA 及对应特调工作流；保留 `hsr-style-3066017.json` 中来自 Civitai 的公开模型 `anima_hsr_cg.safetensors`（Civitai 2727585）。
   - 同步清理前端预设/排版/徽章及前后端测试夹具中的私有 LoRA 名称、触发词与个人角色示例。
2. **移除历史私有运维/快照文件**：
   - 删除 `Dockerfile.1.0.27-layer`、`SOURCE.md`、`ops/ROLLBACK-README.md`、`ops/register.py`、`ops/drive_import.py`。
   - 参数化 `ops/backup.sh` 与 `ops/register_h3_ab.py`，去除内部目录与私人 Google Drive 文件 ID 硬编码，新增标准化的 `ops/import_workflows.py`。
3. **凭据隔离**：
   - 源码树完全不含任何生产数据库、`data/`、`config/private/*.json`、`.env`、管理员密码或 API Key。

---

## 7. 运维、备份、升级与回滚指引

### 7.1 数据备份（含 SQLite WAL 铁律）

权威持久化状态位于宿主机的：
- `./data/studio.sqlite3`（以及 WAL/SHM 文件）
- `./data/workflows/`、`./data/extensions/`、`./data/plugins/`
- `./data/admin-password`、`./data/runtime.json`、`./data/llm_runtime.json`、`./data/llm_config.json`、`./data/cu_ledger.json`、`./data/model_downloads.json`
- `./config/private/colab.json`（及多账号 `./config/private/colab-*.json`）、`./config/private/drive.json`、`./config/private/oauth_client.json`、`./config/private/integrations.json`

**切勿直接热拷贝运行中的 `.sqlite3` 单文件而忽略 `-wal`！** 请始终使用内置在线备份脚本或先停容器后再完整复制：

```bash
STUDIO_DIR=/opt/drawing-studio bash ops/backup.sh
```

### 7.2 升级与回滚检查清单

1. **升级前检查**：
   - 查询 `GET /api/tasks?status=running` 与 `GET /api/tasks?status=queued` 确认无活跃或排队中的推理任务。
   - 查询 `GET /api/runtime` 确认无正在进行的模型同步；升级控制面容器本身不会销毁已启动的 Colab GPU，但尽量避免在模型传输中重启。
2. **执行构建与更新**：
   - 先运行 `ops/backup.sh` 完成在线备份。
   - 执行 `docker compose build && docker compose up -d`。
3. **上线后验收**：
   - 验证 `GET /api/health` 返回 `{"ok": true, "version": "1.1.2"}`。
   - 验证登录态、`/api/runtime` 状态接管、`GET /api/gallery?page=1&limit=12` 列表及视频播放（206 Range）。
4. **回滚方法**：
   - 若需回滚，先在无活跃任务时停止容器，切回旧镜像版本并恢复升级前备份的 `data/` 与 `compose.yaml`，再启动容器。
