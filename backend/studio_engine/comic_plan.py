"""Chapter planning and panel prompts for the multi-page comic workshop."""
from __future__ import annotations

import math
import re
import uuid

from ..gallery import normalize_project_name
from ..manga import MAX_MANGA_PAGES
from .blueprints import PAGE_TEMPLATES, SHOT_TYPES, STYLE_PRESETS
from .storyboard import (
    _extract_scene_cues, _infer_shot_type, _parse_script_lines, build_character_anchor_phrase,
    normalize_character_bible,
)

STYLES = ('webtoon_color', 'manga_bw', 'doujin_b5')
BUBBLES = ('speech', 'thought', 'narration', 'shout')
CHAPTER = re.compile(r'^(?:#{1,4}\s*)?(第\s*[零〇一二三四五六七八九十百千两\d]+\s*[话章回卷]|chapter\s+\d+)(?:[ ：:\-·　]+(.{1,32}))?$', re.I)
NEW_PAGE = re.compile(r'^(?:---+|(?:#{1,4}\s*)?(?:第\s*\d+\s*页|P\d+)\s*[:：]?)$', re.I)
CAPTION = re.compile(r'^(旁白|音效|独白|内心|画面|动作|场景)\s*[:：](.*)$')
OFFSCREEN = re.compile(r'画外|电话[里中]|声音从|镜头对着|未出镜|不出镜|旁白')
MAX_WORDS = 36


def _integer(value, name, low, high):
    if isinstance(value, bool) or not str(value).isdigit() or not low <= int(value) <= high:
        raise ValueError(f'{name}须为 {low} 到 {high} 的整数')
    return int(value)


def _sentences(text):
    """Keep speaker lines and punctuation inside quoted dialogue together."""
    if re.match(r'^[^：:\s]{1,60}[：:]', text):
        yield text
        return
    start = 0
    closing = ''
    for i, ch in enumerate(text):
        if closing:
            if ch == closing:
                closing = ''
                if i + 1 < len(text) and text[i+1] not in '。！？…，、.,!?':
                    yield text[start:i+1]
                    start = i + 1
            continue
        if ch in '“「"':
            closing = {'“': '”', '「': '」', '"': '"'}[ch]
        elif ch in '。！？；' or (ch in '.?!' and text[i+1:i+2].isspace()):
            if text[i+1:i+2] and text[i+1] in '。！？':
                continue
            yield text[start:i+1]
            start = i + 1
    if text[start:].strip():
        yield text[start:]


def _dialogue_chunks(text):
    while len(text) > MAX_WORDS:
        split = max((m.end() for m in re.finditer(r'[。！？…，；、,.!? ]', text[:MAX_WORDS])), default=0)
        end = split if split >= MAX_WORDS // 2 else MAX_WORDS
        yield text[:end]
        text = text[end:]
    yield text


def _beats(line):
    for raw in _sentences(line):
        text = raw.strip()
        parsed = _parse_script_lines(text)
        if not parsed:
            continue
        beat = parsed[0]
        speaker, action = beat['speaker'], beat['action_hint']
        caption = CAPTION.match(text)
        dialogue = beat['dialogue']
        style = 'speech'
        visual = text
        if caption:
            tag, content = caption.groups()
            visual = content.strip()
            speaker = ''
            if tag in ('旁白', '独白', '内心', '音效'):
                dialogue = dialogue or visual.strip('“”「」"')
                style = {'旁白': 'narration', '音效': 'speech'}.get(tag, 'thought')
        elif speaker:
            visual = action if OFFSCREEN.search(action) else speaker + (f'，{action}' if action else '说话')
        if dialogue:
            visual = re.sub(r'[“「"]([^”」"]+)[”」"]', '', visual).strip() or '场景特写'
            if style == 'speech' and '！' in dialogue and len(dialogue) <= 10:
                style = 'shout'
        if len(visual) > 1200:
            raise ValueError('单格画面描述过长，请用换行分隔场景')
        for fragment in _dialogue_chunks(dialogue):
            yield {'visual': visual, 'speaker': speaker, 'dialogue': fragment, 'bubble_style': style}


def _sections(script):
    label, pages = '', [[]]
    for raw in script.splitlines():
        line = raw.strip()
        if not line:
            continue
        heading = CHAPTER.match(line)
        if heading:
            if any(pages):
                yield label, [p for p in pages if p]
            label = ' '.join(x for x in heading.groups() if x)[:40]
            pages = [[]]
        elif NEW_PAGE.match(line):
            if pages[-1]:
                pages.append([])
        else:
            pages[-1].extend(_beats(line))
    if any(pages):
        yield label, [p for p in pages if p]


