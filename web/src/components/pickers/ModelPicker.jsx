import React, { useState, useMemo } from 'react';
import { Search, Star, Check, Boxes } from 'lucide-react';
import { Modal, Button, Cover, Empty, words, formatSize, taskStage, Status } from '../../ui';
import { cleanModelName } from '../../taskData';

export function ModelPicker({ models, selectedId, onSelect, onClose, title = '选择基础模型' }) {
  const [q, setQ] = useState('');
  const [family, setFamily] = useState('');
  const [onlyFav, setOnlyFav] = useState(false);

  const families = useMemo(
    () => [...new Set(models.map(m => m.family || '自定义').filter(Boolean))],
    [models],
  );

  const filtered = useMemo(() => {
    const ql = q.trim().toLowerCase();
    return models.filter(m => {
      if (onlyFav && !m.favorite) return false;
      if (family && (m.family || '自定义') !== family) return false;
      if (ql) {
        return (
          (m.name || '').toLowerCase().includes(ql) ||
          (m.family || '').toLowerCase().includes(ql) ||
          words(m.tags).some(t => t.toLowerCase().includes(ql))
        );
      }
      return true;
    });
  }, [models, q, family, onlyFav]);

  return (
    <Modal title={title} onClose={onClose} wide className="picker-modal">
      <div className="picker-sticky-head">
        <div className="row" style={{ gap: '8px' }}>
          <div className="search">
            <Search size={17} />
            <input placeholder="搜索模型名称、底模家族、标签…" value={q} onChange={e => setQ(e.target.value)} />
          </div>
          <Button className={onlyFav ? 'active-chip' : ''} onClick={() => setOnlyFav(v => !v)}>
            <Star size={15} fill={onlyFav ? 'currentColor' : 'none'} />
            收藏
          </Button>
        </div>

        <div className="chips scroll" style={{ marginTop: '10px' }}>
          <button type="button" className={!family ? 'selected' : ''} onClick={() => setFamily('')}>全部家族</button>
          {families.map(f => (
            <button type="button" className={family === f ? 'selected' : ''} key={f} onClick={() => setFamily(f)}>
              {f}
            </button>
          ))}
        </div>
      </div>

      <div className="picker-card-list">
        {filtered.map(m => {
          const active = selectedId === m.id;
          const stage = taskStage(m);
          return (
            <button
              type="button"
              key={m.id}
              className={`picker-card model-pick-card ${active ? 'selected' : ''}`}
              onClick={() => { onSelect(m.id); onClose(); }}
            >
              <Cover src={m.cover} name={m.name} />
              <div className="grow" style={{ minWidth: 0, textAlign: 'left' }}>
                <div className="row between" style={{ gap: '8px' }}>
                  <strong className="truncate">{cleanModelName(m.name)}</strong>
                  <Status state={stage} label={stage === 'ready' ? '已就绪' : undefined} />
                </div>
                <small className="muted" style={{ display: 'block', marginTop: '4px' }}>
                  {m.family || '自定义'} · {m.kind} · {formatSize(m.size)}
                </small>
                {words(m.tags).length > 0 && (
                  <div className="row wrap" style={{ gap: '4px', marginTop: '6px' }}>
                    {words(m.tags).slice(0, 4).map(t => (
                      <span key={t} className="pill tone-muted">{t}</span>
                    ))}
                  </div>
                )}
              </div>
              {active && <Check size={16} />}
            </button>
          );
        })}
        {!filtered.length && <Empty><Boxes size={24} />没有匹配的模型，可前往「模型」页扫描 Drive。</Empty>}
      </div>
    </Modal>
  );
}
