"""Creative Studio blueprints, manga/comic page layout templates, and pluggable preset registries."""
from __future__ import annotations

import copy

MAX_CANVAS_DIM = 4096
MIN_CANVAS_DIM = 320
MAX_WEBTOON_HEIGHT = 16384
MAX_BOOKLET_PAGES = 300

ASPECT_DIMENSIONS = {
    '9:16': (768, 1344),
    '16:9': (1344, 768),
    '2:3': (896, 1280),
    '3:4': (896, 1152),
    '1:1': (1024, 1024),
    '3:2': (1344, 896),
}

BUBBLE_STYLES = [
    {'id': 'speech', 'label': '普通对白气泡'},
    {'id': 'shout', 'label': '爆发呐喊锯齿'},
    {'id': 'thought', 'label': '内心独白云朵'},
    {'id': 'narration', 'label': '旁白方框'},
]

SHOT_TYPES = {
    'ws': {
        'id': 'ws',
        'label': '全景 / 建立镜头 (WS)',
        'prompt_tag': 'wide establishing shot, full environment and spatial context',
        'motion_tag': 'slow cinematic wide pan across the environment',
    },
    'fs': {
        'id': 'fs',
        'label': '全身景 (FS)',
        'prompt_tag': 'full body shot, head-to-toe posture and outfit silhouette',
        'motion_tag': 'steady tracking shot following full body movement',
    },
    'ms': {
        'id': 'ms',
        'label': '中景互动 (MS)',
        'prompt_tag': 'medium waist-up shot, expressive body language and hand gesture',
        'motion_tag': 'subtle dolly-in medium shot capturing natural gesture transition',
    },
    'cu': {
        'id': 'cu',
        'label': '近景情绪 (CU)',
        'prompt_tag': 'close-up portrait shot, detailed facial expression and gaze, shallow depth of field',
        'motion_tag': 'gentle push-in close-up focusing on subtle micro-expression and breathing',
    },
    'ecu': {
        'id': 'ecu',
        'label': '极特写 (ECU)',
        'prompt_tag': 'extreme close-up detail shot, razor-sharp focus on eyes or key prop',
        'motion_tag': 'locked macro lens shot with subtle pupil reflection and light shift',
    },
    'low_angle': {
        'id': 'low_angle',
        'label': '低机位仰拍 (张力)',
        'prompt_tag': 'dramatic low-angle heroic perspective looking up, strong foreshortening',
        'motion_tag': 'dynamic low-angle tilt-up camera motion emphasizing dramatic tension',
    },
    'high_angle': {
        'id': 'high_angle',
        'label': '高机位俯拍 (压迫/孤寂)',
        'prompt_tag': 'high-angle overhead shot looking down, atmospheric spatial depth',
        'motion_tag': 'smooth crane-down high-angle camera descent',
    },
    'ots': {
        'id': 'ots',
        'label': '过肩对白镜头 (OTS)',
        'prompt_tag': 'over-the-shoulder shot framing dialogue tension between two characters',
        'motion_tag': 'subtle rack-focus over-the-shoulder dialogue camera drift',
    },
    'dutch': {
        'id': 'dutch',
        'label': '荷兰斜角 (悬疑/爆发)',
        'prompt_tag': 'tilted dutch-angle composition, dynamic diagonal energy and suspense',
        'motion_tag': 'urgent handheld dutch-angle push with crisp action momentum',
    },
}

