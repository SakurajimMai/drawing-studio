import { snap16, compileMossLayout, stripNegativeTextConflicts } from './mossLayout.js';
import { videoTiming } from './h3Video.js';
import { workflowParams } from './taskData.js';
import { defaultParams, baseUpscale } from './defaultParams.js';

export const STUDIO_SHOT_TYPES = [
  { id: 'ws', label: '全景 / 建立镜头 (WS)', promptTag: 'wide establishing shot, full environment context', motionTag: 'slow cinematic wide pan across the scene' },
  { id: 'fs', label: '全身景 (FS)', promptTag: 'full body shot, head-to-toe posture and outfit silhouette', motionTag: 'steady tracking shot following full body movement' },
  { id: 'ms', label: '中景互动 (MS)', promptTag: 'medium waist-up shot, expressive body language and hand gesture', motionTag: 'subtle dolly-in medium shot capturing natural gesture transition' },
  { id: 'cu', label: '近景情绪 (CU)', promptTag: 'close-up portrait shot, detailed facial expression and gaze, shallow depth of field', motionTag: 'gentle push-in close-up focusing on micro-expression and breathing' },
  { id: 'ecu', label: '极特写 (ECU)', promptTag: 'extreme close-up detail shot, razor-sharp focus on eyes or key prop', motionTag: 'locked macro lens shot with subtle light shift' },
  { id: 'low_angle', label: '低机位仰拍 (张力)', promptTag: 'dramatic low-angle heroic perspective looking up, strong foreshortening', motionTag: 'dynamic low-angle tilt-up camera motion emphasizing tension' },
  { id: 'high_angle', label: '高机位俯拍 (孤寂)', promptTag: 'high-angle overhead shot looking down, atmospheric spatial depth', motionTag: 'smooth crane-down high-angle camera descent' },
  { id: 'ots', label: '过肩对白镜头 (OTS)', promptTag: 'over-the-shoulder shot framing dialogue tension between two characters', motionTag: 'subtle rack-focus over-the-shoulder dialogue camera drift' },
  { id: 'dutch', label: '荷兰斜角 (爆发)', promptTag: 'tilted dutch-angle composition, dynamic diagonal energy and suspense', motionTag: 'urgent handheld dutch-angle push with crisp action momentum' },
];

export const STUDIO_STYLE_PRESETS = [
  {
    id: 'manga_bw',
    label: '传统黑白日漫 · 墨线网点',
    workflow_id: 'comic-manga-screentone',
    positive_prefix: 'monochrome, greyscale, japanese manga style, traditional screentone halftone dots, crisp g-pen ink lineart, high contrast black ink shadows',
    negative: 'color, colorful, polychrome, pastel, watercolor, 3d render, photorealistic, blurry lineart, bad anatomy, extra fingers, watermark',
    tone_mode: 'screentone',
  },
  {
    id: 'webtoon_color',
    label: '全彩条漫 / 韩漫精修',
    workflow_id: 'pack-illustrious-seedvr2',
    positive_prefix: 'vibrant full-color webtoon illustration, crisp clean anime lineart, dramatic rim lighting, cel and soft gradient shading',
    negative: 'monochrome, greyscale, lowres, worst quality, bad anatomy, extra fingers, blurry, watermark, logo',
    tone_mode: 'color',
  },
  {
    id: 'moss_multipanel',
    label: 'MOSS SFT 原生嵌字多格',
    workflow_id: 'comic-moss-multipanel-hd',
    positive_prefix: 'expressive anime comic illustration, rich gouache and crisp ink linework, clear cinematic staging',
    negative: 'lowres, blurry, bad anatomy, extra fingers, mutated hands, missing limbs, watermark',
    tone_mode: 'color',
  },
  {
    id: 'doujin_b5',
    label: '同人志 B5 商业刊物',
    workflow_id: 'comic-manga-screentone',
    positive_prefix: 'doujinshi manga publication quality, delicate expressive anime lineart, rich ink hierarchy and screentone depth',
    negative: 'color, colorful, lowres, worst quality, bad anatomy, extra fingers, deformed face, watermark',
    tone_mode: 'screentone',
  },
  {
    id: 'drama_cinematic',
    label: 'AI 短剧 / 漫剧电影感定妆',
    workflow_id: 'drama-vertical-keyframe',
    positive_prefix: 'cinematic anime short drama movie still, atmospheric volumetric lighting, shallow depth of field, consistent character model sheet features',
    negative: 'comic panels, split screen, multiple views, speech bubble, text, subtitles, watermark, logo, worst quality, low quality, blurry, bad anatomy, extra fingers',
    tone_mode: 'color',
  },
];

