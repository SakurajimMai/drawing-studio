import { makeDemoArtworkSvg } from './demoData.js';
import { defaultDriveKindForCivitaiType, maskTokenPreview, parseCivitaiInputHint } from './civitaiHelpers.js';

export const cloneDemoValue = value => structuredClone(value);
const clone = cloneDemoValue;

export function parseDemoBody(options) {
  if (!options?.body) return {};
  if (typeof options.body === 'string') {
    try {
      return JSON.parse(options.body);
    } catch {
      return {};
    }
  }
  return options.body;
}

function createInitialTokenState() {
  return {
    civitai_configured: true,
    civitai_token_preview: 'civi...9a2f',
    hf_configured: false,
    hf_token_preview: '',
    use_hf_mirror: false,
    hf_endpoint: 'https://huggingface.co',
    hf_endpoint_mode: 'official',
    updated_at: Math.floor(Date.now() / 1000) - 3600,
  };
}

let tokenState = createInitialTokenState();
let pullSeq = 9000;
let postSeq = 500000;
let demoPosts = new Map();

export function resetCivitaiDemoState() {
  tokenState = createInitialTokenState();
  pullSeq = 9000;
  postSeq = 500000;
  demoPosts = new Map();
}

export function handlesCivitaiDemoPath(rawPath) {
  const path = String(rawPath || '').split('?')[0];
  return (
    path === '/api/integrations/tokens' ||
    path === '/api/civitai/config' ||
    path === '/api/civitai/search' ||
    path === '/api/civitai/resolve' ||
    path === '/api/civitai/pull' ||
    path === '/api/civitai/upload' ||
    path === '/api/civitai/posts' ||
    /^\/api\/civitai\/posts\/\d+(\/publish)?$/.test(path) ||
    path === '/api/huggingface/search' ||
    path === '/api/huggingface/resolve' ||
    path === '/api/huggingface/pull' ||
    path === '/api/huggingface/upload' ||
    path === '/api/loras'
  );
}

