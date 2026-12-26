import React from 'react';
import { Plus, Check } from 'lucide-react';
import { words } from '../../ui';
import { RESOLUTION_TIERS, ASPECT_RATIOS, resolveImageSize } from '../../promptBatchParams';
import { hasTriggerInPrompt, toggleTriggerInPrompt } from '../../civitaiHelpers';

export function PromptTriggerChips({
  triggers = [],
  prompt = '',
  onPromptChange,
  onNotice,
  showInjectAll = false,
  iconSize = 12,
  className = '',
}) {
  const list = words(triggers);
  if (!list.length) return null;
  const missing = showInjectAll ? list.filter(w => !hasTriggerInPrompt(prompt, w)) : [];

  return (
    <div className={`trigger-words ${className}`.trim()}>
      <span>触发词</span>
      {list.map(w => {
        const active = hasTriggerInPrompt(prompt, w);
        return (
          <button
            type="button"
            key={w}
            aria-pressed={active}
            className={active ? 'active' : ''}
            title={active ? `点击从正向提示词移除：${w}` : `点击追加到正向提示词：${w}`}
            onClick={() => onPromptChange?.(toggleTriggerInPrompt(prompt, w).prompt)}
          >
            {active ? <Check size={iconSize} /> : <Plus size={iconSize} />}
            {w}
          </button>
        );
      })}
      {showInjectAll && missing.length > 1 && (
        <button
          type="button"
          className="is-inject-all"
          onClick={() => {
            let nextPrompt = prompt;
            for (const w of missing) {
              nextPrompt = toggleTriggerInPrompt(nextPrompt, w).prompt;
            }
            onPromptChange?.(nextPrompt);
            onNotice?.(`已追加 ${missing.length} 个触发词到正向提示词`);
          }}
        >
          全部追加
        </button>
      )}
    </div>
  );
}

export function ImageResolutionPresets({
  sizeMatch,
  inferredSize,
  vramRisk = '',
  vramSuffix = '直出显存占用与耗时极高，若显存不足或超时建议先出 1K / 2K 再超分。',
  summaryText = '',
  buttonStyle,
  showTierHints = false,
  style,
  onSelectSize,
}) {
  const activeRatio = sizeMatch?.ratio || inferredSize?.ratio || '1:1';
  const targetTier = sizeMatch?.tier || inferredSize?.tier || '1K';
  return (
    <div className="stack" style={style}>
      <div className="res-tier-row">
        <span className="muted small">基础分辨率</span>
        <div className="chips compact" style={{ margin: 0 }}>
          {RESOLUTION_TIERS.map(t => (
            <button
              key={t.id}
              type="button"
              className={sizeMatch?.tier === t.id ? 'selected' : ''}
              style={buttonStyle}
              title={showTierHints ? `${t.label} (${t.hint})` : undefined}
              onClick={() => {
                const [w, h] = resolveImageSize(t.id, activeRatio);
                onSelectSize(w, h);
              }}
            >
              {t.label}
            </button>
          ))}
        </div>
      </div>
      <div className="chips compact" style={{ margin: 0 }}>
        {ASPECT_RATIOS.map(r => {
          const [pw, ph] = resolveImageSize(targetTier, r.id);
          return (
            <button
              key={r.id}
              type="button"
              className={sizeMatch?.ratio === r.id ? 'selected' : ''}
              style={buttonStyle}
              title={`${r.label} (${pw}×${ph})`}
              onClick={() => onSelectSize(pw, ph)}
            >
              {r.label}
            </button>
          );
        })}
      </div>
      {summaryText && (
        <p className="muted small" style={{ margin: 0 }}>
          {summaryText}
        </p>
      )}
      {vramRisk && (
        <p className="res-vram-warn" role="status">
          {vramRisk} {vramSuffix}
        </p>
      )}
    </div>
  );
}
