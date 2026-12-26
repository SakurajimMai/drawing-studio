import React, { useState, useMemo } from 'react';
import { Search, Check, Layers, ChevronDown, ChevronUp } from 'lucide-react';
import { Modal, Button, Empty } from '../../ui';
import {
  classifyWorkflow,
  workflowQuickSpec,
  inspectWorkflowModels,
  isWorkflowReadyForFilter,
  groupWorkflowsByBase,
  listWorkflowPickerCategories,
} from '../../taskData';

export function WorkflowPicker({
  workflows,
  models,
  selectedId,
  onSelect,
  onSyncDefaults,
  onClose,
  initialCategory = 'all',
}) {
  const [cat, setCat] = useState(initialCategory);
  const [q, setQ] = useState('');
  const [onlyReady, setOnlyReady] = useState(false);
  const [syncingDefaults, setSyncingDefaults] = useState(false);
  const [expandedGroups, setExpandedGroups] = useState({});

  const categories = useMemo(() => listWorkflowPickerCategories(workflows), [workflows]);

  const rows = useMemo(() => {
    const ql = q.trim().toLowerCase();
    return workflows
      .map(w => ({ w, meta: classifyWorkflow(w), counts: inspectWorkflowModels(w, models), spec: workflowQuickSpec(w) }))
      .filter(({ w, meta, counts }) => {
        if (cat !== 'all' && meta.category !== cat) return false;
        if (onlyReady && !isWorkflowReadyForFilter(w, counts, models)) return false;
        if (ql) {
          return (
            (w.name || '').toLowerCase().includes(ql) ||
            (w.id || '').toLowerCase().includes(ql) ||
            meta.badges.some(b => b.toLowerCase().includes(ql)) ||
            (counts?.summaryLabel || '').toLowerCase().includes(ql)
          );
        }
        return true;
      });
  }, [workflows, models, cat, q, onlyReady]);

  const entries = useMemo(() => groupWorkflowsByBase(rows), [rows]);

  const toggleGroup = key =>
    setExpandedGroups(prev => ({
      ...prev,
      [key]: !(prev[key] ?? false),
    }));

  const badgeToneClass = b =>
    b === 'INT8' || b === '路线A·多关键帧' || b === 'MOSS SFT' || b === 'Anima'
      ? 'tone-info'
      : b === 'BF16' || b === 'MOSS Base' || b === '8步+1.2×精修'
        ? 'tone-warn'
        : 'tone-muted';

  const renderFullCard = ({ w, meta, counts, spec }) => {
    const active = selectedId === w.id;
    const explicitSchemaCount = Array.isArray(w?.ui_schema) ? w.ui_schema.length : 0;
    return (
      <button
        type="button"
        key={w.id}
        className={`picker-card ${active ? 'selected' : ''}`}
        onClick={() => { onSelect(w.id); onClose(); }}
      >
        <div className="row between" style={{ gap: '8px' }}>
          <strong className="truncate">{w.name}</strong>
          {active && <span className="pill tone-ok"><Check size={12} />当前</span>}
        </div>
        <div className="row wrap" style={{ gap: '6px', marginTop: '6px' }}>
          <span className="pill tone-muted">{meta.categoryLabel}</span>
          {meta.badges.map(b => (
            <span key={b} className={`pill ${badgeToneClass(b)}`}>
              {b}
            </span>
          ))}
          {explicitSchemaCount > 0 && (
            <span className="pill tone-info">扩展参数 ×{explicitSchemaCount}</span>
          )}
          {counts && (
            <span className={`pill tone-${counts.tone}`}>
              {counts.summaryLabel}
            </span>
          )}
        </div>
        {spec && <small className="muted" style={{ display: 'block', marginTop: '6px' }}>{spec}</small>}
      </button>
    );
  };

  const renderChildCard = child => {
    const active = selectedId === child.w.id;
    return (
      <button
        type="button"
        key={child.w.id}
        className={`picker-child-card ${active ? 'selected' : ''}`}
        onClick={() => { onSelect(child.w.id); onClose(); }}
      >
        <div className="row between" style={{ gap: '8px' }}>
          <strong className="truncate">{child.w.name}</strong>
          {active && <span className="pill tone-ok"><Check size={12} />当前</span>}
        </div>
        <div className="row wrap" style={{ gap: '6px', marginTop: '5px' }}>
          {(child.diffBadges || []).map(d => (
            <span key={d} className="pill tone-info">{d}</span>
          ))}
          {child.counts && (
            <span className={`pill tone-${child.counts.tone}`}>
              {child.counts.summaryLabel}
            </span>
          )}
        </div>
        {child.spec && <small className="muted" style={{ display: 'block', marginTop: '4px' }}>{child.spec}</small>}
      </button>
    );
  };

  return (
    <Modal title="选择工作流" onClose={onClose} wide className="picker-modal">
      <div className="picker-sticky-head">
        <div className="row" style={{ gap: '8px' }}>
          <div className="search">
            <Search size={17} />
            <input placeholder="搜索工作流名称、路线A/B、INT8/BF16、MOSS…" value={q} onChange={e => setQ(e.target.value)} />
          </div>
          <Button
            className={onlyReady ? 'active-chip' : ''}
            aria-pressed={onlyReady}
            onClick={() => setOnlyReady(v => !v)}
            title="仅显示当前 GPU 上所需模型已全部就绪的工作流"
          >
            <Check size={14} />
            只看已就绪
          </Button>
          {onSyncDefaults && (
            <Button
              disabled={syncingDefaults}
              onClick={async () => {
                setSyncingDefaults(true);
                try {
                  await onSyncDefaults();
                } finally {
                  setSyncingDefaults(false);
                }
              }}
              title="从项目 workflows 目录同步漫画、同人志、短剧与内置工作流预设"
            >
              {syncingDefaults ? '同步中…' : '同步内置预设'}
            </Button>
          )}
        </div>
        <div className="chips scroll" style={{ marginTop: '10px' }}>
          {categories.map(([id, label]) => (
            <button type="button" key={id} className={cat === id ? 'selected' : ''} onClick={() => setCat(id)}>
              {label}
            </button>
          ))}
        </div>
      </div>

      <div className="picker-card-list">
        {!onlyReady && !q.trim() && (
          <button
            type="button"
            className={`picker-card ${!selectedId ? 'selected' : ''}`}
            onClick={() => { onSelect(''); onClose(); }}
          >
            <div className="row between">
              <strong><Layers size={15} style={{ verticalAlign: '-2px', marginRight: '6px' }} />根据生成模式自动匹配（自由选底模）</strong>
              {!selectedId && <span className="pill tone-ok"><Check size={12} />当前</span>}
            </div>
            <small className="muted">使用右侧自由选择的 Checkpoint 底模与 LoRA 组合，适合标准 SDXL 出图/超分。</small>
          </button>
        )}

        {entries.map(entry => {
          if (entry.type === 'single') return renderFullCard(entry.row);
          const hasSelectedChild = entry.children.some(c => c.w.id === selectedId);
          const autoOpen = Boolean(q.trim() || onlyReady || hasSelectedChild);
          const expanded = expandedGroups[entry.key] ?? autoOpen;
          const readyChildren = entry.children.filter(c => c.counts?.allReady).length;

          if (entry.type === 'group') {
            return (
              <div key={entry.key} className="picker-group">
                {renderFullCard(entry.parent)}
                <button
                  type="button"
                  className="picker-group-toggle"
                  aria-expanded={expanded}
                  onClick={() => toggleGroup(entry.key)}
                >
                  {expanded ? <ChevronUp size={13} /> : <ChevronDown size={13} />}
                  <span>
                    {expanded ? '收起' : '展开'}同底模 LoRA 衍生预设（{entry.children.length} 个
                    {readyChildren > 0 ? ` · ${readyChildren} 个已就绪` : ''}）
                  </span>
                </button>
                {expanded && (
                  <div className="picker-children">
                    {entry.children.map(renderChildCard)}
                  </div>
                )}
              </div>
            );
          }

          return (
            <div key={entry.key} className="picker-group">
              <button
                type="button"
                className="picker-virtual-head"
                aria-expanded={expanded}
                onClick={() => toggleGroup(entry.key)}
              >
                <div className="row between" style={{ gap: '8px', width: '100%' }}>
                  <span className="row grow" style={{ gap: '6px', minWidth: 0 }}>
                    <Layers size={14} />
                    <strong className="truncate">同底模分组：{entry.baseLabel}</strong>
                  </span>
                  <span className="row" style={{ gap: '6px', flexShrink: 0 }}>
                    <span className="pill tone-muted">{entry.categoryLabel}</span>
                    <span className="pill tone-info">{entry.children.length} 个衍生预设</span>
                    {expanded ? <ChevronUp size={14} /> : <ChevronDown size={14} />}
                  </span>
                </div>
              </button>
              {expanded && (
                <div className="picker-children">
                  {entry.children.map(renderChildCard)}
                </div>
              )}
            </div>
          );
        })}
        {!entries.length && (
          <Empty>
            {onlyReady ? '当前筛选下没有已全部就绪的工作流；可关闭「只看已就绪」或前往「模型」页同步权重。' : '没有匹配的工作流。'}
          </Empty>
        )}
      </div>
    </Modal>
  );
}
