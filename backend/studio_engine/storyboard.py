"""Character Bible normalization, H3 17k+5 frame alignment, and 0-CU / LLM storyboard breakdown engine."""
from __future__ import annotations

import json
import math
import re

from ..civitai import normalize_trigger_words
from .blueprints import ASPECT_DIMENSIONS, SHOT_TYPES, STUDIO_BLUEPRINTS, STYLE_PRESETS


def align_h3_frames(seconds: float) -> tuple[int, float]:
    try:
        raw_sec = float(seconds) if seconds is not None else 5.0
    except (TypeError, ValueError):
        raw_sec = 5.0
    if not math.isfinite(raw_sec) or raw_sec <= 0:
        raw_sec = 5.0
    sec = max(1.0, min(30.0, raw_sec))
    frames = 5 + 17 * max(0, math.ceil((sec * 24.0 - 5.0) / 17.0 - 1e-9))
    return frames, round(frames / 24.0, 2)


def _parse_bool_flag(raw, default: bool) -> bool:
    if raw is None:
        return default
    if isinstance(raw, bool):
        return raw
    if isinstance(raw, str):
        low = raw.strip().lower()
        if low in {'0', 'false', 'no', 'off', ''}:
            return False
        if low in {'1', 'true', 'yes', 'on'}:
            return True
    return bool(raw)


def _extract_json_dict_array(content: str) -> list[dict] | None:
    decoder = json.JSONDecoder()
    for match in re.finditer(r'\[', content):
        try:
            parsed, _ = decoder.raw_decode(content, match.start())
        except json.JSONDecodeError:
            continue
        if isinstance(parsed, list):
            items = [x for x in parsed if isinstance(x, dict)]
            if items:
                return items
    return None


def normalize_character_bible(raw_characters) -> list[dict]:
    if not isinstance(raw_characters, list):
        return []
    out = []
    for idx, item in enumerate(raw_characters[:16]):
        if not isinstance(item, dict):
            continue
        name = str(item.get('name') or '').strip()
        if not name:
            continue
        raw_triggers = item.get('trigger_words')
        if isinstance(raw_triggers, str):
            raw_triggers = raw_triggers.replace('\n', ',')
        triggers = normalize_trigger_words(raw_triggers)
        lora_weight = item.get('lora_weight', 0.8)
        try:
            lora_weight = round(max(-2.0, min(2.0, float(lora_weight))), 2)
        except (TypeError, ValueError):
            lora_weight = 0.8
        out.append({
            'id': str(item.get('id') or f'char_{idx + 1}').strip(),
            'name': name[:40],
            'gender_tag': str(item.get('gender_tag') or '').strip()[:32],
            'appearance': str(item.get('appearance') or '').strip()[:240],
            'outfit': str(item.get('outfit') or '').strip()[:240],
            'trigger_words': triggers[:12],
            'lora_id': str(item.get('lora_id') or '').strip(),
            'lora_name': str(item.get('lora_name') or '').strip(),
            'lora_weight': lora_weight,
        })
    return out


def build_character_anchor_phrase(char: dict) -> str:
    parts = []
    for item in char.get('trigger_words') or []:
        if item and item not in parts:
            parts.append(item)
    if char.get('gender_tag'):
        parts.append(char['gender_tag'])
    if char.get('appearance'):
        parts.append(char['appearance'])
    if char.get('outfit'):
        parts.append(char['outfit'])
    return ', '.join(p.strip(', ') for p in parts if p.strip(', '))