STYLE_PRESETS = {
    'manga_bw': {
        'id': 'manga_bw',
        'label': '传统黑白日漫 · G笔墨线与网点',
        'workflow_id': 'comic-manga-screentone',
        'positive_prefix': 'monochrome, greyscale, japanese manga style, traditional screentone halftone dots, crisp g-pen ink lineart, high contrast black ink shadows',
        'negative': 'color, colorful, polychrome, pastel, watercolor, 3d render, photorealistic, blurry lineart, bad anatomy, extra fingers, fused hands, watermark',
        'tone_mode': 'screentone',
    },
    'webtoon_color': {
        'id': 'webtoon_color',
        'label': '全彩条漫 / 韩漫精修',
        'workflow_id': 'pack-illustrious-seedvr2',
        'positive_prefix': 'vibrant full-color webtoon illustration, crisp clean anime lineart, dramatic rim lighting, cel and soft gradient shading',
        'negative': 'monochrome, greyscale, lowres, worst quality, bad anatomy, extra fingers, blurry, watermark, logo',
        'tone_mode': 'color',
    },
    'moss_multipanel': {
        'id': 'moss_multipanel',
        'label': 'MOSS SFT 原生嵌字多格直出',
        'workflow_id': 'comic-moss-multipanel-hd',
        'positive_prefix': 'expressive anime comic illustration, rich gouache and crisp ink linework, clear cinematic staging',
        'negative': 'lowres, blurry, bad anatomy, extra fingers, mutated hands, missing limbs, watermark',
        'tone_mode': 'color',
    },
    'doujin_b5': {
        'id': 'doujin_b5',
        'label': '同人志 B5 商业刊物质感',
        'workflow_id': 'comic-manga-screentone',
        'positive_prefix': 'doujinshi manga publication quality, delicate expressive anime lineart, rich ink hierarchy and screentone depth',
        'negative': 'color, colorful, lowres, worst quality, bad anatomy, extra fingers, deformed face, watermark',
        'tone_mode': 'screentone',
    },
    'drama_cinematic': {
        'id': 'drama_cinematic',
        'label': 'AI 短剧 / 漫剧电影感定妆',
        'workflow_id': 'drama-vertical-keyframe',
        'positive_prefix': 'cinematic anime short drama movie still, atmospheric volumetric lighting, shallow depth of field, consistent character model sheet features',
        'negative': 'comic panels, split screen, multiple views, speech bubble, text, subtitles, watermark, logo, worst quality, low quality, blurry, bad anatomy, extra fingers',
        'tone_mode': 'color',
    },
}

_BUILTIN_PAGE_TEMPLATES = [
    {
        'id': '4koma-vertical',
        'name': '经典四格漫画（起·承·转·合）',
        'category': 'comic',
        'canvas_width': 960,
        'canvas_height': 2560,
        'reading_order': 'ltr',
        'description': '标准竖排四格，适合日常吐槽、轻松同人与社交媒体长图分享',
        'panels': [
            {'label': '第1格 · 起（导入）', 'box': [0.0, 0.0, 1.0, 0.235]},
            {'label': '第2格 · 承（发展）', 'box': [0.0, 0.255, 1.0, 0.490]},
            {'label': '第3格 · 转（反转）', 'box': [0.0, 0.510, 1.0, 0.745]},
            {'label': '第4格 · 合（收尾）', 'box': [0.0, 0.765, 1.0, 1.0]},
        ],
    },
    {
        'id': 'manga-rtl-4',
        'name': '日漫右起张力四格（B5 刊物比例）',
        'category': 'doujinshi',
        'canvas_width': 1200,
        'canvas_height': 1700,
        'reading_order': 'rtl',
        'description': '按日漫「右上 → 左上 → 中通栏 → 底部大格」右起动线排布，适合同人志核心剧情页',
        'panels': [
            {'label': '第1格 · 右上建立', 'box': [0.52, 0.0, 1.0, 0.31]},
            {'label': '第2格 · 左上回应', 'box': [0.0, 0.0, 0.48, 0.31]},
            {'label': '第3格 · 中段推进', 'box': [0.0, 0.34, 1.0, 0.61]},
            {'label': '第4格 · 底部主视觉爆发', 'box': [0.0, 0.64, 1.0, 1.0]},
        ],
    },
    {
        'id': 'manga-rtl-5',
        'name': '日漫右起叙事五格（对话与情绪递进）',
        'category': 'doujinshi',
        'canvas_width': 1200,
        'canvas_height': 1700,
        'reading_order': 'rtl',
        'description': '五格标准分镜节奏：环境导入 → 双人对白 → 细节特写 → 情绪收束，兼顾信息量与阅读流畅度',
        'panels': [
            {'label': '第1格 · 右上全景导入', 'box': [0.42, 0.0, 1.0, 0.28]},
            {'label': '第2格 · 左上神态反应', 'box': [0.0, 0.0, 0.38, 0.28]},
            {'label': '第3格 · 右中动作互动', 'box': [0.52, 0.31, 1.0, 0.63]},
            {'label': '第4格 · 左中眼神/道具特写', 'box': [0.0, 0.31, 0.48, 0.63]},
            {'label': '第5格 · 底部通栏定格', 'box': [0.0, 0.66, 1.0, 1.0]},
        ],
    },
    {
        'id': 'manga-action-3',
        'name': '热血高潮三格（大主格 + 双特写）',
        'category': 'comic',
        'canvas_width': 1200,
        'canvas_height': 1700,
        'reading_order': 'rtl',
        'description': '上半幅 58% 巨幅动作主镜头 + 底部左右切分神态与武器特写，冲击力极强',
        'panels': [
            {'label': '第1格 · 顶部巨幅主镜头', 'box': [0.0, 0.0, 1.0, 0.58]},
            {'label': '第2格 · 右下眼神特写', 'box': [0.52, 0.61, 1.0, 1.0]},
            {'label': '第3格 · 左下动作定格', 'box': [0.0, 0.61, 0.48, 1.0]},
        ],
    },
    {
        'id': 'webtoon-strip-3',
        'name': '韩漫 / 条漫竖屏滚屏三镜',
        'category': 'comic',
        'canvas_width': 960,
        'canvas_height': 2880,
        'reading_order': 'ltr',
        'description': '专为手机下滑阅读设计的大留白竖屏条漫，呼吸感强、不挤压构图',
        'panels': [
            {'label': '第1镜 · 场景氛围导入', 'box': [0.04, 0.02, 0.96, 0.30]},
            {'label': '第2镜 · 角色近景对白', 'box': [0.04, 0.36, 0.96, 0.64]},
            {'label': '第3镜 · 悬念定格大特写', 'box': [0.04, 0.70, 0.96, 0.98]},
        ],
    },
    {
        'id': 'doujin-spread-2',
        'name': '同人志跨页对开双联（2400×1700）',
        'category': 'doujinshi',
        'canvas_width': 2400,
        'canvas_height': 1700,
        'reading_order': 'rtl',
        'description': '左右双页对开拼合（右页在前、左页在后），用于同人志高潮对峙或封面+封底连页排版',
        'panels': [
            {'label': '右页（先读 / 封底侧）', 'box': [0.505, 0.0, 1.0, 1.0]},
            {'label': '左页（后读 / 封面侧）', 'box': [0.0, 0.0, 0.495, 1.0]},
        ],
    },
]

