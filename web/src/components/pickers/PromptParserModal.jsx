import React, { useState, useMemo, useRef } from 'react';
import {
  Play, SlidersHorizontal, Shuffle, RotateCcw, ChevronDown, Trash2, CheckSquare,
} from 'lucide-react';
import { Modal, Button, IconButton, Field, NumberField, ErrorBox, readFromClipboard } from '../../ui';
import { parseMultiPrompts, containsMixedPrompt } from '../../promptParser';
import {
  SAMPLER_OPTIONS,
  SCHEDULER_OPTIONS,
  MOSS_VARIANT_PRESETS,
  detectImageTierAndRatio,
  inferTierAndRatio,
  highResVramLevel,
  getMossParamWarnings,
  clampBatchCount,
  resolveBatchItemParams,
  applyParamEdit,
  applySizePresetEdit,
  hasDifferingParsedValues,
  buildBatchSubmissions,
} from '../../promptBatchParams';
import { ImageResolutionPresets } from './shared';

export function PromptParserModal({
  initialText = '',
  currentPrompt = '',
  currentNegativePrompt = '',
  baseParams = {},
  defaultCount = 1,
  unitLabel = '张',
  isVideo = false,
  hasShift = false,
  mossVariant = null,
  onClose,
  onApply,
  onBatchGenerate,
}) {
  const rawRef = useRef(null);
  const defaultInit = initialText || (currentPrompt && containsMixedPrompt(currentPrompt) ? currentPrompt : '');
  const [rawText, setRawText] = useState(defaultInit);
  const items = useMemo(() => parseMultiPrompts(rawText), [rawText]);
  const [activeIdx, setActiveIdx] = useState(0);
  const [edits, setEdits] = useState({});
  const [countPerItem, setCountPerItem] = useState(() => clampBatchCount(defaultCount, 1));
  const [paramScope, setParamScope] = useState('all');
  const [globalOverrides, setGlobalOverrides] = useState({});
  const [itemOverrides, setItemOverrides] = useState({});
  const [showAdvanced, setShowAdvanced] = useState(false);
  const [busy, setBusy] = useState(false);
  const [submittingProgress, setSubmittingProgress] = useState('');
  const [submitError, setSubmitError] = useState('');
  const [clipboardHint, setClipboardHint] = useState('');

  const safeIdx = Math.min(activeIdx, Math.max(0, items.length - 1));
  const currentItem = items[safeIdx] || { prompt: '', negative_prompt: '', params: {}, loras: [] };

  const activePos = edits[safeIdx]?.prompt ?? currentItem.prompt;
  const activeNeg = edits[safeIdx]?.negative_prompt ?? currentItem.negative_prompt;

  const isMulti = items.length > 1;
  const effectiveScope = isMulti ? paramScope : 'current';
  const showShift = !isVideo && (hasShift || baseParams?.shift !== undefined || currentItem.params?.shift !== undefined);

  const resolved = useMemo(
    () =>
      resolveBatchItemParams(
        baseParams,
        currentItem.params || {},
        globalOverrides,
        itemOverrides[safeIdx] || {},
        { isVideo, hasShift: showShift },
      ),
    [baseParams, currentItem.params, globalOverrides, itemOverrides, safeIdx, isVideo, showShift],
  );

  const mossWarnings = !isVideo ? getMossParamWarnings(mossVariant, resolved.display) : [];
  const parserSizeMatch = detectImageTierAndRatio(resolved.display.width, resolved.display.height);
  const parserInferredSize = inferTierAndRatio(resolved.display.width, resolved.display.height);
  const parserVramRisk = !isVideo ? highResVramLevel(resolved.display.width, resolved.display.height) : '';
  const samplerChoices =
    resolved.display.sampler && !SAMPLER_OPTIONS.includes(resolved.display.sampler)
      ? [resolved.display.sampler, ...SAMPLER_OPTIONS]
      : SAMPLER_OPTIONS;
  const schedulerChoices =
    resolved.display.scheduler && !SCHEDULER_OPTIONS.includes(resolved.display.scheduler)
      ? [resolved.display.scheduler, ...SCHEDULER_OPTIONS]
      : SCHEDULER_OPTIONS;

  const hasAnyOverride =
    Object.keys(globalOverrides).length > 0 ||
    Object.values(itemOverrides).some(entry => entry && Object.keys(entry).length > 0);
  const differsAcrossItems = useMemo(
    () => isMulti && hasDifferingParsedValues(items, baseParams),
    [isMulti, items, baseParams],
  );
  const safeCount = clampBatchCount(countPerItem, defaultCount || baseParams?.n || 1);
  const noun = unitLabel === '段' ? '段视频' : '张图';

  const handleRawChange = val => {
    setRawText(val);
    setEdits({});
    setItemOverrides({});
    setActiveIdx(0);
    setSubmitError('');
    setClipboardHint('');
  };

  const handlePaste = async () => {
    setClipboardHint('');
    try {
      const text = await readFromClipboard();
      if (text) {
        handleRawChange(text);
      } else {
        rawRef.current?.focus({ preventScroll: true });
        setClipboardHint('剪贴板为空，可直接长按输入框粘贴');
      }
    } catch {
      rawRef.current?.focus({ preventScroll: true });
      setClipboardHint('浏览器限制读取剪贴板，请长按输入框粘贴');
    }
  };

  const handleSelectAllRaw = () => {
    const el = rawRef.current;
    if (!el) return;
    el.focus({ preventScroll: true });
    el.select();
    el.setSelectionRange?.(0, el.value.length);
  };

  const handlePosChange = val => setEdits(e => ({ ...e, [safeIdx]: { ...e[safeIdx], prompt: val } }));
  const handleNegChange = val => setEdits(e => ({ ...e, [safeIdx]: { ...e[safeIdx], negative_prompt: val } }));

  const editParam = (key, value) => {
    const next = applyParamEdit({ scope: effectiveScope, index: safeIdx, key, value, globalOverrides, itemOverrides });
    setGlobalOverrides(next.globalOverrides);
    setItemOverrides(next.itemOverrides);
  };

  const editSizePreset = (width, height) => {
    const next = applySizePresetEdit({ scope: effectiveScope, index: safeIdx, width, height, globalOverrides, itemOverrides });
    setGlobalOverrides(next.globalOverrides);
    setItemOverrides(next.itemOverrides);
  };

  const handleResetParams = () => {
    setGlobalOverrides({});
    setItemOverrides({});
  };

  const applyMossPresetToParser = () => {
    const preset = MOSS_VARIANT_PRESETS[mossVariant];
    if (!preset) return;
    let state = { globalOverrides, itemOverrides };
    for (const key of ['shift', 'steps', 'cfg', 'sampler', 'scheduler']) {
      state = applyParamEdit({ scope: effectiveScope, index: safeIdx, key, value: preset[key], ...state });
    }
    if (mossVariant === 'base' && Number(resolved.display.width) * Number(resolved.display.height) > 2_200_000) {
      state = applySizePresetEdit({ scope: effectiveScope, index: safeIdx, width: preset.width, height: preset.height, ...state });
    }
    setGlobalOverrides(state.globalOverrides);
    setItemOverrides(state.itemOverrides);
  };

  const handleApplyCurrent = () => {
    onApply({
      prompt: activePos,
      negative_prompt: activeNeg,
      params: resolved.effective,
      loras: currentItem.loras,
      count: safeCount,
    });
    onClose();
  };

  const handleBatchRun = async () => {
    if (!items.length || busy) return;
    setBusy(true);
    setSubmitError('');
    try {
      const prepared = buildBatchSubmissions(items, {
        edits,
        baseParams,
        globalOverrides,
        itemOverrides,
        countPerItem: safeCount,
        isVideo,
        hasShift: showShift,
      });
      await onBatchGenerate(prepared, (done, total) => {
        setSubmittingProgress(`正在提交第 ${done}/${total} 条…`);
      });
      onClose();
    } catch (e) {
      setSubmitError('批量提交失败: ' + (e?.message || e));
    } finally {
      setBusy(false);
      setSubmittingProgress('');
    }
  };

  const handleSingleRun = async () => {
    if ((!activePos && !activeNeg) || busy) return;
    setBusy(true);
    setSubmitError('');
    try {
      onApply({
        prompt: activePos,
        negative_prompt: activeNeg,
        params: resolved.effective,
        loras: currentItem.loras,
        count: safeCount,
      });
      if (onBatchGenerate) {
        const prepared = buildBatchSubmissions([currentItem], {
          edits: { 0: { prompt: activePos, negative_prompt: activeNeg } },
          baseParams,
          globalOverrides,
          itemOverrides: itemOverrides[safeIdx] ? { 0: itemOverrides[safeIdx] } : {},
          countPerItem: safeCount,
          isVideo,
          hasShift: showShift,
        });
        await onBatchGenerate(prepared);
      }
      onClose();
    } catch (e) {
      setSubmitError('提交失败: ' + (e?.message || e));
    } finally {
      setBusy(false);
    }
  };

  const statusTone = resolved.overriddenKeys.length > 0
    ? ['tone-info', '已手动调节']
    : resolved.parsedKeys.length > 0
      ? ['tone-ok', '已识别文本参数']
      : ['tone-muted', '沿用绘图页参数'];

  return (
    <Modal title={isMulti ? `识别提示词（共 ${items.length} 条）` : '识别提示词'} onClose={onClose} wide className="parser-modal">
      <div className="stack" style={{ gap: '12px' }}>
        <Field
          label="粘贴提示词文本（支持单条/多条列表、WebUI、NovelAI、中英文或 JSON）"
          hint={clipboardHint}
          action={
            <>
              <Button className="mini-btn" disabled={busy} onClick={handlePaste}>粘贴</Button>
              <Button className="mini-btn" disabled={busy || !rawText} onClick={handleSelectAllRaw}>
                <CheckSquare size={12} />
                全选
              </Button>
              <Button className="mini-btn" disabled={busy || !rawText} onClick={() => handleRawChange('')}>
                <Trash2 size={12} />
                清空
              </Button>
            </>
          }
        >
          <textarea
            ref={rawRef}
            className="prompt parser-raw-input"
            placeholder="在此粘贴包含单条或多条提示词的文本…"
            value={rawText}
            onChange={e => handleRawChange(e.target.value)}
          />
        </Field>

        {items.length > 0 && rawText.trim() ? (
          <>
            <div className="row between wrap" style={{ alignItems: 'center', gap: '8px', marginTop: '-2px' }}>
              {isMulti ? (
                <div className="chips scroll" style={{ padding: '2px 0', flex: '1', minWidth: 0 }}>
                  {items.map((it, i) => {
                    const modified =
                      (itemOverrides[i] && Object.keys(itemOverrides[i]).length > 0) ||
                      (edits[i] && (edits[i].prompt !== undefined || edits[i].negative_prompt !== undefined));
                    return (
                      <button key={i} className={i === safeIdx ? 'selected' : ''} type="button" onClick={() => setActiveIdx(i)}>
                        {it.title || `第 ${i + 1} 条`}{modified ? ' · 已调' : ''}
                      </button>
                    );
                  })}
                </div>
              ) : (
                <span className="muted small">已识别单条提示词</span>
              )}
            </div>

            <div className="parser-prompt-grid">
              <Field label={`正向提示词（${activePos.length} 字符）`}>
                <textarea className="prompt" style={{ minHeight: '96px' }} value={activePos} onChange={e => handlePosChange(e.target.value)} />
              </Field>
              <Field label={`负向提示词（${activeNeg.length} 字符）`}>
                <textarea
                  className="prompt"
                  style={{ minHeight: '96px' }}
                  placeholder="未识别到负向提示词"
                  value={activeNeg}
                  onChange={e => handleNegChange(e.target.value)}
                />
              </Field>
            </div>

            <div className="parser-params-card">
              <div className="row between wrap" style={{ gap: '8px' }}>
                <div className="row" style={{ gap: '7px' }}>
                  <SlidersHorizontal size={15} />
                  <strong>生成参数调节</strong>
                  <span className={`pill ${statusTone[0]}`}>{statusTone[1]}</span>
                </div>
                {hasAnyOverride && (
                  <Button className="mini-btn" disabled={busy} onClick={handleResetParams}>
                    <RotateCcw size={12} />
                    重置参数
                  </Button>
                )}
              </div>

              {isMulti && (
                <>
                  <div className="parser-scope-bar">
                    <div className="chips" style={{ gap: '6px' }}>
                      <button
                        type="button"
                        className={paramScope === 'all' ? 'selected' : ''}
                        onClick={() => setParamScope('all')}
                      >
                        统一应用全部（{items.length} 条）
                      </button>
                      <button
                        type="button"
                        className={paramScope === 'current' ? 'selected' : ''}
                        onClick={() => setParamScope('current')}
                      >
                        仅调当前（{currentItem.title || `第 ${safeIdx + 1} 条`}）
                      </button>
                    </div>
                  </div>
                  {paramScope === 'all' && differsAcrossItems && (
                    <p className="muted small">各条原识别参数不完全一致；此处修改的项将统一同步到全部条目，未改项保留各自识别值。</p>
                  )}
                </>
              )}

              <div className="row between wrap" style={{ gap: '8px' }}>
                <span className="small muted">每条生成</span>
                <div className="row wrap" style={{ gap: '6px', alignItems: 'center' }}>
                  <div className="chips compact" style={{ margin: 0 }}>
                    {[1, 2, 4].map(num => (
                      <button
                        key={num}
                        type="button"
                        className={Number(countPerItem) === num ? 'selected' : ''}
                        style={{ padding: '4px 9px', minHeight: '30px', fontSize: '12px' }}
                        onClick={() => setCountPerItem(num)}
                      >
                        {num} {unitLabel}
                      </button>
                    ))}
                  </div>
                  <input
                    type="number"
                    min={1}
                    max={16}
                    step={1}
                    aria-label="每条生成数量"
                    className="parser-count-input"
                    value={countPerItem}
                    onChange={e => setCountPerItem(e.target.value === '' ? '' : clampBatchCount(e.target.value, 1))}
                    onBlur={() => setCountPerItem(safeCount)}
                  />
                  <span className="small muted">{unitLabel}</span>
                </div>
              </div>

              {!isVideo && (
                <ImageResolutionPresets
                  sizeMatch={parserSizeMatch}
                  inferredSize={parserInferredSize}
                  vramRisk={parserVramRisk}
                  buttonStyle={{ padding: '4px 9px', minHeight: '30px', fontSize: '12px' }}
                  style={{ gap: '6px' }}
                  onSelectSize={editSizePreset}
                />
              )}

              <div className="grid-two">
                <NumberField
                  label="宽度 Width"
                  min={isVideo ? 32 : 64}
                  max={16384}
                  step={isVideo ? 32 : 8}
                  value={resolved.display.width}
                  onChange={v => editParam('width', v)}
                />
                <NumberField
                  label="高度 Height"
                  min={isVideo ? 32 : 64}
                  max={16384}
                  step={isVideo ? 32 : 8}
                  value={resolved.display.height}
                  onChange={v => editParam('height', v)}
                />
                <NumberField
                  label="采样步数 Steps"
                  min={1}
                  max={150}
                  step={1}
                  value={resolved.display.steps}
                  onChange={v => editParam('steps', v)}
                />
                {!isVideo && (
                  <NumberField
                    label="引导系数 CFG"
                    min={0}
                    max={30}
                    step={0.1}
                    value={resolved.display.cfg}
                    onChange={v => editParam('cfg', v)}
                  />
                )}
                {showShift && (
                  <NumberField
                    label={
                      mossVariant === 'base'
                        ? '流调度 Shift（Base 建议 4.5~5.5）'
                        : mossVariant === 'sft'
                          ? '流调度 Shift（SFT 建议 3.2~3.8）'
                          : '流调度 Shift'
                    }
                    min={0}
                    max={100}
                    step={0.1}
                    value={resolved.display.shift}
                    onChange={v => editParam('shift', v)}
                  />
                )}
              </div>

              {mossWarnings.length > 0 && MOSS_VARIANT_PRESETS[mossVariant] && (
                <div className="res-vram-warn" role="status">
                  <div>{mossWarnings.join('；')}</div>
                  <Button className="mini-btn" style={{ marginTop: '6px' }} onClick={applyMossPresetToParser}>
                    改用 {MOSS_VARIANT_PRESETS[mossVariant].label} 推荐参数
                  </Button>
                </div>
              )}

              <button
                type="button"
                className="parser-adv-toggle"
                aria-expanded={showAdvanced}
                onClick={() => setShowAdvanced(v => !v)}
              >
                <ChevronDown size={14} />
                <span>高级采样参数（Seed / Sampler / Scheduler{!isVideo ? ' / Denoise' : ''}）</span>
              </button>

              {showAdvanced && (
                <div className="grid-two">
                  <Field label="Seed（-1 随机）">
                    <div className="input-action">
                      <input
                        aria-label="Seed（-1 随机）"
                        type="number"
                        step="1"
                        value={resolved.display.seed}
                        onChange={e => editParam('seed', e.target.value === '' ? '' : Number(e.target.value))}
                      />
                      <IconButton icon={Shuffle} label="随机种子" onClick={() => editParam('seed', -1)} />
                    </div>
                  </Field>
                  <Field label="Sampler">
                    <select
                      aria-label="Sampler"
                      value={resolved.display.sampler || 'euler'}
                      onChange={e => editParam('sampler', e.target.value)}
                    >
                      {samplerChoices.map(v => <option key={v} value={v}>{v}</option>)}
                    </select>
                  </Field>
                  <Field label="Scheduler">
                    <select
                      aria-label="Scheduler"
                      value={resolved.display.scheduler || 'normal'}
                      onChange={e => editParam('scheduler', e.target.value)}
                    >
                      {schedulerChoices.map(v => <option key={v} value={v}>{v}</option>)}
                    </select>
                  </Field>
                  {!isVideo && (
                    <NumberField
                      label="降噪强度 Denoise"
                      min={0}
                      max={1}
                      step={0.05}
                      value={resolved.display.denoise}
                      onChange={v => editParam('denoise', v)}
                    />
                  )}
                </div>
              )}
            </div>
          </>
        ) : (
          <p className="muted small">支持单条或连续多条提示词（形如「图1：... 负向：... 图2：...」），自动切分识别，并可直接调节步数、CFG 与尺寸后批量提交。</p>
        )}
      </div>

      {submitError && <div style={{ marginTop: '10px' }}><ErrorBox error={submitError} /></div>}

      <div className="modal-footer parser-footer" style={{ marginTop: '14px' }}>
        <Button onClick={onClose} disabled={busy}>取消</Button>
        <div className="row end" style={{ gap: '8px' }}>
          <Button disabled={busy || (!activePos && !activeNeg)} onClick={handleApplyCurrent}>
            仅填入当前页
          </Button>
          {isMulti ? (
            <Button primary disabled={busy || items.length === 0} onClick={handleBatchRun}>
              <Play size={14} />
              {busy ? (submittingProgress || '正在提交…') : `批量生成全部（${items.length} 条 × ${safeCount} ${unitLabel}）`}
            </Button>
          ) : (
            <Button primary disabled={busy || (!activePos && !activeNeg)} onClick={handleSingleRun}>
              <Play size={14} />
              {busy ? '正在提交…' : `应用并立即生成（${safeCount} ${noun}）`}
            </Button>
          )}
        </div>
      </div>
    </Modal>
  );
}
