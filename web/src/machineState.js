export const GPU_VRAM_GB = {
  G4: 96,
  H100: 80,
  A100_80GB: 80,
  A100: 40,
  L4: 24,
  V100: 16,
  T4: 16,
};

export const DRAW_GPU_HINTS = {
  G4: '96 GB 显存 · 177 GB 内存 · 视频与精修首推',
  H100: '80 GB 显存 · 230 GB 内存 · 旗舰算力',
  A100_80GB: '80 GB 显存 · 167 GB 内存 · 超大容量',
  A100: '40 GB 显存（高内存升至 80 GB） · 均衡高速',
  L4: '24 GB 显存 · 53 GB 内存 · 轻量高性价比',
  V100: '16 GB 显存 · 经典高速',
  T4: '16 GB 显存 · 13 / 51 GB 内存 · 入门测试',
};

export const LLM_GPU_HINTS = {
  L4: '24 GB · Qwen4 NInfer 256K / Qwen3.8 Q4 首推 (2.73 CU/h)',
  G4: '96 GB · Qwen4 512K 满血 AllowA4 (~432 tok/s)',
  A100: '40 GB · 可开 High-RAM (80 GB) / Q5 / Q8_0',
  A100_80GB: '80 GB · 超长上下文',
  H100: '80 GB · 旗舰吞吐',
  V100: '16 GB · Essay Humanizer / 小量化',
  T4: '16 GB · Essay Humanizer v2.0 4B/9B 秒起',
};

export function resolveColabAccounts(settings) {
  if (Array.isArray(settings?.colab_accounts) && settings.colab_accounts.length) {
    return settings.colab_accounts;
  }
  return [
    {
      id: 'default',
      label: '主账号 (default)',
      configured: !!settings?.colab_configured,
      account_email: settings?.colab_account_email || '',
    },
  ];
}

export const HIGH_RAM_FIXED_GPUS = new Set(['L4', 'G4', 'H100', 'V5E1', 'V6E1']);

export function isHighRamToggleableGpu(gpu) {
  const upper = String(gpu || '').trim().toUpperCase();
  return !upper || !HIGH_RAM_FIXED_GPUS.has(upper);
}

export function effectiveGpuVramGb(gpu, highRam = false, fallbackMemory = 0) {
  const upper = String(gpu || '').trim().toUpperCase();
  if (upper === 'A100' && Boolean(highRam)) {
    return 80;
  }
  return GPU_VRAM_GB[upper] ?? (Number(fallbackMemory) || 0);
}

export function computeBaseRuntimeViewState(runtime, runtimeError, activeStates) {
  const uncertain = !runtime || !!runtimeError;
  const state = runtime?.state;
  const hasRuntimeId = Boolean(runtime?.runtime_id || runtime?.endpoint);
  const isUnknown = state === 'allocation_unknown';
  const isDisconnected = state === 'disconnected';
  const isWaitingCapacity = state === 'waiting_for_capacity';
  const active = activeStates.includes(state);
  const ready = state === 'ready';
  const canStart = !uncertain && !hasRuntimeId && ['off', 'error'].includes(state);
  const needsReset = !uncertain && (isUnknown || isDisconnected || (state === 'error' && hasRuntimeId));
  const showMemory = !uncertain && !isDisconnected && !isWaitingCapacity && state !== 'off' && runtime?.memory_used != null;
  const memoryPercent = showMemory && runtime?.memory_total
    ? Math.min(100, (100 * runtime.memory_used) / runtime.memory_total)
    : 0;

  return {
    uncertain,
    state,
    hasRuntimeId,
    isUnknown,
    isDisconnected,
    isWaitingCapacity,
    active,
    ready,
    canStart,
    needsReset,
    showMemory,
    memoryPercent,
  };
}

const IMAGE_ACTIVE_STATES = [
  'allocation_unknown',
  'stopping',
  'allocating',
  'waiting_for_capacity',
  'bootstrapping',
  'syncing',
  'starting',
  'starting_comfy',
  'ready',
];

export function getMachineViewState(runtime, runtimeError) {
  const base = computeBaseRuntimeViewState(runtime, runtimeError, IMAGE_ACTIVE_STATES);

  let statusSubtitle;
  if (base.ready) {
    statusSubtitle = 'ComfyUI 服务可用';
  } else if (base.uncertain) {
    statusSubtitle = '正在获取机器状态，请稍候…';
  } else if (base.isDisconnected) {
    statusSubtitle =
      runtime?.error ||
      '本地隧道已断开（远端实例可能仍在运行计费：点「刷新额度」尝试重连，若不再使用请确认停机后再复位）';
  } else if (base.isWaitingCapacity) {
    statusSubtitle = runtime?.message || '暂无空闲算力，正在自动排队抢卡…';
  } else {
    statusSubtitle = runtime?.message || '按需启动你的绘图与视频计算环境';
  }

  return {
    ...base,
    statusSubtitle,
  };
}
