"""Persistent page-by-page production using the existing task queue and bookshelf."""
from __future__ import annotations

import asyncio
import logging
import uuid

from ..manga import create_or_update_manga_book
from .blueprints import SHOT_TYPES, STYLE_PRESETS
from .comic_plan import BUBBLES, MAX_WORDS, _integer, panel_task
from .compositor import compose_page_from_paths
from .storyboard import breakdown_storyboard

TABLE = 'studio_comics'
BUSY = ('planning', 'running', 'pausing')
log = logging.getLogger(__name__)


def get_panel(job, page, index):
    if not 0 <= page < len(job['pages']) or not 0 <= index < len(job['pages'][page]['panels']):
        raise ValueError('找不到指定分格')
    return job['pages'][page]['panels'][index]


def edit_panel(db, job, page, index, data):
    panel = get_panel(job, page, index)
    updated = {**panel}
    for key, limit in [('visual', 1200), ('scene', 1200), ('dialogue', MAX_WORDS), ('speaker', 60)]:
        if key in data:
            value = str(data[key] or '').strip()
            if len(value) > limit or (not value and key == 'visual') or '\n' in value:
                raise ValueError(f'画面或台词不符合要求，最多 {limit} 字，不能换行')
            updated[key] = value
    if updated['visual'] != panel['visual'] and updated['scene'] == panel['scene']:
        updated['scene'] = ''
    for key, options in [('bubble_style', BUBBLES), ('shot_type', tuple(SHOT_TYPES))]:
        if key in data:
            if data[key] not in options:
                raise ValueError('无效的气泡或景别')
            updated[key] = data[key]
    for key in ('rx', 'ry'):
        if key in data:
            if type(data[key]) not in (float, int) or not .08 <= data[key] <= .92:
                raise ValueError('气泡位置超出画格')
            updated[key] = data[key]
    if 'font_size' in data:
        updated['font_size'] = _integer(data['font_size'], '字号', 16, 42)
    if 'characters' in data:
        names = data['characters']
        if not isinstance(names, list) or any(n not in [c['name'] for c in job['characters']] for n in names):
            raise ValueError('请从本作的固定角色中选择')
        updated['characters'] = list(dict.fromkeys(names))
    changed = any(updated[k] != panel[k] for k in ('visual', 'scene', 'shot_type', 'characters'))
    if changed:
        updated.update(image_id='', task_id='')
    if 'image_id' in data and (not changed or data['image_id'] != panel['image_id']):
        image_id = str(data['image_id'] or '')
        image = db.get('gallery', image_id) if image_id else None
        if image_id and (not image or image.get('media_type') == 'video'):
            raise ValueError('请从图库选择可用的图片')
        if image_id != panel['image_id']:
            updated.update(image_id=image_id, task_id='')
    if updated != panel:
        job['pages'][page]['image_id'] = ''
        panel.update(updated)
        job.update(status='draft', error='', current=None, focus=None)


async def direct_page(job, page, llm):
    index = job['chapters'][page['chapter_index']]['start'] + page['number'] - 1
    previous = job['pages'][index-1]['panels'][-1]['visual'] if index else ''
    following = job['pages'][index+1]['panels'][0]['visual'] if index+1 < len(job['pages']) else ''
    beats = '\n'.join(f"{p['visual']} {p['dialogue']}" for p in page['panels'])
    source = (
        f"全篇剧情节选：{job['script'][:1200]}\n"
        f"本页为第 {index+1}/{len(job['pages'])} 页。前页末镜：{previous[:160]}。下页首镜：{following[:160]}。\n"
        "只为本页依次设计以下镜头，保持出镜人物、环境、服装和动作连贯。"
        "按镜头一一输出，避免重复画面。台词限 36 个字，空景无人物。\n" + beats
    )
    try:
        result = await breakdown_storyboard({
            'pipeline': 'comic', 'script': source, 'characters': job['characters'], 'comic_page': True,
            'shot_count': len(page['panels']), 'style_preset': job['style_preset'], 'use_llm': True,
        }, llm_runtime=llm)
    except (TypeError, ValueError, KeyError):
        job['warning'] = 'AI 分镜格式异常，已保留本地分镜'
        return
    if not result['llm_used'] or len(result['shots']) != len(page['panels']):
        job['warning'] = result['note'] or 'AI 分镜数量不符，已保留本地分镜'
        return
    for panel, shot in zip(page['panels'], result['shots']):
        panel['scene'] = ' '.join((shot.get('scene_en') or shot['visual_summary']).split())[:1200]
        panel['shot_type'] = shot['shot_type']
        if job['allow_generated_dialogue'] and not panel['characters']:
            names = shot.get('declared_characters')
            if isinstance(names, list):
                panel['characters'] = [c['name'] for c in job['characters'] if c['name'] in names]
        # Preserve explicit lines, silent beats and the user's character bindings.
        if job['allow_generated_dialogue'] and not panel['dialogue'] and 0 < len(shot['dialogue']) <= MAX_WORDS:
            panel['dialogue'] = shot['dialogue']
            panel['speaker'] = shot['speaker']
            panel['bubble_style'] = shot['bubble_style']


