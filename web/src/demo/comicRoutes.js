import { buildLocalStoryboard, STUDIO_PAGE_TEMPLATES } from '../creativeStudio.js';
import { makeDemoArtworkSvg } from '../demoData.js';

const base = '/api/studio/comics';
const records = state => state.comicJobs ??= [];

function plan(body, state) {
  const id = 'demo-comic-' + ++state.seq;
  let lines = String(body.script || '').split(/\r?\n/).map(s => s.trim()).filter(Boolean);
  const pages = [], chapters = [];
  const limit = Number(body.panels_per_page) || 4;
  const target = Number(body.target_pages || 0);
  if (!Number.isInteger(target) || target < 0 || target > 300 || !Number.isInteger(limit) || limit < 1 || limit > 5) {
    throw new Error('目标页数或分格数量无效');
  }
  if (target) {
    const blocks = [];
    let scenes = [], prefix = '';
    const collect = () => {
      if (scenes.length) blocks.push({ prefix, scenes, count: Math.ceil(scenes.length / limit) });
      scenes = [];
      prefix = '';
    };
    for (const line of lines) {
      if (/^(第[\d零〇一二三四五六七八九十百]+[话章回卷]|---+|第\d+页|P\d+)/i.test(line)) {
        collect();
        prefix = line;
      } else scenes.push(...(/[:：]/.test(line) ? [line] : line.split(/(?<=[。！？])(?![」”])/).filter(Boolean)));
    }
    collect();
    const min = blocks.reduce((n, b) => n + b.count, 0);
    if (!min || target < min) throw new Error('请填写有效剧情，至少需要 ' + min + ' 页');
    for (let n = min; n < target; n++) {
      const group = blocks.reduce((a,b) => b.scenes.length / b.count > a.scenes.length / a.count ? b : a);
      group.count++;
    }
    lines = [];
    for (const { scenes, count, prefix } of blocks) {
      if (prefix) lines.push(prefix);
      const length = Math.max(scenes.length, count * Math.min(3,limit));
      const expanded = [];
      scenes.forEach((line,i) => {
        const span = Math.floor((i+1)*length/scenes.length) - Math.floor(i*length/scenes.length);
        for (let j=0; j<span; j++) expanded.push(j === Math.floor(span/2) ? line :
          '画面：' + ['环境','动作','细节','反应'][expanded.length%4] + '，' + line.replace(/[：:].*$/, ''));
      });
      for (let i=0; i<count; i++) lines.push('---', ...expanded.slice(Math.floor(i*length/count), Math.floor((i+1)*length/count)));
    }
  }
  const ltr = body.reading_order === 'ltr';
  let group = [], chapter, label = body.chapter;
  function flush() {
    while (group.length) {
      if (!chapter || (body.pages_per_chapter && chapter.count >= body.pages_per_chapter)) {
        chapter = { label: label || '第' + (chapters.length + 1) + '话', start: pages.length, count: 0, book_id: '' };
        chapters.push(chapter);
        label = '';
      }
      let count = !target && !Number(body.panels_per_page) && group.length === 5 ? 5 : Math.min(group.length, limit);
      if (limit > 2 && count === limit && group.length === limit + 1) count--;
      const block = group.splice(0, count);
      const config = STUDIO_PAGE_TEMPLATES.find(p => p.id === ({ 3: 'manga-action-3', 4: 'manga-rtl-4', 5: 'manga-rtl-5' })[count]);
      const { shots } = buildLocalStoryboard({ ...body, script: block.join('\n'), pipeline: 'comic', shot_count: count });
      const panels = shots.map((shot, i) => {
        const [x, y, x2, y2] = config?.panels[i]?.box ||
          (count === 1 ? [0,0,1,1] : i ? [0,.56,1,1] : [0,0,1,.53]);
        const match = block[i].match(/^([^：:（）]{1,16})(?:（([^）]+)）)?[：:](.*)$/);
        const speaker = match && !['旁白', '场景', '动作', '画面', '音效'].includes(match[1]) ? match[1] : '';
        const visual = speaker ? (match[2] || speaker) : block[i].replace(/^(旁白|音效|画面)[：:]/, '').replace(/[「“].*?[」”]/g, '').trim() || block[i];
        const dialogue = shot.dialogue || (block[i].match(/^(?:旁白|音效)[:：](.*)$/)?.[1] || '');
        return {
          box: ltr ? [1-x2,y,1-x,y2] : [x,y,x2,y2], shot_type: shot.shot_type,
          characters: body.characters.filter(c => c.name && (visual.includes(c.name) ||
            (speaker === c.name && !/电话里|画外|声音从/.test(visual)))).map(c => c.name),
          speaker, dialogue, visual, scene: '', image_id: '',
          bubble_style: block[i].startsWith('旁白') ? 'narration' : 'speech', rx: ltr ? .26 : .74, ry: .19,
          width: shot.width, height: shot.height, font_size: x2-x < .6 ? 32 : 38,
        };
      });
      pages.push({ chapter_index: chapters.length - 1, number: ++chapter.count, panels,
        layout_name: ['','整页大图','上下两格','大景三格','叙事四格','对话五格'][count], image_id: '' });
    }
  }
  for (const line of lines) {
    if (/^第[\d零〇一二三四五六七八九十百]+[话章回卷]/.test(line)) {
      flush();
      label = line;
      chapter = null;
    } else if (/^(---+|第\d+页|P\d+)$/i.test(line)) flush();
    else if (target || /[:：]/.test(line)) group.push(line);
    else group.push(...line.split(/(?<=[。！？])(?![」”])/).filter(Boolean));
  }
  flush();
  if (!pages.length || pages.length > 300) throw new Error('请提供可拆分为 1 到 300 页的剧情');
  return { ...body, id, pages, chapters, title: body.title || body.project, status: 'draft', revision: 1,
    total_pages: pages.length, total_panels: pages.flatMap(p => p.panels).length, ready_pages: 0, ready_panels: 0 };
}