_BUILTIN_CREATIVE_PIPELINES = [
    {
        'id': 'comic',
        'name': '漫画 / 条漫多格工坊',
        'subtitle': '角色设定锁定 → 分区防串色 / 独立分格出图 → 拼版网点与气泡嵌字',
        'reference_sources': [
            'comfyui-comic-creator (多格版式与气泡嵌字闭环)',
            'bmad4ever/comfyui_panels & ComfyUI 原生 ConditioningSetArea (空间分区防角色串色)',
            'ComfyUI-MangaScreen (墨线、灰阶与真·半色调网点分离)',
        ],
        'recommended_workflows': [
            'comic-illustrious-regional',
            'comic-moss-multipanel-hd',
            'comic-manga-screentone',
            'pack-illustrious-seedvr2',
        ],
        'default_aspect': '2:3',
        'default_style': 'webtoon_color',
        'stages': [
            {'id': 'cast', 'title': '1. 角色一致性锁定', 'desc': '登记角色外貌、服装锚定词与专属 LoRA，杜绝跨格换脸换装'},
            {'id': 'storyboard', 'title': '2. 剧本拆解分格', 'desc': '按景别递进拆解每一格画面、出场人物与台词对白'},
            {'id': 'generate', 'title': '3. 双路线分格出图', 'desc': '支持独立高清分格批量出图、ConditioningSetArea 防串色或 MOSS 整页直出'},
            {'id': 'compose', 'title': '4. 漫画拼版与嵌字', 'desc': '套用四格/日漫/条漫模板，一键渲染半色调网点纸与对白气泡并入库'},
        ],
        'sample_script': (
            '林月：这封信上的火漆印……是十年前失踪的北境巡夜人留下的。\n'
            '顾沉：别碰它！蜡封下面藏着逆流咒纹！\n'
            '暗红色的符文瞬间从桌面腾起，映亮林月骤然收缩的瞳孔。\n'
            '林月拔刀斩断烛火，刀锋在黑暗中划出一道凛冽的银弧。'
        ),
    },
    {
        'id': 'doujinshi',
        'name': '同人志刊物成册工坊',
        'subtitle': '三视图设定卡 → B5 印刷级封面 → 黑白网点本篇与跨页 CG → 标准 CBZ 成册打包',
        'reference_sources': [
            '同人志 B5 标准制本流程 (182×257mm 比例 · 右起阅读 RTL · 封面+设定页+本篇)',
            'Foundation Turnaround Workflow (1344×896 正侧背三视图 + 表情差分二阶精修)',
            'ComicInfo.xml 标准 CBZ 电子刊物封装规范 (兼容 Mihon / Komga / Kavita / Calibre)',
        ],
        'recommended_workflows': [
            'doujin-char-turnaround',
            'doujin-cover-cg',
            'comic-manga-screentone',
            'comic-illustrious-regional',
        ],
        'default_aspect': '2:3',
        'default_style': 'doujin_b5',
        'stages': [
            {'id': 'cast', 'title': '1. 角色三视图与定妆', 'desc': '先出角色正/侧/背三视图与表情差分卡，锁定全书视觉基准'},
            {'id': 'storyboard', 'title': '2. 刊物页序与分镜规划', 'desc': '自动编排封面、角色设定附录、黑白网点内页与高潮全彩跨页 CG'},
            {'id': 'generate', 'title': '3. 封面与内页分批渲染', 'desc': '封面走 Krea2+MOSS+SeedVR2 2K 厚涂，内页走 Illustrious 墨线网点'},
            {'id': 'compose', 'title': '4. 右起拼版、网点与 CBZ 成册', 'desc': '日漫 RTL 拼版嵌字、添加刊物页码，一键导出带元数据的标准 .cbz 同人志'},
        ],
        'sample_script': (
            '雨后的旧书店二楼，斜阳穿过彩绘玻璃洒在堆满手稿的橡木长桌上。\n'
            '星野（微笑抬头）：你终于来了，最后一页分镜我给你留了位置。\n'
            '白羽（微怔靠近）：这就是你通宵画完的夏コミ新刊原稿？\n'
            '两人并肩俯身在画稿前，窗外晚风吹起洁白的窗帘与散落的网点纸。'
        ),
    },
    {
        'id': 'short_drama',
        'name': 'AI 短剧 / 漫剧四车间',
        'subtitle': '剧本拆镜与资产锁脸 → 9:16 竖屏首尾关键帧 → H3 视频驱动/续写 → 无痕拼接成片',
        'reference_sources': [
            'OpenMontage & AI Drama Studio (剧本→角色资产→分镜首帧→I2V/FL2VA→剪辑合并四车间闭环)',
            'MiniMax H3 路线A 首尾帧闭环 (First-Last Keyframes 防后半段崩脸漂移)',
            'MiniMax H3 路线B 尾段惯性续写 + RIFE 48/60fps 补帧 + FFmpeg 重叠帧裁剪无痕拼接',
        ],
        'recommended_workflows': [
            'drama-vertical-keyframe',
            'h3-fl2va-keyframes-8step-int8',
            'h3-fl2va-continue-8step-int8',
            'h3-studio-fast8-mystic-v5-int8',
        ],
        'default_aspect': '9:16',
        'default_style': 'drama_cinematic',
        'stages': [
            {'id': 'cast', 'title': '1. 剧集角色资产车间', 'desc': '锁定男女主五官服装 Tag 与角色 LoRA，全集共享同一套定妆描述'},
            {'id': 'storyboard', 'title': '2. 结构化分镜表车间', 'desc': '拆解镜号、景别机位、首帧静态词、尾帧变化词、运镜指令与 Audio 音效对白'},
            {'id': 'generate', 'title': '3. 首尾关键帧定妆车间', 'desc': '按 32 倍数 9:16 竖屏（768×1344）或 16:9 横屏批量生成各镜高清首尾帧'},
            {'id': 'video', 'title': '4. 视频驱动与成片拼装车间', 'desc': '一键绑定图库关键帧送入 H3 首尾帧/尾段续写，完成后按镜号无痕拼接成片'},
        ],
        'sample_script': (
            '雨夜霓虹闪烁的天台边缘，银发少女林月独自撑着透明雨伞俯瞰整座赛博都市。\n'
            '身后铁门被推开，顾沉冒雨走来，雨水顺着风衣滴落。\n'
            '林月缓缓侧过头，冰冷的红眸在霓虹映照下闪过一丝惊讶：“你竟然找到了这里？”\n'
            '顾沉抬起手亮出闪烁蓝光的记忆芯片：“全城都在搜捕你，跟我走，只剩三分钟了。”'
        ),
    },
]

