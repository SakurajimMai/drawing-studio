import { DEMO_CREATIVE_WORKFLOWS } from './studioRoutes.js';
import { registerGalleryAndTaskDemoRoutes } from './galleryTaskRoutes.js';

function ensureLlmDemoState(state, clone) {
  if (!state.llmConfig) {
    state.llmConfig = {
      preset_id: 'qwen4-35b-a3b-l4-ninfer',
      engine: 'ninfer',
      ninfer_profile: 'l4_sm89',
      repo_id: 'SPK1337/Qwen4-35B-A3B-Uncensored-Unsloth-NInfer-v3',
      revision: '',
      filename: 'Qwen4-35B-A3B-Heretic-V2-UD-IQ4_XS-MTP1207-Q5_K-DFlash2-Q8_0-Vision.ninfer',
      aux_filename: 'Qwen4-Engram-IQ4_NL.ninfer',
      mmproj_filename: '',
      model_alias: 'qwen4-35b-a3b-uncensored',
      gpu: 'L4',
      mode: 'temporary',
      idle_minutes: 60,
      ctx_size: 262144,
      kv_cache_type: 'int8',
      parallel: 2,
      gpu_layers: 999,
      enable_thinking: true,
      enable_vision: true,
      high_ram: false,
      use_drive_cache: true,
      hf_endpoint: '',
      frp_enabled: false,
      frp_server_addr: '',
      frp_server_port: 7000,
      frp_remote_port: 7029,
      has_frp_token: false,
      has_hf_token: false,
      account_id: '',
      gpu_strategy: 'single',
      fallback_gpus: ['L4', 'A100', 'H100', 'G4'],
      race_targets: [],
      min_vram_gb: 24,
      auto_retry: false,
      max_retries: 20,
      retry_interval: 30,
    };
  }
  if (!state.modelDownloads) state.modelDownloads = [];
  if (!state.llmRuntime) {
    state.llmRuntime = {
      state: 'off',
      gpu: 'L4',
      mode: 'temporary',
      engine: 'ninfer',
      model_alias: 'qwen4-35b-a3b-uncensored',
      colab_account: state.settings.active_colab_account || 'default',
      active_colab_account: state.settings.active_colab_account || 'default',
      uptime: 0,
      request_count: 0,
      active_requests: 0,
      quota: clone(state.runtime.quota),
      session_cu_used: null,
      rate_hourly: 0,
      total_cu_used: 0,
      shared_account: false,
      logs: [{ time: Math.floor(Date.now() / 1000), state: 'off', message: '[Demo] 大模型运行时待机中' }],
      config: clone(state.llmConfig),
      cu_breakdown: {
        image: { scope: 'image', label: '生图', active: state.runtime.state === 'ready', session_cu_used: null, rate_hourly: 0, total_cu_used: 0, history: [] },
        llm: { scope: 'llm', label: '大模型', active: false, session_cu_used: null, rate_hourly: 0, total_cu_used: 0, history: [] },
      },
    };
  }
}

