import React, { useRef, useState } from 'react';
import { ArrowUpToLine, Maximize2, RotateCcw, RefreshCw } from 'lucide-react';
import { Button, IconButton } from '../../ui';
import { getComposableStoryShots } from '../../creativeStudio';

const clip = (v, min, max) => Math.max(min, Math.min(v, max));

export default function PageLayoutEditor({ activeTemplate: template, panelSlots: slots, onChangePanelSlots,
  assetCacheRef, readingOrder, background, shots, onRedraw, busyMsg }) {
  const [selection, select] = useState(0);
  const index = Math.min(selection, template.panels.length - 1);
  const focus = slots[index] || {};
  const shot = getComposableStoryShots(shots)[index];
  const drag = useRef(null);
  const update = (i, patch) => onChangePanelSlots(prev => prev.map((p, n) => n === i ? { ...p, ...patch } : p));
  const start = (e, i, box) => {
    e.currentTarget.setPointerCapture(e.pointerId);
    select(i);
    const rect = e.currentTarget.parentElement.getBoundingClientRect();
    drag.current = { i, box, rect, x: e.clientX, y: e.clientY, mode: e.target.closest('[data-tool]')?.dataset.tool };
  };
  const move = e => {
    if (!drag.current || !e.currentTarget.hasPointerCapture(e.pointerId)) return;
    const { i, box: [l, t, r, b], rect, x, y, mode } = drag.current;
    const dx = (e.clientX - x) / rect.width;
    const dy = (e.clientY - y) / rect.height;
    if (mode === 'bubble') {
      const cell = e.currentTarget.getBoundingClientRect();
      update(i, { rx: clip((e.clientX - cell.left) / cell.width, .08, .92),
        ry: clip((e.clientY - cell.top) / cell.height, .08, .92) });
    } else if (mode === 'size') {
      update(i, { box: [l, t, clip(r + dx, Math.min(1, l + .12), 1), clip(b + dy, Math.min(1, t + .12), 1)] });
    } else {
      const mx = clip(dx, -l, 1-r), my = clip(dy, -t, 1-b);
      update(i, { box: [l+mx, t+my, r+mx, b+my] });
    }
  };
  const ratio = (template.canvas_width || 1200) / (template.canvas_height || 1700);
  return <>
    <div className="studio-layout-minimap editable-page" style={{ aspectRatio: ratio, background,
      width: '100%', maxWidth: Math.max(170, 460 * ratio), marginInline: 'auto' }}>
      {template.panels.map((pan, i) => {
        const slot = slots[i] || {};
        const box = slot.box || pan.box;
        const [l,t,r,b] = box;
        const img = assetCacheRef.current.get(slot.imageId);
        const x = (slot.rx ?? (readingOrder === 'rtl' ? .76 : .24)) * 100;
        const y = (slot.ry ?? .2) * 100;
        return <div key={i} className={'studio-minimap-cell' + (i === index ? ' focused' : '')}
          style={{ left: l*100+'%', top: t*100+'%', width: (r-l)*100+'%', height: (b-t)*100+'%', zIndex: slot.layer || 0 }}
          onPointerDown={e => start(e, i, box)} onPointerMove={move} onLostPointerCapture={() => { drag.current = null; }}>
          {img && <img draggable={false} style={{ objectPosition: (slot.cropX ?? 50)+'% '+(slot.cropY ?? 38)+'%' }}
            src={img.preview_url || img.thumbnail_url} alt={pan.label} />}
          <span>#{i+1}</span>
          {slot.dialogue && <b data-tool="bubble" title="移动气泡" style={{ left: x+'%', top: y+'%',
            transform: 'translate(-'+x+'%,-'+y+'%)', fontSize: (slot.fontSize || 24)*.45 }}>{slot.dialogue}</b>}
          <i data-tool="size" title="调整分格大小"><Maximize2 size={14} /></i>
        </div>;
      })}
    </div>
    <div className="row wrap" style={{ gap: 6 }}>
      <select aria-label="编辑分格" style={{ maxWidth: '50%' }} value={index} onChange={e => select(Number(e.target.value))}>
        {template.panels.map((pan,i) => <option key={i} value={i}>{pan.label}</option>)}
      </select>
      <IconButton icon={ArrowUpToLine} label="图层置顶" onClick={() => update(index, {layer: Math.max(0, ...slots.map(x => x.layer || 0))+1})} />
      <IconButton icon={RotateCcw} label="复原分格" onClick={() => update(index, {box: undefined, rx: undefined, ry: undefined, layer: 0, cropX:50, cropY:38, fontSize:undefined})} />
      {shot && <Button disabled={!!busyMsg} onClick={() => onRedraw(shot)}><RefreshCw size={14}/>重绘此格</Button>}
    </div>
    {[['cropX','水平裁切',50],['cropY','垂直裁切',38],['fontSize','气泡字号',24]].map(([k,label,fallback]) =>
      <label key={k} className="row small">{label}
        <input type="range" style={{flex: 1, minWidth:0}} min={k==='fontSize'?12:0} max={k==='fontSize'?48:100}
          value={focus[k] ?? fallback} onChange={e => update(index, { [k]: Number(e.target.value) })}/>
        {focus[k] ?? fallback}{k==='fontSize'?'px':'%'}
      </label>)}
  </>;
}
