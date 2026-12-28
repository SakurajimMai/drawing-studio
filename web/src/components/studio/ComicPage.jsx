import React, { useState } from 'react';
import { Check, ChevronLeft, ChevronRight, Eye, EyeOff, ImagePlus, RotateCcw, Save, ScanLine } from 'lucide-react';
import { enc, IS_DEMO } from '../../api';
import { Button, Field, IconButton } from '../../ui';
import AssetThumbPicker from './AssetThumbPicker';
import { active } from './useComicJob';

function sheetRect([x1, y1, x2, y2]) {
  const x = 36 + x1 * 1128 + (x1 > 0 ? 4 : 0);
  const y = 36 + y1 * 1586 + (y1 > 0 ? 4 : 0);
  return {
    left: x / 12 + '%', top: y / 17 + '%',
    width: (36 + x2 * 1128 - (x2 < 1 ? 4 : 0) - x) / 12 + '%',
    height: (36 + y2 * 1586 - (y2 < 1 ? 4 : 0) - y) / 17 + '%',
  };
}

function Preview({ page, selected, panel, pick, dirty, hidden, shots }) {
  const composed = !!page.image_id && !dirty && !hidden;
  return <div className="comic-paper" aria-label="整页分镜预览">
    {composed && <img className="comic-finished" alt="合成页" src={page.preview_url || '/api/gallery/' + enc(page.image_id) + '/preview'} />}
    {page.panels.map((raw, i) => {
      const p = selected === i ? panel : raw;
      const label = shots.find(s => s.id === p.shot_type)?.label?.split(' ')[0] || '分格';
      const url = p.preview_url || (!IS_DEMO && p.image_id && '/api/gallery/' + enc(p.image_id) + '/thumbnail');
      return <button key={i} className="comic-cell" aria-label={'编辑第 ' + (i+1) + ' 格'}
        aria-pressed={selected === i} disabled={dirty && selected !== i} title={p.visual}
        onClick={() => pick(i)} style={sheetRect(p.box)}>
        {!composed && (url ? <img src={url} alt={p.visual} /> :
          <span className="comic-frame"><strong>{label}</strong><span>{p.visual}</span></span>)}
        {!composed && !hidden && p.dialogue && (
          <span className={'comic-dialog ' + p.bubble_style}
            style={{ left: p.rx * 100 + '%', top: p.ry * 100 + '%',
              transform: 'translate(-' + p.rx * 100 + '%, -' + p.ry * 100 + '%)', fontSize: p.font_size / 12 + 'cqw' }}>
            {p.dialogue}
          </span>
        )}
        <span className="comic-badge">{i+1}</span>
      </button>;
    })}
    {!composed && <small>· {String(page.number).padStart(2, '0')} ·</small>}
  </div>;
}

function CastReview({ job, pick, dirty }) {
  const [selected, setSelected] = useState('');
  const matches = job.characters.map(c => ({ ...c, panels: [] }));
  job.pages.forEach((page, pi) => page.panels.forEach((p, si) => {
    for (const c of matches) {
      if (p.characters.includes(c.name)) c.panels.push({ pi, si, panel: p });
    }
  }));
  const cast = matches.filter(c => c.panels.length);
  const actor = cast.find(c => c.name === selected) || cast[0];
  if (!actor) return null;
  return (
    <details className="comic-review">
      <summary>跨页角色核对 · {cast.length} 人</summary>
      <select aria-label="核对角色" value={actor.name} onChange={e => setSelected(e.target.value)}>
        {cast.map(c => <option value={c.name} key={c.name}>{c.name} · {c.panels.length} 格</option>)}
      </select>
      <div className="small muted">{[actor.appearance, actor.outfit, actor.lora_name || actor.lora_id].filter(Boolean).join(' · ') || '未设置外貌和服装'}</div>
      <div className="comic-contact-sheet">
        {actor.panels.map(({ pi, si, panel }) => {
          const src = panel.preview_url || (panel.image_id && '/api/gallery/' + enc(panel.image_id) + '/thumbnail');
          return <button type="button" key={pi + '-' + si} disabled={dirty}
            onClick={() => pick(pi, si)} title={panel.visual}>
            {src ? <img loading="lazy" src={src} alt={actor.name} /> : <span>待出图</span>}
            <small>第 {pi + 1} 页 · {si + 1} 格</small>
          </button>;
        })}
      </div>
    </details>
  );
}

