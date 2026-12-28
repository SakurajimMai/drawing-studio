import React, { useState } from 'react';
import { BookOpen, BookPlus, Download, Eye, Files, Library, Pause, Play, Plus,
  RefreshCw, Trash2, Users, Wand2 } from 'lucide-react';
import { Button, ErrorBox, Field, IconButton } from '../../ui';
import { IS_DEMO } from '../../api';
import useComicJob, { active, statusName } from './useComicJob';
import ComicPage from './ComicPage';
import './comicWorkshop.css';

const sample = "旁白：黄昏，海边站台上挂着一只老钟。「海岬站停运的第十年。」\n音效：候车室里，一部红色转盘电话突然响起。「铃铃……」\n爸爸（电话里，镜头对着荒草间的枕木）：阿澄，末班车到了。\n阿澄（接起红色听筒，望向窗外）：爸？铁轨早拆了呀。\n爸爸（声音从听筒传来，列车从云海间驶来）：抬头。\n阿澄的眼睛里映出一排亮起的车窗。\n爸爸（穿着旧制服，隔着驾驶室的窗笑）：爸这回没迟到吧？";

const sampleCast = [
  { name: '阿澄', appearance: 'adult woman, short navy bob, two gold hairpins, turquoise eyes', outfit: 'amber coat' },
  { name: '爸爸', appearance: 'senior train driver, grey sideburns', outfit: 'navy railway cap with a gold badge, navy uniform, red tie' },
];

function NewComic({ studio, controller, llmRuntime }) {
  const { comicDraft: draft, setComicDraft, characters, project, pipelineId } = studio;
  const [previous, setPrevious] = useState(null);
  const form = {
    title: studio.bookletTitle || '', author: studio.bookletAuthor || '', chapter: studio.chapter || '',
    script: studio.script || '', style_preset: pipelineId === 'doujinshi' ? 'doujin_b5' : 'webtoon_color',
    panels_per_page: 0, pages_per_chapter: 0, target_pages: 0, reading_order: 'rtl', use_llm: false,
    ...draft, project, kind: pipelineId, characters: draft.sampleCast ? sampleCast : characters,
  };
  const change = values => setComicDraft(old => ({ ...old, ...values }));
  const bind = key => ({ value: form[key], onChange: e => change({ [key]: e.target.value }) });
  const cast = form.characters.filter(c => c.name?.trim());
  const disabled = !form.script.trim() || !project.trim() || controller.busy;
  const create = start => controller.create({ ...form, target_pages: Number(form.target_pages),
    pages_per_chapter: Number(form.pages_per_chapter) }, start);
  return (
    <>
      <div className="comic-form">
        <div className="comic-fields">
          <Field label="作品标题"><input {...bind('title')} maxLength={100} placeholder={project} /></Field>
          <Field label="作者"><input {...bind('author')} maxLength={80} placeholder="选填" /></Field>
          <Field label="整篇剧情或逐格剧本" action={
            <Button className="mini-btn" onClick={() => {
              if (previous) {
                setComicDraft(previous);
                setPrevious(null);
                return;
              }
              setPrevious(draft);
              change({ title: '准点', script: sample, sampleCast: true, panels_per_page: 0, pages_per_chapter: 0, target_pages: 0 });
            }}><Files size={14} />{previous ? '恢复原稿' : '载入示例'}</Button>
          }>
            <textarea rows={9} {...bind('script')} placeholder="第1话 海岬站&#10;黄昏，海边站台响起一阵电话铃。&#10;阿澄（拿起听筒）：爸？" maxLength={100000} />
          </Field>
          <div className="row between wrap small muted">
            <span>{form.script.length.toLocaleString()} 字</span>
            <span>{studio.saveFailed ? '本机草稿未保存' : '已保存本机草稿'}</span>
          </div>
        </div>
        <div className="comic-fields">
          <div className="comic-pair">
          <Field label="全篇画风">
            <select {...bind('style_preset')}>
              <option value="webtoon_color">全彩漫画</option>
              <option value="manga_bw">黑白日漫 · 网点</option>
              <option value="doujin_b5">同人志 · B5 墨线</option>
            </select>
          </Field>
          <Field label="目标页数"><input type="number" min="0" max="300" {...bind('target_pages')} placeholder="自动"
            value={form.target_pages === 0 ? '' : form.target_pages} /></Field>
          </div>
          <div className="comic-pair">
            <Field label="阅读方向"><select {...bind('reading_order')}>
              <option value="rtl">右起阅读</option><option value="ltr">左起阅读</option>
            </select></Field>
            <Field label="每页格数"><select {...bind('panels_per_page')}>
              <option value="0">自动布局</option>
              {[1, 2, 3, 4, 5].map(n => <option value={n} key={n}>最多 {n} 格</option>)}
            </select></Field>
            <Field label="话名"><input {...bind('chapter')} placeholder="自动识别" maxLength={40} /></Field>
            <Field label="每话页数"><input type="number" min="0" max="300" {...bind('pages_per_chapter')} placeholder="自动"
              value={form.pages_per_chapter === 0 ? '' : form.pages_per_chapter} /></Field>
          </div>
          <div className="row between wrap comic-cast">
            <div><strong>固定角色 · {cast.length}</strong>
              <small className="muted">{cast.map(c => c.name).join('、') || '无固定角色'}</small>
            </div>
            {draft.sampleCast ? <Button className="mini-btn" onClick={() => change({ sampleCast: false })}>
              <Users size={15} />使用我的角色</Button> :
              <Button className="mini-btn" onClick={() => studio.setStage('cast')}><Users size={15} />角色设定</Button>}
          </div>
          <label className="row small">
            <input type="checkbox" checked={!!form.use_llm} onChange={e => change({ use_llm: e.target.checked })} />
            AI 导演拆镜
            <span className="muted">{llmRuntime?.state === 'ready' ? '已就绪' : '未就绪时使用本地规则'}</span>
          </label>
        </div>
      </div>
      <div className="comic-actions">
        <small className="muted">{!project.trim() ? '请填写归档项目' : IS_DEMO ? '演示数据 · 不消耗算力' : '独立分格生图 · 每格一项 GPU 任务'}</small>
        <Button disabled={disabled} onClick={() => create(false)}><Eye size={16} />预览分镜</Button>
        <Button primary disabled={disabled} onClick={() => create(true)}><Wand2 size={16} />一键制作并上架</Button>
      </div>
    </>
  );
}

