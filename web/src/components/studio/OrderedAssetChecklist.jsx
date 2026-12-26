import React from 'react';
import { ChevronUp, ChevronDown } from 'lucide-react';
import { IconButton } from '../../ui';

/**
 * Reusable asset checklist with deterministic selection order and up/down reordering.
 * Shared across Stage 4A (Doujinshi/Comic booklet page ordering for CBZ & Webtoon export)
 * and Stage 4B (Short Drama video clip ordering for FFmpeg seamless episode concatenation).
 */
export default function OrderedAssetChecklist({
  items = [],
  selectedIds = [],
  onChangeIds,
  unitWord = '页',
  moveLabelPrefix = '页码',
  showDuration = false,
  emptyText = '',
  className = 'studio-booklet-list',
}) {
  const toggleItem = (assetId, currentlySelected) => {
    onChangeIds?.(old =>
      currentlySelected ? old.filter(id => id !== assetId) : [...old, assetId],
    );
  };

  const moveItem = (orderIdx, delta) => {
    onChangeIds?.(old => {
      const targetIdx = orderIdx + delta;
      if (targetIdx < 0 || targetIdx >= old.length) return old;
      const next = [...old];
      [next[orderIdx], next[targetIdx]] = [next[targetIdx], next[orderIdx]];
      return next;
    });
  };

  return (
    <div className={className}>
      {items.map(asset => {
        const orderIdx = selectedIds.indexOf(asset.id);
        const selected = orderIdx !== -1;
        const labelText = (asset.params?.prompt || asset.filename || asset.id || '').slice(0, 44);

        return (
          <div key={asset.id} className="studio-booklet-row">
            <input
              type="checkbox"
              checked={selected}
              onChange={() => toggleItem(asset.id, selected)}
            />
            <img src={asset.thumbnail_url || asset.preview_url} alt={asset.filename || asset.id} />
            <div className="grow" style={{ minWidth: 0 }}>
              <strong className="truncate" style={{ display: 'block', fontSize: '12.5px' }}>
                {selected ? `第 ${orderIdx + 1} ${unitWord} · ` : ''}
                {labelText}
              </strong>
              <small className="muted">
                {asset.width}×{asset.height}
                {showDuration ? ` · ${(Number(asset.duration) || 0).toFixed(1)}s` : ''}
                {asset.project ? ` · ${asset.project}` : ''}
              </small>
            </div>
            {selected && (
              <div className="row" style={{ gap: '2px' }}>
                <IconButton
                  icon={ChevronUp}
                  label={`${moveLabelPrefix}前移`}
                  disabled={orderIdx === 0}
                  onClick={() => moveItem(orderIdx, -1)}
                />
                <IconButton
                  icon={ChevronDown}
                  label={`${moveLabelPrefix}后移`}
                  disabled={orderIdx === selectedIds.length - 1}
                  onClick={() => moveItem(orderIdx, 1)}
                />
              </div>
            )}
          </div>
        );
      })}
      {!items.length && emptyText ? <p className="muted small">{emptyText}</p> : null}
    </div>
  );
}
