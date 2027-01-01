import React, { useEffect, useRef, useState } from 'react';
import { Check, ClipboardPaste, Copy, Eye, EyeOff, KeyRound, Plug, Plus, Terminal, Trash2, X } from 'lucide-react';
import { api, enc, IS_DEMO, list, post, remove } from '../api';
import { Button, ErrorBox, IconButton, Modal, useCopyFeedback } from '../ui';
import { copyToClipboard, pasteInto } from '../clipboard';
import { buildCivitaiApiSnippets } from '../civitaiHelpers';
import { buildAgentGuide, buildMcpConfig, checkMcpConnection, MCP_FORMATS, normalizeApiKey, validApiKey } from '../agentAccess';
import './agent-access.css';

const API_SNIPPET_SCENARIOS = [
  ['pull', '拉取 Civitai 模型', 'POST /api/civitai/pull'],
  ['civitai_post', '发布 Civitai 帖子', 'POST /api/civitai/posts'],
  ['hf_upload', '上传至 HuggingFace', 'POST /api/huggingface/upload'],
  ['generate_v1', 'OpenAI 生图 + LoRA', 'POST /v1/images/generations'],
  ['generate_tasks', '原生任务 + LoRA', 'POST /api/tasks'],
];

function ManualCopy({ value, onClose }) {
  const text = useRef(null);
  useEffect(() => { text.current?.focus(); text.current?.select(); }, [value]);
  return (
    <Modal title="手动复制" onClose={onClose}>
      <div className="stack">
        <small role="alert">浏览器未允许自动复制。请复制选中的内容，注意保护其中的密钥。</small>
        <textarea ref={text} rows={8} className="code" aria-label="待复制内容" readOnly value={value}
          onFocus={e => e.target.select()} />
        <Button onClick={onClose}><Check size={15} />关闭</Button>
      </div>
    </Modal>
  );
}

