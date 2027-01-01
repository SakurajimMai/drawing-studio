import React from 'react';
import { Check, Plus, Power, Trash2, Zap } from 'lucide-react';
import { Button } from '../ui';
import {
  RACE_GPU_CATALOG,
  effectiveGpuVramGb,
  formatRaceLegBadge,
  isHighRamToggleableGpu,
  resolveColabAccountLabel,
} from '../machineState';

export function RaceTargetEditor({
  colabAccounts = [],
  targets = [],
  onChange,
  gpuOptions = RACE_GPU_CATALOG,
  gpuHints = {},
  disabled = false,
  openSettings,
  defaultHighRam = false,
  engineLockHint = '',
}) {
  const configuredAccounts = colabAccounts.filter(a => a?.configured && a?.id);
  const validGpuIds = Array.from(
    new Set(
      (gpuOptions.length ? gpuOptions : RACE_GPU_CATALOG)
        .map(g => (typeof g === 'string' ? g : g?.id || g?.name || ''))
        .map(g => String(g).trim().toUpperCase())
        .filter(g => g && g !== 'CPU'),
    ),
  );
  const gpuList = validGpuIds.length ? validGpuIds : RACE_GPU_CATALOG;

  if (configuredAccounts.length < 2) {
    return (
      <div className="race-insufficient-box" role="status">
        <div className="stack" style={{ gap: '4px' }}>
          <strong>需要至少 2 个已授权的 Colab 账号才能开启多账号并发抢卡</strong>
          <small className="muted">
            当前仅检测到 {configuredAccounts.length} 个已授权账号。添加第 2 个账号后，可配置如「账号 1 抢 A100 + 账号 2 抢 G4」，任一账号率先抢到即自动停止其余分支且零双开计费。
          </small>
        </div>
        {openSettings && (
          <Button primary className="mini-btn" onClick={openSettings}>
            前往设置添加 Colab 账号
          </Button>
        )}
      </div>
    );
  }

  const usedAccountSet = new Set(targets.map(t => t.account_id));
  const nextUnusedAccount = configuredAccounts.find(a => !usedAccountSet.has(a.id));
  const canAddRow = !disabled && Boolean(nextUnusedAccount) && targets.length < 8;

  const updateRow = (idx, patch) => {
    const next = targets.map((row, i) => {
      if (i !== idx) return row;
      const merged = { ...row, ...patch };
      if (!isHighRamToggleableGpu(merged.gpu)) {
        merged.high_ram = false;
      }
      return merged;
    });
    onChange(next);
  };

  const removeRow = idx => {
    if (targets.length <= 2) return;
    onChange(targets.filter((_, i) => i !== idx));
  };

  const addRow = () => {
    if (!nextUnusedAccount) return;
    const usedGpus = new Set(targets.map(t => t.gpu));
    const suggestedGpu = gpuList.find(g => !usedGpus.has(g)) || gpuList[0] || 'G4';
    onChange([
      ...targets,
      {
        account_id: nextUnusedAccount.id,
        gpu: suggestedGpu,
        high_ram: isHighRamToggleableGpu(suggestedGpu) ? Boolean(defaultHighRam) : false,
      },
    ]);
  };

  return (
    <div className="race-editor-box stack" style={{ gap: '8px', marginTop: '10px' }}>
      <div className="row between wrap" style={{ gap: '6px' }}>
        <small className="muted">
          <Zap size={12} style={{ verticalAlign: '-2px', marginRight: '3px' }} />
          各账号独立并发探测，抢到任意一路立即接管并自动取消/释放其他分支（严禁同一账号重复并发防 429）。
        </small>
        {canAddRow && (
          <Button className="mini-btn" onClick={addRow} disabled={disabled}>
            <Plus size={13} />
            添加竞速账号
          </Button>
        )}
      </div>

      {engineLockHint && <small className="muted">{engineLockHint}</small>}

      <div className="race-targets-list">
        {targets.map((row, idx) => {
          const toggleableHr = isHighRamToggleableGpu(row.gpu);
          const vram = effectiveGpuVramGb(row.gpu, toggleableHr ? Boolean(row.high_ram) : true);
          return (
            <div key={`${row.account_id}-${idx}`} className="race-target-row">
              <span className="race-branch-index">#{idx + 1}</span>
              <select
                aria-label={`竞速分支 ${idx + 1} Colab 账号`}
                value={row.account_id}
                disabled={disabled}
                onChange={e => updateRow(idx, { account_id: e.target.value })}
              >
                {configuredAccounts.map(acc => {
                  const takenElsewhere = targets.some((t, j) => j !== idx && t.account_id === acc.id);
                  return (
                    <option key={acc.id} value={acc.id} disabled={takenElsewhere}>
                      {acc.label || acc.id}
                      {acc.account_email ? ` · ${acc.account_email}` : ''}
                      {takenElsewhere ? '（已在其他分支选择）' : ''}
                    </option>
                  );
                })}
              </select>

              <select
                aria-label={`竞速分支 ${idx + 1} 目标 GPU`}
                value={row.gpu}
                disabled={disabled}
                onChange={e => {
                  const nextGpu = e.target.value;
                  updateRow(idx, {
                    gpu: nextGpu,
                    high_ram: isHighRamToggleableGpu(nextGpu) ? Boolean(row.high_ram ?? defaultHighRam) : false,
                  });
                }}
              >
                {gpuList.map(gId => {
                  const hint = gpuHints[gId] || (effectiveGpuVramGb(gId, false) ? `${effectiveGpuVramGb(gId, false)} GB` : '');
                  return (
                    <option key={gId} value={gId}>
                      抢 {gId}{hint ? ` · ${hint}` : ''}
                    </option>
                  );
                })}
              </select>

              {toggleableHr ? (
                <label className="race-hr-chip" title="A100 开启高内存升至 80 GB 显存；T4 升至 51 GB 系统内存">
                  <input
                    type="checkbox"
                    checked={Boolean(row.high_ram)}
                    disabled={disabled}
                    onChange={e => updateRow(idx, { high_ram: e.target.checked })}
                  />
                  <span>高内存{vram ? ` (${vram}G)` : ''}</span>
                </label>
              ) : (
                <span className="race-hr-fixed">{vram ? `${vram}G 高内存` : '默认高内存'}</span>
              )}

              {targets.length > 2 && (
                <button
                  type="button"
                  className="race-remove-btn"
                  title="移除此竞速分支"
                  aria-label={`移除竞速分支 ${idx + 1}`}
                  disabled={disabled}
                  onClick={() => removeRow(idx)}
                >
                  <Trash2 size={14} />
                </button>
              )}
            </div>
          );
        })}
      </div>
    </div>
  );
}

