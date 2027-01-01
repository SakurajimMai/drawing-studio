# Drawing Studio 模块化架构与插件扩展开发指南

本文档面向需要在 **Drawing Studio** 上新增模型生态、接入第三方 ComfyUI 自定义节点、定制漫剧/同人志创作流水线或编写后端插件的开发者。通过分层解耦架构与双轨扩展引擎，绝大多数定制需求均可实现**零核心源码侵入**（升级主仓库代码不冲突、热重载即时生效）。

---

## 1. 分层模块化架构总览

Drawing Studio 前后端采用职责单一的分层包结构，所有历史公共导入路径（如 `backend.main`、`backend.workflows`、`backend.creative_studio`、`web/src/taskData.js`、`web/src/components/Pickers.jsx`、`web/src/demoApi.js`）均保留 100% 向后兼容门面导出。

```mermaid
flowchart TD
  subgraph Frontend["前端工作台 (web/src)"]
    DrawPage["pages/Draw.jsx + components/draw/*<br/>(绘图台壳层 + DrawRecentStrip + WorkflowCustomParamsPanel)"]
    PickersPkg["components/Pickers.jsx + components/pickers/*<br/>(Workflow / Model / LoRA / Upscale 选择器)"]
    StudioPkg["components/CreativeStudioModal.jsx + components/studio/*<br/>(全自动多页 ComicWorkshop + 项目中心 + 四车间创作工坊)"]
    GalleryPkg["pages/Gallery.jsx + components/MangaBookshelf & MangaReader<br/>(画廊/视频/漫画三视图分离书架与沉浸式阅读器)"]
    AgentPkg["components/AgentAccess.jsx + agentAccess.js + clipboard.js<br/>(API 密钥与 MCP 接入面板 + HTTP 剪贴板兼容)"]
    DomainPkg["domain/* + taskData.js<br/>(workflowRegistry 分类规则与 ui_schema 推导)"]
    DemoPkg["demo/* + demoApi.js<br/>(router.js 路由表分发 + oauth / studio / comic / galleryTask / core 离线模拟)"]
  end

  subgraph Backend["FastAPI 控制面 (backend)"]
    MainApp["main.py + routers/*<br/>(应用入口、鉴权中间件与 11 个领域路由模块)"]
    McpGw["mcp_gateway.py + mcp_tools.py + mcp_domains/*<br/>(无状态 Streamable HTTP MCP 网关 · 93 个全站工具)"]
    ExtMgr["extensions.py (ExtensionManager)<br/>(JSON 声明式扩展清单 + Python 插件沙箱)"]
    WfEngine["workflows.py + workflow_engine/*<br/>(ui_schema 引擎 / 加载器注册表 / Graph Mutator / 分区与H3适配)"]
    StudioEngine["creative_studio.py + studio_engine/*<br/>(蓝图模板注册表 / 拆镜 / 全自动多页 comic_plan & comic_runs / 嵌字 / CBZ)"]
    GalleryEngine["gallery.py + manga.py<br/>(三层分级图库 / 按话连续页码成册 / 成品保护与阅读同步)"]
    CatalogMod["model_catalog.py + model_downloader.py<br/>(可扩展模型目录、资源包与 0 本地落盘 Drive 直传)"]
  end

  subgraph ExtDirs["零侵入扩展目录 (extensions & plugins)"]
    JsonManifests["extensions/*.json & data/extensions/*.json<br/>(零代码声明式清单 · 支持在线热重载)"]
    PyPlugins["plugins/*.py & data/plugins/*.py<br/>(Python 插件 register(ctx) · 异常隔离与自动回滚)"]
  end

  JsonManifests --> ExtMgr
  PyPlugins --> ExtMgr
  ExtMgr --> WfEngine
  ExtMgr --> StudioEngine
  ExtMgr --> CatalogMod
  ExtMgr --> MainApp
  McpGw --> MainApp
  AgentPkg --> MainApp
  DrawPage --> DomainPkg
  PickersPkg --> DomainPkg
  DrawPage --> MainApp
  StudioPkg --> StudioEngine
  StudioEngine --> GalleryEngine
  GalleryPkg --> GalleryEngine
  DemoPkg -. "__DEMO_MODE__ 离线构建" .-> DrawPage
```