const DEMO_LLM_PRESETS = [
  { id: 'qwen4-35b-a3b-l4-ninfer', group: 'qwen4-ninfer', engine: 'ninfer', ninfer_profile: 'l4_sm89', label: 'Qwen4-35B-A3B 无审核 · L4 256K 性价比版（NInfer Heretic V2 IQ4_XS · ~147 tok/s）', repo_id: 'SPK1337/Qwen4-35B-A3B-Uncensored-Unsloth-NInfer-v3', filename: 'Qwen4-35B-A3B-Heretic-V2-UD-IQ4_XS-MTP1207-Q5_K-DFlash2-Q8_0-Vision.ninfer', aux_filename: 'Qwen4-Engram-IQ4_NL.ninfer', model_alias: 'qwen4-35b-a3b-uncensored', size_gb: 21.96, aux_gb: 11.52, vram_estimate_gb: 19.3, recommended_gpu: 'L4', default_ctx_size: 262144, default_kv_cache_type: 'int8', default_parallel: 2, default_enable_vision: true, uncensored: true, notes: 'dsh 线上 L4 验证方案（2.73 CU/h）：~147 tok/s，2×256K 上下文' },
  { id: 'qwen4-35b-a3b-g4-ninfer', group: 'qwen4-ninfer', engine: 'ninfer', ninfer_profile: 'g4_sm120a', label: 'Qwen4-35B-A3B 无审核 · G4 96GB 满血 512K 版（NInfer AllowA4 · ~432 tok/s）', repo_id: 'Gabt123/Qwen4-35B-A3B-Heretic-NVFP4-NInfer-V3', revision: 'AllowA4', filename: 'qwen4_35b_a3b_heretic_allowA4.ninfer', model_alias: 'qwen4-35b-a3b-uncensored', size_gb: 33.7, vram_estimate_gb: 45.0, recommended_gpu: 'G4', default_ctx_size: 524288, default_kv_cache_type: 'nvfp4', default_parallel: 12, default_enable_vision: true, uncensored: true, notes: 'dsh 96GB G4 满血方案：sm_120a + AllowA4 NVFP4，单路 ~432 tok/s，12×512K' },
  { id: 'essay-humanizer-v2-4b-grpo-q8', group: 'essay-humanizer', engine: 'llama_cpp', label: 'Essay Humanizer v2.0 · 4B GRPO Q8_0（论文/工科摘要去 AI 味 · 52/52 人工 · T4 可跑）', repo_id: 'HiggsQi/essay-humanizer', filename: 'v2.0/qwen3.5-4b-base-gguf/Qwen3.5-4B-Base.Q8_0.gguf', model_alias: 'essay-humanizer-v2-4b', size_gb: 4.61, mmproj_gb: 0.0, recommended_gpu: 'T4', default_ctx_size: 16384, default_kv_cache_type: 'q8_0', default_parallel: 4, default_enable_thinking: false, default_enable_vision: false, uncensored: false, notes: 'HiggsQi 开源 v2.0 满贯版，仅 4.61 GB，免费 T4 16GB / L4 秒起' },
  { id: 'essay-humanizer-v2-9b-grpo-q4', group: 'essay-humanizer', engine: 'llama_cpp', label: 'Essay Humanizer v2.0 · 9B GRPO Q4_K_M（深度论文去 AI 味 · T4/L4 可跑）', repo_id: 'HiggsQi/essay-humanizer', filename: 'v2.0/qwen3.5-9b-base-gguf/Qwen3.5-9B-Base.Q4_K_M.gguf', model_alias: 'essay-humanizer-v2-9b', size_gb: 5.83, mmproj_gb: 0.0, recommended_gpu: 'T4', default_ctx_size: 16384, default_kv_cache_type: 'q8_0', default_parallel: 4, default_enable_thinking: false, default_enable_vision: false, uncensored: false, notes: 'HiggsQi 开源 v2.0 9B GRPO 版本，5.83 GB' },
  { id: 'huihui-qwen3.8-27b-ud-q4-k-xl', group: 'qwen3.8-gguf', engine: 'llama_cpp', label: 'Qwen3.8-27B 无审核 · Huihui UD-Q4_K_XL（推荐 L4）', repo_id: 'huihui-ai/Huihui-Qwen3.8-27B-abliterated-GGUF', filename: 'Huihui-Qwen3.8-27B-abliterated-UD-Q4_K_XL.gguf', mmproj_filename: 'mmproj-model-bf16.gguf', model_alias: 'qwen3.8-27b-uncensored', size_gb: 16.2, mmproj_gb: 0.87, recommended_gpu: 'L4', default_ctx_size: 32768, uncensored: true, notes: 'Demo 预设：16.2 GB 适配 24 GB L4' },
];