export function RaceStatusBanner({ runtime, colabAccounts = [], nowSec = 0, onStop, stopping = false }) {
  const legs = Array.isArray(runtime?.race_status) ? runtime.race_status : [];
  if (runtime?.gpu_strategy !== 'race' || !legs.length || runtime?.state === 'off') {
    return null;
  }

  const winAcc = runtime?.winning_account;
  const winGpu = runtime?.winning_gpu || runtime?.actual_gpu || runtime?.gpu;
  const isRacingNow = !winAcc && ['allocating', 'waiting_for_capacity'].includes(runtime?.state);
  const bannerTone = winAcc ? 'won' : runtime?.state === 'error' ? 'failed' : 'racing';

  return (
    <div className={`race-banner tone-${bannerTone}`} role="status">
      <div className="row between wrap" style={{ gap: '8px' }}>
        <div>
          <strong className="row wrap" style={{ gap: '6px' }}>
            {winAcc ? <Check size={15} /> : <Zap size={15} />}
            {winAcc
              ? `多账号竞速已命中 · ${resolveColabAccountLabel(colabAccounts, winAcc)} 抢到 ${winGpu} ✓`
              : isRacingNow
                ? `多账号并发抢卡中 · ${legs.length} 路同时竞速（抢到即停）`
                : '多账号并发抢卡状态'}
          </strong>
          <div className="muted small">
            {winAcc
              ? '其余竞速分支已自动终止并完成远端对账，确保零幽灵双开计费。'
              : runtime?.message || '各账号独立轮询目标 GPU，任意一路分配成功即刻接管开机。'}
          </div>
        </div>
        {isRacingNow && onStop && (
          <Button className="mini-btn" onClick={onStop} disabled={stopping}>
            <Power size={14} />
            {stopping ? '正在停止…' : '停止抢卡'}
          </Button>
        )}
      </div>

      <div className="race-status-grid">
        {legs.map(leg => {
          const badge = formatRaceLegBadge(leg, nowSec, runtime?.retry_max || 0);
          const accLabel = resolveColabAccountLabel(colabAccounts, leg.account_id);
          const gpuLabel = Array.isArray(leg.gpus) && leg.gpus.length
            ? leg.gpus.join(' / ')
            : (leg.current_target_gpu || 'GPU');
          return (
            <div key={leg.account_id} className={`race-leg-card state-${leg.state || 'allocating'}`}>
              <div className="row between wrap" style={{ gap: '6px' }}>
                <strong className="small">
                  {accLabel} · {gpuLabel}
                </strong>
                <span className={`pill tone-${badge.tone}`}>{badge.badgeText}</span>
              </div>
              {badge.detailText && <div className="muted small race-leg-detail">{badge.detailText}</div>}
            </div>
          );
        })}
      </div>
    </div>
  );
}
