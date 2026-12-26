import { useMemo } from 'react';
import { api, upload, enc } from '../../api';
import { taskStage } from '../../ui';
import { defaultSeedVR2Config, buildSeedVR2SubmitFields } from '../../seedvr2Config';
import { workflowParams, cleanModelName, findH3Workflow } from '../../taskData';
import { defaultParams } from '../../defaultParams';
import { MOSS_VARIANT_PRESETS } from '../../promptBatchParams';
import { h3Mode, h3References, h3Keyframes } from '../../h3Video';

export const TRANSIENT_WORKFLOW_KEYS = [
  'duration_seconds', 'length', 'fps', 'actual_duration_seconds',
  'ref_images', 'keyframes', 'keyframe_frames', 'source_video',
  'source_video_id', 'continue_frames', 'frame_interp', 'output_fps',
  'regions', 'region_left_prompt', 'region_right_prompt', 'region_split',
  'custom_params',
];

export function useDrawWorkflowActions({
  params: p,
  setParams,
  set,
  models,
  baseModels,
  workflows,
  runtime,
  scene,
  selectedWorkflow,
  videoMode,
  refs,
  kfs,
  timing,
  h3Route,
  h3Precision,
  h3Tier,
  workflowEpoch,
  uploadLock,
  setCustomSize,
  setUploading,
  setError,
  setNotice,
}) {
  const loadWorkflowById = async id => {
    workflowEpoch.current++;
    setCustomSize(false);
    if (!id) {
      setParams(o => {
        const next = {
          ...defaultParams,
          ...o,
          project: o.project || '',
          workflow: '',
          workflow_id: '',
          mode: o.mode === 'custom' ? 'txt2img' : o.mode,
        };
        for (const key of TRANSIENT_WORKFLOW_KEYS) delete next[key];
        if (baseModels.length && !baseModels.some(m => [m.id, m.filename, m.name].includes(next.model))) {
          next.model = (baseModels.find(m => m.status === 'ready') || baseModels[0]).id;
        }
        const resolvedNext = baseModels.find(m => [m.id, m.filename, m.name].includes(next.model));
        const label = String(resolvedNext?.filename || resolvedNext?.name || next.model || '');
        if (!/moss_image/i.test(label)) delete next.shift;
        else if (next.shift === undefined || next.shift === '') next.shift = /sft/i.test(label) ? 3.5 : 5.0;
        return next;
      });
      return;
    }
    try {
      const w = await api(`/api/workflows/${enc(id)}`);
      const wp = workflowParams(w, models);
      wp.project = p.project || '';
      if (w.id.includes('moss') || JSON.stringify(w).includes('moss_image')) {
        if (!w.mapping?.sampler && (!wp.sampler || wp.sampler === defaultParams.sampler)) {
          wp.sampler = w.id.includes('sft') ? 'er_sde' : 'euler';
        }
        if (!w.mapping?.scheduler && (!wp.scheduler || wp.scheduler === defaultParams.scheduler)) {
          wp.scheduler = 'simple';
        }
        if (!w.mapping?.cfg && (wp.cfg > 3.5 || !wp.cfg)) wp.cfg = 3.0;
      }
      if (w.id === 'video-seedvr2' || w.mode === 'video_seedvr2') {
        Object.assign(wp, buildSeedVR2SubmitFields(defaultSeedVR2Config('video', runtime), 'video'));
      } else if (w.id === 'seedvr2' || w.mode === 'seedvr2') {
        Object.assign(wp, buildSeedVR2SubmitFields(defaultSeedVR2Config('image', runtime), 'image'));
      }
      setParams(wp);
      setError('');
      setNotice(`已切换至：${w.name}`);
    } catch (e) {
      setError(e.message);
    }
  };

  const switchMossVariant = async targetId => {
    if (!targetId || targetId === selectedWorkflow?.id) return;
    workflowEpoch.current++;
    setCustomSize(false);
    try {
      const w = await api(`/api/workflows/${enc(targetId)}`);
      const wp = workflowParams(w, models);
      const baseLoras = wp.loras || [];
      const extraLoras = (p.loras || []).filter(
        l => l.node_id == null && l.enabled !== false && !baseLoras.some(wl => wl.id === l.id || wl.name === l.name),
      );
      const oldBakedPrompt = String(selectedWorkflow?.workflow?.['6']?.inputs?.text || '').trim();
      const oldBakedNeg = String(selectedWorkflow?.workflow?.['7']?.inputs?.text || '').trim();
      const curPrompt = String(p.prompt || '').trim();
      const curNeg = String(p.negative_prompt || '').trim();
      setParams({
        ...wp,
        project: p.project || '',
        loras: [...baseLoras, ...extraLoras],
        prompt: curPrompt && curPrompt !== oldBakedPrompt ? p.prompt : wp.prompt,
        negative_prompt: curNeg && curNeg !== oldBakedNeg ? p.negative_prompt : wp.negative_prompt,
        n: p.n || wp.n || 1,
        batch_size: p.n || wp.batch_size || 1,
        upscale: p.upscale || wp.upscale,
        seed: -1,
      });
      setError('');
      const preset = MOSS_VARIANT_PRESETS[targetId === 'moss-sft' ? 'sft' : 'base'];
      setNotice(`已切换至 ${preset.label}（${preset.summary}）`);
    } catch (e) {
      setError(e.message);
    }
  };

  const switchScene = nextScene => {
    if (nextScene === scene) return;
    if (nextScene === 'image') {
      const fallback = workflows.find(w => w.id.includes('moss'))?.id || '';
      loadWorkflowById(fallback);
      if (!fallback) set('mode', 'txt2img');
    } else if (nextScene === 'video') {
      const prefer =
        workflows.find(w => w.id === 'h3-fl2va-keyframes-8step-int8') ||
        workflows.find(w => h3Mode(w) === 'keyframes') ||
        workflows.find(w => !!h3Mode(w));
      if (prefer) loadWorkflowById(prefer.id);
      else setNotice('尚未检测到视频工作流，请先导入 H3 工作流');
    } else if (nextScene === 'refine') {
      workflowEpoch.current++;
      const seedvr2Init = buildSeedVR2SubmitFields(defaultSeedVR2Config('video', runtime), 'video');
      setParams(o => {
        const next = {
          ...defaultParams,
          ...o,
          mode: 'video_seedvr2',
          workflow: 'video-seedvr2',
          workflow_id: 'video-seedvr2',
          ...(o.seedvr2 && o.mode === 'video_seedvr2' ? {} : seedvr2Init),
        };
        for (const key of ['regions', 'region_left_prompt', 'region_right_prompt', 'region_split', 'custom_params']) {
          delete next[key];
        }
        return next;
      });
    }
  };

  const switchH3Variant = ({ route = h3Route, precision = h3Precision, tier = h3Tier } = {}) => {
    const match = findH3Workflow(workflows, { route, precision, tier, currentId: selectedWorkflow?.id });
    if (match && match.id !== selectedWorkflow?.id) loadWorkflowById(match.id);
  };

  const fileChange = async (key, file) => {
    if (!file) return;
    setUploading(key);
    setError('');
    try {
      const data = await upload(file);
      set(key, data.path || data.id);
    } catch (e) {
      setError(e.message);
    } finally {
      setUploading('');
    }
  };

  const uploadBatchFiles = async (files, currentCount, fieldKey, label, applyPath) => {
    if (uploadLock.current || !files.length) return;
    const epoch = workflowEpoch.current;
    const capacity = 9 - currentCount;
    const accepted = [...files].slice(0, Math.max(0, capacity));
    const failed = files.length > capacity ? ['最多 9 张，超出部分未上传'] : [];
    uploadLock.current = true;
    setUploading(fieldKey);
    setError('');
    try {
      for (const file of accepted) {
        try {
          const data = await upload(file);
          const path = data.path || data.id;
          if (!path) throw Error('上传未返回图片路径');
          if (epoch === workflowEpoch.current) applyPath(path);
        } catch (e) {
          failed.push(`${file.name}：${e.message}`);
        }
      }
    } finally {
      uploadLock.current = false;
      setUploading('');
      if (failed.length) setError(`部分${label}未上传：${failed.join('；')}`);
    }
  };

  const uploadReferences = files =>
    uploadBatchFiles(files, refs.length, 'ref_images', '图片', path =>
      setParams(old => ({ ...old, ref_images: [...h3References(old), path].slice(0, 9) })),
    );

  const uploadKeyframes = files =>
    uploadBatchFiles(files, kfs.length, 'keyframes', '关键帧', path =>
      setParams(old => ({
        ...old,
        keyframes: [...h3Keyframes(old, videoMode === 'continue'), path].slice(0, 9),
        keyframe_frames: undefined,
      })),
    );

  const uploadSourceVideo = async file => {
    if (!file || uploadLock.current) return;
    const epoch = workflowEpoch.current;
    uploadLock.current = true;
    setUploading('source_video');
    setError('');
    try {
      const data = await upload(file);
      const path = data.path || data.id;
      if (!path) throw Error('上传未返回视频路径');
      if (epoch === workflowEpoch.current) setParams(old => ({ ...old, source_video: path, source_video_id: '' }));
    } catch (e) {
      if (epoch === workflowEpoch.current) setError(e.message);
    } finally {
      uploadLock.current = false;
      setUploading('');
    }
  };

  const setKeyframeFrame = (index, raw) =>
    setParams(old => {
      const len = timing?.length || 124;
      const base =
        Array.isArray(old.keyframe_frames) && old.keyframe_frames.length === kfs.length
          ? [...old.keyframe_frames]
          : Array(kfs.length).fill(null);
      base[index] =
        raw === ''
          ? null
          : Math.max(videoMode === 'continue' ? (Number(old.continue_frames) || 5) : 0, Math.min(len - 1, Number(raw)));
      return { ...old, keyframe_frames: base };
    });

  const builtinModelRefs = useMemo(() => {
    if (!selectedWorkflow?.workflow) return [];
    return Object.values(selectedWorkflow.workflow || {}).flatMap(n => {
      const i = n?.inputs || {};
      const cls = String(n?.class_type || '');
      const fields = [
        ['unet_name', '底模'], ['ckpt_name', '底模'], ['clip_name', 'CLIP'],
        ['clip_name1', 'CLIP'], ['clip_name2', 'CLIP2'], ['clip_name3', 'CLIP3'],
        ['vae_name', 'VAE'], ['lora_name', 'LoRA'],
        ['model_name', cls.includes('Latent') ? 'Latent放大' : '超分'],
        ...(cls.startsWith('SeedVR2') ? [['model', cls.includes('VAE') ? 'VAE' : 'DiT']] : []),
      ];
      return fields
        .filter(([k]) => typeof i[k] === 'string' && i[k])
        .map(([k, role]) => {
          const matched = models.find(m => [m.id, m.name, m.filename, m.comfy_name].includes(i[k]));
          return {
            role,
            name: cleanModelName(matched?.name || i[k]),
            filename: i[k],
            indexed: Boolean(matched),
            ready: matched ? taskStage(matched) === 'ready' : false,
          };
        });
    });
  }, [selectedWorkflow, models]);

  return {
    loadWorkflowById,
    switchMossVariant,
    switchScene,
    switchH3Variant,
    fileChange,
    uploadReferences,
    uploadKeyframes,
    uploadSourceVideo,
    setKeyframeFrame,
    builtinModelRefs,
  };
}