function simulateDemoRaceOutcome(rawTargets, retryMax, defaultHighRam = false) {
  if (!Array.isArray(rawTargets) || !rawTargets.length) {
    throw new Error('race_targets 须为非空竞速账号目标列表');
  }
  const seen = new Set();
  const normalized = rawTargets.map(item => {
    const aid = String(item?.account_id || item?.colab_account || '').trim();
    if (!aid) throw new Error('race_targets 每项必须显式指定 account_id');
    if (seen.has(aid)) {
      throw new Error('同一 Colab 账号不能并发开启多路竞速（易触发 429 限流），请在该账号条目内配置多个候选 GPU');
    }
    seen.add(aid);
    const gpus = (Array.isArray(item?.gpus) && item.gpus.length ? item.gpus : [item?.gpu || 'G4'])
      .map(g => String(g || '').trim().toUpperCase())
      .filter(Boolean);
    if (!gpus.length || gpus.includes('CPU')) {
      throw new Error('多账号抢 GPU 竞速目标无效（禁止包含 CPU）');
    }
    return {
      account_id: aid,
      gpu: gpus[0],
      gpus,
      high_ram: item?.high_ram !== undefined ? Boolean(item.high_ram) : Boolean(defaultHighRam),
    };
  });
  const winIdx = normalized.length > 1 ? 1 : 0;
  const winner = normalized[winIdx];
  const raceStatus = normalized.map((t, idx) =>
    idx === winIdx
      ? {
          account_id: t.account_id,
          gpus: t.gpus,
          high_ram: t.high_ram,
          current_target_gpu: t.gpu,
          state: 'won',
          attempt: 0,
          retry_max: retryMax,
          next_retry_at: null,
          message: `[${t.account_id}] 成功抢到 ${t.gpu}，已接管启动`,
        }
      : {
          account_id: t.account_id,
          gpus: t.gpus,
          high_ram: t.high_ram,
          current_target_gpu: t.gpu,
          state: 'cancelled',
          attempt: 0,
          retry_max: retryMax,
          next_retry_at: null,
          message: `[${t.account_id}] 账号 ${winner.account_id} 已抢到 ${winner.gpu}，自动终止本路抢卡`,
        },
  );
  return { normalized, winner, raceStatus };
}