function Progress({ job, controller, dirty }) {
  const [deleting, setDeleting] = useState(false);
  const running = active(job.status);
  const { step, page, panel } = job.current || {};
  const remaining = job.total_panels - job.ready_panels;
  const action = step === 'generate' ? '分格 ' + (panel + 1) :
    ({ compose: '合成整页', publish: '成册', direct: 'AI 拆镜' }[step] || '');
  const current = step ? ' · 第 ' + (page + 1) + ' 页 · ' + action : '';
  const percentage = Math.min(100, Math.round(100 * (job.task?.progress || 0)));
  const count = job.total_panels + job.total_pages;
  return <div className="comic-progress">
    <div className="row between wrap">
      <div className="comic-name"><strong>{job.title}</strong>
        <span className="muted small">{job.project} · {job.chapters.length} 话 · {job.total_pages} 页 · {job.total_panels} 格</span>
      </div>
      <div className="row wrap">
        {running ? (
          <Button disabled={controller.busy || job.status === 'pausing'} onClick={controller.pause}>
            <Pause size={16} />{job.status === 'pausing' ? '等待当前任务结束' : '暂停制作'}
          </Button>
        ) : job.status !== 'completed' && (
          <Button primary disabled={controller.busy || dirty} onClick={() => controller.start({ resume_focus: !!job.focus })}>
            {job.focus ? <><Play size={16} />继续本格</> : <>
            <Play size={16} />{remaining ? (job.status === 'draft' ? '制作并上架' : '继续制作') + ' · ' + remaining + ' 格' : '重新拼版并上架'}
            </>}
          </Button>
        )}
        {!running && <IconButton icon={Trash2} label="删除制作记录" disabled={controller.busy || dirty}
          onClick={() => setDeleting(true)} />}
      </div>
    </div>
    {deleting && !running && <div className="row wrap" role="alert">
      <span>删除《{job.title}》的制作记录？已归档的图片和书架漫画会保留。</span>
      <Button disabled={controller.busy} onClick={() => setDeleting(false)}>取消</Button>
      <Button disabled={controller.busy} onClick={controller.discard}><Trash2 size={15} />确认删除</Button>
    </div>}
    <progress value={job.ready_panels + job.ready_pages} max={count} aria-label="漫画制作进度" />
    <div className="row between wrap small" role="status">
      <span>{statusName[job.status]}{current}{percentage > 0 && running ? ' · ' + percentage + '%' : ''}</span>
      <span className="muted">出图 {job.ready_panels}/{job.total_panels}　拼版 {job.ready_pages}/{job.total_pages}</span>
    </div>
    <ErrorBox error={job.error} />
    {job.error && step === 'publish' && job.chapters[job.pages[page].chapter_index].book_id &&
      <Button disabled={controller.busy || dirty} onClick={() => controller.start({ new_edition: job.pages[page].chapter_index })}><BookPlus size={15} />另存新册</Button>}
    {job.warning && <div className="small comic-warning">{job.warning}</div>}
    {!!job.notes?.length && <details className="comic-warning small">
      <summary>角色设定提醒 · {job.notes.length} 项</summary>
      {job.notes.map(note => <div key={note}>{note}</div>)}
    </details>}
  </div>;
}