async def compose_page(main, job, page):
    paths, bubbles = [], []
    ids = [p['image_id'] for p in page['panels']]
    for i, panel in enumerate(page['panels']):
        image = main.db.get('gallery', panel['image_id'])
        if not image or image.get('media_type') == 'video':
            raise ValueError(f'第 {i+1} 格的原图已丢失，请重新选图或重绘')
        paths.append(await main.gallery.ensure_local_file(image, trim=False))
        if panel['dialogue']:
            bubbles.append({'panel_index': i, 'text': panel['dialogue'], 'style': panel['bubble_style'],
                            'rx': panel['rx'], 'ry': panel['ry'], 'font_size': panel['font_size']})
    template = {'panels': [{'box': p['box']} for p in page['panels']], 'reading_order': job['reading_order'],
                'canvas_width': 1200, 'canvas_height': 1700}
    tone = STYLE_PRESETS[job['style_preset']]['tone_mode']
    number = page['number']
    try:
        png = await asyncio.to_thread(
            compose_page_from_paths, paths, template=template, tone_mode=tone,
            body={'gutter': 8, 'bubbles': bubbles, 'page_footer': f'·  {number:02}  ·'},
        )
    finally:
        if main.gallery.should_prune_local():
            main.gallery._schedule_trim()
    chapter = job['chapters'][page['chapter_index']]
    item = await main.gallery.archive(
        'studio-compose', png, f"comic_{job['id'][:8]}_{page['chapter_index']+1}_{number:03}.png",
        {'mode': 'studio_compose', 'workflow_id': 'compose-' + page['layout'],
         'template_id': page['layout'], 'chapter': chapter['label'], 'studio_comic_id': job['id'],
         'reading_order': job['reading_order'], 'tone_mode': tone, 'source_panel_ids': ids,
         'prompt': f"漫画拼版合成 · {page['layout_name']} · {number:02}"},
        parent_id=ids[0], project=job['project'], tags=['漫画拼版', '自动多页', tone], manga_only=True,
    )
    page['image_id'] = item['id']


def publish_chapter(db, job, chapter):
    pages = job['pages'][chapter['start']:chapter['start']+chapter['count']]
    ids = [p['image_id'] for p in pages]
    if not all(ids):
        return
    book_id = chapter['book_id']
    if book_id:
        book = db.get('manga_books', book_id)
        if not book:
            raise ValueError('原册已从书架删除，请选择另存新册')
        if book['page_ids'] == ids:
            chapter['published_ids'] = ids
            return
        if book['page_ids'] != chapter['published_ids'] or book.get('project') != job['project']:
            raise ValueError('书架页序或项目已被手动修改，请选择另存新册')
        payload = {'page_ids': ids}
        if book.get('cover_id') in book['page_ids']:
            payload['cover_id'] = ids[book['page_ids'].index(book['cover_id'])]
    else:
        title = job['title']
        if len(job['chapters']) > 1:
            title = f"{title[:56]} · {chapter['label']}"
        payload = {'title': title, 'series': job['title'], 'kind': job['kind'], 'author': job['author'],
                   'chapter_label': chapter['label'], 'project': job['project'], 'page_ids': ids,
                   'tags': ['自动多页'], 'reading_mode': job['reading_order'], 'hide_pages_in_gallery': True}
    saved = create_or_update_manga_book(payload, db=db, existing_id=book_id or None)
    chapter.update(book_id=saved['id'], published_ids=ids)