function makeDemoCatalog() {
  return [
    {
      model_id: 2543841,
      name: 'WangZhe 2.5D Painterly Style',
      type: 'LORA',
      kind: 'loras',
      creator: 'StudioInkArt',
      tags: ['anime', '2.5d', 'painterly', 'lighting'],
      stats: { downloadCount: 48210, rating: 4.96, thumbsUpCount: 6420 },
      nsfw: false,
      versions: [
        {
          version_id: 3430983,
          name: 'v2.5 · Illustrious / MOSS',
          base_model: 'Illustrious',
          family: 'Illustrious',
          trained_words: ['wangzhe_25d', 'luminous rim light', 'painterly brushwork'],
          filename: 'moss_wangzhe_25d.safetensors',
          size_bytes: 286_261_248,
          sha256: 'A9F4D8C10E52B73192C4410E88F3C9A1721E0B4B90C2F1E84A2376511A9C4D21',
          download_url: 'https://civitai.com/api/download/models/3430983',
          preview_url: makeDemoArtworkSvg({
            title: 'WangZhe 2.5D v2.5',
            subtitle: 'Illustrious · Painterly Glow LoRA',
            badge: 'CIVITAI LORA',
            width: 640,
            height: 440,
            palette: 'twilight',
            style: 'courtyard',
          }),
          recommended_weight: 0.8,
        },
        {
          version_id: 3410021,
          name: 'v1.8 · SDXL 1.0',
          base_model: 'SDXL 1.0',
          family: 'SDXL 1.0',
          trained_words: ['wangzhe_style', 'soft cel shading'],
          filename: 'wangzhe_25d_sdxl_v18.safetensors',
          size_bytes: 228_589_568,
          sha256: 'E210C99F54B8A1200E776B5321AA90DF44512C887E312B0944510C12398AEE02',
          download_url: 'https://civitai.com/api/download/models/3410021',
          preview_url: makeDemoArtworkSvg({
            title: 'WangZhe 2.5D v1.8',
            subtitle: 'SDXL 1.0 Classic Edition',
            badge: 'SDXL 1.0',
            width: 640,
            height: 440,
            palette: 'amber',
            style: 'poster',
          }),
          recommended_weight: 0.75,
        },
      ],
    },
    {
      model_id: 1984210,
      name: 'Oblivion CGI Volumetric Glow',
      type: 'LORA',
      kind: 'loras',
      creator: 'OblivionLab',
      tags: ['cgi', 'volumetric', 'cinematic', 'moss'],
      stats: { downloadCount: 31940, rating: 4.91, thumbsUpCount: 4180 },
      nsfw: false,
      versions: [
        {
          version_id: 3415950,
          name: 'v1.0 · MOSS / Anima',
          base_model: 'Anima',
          family: 'MOSS',
          trained_words: ['oblivion cgi style', 'cinematic volumetric glow'],
          filename: 'moss_oblivion_cgi_v1.safetensors',
          size_bytes: 295_000_000,
          sha256: '71B2C3D4E5F60718293A4B5C6D7E8F90123456789ABCDEF0123456789ABCDEF0',
          download_url: 'https://civitai.com/api/download/models/3415950',
          preview_url: makeDemoArtworkSvg({
            title: 'Oblivion CGI Style',
            subtitle: 'Volumetric Rim Glow · MOSS',
            badge: 'ALREADY IN DRIVE',
            width: 640,
            height: 440,
            palette: 'arctic',
            style: 'poster',
          }),
          recommended_weight: 0.85,
        },
      ],
    },
    {
      model_id: 2150942,
      name: 'Celestial Ink & Gold Foil Illustration',
      type: 'LORA',
      kind: 'loras',
      creator: 'KumoAtelier',
      tags: ['ink', 'gold foil', 'editorial', 'illustrious'],
      stats: { downloadCount: 89400, rating: 4.98, thumbsUpCount: 11250 },
      nsfw: false,
      versions: [
        {
          version_id: 3501122,
          name: 'v3.0 · Illustrious XL',
          base_model: 'Illustrious',
          family: 'Illustrious',
          trained_words: ['celestial_ink', 'gold leaf accents', 'calligraphic lineart'],
          filename: 'celestial_ink_gold_ilxl_v3.safetensors',
          size_bytes: 174_063_616,
          sha256: 'C8F3019A445E8921D7A2003198744B1098F211CA9832110E445566778899AABB',
          download_url: 'https://civitai.com/api/download/models/3501122',
          preview_url: makeDemoArtworkSvg({
            title: 'Celestial Ink & Gold',
            subtitle: 'Illustrious XL · Editorial Lineart',
            badge: 'TOP RATED',
            width: 640,
            height: 440,
            palette: 'courtyard',
            style: 'courtyard',
          }),
          recommended_weight: 0.85,
        },
        {
          version_id: 3498801,
          name: 'v2.4 · NoobAI EPS',
          base_model: 'NoobAI',
          family: 'NoobAI',
          trained_words: ['celestial_ink', 'gold foil'],
          filename: 'celestial_ink_noobai_v24.safetensors',
          size_bytes: 162_529_280,
          sha256: '91E2019A445E8921D7A2003198744B1098F211CA9832110E445566778899CCDD',
          download_url: 'https://civitai.com/api/download/models/3498801',
          preview_url: makeDemoArtworkSvg({
            title: 'Celestial Ink NoobAI',
            subtitle: 'NoobAI EPS v2.4',
            badge: 'NOOBAI',
            width: 640,
            height: 440,
            palette: 'emerald',
            style: 'poster',
          }),
          recommended_weight: 0.8,
        },
      ],
    },
    {
      model_id: 2290184,
      name: 'Starlight Anime HSR CG Finisher',
      type: 'LORA',
      kind: 'loras',
      creator: 'NekoWorks',
      tags: ['anima', 'hsr', 'cg', 'rim light'],
      stats: { downloadCount: 61320, rating: 4.94, thumbsUpCount: 8390 },
      nsfw: false,
      versions: [
        {
          version_id: 3560190,
          name: 'v2.0 · Anima',
          base_model: 'Anima',
          family: 'Anima',
          trained_words: ['starlight cg', 'crystalline highlights', 'clean anime finish'],
          filename: 'starlight_anima_cg_v2.safetensors',
          size_bytes: 218_103_808,
          sha256: '44A1019A445E8921D7A2003198744B1098F211CA9832110E4455667788991122',
          download_url: 'https://civitai.com/api/download/models/3560190',
          preview_url: makeDemoArtworkSvg({
            title: 'Starlight Anima CG',
            subtitle: 'Anima · High-Clarity Rim Lighting',
            badge: 'ANIMA',
            width: 640,
            height: 440,
            palette: 'editorial',
            style: 'courtyard',
          }),
          recommended_weight: 0.75,
        },
      ],
    },
    {
      model_id: 2374501,
      name: 'Cyber Retro Magazine Layout LoCon',
      type: 'LoCon',
      kind: 'loras',
      creator: 'PixelPress',
      tags: ['locon', 'poster', 'graphic', 'pony'],
      stats: { downloadCount: 24800, rating: 4.86, thumbsUpCount: 2910 },
      nsfw: false,
      versions: [
        {
          version_id: 3610420,
          name: 'v1.5 · Pony Diffusion V6',
          base_model: 'Pony',
          family: 'Pony',
          trained_words: ['retro_mag_cover', 'halftone print texture', 'bold editorial framing'],
          filename: 'cyber_retro_mag_pony_v15.safetensors',
          size_bytes: 148_897_792,
          sha256: 'BB12019A445E8921D7A2003198744B1098F211CA9832110E4455667788993344',
          download_url: 'https://civitai.com/api/download/models/3610420',
          preview_url: '',
          recommended_weight: 0.7,
        },
      ],
    },
    {
      model_id: 2491022,
      name: 'Flux Editorial Film Grain & Skin Detail',
      type: 'LORA',
      kind: 'loras',
      creator: 'AnalogLens',
      tags: ['flux', 'film', 'photography', 'detail'],
      stats: { downloadCount: 112400, rating: 4.92, thumbsUpCount: 14500 },
      nsfw: false,
      versions: [
        {
          version_id: 3721880,
          name: 'v1.2 · Flux.1 D',
          base_model: 'Flux.1 D',
          family: 'Flux.1 D',
          trained_words: ['kodak editorial film', 'natural skin texture', '35mm soft grain'],
          filename: 'flux_editorial_film_v12.safetensors',
          size_bytes: 314_572_800,
          sha256: 'DD55019A445E8921D7A2003198744B1098F211CA9832110E4455667788995566',
          download_url: 'https://civitai.com/api/download/models/3721880',
          preview_url: makeDemoArtworkSvg({
            title: 'Flux Editorial Film',
            subtitle: 'Flux.1 D · 35mm Film & Texture',
            badge: 'FLUX.1 D',
            width: 640,
            height: 440,
            palette: 'amber',
            style: 'poster',
          }),
          recommended_weight: 0.65,
        },
      ],
    },
    {
      model_id: 1844219,
      name: 'WAI-NSFW-Illustrious-SDXL Checkpoint',
      type: 'Checkpoint',
      kind: 'checkpoints',
      creator: 'WAI_Creator',
      tags: ['checkpoint', 'illustrious', 'sdxl', 'anime'],
      stats: { downloadCount: 342000, rating: 4.99, thumbsUpCount: 38900 },
      nsfw: false,
      versions: [
        {
          version_id: 3201888,
          name: 'v17.0 · Illustrious',
          base_model: 'Illustrious',
          family: 'Illustrious',
          trained_words: ['masterpiece', 'best quality'],
          filename: 'wai_illustrious_sdxl_v17.safetensors',
          size_bytes: 6_930_000_000,
          sha256: 'EE99019A445E8921D7A2003198744B1098F211CA9832110E4455667788997788',
          download_url: 'https://civitai.com/api/download/models/3201888',
          preview_url: makeDemoArtworkSvg({
            title: 'WAI Illustrious v17',
            subtitle: 'Checkpoint · 6.5 GB · SDXL / IL',
            badge: 'CHECKPOINT',
            width: 640,
            height: 440,
            palette: 'emerald',
            style: 'courtyard',
          }),
          recommended_weight: 1.0,
        },
      ],
    },
  ];
}