export const STUDIO_PAGE_TEMPLATES = [
  {
    id: '4koma-vertical',
    name: '经典四格漫画（起·承·转·合）',
    category: 'comic',
    canvas_width: 960,
    canvas_height: 2560,
    reading_order: 'ltr',
    description: '标准竖排四格，适合日常吐槽、轻松同人与社交媒体长图分享',
    panels: [
      { label: '第1格 · 起（导入）', box: [0.0, 0.0, 1.0, 0.235] },
      { label: '第2格 · 承（发展）', box: [0.0, 0.255, 1.0, 0.490] },
      { label: '第3格 · 转（反转）', box: [0.0, 0.510, 1.0, 0.745] },
      { label: '第4格 · 合（收尾）', box: [0.0, 0.765, 1.0, 1.0] },
    ],
  },
  {
    id: 'manga-rtl-4',
    name: '日漫右起张力四格（B5 刊物比例）',
    category: 'doujinshi',
    canvas_width: 1200,
    canvas_height: 1700,
    reading_order: 'rtl',
    description: '按日漫「右上 → 左上 → 中通栏 → 底部大格」右起动线排布',
    panels: [
      { label: '第1格 · 右上建立', box: [0.52, 0.0, 1.0, 0.31] },
      { label: '第2格 · 左上回应', box: [0.0, 0.0, 0.48, 0.31] },
      { label: '第3格 · 中段推进', box: [0.0, 0.34, 1.0, 0.61] },
      { label: '第4格 · 底部主视觉爆发', box: [0.0, 0.64, 1.0, 1.0] },
    ],
  },
  {
    id: 'manga-rtl-5',
    name: '日漫右起叙事五格（对话与情绪递进）',
    category: 'doujinshi',
    canvas_width: 1200,
    canvas_height: 1700,
    reading_order: 'rtl',
    description: '五格标准分镜节奏：环境导入 → 双人对白 → 细节特写 → 情绪收束',
    panels: [
      { label: '第1格 · 右上全景导入', box: [0.42, 0.0, 1.0, 0.28] },
      { label: '第2格 · 左上神态反应', box: [0.0, 0.0, 0.38, 0.28] },
      { label: '第3格 · 右中动作互动', box: [0.52, 0.31, 1.0, 0.63] },
      { label: '第4格 · 左中眼神/道具特写', box: [0.0, 0.31, 0.48, 0.63] },
      { label: '第5格 · 底部通栏定格', box: [0.0, 0.66, 1.0, 1.0] },
    ],
  },
  {
    id: 'manga-action-3',
    name: '热血高潮三格（大主格 + 双特写）',
    category: 'comic',
    canvas_width: 1200,
    canvas_height: 1700,
    reading_order: 'rtl',
    description: '上半幅 58% 巨幅动作主镜头 + 底部左右切分神态与武器特写',
    panels: [
      { label: '第1格 · 顶部巨幅主镜头', box: [0.0, 0.0, 1.0, 0.58] },
      { label: '第2格 · 右下眼神特写', box: [0.52, 0.61, 1.0, 1.0] },
      { label: '第3格 · 左下动作定格', box: [0.0, 0.61, 0.48, 1.0] },
    ],
  },
  {
    id: 'webtoon-strip-3',
    name: '韩漫 / 条漫竖屏滚屏三镜',
    category: 'comic',
    canvas_width: 960,
    canvas_height: 2880,
    reading_order: 'ltr',
    description: '专为手机下滑阅读设计的大留白竖屏条漫，呼吸感强',
    panels: [
      { label: '第1镜 · 场景氛围导入', box: [0.04, 0.02, 0.96, 0.30] },
      { label: '第2镜 · 角色近景对白', box: [0.04, 0.36, 0.96, 0.64] },
      { label: '第3镜 · 悬念定格大特写', box: [0.04, 0.70, 0.96, 0.98] },
    ],
  },
  {
    id: 'doujin-spread-2',
    name: '同人志跨页对开双联（2400×1700）',
    category: 'doujinshi',
    canvas_width: 2400,
    canvas_height: 1700,
    reading_order: 'rtl',
    description: '左右双页对开拼合（右页在前、左页在后），用于同人志高潮对峙或封面封底连页',
    panels: [
      { label: '右页（先读 / 封底侧）', box: [0.505, 0.0, 1.0, 1.0] },
      { label: '左页（后读 / 封面侧）', box: [0.0, 0.0, 0.495, 1.0] },
    ],
  },
];

export const STUDIO_PIPELINES = [
  {
    id: 'comic',
    name: '漫画 / 条漫多格工坊',
    shortLabel: '漫画·条漫',
    subtitle: '角色设定锁定 → 分区防串色 / 独立分格出图 → 拼版网点与气泡嵌字',
    default_aspect: '2:3',
    default_style: 'webtoon_color',
    recommended_workflows: ['comic-illustrious-regional', 'comic-moss-multipanel-hd', 'comic-manga-screentone', 'pack-illustrious-seedvr2'],
    reference_sources: [
      'comfyui-comic-creator（分格管理 + 对白气泡嵌字闭环）',
      'ComfyUI 原生 ConditioningSetArea（空间分区消除多角色串色）',
      'ComfyUI-MangaScreen（墨线与半色调网点纸分层渲染）',
    ],
    stages: [
      { id: 'cast', title: '1. 角色资产锁脸', desc: '登记外貌服装锚点与角色 LoRA' },
      { id: 'storyboard', title: '2. 剧本拆解分格', desc: '自动拆解景别、人物与气泡台词' },
      { id: 'generate', title: '3. 分格 / 整页出图', desc: '支持批量单格、防串色分区与 MOSS 直出' },
      { id: 'compose', title: '4. 拼版网点与嵌字', desc: '套版合成漫画页、网点纸与对白框' },
    ],
    sample_script:
      '林月：这封信上的火漆印……是十年前失踪的北境巡夜人留下的。\n' +
      '顾沉：别碰它！蜡封下面藏着逆流咒纹！\n' +
      '暗红色的符文瞬间从桌面腾起，映亮林月骤然收缩的瞳孔。\n' +
      '林月拔刀斩断烛火，刀锋在黑暗中划出一道凛冽的银弧。',
  },
  {
    id: 'doujinshi',
    name: '同人志刊物成册工坊',
    shortLabel: '同人志成册',
    subtitle: '三视图设定卡 → B5 印刷级封面 → 黑白网点本篇与跨页 CG → 标准 CBZ 成册打包',
    default_aspect: '2:3',
    default_style: 'doujin_b5',
    recommended_workflows: ['doujin-char-turnaround', 'doujin-cover-cg', 'comic-manga-screentone', 'comic-illustrious-regional'],
    reference_sources: [
      '同人志 B5 商业刊物标准制本规范（右起 RTL · 封面+三视图+本篇）',
      'Character Turnaround 二阶精修（1344×896 正侧背三视+表情差分）',
      'ComicInfo.xml 标准 CBZ 电子刊物封装（兼容主流漫画阅读器）',
    ],
    stages: [
      { id: 'cast', title: '1. 三视图与定妆', desc: '生成正侧背三视图与表情差分表' },
      { id: 'storyboard', title: '2. 刊物页序规划', desc: '编排封面、设定页、黑白内页与跨页 CG' },
      { id: 'generate', title: '3. 封面与内页渲染', desc: '封面 2K 双采厚涂 + 内页黑白网点' },
      { id: 'compose', title: '4. 右起拼版与 CBZ 成册', desc: 'RTL 拼版嵌字、页码与一键导出 .cbz' },
    ],
    sample_script:
      '雨后的旧书店二楼，斜阳穿过彩绘玻璃洒在堆满手稿的橡木长桌上。\n' +
      '星野（微笑抬头）：你终于来了，最后一页分镜我给你留了位置。\n' +
      '白羽（微怔靠近）：这就是你通宵画完的夏コミ新刊原稿？\n' +
      '两人并肩俯身在画稿前，窗外晚风吹起洁白的窗帘与散落的网点纸。',
  },
  {
    id: 'short_drama',
    name: 'AI 短剧 / 漫剧四车间',
    shortLabel: 'AI 短剧',
    subtitle: '剧本拆镜与资产锁脸 → 9:16 竖屏首尾关键帧 → H3 视频驱动/续写 → 无痕拼接成片',
    default_aspect: '9:16',
    default_style: 'drama_cinematic',
    recommended_workflows: ['drama-vertical-keyframe', 'h3-fl2va-keyframes-8step-int8', 'h3-fl2va-continue-8step-int8', 'h3-studio-fast8-mystic-v5-int8'],
    reference_sources: [
      'OpenMontage & AI Drama Studio（剧本→角色→分镜→视频→剪辑四车间闭环）',
      'MiniMax H3 路线A 首尾帧闭环（First-Last Keyframes 防后半段崩脸漂移）',
      'MiniMax H3 路线B 尾段惯性续写 + RIFE 48/60fps 补帧 + 重叠裁剪无痕拼接',
    ],
    stages: [
      { id: 'cast', title: '1. 角色资产车间', desc: '锁定男女主五官服装 Tag 与角色 LoRA' },
      { id: 'storyboard', title: '2. 结构化分镜车间', desc: '拆解镜号、景别、首尾帧词与 Audio 音效' },
      { id: 'generate', title: '3. 首尾帧定妆车间', desc: '9:16 竖屏 (768×1344) 批量出定妆关键帧' },
      { id: 'video', title: '4. 视频驱动与拼装车间', desc: '绑帧驱动 H3 视频并按镜号无痕拼接成片' },
    ],
    sample_script:
      '雨夜霓虹闪烁的天台边缘，银发少女林月独自撑着透明雨伞俯瞰整座赛博都市。\n' +
      '身后铁门被推开，顾沉冒雨走来，雨水顺着风衣滴落。\n' +
      '林月缓缓侧过头，冰冷的红眸在霓虹映照下闪过一丝惊讶：“你竟然找到了这里？”\n' +
      '顾沉抬起手亮出闪烁蓝光的记忆芯片：“全城都在搜捕你，跟我走，只剩三分钟了。”',
  },
];