function saveItem(state, job, url, page) {
  const id = 'demo-panel-' + ++state.seq;
  state.gallery.unshift({
    id, filename: id + '.png', url, thumbnail_url: url, preview_url: url, project: job.project,
    media_type: 'image', width: page ? 1200 : 960, height: page ? 1700 : 960,
    created_at: new Date().toISOString(), tags: page ? ['漫画拼版'] : [], archive_status: 'saved',
    params: { studio_comic_id: job.id, mode: page ? 'studio_compose' : 'custom', prompt: job.title },
  });
  return id;
}

async function pageImage(job, page) {
  if (typeof document === 'undefined') return makeDemoArtworkSvg({ title: job.title, style: 'comic' });
  const canvas = document.createElement('canvas');
  canvas.width = 1200;
  canvas.height = 1700;
  const ctx = canvas.getContext('2d');
  ctx.fillStyle = 'white';
  ctx.fillRect(0, 0, 1200, 1700);
  ctx.lineWidth = 4;
  ctx.textAlign = 'center';
  ctx.textBaseline = 'middle';
  for (const p of page.panels) {
    const image = new Image();
    image.src = p.preview_url;
    await image.decode();
    const [x1, y1, x2, y2] = p.box;
    const x = 36 + 1128*x1, y = 36 + 1586*y1, w = (x2-x1)*1128, h = (y2-y1)*1586;
    const ratio = Math.min(image.width/w, image.height/h);
    ctx.drawImage(image, (image.width-w*ratio)/2, (image.height-h*ratio)/2, w*ratio, h*ratio, x, y, w, h);
    ctx.strokeRect(x,y,w,h);
    if (!p.dialogue) continue;
    ctx.font = p.font_size + 'px sans-serif';
    const bw = Math.min(ctx.measureText(p.dialogue).width + 48,w-16), bh = p.font_size*2.3;
    const bx = x + Math.max(8,Math.min(w-bw-8,w*p.rx-bw/2));
    const by = y + Math.max(8,Math.min(h-bh-8,h*p.ry-bh/2));
    ctx.fillStyle = 'white';
    ctx.beginPath();
    ctx.roundRect(bx,by,bw,bh,p.bubble_style === 'narration' ? 0 : 24);
    ctx.fill();
    ctx.stroke();
    ctx.fillStyle = 'black';
    ctx.fillText(p.dialogue, bx+bw/2, by+bh/2, bw-20);
  }
  return canvas.toDataURL('image/webp', .87);
}

function recount(job) {
  job.revision++;
  job.ready_panels = job.pages.flatMap(p => p.panels).filter(p => p.image_id).length;
  job.ready_pages = job.pages.filter(p => p.image_id).length;
}