class ComicRuns:
    """Single writer per active job. A reserved task id survives server restarts."""

    def __init__(self, get_main, poll_interval=1.0):
        self.get_main = get_main
        self.poll_interval = poll_interval
        self.active = {}
        self.workers = {}

    def save(self, job):
        job['revision'] += 1
        saved = self.get_main().db.save(TABLE, job)
        job['updated_at'] = saved['updated_at']

    def restore(self):
        for job in self.get_main().db.list(TABLE):
            if job['status'] in BUSY:
                self.launch(job)

    def launch(self, job):
        key = job['id']
        if key in self.workers:
            raise ValueError('该作品正在制作中')
        self.active[key] = job
        self.workers[key] = asyncio.create_task(self._run(job), name=f'comic-{key}')

    async def close(self):
        workers = list(self.workers.values())
        for worker in workers:
            worker.cancel()
        await asyncio.gather(*workers, return_exceptions=True)
        self.active.clear()
        self.workers.clear()

    def pause(self, key):
        if key not in self.active:
            raise ValueError('该作品当前未运行')
        job = self.active[key]
        job['status'] = 'pausing'
        self.save(job)
        return job

    async def _generate(self, job, pi, si):
        main = self.get_main()
        panel = get_panel(job, pi, si)
        job['current'] = {'page': pi, 'panel': si, 'step': 'generate'}
        if not panel['task_id']:
            panel['task_id'] = uuid.uuid4().hex
            self.save(job)
            try:
                task = await main.tasks.submit(panel_task(job, pi, si), task_id=panel['task_id'])
            except Exception:
                if not main.db.get('tasks', panel['task_id']):
                    panel['task_id'] = ''
                raise
            if main.ext_manager is not None:
                await main.ext_manager.emit_hook('task_submitted', task)
        while True:
            task = main.db.get('tasks', panel['task_id'])
            if not task or task['status'] in ('failed', 'cancelled'):
                panel['task_id'] = ''
                raise ValueError((task or {}).get('error') or '分格任务中断或被取消，请重试')
            if task['status'] == 'completed':
                ids = [item.get('id') for item in task.get('results', []) if isinstance(item, dict)]
                for image_id in ids:
                    image = main.db.get('gallery', image_id)
                    if image and image.get('media_type') != 'video':
                        panel['image_id'] = image_id
                        self.save(job)
                        return
                panel['task_id'] = ''
                raise ValueError('分格任务没有可用的图片，请重试或替换素材')
            await asyncio.sleep(self.poll_interval)

    async def _produce(self, job):
        main = self.get_main()
        focus = job.get('focus')
        for pi, page in enumerate(job['pages']):
            if focus and focus[0] != pi:
                continue
            if job['status'] == 'pausing':
                return
            if job['use_llm'] and not page['directed']:
                job['current'] = {'page': pi, 'step': 'direct'}
                self.save(job)
                await direct_page(job, page, main.llm_runtime)
                page['directed'] = True
                self.save(job)
            if job['status'] == 'planning':
                continue
            if page['image_id'] and not main.db.get('gallery', page['image_id']):
                page['image_id'] = ''
            if not page['image_id']:
                for si, panel in enumerate(page['panels']):
                    if job['status'] == 'pausing':
                        return
                    if not panel['image_id'] and (not focus or focus[1] == si):
                        await self._generate(job, pi, si)
                if job['status'] == 'pausing':
                    return
                if not all(p['image_id'] for p in page['panels']):
                    continue
                job['current'] = {'page': pi, 'step': 'compose'}
                self.save(job)
                await compose_page(main, job, page)
                self.save(job)
            chapter = job['chapters'][page['chapter_index']]
            if job['status'] == 'pausing':
                return
            if focus or chapter['count'] == page['number']:
                job['current'] = {'page': pi, 'step': 'publish'}
                publish_chapter(main.db, job, chapter)
                self.save(job)

    async def _run(self, job):
        try:
            await self._produce(job)
            if job['status'] == 'pausing':
                job['status'] = 'paused'
            else:
                complete = all(p['image_id'] for p in job['pages']) and all(
                    c['published_ids'] == [p['image_id'] for p in job['pages'][c['start']:c['start']+c['count']]]
                    for c in job['chapters']
                )
                job.update(status='completed' if complete else 'draft', current=None, focus=None)
            self.save(job)
        except Exception as exc:
            job.update(status='failed', error=str(exc)[:500] or '制作失败，请检查分格和任务队列')
            self.save(job)
            log.warning('Comic production %s stopped: %s', job['id'], job['error'])
        finally:
            self.active.pop(job['id'], None)
            self.workers.pop(job['id'], None)