export const DEFAULT_CHARACTER_BIBLE = [
  {
    id: 'char_linyue',
    name: '林月',
    gender_tag: '1girl',
    appearance: 'silver long hair, crimson eyes, sharp calm expression',
    outfit: 'black and crimson embroidered samurai jacket, katana at waist',
    trigger_words: [],
    lora_id: '',
    lora_name: '',
    lora_weight: 0.8,
  },
  {
    id: 'char_guchen',
    name: '顾沉',
    gender_tag: '1boy',
    appearance: 'dark blue short hair, golden eyes, composed gaze',
    outfit: 'dark tactical trench coat, high collar',
    trigger_words: [],
    lora_id: '',
    lora_name: '',
    lora_weight: 0.8,
  },
];

export const BUBBLE_STYLES = [
  ['speech', '圆角对白框'],
  ['thought', '云朵独白框'],
  ['shout', '呐喊爆炸框'],
  ['narration', '双线旁白框'],
];

export const TONE_MODES = [
  ['color', '保留原彩高清'],
  ['manga_ink', '日漫高反差墨线'],
  ['screentone', '真·黑白半色调网点纸'],
];

export function normalizeCharacter(raw, idx = 0) {
  if (!raw || typeof raw !== 'object') return null;
  const name = String(raw.name || '').trim();
  if (!name) return null;
  const rawTriggers = raw.trigger_words ?? [];
  const triggers = Array.isArray(rawTriggers)
    ? rawTriggers.map(t => String(t || '').trim()).filter(Boolean)
    : String(rawTriggers || '')
        .split(/[,，\n]+/)
        .map(t => t.trim())
        .filter(Boolean);
  const weightNum = Number(raw.lora_weight);
  return {
    id: String(raw.id || `char_${idx + 1}`).trim(),
    name: name.slice(0, 40),
    gender_tag: String(raw.gender_tag || '').trim(),
    appearance: String(raw.appearance || '').trim(),
    outfit: String(raw.outfit || '').trim(),
    trigger_words: triggers,
    lora_id: String(raw.lora_id || '').trim(),
    lora_name: String(raw.lora_name || '').trim(),
    lora_weight: Number.isFinite(weightNum) ? Math.max(-2, Math.min(2, Number(weightNum.toFixed(2)))) : 0.8,
  };
}

export function buildCharacterAnchor(char) {
  if (!char || typeof char !== 'object') return '';
  const parts = [];
  for (const tw of char.trigger_words || []) {
    const clean = String(tw || '').trim();
    if (clean && !parts.includes(clean)) parts.push(clean);
  }
  for (const field of ['gender_tag', 'appearance', 'outfit']) {
    const val = String(char[field] || '').trim().replace(/^[,，\s]+|[,，\s]+$/g, '');
    if (val) parts.push(val);
  }
  return parts.join(', ');
}

export function collectCharactersLoras(characters = [], baseLoras = []) {
  const merged = [];
  for (const l of baseLoras || []) {
    if (!l || l.node_id != null) continue;
    const key = l.id || l.name;
    if (!key) continue;
    const dup =
      l.enabled !== false &&
      merged.some(
        ex =>
          ex.enabled !== false &&
          (ex.id === key || ex.name === key || (l.name && ex.name === l.name)),
      );
    if (!dup) merged.push({ ...l });
  }
  for (const c of characters || []) {
    if (!c?.lora_id) continue;
    const exists = merged.some(l => (l.id === c.lora_id || l.name === c.lora_id) && l.enabled !== false);
    if (!exists) {
      merged.push({
        id: c.lora_id,
        name: c.lora_name || c.lora_id,
        strength: Number.isFinite(Number(c.lora_weight)) ? Number(c.lora_weight) : 0.8,
        enabled: true,
      });
    }
  }
  return merged;
}