### 核心模块目录对照表

| 层级 | 模块路径 | 核心职责 |
| :--- | :--- | :--- |
| **后端入口与路由** | `backend/main.py`、`backend/routers/` | `main.py` 聚焦生命周期、鉴权与状态容器；11 个领域路由拆分为 `auth_settings.py`、`extensions_routes.py`、`oauth_routes.py`、`runtime_routes.py`、`llm_routes.py`、`models_routes.py`、`tasks_workflows_routes.py`、`gallery_routes.py`、`manga_routes.py`、`comic_routes.py`、`openai_compat.py` |
| **MCP 网关与领域工具包** | `backend/mcp_gateway.py`、`backend/mcp_tools.py`、`backend/mcp_domains/`、`backend/civitai_publish.py`、`backend/huggingface.py` | 无状态 Streamable HTTP MCP 服务端（`/mcp`、`/api/mcp`，共用 `ds-...` API 密钥鉴权），仅在 `has_mcp_sdk()` 为真时按需导入领域注册器，通过 `httpx.ASGITransport` 进程内转发复用全部 REST 校验与插件钩子，暴露覆盖全站八大业务域的 93 个类型化工具（含双运行时/多账号并发抢 GPU/CU 账本、LLM 对话、工作流 `ui_schema`、模型库/下载/GPU 同步、Civitai/HF 拉取发帖上传、图库/项目/视频处理、漫画书架、四阶段工坊/多页漫画与 `list_extensions`/`reload_extensions`） |
| **插件与扩展中心** | `backend/extensions.py` | `ExtensionManager` 与 `ExtensionContext`：扫描 `extensions/*.json`、`data/extensions/*.json` 与 `plugins/*.py`、`data/plugins/*.py`，提供故障隔离、注册回滚与热重载 |
| **工作流编译引擎** | `backend/workflows.py`、`backend/workflow_engine/` | `schema.py`（`ui_schema` 推导与参数注入）、`registry.py`（加载器节点映射与 `WorkflowMutator`）、`ui_converter.py`、`regional.py`、`h3_video.py`、`seedvr2.py`、`node_adapters.py`、`builtins.py` |
| **创作工坊引擎** | `backend/creative_studio.py`、`backend/studio_engine/` | `blueprints.py`（动态流水线蓝图与拼版版式注册表）、`storyboard.py`（0-CU 本地结构化与 LLM 拆镜）、`comic_plan.py`（全自动多页分话分页与镜头规划）、`comic_runs.py`（多页漫画持久化队列编排、乐观锁修订与自动上架）、`compositor.py`（半色调网点滤镜与气泡嵌字）、`exporters.py`（`ComicInfo.xml` 标准 `.cbz` 与条漫长图） |
| **图库与漫画书架引擎** | `backend/gallery.py`、`backend/manga.py` | 三层分级图库与 Drive 项目目录同步、画廊与漫画页 `is_manga` 二级索引隔离、按项目+话号连续页码自动成册、删图影响预检与残本导出保护、跨设备阅读进度/书签同步及安全 `.cbz` 往返导入导出 |
| **前端领域与注册表** | `web/src/domain/`、`web/src/taskData.js` | `workflowRegistry.js`（数据驱动分类规则 `registerWorkflowCategoryRule` 与 `normalizeWorkflowUiSchema`）、`workflowInspection.js`、`taskFormatters.js`、`modelSyncState.js` |
| **绘图台与选择器** | `web/src/components/draw/`、`web/src/components/pickers/` | `DrawRecentStrip.jsx`（最近产出快捷条）、`WorkflowCustomParamsPanel.jsx`（动态扩展参数表单）、`H3VideoMatrixSection.jsx`、`RegionalComicSection.jsx`、`LoraMountPanel.jsx`、`MissingModelsNotice.jsx` 及独立 Picker 组件 |
| **全自动多页与四车间工坊** | `web/src/components/studio/` | `ComicWorkshop.jsx` / `ComicPage.jsx` / `useComicJob.js`（全自动多页漫画工坊）、`ProjectCenter.jsx` / `projectDrafts.js`（分章节草稿、服务端角色库与版本快照）、`PageLayoutEditor.jsx`（可视化分格与气泡排版）、`AssetThumbPicker.jsx`（缩略图素材选择器）、`useCreativeStudioState.js`、`studioActions.js`、`CharacterBiblePanel.jsx`、`StoryboardDirectorPanel.jsx`、`ShotProductionPanel.jsx`、`FinalizerPanel.jsx`、`DramaVideoFinalizer.jsx`、`OrderedAssetChecklist.jsx` |
| **图库与漫画书架阅读器** | `web/src/pages/Gallery.jsx`、`web/src/components/{MangaBookshelf,MangaReader}.jsx`、`web/src/mangaUtils.js` | 画廊（插画）、视频（短剧与片段）、漫画（章节与同人志）三视图分离工作台、系列合集书架与全屏沉浸式阅读器（RTL/LTR/双页跨页/条漫卷轴、缓存保活与有界回退） |
| **API 密钥与 MCP 接入** | `web/src/components/AgentAccess.jsx`、`web/src/agentAccess.js`、`web/src/clipboard.js` | 统一 `ds-...` 密钥管理、4 类 MCP 客户端配置生成、0 CU 在线协议握手探测、交互式 `cURL`/`Python` 代码示例及纯 HTTP 非安全上下文剪贴板回退 |
| **可插拔离线 Demo** | `web/src/demo/`、`web/src/demoApi.js` | `router.js`（支持 `:param` 占位符的权重路由表 `registerDemoRoute`）、`coreRoutes.js`、`galleryTaskRoutes.js`、`oauthRoutes.js`、`studioRoutes.js`、`comicRoutes.js` |