function decorateWithDriveState(item, demoModels = []) {
  const copy = clone(item);
  copy.versions = (copy.versions || []).map(v => {
    const match = (demoModels || []).find(
      m =>
        (m.civitai_version_id != null && String(m.civitai_version_id) === String(v.version_id)) ||
        (m.filename && v.filename && m.filename.toLowerCase() === v.filename.toLowerCase()),
    );
    return {
      ...v,
      already_in_drive: Boolean(match),
      existing_model_id: match?.id || null,
    };
  });
  return copy;
}

function resolveCatalogModel(input, versionId, demoModels) {
  const catalog = makeDemoCatalog();
  const hint = parseCivitaiInputHint(input);
  const targetVer = versionId ? Number(versionId) : hint.versionId;
  const targetModel = hint.modelId;

  let matched = null;
  let selectedVersionId = null;

  if (targetVer) {
    matched = catalog.find(m => m.versions.some(v => v.version_id === targetVer));
    if (matched) selectedVersionId = targetVer;
  }
  if (!matched && targetModel) {
    matched =
      catalog.find(m => m.model_id === targetModel) ||
      catalog.find(m => m.versions.some(v => v.version_id === targetModel));
    if (matched) {
      const verMatch = matched.versions.find(v => v.version_id === targetModel);
      selectedVersionId = verMatch ? verMatch.version_id : matched.versions[0]?.version_id;
    }
  }

  if (!matched && String(input || '').trim()) {
    const fallbackModelId = targetModel || 2800001;
    const fallbackVerId = targetVer || (targetModel ? targetModel + 1000 : 3800001);
    matched = {
      model_id: fallbackModelId,
      name: `Civitai Demo LoRA #${fallbackModelId}`,
      type: 'LORA',
      kind: 'loras',
      creator: 'CivitaiCreator',
      tags: ['civitai', 'lora', 'illustrious'],
      stats: { downloadCount: 15280, rating: 4.88, thumbsUpCount: 1940 },
      nsfw: false,
      versions: [
        {
          version_id: fallbackVerId,
          name: 'v1.0 · Illustrious',
          base_model: 'Illustrious',
          family: 'Illustrious',
          trained_words: [`civitai_style_${fallbackModelId}`, 'detailed anime shading'],
          filename: `civitai_${fallbackModelId}_${fallbackVerId}.safetensors`,
          size_bytes: 214_958_080,
          sha256: 'F0123456789ABCDEF0123456789ABCDEF0123456789ABCDEF0123456789ABCDE',
          download_url: `https://civitai.com/api/download/models/${fallbackVerId}`,
          preview_url: makeDemoArtworkSvg({
            title: `Civitai #${fallbackModelId}`,
            subtitle: `Version #${fallbackVerId} · Demo Resolved`,
            badge: 'RESOLVED',
            width: 640,
            height: 440,
            palette: 'twilight',
            style: 'poster',
          }),
          recommended_weight: 0.8,
        },
      ],
    };
    selectedVersionId = fallbackVerId;
  }

  if (!matched) {
    throw new Error('请输入有效的 Civitai 模型链接、数字 ID 或 urn:air:... 标识');
  }

  const decorated = decorateWithDriveState(matched, demoModels);
  decorated.selected_version_id = selectedVersionId || decorated.versions[0]?.version_id || null;
  return decorated;
}