export function snap32(value, fallback = 768) {
  const n = Number(value);
  if (!Number.isFinite(n) || n <= 0) return fallback;
  return Math.max(256, Math.round(n / 32) * 32);
}

const WORKFLOW_TUNED_DEFAULTS = {
  'doujin-char-turnaround': {
    mode: 'custom',
    steps: 28,
    cfg: 5.4,
    sampler: 'euler_ancestral',
    scheduler: 'normal',
    denoise: 0.34,
    width: 1344,
    height: 896,
  },
  'comic-illustrious-regional': {
    mode: 'custom',
    steps: 26,
    cfg: 5.2,
    sampler: 'euler_ancestral',
    scheduler: 'normal',
    denoise: 0.36,
    width: 1024,
    height: 1280,
  },
  'comic-manga-screentone': {
    mode: 'custom',
    steps: 28,
    cfg: 5.0,
    sampler: 'dpmpp_2m',
    scheduler: 'karras',
    width: 896,
    height: 1280,
  },
  'comic-moss-multipanel-hd': {
    mode: 'api',
    steps: 28,
    cfg: 3.5,
    sampler: 'er_sde',
    scheduler: 'simple',
    shift: 3.5,
    width: 896,
    height: 1344,
  },
  'doujin-cover-cg': {
    mode: 'api',
    steps: 28,
    cfg: 3.2,
    sampler: 'er_sde',
    scheduler: 'simple',
    denoise: 0.58,
    shift: 5.0,
    width: 896,
    height: 1280,
  },
  'drama-vertical-keyframe': {
    mode: 'custom',
    steps: 30,
    cfg: 4.5,
    sampler: 'er_sde',
    scheduler: 'sgm_uniform',
    shift: 3.0,
    width: 768,
    height: 1344,
  },
  'pack-illustrious-seedvr2': {
    mode: 'custom',
    steps: 28,
    cfg: 5.0,
    sampler: 'euler_ancestral',
    scheduler: 'normal',
    width: 896,
    height: 1280,
  },
  'moss-sft': {
    mode: 'api',
    steps: 28,
    cfg: 3.5,
    sampler: 'er_sde',
    scheduler: 'simple',
    shift: 3.5,
    width: 896,
    height: 1344,
  },
  'anima-base': {
    mode: 'custom',
    steps: 30,
    cfg: 4.5,
    sampler: 'er_sde',
    scheduler: 'sgm_uniform',
    shift: 3.0,
    width: 896,
    height: 1152,
  },
};

export function buildCleanWorkflowPayloadBase(wfId, baseParams = {}, workflows = [], models = []) {
  const wfObj = (workflows || []).find(w => w && w.id === wfId);
  const project = String(baseParams?.project || '').trim();
  if (wfObj?.workflow) {
    const clean = workflowParams(wfObj, models || []);
    for (const k of [
      'regions',
      'region_left_prompt',
      'region_right_prompt',
      'region_split',
      'duration_seconds',
      'length',
      'fps',
      'actual_duration_seconds',
      'ref_images',
      'keyframes',
      'keyframe_frames',
      'source_video',
      'source_video_id',
      'continue_frames',
      'frame_interp',
      'output_fps',
    ]) {
      delete clean[k];
    }
    clean.project = project;
    return clean;
  }
  const tuned = WORKFLOW_TUNED_DEFAULTS[wfId] || {};
  const isBuiltinSdxl = !wfId || wfId.startsWith('sdxl-');
  const clean = {
    ...defaultParams,
    loras: [],
    upscale: { ...baseUpscale, enabled: false, mode: 'off' },
    input_image: '',
    mask: '',
    model: isBuiltinSdxl ? baseParams?.model || '' : '',
    vae: isBuiltinSdxl ? baseParams?.vae || '' : '',
    project,
    workflow: wfId,
    workflow_id: wfId,
    mode: isBuiltinSdxl && wfId ? wfId.replace('sdxl-', '') : tuned.mode || 'custom',
    ...tuned,
  };
  if (tuned.shift === undefined) delete clean.shift;
  return clean;
}

export function getComposableStoryShots(shots = []) {
  const valid = (shots || []).filter(Boolean);
  const storyOnly = valid.filter(s => !['char_sheet', 'cover'].includes(s.role));
  return storyOnly.length > 0 ? storyOnly : valid;
}

const BUILTIN_PIPELINE_PROJECTS = new Set(['漫画分镜集', '同人志新刊', 'AI短剧EP01']);

export function defaultProjectForPipeline(pipelineId = 'comic') {
  if (pipelineId === 'short_drama') return 'AI短剧EP01';
  if (pipelineId === 'doujinshi') return '同人志新刊';
  return '漫画分镜集';
}

export function resolvePipelineDraft(storedDraft, pipelineId = 'comic', baseProject = '') {
  const byPipe = storedDraft && typeof storedDraft.byPipeline === 'object' ? storedDraft.byPipeline : null;
  const matched =
    byPipe?.[pipelineId] ||
    (storedDraft && storedDraft.pipelineId === pipelineId ? storedDraft : null);
  const cleanBase = String(baseProject || '').trim();
  const inheritedProject = cleanBase && !BUILTIN_PIPELINE_PROJECTS.has(cleanBase) ? cleanBase : '';
  return {
    project: String(matched?.project || inheritedProject || defaultProjectForPipeline(pipelineId)).trim(),
    script: typeof matched?.script === 'string' ? matched.script : '',
    shots: Array.isArray(matched?.shots) ? matched.shots : [],
  };
}