export function registerCoreDemoRoutes(router) {
  router.register('ANY', '/api/auth/login', () => ({ ok: true }));
  router.register('POST', '/api/auth/logout', () => ({ ok: true }));
  router.register('ANY', '/api/auth/status', () => ({ authenticated: true }));

  router.register('GET', '/api/runtime', ({ state, clone }) => {
    if (state.runtime.state === 'ready') state.runtime.uptime = (state.runtime.uptime || 0) + 1;
    return clone(state.runtime);
  });
  router.register('GET', '/api/runtime/accounts', ({ state, clone }) => {
    ensureLlmDemoState(state, clone);
    const activeId = state.settings.active_colab_account || 'default';
    const rawList = Array.isArray(state.settings.colab_accounts) ? state.settings.colab_accounts : [];
    const accounts = rawList.map(acc => ({
      id: acc.id,
      label: acc.label || acc.id,
      configured: Boolean(acc.configured),
      active: acc.id === activeId,
    }));
    return {
      active_colab_account: activeId,
      configured_count: accounts.filter(a => a.configured).length,
      accounts,
      runtimes: {
        image: {
          state: state.runtime.state || 'off',
          account_id: state.runtime.colab_account || activeId,
          gpu: state.runtime.actual_gpu || state.runtime.gpu,
          gpu_strategy: state.runtime.gpu_strategy || 'single',
          winning_account: state.runtime.winning_account || null,
          winning_gpu: state.runtime.winning_gpu || null,
          racing_accounts: [],
        },
        llm: {
          state: state.llmRuntime.state || 'off',
          account_id: state.llmRuntime.colab_account || activeId,
          gpu: state.llmRuntime.actual_gpu || state.llmRuntime.gpu,
          gpu_strategy: state.llmRuntime.gpu_strategy || 'single',
          winning_account: state.llmRuntime.winning_account || null,
          winning_gpu: state.llmRuntime.winning_gpu || null,
          racing_accounts: [],
        },
      },
    };
  });
  router.register('ANY', '/api/runtime/gpus', ({ state, clone }) => clone(state.gpus));
  router.register('ANY', '/api/runtime/logs', ({ state, clone }) => clone(state.runtime.logs));
  router.register('POST', '/api/runtime/:action', ({ state, params, body, clone }) => {
    const { action } = params;
    const nowSec = Math.floor(Date.now() / 1000);
    if (action === 'stop') {
      state.runtime = {
        ...state.runtime,
        state: 'off',
        memory_used: 0,
        queue_count: 0,
        race_status: null,
        winning_account: null,
        winning_gpu: null,
        logs: [...state.runtime.logs, { time: nowSec, message: '[Demo] Runtime stopped cleanly' }],
      };
    } else if (['start', 'restart', 'reset', 'recover'].includes(action)) {
      if (action === 'reset') {
        state.runtime = {
          ...state.runtime,
          state: 'off',
          memory_used: 0,
          queue_count: 0,
          race_status: null,
          winning_account: null,
          winning_gpu: null,
          logs: [...state.runtime.logs, { time: nowSec, message: '[Demo] Runtime reset cleanly' }],
        };
        return clone(state.runtime);
      }
      const strategy = body.gpu_strategy || 'single';
      const retryMax = body.auto_retry ? Number(body.max_retries || 20) : 0;
      const defaultHr = body.high_ram !== undefined ? Boolean(body.high_ram) : Boolean(state.settings.high_ram);
      let nextGpu = body.gpu || state.runtime.gpu || 'G4';
      let nextAccount = body.account_id || state.settings.active_colab_account || 'default';
      let nextHighRam = defaultHr;
      let candidateGpus = Array.isArray(body.fallback_gpus) && body.fallback_gpus.length ? body.fallback_gpus : [nextGpu];
      let raceTargets = null;
      let raceStatus = null;
      let winningAccount = null;
      let winningGpu = null;
      let logLine = '';

      if (strategy === 'race') {
        const sim = simulateDemoRaceOutcome(body.race_targets, retryMax, defaultHr);
        raceTargets = sim.normalized;
        raceStatus = sim.raceStatus;
        nextAccount = sim.winner.account_id;
        nextGpu = sim.winner.gpu;
        nextHighRam = sim.winner.high_ram;
        winningAccount = sim.winner.account_id;
        winningGpu = sim.winner.gpu;
        candidateGpus = Array.from(new Set(sim.normalized.flatMap(t => t.gpus)));
        logLine = `[Demo] 多账号并发抢卡命中：${winningAccount} 率先抢到 ${winningGpu}，其余分支已自动终止`;
      } else {
        state.settings = { ...state.settings, active_colab_account: nextAccount, high_ram: nextHighRam };
      }
      const gpuMeta = state.gpus.gpus.find(g => g.id === nextGpu);
      const memGb = nextGpu === 'A100' && nextHighRam ? 80 : (gpuMeta?.memory || 96);
      state.runtime = {
        ...state.runtime,
        state: 'ready',
        gpu: nextGpu,
        actual_gpu: gpuMeta?.name || `NVIDIA ${nextGpu}`,
        mode: body.mode || state.runtime.mode || 'temporary',
        high_ram: nextHighRam,
        colab_account: nextAccount,
        active_colab_account: state.settings.active_colab_account || nextAccount,
        gpu_strategy: strategy,
        candidate_gpus: candidateGpus,
        race_targets: raceTargets,
        race_status: raceStatus,
        winning_account: winningAccount,
        winning_gpu: winningGpu,
        min_vram_gb: Number(body.min_vram_gb) || 0,
        retry_attempt: 0,
        retry_max: retryMax,
        retry_interval: Number(body.retry_interval || 30),
        next_retry_at: null,
        current_target_gpu: nextGpu,
        memory_used: Math.round(memGb * 0.28 * 1073741824),
        memory_total: memGb * 1073741824,
        uptime: action === 'start' ? 12 : state.runtime.uptime || 120,
        error: '',
        logs: [
          ...state.runtime.logs,
          {
            time: nowSec,
            message: logLine || `[Demo] Runtime ${action} (${strategy}) -> ${gpuMeta?.name || nextGpu} ready`,
          },
        ],
      };
    }
    return clone(state.runtime);
  });

  router.register('ANY', '/api/llm/presets', ({ state, clone }) => {
    ensureLlmDemoState(state, clone);
    return { presets: clone(DEMO_LLM_PRESETS), default_config: clone(state.llmConfig) };
  });
  router.register('ANY', '/api/llm/deploy-script', ({ state, search, clone }) => {
    ensureLlmDemoState(state, clone);
    const pid = search.get('preset_id') || state.llmConfig.preset_id || 'qwen4-35b-a3b-l4-ninfer';
    return {
      cli_command: `python3 ops/deploy_llm.py --base-url "https://demo.drawing-studio.local" --preset ${pid} --gpu ${state.llmConfig.gpu || 'L4'} --mode persistent --auto-retry --smoke-test`,
      colab_script: `# Demo 预设 ${pid}\nfrom colab.llm_bootstrap import bootstrap_llm\nbootstrap_llm({"preset_id": "${pid}"})\n`,
      config: clone(state.llmConfig),
    };
  });
  router.register('GET', '/api/llm/runtime', ({ state, clone }) => {
    ensureLlmDemoState(state, clone);
    state.llmRuntime.config = clone(state.llmConfig);
    state.llmRuntime.quota = clone(state.runtime.quota);
    return clone(state.llmRuntime);
  });
  router.register('ANY', '/api/llm/runtime/gpus', ({ state, clone }) => clone(state.gpus));
  router.register('ANY', '/api/llm/runtime/logs', ({ state, clone }) => {
    ensureLlmDemoState(state, clone);
    return { logs: clone(state.llmRuntime.logs), server_log: '[Demo] llama-server ready on 127.0.0.1:8080' };
  });
  router.register('PATCH', '/api/llm/config', ({ state, body, clone }) => {
    ensureLlmDemoState(state, clone);
    state.llmConfig = { ...state.llmConfig, ...body };
    delete state.llmConfig.hf_token;
    state.llmRuntime.config = clone(state.llmConfig);
    state.llmRuntime.model_alias = state.llmConfig.model_alias;
    return { ok: true, config: clone(state.llmConfig) };
  });
  router.register('POST', '/api/llm/runtime/:action', ({ state, params, body, clone }) => {
    ensureLlmDemoState(state, clone);
    const { action } = params;
    const nowSec = Math.floor(Date.now() / 1000);
    if (action === 'stop' || action === 'reset') {
      state.llmRuntime = {
        ...state.llmRuntime,
        state: 'off',
        memory_used: 0,
        rate_hourly: 0,
        race_status: null,
        winning_account: null,
        winning_gpu: null,
        logs: [...state.llmRuntime.logs, { time: nowSec, state: 'off', message: `[Demo] LLM ${action}` }],
      };
    } else {
      state.llmConfig = { ...state.llmConfig, ...body };
      delete state.llmConfig.hf_token;
      const strategy = state.llmConfig.gpu_strategy || 'single';
      const retryMax = state.llmConfig.auto_retry ? Number(state.llmConfig.max_retries || 20) : 0;
      let chosenGpu = state.llmConfig.gpu || 'L4';
      let chosenAccount = state.llmConfig.account_id || state.settings.active_colab_account || 'default';
      let raceTargets = null;
      let raceStatus = null;
      let winningAccount = null;
      let winningGpu = null;
      let raceMsg = '';
      if (strategy === 'race') {
        const sim = simulateDemoRaceOutcome(
          body.race_targets || state.llmConfig.race_targets,
          retryMax,
          Boolean(state.llmConfig.high_ram),
        );
        raceTargets = sim.normalized;
        raceStatus = sim.raceStatus;
        chosenGpu = sim.winner.gpu;
        chosenAccount = sim.winner.account_id;
        winningAccount = sim.winner.account_id;
        winningGpu = sim.winner.gpu;
        state.llmConfig.race_targets = raceTargets;
        raceMsg = `[Demo] 大模型多账号并发抢卡命中：${winningAccount} 抢到 ${winningGpu}，其余分支已自动取消`;
      }
      const gpuMeta = state.gpus.gpus.find(g => g.id === chosenGpu);
      const memGb = gpuMeta?.memory || 24;
      state.llmRuntime = {
        ...state.llmRuntime,
        state: 'ready',
        gpu: chosenGpu,
        actual_gpu: `NVIDIA ${chosenGpu}`,
        colab_account: chosenAccount,
        gpu_strategy: strategy,
        race_targets: raceTargets,
        race_status: raceStatus,
        winning_account: winningAccount,
        winning_gpu: winningGpu,
        model_alias: state.llmConfig.model_alias || 'qwen3.8-27b-uncensored',
        memory_used: Math.round(Math.min(memGb * 0.82, 19.8) * 1073741824),
        memory_total: memGb * 1073741824,
        uptime: 18,
        rate_hourly: 4.82,
        session_cu_used: 0.02,
        config: clone(state.llmConfig),
        logs: [...state.llmRuntime.logs, { time: nowSec, state: 'ready', message: raceMsg || `[Demo] LLM ${action} ready` }],
      };
    }
    return clone(state.llmRuntime);
  });
  router.register('ANY', '/api/cu/summary', ({ state, clone }) => {
    ensureLlmDemoState(state, clone);
    return { scopes: clone(state.llmRuntime.cu_breakdown), learned_gpu_rates: { L4: 4.82, G4: 12.0 }, combined_total_cu_used: 0 };
  });
  router.register('POST', '/api/cu/reset-totals', ({ state, clone }) => {
    ensureLlmDemoState(state, clone);
    return { scopes: clone(state.llmRuntime.cu_breakdown), combined_total_cu_used: 0 };
  });

  router.register('GET', '/api/settings', ({ state, clone }) => clone(state.settings));
  router.register('PATCH', '/api/settings', ({ state, body, clone }) => {
    const next = { ...body };
    delete next.password;
    state.settings = { ...state.settings, ...next };
    return clone(state.settings);
  });
  router.register('GET', '/api/keys', ({ state, clone }) => clone(state.keys));
  router.register('POST', '/api/keys', ({ state, body }) => {
    const id = `key-demo-${++state.seq}`;
    const token = `ds-demo_${Math.random().toString(36).slice(2, 14)}`;
    const row = { id, name: body.name || '未命名密钥', prefix: token.slice(0, 10), revoked: false };
    state.keys.unshift(row);
    return { ...row, key: token };
  });
  router.register('DELETE', '/api/keys/:id', ({ state, params }) => {
    state.keys = state.keys.filter(k => k.id !== params.id);
    return { ok: true };
  });
  router.register('ANY', '/api/requests', ({ state, clone }) => clone(state.requests));

  router.register('ANY', '/api/models', ({ state, clone }) => clone(state.models));
  router.register('ANY', '/api/models/catalog', ({ state, clone }) => {
    ensureLlmDemoState(state, clone);
    const installedSet = new Set(state.models.map(m => m.filename || m.name));
    const demoCat = [
      { id: 'moss-image-sft-int8', name: 'MOSS Image SFT (INT8)', filename: 'moss_image_sft_int8_convrot.safetensors', kind: 'diffusion_models', category: 'image', approx_gb: 5.04, notes: 'MOSS 主力底模' },
      { id: 'qwen3.5-9b-int8-convrot', name: 'Qwen3.5-9B Encoder (INT8)', filename: 'qwen3.5_9b_int8_convrot.safetensors', kind: 'text_encoders', category: 'image', approx_gb: 9.08, notes: 'MOSS 文本编码器' },
      { id: 'flux2-vae', name: 'FLUX.2 VAE', filename: 'flux2-vae.safetensors', kind: 'vae', category: 'image', approx_gb: 0.31, notes: 'MOSS VAE' },
      { id: 'minimax-h3-fl2va-int8', name: 'MiniMax H3 FL2VA INT8', filename: 'minimax_h3_fl2va_pruned_int8_convrot.safetensors', kind: 'diffusion_models', category: 'video', approx_gb: 20.0, notes: 'H3 视频底模' },
      { id: 'rife49', name: 'RIFE 4.9 补帧权重', filename: 'rife49.pth', kind: 'vfi_models', category: 'video', approx_gb: 0.04, notes: '24fps 补帧' },
      { id: 'qwen4-heretic-v2-iq4xs-ninfer', name: 'Qwen4-35B-A3B Heretic V2 IQ4_XS', filename: 'Qwen4-35B-A3B-Heretic-V2-UD-IQ4_XS-MTP1207-Q5_K-DFlash2-Q8_0-Vision.ninfer', kind: 'llm', category: 'llm', approx_gb: 21.96, notes: 'L4 256K NInfer 主模型' },
      { id: 'qwen4-engram-iq4nl-ninfer', name: 'Qwen4 Engram IQ4_NL', filename: 'Qwen4-Engram-IQ4_NL.ninfer', kind: 'llm', category: 'llm', approx_gb: 11.52, notes: 'L4 RAM 词表' },
      { id: 'essay-humanizer-v2-4b-q8', name: 'Essay Humanizer v2.0 4B Q8_0', filename: 'Qwen3.5-4B-Base.Q8_0.gguf', kind: 'llm', category: 'llm', approx_gb: 4.61, notes: '52/52 去 AI 味满贯版' },
      { id: 'essay-humanizer-v2-9b-q4', name: 'Essay Humanizer v2.0 9B Q4_K_M', filename: 'Qwen3.5-9B-Base.Q4_K_M.gguf', kind: 'llm', category: 'llm', approx_gb: 5.83, notes: '9B 去 AI 味版本' },
    ].map(m => ({ ...m, installed: installedSet.has(m.filename) }));
    const packs = [
      { id: 'moss-sft', name: 'MOSS SFT 入门套装', category: 'image', description: 'MOSS SFT INT8 + Qwen3.5-9B + FLUX.2 VAE', model_ids: ['moss-image-sft-int8', 'qwen3.5-9b-int8-convrot', 'flux2-vae'], total_gb: 14.43, missing_count: 0 },
      { id: 'qwen4-l4-ninfer', name: 'Qwen4-35B-A3B L4 256K NInfer', category: 'llm', description: 'Heretic V2 IQ4_XS + Engram IQ4_NL (~147 tok/s)', model_ids: ['qwen4-heretic-v2-iq4xs-ninfer', 'qwen4-engram-iq4nl-ninfer'], total_gb: 33.48, missing_count: 2 },
      { id: 'essay-humanizer-v2', name: 'Essay Humanizer v2.0 论文去 AI 味', category: 'llm', description: '4B Q8_0 (52/52 人工) + 9B Q4_K_M', model_ids: ['essay-humanizer-v2-4b-q8', 'essay-humanizer-v2-9b-q4'], total_gb: 10.44, missing_count: 2 },
    ];
    return {
      models: demoCat,
      packs,
      active_colab_ready: { draw_ready: state.runtime.state === 'ready', llm_ready: state.llmRuntime.state === 'ready' },
    };
  });
  router.register('ANY', '/api/models/workflow-missing/:workflowId', () => ({
    already_installed: [{ filename: 'moss_image_sft_int8_convrot.safetensors', kind: 'diffusion_models' }],
    downloadable: [],
    manual: [],
  }));
  router.register('GET', '/api/models/downloads', ({ state, clone }) => ({ jobs: clone(state.modelDownloads || []) }));
  router.register('POST', '/api/models/downloads', ({ state, body, clone }) => {
    const id = `dl_demo_${++state.seq}`;
    const filename = body.filename || body.pack_id || (body.catalog_ids || [])[0] || 'demo_model.safetensors';
    const job = { id, name: filename, filename, kind: body.kind || 'llm', mode: body.mode === 'colab' ? 'colab' : 'server', status: 'completed', downloaded_bytes: 104857600, total_bytes: 104857600, progress: 100.0, speed_bps: 0, eta_seconds: 0, skipped: false, created_at: Math.floor(Date.now() / 1000) };
    state.modelDownloads = [job, ...(state.modelDownloads || [])];
    return { jobs: [clone(job)], skipped: [], manual: [] };
  });
  router.register('DELETE', '/api/models/downloads/:id', ({ state, params }) => {
    state.modelDownloads = (state.modelDownloads || []).filter(j => (params.id === 'completed' ? ['queued', 'downloading'].includes(j.status) : j.id !== params.id));
    return { ok: true };
  });
  router.register('GET', '/api/models/downloads/:id', ({ state, params, clone }) => {
    const job = (state.modelDownloads || []).find(j => j.id === params.id);
    if (!job) throw new Error(`找不到下载任务 ${params.id}`);
    return clone(job);
  });
  router.register('POST', '/api/models/downloads/:id/:action', ({ state, params, clone }) => {
    const job = (state.modelDownloads || []).find(j => j.id === params.id);
    if (!job) throw new Error(`找不到下载任务 ${params.id}`);
    if (params.action === 'cancel') job.status = 'cancelled';
    if (params.action === 'retry') job.status = 'completed';
    return clone(job);
  });
  router.register('POST', '/api/models/scan', ({ state }) => ({ ok: true, added: 0, total: state.models.length }));
  router.register('POST', '/api/models/sync-batch', ({ state, body }) => {
    const ids = Array.isArray(body.ids) ? body.ids : [];
    for (const m of state.models) if (ids.includes(m.id)) { m.status = 'ready'; m.installed_in_comfy = true; }
    return { ok: true, started: ids };
  });
  router.register('POST', '/api/models/:id/sync/cancel', ({ state, params, clone }) => {
    const model = state.models.find(m => m.id === params.id);
    if (!model) throw new Error(`找不到模型 ${params.id}`);
    model.status = model.installed_in_comfy ? 'ready' : 'drive';
    return clone(model);
  });
  router.register('POST', '/api/models/:id/sync', ({ state, params, clone }) => {
    const model = state.models.find(m => m.id === params.id);
    if (!model) throw new Error(`找不到模型 ${params.id}`);
    model.status = 'ready';
    model.installed_in_comfy = true;
    return clone(model);
  });
  router.register('DELETE', '/api/models/:id/cache', ({ state, params }) => {
    const model = state.models.find(m => m.id === params.id);
    if (!model) throw new Error(`找不到模型 ${params.id}`);
    model.status = 'drive';
    model.installed_in_comfy = false;
    return { ok: true };
  });
  router.register('PATCH', '/api/models/:id', ({ state, params, body, clone }) => {
    const model = state.models.find(m => m.id === params.id);
    if (!model) throw new Error(`找不到模型 ${params.id}`);
    Object.assign(model, body);
    return clone(model);
  });
  router.register('DELETE', '/api/models/:id', ({ state, params }) => {
    if (!state.models.some(m => m.id === params.id)) throw new Error(`找不到模型 ${params.id}`);
    state.models = state.models.filter(m => m.id !== params.id);
    return { ok: true };
  });

  // Workflows (preserving full declarative `ui_schema` & custom `mapping`)
  router.register('GET', '/api/workflows', ({ state, clone }) => clone(state.workflows));
  router.register('POST', '/api/workflows', ({ state, body, clone }) => {
    const next = {
      ...body,
      id: body.id || `custom-${++state.seq}`,
      builtin: false,
      version: (body.version || 0) + 1,
      ...(Array.isArray(body.ui_schema) ? { ui_schema: clone(body.ui_schema) } : {}),
    };
    const idx = state.workflows.findIndex(w => w.id === next.id);
    if (idx === -1) state.workflows.push(next);
    else state.workflows[idx] = next;
    return clone(next);
  });
  router.register('POST', '/api/workflows/sync-defaults', ({ state, clone }) => {
    const added = [];
    const skipped = state.workflows.map(w => w.id);
    for (const cw of DEMO_CREATIVE_WORKFLOWS) {
      if (!state.workflows.some(w => w.id === cw.id)) {
        state.workflows.push(clone(cw));
        added.push(cw.id);
      }
    }
    return { added, skipped, errors: [], total: state.workflows.length };
  });
  router.register('GET', '/api/workflows/:id', ({ state, params, clone }) => {
    const { id } = params;
    let found = state.workflows.find(w => w.id === id);
    if (!found) {
      const cw = DEMO_CREATIVE_WORKFLOWS.find(w => w.id === id);
      if (cw) {
        found = clone(cw);
        state.workflows.push(clone(cw));
      }
    }
    if (!found) throw new Error(`找不到工作流 ${id}`);
    return clone(found);
  });
  router.register('DELETE', '/api/workflows/:id', ({ state, params }) => {
    state.workflows = state.workflows.filter(w => w.id !== params.id);
    return { ok: true };
  });

  registerGalleryAndTaskDemoRoutes(router);
}
