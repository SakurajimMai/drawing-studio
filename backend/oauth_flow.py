"""Self-contained Google OAuth2 authorization manager for Colab and Google Drive."""
from __future__ import annotations

import asyncio
import base64
import hashlib
import html
import inspect
import json
import os
import secrets
import time
from pathlib import Path
from urllib.parse import parse_qs, urlencode, urlsplit

import httpx

from .runtime import (
    AdapterError,
    DEFAULT_COLAB_ACCOUNT_ID,
    ROOT,
    normalize_colab_account_id,
    parse_expires_at,
    private_json,
)

GOOGLE_AUTH_URL = 'https://accounts.google.com/o/oauth2/v2/auth'
GOOGLE_TOKEN_URL = 'https://oauth2.googleapis.com/token'
GOOGLE_DEVICE_CODE_URL = 'https://oauth2.googleapis.com/device/code'
ALLOWED_GOOGLE_TOKEN_URIS = frozenset({
    GOOGLE_TOKEN_URL,
    'https://accounts.google.com/o/oauth2/token',
})
GOOGLE_USERINFO_URL = 'https://www.googleapis.com/oauth2/v2/userinfo'
GOOGLE_DRIVE_ABOUT_URL = 'https://www.googleapis.com/drive/v3/about'

DEFAULT_MANUAL_REDIRECT_URI = 'http://127.0.0.1:8765/callback'
ADC_REDIRECT_URI = 'https://sdk.cloud.google.com/applicationdefaultauthcode.html'
LOOPBACK_HOSTS = frozenset({'127.0.0.1', 'localhost', '::1'})
FLOW_TTL_SECONDS = 900
MAX_PENDING_FLOWS = 64

VALID_PURPOSES = ('colab', 'drive')

DRIVE_FILE_SCOPES = [
    'https://www.googleapis.com/auth/drive.file',
    'https://www.googleapis.com/auth/userinfo.email',
    'openid',
]

DEFAULT_SCOPES = {
    'drive': [
        'https://www.googleapis.com/auth/drive',
        'https://www.googleapis.com/auth/userinfo.email',
        'openid',
    ],
    'colab': [
        'openid',
        'https://www.googleapis.com/auth/userinfo.email',
        'https://www.googleapis.com/auth/userinfo.profile',
        'https://www.googleapis.com/auth/cloud-platform',
        'https://www.googleapis.com/auth/colaboratory',
    ],
}


def validate_purpose(purpose: str) -> str:
    value = str(purpose or '').strip().lower()
    if value not in VALID_PURPOSES:
        raise ValueError(f'不支持的授权目标：{purpose}（仅支持 colab 或 drive）')
    return value


def mask_client_id(client_id: str | None) -> str:
    cid = str(client_id or '').strip()
    if not cid:
        return ''
    if len(cid) <= 16:
        return cid[:4] + '***' + cid[-2:]
    return f'{cid[:8]}...{cid[-16:]}'


def pkce_pair() -> tuple[str, str]:
    verifier = base64.urlsafe_b64encode(secrets.token_bytes(48)).decode('ascii').rstrip('=')
    digest = hashlib.sha256(verifier.encode('ascii')).digest()
    challenge = base64.urlsafe_b64encode(digest).decode('ascii').rstrip('=')
    return verifier, challenge


def parse_client_config(raw) -> dict:
    """Parse Google OAuth client JSON (flat, {'installed': ...}, or {'web': ...})."""
    if raw is None or raw == '':
        return {'client_id': '', 'client_secret': '', 'redirect_uris': [], 'client_kind': ''}
    data = json.loads(raw) if isinstance(raw, str) else raw
    if not isinstance(data, dict):
        raise ValueError('OAuth 客户端配置必须是 JSON 对象')
    section = data.get('installed') or data.get('web') or data
    if not isinstance(section, dict):
        raise ValueError('OAuth 客户端配置结构无效')
    if 'installed' in data:
        client_kind = 'installed'
    elif 'web' in data:
        client_kind = 'web'
    else:
        client_kind = str(section.get('client_kind') or 'flat').strip() or 'flat'
    client_id = str(section.get('client_id') or '').strip()
    client_secret = str(section.get('client_secret') or '').strip()
    redirects = section.get('redirect_uris') if isinstance(section.get('redirect_uris'), list) else []
    redirect_uris = [str(u).strip() for u in redirects if isinstance(u, str) and u.strip()]
    return {
        'client_id': client_id,
        'client_secret': client_secret,
        'redirect_uris': redirect_uris,
        'client_kind': client_kind,
    }


def extract_code_and_state(code_or_url: str) -> tuple[str, str | None]:
    """Extract OAuth authorization code and optional state from a pasted code or callback URL."""
    raw = str(code_or_url or '').strip()
    if not raw:
        raise ValueError('请填写授权码或包含 code= 的回调完整地址')
    if raw.startswith(('http://', 'https://')) or '?' in raw or 'code=' in raw or 'error=' in raw:
        query = urlsplit(raw).query if '://' in raw else raw.lstrip('?')
        if not query and raw.startswith(('http://', 'https://')):
            query = urlsplit(raw).fragment
        params = parse_qs(query, keep_blank_values=False)
        if params.get('error'):
            err = params['error'][0]
            desc = params.get('error_description', [''])[0]
            detail = f'{err}: {desc}' if desc else err
            raise ValueError(f'Google 授权被拒绝或取消（{detail}）')
        codes = params.get('code') or []
        if not codes:
            raise ValueError('未能从回调地址中解析出 code 参数，请确认粘贴了完整跳转链接')
        states = params.get('state') or []
        return codes[0].strip(), (states[0].strip() if states else None)
    return raw, None


def extract_request_host(request) -> str:
    """Extract lowercase hostname (without port or IPv6 brackets) from a FastAPI/Starlette Request."""
    if request is None:
        return ''
    headers = getattr(request, 'headers', {}) or {}
    raw_host = headers.get('x-forwarded-host') or headers.get('host') or getattr(getattr(request, 'url', None), 'netloc', '')
    netloc = str(raw_host or '').split(',')[0].strip()
    if not netloc:
        return ''
    try:
        parsed_host = urlsplit(f'//{netloc}').hostname
        if parsed_host:
            return parsed_host.strip().lower()
    except ValueError:
        pass
    if netloc.startswith('[') and ']' in netloc:
        return netloc[1:netloc.index(']')].strip().lower()
    return netloc.split(':', 1)[0].strip().lower()


def resolve_callback_url(request, purpose: str) -> str:
    purpose = validate_purpose(purpose)
    if request is None:
        return f'/api/oauth/{purpose}/callback'
    headers = getattr(request, 'headers', {}) or {}
    raw_proto = headers.get('x-forwarded-proto') or getattr(request.url, 'scheme', 'http') or 'http'
    proto = raw_proto.split(',')[0].strip() or 'http'
    raw_host = headers.get('x-forwarded-host') or headers.get('host') or getattr(request.url, 'netloc', '')
    host = raw_host.split(',')[0].strip()
    if not host:
        return f'/api/oauth/{purpose}/callback'
    return f'{proto}://{host}/api/oauth/{purpose}/callback'


def _normalize_scopes(raw_scopes, purpose: str) -> list[str]:
    if isinstance(raw_scopes, str):
        items = [s for s in raw_scopes.replace(',', ' ').split() if s]
        return items or list(DEFAULT_SCOPES[purpose])
    if isinstance(raw_scopes, list):
        items = [str(s).strip() for s in raw_scopes if str(s).strip()]
        return items or list(DEFAULT_SCOPES[purpose])
    return list(DEFAULT_SCOPES[purpose])


def _resolve_scopes(data: dict, purpose: str) -> list[str]:
    raw_scopes = data.get('scopes')
    if raw_scopes is not None:
        if isinstance(raw_scopes, str) and raw_scopes.strip():
            return _normalize_scopes(raw_scopes, purpose)
        if isinstance(raw_scopes, list) and any(str(s).strip() for s in raw_scopes):
            return _normalize_scopes(raw_scopes, purpose)
    if purpose == 'drive' and str(data.get('scope_mode') or '').strip().lower() == 'drive_file':
        return list(DRIVE_FILE_SCOPES)
    return list(DEFAULT_SCOPES[purpose])