---

## 2. 零代码 JSON 声明式扩展 (`data/extensions/*.json`)

无需修改任何 Python 或 React 代码，只需在仓库 `extensions/` 或持久化目录 `data/extensions/` 下放入任意 `.json` 文件，即可一次性扩展：

1. **`catalog_items`**：向「模型下载器 → 公开目录」注册新模型（自动生成 HuggingFace 下载直链，支持 SHA-256 校验与 Drive 0 本地落盘流式上传）；
2. **`model_packs`**：注册一键下载资源包套装；
3. **`loader_mappings`**：向缺模检查器与同步引擎声明第三方 ComfyUI 加载器节点（`(class_type, input_field) -> kind`）；
4. **`studio_blueprints` & `page_templates`**：向「创作工坊」新增专属流水线标签页与自定义漫画分格拼版版式（前端 `StudioPipelineHeader` 与版式选择器会自动渲染，无任何硬编码 ID 过滤）；
5. **`workflows`**：随扩展下发预置 ComfyUI 工作流（仅在本地不存在同 ID 工作流时增量写入，绝不覆盖用户修改）。

### 可直接运行的完整示例：`data/extensions/cyber_webtoon_pack.json`

```json
{
  "id": "cyber-webtoon-pack",
  "name": "赛博条漫与 WanVideo 扩展包",
  "version": "1.0.0",
  "author": "Studio Team",
  "description": "免改源码扩展自定义加载器、模型资源包、条漫拼版模板与工坊蓝图",
  "enabled": true,

  "loader_mappings": [
    {
      "class_type": "WanVideoModelLoader",
      "input_field": "model",
      "kind": "diffusion_models"
    },
    {
      "class_type": "IPAdapterUnifiedLoader",
      "input_field": "preset",
      "kind": "controlnet"
    }
  ],

  "catalog_items": [
    {
      "id": "ext-cyber-neon-lora",
      "name": "Cyberpunk Neon Lineart LoRA v2",
      "filename": "cyber_neon_lineart_v2.safetensors",
      "kind": "loras",
      "category": "image",
      "family": "Illustrious",
      "repo_id": "example-org/cyber-neon-lora",
      "repo_path": "cyber_neon_lineart_v2.safetensors",
      "revision": "main",
      "approx_gb": 0.21,
      "recommended": true,
      "notes": "高对比赛博霓虹边缘光画风 LoRA",
      "tags": ["Cyberpunk", "Webtoon", "LoRA"]
    }
  ],

  "model_packs": {
    "cyber-webtoon-starter": {
      "name": "赛博条漫入门包",
      "category": "image",
      "description": "一键拉取赛博霓虹条漫配套 LoRA 资源",
      "model_ids": ["ext-cyber-neon-lora"]
    }
  },

  "page_templates": {
    "cyber-diagonal-3": {
      "name": "赛博竖屏三连快切（960×2400）",
      "category": "comic",
      "canvas_width": 960,
      "canvas_height": 2400,
      "reading_order": "ltr",
      "description": "适合霓虹夜景建立、近景台词与底部大特写的竖屏三格",
      "panels": [
        { "label": "第1镜 · 霓虹远景", "box": [0.04, 0.02, 0.96, 0.30] },
        { "label": "第2镜 · 角色交锋", "box": [0.04, 0.34, 0.96, 0.62] },
        { "label": "第3镜 · 瞳孔定格", "box": [0.04, 0.66, 0.96, 0.98] }
      ]
    }
  },

  "studio_blueprints": {
    "cyber_webtoon": {
      "name": "赛博条漫快制工坊",
      "subtitle": "9:16 竖屏霓虹分镜 → 批量定妆出图 → 三连快切条漫嵌字",
      "default_aspect": "9:16",
      "default_style": "webtoon_color",
      "default_template_id": "cyber-diagonal-3",
      "default_reading_order": "ltr",
      "reference_sources": [
        "竖屏 9:16 移动端滚屏节奏设计",
        "Character Bible 角色锚点 + 霓虹画风 LoRA 自动注入"
      ],
      "recommended_workflows": ["pack-illustrious-seedvr2", "comic-moss-multipanel-hd"],
      "sample_script": "林月：信号塔顶层的防火墙只剩三十秒窗口！\n顾沉：掩护我，我直接接入主控核心！\n蓝色数据洪流在暴雨夜空中轰然点亮。"
    }
  }
}
```