export function resolveTemplateCanvasSpec(template, { forMoss = false, dualDedicated = false } = {}) {
  const cw = Number(template?.canvas_width) || 1200;
  const ch = Number(template?.canvas_height) || 1700;
  const isLandscape = cw > ch;
  const isTallStrip = ch / Math.max(1, cw) >= 2.2;
  if (forMoss) {
    if (isLandscape) return { width: 1344, height: 896 };
    if (isTallStrip) return { width: 768, height: 1536 };
    return { width: 896, height: 1344 };
  }
  if (dualDedicated) {
    if (isLandscape) {
      return {
        width: 1280,
        height: 896,
        region_split: 'left_right',
        swapRtl: String(template?.reading_order || 'rtl').toLowerCase() === 'rtl',
      };
    }
    return { width: 896, height: 1280, region_split: 'top_bottom', swapRtl: false };
  }
  if (isLandscape) return { width: 1408, height: 1024 };
  if (isTallStrip) return { width: 768, height: 1536 };
  return { width: 1024, height: 1408 };
}

export function buildCharacterTurnaroundPayload(character, baseParams = {}, workflows = [], models = []) {
  const char = normalizeCharacter(character) || DEFAULT_CHARACTER_BIBLE[0];
  const anchor = buildCharacterAnchor(char) || '1girl, expressive anime protagonist, detailed signature outfit';
  const hasWf = (workflows || []).some(w => w.id === 'doujin-char-turnaround');
  const wfId = hasWf ? 'doujin-char-turnaround' : 'sdxl-hires';
  const cleanBase = buildCleanWorkflowPayloadBase(wfId, baseParams, workflows, models);
  const loras = collectCharactersLoras([char], [...(cleanBase.loras || []), ...(baseParams.loras || [])]);
  return {
    ...cleanBase,
    workflow: wfId,
    workflow_id: wfId,
    mode: hasWf ? 'custom' : 'hires',
    prompt:
      `character reference sheet, multiple views, full body turnaround, front view, side view, back view, ` +
      `three head close-up expression insets on right side (gentle smile, serious gaze, blush), ${anchor}, ` +
      `clean neutral light grey studio background, flat model sheet lighting, crisp anime lineart, masterpiece, best quality`,
    negative_prompt:
      'complex background, dramatic shadows, perspective distortion, cropped legs, worst quality, low quality, bad anatomy, extra limbs, extra fingers, watermark',
    width: 1344,
    height: 896,
    steps: cleanBase.steps || 28,
    cfg: cleanBase.cfg || 5.4,
    denoise: hasWf ? cleanBase.denoise ?? 0.34 : 0.34,
    n: 1,
    batch_size: 1,
    seed: -1,
    loras,
  };
}

export function buildShotImageTaskPayload(shot, baseParams = {}, characters = [], workflows = [], frameKind = 'first', models = []) {
  const matchedChars = (characters || []).filter(c => (shot?.character_names || []).includes(c.name));
  const availableIds = new Set((workflows || []).map(w => w.id));
  let wfId = shot?.recommended_workflow_id || baseParams.workflow || baseParams.workflow_id || 'moss-sft';
  if (wfId && availableIds.size > 0 && !availableIds.has(wfId)) {
    if (wfId.includes('moss') && availableIds.has('moss-sft')) wfId = 'moss-sft';
    else if (wfId.includes('drama') && availableIds.has('anima-base')) wfId = 'anima-base';
    else if (availableIds.has('pack-illustrious-seedvr2')) wfId = 'pack-illustrious-seedvr2';
    else wfId = availableIds.has(baseParams.workflow) ? baseParams.workflow : 'sdxl-txt2img';
  }

  const cleanBase = buildCleanWorkflowPayloadBase(wfId, baseParams, workflows, models);
  const seedLoras = shot?.loras?.length ? shot.loras : baseParams.loras || [];
  const loras = collectCharactersLoras(matchedChars, [...(cleanBase.loras || []), ...seedLoras]);

  const promptText =
    frameKind === 'last' && shot?.last_frame_prompt ? shot.last_frame_prompt : shot?.prompt || cleanBase.prompt || '';
  const payload = {
    ...cleanBase,
    workflow: wfId,
    workflow_id: wfId,
    mode: wfId.startsWith('sdxl-') ? wfId.replace('sdxl-', '') : cleanBase.mode || 'custom',
    prompt: promptText,
    negative_prompt: shot?.negative_prompt || cleanBase.negative_prompt || '',
    width: Number(shot?.width) || cleanBase.width || 896,
    height: Number(shot?.height) || cleanBase.height || 1280,
    n: 1,
    batch_size: 1,
    seed: -1,
    loras,
  };

  if (wfId === 'comic-illustrious-regional' && shot?.region_left_prompt && shot?.region_right_prompt) {
    payload.region_left_prompt = shot.region_left_prompt;
    payload.region_right_prompt = shot.region_right_prompt;
    payload.region_split = shot.region_split || 'left_right';
  }
  return payload;
}

export function buildShotsToMossLayout(shots = [], template = STUDIO_PAGE_TEMPLATES[1], width = 896, height = 1344) {
  const W = snap16(width, 896);
  const H = snap16(height, 1344);
  const panels = template?.panels || STUDIO_PAGE_TEMPLATES[1].panels;
  const storyShots = getComposableStoryShots(shots);
  const usable = storyShots.filter(s => s && (s.prompt || s.visual_summary)).slice(0, panels.length);
  if (!usable.length) {
    throw new Error('请先生成或填写至少 1 个分镜格');
  }

  const items = [];
  usable.forEach((shot, idx) => {
    const pSpec = panels[idx] || panels[panels.length - 1];
    const [rx1, ry1, rx2, ry2] = pSpec.box;
    const x1 = Math.max(0, Math.min(W - 32, Math.round((0.03 + rx1 * 0.94) * W)));
    const y1 = Math.max(0, Math.min(H - 32, Math.round((0.03 + ry1 * 0.94) * H)));
    const x2 = Math.max(x1 + 32, Math.min(W, Math.round((0.03 + rx2 * 0.94) * W)));
    const y2 = Math.max(y1 + 32, Math.min(H, Math.round((0.03 + ry2 * 0.94) * H)));
    items.push({
      label: (shot.character_names || []).length > 0 ? 'character' : 'object',
      caption: `Manga panel ${idx + 1}: ${shot.prompt || shot.visual_summary}`,
      bbox: [x1, y1, x2, y2],
    });

    const dlg = String(shot.dialogue || '').trim();
    if (dlg && x2 - x1 >= 120 && y2 - y1 >= 96) {
      const isRtl = (template?.reading_order || 'rtl') === 'rtl';
      const bw = Math.max(72, Math.min(Math.round((x2 - x1) * 0.44), W - 16));
      const bh = Math.max(40, Math.min(Math.round((y2 - y1) * 0.28), 140));
      const bx1 = isRtl ? Math.max(x1 + 8, x2 - bw - 10) : Math.min(x2 - bw - 8, x1 + 10);
      const by1 = Math.min(y2 - bh - 8, y1 + 10);
      items.push({
        label: 'text',
        caption: 'Clean white rounded comic speech bubble with crisp black ink dialogue lettering.',
        text: dlg.slice(0, 36),
        bbox: [bx1, by1, Math.min(W, bx1 + bw), Math.min(H, by1 + bh)],
      });
    }
  });

  const draft = {
    width: W,
    height: H,
    bbox_coord_space: 'abs',
    bbox_format: 'xyxy',
    summary: {
      meta: ['comic', 'manga', 'multi-panel'],
      canvas: 'multi_panel',
      caption:
        'Structured multi-panel anime comic page with crisp black panel borders, clean white gutters, consistent characters, dynamic camera angles, and clean speech bubbles.',
    },
    items,
  };

  return {
    prompt: compileMossLayout(draft),
    width: W,
    height: H,
    hasTextItems: items.some(it => it.label === 'text'),
    cleanNegative: neg => stripNegativeTextConflicts(neg),
  };
}