function run(router, ctx, job, focus) {
  const { state, timers } = ctx;
  job.status = 'running';
  job.focus = focus || null;
  const runId = job.runId = (job.runId || 0) + 1;
  job.revision++;
  const sample = job.script.startsWith('旁白：黄昏，海边站台') && job.total_panels === 7;
  let serial = 0;
  function schedule() {
    const t = setTimeout(() => {
      timers.delete(t);
      if (job.status !== 'running' || job.runId !== runId) return;
      step().catch(e => { job.status = 'failed'; job.error = e.message; recount(job); });
    }, 360);
    timers.add(t);
  }
  async function step() {
    serial = 0;
    for (const [pi, page] of job.pages.entries()) {
      for (const [si, panel] of page.panels.entries()) {
        serial++;
        if (panel.image_id || (focus && (pi !== focus[0] || si !== focus[1]))) continue;
        job.current = { step: 'generate', page: pi, panel: si };
        panel.preview_url = sample ? state.baseUrl + 'demo/last-train-' + serial + '.webp' :
          makeDemoArtworkSvg({ title: panel.visual.slice(0, 16), style: 'comic', palette: 'twilight' });
        panel.image_id = saveItem(state, job, panel.preview_url, false);
        recount(job);
        schedule();
        return;
      }
      if (!page.image_id && page.panels.every(p => p.image_id)) {
        job.current = { step: 'compose', page: pi };
        const url = await pageImage(job, page);
        if (job.status !== 'running' || job.runId !== runId) return;
        page.preview_url = url;
        page.image_id = saveItem(state, job, url, true);
        recount(job);
      }
    }
    for (const chapter of job.chapters) {
      const page_ids = job.pages.slice(chapter.start, chapter.start + chapter.count).map(p => p.image_id);
      if (page_ids.some(id => !id)) continue;
      const path = '/api/manga' + (chapter.book_id ? '/' + chapter.book_id : '');
      const body = { page_ids, cover_id: page_ids[0], title: job.title, project: job.project, series: job.title,
        kind: job.kind, chapter_label: chapter.label, author: job.author, reading_mode: job.reading_order };
      const book = await router.dispatch(path, { method: chapter.book_id ? 'PATCH' : 'POST', body: JSON.stringify(body) },
        { state, timers, clone: ctx.clone });
      chapter.book_id = book.id;
    }
    job.status = job.chapters.every(c => c.book_id) && job.ready_pages === job.total_pages ? 'completed' : 'draft';
    job.current = null;
    job.focus = null;
    recount(job);
  }
  schedule();
}

export function registerComicDemoRoutes(router) {
  function find({ state, params }) {
    const job = records(state).find(item => item.id === params.id);
    if (!job) throw new Error('当前演示中没有这部作品');
    return job;
  }
  router.register('GET', base, ({ state }) => ({ items: records(state).map(({ id, project, kind, title, total_pages, status }) =>
    ({ id, project, kind, title, total_pages, status })) }));
  router.register('POST', base, ctx => {
    const job = plan({ characters: [], kind: 'comic', ...ctx.body }, ctx.state);
    records(ctx.state).unshift(job);
    if (ctx.body.start) run(router, ctx, job);
    return ctx.clone(job);
  });
  router.register('GET', base + '/:id', ctx => ctx.clone(find(ctx)));
  router.register('POST', base + '/:id/pause', ctx => {
    const job = find(ctx);
    job.status = 'paused';
    recount(job);
    return ctx.clone(job);
  });
  router.register('POST', base + '/:id/start', ctx => {
    const job = find(ctx);
    const { redraw } = ctx.body;
    if (redraw) {
      const page = job.pages[redraw[0]];
      page.image_id = '';
      page.panels[redraw[1]].image_id = '';
      recount(job);
    }
    run(router, ctx, job, redraw || (ctx.body.resume_focus ? job.focus : null));
    return ctx.clone(job);
  });
  router.register('PATCH', base + '/:id/panels/:pi/:si', ctx => {
    const job = find(ctx);
    const page = job.pages[ctx.params.pi];
    const panel = page.panels[ctx.params.si];
    const { revision, ...values } = ctx.body;
    if (revision !== job.revision) throw new Error('请刷新作品');
    if (['visual','scene','shot_type','characters'].some(k => k in values)) panel.image_id = '';
    Object.assign(panel, values);
    panel.preview_url = ctx.state.gallery.find(g => g.id === panel.image_id)?.preview_url;
    page.image_id = '';
    job.status = 'draft';
    recount(job);
    return ctx.clone(job);
  });
  router.register('DELETE', base + '/:id', ctx => {
    ctx.state.comicJobs = records(ctx.state).filter(j => j.id !== ctx.params.id);
    return { ok: true };
  });
}