保存文件后，无需重启后端容器，直接调用热重载接口即可立即生效：

```bash
curl -X POST http://127.0.0.1:8790/api/extensions/reload \
  -H "Authorization: Bearer ds-你的API密钥"
```

---

## 3. 自定义工作流 `ui_schema` 自动参数面板

当用户导入复杂的自定义 ComfyUI 工作流（如带 `PAG`、`FreeU`、细节增强强度、动态风格开关或自定义重绘节点）时，无需修改前端代码即可在「绘图工作台」自动渲染分组交互控件（`WorkflowCustomParamsPanel.jsx`）。

系统支持**显式 `ui_schema` 声明**与**`mapping` 零配置自动推导**两种模式：

### 3.1 显式 `ui_schema` 字段规范

在工作流 JSON 顶层添加 `"ui_schema"` 数组，每一项支持以下属性：

| 字段 | 类型 | 说明 |
| :--- | :--- | :--- |
| `key` | `string` | 参数键名（提交任务时写入 `params.custom_params[key]`，后端同时兼容顶层 `params[key]`） |
| `label` | `string` | 绘图页显示的中文/英文名称（省略时自动美化 `key`） |
| `type` | `string` | `"slider"` \| `"number"` \| `"select"` \| `"boolean"` \| `"text"` \| `"textarea"` |
| `target` | `string \| string[]` | ComfyUI 节点输入路径，格式为 `"节点ID.输入字段名"`（也可复用 `mapping[key]`），支持数组一对多同步写入 |
| `default` | `any` | 默认值（省略时自动读取 `workflow` 节点图中的内置初始值，点击「恢复默认」时回填） |
| `min` / `max` / `step` | `number` | 适用于 `slider` 与 `number`，后端在 `apply_ui_schema_params()` 中也会执行上下界裁剪与整型/浮点强转 |
| `options` | `array` | 适用于 `select`，支持 `["euler", "dpmpp_2m"]` 或 `[{"value": "lab", "label": "LAB 色彩校正"}]` |
| `group` | `string` | 参数分组标题（同组控件在绘图页自动聚合展示） |
| `hint` | `string` | 辅助说明文案 |