_DEFAULT_CREATIVE_WORKFLOW_IDS = frozenset({
    'comic-illustrious-regional',
    'comic-manga-screentone',
    'comic-moss-multipanel-hd',
    'doujin-char-turnaround',
    'doujin-cover-cg',
    'drama-vertical-keyframe',
})

# Live registries mutated in-place so existing imported references stay synchronized.
STUDIO_BLUEPRINTS: dict[str, dict] = {bp['id']: copy.deepcopy(bp) for bp in _BUILTIN_CREATIVE_PIPELINES}
CREATIVE_PIPELINES: list[dict] = list(STUDIO_BLUEPRINTS.values())
PAGE_TEMPLATES: list[dict] = copy.deepcopy(_BUILTIN_PAGE_TEMPLATES)

_CUSTOM_STUDIO_BLUEPRINTS: dict[str, dict] = {}
_CUSTOM_PAGE_TEMPLATES: dict[str, dict] = {}


def _sync_studio_collections() -> None:
    merged_bps = {bp['id']: copy.deepcopy(bp) for bp in _BUILTIN_CREATIVE_PIPELINES}
    for cid, cbp in _CUSTOM_STUDIO_BLUEPRINTS.items():
        merged_bps[cid] = copy.deepcopy(cbp)
    STUDIO_BLUEPRINTS.clear()
    STUDIO_BLUEPRINTS.update(merged_bps)
    CREATIVE_PIPELINES[:] = list(STUDIO_BLUEPRINTS.values())

    merged_tpls: list[dict] = []
    seen_tpl_ids: set[str] = set()
    for tpl in _BUILTIN_PAGE_TEMPLATES:
        tid = tpl['id']
        seen_tpl_ids.add(tid)
        merged_tpls.append(copy.deepcopy(_CUSTOM_PAGE_TEMPLATES.get(tid, tpl)))
    for tid, ctpl in _CUSTOM_PAGE_TEMPLATES.items():
        if tid not in seen_tpl_ids:
            merged_tpls.append(copy.deepcopy(ctpl))
    PAGE_TEMPLATES[:] = merged_tpls


