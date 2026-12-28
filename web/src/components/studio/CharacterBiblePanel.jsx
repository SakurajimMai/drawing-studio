import React from 'react';
import { Compass, Play, Plus, Save, X } from 'lucide-react';
import { Button, IconButton, Field } from '../../ui';
import { cleanModelName } from '../../taskData';
import AssetThumbPicker from './AssetThumbPicker';
import { getCharacterRefImageId } from './projectDrafts';

/**
 * Stage 1: Character Bible & Visual Consistency Anchor Panel.
 * Manages character appearance/outfit anchor tags, visual reference image (`refImageId`),
 * LoRA bindings with auto-populated trigger words, and 1-click turnaround reference sheet tasks.
 */
export default function CharacterBiblePanel({
  project = '',
  characters,
  loraModels,
  galleryImages = [],
  assetCacheRef,
  busyMsg,
  onAddCharacter,
  onUpdateCharacter,
  onRemoveCharacter,
  onBindCharacterLora,
  onLoadTurnaround,
  onSubmitTurnaround,
  onOpenCivitai,
  onNextStage,
}) {
  return (
    <div className="stack">
      <div className="row between wrap" style={{ gap: '8px' }}>
        <div>
          <h3>角色设定卡与一致性锚点（Character Bible）</h3>
          <p className="muted small">
            参考 OpenMontage 与同人志三视图流程：在此固定主角定妆参考图、发色瞳色、服装锚点与角色 LoRA，后续每一格分镜与短剧首尾帧都会自动注入，防止跨镜换脸。
          </p>
        </div>
        <div className="row wrap" style={{ gap: '6px' }}>
          {onOpenCivitai && (
            <Button className="mini-btn" onClick={onOpenCivitai}>
              <Compass size={13} />
              从 Civitai 拉取角色 LoRA
            </Button>
          )}
          <Button className="mini-btn" onClick={onAddCharacter}>
            <Plus size={14} />
            新增角色卡
          </Button>
        </div>
      </div>

      <div className="studio-char-grid">
        {characters.map((char, idx) => {
          const refImageId = getCharacterRefImageId(char);
          return (
            <div key={char.id || idx} className="studio-char-card">
              <div className="row between studio-char-identity" style={{ gap: '8px' }}>
                <input
                  aria-label={`角色 ${idx + 1} 名称`}
                  value={char.name}
                  onChange={e => onUpdateCharacter(idx, { name: e.target.value })}
                  placeholder="角色姓名（供剧本自动匹配）"
                  style={{
                    fontWeight: 650,
                    flex: 1,
                    padding: '6px 8px',
                    borderRadius: '7px',
                    border: '1px solid var(--line)',
                    background: 'var(--subtle)',
                  }}
                />
                <select
                  aria-label={`角色 ${idx + 1} 主体标签`}
                  value={char.gender_tag || '1girl'}
                  onChange={e => onUpdateCharacter(idx, { gender_tag: e.target.value })}
                  style={{
                    padding: '6px 8px',
                    borderRadius: '7px',
                    border: '1px solid var(--line)',
                    background: 'var(--subtle)',
                  }}
                >
                  <option value="1girl">1girl (女性)</option>
                  <option value="1boy">1boy (男性)</option>
                  <option value="solo">solo (通用主体)</option>
                </select>
                {characters.length > 1 && (
                  <IconButton
                    icon={X}
                    label={`删除角色 ${char.name}`}
                    onClick={() => onRemoveCharacter(idx)}
                  />
                )}
              </div>

              <Field label="角色定妆参考图（可视化图库缩略图绑定）">
                <AssetThumbPicker
                  compact
                  mediaType="image"
                  project={project}
                  value={refImageId}
                  initialAssets={galleryImages}
                  assetCacheRef={assetCacheRef}
                  ariaLabel={`${char.name || `角色${idx + 1}`} 定妆参考图`}
                  modalTitle={`选择「${char.name || `角色${idx + 1}`}」定妆参考图`}
                  placeholder="从图库选择三视图或定妆参考图"
                  onChange={nextId =>
                    onUpdateCharacter(idx, {
                      refImageId: nextId,
                      ref_image_id: nextId,
                      reference: nextId,
                    })
                  }
                />
              </Field>

              <Field label="外貌与五官发型锚点（英文 Tag 更稳）">
                <input
                  value={char.appearance || ''}
                  onChange={e => onUpdateCharacter(idx, { appearance: e.target.value })}
                  placeholder="如：silver long hair, crimson eyes, beauty mark under eye"
                />
              </Field>

              <Field label="固定服装与配饰锚点">
                <input
                  value={char.outfit || ''}
                  onChange={e => onUpdateCharacter(idx, { outfit: e.target.value })}
                  placeholder="如：black samurai jacket, red scarf, katana at waist"
                />
              </Field>

              <div className="grid-two">
                <Field label="绑定角色 / 画风 LoRA">
                  <select
                    value={char.lora_id || ''}
                    onChange={e => onBindCharacterLora(idx, e.target.value)}
                  >
                    <option value="">不绑定专属 LoRA</option>
                    {loraModels.map(m => (
                      <option key={m.id} value={m.id}>
                        {cleanModelName(m.name || m.filename)}
                      </option>
                    ))}
                  </select>
                </Field>
                <Field label="触发词（逗号分隔）">
                  <input
                    value={
                      Array.isArray(char.trigger_words)
                        ? char.trigger_words.join(', ')
                        : char.trigger_words || ''
                    }
                    onChange={e =>
                      onUpdateCharacter(idx, {
                        trigger_words: e.target.value
                          .split(/[,，]+/)
                          .map(s => s.trim())
                          .filter(Boolean),
                      })
                    }
                    placeholder="自动带入或手填触发词"
                  />
                </Field>
              </div>

              <div className="row wrap" style={{ gap: '6px', justifyContent: 'flex-end' }}>
                <Button
                  className="mini-btn"
                  onClick={() =>
                    window.dispatchEvent(
                      new CustomEvent('studio:save-global-char', { detail: char }),
                    )
                  }
                >
                  <Save size={13} />
                  存入全局角色库
                </Button>
                <Button className="mini-btn" onClick={() => onLoadTurnaround(char)}>
                  载入工作台微调
                </Button>
                <Button
                  primary
                  className="mini-btn"
                  disabled={!!busyMsg}
                  onClick={() => onSubmitTurnaround(char)}
                >
                  <Play size={13} />
                  一键生成角色三视图
                </Button>
              </div>
            </div>
          );
        })}
      </div>

      <div className="row end">
        <Button primary onClick={onNextStage}>
          下一步：编写剧本与拆解分镜
        </Button>
      </div>
    </div>
  );
}