def _parse_script_lines(script: str) -> list[dict]:
    text = str(script or '').strip()
    if not text:
        return []
    raw_lines = [ln.strip() for ln in re.split(r'[\r\n]+', text) if ln.strip()]
    beats = []
    dialogue_re = re.compile(
        r'^(?:[-*•]|\d+[\.、)]\s*)?([^\s:：()（）]{1,16})(?:[（(]([^）)]{1,40})[）)])?\s*[:：]\s*[“"「]?(.+?)[”"」]?$'
    )
    inline_quote_re = re.compile(r'[“"「]([^”"」]{1,120})[”"」]')

    for ln in raw_lines:
        clean_ln = re.sub(
            r'^(?:#{1,4}\s*)?(?:第\s*\d+\s*[镜格幕场]|Shot\s*\d+|Panel\s*\d+)\s*[:：\-—]?\s*',
            '',
            ln,
            flags=re.I,
        ).strip()
        if not clean_ln:
            continue
        m = dialogue_re.match(clean_ln)
        if m and m.group(1).lower() not in {
            '场景', '画面', '动作', '旁白', '音效', 'scene', 'action', 'audio', 'bgm',
        }:
            speaker = m.group(1).strip()
            stage_dir = (m.group(2) or '').strip()
            spoken = m.group(3).strip()
            visual = f'{speaker}{f"（{stage_dir}）" if stage_dir else ""}说话：{spoken}'
            beats.append({
                'visual': visual,
                'speaker': speaker,
                'action_hint': stage_dir,
                'dialogue': spoken,
            })
        else:
            qm = inline_quote_re.search(clean_ln)
            beats.append({
                'visual': clean_ln,
                'speaker': '',
                'action_hint': '',
                'dialogue': qm.group(1).strip() if qm else '',
            })
    return beats


def _fit_beats_to_count(beats: list[dict], target_count: int) -> list[dict]:
    if not beats:
        beats = [
            {'visual': '开场建立环境与主角登场，光影奠定全篇基调', 'speaker': '', 'dialogue': ''},
            {'visual': '角色走入核心场景，神态专注，发现关键线索或对手', 'speaker': '', 'dialogue': '终于等到这一刻了。'},
            {'visual': '近景情绪骤然升温，眼神特写与戏剧冲突爆发', 'speaker': '', 'dialogue': '退后，这里交给我！'},
            {'visual': '高潮动作定格与余韵留白，留下悬念钩子', 'speaker': '', 'dialogue': ''},
        ]
    if len(beats) == target_count:
        return beats
    if len(beats) > target_count:
        if target_count == 1:
            return [beats[0]]
        grouped = []
        for i in range(target_count):
            start = int(round(i * len(beats) / target_count))
            end = max(start + 1, int(round((i + 1) * len(beats) / target_count)))
            chunk = beats[start:end]
            grouped.append({
                'visual': '；'.join(b['visual'] for b in chunk),
                'speaker': next((b['speaker'] for b in chunk if b.get('speaker')), ''),
                'action_hint': next((b.get('action_hint', '') for b in chunk if b.get('action_hint')), ''),
                'dialogue': ' / '.join(b['dialogue'] for b in chunk if b.get('dialogue'))[:120],
            })
        return grouped
    stages = [
        '远景建立空间氛围与人物站位',
        '中景推进动作细节与人物互动',
        '近景捕捉面部微表情与眼神变化',
        '特写关键道具或手部受力张力',
        '低角度戏剧高潮爆发与光影对比',
        '尾声定格留白与情绪余韵',
    ]
    expanded = list(beats)
    idx = 0
    while len(expanded) < target_count:
        base = beats[min(len(beats) - 1, idx % len(beats))]
        stage_note = stages[len(expanded) % len(stages)]
        expanded.append({
            'visual': f"{base['visual']}（{stage_note}）",
            'speaker': base.get('speaker', ''),
            'action_hint': stage_note,
            'dialogue': '',
        })
        idx += 1
    return expanded[:target_count]