def _default_stages_for_mode(mode: str) -> list[dict]:
    final_stage = (
        {'id': 'video', 'title': '4. 视频驱动与成片拼装', 'desc': '绑定关键帧生成视频片段并无痕拼接成片'}
        if mode == 'short_drama'
        else {'id': 'compose', 'title': '4. 漫画拼版与导出', 'desc': '套用拼版模板、网点滤镜与对白气泡并导出成册'}
    )
    return [
        {'id': 'cast', 'title': '1. 角色设定锁定', 'desc': '登记角色外貌、服装锚定词与专属 LoRA'},
        {'id': 'storyboard', 'title': '2. 剧本拆解分镜', 'desc': '按景别递进拆解画面提示词与对白'},
        {'id': 'generate', 'title': '3. 分镜批量出图', 'desc': '提交工作流队列生成分镜素材'},
        final_stage,
    ]


def register_studio_blueprint(bp_id: str, spec: dict) -> dict:
    """Register or override a Creative Studio pipeline blueprint."""
    clean_id = str(bp_id or (spec or {}).get('id') or '').strip()
    if not clean_id:
        raise ValueError('studio blueprint id 不能为空')
    if not isinstance(spec, dict):
        raise ValueError('studio blueprint spec 须为对象')

    mode = str(spec.get('mode') or ('short_drama' if clean_id == 'short_drama' else 'comic')).strip().lower()
    rec_wfs = spec.get('recommended_workflows')
    if not isinstance(rec_wfs, list):
        rec_wfs = [spec['workflow_id']] if spec.get('workflow_id') else ['pack-illustrious-seedvr2']
    aspect = str(spec.get('default_aspect') or ('9:16' if mode == 'short_drama' else '2:3')).strip()
    if aspect not in ASPECT_DIMENSIONS:
        aspect = '2:3'
    default_style = str(
        spec.get('default_style')
        or ('drama_cinematic' if mode == 'short_drama' else 'webtoon_color')
    ).strip()

    stages = spec.get('stages')
    if not (isinstance(stages, list) and stages):
        stages = _default_stages_for_mode(mode)

    normalized = {
        **copy.deepcopy(spec),
        'id': clean_id,
        'name': str(spec.get('name') or spec.get('title') or spec.get('label') or clean_id).strip(),
        'subtitle': str(spec.get('subtitle') or spec.get('description') or '').strip(),
        'reference_sources': [str(x) for x in (spec.get('reference_sources') or []) if str(x).strip()],
        'recommended_workflows': [str(w).strip() for w in rec_wfs if str(w).strip()],
        'default_aspect': aspect,
        'default_style': default_style,
        'stages': copy.deepcopy(stages),
        'sample_script': str(spec.get('sample_script') or '').strip(),
        'builtin': False,
    }
    _CUSTOM_STUDIO_BLUEPRINTS[clean_id] = normalized
    _sync_studio_collections()
    return copy.deepcopy(normalized)


