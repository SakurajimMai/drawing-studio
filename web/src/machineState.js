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
export const RACE_GPU_CATALOG = ['G4', 'H100', 'A100', 'L4', 'V100', 'T4'];

export function isHighRamToggleableGpu(gpu) {
  const upper = String(gpu || '').trim().toUpperCase();
  return !upper || !HIGH_RAM_FIXED_GPUS.has(upper);
}

export function resolveColabAccountLabel(colabAccounts, accountId) {
  const aid = String(accountId || '').trim();
  if (!aid) return '—';
  const found = Array.isArray(colabAccounts) ? colabAccounts.find(a => a?.id === aid) : null;
  if (found?.label) return found.label;
  return aid === 'default' ? '主账号 (default)' : aid;
}

export function buildDefaultRaceTargets(
  colabAccounts,
  { preferredGpus = ['A100', 'G4'], defaultHighRam = false, allowedGpus = null } = {},
) {
  const configured = (Array.isArray(colabAccounts) ? colabAccounts : []).filter(a => a?.configured && a?.id);
  const pool = (Array.isArray(allowedGpus) && allowedGpus.length ? allowedGpus : RACE_GPU_CATALOG)
    .map(g => String(g || '').trim().toUpperCase())
    .filter(g => g && g !== 'CPU');
  const pickGpu = idx => {
    const pref = String(preferredGpus[idx] || '').trim().toUpperCase();
    if (pref && pool.includes(pref)) return pref;
    return pool[idx % Math.max(1, pool.length)] || 'G4';
  };
  return configured.slice(0, 2).map((acc, idx) => {
    const gpu = pickGpu(idx);
    return {
      account_id: acc.id,
      gpu,
      high_ram: isHighRamToggleableGpu(gpu) ? Boolean(defaultHighRam) : false,
    };
  });
}

export function ensureValidRaceTargets(
  currentTargets,
  colabAccounts,
  { preferredGpus = ['A100', 'G4'], defaultHighRam = false, allowedGpus = null } = {},
) {
  const configured = (Array.isArray(colabAccounts) ? colabAccounts : []).filter(a => a?.configured && a?.id);
  const configuredIds = new Set(configured.map(a => a.id));
  const pool = (Array.isArray(allowedGpus) && allowedGpus.length ? allowedGpus : RACE_GPU_CATALOG)
    .map(g => String(g || '').trim().toUpperCase())
    .filter(g => g && g !== 'CPU');
  const fallbackPool = pool.length ? pool : RACE_GPU_CATALOG;

  const cleaned = [];
  const usedAccounts = new Set();
  for (const item of Array.isArray(currentTargets) ? currentTargets : []) {
    const aid = String(item?.account_id || '').trim();
    if (!aid || !configuredIds.has(aid) || usedAccounts.has(aid)) continue;
    usedAccounts.add(aid);
    const rawGpu = String(item?.gpu || (Array.isArray(item?.gpus) ? item.gpus[0] : '') || '')
      .trim()
      .toUpperCase();
    const gpu = rawGpu && fallbackPool.includes(rawGpu) ? rawGpu : fallbackPool[0];
    cleaned.push({
      account_id: aid,
      gpu,
      high_ram: isHighRamToggleableGpu(gpu) ? Boolean(item?.high_ram ?? defaultHighRam) : false,
    });
  }

  for (const acc of configured) {
    if (cleaned.length >= 2) break;
    if (usedAccounts.has(acc.id)) continue;
    usedAccounts.add(acc.id);
    const pref = String(preferredGpus[cleaned.length] || '').trim().toUpperCase();
    const gpu = pref && fallbackPool.includes(pref)
      ? pref
      : (fallbackPool[cleaned.length % fallbackPool.length] || 'G4');
    cleaned.push({
      account_id: acc.id,
      gpu,
      high_ram: isHighRamToggleableGpu(gpu) ? Boolean(defaultHighRam) : false,
    });
  }
  return cleaned;
}

export function formatRaceLegBadge(leg, nowSec = 0, fallbackRetryMax = 0) {
  const st = String(leg?.state || 'allocating');
  const totalRounds = Math.max(1, Number(leg?.retry_max ?? fallbackRetryMax ?? 0) + 1);
  const roundNum = Math.min(totalRounds, Math.max(1, Number(leg?.attempt || 0) + 1));
  const remainSec = leg?.next_retry_at && nowSec > 0
    ? Math.max(0, Math.ceil(Number(leg.next_retry_at) - nowSec))
    : 0;
  if (st === 'won') {
    return { tone: 'ok', badgeText: '已抢到并接管 ✓', detailText: leg?.message || '' };
  }
  if (st === 'waiting_for_capacity') {
    return {
      tone: 'warn',
      badgeText: `排队重试中 (${roundNum}/${totalRounds})${remainSec > 0 ? ` · ${remainSec}s` : ''}`,
      detailText: leg?.message || '',
    };
  }
  if (st === 'cancelled') {
    return {
      tone: 'muted',
      badgeText: '已自动终止',
      detailText: leg?.message || '其余分支已胜出，零多余计费',
    };
  }
  if (st === 'failed') {
    return {
      tone: 'danger',
      badgeText: '本路已停止',
      detailText: leg?.message || '',
    };
  }
  return {
    tone: 'info',
    badgeText: `并发探测中 (${roundNum}/${totalRounds})`,
    detailText: leg?.message || '',
  };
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