export async function civitaiDemoApi(rawPath, options = {}, demoState = null) {
  const url = new URL(rawPath, 'https://demo.local');
  const path = url.pathname;
  const search = url.searchParams;
  const method = (options.method || 'GET').toUpperCase();
  const body = parseDemoBody(options);
  const demoModels = demoState?.models || [];

  if ((path === '/api/integrations/tokens' || path === '/api/civitai/config') && method === 'GET') {
    return clone(tokenState);
  }

  if ((path === '/api/integrations/tokens' || path === '/api/civitai/config') && method === 'POST') {
    if (body.clear_civitai) {
      tokenState.civitai_configured = false;
      tokenState.civitai_token_preview = '';
    } else if (typeof body.civitai_token === 'string' && body.civitai_token.trim()) {
      tokenState.civitai_configured = true;
      tokenState.civitai_token_preview = maskTokenPreview(body.civitai_token);
    }
    if (body.clear_hf) {
      tokenState.hf_configured = false;
      tokenState.hf_token_preview = '';
    } else if (typeof body.hf_token === 'string' && body.hf_token.trim()) {
      tokenState.hf_configured = true;
      tokenState.hf_token_preview = maskTokenPreview(body.hf_token);
    }
    if (typeof body.use_hf_mirror === 'boolean') {
      tokenState.use_hf_mirror = body.use_hf_mirror;
      tokenState.hf_endpoint = body.use_hf_mirror ? 'https://hf-mirror.com' : 'https://huggingface.co';
      tokenState.hf_endpoint_mode = body.use_hf_mirror ? 'mirror' : 'official';
    }
    tokenState.updated_at = Math.floor(Date.now() / 1000);
    return clone(tokenState);
  }

  if (path === '/api/civitai/search' && method === 'GET') {
    const q = (search.get('q') || '').trim().toLowerCase();
    const rawTypes = (search.get('types') || 'LORA').trim().toLowerCase();
    const typeAliasMap = { embedding: 'textualinversion', embeddings: 'textualinversion', upscale: 'upscaler', upscale_models: 'upscaler' };
    const typeSet = rawTypes === 'all' || rawTypes === '*'
      ? null
      : new Set(rawTypes.split(',').map(s => typeAliasMap[s.trim()] || s.trim()).filter(Boolean));
    const baseModel = (search.get('base_model') || '').trim().toLowerCase();
    const sort = search.get('sort') || 'Highest Rated';
    const nsfw = search.get('nsfw') === 'true';
    const limit = Math.max(1, Math.min(50, Number(search.get('limit')) || 12));
    const page = Math.max(1, Number(search.get('page')) || 1);

    let items = makeDemoCatalog().map(item => decorateWithDriveState(item, demoModels));
    items = items.filter(item => {
      if (!nsfw && item.nsfw) return false;
      if (typeSet && !typeSet.has(item.type.toLowerCase())) return false;
      if (baseModel && !item.versions.some(v => String(v.base_model || '').toLowerCase() === baseModel)) return false;
      if (q) {
        const hay = JSON.stringify(item).toLowerCase();
        if (!hay.includes(q)) return false;
      }
      return true;
    });

    if (sort === 'Most Downloaded') {
      items.sort((a, b) => (b.stats?.downloadCount || 0) - (a.stats?.downloadCount || 0));
    } else if (sort === 'Newest') {
      items.sort((a, b) => (b.model_id || 0) - (a.model_id || 0));
    } else {
      items.sort((a, b) => (b.stats?.rating || 0) - (a.stats?.rating || 0));
    }

    const totalItems = items.length;
    const totalPages = Math.max(1, Math.ceil(totalItems / limit));
    const offset = (page - 1) * limit;
    return {
      items: items.slice(offset, offset + limit),
      metadata: {
        totalItems,
        currentPage: page,
        pageSize: limit,
        totalPages,
      },
    };
  }

  if (path === '/api/civitai/resolve' && method === 'POST') {
    const model = resolveCatalogModel(body.input, body.version_id, demoModels);
    return { ok: true, model };
  }

  if (path === '/api/civitai/pull' && method === 'POST') {
    const resolvedModel = resolveCatalogModel(body.input || body.version_id, body.version_id, demoModels);
    const ver =
      resolvedModel.versions.find(v => String(v.version_id) === String(body.version_id || resolvedModel.selected_version_id)) ||
      resolvedModel.versions[0];
    const filename = String(body.filename || ver?.filename || `civitai_${resolvedModel.model_id}.safetensors`).trim();
    const kind = body.kind || defaultDriveKindForCivitaiType(resolvedModel.type, 'loras');
    const family = String(body.family || ver?.family || ver?.base_model || 'Illustrious').trim();
    const triggerWords = Array.isArray(body.trigger_words)
      ? body.trigger_words.map(s => String(s).trim()).filter(Boolean)
      : typeof body.trigger_words === 'string'
        ? body.trigger_words.split(/[,，]/).map(s => s.trim()).filter(Boolean)
        : [...(ver?.trained_words || [])];
    const recWeight = body.recommended_weight != null && body.recommended_weight !== ''
      ? Number(body.recommended_weight)
      : (ver?.recommended_weight ?? 0.8);

    const jobId = `dl_civitai_${++pullSeq}`;
    const sizeBytes = ver?.size_bytes || 240_000_000;
    const job = {
      id: jobId,
      civitai_version_id: ver?.version_id,
      drive_file_id: 'demo-drive-' + jobId,
      updated_at: Date.now() / 1000,
      name: resolvedModel.name,
      filename,
      kind,
      mode: body.mode === 'colab' ? 'colab' : 'server',
      status: 'completed',
      downloaded_bytes: sizeBytes,
      total_bytes: sizeBytes,
      progress: 100.0,
      speed_bps: 0,
      eta_seconds: 0,
      skipped: false,
      created_at: Math.floor(Date.now() / 1000),
    };

    if (demoState) {
      demoState.modelDownloads = [job, ...(demoState.modelDownloads || [])];
      const normalizedKind = kind === 'loras' ? 'lora' : kind === 'checkpoints' ? 'checkpoint' : kind;
      const existingIdx = demoState.models.findIndex(
        m =>
          (m.civitai_version_id != null && String(m.civitai_version_id) === String(ver?.version_id)) ||
          (m.filename && m.filename.toLowerCase() === filename.toLowerCase()),
      );
      const modelRecord = {
        drive_file_id: job.drive_file_id,
        id: existingIdx >= 0 ? demoState.models[existingIdx].id : `civitai-${resolvedModel.model_id}-${ver?.version_id || pullSeq}`,
        name: resolvedModel.name,
        filename,
        kind: normalizedKind,
        family,
        size: sizeBytes,
        status: body.also_cache_gpu !== false ? 'ready' : 'drive',
        installed_in_comfy: body.also_cache_gpu !== false,
        favorite: existingIdx >= 0 ? Boolean(demoState.models[existingIdx].favorite) : false,
        recommended_weight: recWeight,
        trigger_words: triggerWords,
        tags: [...new Set(['Civitai', family, ...(resolvedModel.tags || []).slice(0, 3)])],
        civitai_model_id: resolvedModel.model_id,
        civitai_version_id: ver?.version_id || null,
        civitai_url: `https://civitai.com/models/${resolvedModel.model_id}${ver?.version_id ? `?modelVersionId=${ver.version_id}` : ''}`,
        preview_url: ver?.preview_url || '',
        cover: ver?.preview_url || '',
        notes: `来自 Civitai · 作者 @${resolvedModel.creator || 'unknown'}`,
      };
      if (existingIdx >= 0) {
        demoState.models[existingIdx] = { ...demoState.models[existingIdx], ...modelRecord };
      } else {
        demoState.models.unshift(modelRecord);
      }
    }

    return {
      ok: true,
      resolved: {
        ...resolvedModel,
        selected_version_id: ver?.version_id || null,
        filename,
        family,
        trigger_words: triggerWords,
        recommended_weight: recWeight,
      },
      job,
    };
  }

  if (path === '/api/loras' && method === 'GET') {
    const q = (search.get('q') || '').trim().toLowerCase();
    const family = (search.get('family') || '').trim().toLowerCase();
    const status = (search.get('status') || '').trim().toLowerCase();
    const rows = demoModels
      .filter(m => ['lora', 'loras'].includes(String(m.kind || '').toLowerCase()))
      .filter(m => (!family || String(m.family || '').toLowerCase().includes(family)))
      .filter(m => (!status || String(m.status || '').toLowerCase() === status))
      .filter(m => (!q || JSON.stringify(m).toLowerCase().includes(q)))
      .map(m => ({
        ...clone(m),
        trigger_words: Array.isArray(m.trigger_words) ? m.trigger_words : [],
        recommended_weight: m.recommended_weight ?? 0.8,
        family: m.family || '',
        civitai_model_id: m.civitai_model_id ?? null,
        civitai_version_id: m.civitai_version_id ?? null,
        preview_url: m.preview_url || m.cover || '',
      }));
    return rows;
  }

  const forbiddenPathKeys = ['file_path', 'filepath', 'local_path', 'source_path', 'host_path', 'path'];
  const checkNoHostPaths = obj => {
    if (obj && typeof obj === 'object' && forbiddenPathKeys.some(k => k in obj)) {
      throw new Error('禁止传入宿主机文件路径参数，仅支持受控的 gallery_id 或 manga_book_id');
    }
  };

  if (path === '/api/civitai/upload' && method === 'POST') {
    checkNoHostPaths(body);
    if (!tokenState.civitai_configured) {
      throw new Error('尚未配置 Civitai API Key，请先在「设置」中配置有效的 Civitai API Key');
    }
    const ids = Array.isArray(body.gallery_ids) ? body.gallery_ids : body.gallery_id ? [body.gallery_id] : [];
    if (!ids.length) throw new Error('请提供至少 1 个受控图库作品 ID（gallery_ids）');
    const galleryList = demoState?.gallery || [];
    const images = ids.map((gid, idx) => {
      const item = galleryList.find(g => g.id === gid) || { id: gid, width: 896, height: 1280, media_type: 'image', params: {} };
      if (item.media_type === 'video') throw new Error(`作品 ${gid} 是视频文件，仅支持上传图片`);
      return {
        gallery_id: gid,
        uuid: `00000000-0000-4000-8000-${String(900000000000 + idx + 1)}`,
        width: item.width || 896,
        height: item.height || 1280,
        url: '',
        metadata_embedded: body.embed_metadata !== false,
        metadata: {
          prompt: item.params?.prompt || '',
          negativePrompt: item.params?.negative_prompt || '',
          steps: item.params?.steps || 28,
          cfgScale: item.params?.cfg || 5.0,
          seed: item.params?.seed || 42,
          resources: [],
        },
      };
    });
    return { ok: true, images };
  }

  if (path === '/api/civitai/posts' && method === 'POST') {
    checkNoHostPaths(body);
    if (!tokenState.civitai_configured) {
      throw new Error('尚未配置 Civitai API Key，请先在「设置」中配置有效的 Civitai API Key');
    }
    const up = await civitaiDemoApi('/api/civitai/upload', { method: 'POST', body: JSON.stringify({ gallery_ids: body.gallery_ids, gallery_id: body.gallery_id, embed_metadata: body.embed_metadata }) }, demoState);
    const pid = ++postSeq;
    const isPub = Boolean(body.publish);
    const tags = Array.isArray(body.tags) ? [...body.tags] : [];
    if (body.nsfw && !tags.some(t => String(t).toLowerCase() === 'nsfw')) tags.push('nsfw');
    const post = {
      ok: true,
      post_id: pid,
      url: `https://civitai.com/posts/${pid}`,
      status: isPub ? 'published' : 'draft',
      published: isPub,
      published_at: isPub ? new Date().toISOString() : null,
      title: String(body.title || '').trim(),
      detail: String(body.detail ?? body.description ?? '').trim(),
      tags,
      nsfw: Boolean(body.nsfw),
      model_version_id: body.model_version_id || null,
      image_count: up.images.length,
      author: 'demo_creator',
      processing_image_ids: [],
      images: up.images,
    };
    demoPosts.set(String(pid), post);
    return clone(post);
  }

  const pubMatch = path.match(/^\/api\/civitai\/posts\/(\d+)\/publish$/);
  if (pubMatch && method === 'POST') {
    if (!tokenState.civitai_configured) {
      throw new Error('尚未配置 Civitai API Key，请先在「设置」中配置有效的 Civitai API Key');
    }
    const pid = pubMatch[1];
    const post = demoPosts.get(pid) || {
      ok: true,
      post_id: Number(pid),
      url: `https://civitai.com/posts/${pid}`,
      title: 'Demo Post',
      detail: '',
      tags: [],
      nsfw: false,
      model_version_id: null,
      image_count: 1,
      author: 'demo_creator',
      processing_image_ids: [],
    };
    post.status = 'published';
    post.published = true;
    post.published_at = new Date().toISOString();
    demoPosts.set(pid, post);
    return clone(post);
  }

  const getPostMatch = path.match(/^\/api\/civitai\/posts\/(\d+)$/);
  if (getPostMatch && method === 'GET') {
    if (!tokenState.civitai_configured) {
      throw new Error('尚未配置 Civitai API Key，请先在「设置」中配置有效的 Civitai API Key');
    }
    const pid = getPostMatch[1];
    const post = demoPosts.get(pid);
    if (!post) throw new Error(`找不到 Civitai 帖子 #${pid}`);
    return clone(post);
  }

  if (path === '/api/huggingface/search' && method === 'GET') {
    const q = (search.get('q') || '').trim().toLowerCase();
    const ep = tokenState.hf_endpoint || 'https://huggingface.co';
    const demoRepos = [
      { repo_id: 'Comfy-Org/MOSS-Image', author: 'Comfy-Org', pipeline_tag: 'text-to-image', library_name: 'safetensors', downloads: 92400, likes: 680, private: false, gated: false, tags: ['moss', 'text-to-image', 'safetensors'], last_modified: '2026-12-20T08:00:00Z', hf_url: `${ep}/Comfy-Org/MOSS-Image` },
      { repo_id: 'LyliaEngine/waiIllustriousSDXL_v170', author: 'LyliaEngine', pipeline_tag: 'text-to-image', library_name: 'diffusers', downloads: 215000, likes: 1420, private: false, gated: false, tags: ['sdxl', 'illustrious', 'anime'], last_modified: '2026-12-18T10:00:00Z', hf_url: `${ep}/LyliaEngine/waiIllustriousSDXL_v170` },
      { repo_id: 'HiggsQi/essay-humanizer', author: 'HiggsQi', pipeline_tag: 'text-generation', library_name: 'gguf', downloads: 48200, likes: 910, private: false, gated: false, tags: ['llm', 'gguf', 'qwen3.5'], last_modified: '2026-12-22T12:00:00Z', hf_url: `${ep}/HiggsQi/essay-humanizer` },
    ].filter(r => !q || JSON.stringify(r).toLowerCase().includes(q));
    return { endpoint: ep, use_hf_mirror: Boolean(tokenState.use_hf_mirror), items: demoRepos };
  }

  if (path === '/api/huggingface/resolve' && method === 'POST') {
    const raw = String(body.source || body.input || body.repo_id || 'Comfy-Org/MOSS-Image').trim();
    const ep = tokenState.hf_endpoint || 'https://huggingface.co';
    const rid = raw.replace(/^https?:\/\/[^/]+\//, '').split('/').slice(0, 2).join('/') || 'Comfy-Org/MOSS-Image';
    const file = {
      repo_path: 'vae/flux2-vae.safetensors',
      filename: 'flux2-vae.safetensors',
      size_bytes: 335_544_320,
      approx_gb: 0.3125,
      sha256: '11223344556677889900aabbccddeeff11223344556677889900aabbccddeeff',
      recommended_kind: 'vae',
      download_url: `${ep}/${rid}/resolve/main/vae/flux2-vae.safetensors`,
      already_in_drive: false,
      existing_model_id: null,
    };
    return {
      ok: true,
      repo: {
        repo_id: rid,
        repo_type: body.repo_type || 'model',
        revision: body.revision || 'main',
        author: rid.split('/')[0],
        private: false,
        gated: false,
        pipeline_tag: 'text-to-image',
        library_name: 'safetensors',
        tags: ['safetensors'],
        downloads: 92400,
        likes: 680,
        endpoint: ep,
        use_hf_mirror: Boolean(tokenState.use_hf_mirror),
        hf_url: `${ep}/${rid}`,
        total_files: 3,
        total_weight_files: 1,
        already_in_drive: false,
        selected_file: file,
        files: [file],
      },
    };
  }

  if (path === '/api/huggingface/pull' && method === 'POST') {
    const resolvedResp = await civitaiDemoApi('/api/huggingface/resolve', { method: 'POST', body: JSON.stringify(body) }, demoState);
    const repo = resolvedResp.repo;
    const chosen = repo.selected_file;
    const kind = body.kind || chosen.recommended_kind;
    const filename = body.filename || chosen.filename;
    const jobId = `dl_hf_${++pullSeq}`;
    const job = {
      id: jobId,
      drive_file_id: 'demo-drive-' + jobId,
      name: `${repo.repo_id} · ${filename}`,
      filename,
      kind,
      mode: 'server',
      status: 'completed',
      downloaded_bytes: chosen.size_bytes,
      total_bytes: chosen.size_bytes,
      progress: 100.0,
      speed_bps: 0,
      eta_seconds: 0,
      skipped: false,
      created_at: Math.floor(Date.now() / 1000),
      updated_at: Date.now() / 1000,
    };
    if (demoState) {
      demoState.modelDownloads = [job, ...(demoState.modelDownloads || [])];
    }
    return {
      ok: true,
      resolved: {
        repo_id: repo.repo_id,
        revision: repo.revision,
        repo_path: chosen.repo_path,
        filename,
        kind,
        size_bytes: chosen.size_bytes,
        approx_gb: chosen.approx_gb,
        sha256: chosen.sha256,
        endpoint: repo.endpoint,
      },
      job,
    };
  }

  if (path === '/api/huggingface/upload' && method === 'POST') {
    checkNoHostPaths(body);
    if (!tokenState.hf_configured) {
      throw new Error('尚未配置 HuggingFace Token，请先在「设置」中配置具备写权限的 HF Token');
    }
    const repoId = String(body.repo_id || 'demo-user/drawing-studio-archive').trim();
    const repoType = body.repo_type === 'model' ? 'model' : 'dataset';
    const rev = body.revision || 'main';
    const prefix = repoType === 'dataset' ? 'datasets/' : '';
    const sourceKind = body.manga_book_id ? 'manga_book' : 'gallery';
    const sourceId = String(body.manga_book_id || body.gallery_id || '');
    if (!sourceId) throw new Error('请提供 gallery_id 或 manga_book_id');
    const targetPath = String(body.path_in_repo || (sourceKind === 'manga_book' ? `${sourceId}.cbz` : `${sourceId}.png`)).replace(/^\/+/, '');
    const oid = 'demo_commit_9f8e7d6c5b4a3210';
    return {
      ok: true,
      repo_id: repoId,
      repo_type: repoType,
      revision: rev,
      repo_url: `https://huggingface.co/${prefix}${repoId}`,
      commit_oid: oid,
      commit_url: `https://huggingface.co/${prefix}${repoId}/commit/${oid}`,
      commit_message: body.commit_message || `Upload ${targetPath} via Drawing Studio`,
      source_kind: sourceKind,
      source_id: sourceId,
      files: [
        {
          path: targetPath,
          size_bytes: 1_048_576,
          sha256: 'abcdef0123456789abcdef0123456789abcdef0123456789abcdef0123456789',
          upload_mode: sourceKind === 'manga_book' ? 'lfs' : 'regular',
          url: `https://huggingface.co/${prefix}${repoId}/blob/${rev}/${targetPath}`,
        },
      ],
    };
  }

  throw new Error(`Demo Civitai 接口未匹配：${method} ${path}`);
}
