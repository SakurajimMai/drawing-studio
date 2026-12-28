import React, { useRef, useState } from 'react';
import { ArrowUpToLine, Maximize2, RotateCcw, RefreshCw } from 'lucide-react';
import { Button, IconButton } from '../../ui';
import { getComposableStoryShots } from '../../creativeStudio';
import AssetThumbPicker, { resolveAssetThumbUrl } from './AssetThumbPicker';
import { getShotKey, resolvePanelLinkedShot, swapPanelSlotItems } from './projectDrafts';

const clip = (v, min, max) => Math.max(min, Math.min(v, max));

export const EDITOR_BUBBLE_STYLES = [
  ['speech', '普通对白'],
  ['shout', '爆发呐喊'],
  ['thought', '内心独白'],
  ['narration', '旁白方框'],
];

const BUBBLE_ANCHOR_PRESETS = [
  ['右上', 0.78, 0.2],
  ['左上', 0.22, 0.2],
  ['居中', 0.5, 0.45],
  ['底部', 0.5, 0.82],
];

export default function PageLayoutEditor({
  project = '',
  activeTemplate: template,
  panelSlots: slots = [],
  onChangePanelSlots,
  galleryImages = [],
  assetCacheRef,
  readingOrder = 'rtl',
  background = '#ffffff',
  shots = [],
  onRedraw,
  busyMsg,
}) {
  const [selection, select] = useState(0);
  const panelCount = template?.panels?.length || 1;
  const index = Math.min(selection, Math.max(0, panelCount - 1));
  const activePanel = template?.panels?.[index] || { label: `第${index + 1}格`, box: [0, 0, 1, 1] };
  const focus = slots[index] || {};
  const composableShots = getComposableStoryShots(shots);
  const shot = resolvePanelLinkedShot(focus, index, composableShots, galleryImages);
  const drag = useRef(null);

  const update = (i, patch) =>
    onChangePanelSlots(prev => {
      const normalized = Array.from(
        { length: panelCount },
        (_, idx) => prev[idx] || { imageId: '', dialogue: '', bubbleStyle: 'speech' },
      );
      return normalized.map((p, n) => (n === i ? { ...p, ...patch } : p));
    });

  const swapTargetIndex = panelCount > 1 ? (index + 1) % panelCount : index;
  const handleSwapAdjacent = () => {
    if (panelCount < 2) return;
    onChangePanelSlots(prev =>
      swapPanelSlotItems(prev, index, swapTargetIndex, panelCount, composableShots),
    );
    select(swapTargetIndex);
  };

  const start = (e, i, box) => {
    e.currentTarget.setPointerCapture(e.pointerId);
    select(i);
    const rect = e.currentTarget.parentElement.getBoundingClientRect();
    drag.current = {
      i,
      box,
      rect,
      x: e.clientX,
      y: e.clientY,
      mode: e.target.closest('[data-tool]')?.dataset.tool,
    };
  };

  const move = e => {
    if (!drag.current || !e.currentTarget.hasPointerCapture(e.pointerId)) return;
    const {
      i,
      box: [l, t, r, b],
      rect,
      x,
      y,
      mode,
    } = drag.current;
    const dx = (e.clientX - x) / rect.width;
    const dy = (e.clientY - y) / rect.height;
    if (mode === 'bubble') {
      const cell = e.currentTarget.getBoundingClientRect();
      update(i, {
        rx: Number(clip((e.clientX - cell.left) / cell.width, 0.08, 0.92).toFixed(3)),
        ry: Number(clip((e.clientY - cell.top) / cell.height, 0.08, 0.92).toFixed(3)),
      });
    } else if (mode === 'size') {
      update(i, {
        box: [
          l,
          t,
          clip(r + dx, Math.min(1, l + 0.12), 1),
          clip(b + dy, Math.min(1, t + 0.12), 1),
        ],
      });
    } else {
      const mx = clip(dx, -l, 1 - r);
      const my = clip(dy, -t, 1 - b);
      update(i, { box: [l + mx, t + my, r + mx, b + my] });
    }
  };

  const ratio = (template.canvas_width || 1200) / (template.canvas_height || 1700);
  const defaultRx = readingOrder === 'rtl' ? 0.76 : 0.24;
  const focusRxPct = Math.round((focus.rx ?? defaultRx) * 100);
  const focusRyPct = Math.round((focus.ry ?? 0.2) * 100);

  return (
    <div className="studio-visual-editor-wrap">
      <div className="studio-canvas-topbar">
        <span
          className={`pill ${readingOrder === 'rtl' ? 'tone-info' : 'tone-ok'}`}
          data-testid="reading-order-badge"
        >
          {readingOrder === 'rtl' ? '右→左日漫序' : '左→右条漫序'}
        </span>
        <div className="studio-panel-focus-pills" role="tablist" aria-label="选择画布分格">
          {template.panels.map((pan, i) => {
            const hasImg = Boolean(slots[i]?.imageId);
            return (
              <button
                key={i}
                type="button"
                role="tab"
                aria-selected={i === index}
                className={`studio-panel-pill ${i === index ? 'active' : ''} ${hasImg ? 'filled' : ''}`}
                title={pan.label}
                onClick={() => select(i)}
              >
                #{i + 1}
              </button>
            );
          })}
        </div>
      </div>

      <div
        className="studio-layout-minimap editable-page"
        style={{
          aspectRatio: ratio,
          background,
          width: '100%',
          maxWidth: Math.max(210, Math.min(340, 440 * ratio)),
          marginInline: 'auto',
        }}
      >
        {template.panels.map((pan, i) => {
          const slot = slots[i] || {};
          const box = slot.box || pan.box;
          const [l, t, r, b] = box;
          const img =
            galleryImages.find(g => g.id === slot.imageId) ||
            assetCacheRef?.current?.get(slot.imageId);
          const imgSrc = slot.imageId ? resolveAssetThumbUrl(img, slot.imageId) : '';
          const x = (slot.rx ?? defaultRx) * 100;
          const y = (slot.ry ?? 0.2) * 100;
          const bStyle = slot.bubbleStyle || 'speech';

          return (
            <div
              key={i}
              role="button"
              tabIndex={0}
              aria-label={`分格 #${i + 1} ${pan.label}`}
              className={'studio-minimap-cell' + (i === index ? ' focused' : '')}
              style={{
                left: l * 100 + '%',
                top: t * 100 + '%',
                width: (r - l) * 100 + '%',
                height: (b - t) * 100 + '%',
                zIndex: slot.layer || (i === index ? 3 : 1),
              }}
              onClick={() => select(i)}
              onKeyDown={e => {
                if (e.key === 'Enter' || e.key === ' ') {
                  e.preventDefault();
                  select(i);
                }
              }}
              onPointerDown={e => start(e, i, box)}
              onPointerMove={move}
              onLostPointerCapture={() => {
                drag.current = null;
              }}
            >
              {imgSrc && (
                <img
                  draggable={false}
                  style={{ objectPosition: (slot.cropX ?? 50) + '% ' + (slot.cropY ?? 38) + '%' }}
                  src={img?.preview_url || imgSrc}
                  alt={pan.label}
                />
              )}
              <span className="studio-cell-index-tag">
                #{i + 1}
              </span>
              {slot.dialogue && (
                <b
                  data-tool="bubble"
                  className={`studio-canvas-bubble bubble-${bStyle}`}
                  title="拖拽移动对白气泡位置"
                  style={{
                    left: x + '%',
                    top: y + '%',
                    transform: 'translate(-' + x + '%,-' + y + '%)',
                    fontSize: Math.max(9.5, Math.min(16, (slot.fontSize || 24) * 0.45)),
                  }}
                >
                  {slot.dialogue}
                </b>
              )}
              <i data-tool="size" title="拖拽调整分格大小">
                <Maximize2 size={13} />
              </i>
            </div>
          );
        })}
      </div>

      <div className="studio-panel-inspector" aria-label="选中分格检视器">
        <div className="row between wrap" style={{ gap: 6 }}>
          <strong className="small">
            当前分格：#{index + 1} {activePanel.label}
          </strong>
          <div className="row wrap" style={{ gap: 4 }}>
            {panelCount > 1 && (
              <Button
                className="mini-btn"
                title={`将 #${index + 1} 与 #${swapTargetIndex + 1} 交换图片与气泡台词`}
                onClick={handleSwapAdjacent}
              >
                ⇄ 交换分格 (#{swapTargetIndex + 1})
              </Button>
            )}
            <IconButton
              icon={ArrowUpToLine}
              label="图层置顶"
              onClick={() =>
                update(index, { layer: Math.max(0, ...slots.map(x => x?.layer || 0)) + 1 })
              }
            />
            <IconButton
              icon={RotateCcw}
              label="复原分格位置与裁切"
              onClick={() =>
                update(index, {
                  box: undefined,
                  rx: undefined,
                  ry: undefined,
                  layer: 0,
                  cropX: 50,
                  cropY: 38,
                  fontSize: undefined,
                })
              }
            />
            {shot && onRedraw && (
              <Button className="mini-btn" disabled={!!busyMsg} onClick={() => onRedraw(shot)}>
                <RefreshCw size={13} />
                重绘此格
              </Button>
            )}
          </div>
        </div>

        <AssetThumbPicker
          compact
          mediaType="image"
          project={project}
          targetShotId={getShotKey(shot)}
          targetFrameKind="first"
          value={focus.imageId || ''}
          initialAssets={galleryImages}
          assetCacheRef={assetCacheRef}
          ariaLabel={`#${index + 1} 分格画面素材`}
          modalTitle={`选择 #${index + 1}（${activePanel.label}）画面素材`}
          placeholder="点击为当前分格挑选图库出图"
          onChange={nextId => update(index, { imageId: nextId })}
        />

        <div className="stack" style={{ gap: 6 }}>
          <div className="row between wrap" style={{ gap: 6 }}>
            <span className="small muted">本分格对白与气泡类型（支持多行自动换行）</span>
            <select
              aria-label="当前分格气泡类型"
              value={focus.bubbleStyle || 'speech'}
              onChange={e => update(index, { bubbleStyle: e.target.value })}
              className="studio-compact-select"
            >
              {EDITOR_BUBBLE_STYLES.map(([val, lbl]) => (
                <option key={val} value={val}>
                  {lbl}
                </option>
              ))}
            </select>
          </div>
          <textarea
            rows={2}
            aria-label="当前分格对白文字"
            value={focus.dialogue || ''}
            onChange={e => update(index, { dialogue: e.target.value })}
            placeholder="输入本分格对白或拟声词（回车可多行换行，留空不绘制气泡）…"
          />
        </div>

        <div className="studio-inspector-sliders">
          <div className="row between wrap" style={{ gap: 4 }}>
            <span className="small muted">气泡锚点快捷定位：</span>
            <div className="row wrap" style={{ gap: 4 }}>
              {BUBBLE_ANCHOR_PRESETS.map(([lbl, rx, ry]) => (
                <button
                  key={lbl}
                  type="button"
                  className="studio-anchor-chip"
                  onClick={() => update(index, { rx, ry })}
                >
                  {lbl}
                </button>
              ))}
            </div>
          </div>

          <label className="studio-slider-row small">
            <span>气泡水平</span>
            <input
              type="range"
              aria-label="气泡水平位置"
              min={8}
              max={92}
              value={focusRxPct}
              onChange={e => update(index, { rx: Number(e.target.value) / 100 })}
            />
            <em>{focusRxPct}%</em>
          </label>
          <label className="studio-slider-row small">
            <span>气泡垂直</span>
            <input
              type="range"
              aria-label="气泡垂直位置"
              min={8}
              max={92}
              value={focusRyPct}
              onChange={e => update(index, { ry: Number(e.target.value) / 100 })}
            />
            <em>{focusRyPct}%</em>
          </label>

          {[
            ['cropX', '水平裁切', 50, 0, 100, '%'],
            ['cropY', '垂直裁切', 38, 0, 100, '%'],
            ['fontSize', '气泡字号', 24, 12, 48, 'px'],
          ].map(([k, label, fallback, min, max, unit]) => (
            <label key={k} className="studio-slider-row small">
              <span>{label}</span>
              <input
                type="range"
                aria-label={label}
                min={min}
                max={max}
                value={focus[k] ?? fallback}
                onChange={e => update(index, { [k]: Number(e.target.value) })}
              />
              <em>
                {focus[k] ?? fallback}
                {unit}
              </em>
            </label>
          ))}
        </div>
      </div>
    </div>
  );
}