### 3.2 零配置自动推导（`mapping` 非核心字段）

即使工作流 JSON 未编写 `ui_schema`，只要在 `"mapping"` 中添加了非标准核心字段（标准核心字段为 `prompt`、`negative_prompt`、`seed`、`steps`、`cfg`、`sampler`、`scheduler`、`width`、`height`、`batch_size`、`denoise`、`shift`、`source_image`、`mask_image`、`source_video`、`video_vae`、`length`、`fps`），前后端都会自动读取对应节点的默认值类型：
- `bool` → 自动渲染为 `boolean` 开关；
- `int` / `float` → 自动渲染为 `number` 数值框；
- `str` → 自动渲染为 `text` 文本框。

### 可直接导入的工作流示例（含 `ui_schema`）

```json
{
  "id": "custom-pag-detailer",
  "name": "Illustrious 细节增强 + PAG 注意力引导",
  "mode": "custom",
  "category": "custom",
  "badges": ["PAG引导", "细节精修"],
  "workflow": {
    "1": {
      "class_type": "CheckpointLoaderSimple",
      "inputs": { "ckpt_name": "wai_illustrious_sdxl_v17.safetensors" }
    },
    "2": {
      "class_type": "PerturbedAttentionGuidance",
      "inputs": { "model": ["1", 0], "scale": 2.5 }
    },
    "3": {
      "class_type": "FreeU_V2",
      "inputs": { "model": ["2", 0], "b1": 1.3, "b2": 1.4, "s1": 0.9, "s2": 0.2 }
    }
  },
  "mapping": {
    "prompt": "6.text",
    "negative_prompt": "7.text",
    "seed": "10.seed",
    "steps": "10.steps",
    "cfg": "10.cfg",
    "width": "5.width",
    "height": "5.height",
    "freeu_b1": "3.b1"
  },
  "ui_schema": [
    {
      "key": "pag_scale",
      "label": "PAG 注意力引导强度",
      "type": "slider",
      "target": "2.scale",
      "default": 2.5,
      "min": 0.0,
      "max": 6.0,
      "step": 0.1,
      "group": "细节与结构引导",
      "hint": "提高构图与手部结构稳定性，推荐 1.5 ~ 3.0"
    },
    {
      "key": "tone_preset",
      "label": "色彩阶调风格",
      "type": "select",
      "target": "12.preset",
      "default": "cinematic",
      "options": [
        { "value": "cinematic", "label": "电影感冷暖对比" },
        { "value": "pastel", "label": "清透水彩柔光" },
        { "value": "raw", "label": "原片直出" }
      ],
      "group": "细节与结构引导"
    }
  ]
}
```

> 上述示例中，`pag_scale` 与 `tone_preset` 按 `ui_schema` 渲染为滑块与下拉框，而 `mapping` 中的额外字段 `freeu_b1` 会被自动推导为默认值 `1.3` 的 `number` 输入框。

---

