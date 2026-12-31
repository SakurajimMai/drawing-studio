import { isMossLayoutPrompt, injectTriggerIntoMossLayout, unwrapJsonString } from './mossLayout.js';

export const CIVITAI_MODEL_TYPES = [
  ['LORA', 'LoRA'],
  ['LoCon', 'LoCon'],
  ['Checkpoint', 'Checkpoint'],
];

export const CIVITAI_BASE_MODELS = [
  ['', '全部底模'],
  ['Illustrious', 'Illustrious'],
  ['SDXL 1.0', 'SDXL 1.0'],
  ['Anima', 'Anima'],
  ['Pony', 'Pony'],
  ['NoobAI', 'NoobAI'],
  ['Flux.1 D', 'Flux.1 D'],
];

export const CIVITAI_SORTS = [
  ['Highest Rated', '最高评分'],
  ['Most Downloaded', '最多下载'],
  ['Newest', '最新发布'],
];

export const ALL_DRIVE_KINDS = [
  ['checkpoints', 'checkpoints (SD/Illustrious 底模)'],
  ['diffusion_models', 'diffusion_models (MOSS/Anima/H3/Krea2)'],
  ['loras', 'loras (风格/加速 LoRA)'],
  ['text_encoders', 'text_encoders (Qwen/CLIP 文本编码器)'],
  ['vae', 'vae (VAE 模型)'],
  ['seedvr2', 'seedvr2 (SeedVR2 精修模型)'],
  ['latent_upscale_models', 'latent_upscale_models (潜空间放大)'],
  ['vfi_models', 'vfi_models (RIFE 视频补帧)'],
  ['upscale_models', 'upscale_models (ESRGAN 放大)'],
  ['controlnet', 'controlnet'],
  ['embeddings', 'embeddings'],
  ['llm', 'llm (GGUF / NInfer 大模型权重)'],
];

export const PULL_DRIVE_KINDS = [
  ['loras', 'loras (LoRA / LoCon)'],
  ['checkpoints', 'checkpoints (底模)'],
  ['diffusion_models', 'diffusion_models (UNET/DiT)'],
  ['vae', 'vae (VAE)'],
  ['controlnet', 'controlnet'],
  ['embeddings', 'embeddings'],
];

export function buildCivitaiSearchUrl({
  q = '',
  types = 'LORA',
  base_model = '',
  sort = 'Highest Rated',
  nsfw = false,
  limit = 12,
  page = 1,
} = {}) {
  const params = new URLSearchParams();
  params.set('q', String(q || '').trim());
  params.set('types', String(types || 'LORA'));
  params.set('base_model', String(base_model || ''));
  params.set('sort', String(sort || 'Highest Rated'));
  params.set('nsfw', nsfw ? 'true' : 'false');
  params.set('limit', String(Math.max(1, Math.min(50, Number(limit) || 12))));
  params.set('page', String(Math.max(1, Number(page) || 1)));
  return `/api/civitai/search?${params.toString()}`;
}

export function formatCompactCount(value) {
  const n = Number(value);
  if (!Number.isFinite(n) || n < 0) return '0';
  if (n >= 1_000_000) return `${(n / 1_000_000).toFixed(n >= 10_000_000 ? 1 : 2).replace(/\.?0+$/, '')}M`;
  if (n >= 1_000) return `${(n / 1_000).toFixed(n >= 100_000 ? 0 : 1).replace(/\.0$/, '')}K`;
  return String(Math.round(n));
}

export function maskTokenPreview(token) {
  const clean = String(token || '').trim();
  if (!clean) return '';
  if (clean.length <= 8) return `${clean.slice(0, 2)}...${clean.slice(-2)}`;
  return `${clean.slice(0, 4)}...${clean.slice(-4)}`;
}

