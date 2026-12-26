import React, { useState, useMemo } from 'react';
import { Search, Check, Compass, ArrowUpRight } from 'lucide-react';
import { Modal, Button, Cover, Empty, words, formatSize, taskStage } from '../../ui';
import { setLoraStrength, toggleLora, matchesLora, loraPickerRows } from '../../loraSelection';
import { isLoraFamilyMatch, sortLorasForContext, getCivitaiModelUrl } from '../../civitaiHelpers';
import { PromptTriggerChips } from './shared';

export function LoraPicker({
  models,
  value,
  onChange,
  onClose,
  prompt,
  onPrompt,
  mossVariant = null,
  activeFamily = '',
  onOpenCivitai = null,
}) {
  const [q, setQ] = useState('');
  const [family, setFamily] = useState('');
  const [tag, setTag] = useState('');
  const [onlyMatched, setOnlyMatched] = useState(false);
  const [selected, setSelected] = useState(value);
  const effectiveFamily = activeFamily || (mossVariant ? 'MOSS' : '');
  const rawLoras = loraPickerRows(models.filter(m => ['lora', 'loras'].includes(m.kind)), selected);
  const loras = useMemo(
    () => sortLorasForContext(rawLoras, effectiveFamily),
    [rawLoras, effectiveFamily],
  );
  const matchedCount = useMemo(
    () => (effectiveFamily ? loras.filter(m => isLoraFamilyMatch(m, effectiveFamily)).length : 0),
    [loras, effectiveFamily],
  );
  const families = [...new Set(loras.map(m => m.family || '').filter(Boolean))];
  const tags = [...new Set(loras.flatMap(m => words(m.tags)))];
  const toggle = m => setSelected(s => toggleLora(s, m));

  const visibleLoras = loras.filter(
    m =>
      (!onlyMatched || !effectiveFamily || m.node_id != null || isLoraFamilyMatch(m, effectiveFamily)) &&
      (!family || (m.family || '') === family) &&
      (!tag || words(m.tags).includes(tag)) &&
      JSON.stringify(m).toLowerCase().includes(q.toLowerCase()),
  );

  return (
    <Modal title="选择 LoRA" onClose={onClose} wide className="picker-modal lora-picker-modal">
      <div className="picker-sticky-head">
        <div className="row wrap" style={{ gap: '8px' }}>
          <div className="search">
            <Search size={17} />
            <input placeholder="搜索名称、家族、标签、触发词" value={q} onChange={e => setQ(e.target.value)} />
          </div>
          {onOpenCivitai && (
            <Button className="civitai-quick-btn" onClick={onOpenCivitai}>
              <Compass size={15} />
              拉取 Civitai
            </Button>
          )}
        </div>
        {(effectiveFamily && matchedCount > 0) || families.length > 0 ? (
          <div className="chips scroll" style={{ marginTop: '10px' }}>
            {effectiveFamily && matchedCount > 0 && (
              <button
                type="button"
                className={onlyMatched ? 'selected' : ''}
                onClick={() => setOnlyMatched(v => !v)}
              >
                <Check size={12} />
                匹配 {effectiveFamily} ({matchedCount})
              </button>
            )}
            <button type="button" className={!family ? 'selected' : ''} onClick={() => setFamily('')}>全部家族</button>
            {families.map(f => (
              <button type="button" className={family === f ? 'selected' : ''} key={f} onClick={() => setFamily(f)}>
                {f}
              </button>
            ))}
          </div>
        ) : null}
        {tags.length > 0 && (
          <div className="chips scroll" style={{ marginTop: '6px' }}>
            <button type="button" className={!tag ? 'selected' : ''} onClick={() => setTag('')}>全部标签</button>
            {tags.map(t => (
              <button type="button" className={tag === t ? 'selected' : ''} key={t} onClick={() => setTag(t)}>
                {t}
              </button>
            ))}
          </div>
        )}
      </div>
      <div className="picker-list picker-card-list">
        {visibleLoras.map(m => {
          const chosen = selected.find(l => matchesLora(l, m) && l.enabled !== false);
          const familyHit = Boolean(effectiveFamily && isLoraFamilyMatch(m, effectiveFamily));
          const civitaiUrl = getCivitaiModelUrl(m);
          const triggerList = words(m.trigger_words);
          return (
            <div
              className={`picker-item ${chosen ? 'is-chosen' : ''} ${familyHit ? 'is-family-match' : ''}`}
              key={m.node_id != null ? `node:${m.node_id}` : `model:${m.id}`}
              data-node-id={m.node_id}
            >
              <label className="row" style={{ alignItems: 'flex-start' }}>
                <input type="checkbox" checked={!!chosen} onChange={() => toggle(m)} style={{ marginTop: '4px' }} />
                <Cover src={m.cover || m.preview_url} name={m.name} />
                <span className="grow">
                  <span className="row wrap" style={{ gap: '6px', alignItems: 'center' }}>
                    <strong>{m.name}</strong>
                    {familyHit && <span className="pill tone-ok">推荐匹配</span>}
                    {m.recommended_weight != null && <span className="pill tone-info">推荐 {m.recommended_weight}</span>}
                    {civitaiUrl && (
                      <a
                        href={civitaiUrl}
                        target="_blank"
                        rel="noreferrer"
                        className="civitai-source-badge"
                        onClick={e => e.stopPropagation()}
                      >
                        Civitai
                        <ArrowUpRight size={10} />
                      </a>
                    )}
                  </span>
                  {m.node_id != null ? (
                    <small>工作流槽位 · 节点 {m.node_id}</small>
                  ) : chosen ? (
                    <small>叠加 LoRA（自动串联生效）</small>
                  ) : null}
                  <small>{m.family || '自定义'} · {formatSize(m.size)} · {taskStage(m) === 'ready' ? 'GPU 已就绪' : '在 Drive'}</small>
                  {m.notes && <small>{m.notes}</small>}
                  {words(m.tags).length > 0 && <small>{words(m.tags).join(' · ')}</small>}
                </span>
              </label>
              {chosen && (
                <div className="weight-control">
                  <span>权重</span>
                  <input
                    aria-label={`${m.name} 权重滑杆`}
                    type="range"
                    min={Math.min(-2, chosen.strength)}
                    max={Math.max(2, chosen.strength)}
                    step="0.05"
                    value={chosen.strength}
                    onChange={e =>
                      setSelected(s =>
                        s.map(l => (matchesLora(l, m) && l.enabled !== false ? setLoraStrength(l, Number(e.target.value)) : l)),
                      )
                    }
                  />
                  <input
                    aria-label={`${m.name} 权重`}
                    type="number"
                    step="0.05"
                    value={chosen.strength}
                    onChange={e =>
                      setSelected(s =>
                        s.map(l =>
                          matchesLora(l, m) && l.enabled !== false
                            ? setLoraStrength(l, e.target.value === '' ? '' : Number(e.target.value))
                            : l,
                        ),
                      )
                    }
                  />
                </div>
              )}
              <PromptTriggerChips triggers={triggerList} prompt={prompt} onPromptChange={onPrompt} />
            </div>
          );
        })}
        {!visibleLoras.length && (
          <Empty>
            {loras.length ? '当前筛选下没有匹配的 LoRA。' : '尚无 LoRA，可在模型页扫描 Drive 或直接从 Civitai 拉取。'}
          </Empty>
        )}
      </div>
      <div className="modal-footer">
        <span className="muted">已选择 {selected.filter(l => l.enabled !== false).length} 个</span>
        <div className="row" style={{ gap: '8px' }}>
          {onOpenCivitai && (
            <Button onClick={onOpenCivitai}>
              <Compass size={14} />
              去 Civitai 拉取
            </Button>
          )}
          <Button primary onClick={() => { onChange(selected); onClose(); }}>确定</Button>
        </div>
      </div>
    </Modal>
  );
}
