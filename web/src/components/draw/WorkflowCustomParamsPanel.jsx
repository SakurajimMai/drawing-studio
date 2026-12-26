import React, { useMemo } from 'react';
import { RotateCcw } from 'lucide-react';
import { Button, Field, NumberField, Section } from '../../ui';
import {
  normalizeWorkflowUiSchema,
  coerceUiSchemaValue,
  extractDefaultCustomParams,
} from '../../taskData';

function normalizeSelectOption(opt) {
  if (opt && typeof opt === 'object') {
    const val = 'value' in opt ? opt.value : opt.id ?? opt.label ?? '';
    return { value: val, label: String(opt.label ?? val) };
  }
  return { value: opt, label: String(opt) };
}

export default function WorkflowCustomParamsPanel({ workflow, params, setParams, onNotice }) {
  const schema = useMemo(() => normalizeWorkflowUiSchema(workflow), [workflow]);
  const groups = useMemo(() => {
    const byGroup = new Map();
    for (const field of schema) {
      const g = field.group || '扩展参数';
      if (!byGroup.has(g)) byGroup.set(g, []);
      byGroup.get(g).push(field);
    }
    return Array.from(byGroup.entries());
  }, [schema]);

  if (!workflow || !schema.length) return null;

  const customParams = params?.custom_params && typeof params.custom_params === 'object' ? params.custom_params : {};

  const readFieldValue = field => {
    const raw =
      customParams[field.key] !== undefined
        ? customParams[field.key]
        : params?.[field.key] !== undefined
          ? params[field.key]
          : field.default;
    return coerceUiSchemaValue(field, raw);
  };

  const updateField = (field, rawNext) => {
    const coerced = coerceUiSchemaValue(field, rawNext);
    setParams(old => ({
      ...old,
      custom_params: {
        ...(old?.custom_params || {}),
        [field.key]: coerced,
      },
    }));
  };

  const resetDefaults = () => {
    const defaults = extractDefaultCustomParams(workflow);
    setParams(old => ({
      ...old,
      custom_params: defaults,
    }));
    onNotice?.('已恢复工作流扩展参数默认值');
  };

  const renderControl = field => {
    const val = readFieldValue(field);

    if (field.type === 'slider') {
      const min = field.min ?? 0;
      const max = field.max ?? 1;
      const step = field.step ?? 0.05;
      return (
        <div key={field.key} className="stack" style={{ gap: '4px' }} data-custom-param={field.key}>
          <div className="row between" style={{ gap: '8px' }}>
            <span className="small">{field.label}</span>
            <span className="pill tone-muted">{val}</span>
          </div>
          <div className="weight-control" style={{ marginTop: 0 }}>
            <input
              aria-label={`${field.label} 滑杆`}
              type="range"
              min={min}
              max={max}
              step={step}
              value={val}
              onChange={e => updateField(field, e.target.value)}
            />
            <input
              aria-label={field.label}
              type="number"
              min={min}
              max={max}
              step={step}
              value={val}
              onChange={e => updateField(field, e.target.value)}
            />
          </div>
          {field.hint && <small className="muted">{field.hint}</small>}
        </div>
      );
    }

    if (field.type === 'number') {
      return (
        <div key={field.key} data-custom-param={field.key}>
          <NumberField
            label={field.label}
            hint={field.hint}
            min={field.min}
            max={field.max}
            step={field.step}
            value={val}
            onChange={nextVal => updateField(field, nextVal)}
          />
        </div>
      );
    }

    if (field.type === 'select') {
      const opts = (field.options || []).map(normalizeSelectOption);
      return (
        <div key={field.key} data-custom-param={field.key}>
          <Field label={field.label} hint={field.hint}>
            <select
              aria-label={field.label}
              value={String(val ?? '')}
              onChange={e => updateField(field, e.target.value)}
            >
              {opts.map(opt => (
                <option key={String(opt.value)} value={String(opt.value)}>
                  {opt.label}
                </option>
              ))}
            </select>
          </Field>
        </div>
      );
    }

    if (field.type === 'boolean') {
      return (
        <div key={field.key} className="stack" style={{ gap: '4px' }} data-custom-param={field.key}>
          <label className="row" style={{ gap: '8px', cursor: 'pointer' }}>
            <input
              type="checkbox"
              aria-label={field.label}
              checked={Boolean(val)}
              onChange={e => updateField(field, e.target.checked)}
            />
            <span>{field.label}</span>
          </label>
          {field.hint && <small className="muted">{field.hint}</small>}
        </div>
      );
    }

    if (field.type === 'textarea') {
      return (
        <div key={field.key} data-custom-param={field.key}>
          <Field label={field.label} hint={field.hint}>
            <textarea
              className="prompt"
              rows={2}
              aria-label={field.label}
              value={String(val ?? '')}
              onChange={e => updateField(field, e.target.value)}
            />
          </Field>
        </div>
      );
    }

    return (
      <div key={field.key} data-custom-param={field.key}>
        <Field label={field.label} hint={field.hint}>
          <input
            type="text"
            aria-label={field.label}
            value={String(val ?? '')}
            onChange={e => updateField(field, e.target.value)}
          />
        </Field>
      </div>
    );
  };

  return (
    <Section
      title="工作流扩展参数"
      action={
        <Button className="mini-btn" onClick={resetDefaults}>
          <RotateCcw size={13} />
          恢复默认
        </Button>
      }
    >
      <div className="stack" style={{ gap: '12px' }} data-workflow-custom-params>
        {groups.map(([groupName, fields]) => (
          <div key={groupName} className="stack" style={{ gap: '10px' }}>
            {groups.length > 1 && <strong className="small muted">{groupName}</strong>}
            {fields.map(renderControl)}
          </div>
        ))}
      </div>
    </Section>
  );
}