def _infer_shot_type(idx: int, total: int, beat: dict) -> str:
    vis = (beat.get('visual') or '') + ' ' + (beat.get('action_hint') or '')
    if any(k in vis for k in ('瞳孔', '指尖', '火漆', '芯片', '刀锋', '极特写', '局部')):
        return 'ecu'
    if any(k in vis for k in ('俯瞰', '天台', '整座', '全景', '街道', '书店', '远景')) or idx == 0:
        return 'ws'
    if any(k in vis for k in ('拔刀', '腾起', '爆发', '斩断', '仰拍', '冲刺')):
        return 'low_angle'
    if any(k in vis for k in ('对视', '并肩', '两人', '走来')) and beat.get('dialogue'):
        return 'ots'
    if beat.get('dialogue') or any(k in vis for k in ('侧过头', '微笑', '微怔', '神态', '表情', '抬头')):
        return 'cu' if idx % 2 == 0 else 'ms'
    if idx == total - 1:
        return 'cu'
    return ('ws', 'ms', 'cu', 'low_angle')[idx % 4]


def _match_characters_for_beat(beat: dict, characters: list[dict], idx: int) -> list[dict]:
    if not characters:
        return []
    haystack = f"{beat.get('speaker', '')} {beat.get('visual', '')} {beat.get('dialogue', '')}"
    matched = [c for c in characters if c['name'] and c['name'] in haystack]
    if matched:
        return matched[:3]
    return [characters[idx % min(2, len(characters))]]


def _extract_scene_cues(visual_text: str) -> str:
    cues = []
    keyword_map = (
        (('雨夜', '冒雨', '雨水', '雨伞'), 'rainy night atmosphere, glistening wet reflections'),
        (('霓虹', '赛博', '天台'), 'cyberpunk neon city skyline, glowing signage'),
        (('书店', '手稿', '橡木', '窗帘'), 'cozy vintage second-floor bookstore, warm sunlit dust motes, wooden desk with manuscripts'),
        (('斜阳', '黄昏', '夕阳', '晚风'), 'warm golden hour sunset light streaming through window'),
        (('刀', '剑', '斩断', '银弧'), 'gleaming katana blade arc, dynamic motion energy'),
        (('符文', '火漆', '烛火', '黑暗'), 'dramatic candlelight chiaroscuro, glowing crimson arcane runes'),
        (('微笑', '温柔'), 'gentle warm smile, soft expressive eyes'),
        (('惊讶', '微怔', '收缩'), 'wide surprised eyes, tense emotional expression'),
    )
    for zh_keys, en_tag in keyword_map:
        if any(k in visual_text for k in zh_keys):
            cues.append(en_tag)
    if not cues:
        cues.append('expressive character acting, atmospheric lighting, detailed background')
    return ', '.join(cues)


def _effective_pipeline_mode(pipeline: str, bp_spec: dict) -> str:
    if pipeline in {'comic', 'doujinshi', 'short_drama'}:
        return pipeline
    mode = str(bp_spec.get('mode') or '').strip().lower()
    return mode if mode in {'comic', 'doujinshi', 'short_drama'} else 'comic'