def register_page_template(tpl_id: str, spec: dict) -> dict:
    """Register or override a comic/doujinshi page compositor template."""
    clean_id = str(tpl_id or (spec or {}).get('id') or '').strip()
    if not clean_id:
        raise ValueError('page template id 不能为空')
    if not isinstance(spec, dict):
        raise ValueError('page template spec 须为对象')

    raw_panels = spec.get('panels')
    if isinstance(raw_panels, list) and raw_panels:
        if len(raw_panels) > 12:
            raise ValueError('单页模板最多支持 12 个分格')
        panels = []
        for idx, cp in enumerate(raw_panels):
            if not isinstance(cp, dict) or not isinstance(cp.get('box'), (list, tuple)) or len(cp['box']) != 4:
                raise ValueError(f'模板 {clean_id} 第 {idx + 1} 个分格 box 无效')
            bx1, by1, bx2, by2 = [float(v) for v in cp['box']]
            if not (0.0 <= bx1 < bx2 <= 1.0 and 0.0 <= by1 < by2 <= 1.0):
                raise ValueError(f'模板 {clean_id} 第 {idx + 1} 个分格 box 须在 [0, 1] 归一化区间内')
            panels.append({
                'label': str(cp.get('label') or f'第{idx + 1}格'),
                'box': [bx1, by1, bx2, by2],
            })
    else:
        panels = [
            {'label': '第1格 · 上半幅', 'box': [0.0, 0.0, 1.0, 0.485]},
            {'label': '第2格 · 下半幅', 'box': [0.0, 0.515, 1.0, 1.0]},
        ]

    cw = max(MIN_CANVAS_DIM, min(MAX_CANVAS_DIM, int(spec.get('canvas_width') or 1200)))
    ch = max(MIN_CANVAS_DIM, min(MAX_CANVAS_DIM, int(spec.get('canvas_height') or 1700)))
    reading_order = str(spec.get('reading_order') or 'rtl').strip().lower()
    if reading_order not in {'rtl', 'ltr'}:
        reading_order = 'rtl'

    normalized = {
        **copy.deepcopy(spec),
        'id': clean_id,
        'name': str(spec.get('name') or spec.get('label') or clean_id).strip(),
        'category': str(spec.get('category') or 'comic').strip(),
        'canvas_width': cw,
        'canvas_height': ch,
        'reading_order': reading_order,
        'description': str(spec.get('description') or '').strip(),
        'panels': panels,
        'builtin': False,
    }
    _CUSTOM_PAGE_TEMPLATES[clean_id] = normalized
    _sync_studio_collections()
    return copy.deepcopy(normalized)


def clear_custom_studio_presets() -> None:
    """Clear all dynamically registered Creative Studio blueprints and page templates."""
    _CUSTOM_STUDIO_BLUEPRINTS.clear()
    _CUSTOM_PAGE_TEMPLATES.clear()
    _sync_studio_collections()


def get_studio_blueprints_payload(workflows=None) -> dict:
    """Assemble the complete `GET /api/studio/blueprints` response payload."""
    if workflows is None:
        all_wfs = []
    elif hasattr(workflows, 'list') and callable(workflows.list):
        all_wfs = workflows.list()
    elif isinstance(workflows, list):
        all_wfs = workflows
    else:
        all_wfs = []

    creative_ids = set(_DEFAULT_CREATIVE_WORKFLOW_IDS)
    for bp in _CUSTOM_STUDIO_BLUEPRINTS.values():
        for wid in bp.get('recommended_workflows') or []:
            if wid:
                creative_ids.add(str(wid))

    creative_wfs = [w for w in all_wfs if isinstance(w, dict) and w.get('id') in creative_ids]
    return {
        'pipelines': copy.deepcopy(CREATIVE_PIPELINES),
        'blueprints': copy.deepcopy(STUDIO_BLUEPRINTS),
        'page_templates': copy.deepcopy(PAGE_TEMPLATES),
        'shot_types': [copy.deepcopy(v) for v in SHOT_TYPES.values()],
        'style_presets': [copy.deepcopy(v) for v in STYLE_PRESETS.values()],
        'bubble_styles': copy.deepcopy(BUBBLE_STYLES),
        'creative_workflows': creative_wfs,
    }
