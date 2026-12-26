import React from 'react';
import { Button, Field } from '../../ui';
import { containsMixedPrompt, parsePromptText } from '../../promptParser';
import {
  snap16,
  rescaleCompiledMossLayout,
  stripNegativeTextConflicts,
} from '../../mossLayout';

export default function RegionalComicSection({
  params: p,
  setParams,
  set,
  tab,
  isH3Video,
  selectedWorkflow,
  isLayoutPrompt,
  parsedLayout,
  onOpenLayoutModal,
  onOpenStudio,
  setNotice,
}) {
  if (isH3Video) return null;

  const hasDualRegionalMapping = Boolean(selectedWorkflow?.mapping?.region_left_prompt);
  const hasMountedRegions = Array.isArray(p.regions) && p.regions.length > 0;
  const hasMixedPrompt = tab === 'prompt' && containsMixedPrompt(p.prompt);
  const hasNegTextConflict =
    isLayoutPrompt &&
    parsedLayout?.hasTextItems &&
    /(?:^|,)\s*(?:text|words|letters|typography|speech bubbles?)\s*(?:,|$)/i.test(p.negative_prompt || '');

  if (!isLayoutPrompt && !hasMixedPrompt && !hasDualRegionalMapping && !hasMountedRegions) {
    return null;
  }

  return (
    <>
      {isLayoutPrompt && (
        <div className="moss-layout-banner">
          <span>
            <strong>JSON 坐标排版</strong> ·{' '}
            {parsedLayout?.draft?.summary?.canvas === 'multi_panel'
              ? '多格漫画'
              : parsedLayout?.draft?.summary?.canvas === 'collage'
                ? '视觉拼贴'
                : '单幅海报'}{' '}
            · {parsedLayout?.draft?.items?.length || 0} 个区块
          </span>
          <div className="row" style={{ gap: '6px' }}>
            <Button className="mini-btn" onClick={onOpenLayoutModal}>
              可视化编辑
            </Button>
            <Button
              className="mini-btn"
              onClick={() => {
                const cap = parsedLayout?.draft?.summary?.caption || '';
                set('prompt', cap);
                setNotice('已还原为纯文本全局描述');
              }}
            >
              还原为纯文本
            </Button>
          </div>
        </div>
      )}

      {isLayoutPrompt && (parsedLayout?.outOfBounds || Number(p.width) % 16 !== 0 || Number(p.height) % 16 !== 0) && (
        <div className="res-vram-warn" role="status" style={{ marginTop: '6px' }}>
          <div>
            当前尺寸 {p.width}×{p.height} 与 JSON 坐标框越界或非 16 倍数，建议同步重算坐标以防切边报错。
          </div>
          <Button
            className="mini-btn"
            style={{ marginTop: '6px' }}
            onClick={() => {
              const w16 = snap16(p.width, 832);
              const h16 = snap16(p.height, 1248);
              setParams(old => ({
                ...old,
                width: w16,
                height: h16,
                prompt: rescaleCompiledMossLayout(old.prompt, w16, h16),
              }));
              setNotice(`已自动重算 JSON 坐标适配 ${w16}×${h16}`);
            }}
          >
            自动适配当前尺寸
          </Button>
        </div>
      )}

      {hasNegTextConflict && (
        <div className="res-vram-warn" role="status" style={{ marginTop: '6px' }}>
          <div>
            JSON 排版中包含文字区块，但负向提示词带有 <code>text</code> / <code>speech bubbles</code>，可能拦截出字。
          </div>
          <Button
            className="mini-btn"
            style={{ marginTop: '6px' }}
            onClick={() => {
              set('negative_prompt', stripNegativeTextConflicts(p.negative_prompt));
              setNotice('已移除负向中的 text / speech bubbles 冲突词');
            }}
          >
            一键清理负向文字冲突
          </Button>
        </div>
      )}

      {hasMixedPrompt && (
        <div className="row between small" style={{ marginTop: '6px', padding: '6px 10px', background: 'var(--subtle)', borderRadius: '6px' }}>
          <span className="muted">检测到文本含正负提示词标记</span>
          <button
            type="button"
            style={{ textDecoration: 'underline', fontWeight: 600 }}
            onClick={() => {
              const res = parsePromptText(p.prompt);
              setParams(o => ({ ...o, prompt: res.prompt, negative_prompt: res.negative_prompt || o.negative_prompt, ...res.params }));
              setNotice('已一键拆分正负提示词');
            }}
          >
            一键拆分
          </button>
        </div>
      )}

      {hasDualRegionalMapping && (
        <div
          className="stack"
          style={{ gap: '8px', marginTop: '10px', padding: '10px', borderRadius: '8px', background: 'var(--subtle)', border: '1px solid var(--line)' }}
        >
          <div className="row between wrap" style={{ gap: '8px' }}>
            <strong className="small">原生 ConditioningSetArea 双区防串色控制</strong>
            <select
              aria-label="空间分区切割方式"
              value={p.region_split || 'left_right'}
              onChange={e => set('region_split', e.target.value)}
              style={{ padding: '4px 8px', borderRadius: '6px', border: '1px solid var(--line)', background: 'var(--surface)', fontSize: '12px' }}
            >
              <option value="left_right">左右切分（双角色对峙）</option>
              <option value="top_bottom">上下切分（漫画双分格）</option>
            </select>
          </div>
          <Field label={p.region_split === 'top_bottom' ? '上格 · 角色/画面 A 提示词' : '左区 · 角色 A 提示词'}>
            <textarea
              rows={2}
              className="prompt"
              value={p.region_left_prompt || ''}
              onChange={e => set('region_left_prompt', e.target.value)}
            />
          </Field>
          <Field label={p.region_split === 'top_bottom' ? '下格 · 角色/画面 B 提示词' : '右区 · 角色 B 提示词'}>
            <textarea
              rows={2}
              className="prompt"
              value={p.region_right_prompt || ''}
              onChange={e => set('region_right_prompt', e.target.value)}
            />
          </Field>
        </div>
      )}

      {hasMountedRegions && (
        <div className="moss-layout-banner" style={{ marginTop: '8px' }}>
          <span>
            <strong>空间防串色分区已挂载</strong> · 共 {p.regions.length} 个 ConditioningSetArea 分区
          </span>
          <div className="row" style={{ gap: '6px' }}>
            <Button className="mini-btn" onClick={() => onOpenStudio('comic')}>
              打开工坊编辑
            </Button>
            <Button
              className="mini-btn"
              onClick={() => {
                setParams(old => {
                  const next = { ...old };
                  delete next.regions;
                  return next;
                });
                setNotice('已清除空间分区约束');
              }}
            >
              清除分区
            </Button>
          </div>
        </div>
      )}
    </>
  );
}