def _paginate(beats, density):
    # Balance the remainder over the last two pages, keeping all dialogue in order.
    count = len(beats)
    if not density and count == 5:
        yield beats
        return
    size = density or 4
    start = 0
    while start < count:
        remaining = count - start
        take = min(size, remaining)
        if remaining == size + 1 and size >= 3:
            take -= 1
        yield beats[start:start+take]
        start += take


def _target_groups(sections, target, density):
    """Distribute extra shots without crossing user-defined chapter or page breaks."""
    capacity = density or 4
    blocks = [(label, beats) for label, groups in sections for beats in groups]
    sizes = [math.ceil(len(beats) / capacity) for _, beats in blocks]
    if target < sum(sizes):
        raise ValueError(f'保留全部剧情和手动分页至少需要 {sum(sizes)} 页，请增大目标页数')
    for _ in range(target - sum(sizes)):
        idx = max(range(len(blocks)), key=lambda i: len(blocks[i][1]) / sizes[i])
        sizes[idx] += 1
    directions = [
        ('ws', '交代环境与光线'), ('ms', '人物动作与环境互动'), ('ecu', '关键细节特写'),
        ('cu', '停顿与反应'), ('low_angle', '动作转折'), ('ws', '环境余韵'),
    ]
    index = 0
    for label, groups in sections:
        result = []
        for beats in groups:
            count = sizes[index]
            index += 1
            total = max(len(beats), count * min(3, capacity))
            expanded = []
            for i, beat in enumerate(beats):
                span = (i+1)*total//len(beats) - i*total//len(beats)
                for j in range(span):
                    if j == span//2:
                        expanded.append(beat)
                    else:
                        shot, direction = directions[len(expanded) % len(directions)]
                        expanded.append({'visual': f"{direction}，{beat['visual']}"[:1200], 'speaker': '',
                                         'dialogue': '', 'bubble_style': 'speech', 'shot_type': shot})
            result.extend(expanded[i*total//count:(i+1)*total//count] for i in range(count))
        yield label, result


def _layout(n, rtl):
    if n <= 2:
        boxes = [[0, 0, 1, 1]] if n == 1 else [[0, 0, 1, .53], [0, .56, 1, 1]]
        return f'comic-{n}', ('整页大图' if n == 1 else '上下两格'), boxes
    key = {3: 'manga-action-3', 4: 'manga-rtl-4', 5: 'manga-rtl-5'}[n]
    template = next(t for t in PAGE_TEMPLATES if t['id'] == key)
    boxes = [p['box'][:] for p in template['panels']]
    if not rtl:
        boxes = [[round(1-x2, 5), y1, round(1-x1, 5), y2] for x1, y1, x2, y2 in boxes]
    return key, {3: '大景三格', 4: '叙事四格', 5: '对话五格'}[n], boxes


def _new_page(beats, job, number, chapter_index):
    rtl = job['reading_order'] == 'rtl'
    key, label, boxes = _layout(len(beats), rtl)
    panels = []
    for i, (beat, box) in enumerate(zip(beats, boxes)):
        x1, y1, x2, y2 = box
        ratio = 1128 * (x2-x1) / (1586 * (y2-y1))
        scale = math.sqrt(max(.5, min(2.25, ratio)))
        visual = beat['visual']
        names = [c['name'] for c in job['characters'] if c['name'] in visual]
        shot_type = beat.get('shot_type') or _infer_shot_type(i, len(beats), beat)
        panels.append({
            **beat, 'box': box, 'shot_type': shot_type, 'characters': names,
            'scene': '', 'width': round(32 * scale) * 32, 'height': round(32 / scale) * 32,
            'rx': .74 if rtl else .26, 'ry': .19, 'font_size': 32 if x2-x1 < .6 else 38,
            'image_id': '', 'task_id': '',
        })
    return {'number': number, 'chapter_index': chapter_index, 'layout': key,
            'layout_name': label, 'panels': panels, 'image_id': '', 'directed': False}


def plan_comic(body):
    script = str(body.get('script') or '').strip()
    if not script or len(script) > 100000:
        raise ValueError('请输入 1 到 100000 字的剧情或剧本')
    density = _integer(body.get('panels_per_page', 0), '每页格数', 0, 5)
    target = _integer(body.get('target_pages', 0), '目标页数', 0, MAX_MANGA_PAGES)
    per_chapter = _integer(body.get('pages_per_chapter', 0), '每话页数', 0, MAX_MANGA_PAGES)
    style = body.get('style_preset') or 'webtoon_color'
    direction = body.get('reading_order') or 'rtl'
    kind = body.get('kind') or 'comic'
    if style not in STYLES or direction not in ('rtl', 'ltr') or kind not in ('comic', 'doujinshi'):
        raise ValueError('不支持的漫画风格、阅读方向或作品类型')
    project = normalize_project_name(body.get('project')) or '漫画分镜集'
    cast = normalize_character_bible(body.get('characters'))
    if len({c['name'] for c in cast}) != len(cast):
        raise ValueError('角色名重复，请先在角色设定中区分同名角色')
    if isinstance(body.get('characters'), list) and len(body['characters']) > 16:
        raise ValueError('每部作品最多支持 16 个固定角色')
    title = str(body.get('title') or '').strip()[:100] or project
    job = {
        'id': uuid.uuid4().hex, 'project': project, 'title': title, 'kind': kind, 'script': script,
        'author': str(body.get('author') or '').strip()[:80],
        'style_preset': style, 'reading_order': direction, 'characters': cast,
        'panels_per_page': density, 'pages_per_chapter': per_chapter, 'target_pages': target,
        'use_llm': body.get('use_llm') is True, 'chapters': [], 'pages': [],
        'warning': '', 'error': '', 'status': 'draft', 'revision': 1, 'current': None,
    }
    chapters, pages = job['chapters'], job['pages']
    sections = list(_sections(script))
    if not sections:
        raise ValueError('没有可拆解的画面，请在章节标题后添加剧情')
    for label, blocks in (_target_groups(sections, target, density) if target else sections):
        chapter = None
        part = 0
        for block in blocks:
            for group in ([block] if target else _paginate(block, density)):
                if len(pages) >= MAX_MANGA_PAGES:
                    raise ValueError(f'单次创作最多 {MAX_MANGA_PAGES} 页，请按章节分批创作')
                if not chapter or (per_chapter and chapter['count'] >= per_chapter):
                    part += 1
                    base = label or str(body.get('chapter') or '').strip() or f'第{len(chapters)+1}话'
                    if part > 1 and (label or body.get('chapter')):
                        base = f'{base[:32]} · {part}'
                    chapter = {'label': base[:40], 'start': len(pages), 'count': 0,
                               'book_id': '', 'published_ids': []}
                    chapters.append(chapter)
                chapter['count'] += 1
                pages.append(_new_page(group, job, chapter['count'], len(chapters)-1))
    job['allow_generated_dialogue'] = not any(p['dialogue'] for page in pages for p in page['panels'])
    return job


def consistency_notes(job):
    cast = {c['name']: c for c in job['characters']}
    seen, speakers = set(), set()
    for page in job['pages']:
        for panel in page['panels']:
            seen.update(panel['characters'])
            if panel['speaker']:
                speakers.add(panel['speaker'])
    notes = []
    for name in sorted(speakers - cast.keys()):
        notes.append(f'「{name}」没有固定角色设定')
    for name in sorted(seen & cast.keys()):
        char = cast[name]
        if not any(char.get(k) for k in ('appearance', 'outfit', 'lora_id', 'trigger_words')):
            notes.append(f'「{name}」缺少外貌、服装或 LoRA')
    return notes


def panel_task(job, page_index, panel_index):
    panel = job['pages'][page_index]['panels'][panel_index]
    style = STYLE_PRESETS[job['style_preset']]
    wf = style['workflow_id']
    cast = [c for c in job['characters'] if c['name'] in panel['characters']]
    anchors = [build_character_anchor_phrase(c) or c['name'] for c in cast]
    loras = {c['lora_id']: {'id': c['lora_id'], 'name': c['lora_name'] or c['lora_id'],
                             'strength': c['lora_weight']} for c in cast if c['lora_id']}
    scene = panel['scene'] or panel['visual']
    cues = _extract_scene_cues(panel['visual'])
    if cues.startswith('expressive character acting'):
        cues = 'atmospheric lighting, detailed background'
    prompt = ', '.join([style['positive_prefix'], SHOT_TYPES[panel['shot_type']]['prompt_tag'],
                        *anchors, scene, cues, 'single illustration, clean composition, no lettering'])
    return {
        'workflow': wf, 'workflow_id': wf, 'mode': 'custom', 'project': job['project'],
        'studio_comic_id': job['id'], 'studio_frame': 'first',
        'studio_shot_id': f"{job['id']}-{page_index+1}-{panel_index+1}",
        'width': panel['width'], 'height': panel['height'], 'n': 1, 'batch_size': 1,
        'prompt': prompt, 'negative_prompt': style['negative'] + ', text, speech bubble, collage, multiple panels',
        'loras': list(loras.values()), 'seed': -1, 'steps': 28, 'cfg': 5.0,
        'sampler': 'euler_ancestral' if style['tone_mode'] == 'color' else 'dpmpp_2m',
        'scheduler': 'normal' if style['tone_mode'] == 'color' else 'karras',
    }