function Books({ job, controller, onClose, dirty }) {
  const read = bookId => {
    onClose?.();
    window.dispatchEvent(new CustomEvent('studio:open-manga', { detail: { bookId } }));
  };
  const published = job.chapters.filter(c => c.book_id);
  if (!published.length) return null;
  return <div className="comic-books">
    {published.map(c => (
      <div key={c.book_id} className="row between wrap">
        <strong><Library size={16} /> {c.label} · {c.count} 页</strong>
        <div className="row wrap">
          <Button disabled={controller.busy || active(job.status)} onClick={() => controller.exportCbz(c)}>
            <Download size={15} />CBZ
          </Button>
          <Button disabled={dirty} onClick={() => read(c.book_id)}><BookOpen size={16} />阅读</Button>
        </div>
      </div>
    ))}
  </div>;
}

export default function ComicWorkshop({ studio, onClose, llmRuntime, refreshProjects }) {
  const controller = useComicJob(studio, refreshProjects);
  const { job, jobs, id, busy, select, error, reload } = controller;
  const draft = studio.comicDraft.panelEdit;
  const dirty = !!job && draft?.id === job.id && draft.revision === job.revision;
  return (
    <section className="comic-workshop" aria-label="全自动多页漫画">
      <div className="comic-library">
        <select aria-label="多页作品" value={id} disabled={busy || dirty} onChange={e => select(e.target.value)}>
          <option value="">新建多页作品</option>
          {jobs.map(j => <option key={j.id} value={j.id}>
            {j.title} · {j.project} · {j.total_pages} 页 · {statusName[j.status]}
          </option>)}
        </select>
        <IconButton icon={RefreshCw} label="刷新制作记录" onClick={reload} disabled={busy || dirty} />
        {id && <Button disabled={busy || dirty} onClick={() => select('')}><Plus size={16} />新作品</Button>}
      </div>
      <ErrorBox error={error} />
      {!id && <NewComic studio={studio} controller={controller} llmRuntime={llmRuntime} />}
      {!!id && !job && !error && <span role="status">正在打开作品…</span>}
      {job && <React.Fragment key={job.id}>
        <Progress job={job} controller={controller} dirty={dirty} />
        <Books job={job} controller={controller} onClose={onClose} dirty={dirty} />
        <ComicPage job={job} studio={studio} controller={controller} dirty={dirty} />
      </React.Fragment>}
    </section>
  );
}