export function buildShotsToRegionalRegions(shots = [], template = STUDIO_PAGE_TEMPLATES[0]) {
  const panels = template?.panels || STUDIO_PAGE_TEMPLATES[0].panels;
  return getComposableStoryShots(shots)
    .slice(0, panels.length)
    .map((shot, idx) => ({
      label: shot.title || panels[idx]?.label || `分区 ${idx + 1}`,
      prompt: String(shot.prompt || shot.visual_summary || '').trim(),
      box: [...(panels[idx]?.box || [0, 0, 1, 1])],
      strength: 1.0,
    }))
    .filter(r => r.prompt);
}

export function buildDramaVideoTaskPayload(
  shot,
  {
    workflows = [],
    route = 'keyframes',
    precision = 'int8',
    tier = 'fast8',
    firstFramePath = '',
    lastFramePath = '',
    sourceVideoFilename = '',
    sourceVideoId = '',
    continueFrames = 5,
    frameInterp = 'off',
    videoCrf = 15,
    project = '',
  } = {},
) {
  const stepTag = tier === 'hq20' ? 'hq20' : '8step';
  const targetPrefix = route === 'continue' ? 'h3-fl2va-continue' : 'h3-fl2va-keyframes';
  const preferredId =
    route === 'ref'
      ? `h3-studio-${tier}-mystic-v5${precision === 'int8' ? '-int8' : ''}`
      : `${targetPrefix}-${stepTag}-${precision}`;
  const picked =
    workflows.find(w => w.id === preferredId) ||
    workflows.find(w => w.id.startsWith(targetPrefix)) ||
    workflows.find(w => w.id.startsWith('h3-'));
  const wfId = picked?.id || preferredId;

  const isPortrait = (Number(shot?.height) || 1344) >= (Number(shot?.width) || 768);
  const vidW = isPortrait ? 544 : 960;
  const vidH = isPortrait ? 960 : 544;
  const durSec = Number(shot?.duration_seconds) || 5;
  const timing = videoTiming(durSec);

  const payload = {
    workflow: wfId,
    workflow_id: wfId,
    mode: 'img2img',
    project: project || '',
    prompt: shot?.video_prompt || shot?.prompt || 'Smooth continuous anime motion and steady camera movement.',
    width: vidW,
    height: vidH,
    duration_seconds: durSec,
    ...timing,
    video_crf: Number(videoCrf) || 15,
    seed: -1,
  };

  if (frameInterp && frameInterp !== 'off') {
    payload.frame_interp = Number(frameInterp);
    payload.output_fps = Number(frameInterp);
  }

  if (route === 'continue') {
    payload.source_video = sourceVideoFilename;
    payload.source_video_id = sourceVideoId || '';
    payload.continue_frames = Number(continueFrames) || 5;
    const kfs = [lastFramePath || firstFramePath].filter(Boolean);
    payload.keyframes = kfs;
  } else if (route === 'ref') {
    payload.ref_images = [firstFramePath, lastFramePath].filter(Boolean);
  } else {
    payload.keyframes = [firstFramePath, lastFramePath].filter(Boolean);
  }
  return payload;
}

function inferLocalShotType(idx, total, beat) {
  const vis = `${beat?.visual || ''} ${beat?.action_hint || ''}`;
  if (/(瞳孔|指尖|火漆|芯片|刀锋|极特写|局部)/.test(vis)) return 'ecu';
  if (/(俯瞰|天台|整座|全景|街道|书店|远景)/.test(vis) || idx === 0) return 'ws';
  if (/(拔刀|腾起|爆发|斩断|仰拍|冲刺)/.test(vis)) return 'low_angle';
  if (/(对视|并肩|两人|走来)/.test(vis) && beat?.dialogue) return 'ots';
  if (beat?.dialogue || /(侧过头|微笑|微怔|神态|表情|抬头)/.test(vis)) return idx % 2 === 0 ? 'cu' : 'ms';
  if (idx === total - 1) return 'cu';
  return ['ws', 'ms', 'cu', 'low_angle'][idx % 4];
}

function extractLocalSceneCues(visualText = '') {
  const cues = [];
  const rules = [
    [/(雨夜|冒雨|雨水|雨伞)/, 'rainy night atmosphere, glistening wet reflections'],
    [/(霓虹|赛博|天台)/, 'cyberpunk neon city skyline, glowing signage'],
    [/(书店|手稿|橡木|窗帘)/, 'cozy vintage second-floor bookstore, warm sunlit dust motes, wooden desk with manuscripts'],
    [/(斜阳|黄昏|夕阳|晚风)/, 'warm golden hour sunset light streaming through window'],
    [/(刀|剑|斩断|银弧)/, 'gleaming katana blade arc, dynamic motion energy'],
    [/(符文|火漆|烛火|黑暗)/, 'dramatic candlelight chiaroscuro, glowing crimson arcane runes'],
    [/(微笑|温柔)/, 'gentle warm smile, soft expressive eyes'],
    [/(惊讶|微怔|收缩)/, 'wide surprised eyes, tense emotional expression'],
  ];
  for (const [re, tag] of rules) {
    if (re.test(visualText)) cues.push(tag);
  }
  return cues.length ? cues.join(', ') : 'expressive character acting, atmospheric lighting, detailed background';
}

