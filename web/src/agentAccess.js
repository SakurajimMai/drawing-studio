export const KEY_PLACEHOLDER = 'ds-your-api-key';
export const MCP_FORMATS = {
  json: ['通用 JSON', 'mcpServers'],
  claude: ['Claude Code', '.mcp.json'],
  vscode: ['VS Code', '.vscode/mcp.json'],
  codex: ['Codex', '~/.codex/config.toml'],
};

export function normalizeApiKey(value) {
  return String(value || '').trim().replace(/^Bearer\s+/i, '');
}

export function validApiKey(key) {
  return /^ds-[a-zA-Z0-9_-]+$/.test(key) && key !== KEY_PLACEHOLDER;
}

export function buildMcpConfig(origin, format, token) {
  const url = origin + '/mcp';
  if (format === 'codex') {
    return [
      '[mcp_servers.drawing-studio]',
      'url = ' + JSON.stringify(url),
      'bearer_token_env_var = "DRAWING_API_KEY"',
    ].join('\n');
  }
  const server = {
    type: 'http', url, headers: { Authorization: 'Bearer ' + (token || KEY_PLACEHOLDER) },
  };
  return JSON.stringify({
    [format === 'vscode' ? 'servers' : 'mcpServers']: { 'drawing-studio': server },
  }, null, 2);
}

export function buildAgentGuide(origin, token) {
  return [
    'Drawing Studio Base URL: ' + origin,
    'MCP (Streamable HTTP · 93 typed tools across all 8 studio domains, incl. multi-account GPU race): ' + origin + '/mcp',
    'OpenAI Base URL (/v1 · LLM Chat/Responses & Image Generation): ' + origin + '/v1',
    'Native Tasks & Workflows API: POST ' + origin + '/api/tasks | GET ' + origin + '/api/workflows',
    'Gallery, Manga & Creative Studio API: GET ' + origin + '/api/gallery | GET ' + origin + '/api/manga | POST ' + origin + '/api/studio/comics',
    'Civitai Pull & Post API: POST ' + origin + '/api/civitai/pull | POST ' + origin + '/api/civitai/posts',
    'HuggingFace Pull & Upload API: POST ' + origin + '/api/huggingface/pull | POST ' + origin + '/api/huggingface/upload',
    'Auth Header: Authorization: Bearer ' + (token || KEY_PLACEHOLDER),
  ].join('\n');
}

// Do not let a failed API key test log out the user's current browser session.
export async function checkMcpConnection(key, signal) {
  if (!validApiKey(key)) throw new Error('请先创建或填写有效的 ds- 密钥');
  const headers = {
    Accept: 'application/json, text/event-stream',
    'Content-Type': 'application/json',
    Authorization: 'Bearer ' + key,
  };
  const rpc = async (id, method, params) => {
    const response = await fetch('/mcp', {
      method: 'POST', headers, credentials: 'omit', redirect: 'error', signal,
      body: JSON.stringify({ jsonrpc: '2.0', ...(id == null ? {} : { id }), method, params }),
    });
    if (response.status === 401) throw new Error('密钥无效或已撤销');
    if (response.status === 403) throw new Error('来源校验失败，请检查代理转发的 Host 和协议');
    if (response.status === 503) throw new Error('此服务尚未启用 MCP');
    if (!response.ok) throw new Error('MCP 请求失败（HTTP ' + response.status + '）');
    if (id == null) return;
    const packet = await response.json();
    if (packet.jsonrpc !== '2.0' || packet.id !== id || !packet.result) throw new Error('MCP 响应无效');
    return packet.result;
  };
  const info = await rpc(1, 'initialize', {
    protocolVersion: '2025-11-25', capabilities: {}, clientInfo: { name: 'drawing-studio-settings', version: '1.0' },
  });
  if (!info.capabilities?.tools || !info.protocolVersion) throw new Error('服务未提供 MCP 工具');
  headers['MCP-Protocol-Version'] = info.protocolVersion;
  await rpc(null, 'notifications/initialized', {});
  const { tools } = await rpc(2, 'tools/list', {});
  if (!Array.isArray(tools) || !tools.length) throw new Error('未发现可用工具');
  return tools.map(tool => tool.name);
}