def render_oauth_result_html(
    *,
    ok: bool,
    purpose: str,
    account_email: str = '',
    error: str = '',
    account_id: str | None = None,
    post_message: bool = False,
) -> str:
    label = 'Google Colab' if purpose == 'colab' else 'Google Drive'
    if ok:
        title = f'{label} 授权成功'
        msg = 'Google Drive / Colab 授权成功，Drawing Studio 已自动完成登录，现在可以关闭此页面'
        sub = f'已绑定账号：{html.escape(account_email)}' if account_email else '授权凭据已安全保存至本地 Drawing Studio。'
        badge_bg, badge_fg, badge_text = '#dcfce7', '#15803d', 'SUCCESS'
    else:
        title = f'{label} 授权未完成'
        msg = html.escape(error or '授权未完成，请返回 Drawing Studio 重试')
        sub = '你可以关闭此页面并返回 Drawing Studio 重新发起授权。'
        badge_bg, badge_fg, badge_text = '#fee2e2', '#b91c1c', 'ERROR'
    safe_title = html.escape(title)
    if post_message:
        msg_payload = {
            'type': 'studio:oauth-complete',
            'purpose': purpose,
            'ok': ok,
            'account_email': account_email,
            'error': error,
        }
        if account_id:
            msg_payload['account_id'] = account_id
        payload_json = json.dumps(msg_payload, ensure_ascii=False).replace('<', '\\u003c')
        script_body = f"""(function () {{
      var msg = {payload_json};
      try {{
        if (window.opener && window.location && window.location.origin) {{
          window.opener.postMessage(msg, window.location.origin);
        }}
      }} catch (e) {{}}
      if (msg.ok) {{
        setTimeout(function () {{ try {{ window.close(); }} catch (e) {{}} }}, 1200);
      }}
    }})();"""
    else:
        script_body = 'setTimeout(() => { try { window.close(); } catch (e) {} }, 1200);' if ok else ''
    return f"""<!doctype html>
<html lang="zh-CN">
<head>
  <meta charset="utf-8" />
  <meta name="viewport" content="width=device-width, initial-scale=1.0" />
  <title>{safe_title}</title>
  <style>
    body {{ font-family: -apple-system, BlinkMacSystemFont, "Segoe UI", sans-serif; margin: 0; min-height: 100vh; display: grid; place-items: center; background: #f6f7f9; color: #15171c; padding: 20px; }}
    .card {{ max-width: 480px; width: 100%; background: #fff; border: 1px solid #e2e6ed; border-radius: 14px; padding: 24px; box-shadow: 0 8px 28px rgba(0,0,0,.06); }}
    .badge {{ display: inline-block; padding: 4px 10px; border-radius: 999px; font-size: 12px; font-weight: 700; background: {badge_bg}; color: {badge_fg}; margin-bottom: 12px; }}
    h1 {{ font-size: 18px; margin: 0 0 10px; }}
    p {{ font-size: 14px; line-height: 1.6; color: #374151; margin: 0 0 12px; word-break: break-word; }}
    .sub {{ font-size: 13px; color: #6b7280; margin-bottom: 16px; }}
    button {{ border: 1px solid #d1d5db; background: #14171f; color: #fff; border-radius: 9px; padding: 8px 14px; font-size: 13px; cursor: pointer; }}
  </style>
</head>
<body>
  <div class="card">
    <span class="badge">{badge_text}</span>
    <h1>{safe_title}</h1>
    <p>{msg}</p>
    <p class="sub">{sub}</p>
    <button type="button" onclick="window.close()">关闭页面</button>
  </div>
  <script>
    {script_body}
  </script>
</body>
</html>"""


_loopback_html_page = render_oauth_result_html


def _extract_oauth_error_detail(payload: dict | None) -> str:
    if not isinstance(payload, dict):
        return ''
    return str(payload.get('error_description') or payload.get('error') or '').strip()


def _enrich_client_from_candidates(target: dict, candidates: list[dict]) -> dict:
    out = dict(target)
    cid = out.get('client_id')
    if not cid:
        return out
    for cand in candidates:
        if cand['client_id'] == cid:
            if not out.get('client_secret') and cand.get('client_secret'):
                out['client_secret'] = cand['client_secret']
            if (not out.get('client_kind') or out['client_kind'] == 'flat') and cand.get('client_kind') in ('installed', 'web'):
                out['client_kind'] = cand['client_kind']
            if not out.get('redirect_uris') and cand.get('redirect_uris'):
                out['redirect_uris'] = list(cand['redirect_uris'])
    out['client_kind'] = out.get('client_kind') or 'flat'
    return out