## 4. Python 插件开发指南 (`data/plugins/*.py`)

当声明式 JSON 无法满足动态业务逻辑（如新增自定义 REST API、在提交 ComfyUI 前按条件动态改写节点图、对接外部 Webhook 审计日志）时，可在 `plugins/` 或 `data/plugins/` 下编写 Python 插件（支持单文件 `*.py` 或包目录 `<pkg>/plugin.py`，自动跳过 `_` 开头文件）。

- **安全开关**：环境变量 `DRAWING_ENABLE_PYTHON_PLUGINS` 默认为 `1`；若设为 `0` / `false`，系统仅加载声明式 JSON 清单，彻底禁用 Python 插件执行。
- **故障隔离与事务回滚**：若某个插件在 `register(ctx)` 阶段抛出异常，`ExtensionManager` 会自动卸载该插件已挂载的半成品路由、Graph Mutator 与事件钩子，并将错误记录到 `GET /api/extensions` 的 `errors` 列表中，绝不影响核心服务运行。

### `ExtensionContext` 核心 API 速查

| 方法 / 属性 | 说明 |
| :--- | :--- |
| `ctx.include_router(router, prefix=None)` | 挂载自定义 FastAPI `APIRouter`（未传 `prefix` 时默认挂载至 `/api/ext/<plugin_id>`），自动继承全局 Cookie Session 与 `Bearer ds-...` API Key 鉴权保护 |
| `ctx.register_workflow_mutator(name, fn, *, priority=100, description='')` | 注册 ComfyUI 节点图改写器 `fn(prompt, params, context) -> dict`，在 `WorkflowStore.build()` 末尾按 `priority` 升序依次执行 |
| `ctx.register_loader_mapping(class_type, input_field, model_kind)` | 动态注册第三方 ComfyUI 加载器节点，使缺模探测与 GPU 模型按需同步自动识别 |
| `ctx.register_catalog_item(item)` / `ctx.register_model_pack(pack_id, pack)` | 以编程方式注册公开模型条目与资源包 |
| `ctx.register_studio_blueprint(bp_id, spec)` / `ctx.register_page_template(tpl_id, spec)` | 以编程方式注册创作工坊流水线蓝图与漫画拼版模板 |
| `ctx.on(event_name, callback)` | 监听生命周期钩子（支持同步或 `async def` 回调）：`'startup'`、`'shutdown'`、`'sse_emit'`、`'task_submitted'`、`'model_registered'` |
| `ctx.root_dir` / `ctx.data_dir` / `ctx.get_db()` / `ctx.get_settings()` / `ctx.emit_sse(event, payload)` | 安全访问持久化目录、SQLite 数据库句柄、当前配置与前端 SSE 事件总线 |

### 可直接运行的完整插件示例：`data/plugins/prompt_prefix_audit.py`

```python
from fastapi import APIRouter

PLUGIN_META = {
    "id": "prompt-audit",
    "name": "全局画质前缀注入与任务计数插件",
    "version": "1.0.0",
    "description": "演示自定义 API 路由、WorkflowMutator 节点图改写与任务生命周期监听",
}


def register(ctx):
    stats = {"submitted_tasks": 0}

    # 1. 挂载自定义鉴权 API：GET /api/ext/prompt-audit/stats
    router = APIRouter()

    @router.get("/stats")
    async def get_plugin_stats():
        return {
            "ok": True,
            "plugin": PLUGIN_META["id"],
            "submitted_tasks": stats["submitted_tasks"],
        }

    ctx.include_router(router)

    # 2. 注册 WorkflowMutator：当任务参数传入 auto_quality_tag=True 时自动改写保存前缀
    def tag_save_image_prefix(prompt: dict, params: dict, context: dict) -> dict:
        if not params.get("auto_quality_tag"):
            return prompt
        for node in prompt.values():
            if isinstance(node, dict) and node.get("class_type") == "SaveImage":
                inputs = node.setdefault("inputs", {})
                old_prefix = str(inputs.get("filename_prefix") or "ComfyUI")
                if not old_prefix.endswith("_Audited"):
                    inputs["filename_prefix"] = f"{old_prefix}_Audited"
        return prompt

    ctx.register_workflow_mutator(
        "prompt-audit:save-prefix",
        tag_save_image_prefix,
        priority=120,
        description="按需为 SaveImage 节点追加 _Audited 文件名前缀",
    )

    # 3. 监听任务提交事件（异常隔离，不阻塞主任务队列）
    async def on_task_submitted(payload):
        stats["submitted_tasks"] += 1

    ctx.on("task_submitted", on_task_submitted)
```