def _finalize_shots(
    raw_shots: list[dict],
    *,
    pipeline: str,
    bp_spec: dict,
    characters: list[dict],
    style_id: str,
    aspect: str,
    include_booklet_structure: bool = True,
) -> list[dict]:
    eff_mode = _effective_pipeline_mode(pipeline, bp_spec)
    fallback_style = (
        bp_spec.get('default_style')
        or ('drama_cinematic' if eff_mode == 'short_drama' else 'doujin_b5' if eff_mode == 'doujinshi' else 'webtoon_color')
    )
    style = STYLE_PRESETS.get(style_id) or STYLE_PRESETS.get(fallback_style) or STYLE_PRESETS['webtoon_color']
    bp_default_wf = (
        (bp_spec.get('recommended_workflows') or [None])[0]
        if not bp_spec.get('builtin', True) and not style_id
        else None
    )
    base_w, base_h = ASPECT_DIMENSIONS.get(
        aspect, ASPECT_DIMENSIONS['9:16' if eff_mode == 'short_drama' else '2:3']
    )
    char_by_name = {c['name']: c for c in characters}

    shots = []
    if eff_mode == 'doujinshi' and include_booklet_structure:
        lead_chars = characters[:2]
        char_anchor = '; '.join(build_character_anchor_phrase(c) for c in lead_chars if build_character_anchor_phrase(c))
        if not char_anchor:
            char_anchor = '1girl, expressive anime protagonist, detailed signature outfit'
        lead_loras = [
            {'id': c['lora_id'], 'name': c['lora_name'] or c['lora_id'], 'strength': c['lora_weight']}
            for c in lead_chars
            if c.get('lora_id')
        ]
        shots.append({
            'index': 1,
            'title': '设定页 · 角色三视图与表情差分',
            'role': 'char_sheet',
            'shot_type': 'fs',
            'shot_type_label': SHOT_TYPES['fs']['label'],
            'character_names': [c['name'] for c in lead_chars],
            'speaker': '',
            'dialogue': '',
            'bubble_style': 'narration',
            'visual_summary': f"主角定妆设定卡（{' / '.join(c['name'] for c in lead_chars) or '主角'}）：正视图、侧视图、背视图 + 三组面部表情特写",
            'prompt': (
                f"character reference sheet, multiple views, full body turnaround, front view, side view, back view, "
                f"three facial expression insets (gentle smile, serious gaze, blush), {char_anchor}, "
                f"clean neutral light grey studio background, flat model sheet lighting, crisp anime lineart, masterpiece, best quality"
            ),
            'negative_prompt': 'complex background, dramatic shadows, perspective distortion, cropped legs, worst quality, low quality, bad anatomy, extra fingers, watermark',
            'last_frame_prompt': '',
            'video_prompt': '',
            'duration_seconds': 5,
            'h3_frames': 124,
            'recommended_workflow_id': 'doujin-char-turnaround',
            'width': 1344,
            'height': 896,
            'loras': lead_loras,
        })
        shots.append({
            'index': 2,
            'title': 'P01 · 同人志 B5 印刷主视觉封面',
            'role': 'cover',
            'shot_type': 'low_angle',
            'shot_type_label': SHOT_TYPES['low_angle']['label'],
            'character_names': [c['name'] for c in lead_chars],
            'speaker': '',
            'dialogue': '',
            'bubble_style': 'narration',
            'visual_summary': '同人志 B5 彩色主视觉封面：主角中心构图，顶部预留刊名书法/标题负空间，商业厚涂光影',
            'prompt': (
                f"B5 doujinshi book cover key visual illustration, {char_anchor}, dramatic three-quarter hero pose, "
                f"lush painterly gouache and crisp ink linework, volumetric rim lighting, clean negative space at upper top for book title masthead, masterpiece, best quality"
            ),
            'negative_prompt': 'monochrome, greyscale, lowres, blurry, bad anatomy, extra fingers, photorealistic, 3d render, watermark',
            'last_frame_prompt': '',
            'video_prompt': '',
            'duration_seconds': 5,
            'h3_frames': 124,
            'recommended_workflow_id': 'doujin-cover-cg',
            'width': 896,
            'height': 1280,
            'loras': lead_loras,
        })

    offset = len(shots)
    total_story = max(1, len(raw_shots))
    for i, item in enumerate(raw_shots):
        st_key = str(item.get('shot_type') or '').strip().lower()
        if st_key not in SHOT_TYPES:
            st_key = _infer_shot_type(i, total_story, item)
        st_meta = SHOT_TYPES[st_key]

        explicit_names = item.get('character_names')
        if isinstance(explicit_names, list) and explicit_names:
            matched_chars = [char_by_name[n] for n in explicit_names if n in char_by_name]
        else:
            matched_chars = _match_characters_for_beat(item, characters, i)

        anchors = [build_character_anchor_phrase(c) for c in matched_chars if build_character_anchor_phrase(c)]
        anchor_text = ', '.join(anchors) if anchors else '1girl, expressive anime protagonist, consistent facial features'
        shot_loras = []
        seen_lids = set()
        for c in matched_chars:
            lid = c.get('lora_id')
            if lid and lid not in seen_lids:
                seen_lids.add(lid)
                shot_loras.append({'id': lid, 'name': c.get('lora_name') or lid, 'strength': c.get('lora_weight', 0.8)})

        vis_zh = str(item.get('visual_summary') or item.get('visual') or '').strip()
        dialogue = str(item.get('dialogue') or '').strip()
        speaker = str(item.get('speaker') or (matched_chars[0]['name'] if matched_chars and dialogue else '')).strip()
        scene_en = str(item.get('scene_en') or '').strip() or _extract_scene_cues(vis_zh)

        is_climax_cg = eff_mode == 'doujinshi' and total_story >= 3 and i == total_story - 1
        if is_climax_cg:
            wf_id = 'doujin-cover-cg'
            role = 'spread_cg'
            pos_prefix = 'full-color climax CG illustration, lush painterly lighting, emotional peak'
            neg_prompt = 'monochrome, greyscale, lowres, blurry, bad anatomy, extra fingers, watermark'
            w, h = 1280, 896
        elif len(matched_chars) >= 2 and eff_mode in ('comic', 'doujinshi') and style_id != 'moss_multipanel' and not bp_default_wf:
            wf_id = 'comic-illustrious-regional'
            role = 'dual_panel'
            pos_prefix = style['positive_prefix']
            neg_prompt = style['negative']
            w, h = base_w, base_h
        else:
            wf_id = bp_default_wf or style['workflow_id']
            role = 'shot' if eff_mode == 'short_drama' else 'page' if eff_mode == 'doujinshi' else 'panel'
            pos_prefix = bp_spec.get('positive_prefix') or style['positive_prefix']
            neg_prompt = bp_spec.get('negative_prompt') or style['negative']
            w, h = base_w, base_h

        raw_custom_prompt = str(item.get('prompt') or '').strip()
        if raw_custom_prompt:
            final_prompt = raw_custom_prompt
            for a in anchors:
                if a and a.lower() not in final_prompt.lower():
                    final_prompt = f"{a}, {final_prompt}"
        else:
            final_prompt = f"{pos_prefix}, {st_meta['prompt_tag']}, {anchor_text}, {scene_en}, masterpiece, best quality"

        default_dur = 8.0 if i == total_story - 1 else 5.0
        raw_dur = item.get('duration_seconds')
        dur_sec = default_dur
        if raw_dur not in (None, '') and not isinstance(raw_dur, bool):
            try:
                dur_sec = float(raw_dur)
            except (TypeError, ValueError):
                m_dur = re.match(r'^\s*([+-]?\d+(?:\.\d+)?)', str(raw_dur))
                dur_sec = float(m_dur.group(1)) if m_dur else default_dur
            if not math.isfinite(dur_sec) or dur_sec <= 0:
                dur_sec = default_dur
        h3_frames, actual_sec = align_h3_frames(dur_sec)

        last_frame_prompt = ''
        video_prompt = ''
        if eff_mode == 'short_drama':
            last_frame_prompt = str(item.get('last_frame_prompt') or '').strip() or (
                f"{pos_prefix}, {st_meta['prompt_tag']}, {anchor_text}, {scene_en}, "
                f"completed action pose and shifted emotional gaze at end of shot, consistent lighting, masterpiece, best quality"
            )
            audio_cue = (
                f'Audio: clear emotional voice speaking "{dialogue}", subtle cinematic ambient background sound.'
                if dialogue
                else 'Audio: natural atmospheric ambient sound matching the environment, subtle foley, no background music.'
            )
            video_prompt = str(item.get('video_prompt') or '').strip() or (
                f"One continuous unbroken single-take shot, no cuts, no scene transitions. "
                f"{st_meta['motion_tag'].capitalize()}, natural hair and cloth physics, "
                f"smoothly bridging from opening posture to ending reaction ({vis_zh[:60]}).\n{audio_cue}"
            )

        bubble_style = str(item.get('bubble_style') or '').strip()
        if bubble_style not in ('speech', 'thought', 'shout', 'narration'):
            if not dialogue:
                bubble_style = 'narration'
            elif '！' in dialogue or '!' in dialogue:
                bubble_style = 'shout'
            elif any(k in vis_zh for k in ('心想', '独白', '内心')):
                bubble_style = 'thought'
            else:
                bubble_style = 'speech'

        idx_num = offset + i + 1
        page_num = (i + 2) if (eff_mode == 'doujinshi' and include_booklet_structure) else (i + 1)
        doujin_page_kind = (
            '高潮全彩跨页 CG'
            if is_climax_cg
            else ('全彩本篇内页' if style.get('tone_mode') == 'color' else '黑白本篇内页')
        )
        title_prefix = (
            f'第 {i + 1} 镜'
            if eff_mode == 'short_drama'
            else f'P{page_num:02d} · {doujin_page_kind}'
            if eff_mode == 'doujinshi'
            else f'第 {i + 1} 格'
        )
        region_left = build_character_anchor_phrase(matched_chars[0]) + f', {scene_en}' if len(matched_chars) >= 2 else ''
        region_right = build_character_anchor_phrase(matched_chars[1]) + f', {scene_en}' if len(matched_chars) >= 2 else ''

        shots.append({
            'index': idx_num,
            'title': f'{title_prefix} · {st_meta["label"].split(" ")[0]}',
            'role': role,
            'shot_type': st_key,
            'shot_type_label': st_meta['label'],
            'character_names': [c['name'] for c in matched_chars],
            'speaker': speaker,
            'dialogue': dialogue,
            'bubble_style': bubble_style,
            'visual_summary': vis_zh,
            'prompt': final_prompt,
            'negative_prompt': neg_prompt,
            'region_left_prompt': region_left,
            'region_right_prompt': region_right,
            'last_frame_prompt': last_frame_prompt,
            'video_prompt': video_prompt,
            'duration_seconds': dur_sec,
            'actual_duration_seconds': actual_sec,
            'h3_frames': h3_frames,
            'recommended_workflow_id': wf_id,
            'width': w,
            'height': h,
            'loras': shot_loras,
        })
    return shots