export default function ComicPage({ job, studio, controller, dirty }) {
  const edit = dirty ? studio.comicDraft.panelEdit : null;
  const [position, setPosition] = useState(edit?.position || null);
  const changed = edit?.values || {};
  const [hidden, setHidden] = useState(false);
  const pi = position?.page ?? job.current?.page ?? 0;
  const si = position?.panel ?? job.current?.panel ?? 0;
  const page = job.pages[pi];
  const original = page.panels[si];
  const p = { ...original, ...changed };
  const chapter = job.chapters[page.chapter_index];
  const locked = controller.busy || active(job.status);
  const pick = (page, panel = 0) => setPosition({ page, panel });
  const setEdit = panelEdit => studio.setComicDraft(old => ({ ...old, panelEdit }));
  const reset = () => setEdit(null);
  function change(delta) {
    const next = { ...changed, ...delta };
    for (const key of Object.keys(next)) {
      if (JSON.stringify(next[key]) === JSON.stringify(original[key])) delete next[key];
    }
    setPosition({ page: pi, panel: si });
    setEdit(Object.keys(next).length ? {
      id: job.id, revision: job.revision, position: { page: pi, panel: si }, values: next,
    } : null);
  }
  const bind = key => ({ value: p[key], onChange: e => change({ [key]: e.target.value }) });
  const needsImage = ['scene', 'visual', 'shot_type', 'characters'].some(k => k in changed) && !changed.image_id;
  async function save() {
    if (await controller.edit(pi, si, changed)) reset();
  }
  return (
    <div className="comic-editor">
      <div className="comic-sheet">
        <div className="comic-page-nav">
          <IconButton icon={ChevronLeft} label="上一页" disabled={dirty || pi === 0} onClick={() => pick(pi - 1)} />
          <select aria-label="当前漫画页" disabled={dirty} value={pi} onChange={e => pick(Number(e.target.value))}>
            {job.pages.map((item, index) => (
              <option key={index} value={index}>
                {job.chapters[item.chapter_index].label} · P{String(item.number).padStart(2, '0')} · {item.layout_name}{item.image_id ? ' ✓' : ''}
              </option>
            ))}
          </select>
          <IconButton icon={ChevronRight} label="下一页" disabled={dirty || pi === job.pages.length-1} onClick={() => pick(pi+1)} />
          <IconButton icon={hidden ? EyeOff : Eye} label={hidden ? '显示对白' : '隐藏对白'}
            aria-pressed={hidden} onClick={() => setHidden(v => !v)} />
        </div>
        <Preview page={page} selected={si} panel={p} pick={i => pick(pi, i)} dirty={dirty} hidden={hidden} shots={studio.shotTypes} />
        <div className="row between wrap small muted">
          <span>{job.reading_order === 'rtl' ? '右起' : '左起'} · {pi+1} / {job.total_pages} 页</span>
          {active(job.status) && <Button className="mini-btn" primary={!position} onClick={() => setPosition(null)}>
            <ScanLine size={14} />跟随进度
          </Button>}
        </div>
      </div>
      <div className="comic-fields">
        <CastReview job={job} pick={pick} dirty={dirty} />
        <div className="comic-cell-nav" role="group" aria-label="选择分格">
          {page.panels.map((item, i) => <button key={i} type="button" disabled={dirty && i !== si}
            onClick={() => pick(pi, i)} aria-pressed={i === si}>
            {item.image_id && <Check size={13} />}第 {i+1} 格
          </button>)}
        </div>
        <fieldset className="comic-fields" disabled={locked}>
          <Field label="画面描述">
            <textarea {...bind('visual')} maxLength={1200} rows={2} />
          </Field>
          <div className="comic-pair">
            <Field label="景别"><select {...bind('shot_type')}>
              {studio.shotTypes.map(s => <option value={s.id} key={s.id}>{s.label}</option>)}
            </select></Field>
            <Field label="文字样式"><select {...bind('bubble_style')}>
              <option value="speech">普通对白</option><option value="narration">旁白方框</option>
              <option value="thought">内心独白</option><option value="shout">呐喊</option>
            </select></Field>
          </div>
          {job.characters.length > 0 && <div className="row wrap comic-role small">
            <span className="muted">出镜</span>
            {job.characters.map(c => <label key={c.name} title={c.appearance} className="row">
              <input type="checkbox" checked={p.characters.includes(c.name)} onChange={e => change({
                characters: e.target.checked ? [...p.characters,c.name] : p.characters.filter(n => n !== c.name),
              })} />{c.name}
            </label>)}
          </div>}
          <Field label={p.speaker ? p.speaker + '的对白' : '嵌字内容'} action={<small className="muted">{p.dialogue.length} / 36</small>}>
            <input {...bind('dialogue')} maxLength={36} placeholder="无对白" />
          </Field>
          <details>
            <summary>气泡位置与字号</summary>
            {[['rx', '水平'], ['ry', '垂直'], ['font_size', '字号']].map(([key, name]) => {
              const scale = key === 'font_size' ? 1 : 100;
              return <label className="comic-slider" key={key}>{name}
                <input type="range" aria-label={name} min={scale === 1 ? 16 : 8} max={scale === 1 ? 42 : 92}
                  value={Math.round(p[key]*scale)} onChange={e => change({ [key]: Number(e.target.value)/scale })} />
                <span>{Math.round(p[key]*scale)}{scale === 1 ? 'px' : '%'}</span>
              </label>;
            })}
          </details>
          <details>
            <summary>画面提示词 · {p.width} × {p.height}</summary>
            <textarea rows={3} {...bind('scene')} maxLength={1200} aria-label="画面提示词" placeholder="沿用画面描述" />
            {job.characters.filter(c => p.characters.includes(c.name)).map(c => (
              <div className="small muted" key={c.name}>
                { [c.name,c.appearance,c.outfit,c.lora_name].filter(Boolean).join(' · ') }
              </div>
            ))}
          </details>
          <AssetThumbPicker compact value={p.image_id} ariaLabel="分格图库图片"
            mediaType="image" project={job.project} initialAssets={studio.galleryImages}
            assetCacheRef={studio.assetCacheRef} disabled={locked} selectLabel="从图库选图"
            placeholder="未出图" onChange={image_id => change({ image_id })} />
        </fieldset>
        <div className="comic-actions">
          {dirty ? <>
            <small className="muted">{needsImage || !p.image_id ? '本格待出图' : '仅重新拼版'}</small>
            <IconButton icon={RotateCcw} label="撤销本格修改" disabled={controller.busy} onClick={reset} />
            <Button primary onClick={save} disabled={controller.busy || !p.visual.trim()}><Save size={15} />保存分格</Button>
          </> : <>
            <span className="muted small">{chapter.label} · {page.layout_name}</span>
            <Button disabled={locked} onClick={() => controller.start({ redraw: [pi, si] })}>
              {p.image_id ? <RotateCcw size={15} /> : <ImagePlus size={15} />}{p.image_id ? '仅重绘本格' : '仅生成本格'}
            </Button>
          </>}
        </div>
      </div>
    </div>
  );
}