### 扩展状态自省与在线热重载调试

```bash
# 1. 查看所有已加载的 JSON 扩展清单、Python 插件、Mutators、加载器映射及异常报告
curl -s http://127.0.0.1:8790/api/extensions \
  -H "Authorization: Bearer ds-你的API密钥" | python3 -m json.tool

# 2. 修改 data/extensions/*.json 后在线热重载声明式扩展（无需重启服务）
curl -s -X POST http://127.0.0.1:8790/api/extensions/reload \
  -H "Authorization: Bearer ds-你的API密钥" | python3 -m json.tool

# 3. 调用上方示例插件挂载的自定义接口
curl -s http://127.0.0.1:8790/api/ext/prompt-audit/stats \
  -H "Authorization: Bearer ds-你的API密钥"
```

---

## 5. 前端分类规则、Colab 节点白名单与 Demo 路由扩展

### 5.1 动态注册前端工作流分类规则 (`registerWorkflowCategoryRule`)

除直接在工作流 JSON 中声明 `"category": "wan_video"` 与 `"category_label": "Wan 视频"` 外，前端扩展模块还可通过 `web/src/domain/workflowRegistry.js`（或从 `web/src/taskData.js` 直接导入）注册高优先级匹配规则，`WorkflowPicker` 会自动生成新的分类筛选标签与卡片徽章：

```javascript
import { registerWorkflowCategoryRule } from './taskData.js';

registerWorkflowCategoryRule({
  id: 'ext:wan-video',
  priority: 85, // 高于默认 fallback (0) 与 creative (70)
  match: { idPrefix: 'wan-', graphIncludes: 'wanvideomodelloader' },
  meta: workflow => ({
    category: 'wan_video',
    categoryLabel: 'Wan 2.1 视频',
    route: workflow.mode || 'video',
    badges: ['WanVideo', '动态扩展'],
  }),
});
```

### 5.2 一行扩展离线预览 Demo 路由 (`registerDemoRoute`)

`web/src/demo/router.js` 提供了支持 `:param` 路径参数、通配符 `*`、静态路由优先匹配以及 Query/JSON Body 自动解析的客户端路由表。为新增后端接口补充 GitHub Pages 离线 Demo 模拟只需一行代码：

```javascript
import { registerDemoRoute } from './demoApi.js';

registerDemoRoute('GET', '/api/ext/prompt-audit/:scope', ({ params, query, state }) => ({
  ok: true,
  scope: params.scope,
  verbose: query.verbose === 'true',
  total_tasks: state.tasks.length,
}));
```

### 5.3 Colab 启动器自定义节点安全扩展 (`extra_custom_nodes`)

若新工作流依赖额外的 GitHub ComfyUI 自定义节点包，`colab/bootstrap.py` 支持在运行时配置中传入 `extra_custom_nodes` 列表。启动器会严格校验：
- 仓库地址必须匹配 `https://github.com/<owner>/<repo>[.git]`（拒绝非 GitHub 源与任何 Shell 元字符注入）；
- 可选的 `commit` / `tag` 必须匹配 `^[A-Za-z0-9._/-]{1,64}$`，在 GPU 实例初始化阶段安全克隆并锁定版本。