async def breakdown_storyboard(
    body: dict,
    *,
    llm_runtime=None,
) -> dict:
    raw_pipeline = str(body.get('pipeline') or 'comic').strip()
    pipeline = raw_pipeline if raw_pipeline in STUDIO_BLUEPRINTS else raw_pipeline.lower()
    if pipeline not in STUDIO_BLUEPRINTS:
        allowed = '、'.join(STUDIO_BLUEPRINTS.keys())
        raise ValueError(f'pipeline 仅支持 {allowed}')
    bp_spec = STUDIO_BLUEPRINTS[pipeline]
    eff_mode = _effective_pipeline_mode(pipeline, bp_spec)

    raw_sc = body.get('shot_count')
    if raw_sc in (None, ''):
        shot_count = 4
    elif isinstance(raw_sc, bool):
        raise ValueError('shot_count 须为 1..16 的整数')
    else:
        try:
            shot_count = int(raw_sc)
        except (TypeError, ValueError) as exc:
            raise ValueError('shot_count 须为 1..16 的整数') from exc
    if shot_count < 1 or shot_count > 16:
        raise ValueError('shot_count 须在 1 到 16 之间')

    default_aspect = bp_spec.get('default_aspect') or ('9:16' if eff_mode == 'short_drama' else '2:3')
    aspect = str(body.get('aspect') or default_aspect).strip()
    if aspect not in ASPECT_DIMENSIONS:
        aspect = default_aspect

    style_id = str(body.get('style_preset') or '').strip()
    characters = normalize_character_bible(body.get('characters'))
    script = str(body.get('script') or '').strip()
    include_booklet = _parse_bool_flag(body.get('include_booklet_structure'), eff_mode == 'doujinshi')
    use_llm = _parse_bool_flag(body.get('use_llm'), False)

    llm_used = False
    llm_note = ''
    raw_shots = None

    if use_llm and llm_runtime is not None and (getattr(llm_runtime, 'handle', None) or {}).get('state') == 'ready':
        try:
            char_desc = '\n'.join(
                f"- {c['name']}: {build_character_anchor_phrase(c)}" for c in characters
            ) or '- (未指定固定角色)'
            sys_msg = (
                'You are a professional AI storyboard director for ComfyUI comic, doujinshi, and short drama production. '
                'Output ONLY a valid JSON array of objects (no markdown prose). Each object must have: '
                '{"shot_type": "ws|fs|ms|cu|ecu|low_angle|high_angle|ots|dutch", '
                '"character_names": ["..."], "speaker": "...", "dialogue": "...", '
                '"visual_summary": "concise Chinese visual description", '
                '"scene_en": "concise English visual & lighting tags for ComfyUI (no character appearance repetition needed)"}.'
            )
            user_msg = (
                f'Pipeline: {pipeline}\nTarget shot count: {shot_count}\nCharacters:\n{char_desc}\n\n'
                f'Story / Script:\n{script or "Create a dramatic 4-beat original scene fitting the cast."}'
            )
            cfg = llm_runtime.get_config() if hasattr(llm_runtime, 'get_config') else {}
            status_code, _, resp_bytes = await llm_runtime.proxy_http(
                'POST',
                '/v1/chat/completions',
                payload={
                    'model': cfg.get('model_alias') or 'default',
                    'messages': [
                        {'role': 'system', 'content': sys_msg},
                        {'role': 'user', 'content': user_msg},
                    ],
                    'temperature': 0.5,
                    'max_tokens': 2048,
                    'stream': False,
                },
                timeout=75.0,
            )
            if status_code == 200:
                payload = json.loads(resp_bytes.decode('utf-8', errors='replace'))
                content = str((((payload.get('choices') or [{}])[0]).get('message') or {}).get('content') or '')
                content = re.sub(r'<think>[\s\S]*?</think>', '', content, flags=re.I).strip()
                parsed_arr = _extract_json_dict_array(content)
                if parsed_arr:
                    raw_shots = parsed_arr[:shot_count]
                    llm_used = True
            if not llm_used:
                reason = f'HTTP {status_code}' if status_code != 200 else '未返回有效分镜'
                llm_note = f'大模型{reason}，已改用本地拆镜'
        except Exception:
            llm_note = '大模型请求或解析失败，已改用本地拆镜'
    elif use_llm:
        llm_note = '大模型未就绪，已改用本地拆镜'

    if not raw_shots:
        beats = _parse_script_lines(script)
        raw_shots = _fit_beats_to_count(beats, shot_count)

    shots = _finalize_shots(
        raw_shots,
        pipeline=pipeline,
        bp_spec=bp_spec,
        characters=characters,
        style_id=style_id,
        aspect=aspect,
        include_booklet_structure=include_booklet,
    )
    if llm_used and body.get('comic_page') and eff_mode == 'comic':
        for shot, raw in zip(shots, raw_shots):
            shot['scene_en'] = str(raw.get('scene_en') or '').strip()
            shot['declared_characters'] = raw.get('character_names') or []
    resolved_style = (
        style_id
        or bp_spec.get('default_style')
        or ('drama_cinematic' if eff_mode == 'short_drama' else 'doujin_b5' if eff_mode == 'doujinshi' else 'webtoon_color')
    )
    return {
        'ok': True,
        'pipeline': pipeline,
        'aspect': aspect,
        'style_preset': resolved_style,
        'llm_used': llm_used,
        'note': llm_note,
        'shots': shots,
    }