function fitLocalBeatsToCount(beats, targetCount) {
  if (beats.length === targetCount) return beats;
  if (beats.length > targetCount) {
    if (targetCount === 1) return [beats[0]];
    const grouped = [];
    for (let i = 0; i < targetCount; i++) {
      const start = Math.round((i * beats.length) / targetCount);
      const end = Math.max(start + 1, Math.round(((i + 1) * beats.length) / targetCount));
      const chunk = beats.slice(start, end);
      grouped.push({
        visual: chunk.map(b => b.visual).join('；'),
        speaker: chunk.find(b => b.speaker)?.speaker || '',
        action_hint: chunk.find(b => b.action_hint)?.action_hint || '',
        dialogue: chunk.map(b => b.dialogue).filter(Boolean).join(' / ').slice(0, 120),
      });
    }
    return grouped;
  }
  const stages = [
    '远景建立空间氛围与人物站位',
    '中景推进动作细节与人物互动',
    '近景捕捉面部微表情与眼神变化',
    '特写关键道具或手部受力张力',
    '低角度戏剧高潮爆发与光影对比',
    '尾声定格留白与情绪余韵',
  ];
  const expanded = [...beats];
  let idx = 0;
  while (expanded.length < targetCount) {
    const base = beats[Math.min(beats.length - 1, idx % beats.length)];
    const note = stages[expanded.length % stages.length];
    expanded.push({ visual: `${base.visual}（${note}）`, speaker: base.speaker || '', action_hint: note, dialogue: '' });
    idx++;
  }
  return expanded.slice(0, targetCount);
}

/**
 * Deterministic client-side storyboard generator (shared by offline fallback & Demo Mode).
 */