export function parseCivitaiInputHint(raw) {
  const text = String(raw || '').trim();
  if (!text) return { kind: 'empty', label: '', valid: false };
  if (/^urn:air:/i.test(text)) {
    const m = text.match(/civitai:(\d+)(?:@(\d+))?/i);
    return {
      kind: 'air',
      label: m ? `AIR 标识 · 模型 #${m[1]}${m[2] ? ` / 版本 #${m[2]}` : ''}` : 'AIR 标识 (urn:air:...)',
      modelId: m ? Number(m[1]) : null,
      versionId: m?.[2] ? Number(m[2]) : null,
      valid: true,
    };
  }
  if (/^\d{3,12}$/.test(text)) {
    return {
      kind: 'id',
      label: `数字 ID #${text}（自动探测模型/版本）`,
      modelId: Number(text),
      versionId: null,
      valid: true,
    };
  }
  const dlMatch = text.match(/civitai\.(?:com|red)\/api\/download\/models\/(\d+)/i);
  if (dlMatch) {
    return {
      kind: 'download_url',
      label: `下载直链 · 版本 #${dlMatch[1]}`,
      modelId: null,
      versionId: Number(dlMatch[1]),
      valid: true,
    };
  }
  const modelMatch = text.match(/civitai\.(?:com|red)\/models\/(\d+)/i);
  if (modelMatch) {
    const verMatch = text.match(/[?&]modelVersionId=(\d+)/i);
    return {
      kind: 'url',
      label: `模型页链接 · #${modelMatch[1]}${verMatch ? ` (版本 #${verMatch[1]})` : ''}`,
      modelId: Number(modelMatch[1]),
      versionId: verMatch ? Number(verMatch[1]) : null,
      valid: true,
    };
  }
  return {
    kind: 'unknown',
    label: '请粘贴 Civitai 链接、模型/版本数字 ID 或 urn:air:... 标识',
    valid: false,
  };
}

export function getCivitaiModelUrl(model) {
  if (!model || typeof model !== 'object') return '';
  if (typeof model.civitai_url === 'string' && model.civitai_url.trim()) {
    return model.civitai_url.trim();
  }
  const modelId = model.civitai_model_id ?? model.model_id;
  const versionId = model.civitai_version_id ?? model.version_id;
  if (modelId) {
    return `https://civitai.com/models/${encodeURIComponent(String(modelId))}${versionId ? `?modelVersionId=${encodeURIComponent(String(versionId))}` : ''}`;
  }
  return '';
}

export function defaultDriveKindForCivitaiType(type, fallback = 'loras') {
  const norm = String(type || '').toLowerCase();
  if (norm === 'checkpoint' || norm === 'checkpoints') return 'checkpoints';
  if (norm === 'vae') return 'vae';
  if (norm === 'controlnet') return 'controlnet';
  if (norm === 'textualinversion' || norm === 'embedding' || norm === 'embeddings') return 'embeddings';
  if (norm === 'upscaler' || norm === 'upscale' || norm === 'upscale_models') return 'upscale_models';
  if (norm === 'lora' || norm === 'locon' || norm === 'dora' || norm === 'loras') return 'loras';
  return fallback || 'loras';
}

const COVER_GRADIENTS = [
  'linear-gradient(135deg, #1d4ed8 0%, #7c3aed 100%)',
  'linear-gradient(135deg, #0f766e 0%, #0284c7 100%)',
  'linear-gradient(135deg, #b45309 0%, #dc2626 100%)',
  'linear-gradient(135deg, #4338ca 0%, #db2777 100%)',
  'linear-gradient(135deg, #1e293b 0%, #0f766e 100%)',
  'linear-gradient(135deg, #7e22ce 0%, #2563eb 100%)',
];

export function coverGradientForSeed(seed = '') {
  const str = String(seed || 'civitai');
  let hash = 0;
  for (let i = 0; i < str.length; i++) {
    hash = ((hash << 5) - hash + str.charCodeAt(i)) | 0;
  }
  return COVER_GRADIENTS[Math.abs(hash) % COVER_GRADIENTS.length];
}

function normalizeFamilyTokens(raw) {
  const s = String(raw || '').toLowerCase();
  if (!s) return [];
  const tokens = new Set();
  if (/illustrious|ilxl|wai_illustrious/i.test(s)) tokens.add('illustrious');
  if (/noobai|noob\b/i.test(s)) tokens.add('noobai');
  if (/pony/i.test(s)) tokens.add('pony');
  if (/sdxl|sd\s*xl/i.test(s) || tokens.has('illustrious') || tokens.has('noobai') || tokens.has('pony')) {
    tokens.add('sdxl');
  }
  if (/anima|animayume/i.test(s)) tokens.add('anima');
  if (/moss/i.test(s)) tokens.add('moss');
  if (/flux|krea/i.test(s)) tokens.add('flux');
  if (/minimax|h3/i.test(s)) tokens.add('h3');
  if (/sd\s*1\.?5|sd15/i.test(s)) tokens.add('sd15');
  if (/qwen/i.test(s)) tokens.add('qwen');
  if (!tokens.size) {
    const clean = s.replace(/[^a-z0-9]+/g, ' ').trim();
    if (clean) tokens.add(clean);
  }
  return Array.from(tokens);
}

export function inferActiveFamily(selectedWorkflow, params = {}, models = []) {
  const currentModel = (models || []).find(
    m => m.id === params?.model || m.filename === params?.model || m.name === params?.model || m.comfy_name === params?.model,
  );
  const wfGraphText = selectedWorkflow?.workflow
    ? Object.values(selectedWorkflow.workflow)
        .map(n => [n?.inputs?.ckpt_name, n?.inputs?.unet_name].filter(Boolean).join(' '))
        .join(' ')
    : '';
  const combined = [
    selectedWorkflow?.family,
    selectedWorkflow?.id,
    selectedWorkflow?.name,
    wfGraphText,
    currentModel?.family,
    currentModel?.name,
    currentModel?.filename,
    params?.model,
  ]
    .filter(Boolean)
    .join(' ');

  if (/moss/i.test(combined)) return 'MOSS';
  if (/anima/i.test(combined)) return 'Anima';
  if (/illustrious/i.test(combined)) return 'Illustrious';
  if (/noobai|noob\b/i.test(combined)) return 'NoobAI';
  if (/pony/i.test(combined)) return 'Pony';
  if (/flux|krea/i.test(combined)) return 'Flux';
  if (/minimax|h3/i.test(combined)) return 'MiniMax H3';
  if (/sdxl/i.test(combined)) return 'SDXL';
  return currentModel?.family || '';
}

export function isLoraFamilyMatch(lora, activeFamily) {
  if (!lora || !activeFamily) return false;
  const activeTokens = normalizeFamilyTokens(activeFamily);
  if (!activeTokens.length) return false;
  const loraText = [
    lora.family,
    lora.base_model,
    lora.name,
    lora.filename,
    ...(Array.isArray(lora.tags) ? lora.tags : []),
  ]
    .filter(Boolean)
    .join(' ');
  const loraTokens = normalizeFamilyTokens(loraText);
  if (!loraTokens.length) return false;

  // Prefer exact sub-family match for Illustrious / Pony / NoobAI / Anima / MOSS / Flux / H3
  const primaryActive = activeTokens[0];
  if (loraTokens.includes(primaryActive)) return true;
  // Illustrious, NoobAI, and Pony are SDXL-compatible when activeFamily is generic SDXL
  if (primaryActive === 'sdxl' && loraTokens.includes('sdxl')) return true;
  if (['illustrious', 'noobai', 'pony'].includes(primaryActive) && loraTokens.length === 1 && loraTokens[0] === 'sdxl') {
    return true;
  }
  return false;
}

export function sortLorasForContext(loras = [], activeFamily = '') {
  const rank = item => {
    const isSlot = item?.node_id != null ? 0 : 1;
    const isFamily = activeFamily && isLoraFamilyMatch(item, activeFamily) ? 0 : 1;
    const isReady = item?.status === 'ready' || item?.stage === 'ready' ? 0 : 1;
    return isSlot * 100 + isFamily * 10 + isReady;
  };
  return [...loras].sort((a, b) => rank(a) - rank(b));
}

export function resolveLoraRecord(loraSlot, models = []) {
  if (!loraSlot || !Array.isArray(models)) return null;
  const slotId = loraSlot.id;
  const slotName = loraSlot.name;
  const slotVerId = loraSlot.civitai_version_id;
  return (
    models.find(
      m =>
        (slotId && (m.id === slotId || m.filename === slotId || m.comfy_name === slotId)) ||
        (slotName && (m.filename === slotName || m.name === slotName || m.comfy_name === slotName)) ||
        (slotVerId != null && m.civitai_version_id != null && String(m.civitai_version_id) === String(slotVerId)),
    ) || null
  );
}

function escapeRegExp(s) {
  return String(s).replace(/[.*+?^${}()|[\]\\]/g, '\\$&');
}

function splitPlainTokens(text) {
  return String(text || '')
    .split(',')
    .map(part => part.trim())
    .filter(Boolean);
}

export function hasTriggerInPrompt(promptText, trigger) {
  const clean = String(trigger || '').trim();
  if (!clean) return false;
  const raw = String(promptText || '');
  if (!raw.trim()) return false;

  let target = raw;
  if (isMossLayoutPrompt(raw)) {
    try {
      const parsed = JSON.parse(unwrapJsonString(raw));
      target = String(parsed?.summary?.caption || '');
    } catch {
      target = raw;
    }
  }

  const lowerClean = clean.toLowerCase();
  const parts = splitPlainTokens(target);
  if (parts.some(p => p.toLowerCase() === lowerClean)) return true;

  // Fallback for multi-word phrase inside free-form prose
  const re = new RegExp(`(^|[\\s,，;；(（])${escapeRegExp(clean)}($|[\\s,，;；)）])`, 'i');
  return re.test(target);
}

function removeTriggerFromPlainText(text, trigger) {
  const clean = String(trigger || '').trim();
  if (!clean) return String(text || '');
  const lowerClean = clean.toLowerCase();
  const parts = splitPlainTokens(text);
  const filtered = parts.filter(part => part.toLowerCase() !== lowerClean);
  if (filtered.length !== parts.length) {
    return filtered.join(', ');
  }
  const re = new RegExp(`(?:,\\s*)?${escapeRegExp(clean)}(?:\\s*,)?`, 'ig');
  return String(text || '')
    .replace(re, match => (match.startsWith(',') && match.endsWith(',') ? ', ' : ''))
    .replace(/^\s*,\s*|\s*,\s*$/g, '')
    .replace(/\s*,\s*,\s*/g, ', ')
    .replace(/\s{2,}/g, ' ')
    .trim();
}

export function toggleTriggerInPrompt(promptText, trigger) {
  const clean = String(trigger || '').trim();
  if (!clean) return { prompt: String(promptText || ''), added: false };
  const raw = String(promptText || '');

  if (hasTriggerInPrompt(raw, clean)) {
    if (isMossLayoutPrompt(raw)) {
      try {
        const parsed = JSON.parse(unwrapJsonString(raw));
        const nextCaption = removeTriggerFromPlainText(parsed.summary?.caption || '', clean);
        if (nextCaption) {
          parsed.summary.caption = nextCaption;
          return { prompt: JSON.stringify(parsed), added: false };
        }
        return { prompt: raw, added: false };
      } catch {
        return { prompt: removeTriggerFromPlainText(raw, clean), added: false };
      }
    }
    return { prompt: removeTriggerFromPlainText(raw, clean), added: false };
  }

  return {
    prompt: injectTriggerIntoMossLayout(raw, clean),
    added: true,
  };
}

function toPythonLiteral(value, depth = 1) {
  if (value === null || value === undefined) return 'None';
  if (typeof value === 'boolean') return value ? 'True' : 'False';
  if (typeof value === 'number') return String(value);
  if (typeof value === 'string') return JSON.stringify(value);
  const pad = '    '.repeat(depth);
  const innerPad = '    '.repeat(depth + 1);
  if (Array.isArray(value)) {
    if (!value.length) return '[]';
    return `[\n${value.map(v => `${innerPad}${toPythonLiteral(v, depth + 1)},`).join('\n')}\n${pad}]`;
  }
  const entries = Object.entries(value);
  if (!entries.length) return '{}';
  return `{\n${entries.map(([k, v]) => `${innerPad}${JSON.stringify(k)}: ${toPythonLiteral(v, depth + 1)},`).join('\n')}\n${pad}}`;
}

function buildPostSnippets({ base, token, endpoint, payload, timeout, printCode }) {
  const jsonBody = JSON.stringify(payload, null, 2).replace(/\n/g, '\n  ');
  const curl = `curl -sS -X POST "${base}${endpoint}" \\\n  -H "Authorization: Bearer ${token}" \\\n  -H "Content-Type: application/json" \\\n  -d '${jsonBody}'`;
  const python = `import requests\n\nBASE_URL = "${base}"\nHEADERS = {"Authorization": "Bearer ${token}"}\n\nresp = requests.post(\n    f"{BASE_URL}${endpoint}",\n    headers=HEADERS,\n    json=${toPythonLiteral(payload, 1)},\n    timeout=${timeout},\n)\nresp.raise_for_status()\n${printCode}`;
  return { curl, python };
}

export function buildCivitaiApiSnippets({
  origin = 'http://127.0.0.1:8000',
  apiKey = 'ds-your-api-key',
  sampleVersionId = 3430983,
  sampleModelUrl = 'https://civitai.com/models/2543841?modelVersionId=3430983',
  sampleLoraFilename = 'my_lora.safetensors',
  samplePrompt = '1girl, anime editorial portrait, warm lantern rim light',
} = {}) {
  const base = String(origin || 'http://127.0.0.1:8000').replace(/\/+$/, '');
  const token = String(apiKey || 'ds-your-api-key').trim() || 'ds-your-api-key';
  const sampleLoras = [
    `${sampleLoraFilename}:0.8`,
    { civitai_version_id: sampleVersionId, weight: 0.8 },
  ];

  return {
    pull: buildPostSnippets({
      base,
      token,
      endpoint: '/api/civitai/pull',
      payload: {
        input: sampleModelUrl,
        kind: 'loras',
        mode: 'auto',
        also_cache_gpu: true,
      },
      timeout: 60,
      printCode: 'data = resp.json()\nprint("Download job:", data["job"]["id"], data["resolved"]["name"])',
    }),
    generate_v1: buildPostSnippets({
      base,
      token,
      endpoint: '/v1/images/generations',
      payload: {
        model: 'moss-sft',
        prompt: samplePrompt,
        size: '896x1280',
        loras: sampleLoras,
        auto_trigger_words: true,
      },
      timeout: 300,
      printCode: 'print(resp.json())',
    }),
    generate_tasks: buildPostSnippets({
      base,
      token,
      endpoint: '/api/tasks',
      payload: {
        workflow_id: 'moss-sft',
        prompt: samplePrompt,
        width: 896,
        height: 1280,
        loras: sampleLoras,
        auto_trigger_words: true,
      },
      timeout: 60,
      printCode: 'print("Queued task:", resp.json()["id"])',
    }),
    civitai_post: buildPostSnippets({
      base,
      token,
      endpoint: '/api/civitai/posts',
      payload: {
        gallery_ids: ['demo-gal-1'],
        title: 'Lantern Courtyard Study',
        detail: 'Created with Drawing Studio & MOSS SFT.',
        tags: ['anime', 'illustration', 'moss'],
        publish: false,
        embed_metadata: true,
      },
      timeout: 90,
      printCode: 'post = resp.json()\nprint("Civitai post:", post["post_id"], post["status"], post["url"])',
    }),
    hf_upload: buildPostSnippets({
      base,
      token,
      endpoint: '/api/huggingface/upload',
      payload: {
        repo_id: 'your-username/drawing-studio-archive',
        repo_type: 'dataset',
        gallery_id: 'demo-gal-1',
        path_in_repo: 'artworks/',
        create_repo: true,
        private: true,
        include_metadata: true,
      },
      timeout: 180,
      printCode: 'res = resp.json()\nprint("HF commit:", res["commit_url"])',
    }),
  };
}
