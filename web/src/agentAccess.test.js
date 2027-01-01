import assert from 'node:assert/strict';
import test from 'node:test';
import { buildAgentGuide, buildMcpConfig, checkMcpConnection, normalizeApiKey } from './agentAccess.js';
import { copyToClipboard, pasteInto } from './clipboard.js';

const origin = 'https://studio.example:8790';
const key = 'ds-example_only';

test('agent and MCP config use the existing Bearer key and origin, with separate VS Code and Codex formats', () => {
  assert.equal(normalizeApiKey('  Bearer ' + key + '\n'), key);
  for (const format of ['json', 'claude', 'vscode']) {
    const cfg = JSON.parse(buildMcpConfig(origin, format, key));
    const entry = (format === 'vscode' ? cfg.servers : cfg.mcpServers)['drawing-studio'];
    assert.deepEqual(entry, { type: 'http', url: origin + '/mcp', headers: { Authorization: 'Bearer ' + key } });
  }
  const toml = buildMcpConfig(origin, 'codex', key);
  assert.match(toml, /bearer_token_env_var = "DRAWING_API_KEY"/);
  assert.equal(toml.includes(key), false);
  const guide = buildAgentGuide(origin, key);
  assert.ok(guide.includes(origin + '/mcp'));
  assert.ok(guide.includes('93 typed tools'));
  assert.ok(buildMcpConfig(origin, 'json', '').includes('ds-your-api-key'));
});

test('connection probe authenticates every MCP request without cookies and does not call tools', async t => {
  const calls = [];
  t.mock.method(globalThis, 'fetch', async (url, options) => {
    const rpc = JSON.parse(options.body);
    calls.push(rpc.method);
    assert.equal(url, '/mcp');
    assert.equal(options.credentials, 'omit');
    assert.equal(options.redirect, 'error');
    assert.equal(options.headers.Authorization, 'Bearer ' + key);
    if (rpc.method !== 'initialize') assert.equal(options.headers['MCP-Protocol-Version'], '2025-11-25');
    if (!rpc.id) return new Response(null, { status: 202 });
    const result = rpc.id === 1 ? { protocolVersion: '2025-11-25', capabilities: { tools: {} } } : { tools: [{ name: 'studio_status' }] };
    return Response.json({ jsonrpc: '2.0', id: rpc.id, result });
  });
  assert.deepEqual(await checkMcpConnection(key), ['studio_status']);
  assert.deepEqual(calls, ['initialize', 'notifications/initialized', 'tools/list']);
});

test('connection failures provide readable errors without exposing key material', async t => {
  t.mock.method(globalThis, 'fetch', async () => new Response(key, { status: 401 }));
  await assert.rejects(checkMcpConnection(key), /密钥无效或已撤销/);
  await assert.rejects(checkMcpConnection('ds-your-api-key'), /有效/);
});

test('clipboard writes and reads use the native API when available', async t => {
  let copied = '';
  t.mock.getter(globalThis, 'navigator', () => ({ clipboard: {
    writeText: async text => { copied = text; }, readText: async () => copied,
  } }));
  await copyToClipboard('line 1\nline 2');
  let pasted;
  assert.equal(await pasteInto(null, text => { pasted = text; }), '已粘贴');
  assert.equal(pasted, 'line 1\nline 2');
});

test('denied clipboard writes select and remove a temporary textarea, restoring original focus', async t => {
  t.mock.getter(globalThis, 'navigator', () => ({ clipboard: {
    writeText: async () => { throw new Error('denied'); },
    readText: async () => { throw new Error('denied'); },
  } }));
  const events = [];
  const activeElement = { focus: () => events.push('focus'), select: () => events.push('select') };
  const input = {
    style: {}, setAttribute() {}, focus() {}, select() {}, setSelectionRange(a, b) { events.push([a,b]); },
    remove() { events.push('removed'); },
  };
  const doc = {
    activeElement, createElement: () => input, body: { appendChild() {} },
    execCommand(cmd) { events.push(cmd); return true; },
  };
  globalThis.document = doc;
  t.after(() => { delete globalThis.document; });
  await copyToClipboard('abc');
  assert.deepEqual(events, [[0,3], 'copy', 'removed', 'focus']);
  doc.execCommand = () => false;
  await assert.rejects(copyToClipboard('abc'), /手动复制/);
  const hint = await pasteInto(activeElement, () => assert.fail('must preserve original text'));
  assert.match(hint, /手动粘贴/);
  assert.deepEqual(events.slice(-2), ['focus', 'select']);
});