export function buildLocalStoryboard({
  pipeline = 'comic',
  script = '',
  characters = DEFAULT_CHARACTER_BIBLE,
  style_preset = '',
  shot_count = 4,
  aspect = '',
  include_booklet_structure = pipeline === 'doujinshi',
} = {}) {
  const count = Math.max(1, Math.min(16, Number(shot_count) || 4));
  const chars = (characters || []).map((c, i) => normalizeCharacter(c, i)).filter(Boolean);
  const useAspect = aspect || (pipeline === 'short_drama' ? '9:16' : '2:3');
  const dimsMap = {
    '9:16': [768, 1344],
    '16:9': [1344, 768],
    '2:3': [896, 1280],
    '3:4': [896, 1152],
    '1:1': [1024, 1024],
    '3:2': [1344, 896],
  };
  const [baseW, baseH] = dimsMap[useAspect] || [896, 1280];
  const style =
    STUDIO_STYLE_PRESETS.find(s => s.id === style_preset) ||
    STUDIO_STYLE_PRESETS.find(
      s => s.id === (pipeline === 'short_drama' ? 'drama_cinematic' : pipeline === 'doujinshi' ? 'doujin_b5' : 'webtoon_color'),
    );

  const rawLines = String(script || '')
    .split(/[\r\n]+/)
    .map(l => l.trim())
    .filter(Boolean);
  const dlgRe = /^(?:[-*•]|\d+[.、)]\s*)?([^\s:：()（）]{1,16})(?:[（(]([^）)]{1,40})[）)])?\s*[:：]\s*[“"「]?(.+?)[”"」]?$/;
  const quoteRe = /[“"「]([^”"」]{1,120})[”"」]/;

  let beats = rawLines
    .map(ln => {
      const clean = ln.replace(/^(?:#{1,4}\s*)?(?:第\s*\d+\s*[镜格幕场]|Shot\s*\d+|Panel\s*\d+)\s*[:：\-—]?\s*/i, '').trim();
      if (!clean) return null;
      const m = dlgRe.exec(clean);
      if (m && !['场景', '画面', '动作', '旁白', '音效', 'scene', 'action', 'audio', 'bgm'].includes(m[1].toLowerCase())) {
        return {
          visual: `${m[1]}${m[2] ? `（${m[2]}）` : ''}：${m[3]}`,
          speaker: m[1],
          action_hint: m[2] || '',
          dialogue: m[3],
        };
      }
      const qm = quoteRe.exec(clean);
      return { visual: clean, speaker: '', action_hint: '', dialogue: qm ? qm[1] : '' };
    })
    .filter(Boolean);

  if (!beats.length) {
    beats = [
      { visual: '开场建立环境与主角登场，光影奠定全篇基调', speaker: '', action_hint: '', dialogue: '' },
      { visual: '角色走入核心场景，神态专注，发现关键线索', speaker: '', action_hint: '', dialogue: '终于找到这里了。' },
      { visual: '近景情绪骤然升温，眼神特写与戏剧冲突爆发', speaker: '', action_hint: '', dialogue: '退后，小心脚下！' },
      { visual: '高潮动作定格与余韵留白，留下悬念钩子', speaker: '', action_hint: '', dialogue: '' },
    ];
  }
  beats = fitLocalBeatsToCount(beats, count);

  const shots = [];
  if (pipeline === 'doujinshi' && include_booklet_structure) {
    const leads = chars.slice(0, 2);
    const anchor = leads.map(buildCharacterAnchor).filter(Boolean).join('; ') || '1girl, anime protagonist';
    const loras = collectCharactersLoras(leads);
    shots.push({
      index: 1,
      title: '设定页 · 角色三视图与表情差分',
      role: 'char_sheet',
      shot_type: 'fs',
      shot_type_label: '全身景 (FS)',
      character_names: leads.map(c => c.name),
      speaker: '',
      dialogue: '',
      bubble_style: 'narration',
      visual_summary: `角色三视图设定卡（${leads.map(c => c.name).join(' / ') || '主角'}）：正/侧/背三视图 + 三组表情差分`,
      prompt: `character reference sheet, multiple views, full body turnaround, front view, side view, back view, three facial expression insets, ${anchor}, clean light grey background, crisp anime lineart, masterpiece, best quality`,
      negative_prompt: 'complex background, perspective distortion, worst quality, bad anatomy, extra fingers, watermark',
      last_frame_prompt: '',
      video_prompt: '',
      duration_seconds: 5,
      h3_frames: 124,
      recommended_workflow_id: 'doujin-char-turnaround',
      width: 1344,
      height: 896,
      loras,
    });
    shots.push({
      index: 2,
      title: 'P01 · 同人志 B5 印刷主视觉封面',
      role: 'cover',
      shot_type: 'low_angle',
      shot_type_label: '低机位仰拍 (张力)',
      character_names: leads.map(c => c.name),
      speaker: '',
      dialogue: '',
      bubble_style: 'narration',
      visual_summary: '同人志 B5 彩色主视觉封面：顶部预留刊名负空间，商业厚涂光影',
      prompt: `B5 doujinshi book cover key visual illustration, ${anchor}, lush painterly gouache and crisp ink linework, volumetric rim lighting, clean negative space at top for title masthead, masterpiece, best quality`,
      negative_prompt: 'monochrome, greyscale, lowres, blurry, bad anatomy, extra fingers, watermark',
      last_frame_prompt: '',
      video_prompt: '',
      duration_seconds: 5,
      h3_frames: 124,
      recommended_workflow_id: 'doujin-cover-cg',
      width: 896,
      height: 1280,
      loras,
    });
  }

  const offset = shots.length;
  beats.forEach((b, i) => {
    const stId = inferLocalShotType(i, beats.length, b);
    const st = STUDIO_SHOT_TYPES.find(t => t.id === stId) || STUDIO_SHOT_TYPES[0];
    const matched = chars.filter(c => `${b.speaker} ${b.visual} ${b.dialogue}`.includes(c.name));
    const activeChars = matched.length ? matched.slice(0, 3) : chars.length ? [chars[i % Math.min(2, chars.length)]] : [];
    const anchor = activeChars.map(buildCharacterAnchor).filter(Boolean).join(', ') || '1girl, expressive anime protagonist';
    const sceneEn = extractLocalSceneCues(b.visual);
    const loras = collectCharactersLoras(activeChars);
    const isClimaxCg = pipeline === 'doujinshi' && beats.length >= 3 && i === beats.length - 1;
    const wfId = isClimaxCg
      ? 'doujin-cover-cg'
      : activeChars.length >= 2 && pipeline !== 'short_drama' && style.id !== 'moss_multipanel'
        ? 'comic-illustrious-regional'
        : style.workflow_id;
    const durSec = i === beats.length - 1 ? 8 : 5;
    const timing = videoTiming(durSec);
    const pageNum = pipeline === 'doujinshi' && include_booklet_structure ? i + 2 : i + 1;
    const doujinPageKind = isClimaxCg
      ? '高潮全彩跨页 CG'
      : style.tone_mode === 'color'
        ? '全彩本篇内页'
        : '黑白本篇内页';
    const titlePrefix =
      pipeline === 'short_drama'
        ? `第 ${i + 1} 镜`
        : pipeline === 'doujinshi'
          ? `P${String(pageNum).padStart(2, '0')} · ${doujinPageKind}`
          : `第 ${i + 1} 格`;

    shots.push({
      index: offset + i + 1,
      title: `${titlePrefix} · ${st.label.split(' ')[0]}`,
      role: isClimaxCg
        ? 'spread_cg'
        : activeChars.length >= 2 && wfId === 'comic-illustrious-regional'
          ? 'dual_panel'
          : pipeline === 'short_drama'
            ? 'shot'
            : pipeline === 'doujinshi'
              ? 'page'
              : 'panel',
      shot_type: st.id,
      shot_type_label: st.label,
      character_names: activeChars.map(c => c.name),
      speaker: b.speaker || (b.dialogue && activeChars[0]?.name) || '',
      dialogue: b.dialogue || '',
      bubble_style: !b.dialogue
        ? 'narration'
        : /[！!]/.test(b.dialogue)
          ? 'shout'
          : /(心想|独白|内心)/.test(b.visual)
            ? 'thought'
            : 'speech',
      visual_summary: b.visual,
      prompt: `${isClimaxCg ? 'full-color climax CG illustration, lush painterly lighting, emotional peak' : style.positive_prefix}, ${st.promptTag}, ${anchor}, ${sceneEn}, masterpiece, best quality`,
      negative_prompt: isClimaxCg ? 'monochrome, greyscale, lowres, blurry, bad anatomy, extra fingers, watermark' : style.negative,
      region_left_prompt: activeChars.length >= 2 ? `${buildCharacterAnchor(activeChars[0])}, ${sceneEn}` : '',
      region_right_prompt: activeChars.length >= 2 ? `${buildCharacterAnchor(activeChars[1])}, ${sceneEn}` : '',
      last_frame_prompt:
        pipeline === 'short_drama'
          ? `${style.positive_prefix}, ${st.promptTag}, ${anchor}, ${sceneEn}, completed gesture and shifted emotional gaze at end of shot, consistent lighting, masterpiece, best quality`
          : '',
      video_prompt:
        pipeline === 'short_drama'
          ? `One continuous unbroken single-take shot, no cuts, no scene transitions. ${st.motionTag}, natural hair and cloth physics.\nAudio: ${
              b.dialogue ? `clear emotional voice speaking "${b.dialogue}", subtle ambient background.` : 'natural atmospheric ambient sound, no dialogue.'
            }`
          : '',
      duration_seconds: durSec,
      actual_duration_seconds: timing.actual_duration_seconds,
      h3_frames: timing.length,
      recommended_workflow_id: wfId,
      width: isClimaxCg ? 1280 : baseW,
      height: isClimaxCg ? 896 : baseH,
      loras,
    });
  });

  return {
    ok: true,
    pipeline,
    aspect: useAspect,
    style_preset: style.id,
    llm_used: false,
    note: '',
    shots,
  };
}