export default function AgentAccess({ title, available, setNotice }) {
  const [keys, setKeys] = useState([]);
  const [name, setName] = useState('');
  const [token, setToken] = useState('');
  const [reveal, setReveal] = useState(false);
  const [mode, setMode] = useState('mcp');
  const [format, setFormat] = useState('json');
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState('');
  const [hint, setHint] = useState('');
  const [manual, setManual] = useState('');
  const [requests, setRequests] = useState(null);
  const [tools, setTools] = useState([]);
  const [checking, setChecking] = useState(false);
  const [snippetTab, setSnippetTab] = useState('pull');
  const [snippetLang, setSnippetLang] = useState('curl');
  const [copied, flash] = useCopyFeedback(1800);
  const input = useRef(null);
  const probe = useRef(null);
  const origin = IS_DEMO ? 'http://127.0.0.1:8790' : window.location.origin;
  const endpoint = origin + '/mcp';
  const activeKeys = keys.filter(k => !k.revoked);
  const invalidKey = token && !validApiKey(token);
  const previewKey = invalidKey ? '' : token && !reveal ? 'ds-••••••••' : token;
  const snippet = value => buildCivitaiApiSnippets({ origin, apiKey: value })[snippetTab][snippetLang];
  const activeCode = snippet(previewKey);
  const snippetKey = snippetTab + ':' + snippetLang;
  const configWithKey = format !== 'codex' && !!token && !invalidKey;
  const load = async () => setKeys(list(await api('/api/keys')));
  useEffect(() => {
    load().catch(e => setError(e.message));
    return () => { probe.current?.abort(); probe.current = null; };
  }, []);

  const act = async fn => {
    setBusy(true);
    setError('');
    try { await fn(); } catch (e) { setError(e.message); } finally { setBusy(false); }
  };

  const changeToken = (value, message = '') => {
    probe.current?.abort();
    probe.current = null;
    setChecking(false);
    setTools([]);
    setError('');
    setHint(message);
    flash('');
    setToken(normalizeApiKey(value));
  };

  const copy = async (text, key) => {
    setError('');
    try {
      await copyToClipboard(text);
      flash(key);
      setNotice?.('已复制到剪贴板');
    } catch {
      setManual(text);
    }
  };

  const test = async () => {
    const controller = new AbortController();
    probe.current = controller;
    const timeout = setTimeout(() => controller.abort(), 12000);
    setError('');
    setChecking(true);
    setTools([]);
    try {
      const found = await checkMcpConnection(token, controller.signal);
      if (!controller.signal.aborted) setTools(found);
    } catch (e) {
      if (probe.current !== controller) return;
      if (controller.signal.aborted) setError('连接超时，请检查服务地址');
      else setError(e instanceof TypeError || e instanceof SyntaxError ? '连接失败，请检查服务和代理配置' : e.message);
    } finally {
      clearTimeout(timeout);
      if (probe.current === controller) setChecking(false);
    }
  };

  const create = () => act(async () => {
    const value = await post('/api/keys', { name: name.trim() });
    if (!value.key) throw new Error('响应中缺少密钥，请检查服务版本');
    setReveal(false);
    changeToken(value.key, '已创建密钥，仅本次可查看，请及时保存。');
    setName('');
    await load();
  });
  const revoke = key => {
    if (!confirm('撤销后，使用该密钥的 API 和 MCP 将立即失效。确认撤销？')) return;
    act(async () => {
      await remove('/api/keys/' + enc(key.id));
      if (key.prefix && token.startsWith(key.prefix)) changeToken('', '密钥已撤销');
      await load();
    });
  };

  return (
    <div className="agent-access stack">
      <strong className="row"><KeyRound size={16} />{title}</strong>
      <div className="input-action">
        <input placeholder="密钥名称（可选）" aria-label="密钥名称" maxLength={80} value={name} onChange={e => setName(e.target.value)} />
        <Button onClick={create} disabled={busy}><Plus size={15} />创建密钥</Button>
      </div>
      <div className="agent-key">
        <div className="input-action">
          <input ref={input} aria-label="接入密钥" type={reveal ? 'text' : 'password'} autoComplete="off"
            spellCheck={false} autoCapitalize="none" placeholder="已有的 ds- 密钥" value={token}
            onChange={e => changeToken(e.target.value)} />
          <IconButton label={reveal ? '隐藏密钥' : '显示密钥'} icon={reveal ? EyeOff : Eye}
            disabled={!token} onClick={() => setReveal(v => !v)} />
          {token && <IconButton label="清空密钥" icon={X} onClick={() => { changeToken(''); setReveal(false); }} />}
        </div>
        <div className="row">
          <Button onClick={async () => setHint(await pasteInto(input.current, changeToken))}><ClipboardPaste size={15} />粘贴</Button>
          <Button disabled={!token} onClick={() => copy(token, 'key')}>
            {copied === 'key' ? <Check size={15} /> : <Copy size={15} />}{copied === 'key' ? '已复制' : '复制密钥'}
          </Button>
        </div>
      </div>
      {hint && <small role="status">{hint}</small>}
      {invalidKey && <small role="alert">密钥格式不正确，请填写完整的 ds- 密钥</small>}
      <div className="row between wrap">
        <div className="api-lang-toggle" role="group" aria-label="接入方式">
          {['mcp', 'api'].map(k => <button key={k} type="button" aria-pressed={mode === k}
            className={mode === k ? 'active' : ''} onClick={() => setMode(k)}>
            {k === 'mcp' ? 'MCP' : 'API 示例'}
          </button>)}
        </div>
        <Button className="mini-btn" disabled={!!invalidKey} onClick={() => copy(buildAgentGuide(origin, token), 'guide')}>
          {copied === 'guide' ? <Check size={14} /> : <Copy size={14} />}
          {copied === 'guide' ? '已复制' : token ? '复制接入说明（含密钥）' : '复制 Agent 接入说明'}
        </Button>
      </div>
      {mode === 'mcp' ? (
        <>
          <div className="row between wrap agent-endpoint">
            <div><small className="muted">Streamable HTTP（93 个全站业务工具）</small><code>{endpoint}</code></div>
            <Button className="mini-btn" onClick={() => copy(endpoint, 'endpoint')}>
              {copied === 'endpoint' ? <Check size={14} /> : <Copy size={14} />}
              {copied === 'endpoint' ? '已复制' : '复制地址'}
            </Button>
          </div>
          <small className="muted">
            覆盖绘图/LLM 双运行时（支持多账号并发抢 GPU 抢到即停）、CU 账本、LLM 对话、工作流 ui_schema、任务队列、模型库/Civitai/HF、图库/视频拼接、漫画书架、四阶段创作工坊与扩展热重载。
          </small>
          <div className="row between wrap">
            <select aria-label="MCP 客户端" value={format} onChange={e => { setFormat(e.target.value); flash(''); }}>
              {Object.entries(MCP_FORMATS).map(([key, [label]]) => <option key={key} value={key}>{label}</option>)}
            </select>
            <Button onClick={test} disabled={checking || !token || !!invalidKey || IS_DEMO || available === false}>
              <Plug size={15} />{checking ? '连接中…' : '测试连接'}
            </Button>
          </div>
          {IS_DEMO ? <small role="status">演示模式仅展示配置模板，测试需使用正式服务。</small>
            : available === false ? <small role="alert">当前后端未安装 MCP 依赖。</small>
            : tools.length > 0 && <details className="agent-tools">
              <summary role="status">已连接 · {tools.length} 个工具</summary>
              <div className="row wrap">{tools.map(tool => <code key={tool}>{tool}</code>)}</div>
            </details>}
          <div className="api-snippet-box">
            <div className="api-snippet-head wrap">
              <code className="muted small">{MCP_FORMATS[format][1]}</code>
              <Button primary className="mini-btn" disabled={!!invalidKey && format !== 'codex'} onClick={() => copy(buildMcpConfig(origin, format, token), 'mcp')}>
                {copied === 'mcp' ? <Check size={14} /> : <Copy size={14} />}
                {copied === 'mcp' ? '已复制' : configWithKey ? '复制 MCP 配置（含密钥）' : '复制 MCP 配置'}
              </Button>
            </div>
            <pre className="api-snippet-pre"><code>{buildMcpConfig(origin, format, previewKey)}</code></pre>
          </div>
          {format === 'codex' && <small>环境变量 DRAWING_API_KEY 使用同一把 ds- 密钥。</small>}
          {!IS_DEMO && !window.isSecureContext && <small className="agent-warning">当前地址使用明文 HTTP。跨网络接入建议使用 HTTPS 或本机隧道。</small>}
        </>
      ) : (
          <div className="api-snippets-panel stack" style={{ gap: '8px' }}>
            <div className="row between wrap agent-endpoint">
              <div><small className="muted">OpenAI API</small><code>{origin}/v1</code></div>
              <Button className="mini-btn" onClick={() => copy(origin + '/v1', 'api-url')}>
                {copied === 'api-url' ? <Check size={14} /> : <Copy size={14} />}
                {copied === 'api-url' ? '已复制' : '复制地址'}
              </Button>
            </div>
            <div className="row between wrap" style={{ gap: '8px' }}>
              <span className="row" style={{ gap: '6px' }}>
                <Terminal size={14} aria-hidden="true" />
                <strong className="small">Civitai 与 LoRA 生图</strong>
              </span>
              <div className="api-lang-toggle" role="tablist" aria-label="示例代码语言">
                <button
                  type="button"
                  role="tab"
                  aria-selected={snippetLang === 'curl'}
                  className={snippetLang === 'curl' ? 'active' : ''}
                  onClick={() => setSnippetLang('curl')}
                >
                  cURL
                </button>
                <button
                  type="button"
                  role="tab"
                  aria-selected={snippetLang === 'python'}
                  className={snippetLang === 'python' ? 'active' : ''}
                  onClick={() => setSnippetLang('python')}
                >
                  Python
                </button>
              </div>
            </div>

            <div className="chips scroll" role="tablist" aria-label="API 示例场景">
              {API_SNIPPET_SCENARIOS.map(([id, label]) => (
                <button
                  key={id}
                  type="button"
                  role="tab"
                  aria-selected={snippetTab === id}
                  className={snippetTab === id ? 'selected' : ''}
                  onClick={() => setSnippetTab(id)}
                >
                  {label}
                </button>
              ))}
            </div>

            <div className="api-snippet-box">
              <div className="api-snippet-head">
                <code className="muted small">
                  {API_SNIPPET_SCENARIOS.find(([id]) => id === snippetTab)?.[2]}
                </code>
                <Button className="mini-btn" disabled={!!invalidKey} onClick={() => copy(snippet(token), snippetKey)}>
                  {copied === snippetKey ? <Check size={13} /> : <Copy size={13} />}
                  {copied === snippetKey ? '已复制' : token ? '复制代码（含密钥）' : '一键复制'}
                </Button>
              </div>
              <pre className="api-snippet-pre"><code>{activeCode}</code></pre>
            </div>

          </div>

      )}
      {!token && <small className="muted">配置中的 ds-your-api-key 为占位符</small>}
      <ErrorBox error={error} />
      <div className="key-list">
        {activeKeys.map(k => (
          <div className="row between" key={k.id}>
            <span>
              <strong>{k.name || '未命名密钥'}</strong>
              <small>{k.prefix || k.id.slice(0, 12)}…</small>
            </span>
            <IconButton icon={Trash2} label="撤销 API 密钥" onClick={() => revoke(k)} disabled={busy} />
          </div>
        ))}
        {!activeKeys.length && <small className="muted">尚未创建密钥</small>}
      </div>
      <Button disabled={busy} onClick={() => act(async () => setRequests(list(await api('/api/requests'))))}>查看请求日志</Button>
      {requests && (
        <div className="logs">
          {requests.length ? requests.slice(0, 30).map((r, i) => (
            <div key={i}>{r.path} · HTTP {r.status} · {r.duration}s</div>
          )) : '暂无 API 请求记录'}
        </div>
      )}
      {manual && <ManualCopy value={manual} onClose={() => setManual('')} />}
    </div>
  );
}