class OAuthFlowManager:
    """Manages interactive OAuth2 PKCE / Loopback / Device / Web callback / JSON import flows."""

    def __init__(self, runtime, drive, *, http_client_factory=None, time_fn=time.time, on_complete=None):
        self.runtime = runtime
        self.drive = drive
        self.http_client_factory = http_client_factory or (lambda timeout=30: httpx.AsyncClient(timeout=timeout))
        self.time_fn = time_fn
        self.on_complete = on_complete
        self._flows: dict[str, dict] = {}
        self._state_index: dict[str, str] = {}
        self._completed_flows: dict[str, dict] = {}
        self._loopback_servers: dict[str, asyncio.AbstractServer] = {}

    def _adapter(self, purpose: str):
        purpose = validate_purpose(purpose)
        adapter = self.runtime if purpose == 'colab' else self.drive
        if adapter is None:
            raise AdapterError(f'{purpose} 模块尚未初始化')
        return adapter

    def _oauth(self, purpose: str, account_id: str | None = None):
        oauth = self._adapter(purpose).oauth
        if purpose == 'colab' and account_id is not None:
            return oauth.for_account(account_id)
        return oauth

    def _resolve_account_id(self, purpose: str, account_id: str | None = None) -> str | None:
        if purpose != 'colab':
            return None
        if account_id is None or str(account_id).strip() == '':
            return self._adapter('colab').oauth.active_account_id
        return normalize_colab_account_id(account_id)

    def _read_record(self, purpose: str, account_id: str | None = None) -> dict | None:
        oauth = self._oauth(purpose, account_id=account_id)
        try:
            if not oauth.path.is_file():
                return None
            data = json.loads(oauth.path.read_text(encoding='utf-8'))
            return data if isinstance(data, dict) else None
        except (OSError, ValueError):
            return None

    def _safe_read_record(self, purpose: str, account_id: str | None = None) -> dict | None:
        try:
            return self._read_record(purpose, account_id=account_id)
        except AdapterError:
            return None

    def _shared_client_path(self) -> Path:
        if self.drive is not None:
            return self._oauth('drive')._base_path().parent / 'oauth_client.json'
        if self.runtime is not None:
            return self._oauth('colab')._base_path().parent / 'oauth_client.json'
        return (ROOT / 'config' / 'private' / 'oauth_client.json').expanduser()

    def _read_shared_client(self) -> dict | None:
        path = self._shared_client_path()
        try:
            if not path.is_file():
                return None
            parsed = parse_client_config(path.read_text(encoding='utf-8'))
            return parsed if parsed.get('client_id') else None
        except (OSError, ValueError):
            return None

    def _auto_discover_client_file(self) -> dict | None:
        dirs = []
        shared_parent = self._shared_client_path().parent
        dirs.append(shared_parent)
        root_dir = Path(os.environ.get('DRAWING_ROOT') or ROOT).expanduser()
        data_dir = Path(os.environ.get('DRAWING_DATA') or (root_dir / 'data')).expanduser()
        for extra in (data_dir, root_dir):
            if extra not in dirs:
                dirs.append(extra)
        for folder in dirs:
            try:
                if not folder.is_dir():
                    continue
                for candidate in sorted(folder.glob('client_secret*.json')):
                    if not candidate.is_file():
                        continue
                    try:
                        parsed = parse_client_config(candidate.read_text(encoding='utf-8'))
                    except (OSError, ValueError):
                        continue
                    if parsed.get('client_id'):
                        return parsed
            except OSError:
                continue
        return None

    def _env_client(self, purpose: str) -> tuple[str, str]:
        prefix = 'DRAWING_' + purpose.upper()
        cid = os.environ.get(prefix + '_CLIENT_ID', '').strip()
        secret = os.environ.get(prefix + '_CLIENT_SECRET', '').strip()
        return cid, secret

    def _global_env_client(self) -> tuple[str, str]:
        for prefix in ('DRAWING_OAUTH', 'DRAWING_GOOGLE'):
            cid = os.environ.get(prefix + '_CLIENT_ID', '').strip()
            if cid:
                secret = os.environ.get(prefix + '_CLIENT_SECRET', '').strip()
                return cid, secret
        return '', ''

    def _persist_shared_client_fields(
        self,
        *,
        client_id: str,
        client_secret: str = '',
        client_kind: str = 'flat',
        redirect_uris: list[str] | None = None,
    ) -> None:
        record = {
            'client_id': client_id,
            'client_kind': str(client_kind or 'flat').strip() or 'flat',
            'redirect_uris': list(redirect_uris or []),
            'updated_at': self.time_fn(),
        }
        if client_secret:
            record['client_secret'] = client_secret
        private_json(self._shared_client_path(), record)

    def shared_client_status(self) -> dict:
        g_cid, g_sec = self._global_env_client()
        env_cand = {'client_id': g_cid, 'client_secret': g_sec, 'client_kind': 'flat'} if g_cid else None
        for cand, source in (
            (self._read_shared_client(), 'shared'),
            (env_cand, 'env'),
            (self._auto_discover_client_file(), 'auto_file'),
        ):
            if cand and cand.get('client_id'):
                return {
                    'configured': True,
                    'client_id_preview': mask_client_id(cand['client_id']),
                    'has_client_secret': bool(cand.get('client_secret')),
                    'client_kind': cand.get('client_kind') or 'flat',
                    'source': source,
                }
        return {
            'configured': False,
            'client_id_preview': '',
            'has_client_secret': False,
            'client_kind': '',
            'source': '',
        }

    def save_shared_client(self, payload: dict | None) -> dict:
        data = payload if isinstance(payload, dict) else {}
        existing_shared = self._read_shared_client() or {}
        has_explicit_secret = False

        if data.get('client_json'):
            parsed = parse_client_config(data.get('client_json'))
            client_id = parsed['client_id']
            client_secret = parsed['client_secret']
            client_kind = str(data.get('client_kind') or parsed['client_kind'] or 'flat').strip() or 'flat'
            redirect_uris = parsed['redirect_uris']
            has_explicit_secret = True
        elif 'installed' in data or 'web' in data:
            parsed = parse_client_config(data)
            client_id = parsed['client_id']
            client_secret = parsed['client_secret']
            client_kind = parsed['client_kind']
            redirect_uris = parsed['redirect_uris']
            has_explicit_secret = True
        else:
            client_id = str(data.get('client_id') or '').strip()
            has_explicit_secret = 'client_secret' in data
            client_secret = str(data.get('client_secret') or '').strip()
            client_kind = str(data.get('client_kind') or existing_shared.get('client_kind') or 'flat').strip() or 'flat'
            raw_redirects = data.get('redirect_uris')
            if isinstance(raw_redirects, list):
                redirect_uris = [str(u).strip() for u in raw_redirects if isinstance(u, str) and u.strip()]
            elif isinstance(raw_redirects, str) and raw_redirects.strip():
                redirect_uris = [u.strip() for u in raw_redirects.split(',') if u.strip()]
            elif client_id and client_id == existing_shared.get('client_id'):
                redirect_uris = list(existing_shared.get('redirect_uris') or [])
            else:
                redirect_uris = []

        if not client_id:
            raise ValueError('请提供有效的 Google OAuth Client ID 或 client_secret.json')

        if not client_secret and not has_explicit_secret and client_id == existing_shared.get('client_id'):
            client_secret = str(existing_shared.get('client_secret') or '').strip()

        self._persist_shared_client_fields(
            client_id=client_id,
            client_secret=client_secret,
            client_kind=client_kind,
            redirect_uris=redirect_uris,
        )
        return self.shared_client_status()

    def _record_to_candidate(self, rec: dict | None, source: str) -> dict | None:
        if not isinstance(rec, dict):
            return None
        cid = str(rec.get('client_id') or '').strip()
        if not cid:
            return None
        secret = str(rec.get('client_secret') or '').strip()
        kind = str(rec.get('client_kind') or 'flat').strip() or 'flat'
        raw_redirects = rec.get('redirect_uris') if isinstance(rec.get('redirect_uris'), list) else []
        redirects = [str(u).strip() for u in raw_redirects if isinstance(u, str) and u.strip()]
        return {
            'client_id': cid,
            'client_secret': secret,
            'client_kind': kind,
            'redirect_uris': redirects,
            'source': source,
        }

    def _stored_client_candidates(self, purpose: str, aid: str | None) -> list[dict]:
        candidates: list[dict] = []

        # 2) Purpose env vars
        env_cid, env_secret = self._env_client(purpose)
        if env_cid:
            candidates.append({
                'client_id': env_cid,
                'client_secret': env_secret,
                'client_kind': 'flat',
                'redirect_uris': [],
                'source': 'env',
            })

        # 3) Global env vars
        g_cid, g_secret = self._global_env_client()
        if g_cid:
            candidates.append({
                'client_id': g_cid,
                'client_secret': g_secret,
                'client_kind': 'flat',
                'redirect_uris': [],
                'source': 'env',
            })

        # 4) Existing credential record for purpose (and colab default fallback)
        self_cand = self._record_to_candidate(self._safe_read_record(purpose, account_id=aid), 'self')
        if self_cand:
            candidates.append(self_cand)
        if purpose == 'colab' and aid != DEFAULT_COLAB_ACCOUNT_ID:
            def_cand = self._record_to_candidate(
                self._safe_read_record('colab', account_id=DEFAULT_COLAB_ACCOUNT_ID),
                'self',
            )
            if def_cand:
                candidates.append(def_cand)

        # 5) Saved oauth_client.json
        shared = self._read_shared_client()
        if shared and shared.get('client_id'):
            candidates.append({
                'client_id': shared['client_id'],
                'client_secret': shared.get('client_secret') or '',
                'client_kind': shared.get('client_kind') or 'flat',
                'redirect_uris': list(shared.get('redirect_uris') or []),
                'source': 'shared',
            })

        # 6) Cross-purpose credential record
        if purpose == 'drive':
            cross_rec = self._safe_read_record('colab', account_id=DEFAULT_COLAB_ACCOUNT_ID)
        else:
            cross_rec = self._safe_read_record('drive')
        cross_cand = self._record_to_candidate(cross_rec, 'cross')
        if cross_cand:
            candidates.append(cross_cand)

        # 7) Auto-discovered client_secret*.json
        auto = self._auto_discover_client_file()
        if auto and auto.get('client_id'):
            candidates.append({
                'client_id': auto['client_id'],
                'client_secret': auto.get('client_secret') or '',
                'client_kind': auto.get('client_kind') or 'flat',
                'redirect_uris': list(auto.get('redirect_uris') or []),
                'source': 'auto_file',
            })

        return candidates

    def _resolve_client(self, purpose: str, data: dict | None = None, aid: str | None = None) -> dict:
        data = data if isinstance(data, dict) else {}
        stored = self._stored_client_candidates(purpose, aid)

        parsed = (
            parse_client_config(data.get('client_json'))
            if data.get('client_json')
            else {'client_id': '', 'client_secret': '', 'redirect_uris': [], 'client_kind': ''}
        )
        req_cid = str(data.get('client_id') or '').strip()
        req_secret = str(data.get('client_secret') or '').strip()
        explicit_cid = parsed['client_id'] or req_cid

        # 1) Explicit client_json or client_id in request data
        if explicit_cid:
            client_secret = parsed['client_secret'] or req_secret
            client_kind = str(data.get('client_kind') or parsed['client_kind'] or '').strip()
            raw_req_redirects = data.get('redirect_uris') if isinstance(data.get('redirect_uris'), list) else []
            redirect_uris = parsed['redirect_uris'] or [
                str(u).strip() for u in raw_req_redirects if isinstance(u, str) and u.strip()
            ]
            return _enrich_client_from_candidates({
                'client_id': explicit_cid,
                'client_secret': client_secret,
                'client_kind': client_kind or 'flat',
                'redirect_uris': redirect_uris,
                'source': 'request',
            }, stored)

        if stored:
            return _enrich_client_from_candidates(stored[0], stored[1:])

        return {
            'client_id': '',
            'client_secret': '',
            'client_kind': '',
            'redirect_uris': [],
            'source': '',
        }

    def _close_loopback_server_sync(self, flow_id: str):
        server = self._loopback_servers.pop(flow_id, None)
        if server is not None:
            try:
                server.close()
            except Exception:
                pass
        return server

    async def _close_loopback_server(self, flow_id: str) -> None:
        server = self._close_loopback_server_sync(flow_id)
        if server is not None:
            try:
                await asyncio.wait_for(server.wait_closed(), timeout=2.0)
            except Exception:
                pass

    async def aclose(self) -> None:
        fids = list(self._loopback_servers.keys())
        for fid in fids:
            await self._close_loopback_server(fid)

    async def _notify_complete(self, payload: dict) -> None:
        if self.on_complete is None:
            return
        res = self.on_complete(dict(payload))
        if inspect.isawaitable(res):
            await res

    async def _record_completion(
        self,
        flow_id: str,
        *,
        ok: bool,
        purpose: str,
        account_id: str | None = None,
        account_email: str = '',
        error: str = '',
    ) -> dict:
        self._prune_flows()
        now = self.time_fn()
        entry = {
            'flow_id': flow_id,
            'status': 'completed' if ok else 'error',
            'ok': bool(ok),
            'purpose': purpose,
            'account_id': account_id,
            'account_email': str(account_email or ''),
            'error': str(error or ''),
            'completed_at': now,
        }
        self._completed_flows[flow_id] = entry
        await self._notify_complete(entry)
        return entry

    def _pop_flow(self, flow_id: str, *, close_server: bool = True) -> dict | None:
        flow = self._flows.pop(flow_id, None)
        if flow and flow.get('state'):
            self._state_index.pop(flow['state'], None)
        if close_server:
            self._close_loopback_server_sync(flow_id)
        return flow

    async def _post_google_form(self, url: str, data: dict, *, conn_err_msg: str) -> tuple[int, dict]:
        try:
            async with self.http_client_factory(timeout=30) as client:
                resp = await client.post(url, data=data)
        except httpx.HTTPError:
            raise AdapterError(conn_err_msg) from None
        payload = {}
        if resp is not None:
            try:
                raw = resp.json()
                if isinstance(raw, dict):
                    payload = raw
            except ValueError:
                payload = {}
        return resp.status_code, payload

    async def record_callback_error(
        self,
        purpose: str,
        *,
        state: str = '',
        flow_id: str = '',
        error: str = '',
    ) -> dict | None:
        purpose = validate_purpose(purpose)
        self._prune_flows()
        fid = (flow_id or '').strip()
        if not fid and state:
            fid = self._state_index.get(state.strip(), '')
        if not fid:
            return None
        if fid in self._completed_flows:
            return self._completed_flows[fid]
        flow = self._flows.get(fid)
        if not flow or flow.get('purpose') != purpose:
            return None
        if state and flow.get('state') and not secrets.compare_digest(state.strip(), flow['state']):
            return None
        self._pop_flow(fid, close_server=False)
        await self._close_loopback_server(fid)
        return await self._record_completion(
            fid,
            ok=False,
            purpose=purpose,
            account_id=flow.get('account_id'),
            error=error or '授权失败',
        )

    def _prune_flows(self):
        now = self.time_fn()
        for fid in [fid for fid, item in self._flows.items() if item['expires_at'] < now]:
            self._pop_flow(fid)
        while len(self._flows) >= MAX_PENDING_FLOWS:
            oldest_id = min(self._flows, key=lambda k: self._flows[k]['created_at'])
            self._pop_flow(oldest_id)

        for fid in [
            fid for fid, item in self._completed_flows.items()
            if now - float(item.get('completed_at') or 0.0) > FLOW_TTL_SECONDS
        ]:
            self._completed_flows.pop(fid, None)
        while len(self._completed_flows) >= MAX_PENDING_FLOWS:
            oldest_cid = min(self._completed_flows, key=lambda k: self._completed_flows[k].get('completed_at', 0.0))
            self._completed_flows.pop(oldest_cid, None)

    def _invalidate_caches(self, purpose: str):
        if purpose == 'drive' and self.drive is not None:
            if hasattr(self.drive, 'reset_folder_cache'):
                self.drive.reset_folder_cache()
            else:
                self.drive._folders = None
        elif purpose == 'colab' and self.runtime is not None:
            self.runtime._quota = None
            self.runtime._quota_checked = 0.0

    def _account_label(self, account_id: str, rec: dict | None = None) -> str:
        rec = rec or {}
        if rec.get('label'):
            return str(rec['label']).strip()
        settings = self.runtime.settings() if self.runtime is not None else {}
        for item in (settings.get('colab_accounts') or []):
            if isinstance(item, dict) and item.get('id') == account_id and item.get('label'):
                return str(item['label']).strip()
        if account_id == DEFAULT_COLAB_ACCOUNT_ID:
            return '主账号'
        return account_id

    def colab_accounts(self, *, callback_url: str | None = None) -> list[dict]:
        base_oauth = self._adapter('colab').oauth
        ids = base_oauth.list_colab_account_ids()
        active_id = base_oauth.active_account_id
        rows = []
        for aid in ids:
            st = self.status('colab', callback_url=callback_url, account_id=aid)
            st['id'] = aid
            st['label'] = self._account_label(aid, self._read_record('colab', account_id=aid))
            st['active'] = (aid == active_id)
            rows.append(st)
        return rows

    def create_colab_account(self, db, *, account_id: str | None = None, label: str | None = None, callback_url: str | None = None) -> dict:
        settings = self.runtime.settings() if self.runtime is not None else {}
        base_oauth = self._adapter('colab').oauth
        existing_ids = set(base_oauth.list_colab_account_ids())
        raw_id = str(account_id or '').strip()
        if raw_id:
            aid = normalize_colab_account_id(raw_id)
            if aid == DEFAULT_COLAB_ACCOUNT_ID and not label:
                raise ValueError('主账号 (default) 已存在')
        else:
            idx = 2
            while f'account{idx}' in existing_ids:
                idx += 1
            aid = f'account{idx}'

        clean_label = str(label or '').strip() or (self._account_label(aid, self._read_record('colab', account_id=aid)))
        meta = [dict(x) for x in (settings.get('colab_accounts') or []) if isinstance(x, dict) and x.get('id')]
        entry = next((x for x in meta if x.get('id') == aid), None)
        created = aid not in existing_ids
        if entry:
            entry['label'] = clean_label
        else:
            meta.append({'id': aid, 'label': clean_label})
        db.save('settings', {'id': 'main', 'colab_accounts': meta})

        rec = self._read_record('colab', account_id=aid)
        if isinstance(rec, dict) and str(label or '').strip():
            rec['label'] = clean_label
            private_json(base_oauth.path_for(aid), rec)

        accounts = self.colab_accounts(callback_url=callback_url)
        account = next((a for a in accounts if a['id'] == aid), self.status('colab', callback_url=callback_url, account_id=aid))
        return {'ok': True, 'created': created, 'account': account, 'colab_accounts': accounts}

    def delete_colab_account(self, db, account_id: str, *, callback_url: str | None = None) -> dict:
        aid = normalize_colab_account_id(account_id)
        if aid == DEFAULT_COLAB_ACCOUNT_ID:
            raise ValueError('主账号 (default) 不可删除，如需解绑请使用“解绑”按钮')
        settings = self.runtime.settings() if self.runtime is not None else {}
        base_oauth = self._adapter('colab').oauth
        base_oauth.path_for(aid).unlink(missing_ok=True)
        meta = [
            dict(x) for x in (settings.get('colab_accounts') or [])
            if isinstance(x, dict) and x.get('id') and x.get('id') != aid
        ]
        patch = {'id': 'main', 'colab_accounts': meta}
        if (settings.get('active_colab_account') or DEFAULT_COLAB_ACCOUNT_ID) == aid:
            patch['active_colab_account'] = DEFAULT_COLAB_ACCOUNT_ID
        db.save('settings', patch)
        self._invalidate_caches('colab')
        return {
            'ok': True,
            'deleted_account_id': aid,
            'active_colab_account': (db.get('settings', 'main') or {}).get('active_colab_account') or DEFAULT_COLAB_ACCOUNT_ID,
            'colab_accounts': self.colab_accounts(callback_url=callback_url),
        }

    def status(self, purpose: str, *, callback_url: str | None = None, account_id: str | None = None) -> dict:
        purpose = validate_purpose(purpose)
        aid = self._resolve_account_id(purpose, account_id)
        oauth = self._oauth(purpose, account_id=aid)
        rec = self._read_record(purpose, account_id=aid) or {}
        resolved = self._resolve_client(purpose, None, aid)
        env_cid, _ = self._env_client(purpose)
        g_env_cid, _ = self._global_env_client()
        rec_client_id = str(rec.get('client_id') or '').strip()
        has_refresh = bool(str(rec.get('refresh_token') or '').strip())
        expires_at = rec.get('expires_at')
        now = self.time_fn()
        expires_ts = parse_expires_at(expires_at, default=0.0) or 0.0
        token_valid = bool(rec.get('access_token') and expires_ts > now + 90)
        scopes = rec.get('scopes') or rec.get('scope')
        if isinstance(scopes, str):
            scopes = scopes.split()
        elif not isinstance(scopes, list):
            scopes = []
        result = {
            'purpose': purpose,
            'configured': bool(oauth.path.is_file() and rec_client_id and has_refresh),
            'has_client_id': bool(resolved['client_id']),
            'client_id_preview': mask_client_id(resolved['client_id']),
            'has_client_secret': bool(resolved['client_secret']),
            'client_kind': resolved['client_kind'],
            'client_source': resolved['source'],
            'can_one_click': bool(resolved['client_id']),
            'has_refresh_token': has_refresh,
            'account_email': str(rec.get('account_email') or ''),
            'scopes': scopes,
            'token_valid': token_valid,
            'expires_at': expires_at,
            'updated_at': rec.get('updated_at'),
            'path_hint': oauth.path.name,
            'default_scopes': list(DEFAULT_SCOPES[purpose]),
            'default_manual_redirect_uri': DEFAULT_MANUAL_REDIRECT_URI,
            'adc_redirect_uri': ADC_REDIRECT_URI,
            'callback_url': callback_url or f'/api/oauth/{purpose}/callback',
            'env_client_configured': bool(env_cid or g_env_cid),
        }
        if purpose == 'colab':
            result['account_id'] = aid
            result['label'] = self._account_label(aid, rec)
        return result

    def _resolve_drive_scope_mode(self, request=None, drive_status: dict | None = None) -> str:
        raw = ''
        if request is not None:
            qp = getattr(request, 'query_params', None) or {}
            raw = str(qp.get('drive_scope_mode') or qp.get('scope_mode') or '').strip().lower()
        if not raw:
            for adapter in (self.drive, self.runtime):
                settings_fn = getattr(adapter, 'settings', None)
                if callable(settings_fn):
                    try:
                        cfg = settings_fn() or {}
                    except Exception:
                        cfg = {}
                    if isinstance(cfg, dict) and cfg.get('drive_scope_mode'):
                        raw = str(cfg['drive_scope_mode']).strip().lower()
                        break
        if raw in ('drive.file', 'drive_file'):
            return 'drive.file'
        if raw in ('full', 'drive'):
            return 'full'

        scopes = (drive_status or {}).get('scopes') or []
        if 'https://www.googleapis.com/auth/drive.file' in scopes and 'https://www.googleapis.com/auth/drive' not in scopes:
            return 'drive.file'
        if 'https://www.googleapis.com/auth/drive' in scopes:
            return 'full'
        return 'drive.file'

    def deployment_hint(
        self,
        request=None,
        *,
        colab_cb: str | None = None,
        drive_cb: str | None = None,
        drive_status: dict | None = None,
    ) -> dict:
        host = extract_request_host(request)
        is_remote_host = bool(host) and (host not in LOOPBACK_HOSTS)
        effective_colab_cb = colab_cb or resolve_callback_url(request, 'colab')
        effective_drive_cb = drive_cb or resolve_callback_url(request, 'drive')

        colab_aid = self._resolve_account_id('colab', None)
        drive_client = self._resolve_client('drive', None, None)
        colab_client = self._resolve_client('colab', None, colab_aid)

        drive_web_matched = bool(
            drive_client.get('client_kind') == 'web'
            and effective_drive_cb
            and effective_drive_cb in (drive_client.get('redirect_uris') or [])
        )
        colab_web_matched = bool(
            colab_client.get('client_kind') == 'web'
            and effective_colab_cb
            and effective_colab_cb in (colab_client.get('redirect_uris') or [])
        )

        drive_scope_mode = self._resolve_drive_scope_mode(request, drive_status=drive_status)
        drive_supports_device = drive_scope_mode == 'drive.file'

        if drive_web_matched:
            drive_recommended_mode = 'web_callback'
        elif is_remote_host:
            drive_recommended_mode = 'device' if drive_supports_device else 'loopback_paste'
        else:
            drive_recommended_mode = 'loopback'

        if colab_web_matched:
            colab_recommended_mode = 'web_callback'
        elif is_remote_host:
            colab_recommended_mode = 'loopback_paste'
        else:
            colab_recommended_mode = 'loopback'

        if not is_remote_host:
            if drive_web_matched or colab_web_matched:
                reason = '本机访问且已匹配 Web 客户端回调地址，可直接通过浏览器回调完成授权。'
            else:
                reason = '当前为本机回环访问（localhost / 127.0.0.1），点击一键授权将通过本地临时端口自动完成回调。'
        elif drive_web_matched and colab_web_matched:
            reason = f'远程域名/主机 ({host}) 已匹配 Web OAuth 回调地址，Drive 与 Colab 均可直接网页回调登录。'
        elif drive_supports_device:
            reason = (
                f'检测到远程访问环境 ({host})：Drive 隔离模式 (drive.file) 推荐使用免回调设备码授权；'
                'Colab 或完整云盘请使用桌面客户端并粘贴跳转后的 http://127.0.0.1 回调链接完成绑定。'
            )
        else:
            reason = (
                f'检测到远程访问环境 ({host}) 且使用完整 Drive 权限：点击打开 Google 登录后，'
                '复制浏览器跳转的 http://127.0.0.1 完整地址粘贴回页面即可完成绑定（或切回 drive.file 使用设备码）。'
            )

        return {
            'host': host or '127.0.0.1',
            'is_remote_host': is_remote_host,
            'drive_scope_mode': drive_scope_mode,
            'drive_supports_device': drive_supports_device,
            'web_callback_matched': {
                'drive': drive_web_matched,
                'colab': colab_web_matched,
            },
            'drive_recommended_mode': drive_recommended_mode,
            'colab_recommended_mode': colab_recommended_mode,
            'reason': reason,
        }

    def all_status(self, request=None) -> dict:
        colab_cb = resolve_callback_url(request, 'colab')
        drive_cb = resolve_callback_url(request, 'drive')
        base_oauth = self._adapter('colab').oauth
        colab_st = self.status('colab', callback_url=colab_cb)
        drive_st = self.status('drive', callback_url=drive_cb)
        return {
            'colab': colab_st,
            'drive': drive_st,
            'active_colab_account': base_oauth.active_account_id,
            'colab_accounts': self.colab_accounts(callback_url=colab_cb),
            'shared_client': self.shared_client_status(),
            'deployment_hint': self.deployment_hint(
                request,
                colab_cb=colab_cb,
                drive_cb=drive_cb,
                drive_status=drive_st,
            ),
        }

    def _build_pkce_flow_response(
        self,
        *,
        flow_id: str,
        purpose: str,
        aid: str | None,
        label: str,
        flow_mode: str,
        resolved: dict,
        redirect_uri: str,
        scopes: list[str],
        loopback_listening: bool | None = None,
        loopback_port: int | None = None,
    ) -> dict:
        verifier, challenge = pkce_pair()
        state = secrets.token_urlsafe(24)
        now = self.time_fn()

        flow_entry = {
            'flow_id': flow_id,
            'purpose': purpose,
            'account_id': aid,
            'label': label,
            'flow_mode': flow_mode,
            'client_id': resolved['client_id'],
            'client_secret': resolved['client_secret'],
            'client_kind': resolved['client_kind'],
            'redirect_uri': redirect_uri,
            'scopes': scopes,
            'code_verifier': verifier,
            'state': state,
            'loopback_listening': bool(loopback_listening),
            'created_at': now,
            'expires_at': now + FLOW_TTL_SECONDS,
        }
        if loopback_port is not None:
            flow_entry['loopback_port'] = loopback_port

        self._flows[flow_id] = flow_entry
        self._state_index[state] = flow_id

        query = urlencode({
            'client_id': resolved['client_id'],
            'redirect_uri': redirect_uri,
            'response_type': 'code',
            'scope': ' '.join(scopes),
            'access_type': 'offline',
            'prompt': 'consent',
            'include_granted_scopes': 'true',
            'code_challenge': challenge,
            'code_challenge_method': 'S256',
            'state': state,
        })
        resp = {
            'flow_id': flow_id,
            'purpose': purpose,
            'account_id': aid,
            'flow_mode': flow_mode,
            'auth_url': f'{GOOGLE_AUTH_URL}?{query}',
            'redirect_uri': redirect_uri,
            'state': state,
            'scopes': scopes,
            'expires_in': FLOW_TTL_SECONDS,
        }
        if loopback_listening is not None:
            resp['loopback_listening'] = bool(loopback_listening)
        if loopback_port is not None:
            resp['loopback_port'] = loopback_port
        return resp

    def start(self, purpose: str, payload: dict | None = None, *, callback_url: str | None = None) -> dict:
        purpose = validate_purpose(purpose)
        self._prune_flows()
        data = payload if isinstance(payload, dict) else {}
        aid = self._resolve_account_id(purpose, data.get('account_id'))
        resolved = self._resolve_client(purpose, data, aid)

        if not resolved['client_id']:
            raise ValueError(f'请先填写或导入 {purpose.upper()} 的 Google OAuth Client ID（或在环境变量配置）')

        flow_mode = str(data.get('flow_mode') or 'manual').strip().lower()
        if flow_mode not in ('manual', 'web_callback'):
            raise ValueError('flow_mode 仅支持 manual 或 web_callback')

        default_redirect = (callback_url or f'/api/oauth/{purpose}/callback') if flow_mode == 'web_callback' else DEFAULT_MANUAL_REDIRECT_URI
        redirect_uri = str(data.get('redirect_uri') or '').strip()
        if not redirect_uri and resolved['redirect_uris']:
            if flow_mode == 'web_callback' and callback_url in resolved['redirect_uris']:
                redirect_uri = callback_url
            elif flow_mode == 'manual' and resolved['source'] == 'request':
                redirect_uri = resolved['redirect_uris'][0]
        if not redirect_uri:
            redirect_uri = default_redirect
        if not redirect_uri.startswith(('http://', 'https://')):
            raise ValueError('redirect_uri 必须是完整的 http:// 或 https:// 地址')

        if resolved['source'] == 'request':
            self._persist_shared_client_fields(
                client_id=resolved['client_id'],
                client_secret=resolved['client_secret'],
                client_kind=resolved['client_kind'],
                redirect_uris=resolved['redirect_uris'],
            )

        scopes = _resolve_scopes(data, purpose)
        flow_id = secrets.token_urlsafe(16)
        return self._build_pkce_flow_response(
            flow_id=flow_id,
            purpose=purpose,
            aid=aid,
            label=str(data.get('label') or '').strip(),
            flow_mode=flow_mode,
            resolved=resolved,
            redirect_uri=redirect_uri,
            scopes=scopes,
        )

    async def _start_loopback_listener(self, flow_id: str, purpose: str) -> tuple[asyncio.AbstractServer, int]:
        async def _send_http(writer: asyncio.StreamWriter, status_line: str, body_html: str = '') -> None:
            body_bytes = body_html.encode('utf-8') if body_html else b''
            headers = [
                f'HTTP/1.1 {status_line}',
                'Cache-Control: no-store',
                'Connection: close',
                f'Content-Length: {len(body_bytes)}',
            ]
            if body_html:
                headers.insert(1, 'Content-Type: text/html; charset=utf-8')
            raw_resp = ('\r\n'.join(headers) + '\r\n\r\n').encode('ascii') + body_bytes
            try:
                writer.write(raw_resp)
                await writer.drain()
            except OSError:
                pass
            try:
                writer.close()
                await writer.wait_closed()
            except Exception:
                pass

        async def _handle_client(reader: asyncio.StreamReader, writer: asyncio.StreamWriter) -> None:
            buf = bytearray()
            try:
                while b'\r\n\r\n' not in buf and b'\n\n' not in buf and len(buf) < 16384:
                    chunk = await asyncio.wait_for(reader.read(4096), timeout=10.0)
                    if not chunk:
                        break
                    buf.extend(chunk)
            except (asyncio.TimeoutError, OSError):
                pass

            if not buf:
                try:
                    writer.close()
                except Exception:
                    pass
                return

            header_text = bytes(buf[:16384]).decode('latin-1', errors='replace')
            first_line = header_text.splitlines()[0] if header_text else ''
            parts = first_line.split(' ')
            if len(parts) < 2:
                await _send_http(writer, '400 Bad Request', _loopback_html_page(ok=False, purpose=purpose, error='无效的回调请求'))
                return

            raw_target = parts[1]
            parsed_url = urlsplit(raw_target)
            path = parsed_url.path or '/'
            if path == '/favicon.ico':
                await _send_http(writer, '204 No Content')
                return

            params = parse_qs(parsed_url.query, keep_blank_values=False)
            extracted_state = (params.get('state') or [''])[0].strip() or None

            if params.get('error'):
                flow = self._flows.get(flow_id)
                if flow and extracted_state and flow.get('state') and not secrets.compare_digest(extracted_state, flow['state']):
                    await _send_http(
                        writer,
                        '400 Bad Request',
                        _loopback_html_page(ok=False, purpose=purpose, error='授权 state 校验不匹配'),
                    )
                    return
                err = params['error'][0]
                desc = params.get('error_description', [''])[0]
                detail = f'{err}: {desc}' if desc else err
                err_msg = f'Google 授权被拒绝或取消（{detail}）'
                popped = self._pop_flow(flow_id, close_server=False)
                await self._record_completion(
                    flow_id,
                    ok=False,
                    purpose=purpose,
                    account_id=(popped or {}).get('account_id'),
                    error=err_msg,
                )
                await _send_http(writer, '400 Bad Request', _loopback_html_page(ok=False, purpose=purpose, error=err_msg))
                self._close_loopback_server_sync(flow_id)
                return

            codes = params.get('code') or []
            if codes:
                code = codes[0].strip()
                try:
                    res = await self.exchange(
                        purpose,
                        flow_id=flow_id,
                        state=extracted_state,
                        code_or_url=code,
                    )
                    await _send_http(
                        writer,
                        '200 OK',
                        _loopback_html_page(ok=True, purpose=purpose, account_email=res.get('account_email', '')),
                    )
                    self._close_loopback_server_sync(flow_id)
                except (ValueError, AdapterError) as exc:
                    await _send_http(
                        writer,
                        '400 Bad Request',
                        _loopback_html_page(ok=False, purpose=purpose, error=str(exc)),
                    )
                    if flow_id not in self._flows:
                        self._close_loopback_server_sync(flow_id)
                return

            await _send_http(
                writer,
                '400 Bad Request',
                _loopback_html_page(ok=False, purpose=purpose, error='回调地址缺少 code 参数'),
            )

        for candidate_port in (8765, 0):
            try:
                server = await asyncio.start_server(_handle_client, host='127.0.0.1', port=candidate_port)
                sockets = server.sockets or []
                if not sockets:
                    server.close()
                    continue
                bound_port = int(sockets[0].getsockname()[1])
                return server, bound_port
            except OSError:
                if candidate_port == 0:
                    raise
                continue
        raise OSError('无法绑定本地回调端口')

    async def start_async(self, purpose: str, payload: dict | None = None, *, callback_url: str | None = None) -> dict:
        purpose = validate_purpose(purpose)
        self._prune_flows()
        data = payload if isinstance(payload, dict) else {}
        aid = self._resolve_account_id(purpose, data.get('account_id'))
        resolved = self._resolve_client(purpose, data, aid)

        if not resolved['client_id']:
            raise ValueError(f'请先填写或导入 {purpose.upper()} 的 Google OAuth Client ID（或在环境变量配置）')

        raw_mode = str(data.get('flow_mode') or 'auto').strip().lower()
        if raw_mode not in ('auto', 'loopback', 'manual', 'web_callback', 'device'):
            raise ValueError('flow_mode 仅支持 auto、loopback、manual、web_callback 或 device')

        if raw_mode == 'auto':
            if resolved['client_kind'] == 'web' or (
                callback_url
                and callback_url.startswith('https://')
                and callback_url in resolved['redirect_uris']
            ):
                flow_mode = 'web_callback'
            else:
                flow_mode = 'loopback'
        else:
            flow_mode = raw_mode

        if flow_mode in ('manual', 'web_callback'):
            res = self.start(purpose, {**data, 'flow_mode': flow_mode}, callback_url=callback_url)
            res['loopback_listening'] = False
            return res

        scopes = _resolve_scopes(data, purpose)

        if resolved['source'] == 'request':
            self._persist_shared_client_fields(
                client_id=resolved['client_id'],
                client_secret=resolved['client_secret'],
                client_kind=resolved['client_kind'],
                redirect_uris=resolved['redirect_uris'],
            )

        flow_id = secrets.token_urlsafe(16)
        label = str(data.get('label') or '').strip()

        if flow_mode == 'loopback':
            try:
                server, port = await self._start_loopback_listener(flow_id, purpose)
            except OSError:
                return self._build_pkce_flow_response(
                    flow_id=flow_id,
                    purpose=purpose,
                    aid=aid,
                    label=label,
                    flow_mode='manual',
                    resolved=resolved,
                    redirect_uri=DEFAULT_MANUAL_REDIRECT_URI,
                    scopes=scopes,
                    loopback_listening=False,
                )
            self._loopback_servers[flow_id] = server
            redirect_uri = f'http://127.0.0.1:{port}/callback'
            return self._build_pkce_flow_response(
                flow_id=flow_id,
                purpose=purpose,
                aid=aid,
                label=label,
                flow_mode='loopback',
                resolved=resolved,
                redirect_uri=redirect_uri,
                scopes=scopes,
                loopback_listening=True,
                loopback_port=port,
            )

        # flow_mode == 'device'
        status_code, resp_json = await self._post_google_form(
            GOOGLE_DEVICE_CODE_URL,
            {'client_id': resolved['client_id'], 'scope': ' '.join(scopes)},
            conn_err_msg='连接 Google 设备授权服务器失败，请检查 VPS 出网或代理设置',
        )
        if status_code != 200:
            err_detail = _extract_oauth_error_detail(resp_json)
            suffix = f'：{err_detail}' if err_detail else ''
            raise ValueError(f'申请 Google 设备验证码失败（HTTP {status_code}{suffix}）')
        device_code = str(resp_json.get('device_code') or '').strip()
        user_code = str(resp_json.get('user_code') or '').strip()
        if not device_code or not user_code:
            raise AdapterError('Google 设备授权响应缺少 device_code 或 user_code')
        verification_url = str(
            resp_json.get('verification_url')
            or resp_json.get('verification_uri')
            or 'https://www.google.com/device'
        ).strip()
        interval = max(1, int(resp_json.get('interval') or 5))
        expires_in = int(resp_json.get('expires_in') or FLOW_TTL_SECONDS)
        now = self.time_fn()

        self._flows[flow_id] = {
            'flow_id': flow_id,
            'purpose': purpose,
            'account_id': aid,
            'label': label,
            'flow_mode': 'device',
            'client_id': resolved['client_id'],
            'client_secret': resolved['client_secret'],
            'client_kind': resolved['client_kind'],
            'device_code': device_code,
            'user_code': user_code,
            'verification_url': verification_url,
            'interval': interval,
            'poll_interval': 0.0,
            'last_poll_at': 0.0,
            'scopes': scopes,
            'state': '',
            'loopback_listening': False,
            'created_at': now,
            'expires_at': now + expires_in,
        }
        return {
            'flow_id': flow_id,
            'purpose': purpose,
            'account_id': aid,
            'flow_mode': 'device',
            'auth_url': verification_url,
            'verification_url': verification_url,
            'user_code': user_code,
            'interval': interval,
            'scopes': scopes,
            'expires_in': expires_in,
        }

    async def _fetch_userinfo(self, access_token: str) -> str:
        if not access_token:
            return ''
        try:
            async with self.http_client_factory(timeout=15) as client:
                r = await client.get(GOOGLE_USERINFO_URL, headers={'Authorization': 'Bearer ' + access_token})
            if r.status_code == 200:
                info = r.json()
                return str(info.get('email') or '').strip()
        except Exception:
            pass
        return ''

    async def _save_exchanged_tokens(self, flow: dict, token_data: dict) -> str:
        purpose = flow['purpose']
        access_token = str(token_data.get('access_token') or '').strip()
        if not access_token:
            raise AdapterError('Google 未返回 access_token')

        aid = flow.get('account_id') if purpose == 'colab' else None
        existing = self._read_record(purpose, account_id=aid) or {}
        refresh_token = str(token_data.get('refresh_token') or '').strip()
        if not refresh_token and existing.get('client_id') == flow['client_id']:
            refresh_token = str(existing.get('refresh_token') or '').strip()
        if not refresh_token:
            raise ValueError('Google 未返回 refresh_token，请在 Google 授权页移除旧应用授权后重新授权')

        email = await self._fetch_userinfo(access_token) or str(existing.get('account_email') or '')
        returned_scopes = str(token_data.get('scope') or '').split() or flow['scopes']
        record = {
            'client_id': flow['client_id'],
            'refresh_token': refresh_token,
            'access_token': access_token,
            'expires_at': self.time_fn() + int(token_data.get('expires_in') or 3600),
            'token_uri': GOOGLE_TOKEN_URL,
            'scopes': returned_scopes,
            'account_email': email,
            'updated_at': self.time_fn(),
        }
        if flow.get('client_secret'):
            record['client_secret'] = flow['client_secret']
        if flow.get('client_kind') in ('installed', 'web'):
            record['client_kind'] = flow['client_kind']
        if purpose == 'colab' and flow.get('label'):
            record['label'] = flow['label']
        elif purpose == 'colab' and existing.get('label'):
            record['label'] = existing['label']

        oauth = self._oauth(purpose, account_id=aid)
        private_json(oauth.path, record)
        self._invalidate_caches(purpose)
        return email

    async def poll_flow(self, flow_id: str) -> dict:
        fid = str(flow_id or '').strip()
        self._prune_flows()

        if fid in self._completed_flows:
            entry = self._completed_flows[fid]
            return {
                **entry,
                'oauth_status': self.status(entry['purpose'], account_id=entry.get('account_id')),
            }

        now = self.time_fn()
        flow = self._flows.get(fid)
        if not flow or flow['expires_at'] < now:
            if flow:
                self._pop_flow(fid, close_server=False)
                await self._close_loopback_server(fid)
            return {'flow_id': fid, 'status': 'expired', 'ok': False}

        def _pending() -> dict:
            cur_now = self.time_fn()
            return {
                'flow_id': fid,
                'status': 'pending',
                'ok': False,
                'purpose': flow['purpose'],
                'account_id': flow.get('account_id'),
                'flow_mode': flow['flow_mode'],
                'loopback_listening': bool(flow.get('loopback_listening')),
                'user_code': flow.get('user_code', ''),
                'verification_url': flow.get('verification_url', ''),
                'expires_in': max(0, int(flow['expires_at'] - cur_now)),
            }

        if flow['flow_mode'] == 'device' and (now - float(flow.get('last_poll_at') or 0.0)) >= float(flow.get('poll_interval') or 0.0):
            flow['last_poll_at'] = now
            flow['poll_interval'] = flow['interval']
            form = {
                'grant_type': 'urn:ietf:params:oauth:grant-type:device_code',
                'device_code': flow['device_code'],
                'client_id': flow['client_id'],
            }
            if flow.get('client_secret'):
                form['client_secret'] = flow['client_secret']

            status_code, payload = await self._post_google_form(
                GOOGLE_TOKEN_URL,
                form,
                conn_err_msg='连接 Google OAuth 令牌服务器失败，请检查 VPS 出网或代理设置',
            )

            if status_code == 200 and str(payload.get('access_token') or '').strip():
                self._pop_flow(fid)
                purpose = flow['purpose']
                aid = flow.get('account_id') if purpose == 'colab' else None
                try:
                    email = await self._save_exchanged_tokens(flow, payload)
                except (ValueError, AdapterError) as exc:
                    entry = await self._record_completion(
                        fid,
                        ok=False,
                        purpose=purpose,
                        account_id=aid,
                        error=str(exc),
                    )
                    return {
                        **entry,
                        'oauth_status': self.status(purpose, account_id=aid),
                    }
                entry = await self._record_completion(
                    fid,
                    ok=True,
                    purpose=purpose,
                    account_id=aid,
                    account_email=email,
                )
                return {
                    **entry,
                    'oauth_status': self.status(purpose, account_id=aid),
                }

            err_code = str(payload.get('error') or '').strip()
            err_desc = str(payload.get('error_description') or '').strip()
            if err_code == 'authorization_pending':
                return _pending()
            if err_code == 'slow_down':
                flow['interval'] = int(flow.get('interval') or 5) + 5
                flow['poll_interval'] = flow['interval']
                return _pending()

            self._pop_flow(fid)
            purpose = flow['purpose']
            aid = flow.get('account_id') if purpose == 'colab' else None
            detail = f'{err_code}: {err_desc}' if (err_code and err_desc) else (err_desc or err_code or f'HTTP {status_code}')
            err_msg = f'Google 设备授权失败（{detail}）'
            entry = await self._record_completion(
                fid,
                ok=False,
                purpose=purpose,
                account_id=aid,
                error=err_msg,
            )
            return {
                **entry,
                'oauth_status': self.status(purpose, account_id=aid),
            }

        return _pending()

    async def exchange(
        self,
        purpose: str,
        *,
        flow_id: str | None = None,
        state: str | None = None,
        code_or_url: str = '',
    ) -> dict:
        purpose = validate_purpose(purpose)
        self._prune_flows()
        code, extracted_state = extract_code_and_state(code_or_url)
        lookup_state = (extracted_state or state or '').strip()

        fid = (flow_id or '').strip()
        if not fid and lookup_state:
            fid = self._state_index.get(lookup_state, '')
        flow = self._flows.get(fid)
        if not flow or flow['purpose'] != purpose or flow.get('flow_mode') == 'device':
            raise ValueError('授权会话不存在或已过期，请重新生成授权链接')
        if flow['expires_at'] < self.time_fn():
            self._pop_flow(fid, close_server=False)
            await self._close_loopback_server(fid)
            raise ValueError('授权会话已过期，请重新生成授权链接')
        if extracted_state and not secrets.compare_digest(extracted_state, flow['state']):
            raise ValueError('授权 state 校验不匹配，已拒绝防止跨站回调攻击')
        if state and not secrets.compare_digest(state.strip(), flow['state']):
            raise ValueError('授权 state 校验不匹配')

        # Consume single-use flow atomically before external token exchange.
        # Close loopback socket synchronously so this never deadlocks inside loopback handler.
        self._pop_flow(fid)

        aid = flow.get('account_id') if purpose == 'colab' else None
        form = {
            'grant_type': 'authorization_code',
            'code': code,
            'client_id': flow['client_id'],
            'redirect_uri': flow['redirect_uri'],
            'code_verifier': flow['code_verifier'],
        }
        if flow['client_secret']:
            form['client_secret'] = flow['client_secret']

        try:
            status_code, token_data = await self._post_google_form(
                GOOGLE_TOKEN_URL,
                form,
                conn_err_msg='连接 Google OAuth 令牌服务器失败，请检查 VPS 出网或代理设置',
            )
            if status_code != 200:
                err_detail = _extract_oauth_error_detail(token_data)
                suffix = f'：{err_detail}' if err_detail else ''
                raise ValueError(f'授权码换取令牌失败（HTTP {status_code}{suffix}）')

            email = await self._save_exchanged_tokens(flow, token_data)
        except (ValueError, AdapterError) as exc:
            await self._record_completion(
                fid,
                ok=False,
                purpose=purpose,
                account_id=aid,
                error=str(exc),
            )
            raise

        await self._record_completion(
            fid,
            ok=True,
            purpose=purpose,
            account_id=aid,
            account_email=email,
        )
        return {
            'ok': True,
            'purpose': purpose,
            'account_id': aid,
            'account_email': email,
            'status': self.status(purpose, account_id=aid),
        }

    async def import_credentials(self, purpose: str, payload: dict | None = None) -> dict:
        purpose = validate_purpose(purpose)
        data = payload if isinstance(payload, dict) else {}
        aid = self._resolve_account_id(purpose, data.get('account_id'))
        raw_cred = data.get('credential_json') if 'credential_json' in data else data
        parsed = json.loads(raw_cred) if isinstance(raw_cred, str) else raw_cred
        if not isinstance(parsed, dict):
            raise ValueError('凭据内容必须是 JSON 对象')

        client_id = str(parsed.get('client_id') or '').strip()
        client_secret = str(parsed.get('client_secret') or '').strip()
        refresh_token = str(parsed.get('refresh_token') or '').strip()
        if not client_id or not refresh_token:
            raise ValueError('凭据 JSON 必须包含有效的 client_id 与 refresh_token')

        raw_token_uri = str(parsed.get('token_uri') or GOOGLE_TOKEN_URL).strip()
        if raw_token_uri not in ALLOWED_GOOGLE_TOKEN_URIS:
            raise ValueError('凭据 token_uri 不被允许，仅支持 Google 官方授权端点')

        label = str(data.get('label') or parsed.get('label') or '').strip()
        record = {
            'client_id': client_id,
            'refresh_token': refresh_token,
            'token_uri': raw_token_uri,
            'scopes': _normalize_scopes(parsed.get('scopes') or parsed.get('scope'), purpose),
            'account_email': str(parsed.get('account_email') or '').strip(),
            'updated_at': self.time_fn(),
        }
        if client_secret:
            record['client_secret'] = client_secret
        if purpose == 'colab' and label:
            record['label'] = label

        verify = data.get('verify', True) is not False
        if verify:
            form = {'grant_type': 'refresh_token', 'client_id': client_id, 'refresh_token': refresh_token}
            if client_secret:
                form['client_secret'] = client_secret
            status_code, token_data = await self._post_google_form(
                GOOGLE_TOKEN_URL,
                form,
                conn_err_msg='校验 refresh_token 时无法连接 Google 授权服务器',
            )
            if status_code != 200:
                raise ValueError(f'导入的 refresh_token 校验失败（HTTP {status_code}）')
            access_token = str(token_data.get('access_token') or '').strip()
            if not access_token:
                raise ValueError('导入验证失败：响应缺少 access_token')
            record['access_token'] = access_token
            record['expires_at'] = self.time_fn() + int(token_data.get('expires_in') or 3600)
            if token_data.get('refresh_token'):
                record['refresh_token'] = str(token_data['refresh_token']).strip()
            if not record['account_email']:
                record['account_email'] = await self._fetch_userinfo(access_token)
        else:
            if parsed.get('access_token'):
                record['access_token'] = str(parsed['access_token']).strip()
            if parsed.get('expires_at') is not None and str(parsed.get('expires_at')).strip() != '':
                parsed_exp = parse_expires_at(parsed.get('expires_at'), default=None)
                if parsed_exp is None:
                    raise ValueError('凭据 expires_at 格式无效，请使用 UNIX 时间戳或 ISO 8601 时间')
                record['expires_at'] = parsed_exp

        oauth = self._oauth(purpose, account_id=aid)
        private_json(oauth.path, record)
        self._invalidate_caches(purpose)
        return {
            'ok': True,
            'purpose': purpose,
            'account_id': aid,
            'verified': verify,
            'account_email': record.get('account_email', ''),
            'status': self.status(purpose, account_id=aid),
        }

    async def test_connection(self, purpose: str, account_id: str | None = None) -> dict:
        purpose = validate_purpose(purpose)
        aid = self._resolve_account_id(purpose, account_id)
        oauth = self._oauth(purpose, account_id=aid)
        token = await oauth.token(force=True)
        rec = self._read_record(purpose, account_id=aid) or {}

        if purpose == 'drive':
            try:
                async with self.http_client_factory(timeout=20) as client:
                    resp = await client.get(
                        GOOGLE_DRIVE_ABOUT_URL,
                        params={'fields': 'user(emailAddress,displayName)'},
                        headers={'Authorization': 'Bearer ' + token},
                    )
            except httpx.HTTPError:
                raise AdapterError('无法连接 Google Drive API') from None
            if resp.status_code >= 400:
                raise AdapterError(f'Drive 接口返回异常（HTTP {resp.status_code}），请检查授权 Scope')
            user = (resp.json() or {}).get('user') or {}
            email = str(user.get('emailAddress') or rec.get('account_email') or '').strip()
            display_name = str(user.get('displayName') or '').strip()
            if email and email != rec.get('account_email') and oauth.path.is_file():
                rec['account_email'] = email
                rec['updated_at'] = self.time_fn()
                private_json(oauth.path, rec)
            return {
                'ok': True,
                'purpose': 'drive',
                'account_email': email,
                'display_name': display_name,
                'message': f'Drive 连通正常（{email or "已授权账号"}）',
                'status': self.status('drive'),
            }

        info = await self.runtime.gpus(account_id=aid)
        if not rec.get('account_email'):
            email = await self._fetch_userinfo(token)
            if email and oauth.path.is_file():
                rec['account_email'] = email
                rec['updated_at'] = self.time_fn()
                private_json(oauth.path, rec)
        gpus = [g.get('id') for g in info.get('gpus', [])]
        balance = info.get('balance')
        rate = info.get('consumption_rate')
        gpu_summary = '、'.join(gpus) if gpus else 'CPU / 待检'
        return {
            'ok': True,
            'purpose': 'colab',
            'account_id': aid,
            'account_email': rec.get('account_email', ''),
            'balance': balance,
            'consumption_rate': rate,
            'gpus': gpus,
            'message': f'Colab 连通正常（可用 GPU：{gpu_summary} · 余额 {balance if balance is not None else "—"} CU）',
            'status': self.status('colab', account_id=aid),
        }

    def disconnect(self, purpose: str, account_id: str | None = None) -> dict:
        purpose = validate_purpose(purpose)
        aid = self._resolve_account_id(purpose, account_id)
        oauth = self._oauth(purpose, account_id=aid)
        oauth.path.unlink(missing_ok=True)
        self._invalidate_caches(purpose)
        return {
            'ok': True,
            'purpose': purpose,
            'account_id': aid,
            'status': self.status(purpose, account_id=aid),
        }
