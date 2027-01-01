"""Independent CLI Colab tunnel transport; no production imports or database writes."""
from __future__ import annotations

import asyncio
import inspect
import json
import logging
import math
import os
import random
import re
import struct
import time
import uuid
from datetime import datetime, timezone
from pathlib import Path
from urllib.parse import quote, urlencode

import httpx
from websockets.asyncio.client import connect

ROOT = Path(os.environ.get('DRAWING_ROOT', str(Path(__file__).resolve().parent.parent)))
TUNNEL = 'https://colab.research.google.com'
log = logging.getLogger(__name__)

DEFAULT_COLAB_ACCOUNT_ID = 'default'
COLAB_ACCOUNT_ID_RE = re.compile(r'^[A-Za-z0-9][A-Za-z0-9_-]{0,47}$')

GPU_VRAM_GB = {
    'G4': 96,
    'H100': 80,
    'A100_80GB': 80,
    'A100': 40,
    'L4': 24,
    'V100': 16,
    'T4': 16,
}
HIGH_RAM_FIXED_GPUS = frozenset({'L4', 'G4', 'H100', 'V5E1', 'V6E1'})


def parse_expires_at(value, *, default: float | None = 0.0) -> float | None:
    """Parse numeric epoch seconds or ISO 8601 datetime strings (including Z) to UNIX timestamp."""
    if value is None or isinstance(value, bool):
        return default
    if isinstance(value, (int, float)):
        num = float(value)
        return num if math.isfinite(num) else default
    text = str(value).strip()
    if not text:
        return default
    try:
        num = float(text)
        return num if math.isfinite(num) else default
    except ValueError:
        pass
    iso = text[:-1] + '+00:00' if text.endswith(('Z', 'z')) else text
    try:
        dt = datetime.fromisoformat(iso)
    except ValueError:
        return default
    if dt.tzinfo is None:
        dt = dt.replace(tzinfo=timezone.utc)
    return dt.timestamp()


def effective_gpu_vram_gb(gpu: str | None, high_ram: bool = False) -> int:
    """Return effective GPU VRAM in GB, accounting for A100 High-RAM (80 GB)."""
    key = str(gpu or '').strip().upper()
    if key == 'A100' and high_ram:
        return 80
    return GPU_VRAM_GB.get(key, 0)


def parse_nvidia_smi_memory(raw_memory) -> dict:
    """Parse first line of 'nvidia-smi --query-gpu=memory.used,memory.total' (MiB) into byte counts."""
    if not raw_memory:
        return {}
    try:
        used, total = str(raw_memory).splitlines()[0].split(',')
        return {
            'memory_used': int(used.strip()) * 1024**2,
            'memory_total': int(total.strip()) * 1024**2,
        }
    except (TypeError, ValueError, IndexError):
        return {}


_BASE_PUBLIC_HANDLE_FIELDS = (
    'state', 'gpu', 'mode', 'endpoint', 'started_at', 'ready_at', 'stopped_at',
    'stop_reason', 'stop_trigger', 'disconnected_at', 'error', 'actual_gpu',
    'memory_used', 'memory_total', 'message', 'gpu_strategy', 'candidate_gpus',
    'min_vram_gb', 'retry_attempt', 'retry_max', 'retry_interval',
    'next_retry_at', 'current_target_gpu', 'high_ram',
    'race_targets', 'race_status', 'winning_account', 'winning_gpu',
)


DEFAULT_GPU_FALLBACK_ORDER = ('G4', 'H100', 'A100', 'L4', 'T4')
GPU_ID_RE = re.compile(r'^[A-Z0-9][A-Z0-9_-]{0,23}$')
MAX_RACE_TARGETS = 8
DUPLICATE_RACE_ACCOUNT_MSG = (
    '同一 Colab 账号不能并发开启多路竞速（易触发 429 限流），请在该账号条目内配置多个候选 GPU'
)
_ACTIVE_RUNTIME_STATES = {
    'allocating', 'waiting_for_capacity', 'bootstrapping', 'syncing',
    'starting', 'starting_comfy', 'ready', 'stopping', 'allocation_unknown',
}
_HARD_QUOTA_OUTCOMES = {
    2, 3, 5,
    'OUTCOME_QUOTA_EXCEEDED_USAGE_TIME',
    'OUTCOME_QUOTA_DENIED_SUBSCRIPTION_TIER',
    'OUTCOME_DENYLISTED',
}
_CAPACITY_OUTCOMES = {
    1,
    'OUTCOME_QUOTA_DENIED_REQUESTED_VARIANTS',
    'NO_RUNTIMES',
    'NO_BACKENDS',
    'CAPACITY_UNAVAILABLE',
    'UNAVAILABLE',
}


def normalize_colab_account_id(account_id: str | None) -> str:
    value = str(account_id or '').strip()
    if not value or value == DEFAULT_COLAB_ACCOUNT_ID:
        return DEFAULT_COLAB_ACCOUNT_ID
    if not COLAB_ACCOUNT_ID_RE.fullmatch(value):
        raise ValueError('账号 ID 仅支持字母、数字、下划线或短横线（1-48 字符）')
    return value


def _parse_fallback_gpus(raw, primary_gpu: str) -> list[str]:
    if raw is None:
        seq = list(DEFAULT_GPU_FALLBACK_ORDER)
    elif isinstance(raw, str):
        seq = [x.strip() for x in raw.split(',') if x.strip()]
    elif isinstance(raw, (list, tuple)):
        seq = [str(x).strip() for x in raw if str(x).strip()]
    else:
        raise ValueError('fallback_gpus 须为 GPU 型号列表')
    candidates = []
    seen = set()
    for item in [primary_gpu, *seq]:
        up = str(item or '').strip().upper()
        if not up or up == 'CPU' or up in seen:
            continue
        seen.add(up)
        candidates.append(up)
    return candidates


def normalize_race_targets(
    raw_targets,
    *,
    default_high_ram: bool = False,
    max_targets: int = MAX_RACE_TARGETS,
) -> list[dict]:
    if not isinstance(raw_targets, (list, tuple)) or len(raw_targets) == 0:
        raise ValueError('race_targets 须为非空竞速账号目标列表')
    if len(raw_targets) > max_targets:
        raise ValueError(f'race_targets 最多支持 {max_targets} 个不同 Colab 账号并发竞速')

    normalized: list[dict] = []
    seen_accounts: set[str] = set()
    for item in raw_targets:
        if not isinstance(item, dict):
            raise ValueError('race_targets 每项须为包含 account_id 与 gpu 的对象')
        raw_acc = item.get('account_id') if item.get('account_id') is not None else item.get('colab_account')
        if raw_acc is None or not str(raw_acc).strip():
            raise ValueError('race_targets 每项必须显式指定 account_id')
        aid = normalize_colab_account_id(raw_acc)
        if aid in seen_accounts:
            raise ValueError(DUPLICATE_RACE_ACCOUNT_MSG)
        seen_accounts.add(aid)

        raw_tokens: list[str] = []
        for field_name in ('gpu', 'gpus'):
            raw_val = item.get(field_name)
            if raw_val is None:
                continue
            if isinstance(raw_val, str):
                raw_tokens.extend(part.strip() for part in raw_val.split(',') if part.strip())
            elif isinstance(raw_val, (list, tuple)):
                raw_tokens.extend(str(part).strip() for part in raw_val if str(part).strip())
            else:
                raise ValueError(f'账号 {aid} 的 {field_name} 参数格式无效')

        gpus_list: list[str] = []
        seen_gpus: set[str] = set()
        for tok in raw_tokens:
            up = tok.upper()
            if up == 'CPU':
                raise ValueError('多账号抢 GPU 竞速目标不能包含 CPU，请指定具体 GPU 型号')
            if not GPU_ID_RE.fullmatch(up):
                raise ValueError(f'无效的 GPU 型号：{tok}')
            if up not in seen_gpus:
                seen_gpus.add(up)
                gpus_list.append(up)
        if not gpus_list:
            raise ValueError(f'竞速账号 {aid} 必须指定至少一个目标 GPU（gpu 或 gpus）')

        raw_hr = item.get('high_ram')
        leg_hr = bool(default_high_ram) if raw_hr is None else bool(raw_hr)
        if len(gpus_list) == 1 and gpus_list[0] in HIGH_RAM_FIXED_GPUS:
            leg_hr = False

        normalized.append({
            'account_id': aid,
            'gpu': gpus_list[0],
            'gpus': gpus_list,
            'high_ram': leg_hr,
        })
    return normalized


def normalize_start_policy(
    gpu='G4',
    *,
    gpu_strategy='single',
    fallback_gpus=None,
    race_targets=None,
    min_vram_gb=0,
    auto_retry=None,
    max_retries=None,
    retry_interval=None,
    min_retry_interval: float = 15.0,
    default_high_ram: bool = False,
) -> dict:
    primary_gpu = str(gpu or 'G4').strip().upper() or 'G4'
    strategy = str(gpu_strategy or 'single').strip().lower()
    if strategy not in {'single', 'fallback', 'race'}:
        raise ValueError('gpu_strategy 仅支持 single、fallback 或 race')
    if strategy != 'race' and primary_gpu == 'CPU':
        strategy = 'single'

    if min_vram_gb in (None, ''):
        vram_req = 0.0
    elif isinstance(min_vram_gb, bool):
        raise ValueError('min_vram_gb 须为非负数字')
    else:
        try:
            vram_req = float(min_vram_gb)
        except (TypeError, ValueError) as exc:
            raise ValueError('min_vram_gb 须为非负数字') from exc
        if not math.isfinite(vram_req) or vram_req < 0:
            raise ValueError('min_vram_gb 须为非负数字')

    env_max_raw = os.environ.get('DRAWING_CAPACITY_MAX_RETRIES')
    try:
        env_max = max(0, int(env_max_raw)) if env_max_raw not in (None, '') else 0
    except ValueError:
        env_max = 0

    if auto_retry is False:
        retries = 0
    elif max_retries not in (None, ''):
        if isinstance(max_retries, bool):
            raise ValueError('max_retries 须为非负整数')
        try:
            retries = int(max_retries)
        except (TypeError, ValueError) as exc:
            raise ValueError('max_retries 须为非负整数') from exc
        if retries < 0 or retries > 120:
            raise ValueError('max_retries 须在 0 到 120 之间')
    elif auto_retry is True:
        retries = env_max if env_max > 0 else 20
    else:
        retries = env_max

    if retry_interval in (None, ''):
        env_int_raw = os.environ.get('DRAWING_CAPACITY_RETRY_INTERVAL', '30')
        try:
            raw_interval = float(env_int_raw)
        except ValueError:
            raw_interval = 30.0
    elif isinstance(retry_interval, bool):
        raise ValueError('retry_interval 须为数字')
    else:
        try:
            raw_interval = float(retry_interval)
        except (TypeError, ValueError) as exc:
            raise ValueError('retry_interval 须为数字') from exc
        if not math.isfinite(raw_interval) or raw_interval < 0:
            raise ValueError('retry_interval 须为非负数字')

    floor_interval = max(0.0, float(min_retry_interval))
    interval = max(floor_interval, min(300.0, raw_interval))

    normalized_race_targets: list[dict] = []
    if strategy == 'race':
        normalized_race_targets = normalize_race_targets(
            race_targets,
            default_high_ram=default_high_ram,
        )
        primary_gpu = normalized_race_targets[0]['gpu']
        candidates = []
        seen_cands: set[str] = set()
        for t in normalized_race_targets:
            for g in t['gpus']:
                if g not in seen_cands:
                    seen_cands.add(g)
                    candidates.append(g)
    elif primary_gpu == 'CPU':
        candidates = ['CPU']
    elif strategy == 'single':
        candidates = [primary_gpu]
    else:
        candidates = _parse_fallback_gpus(fallback_gpus, primary_gpu) or [primary_gpu]

    return {
        'gpu': primary_gpu,
        'gpu_strategy': strategy,
        'candidate_gpus': candidates,
        'race_targets': normalized_race_targets,
        'min_vram_gb': vram_req,
        'auto_retry': retries > 0,
        'retry_max': retries,
        'retry_interval': interval,
    }


class AdapterError(RuntimeError):
    pass


class TunnelRequestError(AdapterError):
    def __init__(self, message: str, *, status_code: int | None = None, payload=None, kind: str = 'unknown'):
        super().__init__(message)
        self.status_code = status_code
        self.payload = payload
        self.kind = kind


def _strip_xssi(text: str):
    if text.startswith(")]}'"):
        text = text.split('\n', 1)[-1]
    return text


def _parse_json_safe(text: str):
    cleaned = _strip_xssi(str(text or '')).strip()
    if not cleaned:
        return None
    try:
        return json.loads(cleaned)
    except ValueError:
        return None


def _classify_assign_payload(payload, *, is_post: bool = False) -> TunnelRequestError:
    if isinstance(payload, dict):
        outcome = payload.get('outcome')
        parts = [str(payload.get(k) or '') for k in ('outcome', 'error', 'reason', 'message', 'status', 'detail')]
        diag = ' '.join(p for p in parts if p).upper()
        if outcome in _HARD_QUOTA_OUTCOMES or any(tok in diag for tok in ('DENYLIST', 'SUBSCRIPTION', 'QUOTA_EXCEEDED', 'EXCEEDED_USAGE')):
            return TunnelRequestError(f'Colab 账号配额或权限受限（{outcome or diag}）', payload=payload, kind='quota')
        if outcome in _CAPACITY_OUTCOMES or any(tok in diag for tok in ('NO_RUNTIMES', 'NO_BACKENDS', 'CAPACITY', 'UNAVAILABLE', 'REQUESTED_VARIANTS')):
            return TunnelRequestError(f'当前规格暂无空闲算力（{outcome or diag}）', payload=payload, kind='capacity')
    if is_post:
        return TunnelRequestError('Colab 未返回可用实例连接信息，可能暂无空闲算力', payload=payload, kind='capacity')
    return TunnelRequestError('Colab未返回分配确认令牌', payload=payload, kind='http')


def _classify_http_error(status_code: int, text: str) -> TunnelRequestError:
    parsed = _parse_json_safe(text)
    if status_code in (401, 403):
        return TunnelRequestError(f'Colab 授权失效或无权限（HTTP {status_code}）', status_code=status_code, payload=parsed, kind='auth')
    if status_code == 429:
        return TunnelRequestError('Colab 请求频率受限（HTTP 429），已中止以保护账号', status_code=status_code, payload=parsed, kind='rate_limit')
    if status_code in (412, 502, 503, 504):
        diag_parts = [str(text or '')]
        if isinstance(parsed, dict):
            diag_parts.extend(str(parsed.get(k) or '') for k in ('outcome', 'error', 'reason', 'message', 'detail'))
        diag = ' '.join(diag_parts).upper()
        if any(tok in diag for tok in ('DENYLIST', 'SUBSCRIPTION', 'QUOTA_EXCEEDED', 'EXCEEDED_USAGE')):
            return TunnelRequestError(f'Colab 账号配额或权限受限（HTTP {status_code}）', status_code=status_code, payload=parsed, kind='quota')
        return TunnelRequestError(f'Colab 隧道暂不可用或无空闲算力（HTTP {status_code}）', status_code=status_code, payload=parsed, kind='capacity')
    return TunnelRequestError(f'Colab隧道请求失败（HTTP {status_code}）', status_code=status_code, payload=parsed, kind='http')


def _callable_accepts_kwarg(fn, name: str) -> bool:
    try:
        sig = inspect.signature(fn)
    except (TypeError, ValueError):
        return False
    for param in sig.parameters.values():
        if param.kind == inspect.Parameter.VAR_KEYWORD:
            return True
        if param.name == name and param.kind in (
            inspect.Parameter.POSITIONAL_OR_KEYWORD,
            inspect.Parameter.KEYWORD_ONLY,
        ):
            return True
    return False


async def _await_uncancellable(coro):
    """Run a critical cleanup/release coroutine in its own shielded Task until completion."""
    task = asyncio.ensure_future(coro)
    cancelled_count = 0
    while not task.done():
        try:
            return await asyncio.shield(task)
        except asyncio.CancelledError:
            cancelled_count += 1
    result = task.result()
    if cancelled_count:
        raise asyncio.CancelledError()
    return result


def private_json(path: Path, value):
    path.parent.mkdir(parents=True, exist_ok=True)
    temporary = path.with_name(path.name + '.' + uuid.uuid4().hex + '.tmp')
    fd = os.open(temporary, os.O_WRONLY | os.O_CREAT | os.O_EXCL, 0o600)
    try:
        with os.fdopen(fd, 'w', encoding='utf-8') as stream:
            json.dump(value, stream, ensure_ascii=False)
            stream.flush()
            os.fsync(stream.fileno())
        temporary.replace(path)
        path.chmod(0o600)
    finally:
        temporary.unlink(missing_ok=True)


class OAuth:
    """Refresh a project-private COPY; never write back to the source application."""
    def __init__(self, settings, purpose, account_id: str | None = None):
        self.settings, self.purpose = settings, purpose
        self.account_id = normalize_colab_account_id(account_id) if purpose == 'colab' and account_id else None
        self.lock = asyncio.Lock()

    def _base_path(self) -> Path:
        return Path(os.environ.get('DRAWING_' + self.purpose.upper() + '_CREDENTIALS')
                    or self.settings().get(self.purpose + '_credentials_file')
                    or ROOT / 'config' / 'private' / (self.purpose + '.json')).expanduser()

    def path_for(self, account_id: str | None = None) -> Path:
        base = self._base_path()
        if self.purpose != 'colab':
            return base
        aid = normalize_colab_account_id(account_id)
        if aid == DEFAULT_COLAB_ACCOUNT_ID:
            return base
        return base.parent / f'colab-{aid}.json'

    @property
    def active_account_id(self) -> str:
        if self.purpose != 'colab':
            return DEFAULT_COLAB_ACCOUNT_ID
        if self.account_id:
            return self.account_id
        raw = (self.settings() or {}).get('active_colab_account')
        try:
            return normalize_colab_account_id(raw)
        except ValueError:
            return DEFAULT_COLAB_ACCOUNT_ID

    @property
    def path(self):
        if self.purpose != 'colab':
            return self._base_path()
        return self.path_for(self.active_account_id)

    def for_account(self, account_id: str | None = None) -> 'OAuth':
        if self.purpose != 'colab':
            return self
        aid = normalize_colab_account_id(account_id) if account_id is not None else self.active_account_id
        if aid == self.active_account_id and self.account_id == aid:
            return self
        return OAuth(self.settings, 'colab', account_id=aid)

    def list_colab_account_ids(self) -> list[str]:
        ids = [DEFAULT_COLAB_ACCOUNT_ID]
        configured_meta = (self.settings() or {}).get('colab_accounts') or []
        if isinstance(configured_meta, list):
            for item in configured_meta:
                if isinstance(item, dict) and item.get('id'):
                    try:
                        aid = normalize_colab_account_id(item['id'])
                    except ValueError:
                        continue
                    if aid not in ids:
                        ids.append(aid)
        base = self._base_path()
        if base.parent.is_dir():
            for p in sorted(base.parent.glob('colab-*.json')):
                stem = p.stem[len('colab-'):]
                try:
                    aid = normalize_colab_account_id(stem)
                except ValueError:
                    continue
                if aid not in ids:
                    ids.append(aid)
        active = self.active_account_id
        if active not in ids:
            ids.append(active)
        return ids

    def credential(self, account_id: str | None = None):
        target = self.path_for(account_id) if (self.purpose == 'colab' and account_id is not None) else self.path
        try:
            result = json.loads(target.read_text(encoding='utf-8'))
            if not isinstance(result, dict):
                raise ValueError()
            return result
        except (OSError, ValueError):
            raise AdapterError(f'{self.purpose}授权文件缺失或无效，请配置独立凭据') from None

    async def token(self, force=False, account_id: str | None = None):
        async with self.lock:
            target = self.path_for(account_id) if (self.purpose == 'colab' and account_id is not None) else self.path
            c = self.credential(account_id=account_id)
            expires_at = parse_expires_at(c.get('expires_at'), default=0.0) or 0.0
            if not force and c.get('access_token') and expires_at > time.time() + 90:
                return c['access_token']
            if not c.get('refresh_token') or not c.get('client_id'):
                raise AdapterError(f'{self.purpose}缺少可刷新授权，请重新授权')
            data = {k: c[k] for k in ('client_id', 'client_secret', 'refresh_token') if c.get(k)}
            data['grant_type'] = 'refresh_token'
            try:
                async with httpx.AsyncClient(timeout=30) as client:
                    response = await client.post('https://oauth2.googleapis.com/token', data=data)
                if response.status_code != 200:
                    raise AdapterError(f'{self.purpose}授权刷新失败（HTTP {response.status_code}）')
                token = response.json()
                if not token.get('access_token'):
                    raise AdapterError(f'{self.purpose}授权刷新缺少令牌')
                c.update(access_token=token['access_token'], expires_at=time.time() + int(token.get('expires_in', 3600)))
                if token.get('refresh_token'):
                    c['refresh_token'] = token['refresh_token']
                private_json(target, c)
                return c['access_token']
            except httpx.HTTPError:
                raise AdapterError(f'{self.purpose}授权服务器连接失败') from None


class ColabRuntimeBase:
    """Shared Colab tunnel, quota/CU accounting, lifecycle, and Jupyter WS execution base."""

    _event_channel = 'runtime'
    _jupyter_username = 'drawing-studio'
    _unallocated_error_msg = 'GPU尚未申请'
    _reclaimed_error_msg = 'Colab运行时已回收或释放'
    _reset_stop_reason = '手动复位状态并清理残留实例'
    _reset_done_msg = '已完成状态复位与残留清理'
    _orphan_cleared_msg = '已确认无活跃实例，状态已复位'
    _allocation_unknown_stop_error = '分配结果未知，先recover_allocation再关闭'
    _stop_target_label = '运行时'
    _colab_runtime_label = 'Colab运行时'
    _jupyter_unreachable_msg = 'Jupyter控制通道不可达'
    _health_log_prefix = 'Runtime'
    _health_probe_states = frozenset({'ready', 'disconnected'})
    _active_states = _ACTIVE_RUNTIME_STATES

    def _init_colab_base(
        self,
        settings,
        emit,
        *,
        cu_ledger,
        protected_endpoints,
        scope,
        active_runtimes_provider,
        handle_path: Path,
        corrupted_msg: str,
    ):
        self.settings = settings
        self.emit = emit
        self.cu_ledger = cu_ledger
        self.protected_endpoints = protected_endpoints
        self.scope = scope
        self.active_runtimes_provider = active_runtimes_provider
        self.oauth = OAuth(settings, 'colab')
        self.path = handle_path
        try:
            self.handle = json.loads(self.path.read_text(encoding='utf-8'))
            if not isinstance(self.handle, dict):
                raise ValueError()
        except FileNotFoundError:
            self.handle = {'state': 'off'}
        except (OSError, ValueError):
            raise AdapterError(corrupted_msg) from None

        self.lifecycle_lock = asyncio.Lock()
        self.kernel_lock = asyncio.Lock()
        self.last_activity = float(self.handle.get('last_activity') or self.handle.get('ready_at') or time.time())
        self._status_checked = 0.0
        self._health_checked = 0.0
        self._health_failures = 0
        self._status_lock = asyncio.Lock()
        self._quota = None
        self._quota_checked = 0.0
        self._quota_lock = asyncio.Lock()
        self._starting_task = None
        self._post_inflight = False
        self._kernel_verified_id = None
        self._kernel_verified_at = 0.0
        self._min_retry_interval = 15.0
        self._sleep = asyncio.sleep
        self._jitter_fn = random.uniform

    @staticmethod
    def pack(message):
        body = json.dumps(message).encode()
        return struct.pack('>III', 2, 12, 12 + len(body)) + body

    @staticmethod
    def unpack(raw):
        if isinstance(raw, str):
            return json.loads(raw)
        if len(raw) < 8:
            raise AdapterError('无效Jupyter帧')
        count = int.from_bytes(raw[:4], 'big')
        if not 1 <= count <= (len(raw) - 4) // 4:
            raise AdapterError('无效Jupyter帧偏移')
        offsets = struct.unpack('>' + 'I' * count, raw[4:4 * (count + 1)])
        if offsets[0] < 4 * (count + 1) or list(offsets) != sorted(offsets) or offsets[-1] > len(raw):
            raise AdapterError('无效Jupyter帧范围')
        return json.loads(raw[offsets[0]:offsets[1] if count > 1 else len(raw)])

    def _protected_endpoint_set(self) -> set[str]:
        if not self.protected_endpoints:
            return set()
        raw = self.protected_endpoints() if callable(self.protected_endpoints) else self.protected_endpoints
        return {str(ep).strip() for ep in (raw or ()) if ep}

    def _snapshot_extra_fields(self) -> dict:
        return {}

    def _active_runtimes_snapshot(self) -> list[dict]:
        if callable(self.active_runtimes_provider):
            return list(self.active_runtimes_provider() or [])
        ep = self.handle.get('endpoint')
        return [{
            'scope': self.scope,
            'account_id': self._effective_account_id(),
            'gpu': self.handle.get('actual_gpu') or self.handle.get('gpu'),
            **self._snapshot_extra_fields(),
            'endpoint': ep,
            'active': bool(ep),
        }]

    def _save(self, **patch):
        self.handle.update(patch)
        private_json(self.path, self.handle)

    def touch_activity(self, at=None, *, persist=False):
        ts = time.time() if at is None else float(at)
        self.last_activity = ts if at is not None else max(self.last_activity, ts)
        if persist and self.handle.get('state') not in {None, 'off'}:
            self._save(last_activity=self.last_activity)
        return self.last_activity

    async def _event(self, state=None, message=None):
        if state:
            self._save(state=state)
        if message:
            logs = self.handle.get('logs', [])[-199:] + [{'time': time.time(), 'message': message, 'state': self.handle.get('state')}]
            self._save(logs=logs, message=message)
        result = self.emit(self._event_channel, {**self._public(), **({'message': message} if message else {})})
        if inspect.isawaitable(result):
            await result

    def _fallback_account_id(self) -> str | None:
        return None

    def _effective_account_id(self, account_id: str | None = None) -> str:
        if account_id is not None and str(account_id).strip() != '':
            return normalize_colab_account_id(account_id)
        if self.handle.get('endpoint') or self.handle.get('state') in (self._active_states | {'disconnected'}):
            bound = self.handle.get('colab_account')
            if bound:
                try:
                    return normalize_colab_account_id(bound)
                except ValueError:
                    pass
        fallback_aid = self._fallback_account_id()
        if fallback_aid:
            try:
                return normalize_colab_account_id(fallback_aid)
            except ValueError:
                pass
        return self.oauth.active_account_id

    def _on_disconnected(self):
        pass

    async def _on_teardown(self):
        self._kernel_verified_id = None
        self._kernel_verified_at = 0.0

    def _mark_disconnected(self, reason: str) -> bool:
        disconnected_at = self.handle.get('disconnected_at') or time.time()
        changed = self.handle.get('state') != 'disconnected' or self.handle.get('error') != reason
        if changed and self.cu_ledger is not None:
            self.cu_ledger.end_session(self.scope, reason='disconnected', ended_at=disconnected_at)
        self._on_disconnected()
        self._save(
            state='disconnected',
            error=reason,
            message=reason,
            memory_used=None,
            memory_total=None,
            disconnected_at=disconnected_at,
        )
        return changed

    async def _tun(self, method, path, params=None, headers=None, account_id: str | None = None):
        aid = self._effective_account_id(account_id)
        token = await self.oauth.token(account_id=aid)
        for attempt in range(2):
            try:
                async with httpx.AsyncClient(timeout=60) as client:
                    r = await client.request(
                        method,
                        TUNNEL + path,
                        params={'authuser': '0', **(params or {})},
                        headers={
                            'Authorization': 'Bearer ' + token,
                            'Accept': 'application/json',
                            'X-Colab-Client-Agent': 'colab-cli',
                            **(headers or {}),
                        },
                    )
            except httpx.HTTPError:
                raise TunnelRequestError(
                    'Colab隧道网络异常，操作结果可能未知；保留实例句柄后协调',
                    status_code=None,
                    payload=None,
                    kind='network',
                ) from None
            if r.status_code == 401 and attempt == 0:
                token = await self.oauth.token(force=True, account_id=aid)
                continue
            if r.status_code >= 400:
                raise _classify_http_error(r.status_code, r.text)
            text = _strip_xssi(r.text)
            try:
                return json.loads(text) if text.strip() else {}
            except ValueError:
                raise TunnelRequestError('Colab隧道返回无效JSON', status_code=r.status_code, kind='http') from None

    def _has_test_tunnel_override(self) -> bool:
        inst_dict = getattr(self, '__dict__', {})
        return any(k in inst_dict for k in ('_tun', '_tun_call', 'gpus', '_assignments', '_list_assignments'))

    def _validate_race_accounts_configured(self, race_targets: list[dict]) -> None:
        if self._has_test_tunnel_override():
            return
        oauth_obj = getattr(self, 'oauth', None)
        if oauth_obj is None or not hasattr(oauth_obj, 'path_for'):
            return
        missing = [t['account_id'] for t in race_targets if not oauth_obj.path_for(t['account_id']).is_file()]
        if missing:
            raise ValueError(f'以下参与竞速的 Colab 账号尚未完成授权或缺少凭据文件：{", ".join(missing)}')

    async def _tun_call(self, method, path, params=None, headers=None, account_id: str | None = None):
        clean_aid = (
            normalize_colab_account_id(account_id)
            if (account_id is not None and str(account_id).strip() != '')
            else None
        )
        if clean_aid is not None and _callable_accepts_kwarg(self._tun, 'account_id'):
            if params is None and headers is None:
                return await self._tun(method, path, account_id=clean_aid)
            if headers is None:
                return await self._tun(method, path, params, account_id=clean_aid)
            return await self._tun(method, path, params, headers, account_id=clean_aid)
        if clean_aid is None or clean_aid == self._effective_account_id():
            if params is None and headers is None:
                return await self._tun(method, path)
            if headers is None:
                return await self._tun(method, path, params)
            return await self._tun(method, path, params, headers)
        return await self._tun(method, path, params, headers, account_id=clean_aid)

    async def _assignments(self, account_id: str | None = None):
        data = await self._tun_call('GET', '/tun/m/assignments', account_id=account_id)
        return data if isinstance(data, list) else data.get('assignments', [])

    async def _list_assignments(self, account_id: str | None = None):
        clean_aid = (
            normalize_colab_account_id(account_id)
            if (account_id is not None and str(account_id).strip() != '')
            else None
        )
        if clean_aid is not None and _callable_accepts_kwarg(self._assignments, 'account_id'):
            return await self._assignments(account_id=clean_aid)
        if clean_aid is None or clean_aid == self._effective_account_id():
            return await self._assignments()
        return await self._assignments(account_id=clean_aid)

    async def gpus(self, account_id: str | None = None):
        aid = self._effective_account_id(account_id)
        info = await self._tun_call('GET', '/tun/m/ccu-info', account_id=account_id)
        # Live tunnel may return protobuf JSON's compact positional array.
        if isinstance(info, list):
            info = dict(zip(('currentBalance', 'consumptionRateHourly', 'assignmentsCount', 'eligibleGpus', 'unused4', 'unused5', 'eligibleTpus'), info))
        quota_snapshot = {
            'balance': info.get('currentBalance'),
            'consumption_rate': info.get('consumptionRateHourly'),
            'assignments_count': info.get('assignmentsCount'),
            'account_id': aid,
            'updated_at': time.time(),
        }
        if aid == self._effective_account_id():
            self._quota = quota_snapshot
            self._quota_checked = time.monotonic()
        if self.cu_ledger is not None:
            self.cu_ledger.record_sample(
                aid,
                info.get('currentBalance'),
                info.get('consumptionRateHourly'),
                info.get('assignmentsCount'),
                active_runtimes=self._active_runtimes_snapshot(),
            )
        return {
            'gpus': [{'id': str(g).upper(), 'name': str(g).upper(), 'eligible': True} for g in info.get('eligibleGpus', [])],
            'balance': info.get('currentBalance'),
            'consumption_rate': info.get('consumptionRateHourly'),
            'assignments_count': info.get('assignmentsCount'),
            'cpu_available': True,
            'account_id': aid,
        }

    async def quota(self, force=False):
        """Return cached Colab CU balance and burn rate without failing runtime status checks."""
        aid = self._effective_account_id()
        same_account = self._quota is not None and (self._quota.get('account_id') in (None, aid))
        if not force and same_account and time.monotonic() - self._quota_checked < 60:
            return dict(self._quota)
        async with self._quota_lock:
            same_account = self._quota is not None and (self._quota.get('account_id') in (None, aid))
            if not force and same_account and time.monotonic() - self._quota_checked < 60:
                return dict(self._quota)
            if not self.oauth.path_for(aid).is_file():
                return None
            try:
                await self.gpus(account_id=aid)
            except Exception:
                pass
            return dict(self._quota) if (self._quota and self._quota.get('account_id') in (None, aid)) else None

    def _proxy(self, assignment):
        p = assignment.get('runtimeProxyInfo') or {}
        if not p.get('url') or not p.get('token'):
            raise AdapterError('Colab实例缺少代理连接信息')
        self._save(
            endpoint=assignment['endpoint'],
            proxy_url=p['url'].rstrip('/'),
            proxy_token=p['token'],
            proxy_expires_at=time.time() + int(p.get('tokenExpiresInSeconds') or 3600),
        )

    async def _connection(self):
        if not self.handle.get('endpoint'):
            raise AdapterError(self._unallocated_error_msg)
        if self.handle.get('proxy_token') and self.handle.get('proxy_expires_at', 0) > time.time() + 120:
            return self.handle['proxy_url'], self.handle['proxy_token']
        matched = next((a for a in await self._assignments() if a.get('endpoint') == self.handle['endpoint']), None)
        if not matched:
            self._mark_disconnected(self._reclaimed_error_msg)
            await self._event('disconnected', self._reclaimed_error_msg)
            raise AdapterError(self._reclaimed_error_msg)
        self._proxy(matched)
        return self.handle['proxy_url'], self.handle['proxy_token']

    async def _allocate_colab_instance(
        self,
        *,
        aid: str,
        candidates: list[str],
        retry_max: int,
        retry_interval: float,
        use_high_ram: bool,
        start_balance,
        instance_noun: str = '实例',
    ) -> tuple[dict, str]:
        baseline_rows = await self._list_assignments(account_id=aid)
        baseline_endpoints = {
            a.get('endpoint') for a in baseline_rows if isinstance(a, dict) and a.get('endpoint')
        }
        self._save(baseline_endpoints=sorted(baseline_endpoints))

        assigned = None
        target_gpu = candidates[0]
        retry_max = max(0, int(retry_max))
        retry_interval = max(0.0, float(retry_interval))

        for attempt in range(retry_max + 1):
            target_gpu = candidates[attempt % len(candidates)]
            request_id = str(uuid.uuid4())
            params = {'nbh': request_id.replace('-', '_').ljust(44, '.')}
            if target_gpu != 'CPU':
                params.update(variant='GPU', accelerator=target_gpu)
            if use_high_ram and target_gpu not in HIGH_RAM_FIXED_GPUS:
                params['shape'] = 'hm'
            self._save(
                gpu=target_gpu,
                current_target_gpu=target_gpu,
                retry_attempt=attempt,
                next_retry_at=None,
                request_id=request_id,
                assign_params=params,
                session_start_balance=start_balance,
                colab_account=aid,
            )
            if attempt == 0:
                await self._event('allocating', f'正在申请{self._colab_runtime_label}（{target_gpu}）')
            else:
                await self._event('allocating', f'第 {attempt + 1}/{retry_max + 1} 次尝试申请 {target_gpu} 运行时')

            self._post_inflight = False
            try:
                first = await self._tun_call('GET', '/tun/m/assign', params, account_id=aid)
                if isinstance(first, dict) and first.get('endpoint'):
                    assigned = first
                else:
                    if not isinstance(first, dict) or not first.get('token'):
                        raise _classify_assign_payload(first, is_post=False)
                    # Persist ambiguity BEFORE the non-idempotent network round trip.
                    self._post_inflight = True
                    self._save(state='allocation_unknown')
                    assigned = await self._tun_call(
                        'POST',
                        '/tun/m/assign',
                        params,
                        {'X-Goog-Colab-Token': first['token']},
                        account_id=aid,
                    )
                    if not isinstance(assigned, dict) or not assigned.get('endpoint'):
                        raise _classify_assign_payload(assigned, is_post=True)
                    self._post_inflight = False
                break
            except TunnelRequestError as exc:
                # Reconcile remote assignments whenever POST was sent or capacity/network ambiguity occurred.
                if self._post_inflight or exc.kind in {'capacity', 'network'}:
                    try:
                        live_rows = await self._list_assignments(account_id=aid)
                    except AdapterError:
                        live_rows = None
                    if live_rows is None:
                        if self._post_inflight:
                            raise TunnelRequestError(
                                '分配请求后无法连接 Colab 对账接口，运行状态未知，请人工核对后再试',
                                kind='unknown',
                            ) from exc
                    else:
                        protected = self._protected_endpoint_set()
                        new_rows = [
                            a for a in live_rows
                            if isinstance(a, dict)
                            and a.get('endpoint')
                            and a.get('endpoint') not in baseline_endpoints
                            and a.get('endpoint') not in protected
                        ]
                        if new_rows:
                            matched_new = new_rows[0]
                            proxy_info = matched_new.get('runtimeProxyInfo') or {}
                            if proxy_info.get('url') and proxy_info.get('token'):
                                assigned = matched_new
                                self._post_inflight = False
                                self._save(state='allocating', current_target_gpu=target_gpu)
                                await self._event(
                                    'allocating',
                                    f'远端对账发现已分配的{instance_noun}（{matched_new.get("endpoint")}），直接接管',
                                )
                                break
                            raise TunnelRequestError(
                                f'远端对账发现未完整就绪的{instance_noun}句柄，请人工核对后再试',
                                kind='unknown',
                            ) from exc
                        # Remote confirmed zero orphaned instance created on Colab.
                        self._post_inflight = False

                if exc.kind in {'auth', 'rate_limit', 'quota', 'http', 'unknown'}:
                    raise
                if attempt >= retry_max:
                    raise TunnelRequestError(
                        f'{target_gpu} 暂无空闲算力（已尝试 {retry_max + 1} 次均未成功）：{exc}',
                        status_code=exc.status_code,
                        payload=exc.payload,
                        kind=exc.kind,
                    ) from exc

                jitter = float(self._jitter_fn(0.0, 2.0)) if retry_interval > 0 else 0.0
                delay = max(0.0, retry_interval + jitter)
                next_gpu = candidates[(attempt + 1) % len(candidates)]
                next_at = time.time() + delay
                msg = (
                    f'{target_gpu} 暂无空闲算力，{int(round(delay))} 秒后进行第 '
                    f'{attempt + 2}/{retry_max + 1} 次自动抢卡（目标：{next_gpu}）'
                )
                self._save(
                    state='waiting_for_capacity',
                    retry_attempt=attempt + 1,
                    next_retry_at=next_at,
                    current_target_gpu=next_gpu,
                    error=None,
                )
                await self._event('waiting_for_capacity', msg)
                await self._sleep(delay)

        self._save(next_retry_at=None, current_target_gpu=target_gpu)
        self._proxy(assigned)
        return assigned, target_gpu

    async def _allocate_colab_race(
        self,
        *,
        race_targets: list[dict],
        min_vram_gb: float = 0.0,
        retry_max: int = 20,
        retry_interval: float = 25.0,
        validate_candidates=None,
        instance_noun: str = '实例',
    ) -> tuple[dict, str, str, bool, float | None]:
        """Concurrently race multiple Colab accounts for GPUs; first valid hit wins, extra hits auto-unassign."""
        retry_max = max(0, int(retry_max))
        retry_interval = max(0.0, float(retry_interval))
        min_vram = max(0.0, float(min_vram_gb or 0.0))

        winner_lock = asyncio.Lock()
        winner: dict | None = None
        stop_requested = False
        race_baselines: dict[str, list[str]] = {}
        leg_errors: dict[str, BaseException] = {}
        leg_unknown: set[str] = set()

        race_status: list[dict] = [
            {
                'account_id': t['account_id'],
                'gpus': list(t['gpus']),
                'high_ram': bool(t.get('high_ram', False)),
                'current_target_gpu': t['gpus'][0],
                'state': 'allocating',
                'attempt': 0,
                'retry_max': retry_max,
                'next_retry_at': None,
                'message': f"[{t['account_id']}] 正在核对可用 GPU（{'/'.join(t['gpus'])}）",
            }
            for t in race_targets
        ]
        self._save(
            race_targets=[dict(t) for t in race_targets],
            race_status=[dict(r) for r in race_status],
            race_baselines={},
            winning_account=None,
            winning_gpu=None,
        )

        tasks: list[asyncio.Task | None] = [None] * len(race_targets)

        def _sync_handle_from_race_status() -> str:
            if winner is not None:
                self._save(race_status=[dict(r) for r in race_status])
                return self.handle.get('state') or 'allocating'
            active_rows = [r for r in race_status if r['state'] in {'allocating', 'waiting_for_capacity'}]
            if active_rows and all(r['state'] == 'waiting_for_capacity' for r in active_rows):
                agg_state = 'waiting_for_capacity'
            else:
                agg_state = 'allocating'
            next_times = [float(r['next_retry_at']) for r in active_rows if r.get('next_retry_at') is not None]
            max_attempt = max((int(r.get('attempt') or 0) for r in (active_rows or race_status)), default=0)
            active_targets = [str(r.get('current_target_gpu') or '') for r in active_rows if r.get('current_target_gpu')]
            dedup_targets = list(dict.fromkeys(active_targets))
            self._save(
                state=agg_state,
                retry_attempt=max_attempt,
                next_retry_at=min(next_times) if next_times else None,
                current_target_gpu=' / '.join(dedup_targets) if dedup_targets else self.handle.get('gpu'),
                race_status=[dict(r) for r in race_status],
            )
            return agg_state

        async def _run_leg(idx: int, target: dict):
            nonlocal winner
            aid = target['account_id']
            requested_gpus = list(target['gpus'])
            leg_high_ram = bool(target.get('high_ram', False))
            leg_baseline_endpoints: set[str] = set()
            leg_post_inflight = False
            unclaimed_assigned: dict | None = None
            start_balance = None
            target_gpu = requested_gpus[0]
            eff_hr = False if target_gpu in HIGH_RAM_FIXED_GPUS else leg_high_ram

            async def _claim_or_release(assigned_row: dict, attempt_idx: int) -> bool:
                nonlocal winner, unclaimed_assigned
                ep = assigned_row.get('endpoint')
                proxy_info = assigned_row.get('runtimeProxyInfo') or {}
                has_valid_proxy = bool(proxy_info.get('url') and proxy_info.get('token'))
                claimed = False
                async with winner_lock:
                    if winner is None and ep and has_valid_proxy and not stop_requested:
                        winner = {
                            'assigned': assigned_row,
                            'aid': aid,
                            'gpu': target_gpu,
                            'high_ram': eff_hr,
                            'start_balance': start_balance,
                        }
                        unclaimed_assigned = None
                        claimed = True
                        race_status[idx].update(
                            state='won',
                            attempt=attempt_idx,
                            current_target_gpu=target_gpu,
                            next_retry_at=None,
                            message=f'[{aid}] 成功抢到 {target_gpu}，已接管启动',
                        )
                        for other_idx, other_task in enumerate(tasks):
                            if other_idx != idx and other_task is not None and not other_task.done():
                                if race_status[other_idx]['state'] in {'allocating', 'waiting_for_capacity'}:
                                    other_aid = race_status[other_idx]['account_id']
                                    race_status[other_idx].update(
                                        state='cancelled',
                                        next_retry_at=None,
                                        message=f'[{other_aid}] 账号 {aid} 已抢到 {target_gpu}，自动终止本路抢卡',
                                    )
                                other_task.cancel()
                        self._save(
                            state='allocating',
                            colab_account=aid,
                            gpu=target_gpu,
                            current_target_gpu=target_gpu,
                            high_ram=eff_hr,
                            session_start_balance=start_balance,
                            winning_account=aid,
                            winning_gpu=target_gpu,
                            retry_attempt=attempt_idx,
                            next_retry_at=None,
                            race_status=[dict(r) for r in race_status],
                        )
                        self._proxy(assigned_row)

                if claimed:
                    await self._event(
                        'allocating',
                        f'多账号竞速命中：账号 {aid} 率先抢到 {target_gpu}，其余分支已自动终止',
                    )
                    return True

                # Losing simultaneous hit or post-stop arrival: immediately release remote endpoint!
                if ep and ep not in self._protected_endpoint_set():
                    try:
                        await self._unassign_endpoint(ep, strict=False, account_id=aid)
                        unclaimed_assigned = None
                    except Exception as rel_exc:
                        log.warning('Failed to release losing concurrent endpoint %s on %s: %s', ep, aid, rel_exc)
                race_status[idx].update(
                    state='cancelled',
                    next_retry_at=None,
                    message=f'[{aid}] 并发命中 {target_gpu} 但另一账号已先胜出，已自动释放多余实例',
                )
                self._save(race_status=[dict(r) for r in race_status])
                return False

            async def _reconcile_and_release_inflight():
                try:
                    live_rows = await self._list_assignments(account_id=aid)
                except Exception as rec_exc:
                    log.warning('Failed to reconcile in-flight assign on cancelled leg %s: %s', aid, rec_exc)
                    leg_unknown.add(aid)
                    return
                protected = self._protected_endpoint_set()
                won_ep = (winner or {}).get('assigned', {}).get('endpoint')
                for row in (live_rows or []):
                    if not isinstance(row, dict):
                        continue
                    ep = row.get('endpoint')
                    if ep and ep not in leg_baseline_endpoints and ep not in protected and ep != won_ep:
                        try:
                            await self._unassign_endpoint(ep, strict=False, account_id=aid)
                        except Exception as un_exc:
                            log.warning('Failed to unassign orphan %s on cancelled leg %s: %s', ep, aid, un_exc)

            try:
                if idx > 0:
                    stagger = max(0.0, float(self._jitter_fn(0.0, 0.12))) * idx
                    if stagger > 0:
                        await self._sleep(stagger)
                if winner is not None or stop_requested:
                    return

                baseline_rows = await self._list_assignments(account_id=aid)
                leg_baseline_endpoints = {
                    a.get('endpoint') for a in (baseline_rows or []) if isinstance(a, dict) and a.get('endpoint')
                }
                race_baselines[aid] = sorted(leg_baseline_endpoints)
                self._save(race_baselines=dict(race_baselines))

                available = await self.gpus(account_id=aid)
                eligible_ids = [
                    str(r['id']).upper() for r in (available.get('gpus') or []) if r.get('eligible', True)
                ]
                start_balance = available.get('balance')

                try:
                    pool = (
                        validate_candidates(requested_gpus, 'race')
                        if validate_candidates is not None
                        else requested_gpus
                    )
                except AdapterError as val_exc:
                    raise TunnelRequestError(str(val_exc), kind='ineligible') from val_exc

                if len(pool) == 1 and min_vram <= 0:
                    if pool[0] not in eligible_ids:
                        raise TunnelRequestError(
                            f'账号 {aid} 当前真实可用列表中不包含 {pool[0]}',
                            kind='ineligible',
                        )
                    candidates = [pool[0]]
                else:
                    candidates = [
                        g for g in pool
                        if g in eligible_ids
                        and (min_vram <= 0 or effective_gpu_vram_gb(g, high_ram=leg_high_ram) >= min_vram)
                    ]
                    if not candidates:
                        if not any(g in eligible_ids for g in pool):
                            raise TunnelRequestError(
                                f'账号 {aid} 当前不可用目标 GPU（{"/".join(pool)}）',
                                kind='ineligible',
                            )
                        raise TunnelRequestError(
                            f'账号 {aid} 没有满足显存下限（≥ {min_vram:g} GB）的可用 GPU',
                            kind='ineligible',
                        )

                race_status[idx]['gpus'] = list(candidates)
                race_status[idx]['current_target_gpu'] = candidates[0]

                for attempt in range(retry_max + 1):
                    if winner is not None or stop_requested:
                        return
                    target_gpu = candidates[attempt % len(candidates)]
                    eff_hr = False if target_gpu in HIGH_RAM_FIXED_GPUS else leg_high_ram
                    request_id = str(uuid.uuid4())
                    params = {'nbh': request_id.replace('-', '_').ljust(44, '.')}
                    if target_gpu != 'CPU':
                        params.update(variant='GPU', accelerator=target_gpu)
                    if eff_hr and target_gpu not in HIGH_RAM_FIXED_GPUS:
                        params['shape'] = 'hm'

                    attempt_msg = (
                        f'[{aid}] 正在申请 {target_gpu} {self._colab_runtime_label}'
                        if attempt == 0
                        else f'[{aid}] 第 {attempt + 1}/{retry_max + 1} 次尝试抢卡 {target_gpu}'
                    )
                    race_status[idx].update(
                        state='allocating',
                        attempt=attempt,
                        current_target_gpu=target_gpu,
                        next_retry_at=None,
                        message=attempt_msg,
                    )
                    agg_st = _sync_handle_from_race_status()
                    await self._event(agg_st, attempt_msg)

                    leg_post_inflight = False
                    assigned = None
                    try:
                        first = await self._tun_call('GET', '/tun/m/assign', params, account_id=aid)
                        if isinstance(first, dict) and first.get('endpoint'):
                            unclaimed_assigned = first
                            assigned = first
                        else:
                            if not isinstance(first, dict) or not first.get('token'):
                                raise _classify_assign_payload(first, is_post=False)
                            if winner is not None or stop_requested:
                                race_status[idx].update(
                                    state='cancelled',
                                    next_retry_at=None,
                                    message=f'[{aid}] 其他账号已抢到，取消分配请求',
                                )
                                _sync_handle_from_race_status()
                                return
                            leg_post_inflight = True
                            post_res = await self._tun_call(
                                'POST',
                                '/tun/m/assign',
                                params,
                                {'X-Goog-Colab-Token': first['token']},
                                account_id=aid,
                            )
                            if not isinstance(post_res, dict) or not post_res.get('endpoint'):
                                raise _classify_assign_payload(post_res, is_post=True)
                            unclaimed_assigned = post_res
                            leg_post_inflight = False
                            assigned = post_res

                        await _await_uncancellable(_claim_or_release(assigned, attempt))
                        return
                    except TunnelRequestError as exc:
                        if leg_post_inflight or exc.kind in {'capacity', 'network'}:
                            try:
                                live_rows = await self._list_assignments(account_id=aid)
                            except AdapterError:
                                live_rows = None
                            if live_rows is None:
                                if leg_post_inflight:
                                    leg_unknown.add(aid)
                                    leg_post_inflight = False
                                    raise TunnelRequestError(
                                        f'账号 {aid} 分配请求后无法连接 Colab 对账接口，运行状态待核对',
                                        kind='unknown',
                                    ) from exc
                            else:
                                protected = self._protected_endpoint_set()
                                won_ep = (winner or {}).get('assigned', {}).get('endpoint')
                                new_rows = [
                                    a for a in live_rows
                                    if isinstance(a, dict)
                                    and a.get('endpoint')
                                    and a.get('endpoint') not in leg_baseline_endpoints
                                    and a.get('endpoint') not in protected
                                    and a.get('endpoint') != won_ep
                                ]
                                leg_post_inflight = False
                                if new_rows:
                                    matched_new = new_rows[0]
                                    proxy_info = matched_new.get('runtimeProxyInfo') or {}
                                    if proxy_info.get('url') and proxy_info.get('token'):
                                        unclaimed_assigned = matched_new
                                        await _await_uncancellable(_claim_or_release(matched_new, attempt))
                                        return
                                    try:
                                        await _await_uncancellable(
                                            self._unassign_endpoint(
                                                matched_new['endpoint'], strict=False, account_id=aid
                                            )
                                        )
                                    except Exception:
                                        leg_unknown.add(aid)
                                    raise TunnelRequestError(
                                        f'账号 {aid} 远端对账发现未完整就绪的{instance_noun}句柄',
                                        kind='unknown',
                                    ) from exc

                        if exc.kind in {'auth', 'rate_limit', 'quota', 'ineligible', 'http', 'unknown'}:
                            raise
                        if attempt >= retry_max:
                            raise TunnelRequestError(
                                f'{target_gpu} 暂无空闲算力（已尝试 {retry_max + 1} 次）：{exc}',
                                status_code=exc.status_code,
                                payload=exc.payload,
                                kind=exc.kind,
                            ) from exc

                        if winner is not None or stop_requested:
                            return

                        jitter = float(self._jitter_fn(0.0, 2.0)) if retry_interval > 0 else 0.0
                        delay = max(0.0, retry_interval + jitter)
                        next_gpu = candidates[(attempt + 1) % len(candidates)]
                        next_at = time.time() + delay
                        wait_msg = (
                            f'[{aid}] {target_gpu} 暂无空闲算力，{int(round(delay))} 秒后进行第 '
                            f'{attempt + 2}/{retry_max + 1} 次抢卡（目标：{next_gpu}）'
                        )
                        race_status[idx].update(
                            state='waiting_for_capacity',
                            attempt=attempt + 1,
                            next_retry_at=next_at,
                            current_target_gpu=next_gpu,
                            message=wait_msg,
                        )
                        agg_st = _sync_handle_from_race_status()
                        if winner is None:
                            await self._event(agg_st, wait_msg)
                        await self._sleep(delay)
            except asyncio.CancelledError:
                if unclaimed_assigned is not None:
                    ep = unclaimed_assigned.get('endpoint')
                    unclaimed_assigned = None
                    if ep and ep not in self._protected_endpoint_set():
                        try:
                            await _await_uncancellable(
                                self._unassign_endpoint(ep, strict=False, account_id=aid)
                            )
                        except Exception as rel_exc:
                            log.warning('Failed to release unclaimed endpoint %s on %s: %s', ep, aid, rel_exc)
                elif leg_post_inflight:
                    leg_post_inflight = False
                    await _await_uncancellable(_reconcile_and_release_inflight())
                if race_status[idx]['state'] not in {'won', 'failed'}:
                    race_status[idx].update(
                        state='cancelled',
                        next_retry_at=None,
                        message=(
                            race_status[idx]['message']
                            if race_status[idx]['state'] == 'cancelled'
                            else f'[{aid}] 抢卡已取消并完成远端对账清理'
                        ),
                    )
                    self._save(race_status=[dict(r) for r in race_status])
                raise
            except AdapterError as exc:
                leg_errors[aid] = exc
                fail_msg = f'[{aid}] 本路停止竞速：{exc}'
                race_status[idx].update(
                    state='failed',
                    next_retry_at=None,
                    message=fail_msg,
                )
                agg_st = _sync_handle_from_race_status()
                if winner is None and not stop_requested:
                    await self._event(agg_st, fail_msg)
            except Exception as exc:
                leg_errors[aid] = TunnelRequestError(f'账号 {aid} 竞速异常：{exc}', kind='unknown')
                fail_msg = f'[{aid}] 本路异常退出：{exc}'
                race_status[idx].update(
                    state='failed',
                    next_retry_at=None,
                    message=fail_msg,
                )
                agg_st = _sync_handle_from_race_status()
                if winner is None and not stop_requested:
                    await self._event(agg_st, fail_msg)

        for idx, target in enumerate(race_targets):
            tasks[idx] = asyncio.create_task(_run_leg(idx, target))

        try:
            await asyncio.gather(*tasks, return_exceptions=True)
        except asyncio.CancelledError:
            stop_requested = True
            for t in tasks:
                if t is not None and not t.done():
                    t.cancel()
            await _await_uncancellable(asyncio.gather(*tasks, return_exceptions=True))
            raise

        if winner is not None:
            self._save(
                next_retry_at=None,
                colab_account=winner['aid'],
                gpu=winner['gpu'],
                current_target_gpu=winner['gpu'],
                high_ram=winner['high_ram'],
                winning_account=winner['aid'],
                winning_gpu=winner['gpu'],
                session_start_balance=winner['start_balance'],
                race_status=[dict(r) for r in race_status],
            )
            return (
                winner['assigned'],
                winner['aid'],
                winner['gpu'],
                winner['high_ram'],
                winner['start_balance'],
            )

        if leg_unknown:
            self._post_inflight = True
        summary_parts = []
        kinds = []
        for t in race_targets:
            t_aid = t['account_id']
            err = leg_errors.get(t_aid)
            if isinstance(err, TunnelRequestError):
                kinds.append(err.kind)
            summary_parts.append(f"{t_aid}({'/'.join(t['gpus'])}): {err or '未分配到算力'}")
        agg_kind = (
            'unknown'
            if (leg_unknown or 'unknown' in kinds)
            else 'capacity'
            if 'capacity' in kinds
            else (kinds[0] if kinds else 'http')
        )
        raise TunnelRequestError(
            '多账号并发抢卡全部未成功 — ' + '；'.join(summary_parts),
            kind=agg_kind,
        )

    async def _unassign_endpoint(self, endpoint: str, *, strict: bool = False, account_id: str | None = None):
        path = '/tun/m/unassign/' + quote(endpoint, safe='')
        confirmation = await self._tun_call('GET', path, account_id=account_id)
        if not isinstance(confirmation, dict) or not confirmation.get('token'):
            if strict:
                raise AdapterError('Colab未返回释放确认令牌')
            return
        await self._tun_call('POST', path, headers={'X-Goog-Colab-Token': confirmation['token']}, account_id=account_id)
        if strict and any(a.get('endpoint') == endpoint for a in await self._list_assignments(account_id=account_id)):
            raise AdapterError('Colab尚未确认释放，保留句柄，请重试关闭')

    async def _reconcile_race_baselines_and_release(self, race_baselines: dict, *, exclude_endpoint: str | None = None) -> None:
        protected = self._protected_endpoint_set()
        for r_aid, base_list in race_baselines.items():
            base_set = set(base_list or [])
            try:
                rows = await self._list_assignments(account_id=r_aid)
            except Exception:
                rows = []
            for row in (rows or []):
                ep = row.get('endpoint') if isinstance(row, dict) else None
                if ep and ep != exclude_endpoint and ep not in protected and ep not in base_set:
                    try:
                        await self._unassign_endpoint(ep, strict=False, account_id=r_aid)
                    except Exception:
                        pass

    async def reset(self):
        """Force reset runtime state to off while protecting external and sibling-runtime instances."""
        async with self.lifecycle_lock:
            owned = self.handle.get('endpoint')
            bound_aid = self.handle.get('colab_account')
            protected = self._protected_endpoint_set()
            race_baselines = self.handle.get('race_baselines')

            if isinstance(race_baselines, dict) and race_baselines:
                if owned and owned not in protected:
                    try:
                        rows = await self._list_assignments(account_id=bound_aid)
                    except Exception:
                        rows = []
                    if any(isinstance(a, dict) and a.get('endpoint') == owned for a in rows):
                        try:
                            await self._unassign_endpoint(owned, strict=False, account_id=bound_aid)
                        except Exception:
                            pass
                await self._reconcile_race_baselines_and_release(race_baselines, exclude_endpoint=owned)
            else:
                try:
                    rows = await self._list_assignments(account_id=bound_aid)
                except Exception:
                    rows = []
                baseline = set(self.handle.get('baseline_endpoints') or [])
                targets = []
                if owned:
                    if owned not in protected and any(a.get('endpoint') == owned for a in rows):
                        targets = [owned]
                elif self.handle.get('state') == 'allocation_unknown' or 'baseline_endpoints' in self.handle:
                    targets = [
                        a.get('endpoint') for a in rows
                        if a.get('endpoint') and a.get('endpoint') not in protected and a.get('endpoint') not in baseline
                    ]
                for endpoint in targets:
                    try:
                        await self._unassign_endpoint(endpoint, strict=False, account_id=bound_aid)
                    except Exception:
                        pass
            if self.cu_ledger is not None:
                self.cu_ledger.end_session(self.scope, reason='manual_reset')
            prev_logs = list(self.handle.get('logs') or [])[-180:]
            self.handle = {
                'state': 'off',
                'stopped_at': time.time(),
                'stop_reason': self._reset_stop_reason,
                'stop_trigger': 'manual_reset',
                'logs': prev_logs,
            }
            self._health_failures = 0
            await self._on_teardown()
            await self._event('off', self._reset_done_msg)
            return self._public()

    async def stop(self, *, reason=None, trigger='manual', require_ready=False):
        if require_ready and self.handle.get('state') != 'ready':
            return self._public()
        starting = self._starting_task
        if starting and starting is not asyncio.current_task() and not starting.done():
            starting.cancel()
            await asyncio.gather(starting, return_exceptions=True)
        async with self.lifecycle_lock:
            if require_ready and self.handle.get('state') != 'ready':
                return self._public()
            reason_text = reason or ('空闲超时自动关机' if trigger == 'idle_watchdog' else '手动关机')
            endpoint = self.handle.get('endpoint')
            bound_aid = self.handle.get('colab_account')
            protected = self._protected_endpoint_set()
            baseline = set(self.handle.get('baseline_endpoints') or [])
            race_baselines = self.handle.get('race_baselines')
            if not endpoint:
                if isinstance(race_baselines, dict) and race_baselines:
                    await self._reconcile_race_baselines_and_release(race_baselines)
                elif self.handle.get('state') == 'allocation_unknown':
                    try:
                        rows = await self._list_assignments(account_id=bound_aid)
                    except Exception:
                        rows = []
                    orphan_rows = [
                        a for a in rows
                        if a.get('endpoint') and a.get('endpoint') not in protected and a.get('endpoint') not in baseline
                    ]
                    if not orphan_rows:
                        if self.cu_ledger is not None:
                            self.cu_ledger.end_session(self.scope, reason=trigger)
                        prev_logs = list(self.handle.get('logs') or [])[-180:]
                        self.handle = {
                            'state': 'off',
                            'stopped_at': time.time(),
                            'stop_reason': reason_text,
                            'stop_trigger': trigger,
                            'logs': prev_logs,
                        }
                        await self._event('off', self._orphan_cleared_msg)
                        return self._public()
                    raise AdapterError(self._allocation_unknown_stop_error)
                if self.cu_ledger is not None:
                    self.cu_ledger.end_session(self.scope, reason=trigger)
                if self.handle.get('state') != 'off':
                    prev_logs = list(self.handle.get('logs') or [])[-180:]
                    self.handle = {
                        'state': 'off',
                        'stopped_at': time.time(),
                        'stop_reason': reason_text,
                        'stop_trigger': trigger,
                        'logs': prev_logs,
                    }
                    await self._event('off', f'已停止{self._stop_target_label}（{reason_text}）')
                else:
                    await self._event('off')
                return self._public()
            log.info('Stopping %s %s (trigger=%s, reason=%s)', self.scope, endpoint, trigger, reason_text)
            await self._event('stopping', f'正在关闭{self._colab_runtime_label}（{reason_text}）')
            rows = await self._list_assignments(account_id=bound_aid)
            if endpoint not in protected and any(a.get('endpoint') == endpoint for a in rows):
                await self._unassign_endpoint(endpoint, strict=True, account_id=bound_aid)
            if isinstance(race_baselines, dict) and race_baselines:
                await self._reconcile_race_baselines_and_release(race_baselines, exclude_endpoint=endpoint)
            if self.cu_ledger is not None:
                self.cu_ledger.end_session(self.scope, reason=trigger)
            prev_logs = list(self.handle.get('logs') or [])[-180:]
            self.handle = {
                'state': 'off',
                'stopped_at': time.time(),
                'stop_reason': reason_text,
                'stop_trigger': trigger,
                'logs': prev_logs,
            }
            self._health_failures = 0
            await self._on_teardown()
            await self._event('off', f'{self._colab_runtime_label}已确认释放（{reason_text}）')
            try:
                await asyncio.wait_for(self.quota(force=True), timeout=8)
            except Exception:
                pass
            return await self.status()

    async def _refresh_quota_if_stale(self, aid: str):
        same_quota_account = self._quota is not None and (self._quota.get('account_id') in (None, aid))
        if self.oauth.path_for(aid).is_file() and (not same_quota_account or time.monotonic() - self._quota_checked > 60) and not self._quota_lock.locked():
            try:
                await asyncio.wait_for(self.quota(), timeout=8)
            except Exception:
                pass

    def _populate_cu_status(self, result: dict, aid: str, *, compute_fallback_delta: bool = False) -> dict:
        h = self.handle
        end_ts = float(h['disconnected_at']) if h.get('state') == 'disconnected' and h.get('disconnected_at') else time.time()
        uptime = max(0, end_ts - float(h.get('started_at') or end_ts)) if h.get('endpoint') else 0
        result['uptime'] = uptime
        result['last_activity'] = self.last_activity
        quota = dict(self._quota) if (self._quota and self._quota.get('account_id') in (None, aid)) else None
        result['quota'] = quota
        start_bal = h.get('session_start_balance')
        result['session_start_balance'] = start_bal

        if compute_fallback_delta:
            cur_bal = quota.get('balance') if quota else None
            rate = quota.get('consumption_rate') if quota else None
            def _num(v):
                return float(v) if isinstance(v, (int, float)) and not isinstance(v, bool) and math.isfinite(v) else None
            sb, cb, rt = _num(start_bal), _num(cur_bal), _num(rate)
            actual = max(0.0, round(sb - cb, 3)) if sb is not None and cb is not None and h.get('endpoint') else None
            estimated = round((uptime / 3600.0) * rt, 3) if h.get('endpoint') and uptime > 0 and rt is not None and rt > 0 else None
            result['session_cu_actual'] = actual
            result['session_cu_estimated'] = estimated
            result['session_cu_used'] = actual if actual is not None and actual > 0 else estimated
        else:
            result['session_cu_actual'] = None
            result['session_cu_estimated'] = None
            result['session_cu_used'] = None

        if self.cu_ledger is not None:
            scope_cu = self.cu_ledger.scope_metrics(self.scope)
            ledger_summary = self.cu_ledger.summary(account_id=aid)
            result['cu_scope'] = self.scope
            result['cu_breakdown'] = ledger_summary['scopes']
            result['total_cu_used'] = scope_cu.get('total_cu_used')
            result['rate_hourly'] = scope_cu.get('rate_hourly')
            result['shared_account'] = scope_cu.get('shared_account')
            if scope_cu.get('active') and h.get('endpoint'):
                result['session_cu_actual'] = scope_cu.get('session_cu_actual')
                result['session_cu_estimated'] = scope_cu.get('session_cu_estimated')
                result['session_cu_used'] = scope_cu.get('session_cu_used')
        return result

    def _base_public_dict(self, *, extra_handle_keys=(), extra_fields: dict | None = None) -> dict:
        h = self.handle
        out = {
            **{k: h.get(k) for k in (*_BASE_PUBLIC_HANDLE_FIELDS, *extra_handle_keys)},
            'colab_account': h.get('colab_account') or self._effective_account_id(),
            'active_colab_account': self.oauth.active_account_id,
            'last_activity': h.get('last_activity') if h.get('last_activity') is not None else self.last_activity,
            'runtime_id': h.get('endpoint'),
            'instance_id': h.get('endpoint'),
            'logs': h.get('logs', []),
        }
        if extra_fields:
            out.update(extra_fields)
        return out

    def _init_reserved_handle(
        self,
        *,
        policy: dict,
        mode: str,
        aid: str,
        high_ram: bool,
        init_message: str,
        extra_fields: dict | None = None,
    ) -> dict:
        now = time.time()
        is_race = policy.get('gpu_strategy') == 'race'
        race_targets = list(policy.get('race_targets') or []) if is_race else None
        race_status = (
            [
                {
                    'account_id': t['account_id'],
                    'gpus': list(t['gpus']),
                    'high_ram': bool(t.get('high_ram', False)),
                    'current_target_gpu': t['gpus'][0],
                    'state': 'allocating',
                    'attempt': 0,
                    'retry_max': policy['retry_max'],
                    'next_retry_at': None,
                    'message': f"[{t['account_id']}] 等待并发探测 {'/'.join(t['gpus'])}",
                }
                for t in (race_targets or [])
            ]
            if is_race
            else None
        )
        self.handle = {
            'state': 'allocating',
            'gpu': policy['gpu'],
            'mode': mode,
            'colab_account': aid,
            'high_ram': bool(high_ram),
            'gpu_strategy': policy['gpu_strategy'],
            'candidate_gpus': policy['candidate_gpus'],
            'race_targets': race_targets,
            'race_status': race_status,
            'winning_account': None,
            'winning_gpu': None,
            **({'race_baselines': {}} if is_race else {}),
            'min_vram_gb': policy['min_vram_gb'],
            'retry_attempt': 0,
            'retry_max': policy['retry_max'],
            'retry_interval': policy['retry_interval'],
            'next_retry_at': None,
            'current_target_gpu': policy['gpu'],
            **(extra_fields or {}),
            'started_at': now,
            'ready_at': None,
            'stopped_at': None,
            'stop_reason': None,
            'stop_trigger': None,
            'last_activity': now,
            'error': None,
            'message': init_message,
            'logs': [{'time': now, 'state': 'allocating', 'message': init_message}],
        }
        self.last_activity = now
        self._save()
        return self._public()

    async def _resolve_start_candidates(
        self,
        *,
        aid: str,
        fallback_gpu: str,
        fallback_strategy: str,
        use_high_ram: bool,
        single_ineligible_msg: str,
        validate_candidates=None,
    ) -> tuple[dict, list[str], float | None]:
        policy = {
            'gpu': str(self.handle.get('gpu') or fallback_gpu).upper(),
            'gpu_strategy': self.handle.get('gpu_strategy') or fallback_strategy or 'single',
            'candidate_gpus': list(self.handle.get('candidate_gpus') or [str(fallback_gpu).upper()]),
            'min_vram_gb': float(self.handle.get('min_vram_gb') or 0.0),
            'retry_max': int(self.handle.get('retry_max') or 0),
            'retry_interval': float(self.handle.get('retry_interval') if self.handle.get('retry_interval') is not None else 30.0),
        }
        available = await self.gpus(account_id=aid)
        eligible_ids = [str(r['id']).upper() for r in (available.get('gpus') or []) if r.get('eligible', True)]
        primary_gpu = policy['gpu']
        if primary_gpu == 'CPU':
            candidates = ['CPU']
        elif policy['gpu_strategy'] == 'single':
            if validate_candidates is not None:
                validate_candidates([primary_gpu], 'single')
            if primary_gpu not in eligible_ids:
                raise TunnelRequestError(single_ineligible_msg, kind='http')
            candidates = [primary_gpu]
        else:
            min_vram = policy['min_vram_gb']
            pool = (
                validate_candidates(policy['candidate_gpus'], 'fallback')
                if validate_candidates is not None
                else policy['candidate_gpus']
            )
            candidates = [
                g for g in pool
                if g in eligible_ids and (min_vram <= 0 or effective_gpu_vram_gb(g, high_ram=bool(use_high_ram)) >= min_vram)
            ]
            if not candidates:
                raise TunnelRequestError(f'当前账号没有满足显存要求（≥ {min_vram:g} GB）的可用 GPU', kind='http')
        start_balance = available.get('balance')
        self._save(candidate_gpus=candidates, colab_account=aid, session_start_balance=start_balance)
        return policy, candidates, start_balance

    async def _record_start_failure(self, exc: BaseException, default_error_msg: str):
        state = 'allocation_unknown' if (self._post_inflight and not self.handle.get('endpoint')) else 'error'
        if self.cu_ledger is not None and not self.handle.get('endpoint') and not self._post_inflight:
            try:
                self.cu_ledger.end_session(
                    self.scope,
                    reason='cancelled' if isinstance(exc, asyncio.CancelledError) else 'failed',
                )
            except Exception as ledger_exc:
                log.warning('Failed to end %s CU session on start failure: %s', self.scope, ledger_exc)
        self._save(
            next_retry_at=None,
            error=(
                '启动被取消'
                if isinstance(exc, asyncio.CancelledError)
                else str(exc)
                if isinstance(exc, AdapterError)
                else default_error_msg
            ),
        )
        await self._event(state, self.handle['error'])

    def _build_health_probe(self) -> tuple[str, str]:
        raise NotImplementedError

    def _build_health_patch(self, health: dict) -> dict:
        raise NotImplementedError

    async def _poll_runtime_status(
        self,
        *,
        compute_fallback_delta: bool = False,
        backfill_ready_at: bool = False,
    ) -> dict:
        # No kernel queueing behind model downloads or bootstrap; use bounded TTL.
        if self.handle.get('endpoint') and time.monotonic() - self._status_checked > 15 and not self._status_lock.locked():
            async with self._status_lock:
                self._status_checked = time.monotonic()
                try:
                    matched = next((a for a in await self._assignments() if a.get('endpoint') == self.handle['endpoint']), None)
                    if not matched:
                        if self._mark_disconnected(self._reclaimed_error_msg):
                            await self._event('disconnected', self._reclaimed_error_msg)
                    else:
                        self._proxy(matched)
                        if (
                            self.handle.get('state') in self._health_probe_states
                            and not self.kernel_lock.locked()
                            and time.monotonic() - self._health_checked > 30
                        ):
                            self._health_checked = time.monotonic()
                            try:
                                code, marker = self._build_health_probe()
                                result = await self.execute(code, timeout=20, activity=False)
                                line = next((x[len(marker):] for x in result['stdout'].splitlines() if x.startswith(marker)), None)
                                health = json.loads(line) if line and not result.get('executionError') else {}
                                if health.get('ok'):
                                    self._health_failures = 0
                                patch = self._build_health_patch(health)
                                if health.get('ok') and (self.handle.get('state') != 'ready' or not self.handle.get('ready_at')):
                                    recovered_at = float(self.handle.get('ready_at') or self.touch_activity(persist=False))
                                    patch['ready_at'] = recovered_at
                                    patch['last_activity'] = max(float(self.handle.get('last_activity') or 0.0), recovered_at)
                                    self.last_activity = patch['last_activity']
                                patch.update(parse_nvidia_smi_memory(health.get('memory')))
                                self._save(**patch)
                            except AdapterError as exc:
                                self._health_failures += 1
                                log.warning('%s Jupyter health check failed (%d): %s', self._health_log_prefix, self._health_failures, exc)
                                if self.handle.get('state') == 'ready' and self._health_failures < 2:
                                    self._health_checked = time.monotonic() - 20
                                else:
                                    if self._mark_disconnected(self._jupyter_unreachable_msg):
                                        await self._event('disconnected', self._jupyter_unreachable_msg)
                except AdapterError as exc:
                    if self._mark_disconnected(str(exc)):
                        await self._event('disconnected', str(exc))

        aid = self._effective_account_id()
        await self._refresh_quota_if_stale(aid)
        if backfill_ready_at and self.handle.get('state') == 'ready' and not self.handle.get('ready_at'):
            backfill = max(float(self.last_activity or 0.0), time.time())
            self.last_activity = backfill
            self._save(ready_at=backfill, last_activity=backfill)
        result = self._public()
        return self._populate_cu_status(result, aid, compute_fallback_delta=compute_fallback_delta)

    def _get_current_kernel_id(self) -> str | None:
        return self.handle.get('kernel_id')

    def _is_kernel_cached(self, kernel: str | None, now_m: float) -> bool:
        return bool(kernel and self._kernel_verified_id == kernel and (now_m - self._kernel_verified_at) < 60.0)

    def _set_verified_kernel(self, kid: str, *, save: bool = False):
        self._kernel_verified_id = kid
        self._kernel_verified_at = time.monotonic()
        if save:
            self._save(kernel_id=kid)

    def _clear_verified_kernel(self):
        self._kernel_verified_id = None
        self._kernel_verified_at = 0.0

    def _excluded_kernel_ids(self) -> set[str]:
        return set()

    def _ws_connect(self, ws_url: str, headers: dict):
        return connect(ws_url, additional_headers=headers, open_timeout=30, max_size=None)

    async def execute(self, code: str, timeout=120, *, activity=True, interrupt_on_timeout=True, on_line=None):
        async with self.kernel_lock:
            if activity:
                self.touch_activity(persist=False)
            url, token = await self._connection()
            params = {'colab-runtime-proxy-token': token, 'authuser': '0'}
            headers = {'X-Colab-Client-Agent': 'colab-cli', 'X-Colab-Runtime-Proxy-Token': token}
            kernel = self._get_current_kernel_id()
            sent = False
            try:
                async def _discover_kernel(current_kernel):
                    async with httpx.AsyncClient(timeout=30) as client:
                        if current_kernel:
                            r = await client.get(url + '/api/kernels/' + quote(current_kernel, safe=''), params=params, headers=headers)
                            if r.status_code == 404:
                                current_kernel = None
                            elif r.status_code != 200:
                                raise AdapterError(f'内核查询失败（HTTP {r.status_code}）')
                        if not current_kernel:
                            r = await client.get(url + '/api/kernels', params=params, headers=headers)
                            if r.status_code != 200:
                                raise AdapterError(f'内核列表失败（HTTP {r.status_code}）')
                            excluded = self._excluded_kernel_ids()
                            kernels = [k for k in r.json() if k.get('id') not in excluded] if excluded else r.json()
                            if kernels:
                                current_kernel = kernels[0]['id']
                            else:
                                r = await client.post(url + '/api/kernels', json={'name': 'python3'}, params=params, headers=headers)
                                if r.status_code not in (200, 201):
                                    raise AdapterError(f'创建内核失败（HTTP {r.status_code}）')
                                current_kernel = r.json()['id']
                            self._set_verified_kernel(current_kernel, save=True)
                    return current_kernel

                now_m = time.monotonic()
                used_cached_kernel = self._is_kernel_cached(kernel, now_m)
                if not used_cached_kernel:
                    kernel = await _discover_kernel(kernel)

                session, msgid = uuid.uuid4().hex, uuid.uuid4().hex
                message = {
                    'header': {
                        'msg_id': msgid, 'session': session, 'username': self._jupyter_username,
                        'date': datetime.now(timezone.utc).isoformat(), 'msg_type': 'execute_request', 'version': '5.3',
                    },
                    'parent_header': {}, 'metadata': {}, 'channel': 'shell',
                    'content': {
                        'code': code, 'silent': False, 'store_history': False, 'user_expressions': {},
                        'allow_stdin': False, 'stop_on_error': True,
                    },
                }

                def _ws_url(kid):
                    return url.replace('https://', 'wss://', 1).replace('http://', 'ws://', 1) + '/api/kernels/' + quote(kid, safe='') + '/channels?' + urlencode({**params, 'session_id': session})

                stdout, stderr, error, reply, idle = [], [], None, False, False
                line_buf = ''

                async def _run_ws(kid):
                    nonlocal error, reply, idle, sent, line_buf
                    async with self._ws_connect(_ws_url(kid), headers) as ws:
                        self._set_verified_kernel(kid, save=False)
                        sent = True
                        await ws.send(self.pack(message))
                        async for raw in ws:
                            m = self.unpack(raw)
                            if (m.get('parent_header') or {}).get('msg_id') != msgid:
                                continue
                            kind, c = (m.get('header') or {}).get('msg_type'), m.get('content') or {}
                            if kind == 'stream':
                                text = c.get('text', '')
                                if c.get('name') == 'stderr':
                                    stderr.append(text)
                                else:
                                    stdout.append(text)
                                    if on_line is not None and text:
                                        line_buf += text
                                        while '\n' in line_buf:
                                            ln, line_buf = line_buf.split('\n', 1)
                                            res_cb = on_line(ln.rstrip('\r'))
                                            if inspect.isawaitable(res_cb):
                                                await res_cb
                            elif kind in ('execute_result', 'display_data'):
                                stdout.append(str(c.get('data', {}).get('text/plain', '')) + '\n')
                            elif kind == 'error':
                                error = {'name': c.get('ename'), 'value': c.get('evalue')}
                            elif kind == 'execute_reply':
                                reply = True
                                if c.get('status') == 'error':
                                    error = {'name': c.get('ename'), 'value': c.get('evalue')}
                                elif c.get('status') not in {'ok'}:
                                    error = {'name': 'ExecutionAborted', 'value': c.get('status')}
                            elif kind == 'status' and c.get('execution_state') == 'idle':
                                idle = True
                            if reply and idle:
                                break

                async with asyncio.timeout(timeout):
                    try:
                        await _run_ws(kernel)
                    except Exception:
                        self._clear_verified_kernel()
                        if sent or not used_cached_kernel:
                            raise
                        # Pre-send connect failure on a cached kernel: re-probe once without replaying code.
                        kernel = await _discover_kernel(None)
                        await _run_ws(kernel)
                if not (reply and idle):
                    self._clear_verified_kernel()
                    raise AdapterError('Jupyter连接提前关闭，执行结果未知')
                return {'stdout': ''.join(stdout), 'stderr': ''.join(stderr), 'executionError': error}
            except (TimeoutError, asyncio.CancelledError) as exc:
                self._clear_verified_kernel()
                # Background-job control cells must never interrupt unrelated kernel work.
                if interrupt_on_timeout and kernel:
                    try:
                        async with httpx.AsyncClient(timeout=10) as client:
                            await client.post(url + '/api/kernels/' + quote(kernel or '', safe='') + '/interrupt', params=params, headers=headers)
                    except httpx.HTTPError:
                        pass
                if isinstance(exc, asyncio.CancelledError):
                    raise
                message = 'Jupyter执行超时，已请求中断；不会自动重放代码' if interrupt_on_timeout else 'Jupyter控制通道超时，远端结果未知；未中断内核，不会自动重放代码'
                raise AdapterError(message) from None
            except AdapterError:
                self._clear_verified_kernel()
                raise
            except Exception as exc:
                self._clear_verified_kernel()
                raise AdapterError(f'Jupyter通道失败（{type(exc).__name__}），执行结果可能未知') from None


class Runtime(ColabRuntimeBase):
    def __init__(
        self,
        settings,
        emit=lambda *args: None,
        *,
        cu_ledger=None,
        protected_endpoints=None,
        scope='image',
        active_runtimes_provider=None,
    ):
        self._init_colab_base(
            settings,
            emit,
            cu_ledger=cu_ledger,
            protected_endpoints=protected_endpoints,
            scope=scope,
            active_runtimes_provider=active_runtimes_provider,
            handle_path=Path(os.environ.get('DRAWING_DATA', str(ROOT / 'data'))) / 'runtime.json',
            corrupted_msg='runtime.json损坏；请保留原文件并人工核对Colab实例，禁止自动新申请',
        )

    def _public(self):
        return self._base_public_dict(extra_fields={'worker_ports': self.handle.get('worker_ports') or [8188]})

    def reserve_start(
        self,
        gpu='G4',
        mode='temporary',
        account_id: str | None = None,
        *,
        gpu_strategy='single',
        fallback_gpus=None,
        race_targets=None,
        min_vram_gb=0,
        auto_retry=None,
        max_retries=None,
        retry_interval=None,
        high_ram: bool | None = None,
    ):
        # Persist acceptance before scheduling any network-bound work. No await:
        # concurrent HTTP submissions cannot both reserve the same runtime.
        if self.lifecycle_lock.locked() or self.handle.get('endpoint') or self.handle.get('state') in _ACTIVE_RUNTIME_STATES:
            raise AdapterError('机器正在运行、启动或待协调，禁止重复申请')
        effective_high_ram = bool(self.settings().get('high_ram')) if high_ram is None else bool(high_ram)
        policy = normalize_start_policy(
            gpu,
            gpu_strategy=gpu_strategy,
            fallback_gpus=fallback_gpus,
            race_targets=race_targets,
            min_vram_gb=min_vram_gb,
            auto_retry=auto_retry,
            max_retries=max_retries,
            retry_interval=retry_interval,
            min_retry_interval=self._min_retry_interval,
            default_high_ram=effective_high_ram,
        )
        if policy['gpu_strategy'] == 'race':
            self._validate_race_accounts_configured(policy['race_targets'])
            aid = policy['race_targets'][0]['account_id']
            effective_high_ram = bool(policy['race_targets'][0].get('high_ram', False))
            init_msg = (
                f"正在并发启动 {len(policy['race_targets'])} 账号抢卡竞速（"
                + ' / '.join(f"{t['account_id']}→{'/'.join(t['gpus'])}" for t in policy['race_targets'])
                + '）'
            )
        else:
            aid = normalize_colab_account_id(account_id) if account_id is not None else self.oauth.active_account_id
            if policy['gpu_strategy'] == 'single' and policy['gpu'] in HIGH_RAM_FIXED_GPUS:
                effective_high_ram = False
            init_msg = '正在核对GPU可用性'
        return self._init_reserved_handle(
            policy=policy,
            mode=mode,
            aid=aid,
            high_ram=effective_high_ram,
            init_message=init_msg,
        )

    async def start(
        self,
        gpu='G4',
        mode='temporary',
        *,
        reserved=False,
        account_id: str | None = None,
        gpu_strategy='single',
        fallback_gpus=None,
        race_targets=None,
        min_vram_gb=0,
        auto_retry=None,
        max_retries=None,
        retry_interval=None,
        high_ram: bool | None = None,
    ):
        if not reserved:
            self.reserve_start(
                gpu,
                mode,
                account_id=account_id,
                gpu_strategy=gpu_strategy,
                fallback_gpus=fallback_gpus,
                race_targets=race_targets,
                min_vram_gb=min_vram_gb,
                auto_retry=auto_retry,
                max_retries=max_retries,
                retry_interval=retry_interval,
                high_ram=high_ram,
            )
        async with self.lifecycle_lock:
            self._starting_task = asyncio.current_task()
            self._kernel_verified_id = None
            self._kernel_verified_at = 0.0
            self._post_inflight = False
            try:
                effective_strategy = self.handle.get('gpu_strategy') or gpu_strategy or 'single'
                if effective_strategy == 'race':
                    targets = list(self.handle.get('race_targets') or [])
                    if not targets:
                        default_hr = bool(self.settings().get('high_ram')) if high_ram is None else bool(high_ram)
                        targets = normalize_race_targets(race_targets, default_high_ram=default_hr)
                    assigned, aid, target_gpu, _, start_balance = await self._allocate_colab_race(
                        race_targets=targets,
                        min_vram_gb=float(self.handle.get('min_vram_gb') or 0.0),
                        retry_max=int(self.handle.get('retry_max') or 0),
                        retry_interval=float(
                            self.handle.get('retry_interval')
                            if self.handle.get('retry_interval') is not None
                            else 25.0
                        ),
                        instance_noun='实例',
                    )
                else:
                    aid = self._effective_account_id(account_id)
                    use_high_ram = self.handle.get('high_ram')
                    if use_high_ram is None:
                        use_high_ram = bool(self.settings().get('high_ram'))
                    policy, candidates, start_balance = await self._resolve_start_candidates(
                        aid=aid,
                        fallback_gpu=gpu,
                        fallback_strategy=effective_strategy,
                        use_high_ram=bool(use_high_ram),
                        single_ineligible_msg='所选GPU不在当前账号真实可用列表中',
                    )

                    assigned, target_gpu = await self._allocate_colab_instance(
                        aid=aid,
                        candidates=candidates,
                        retry_max=policy['retry_max'],
                        retry_interval=policy['retry_interval'],
                        use_high_ram=bool(use_high_ram),
                        start_balance=start_balance,
                        instance_noun='实例',
                    )
                if self.cu_ledger is not None:
                    self.cu_ledger.bind_endpoint(
                        self.scope,
                        assigned['endpoint'],
                        gpu=target_gpu,
                        account_id=aid,
                        start_balance=start_balance,
                    )
                await self._event('bootstrapping', '运行时已分配，安装完整ComfyUI')
                code = (ROOT / 'colab' / 'bootstrap.py').read_text(encoding='utf-8')
                config = {'cpu': target_gpu == 'CPU', 'comfy_ref': self.settings().get('comfy_ref', 'master'),
                          'custom_nodes': self.settings().get('custom_nodes', []),
                          'comfy_workers': int(self.settings().get('comfy_workers', 1))}
                result = await self.execute(code + '\nbootstrap(' + repr(config) + ')', timeout=1800)
                if result.get('executionError'):
                    raise AdapterError('ComfyUI初始化失败，请检查启动日志')
                # Check actual hardware and HTTP readiness; never infer readiness from allocation.
                probe = await self.execute("import json,requests,subprocess\nprint('DRAWING_READY:'+json.dumps({'comfy': requests.get('http://127.0.0.1:8188/system_stats',timeout=15).status_code == 200, 'gpu': subprocess.getoutput('nvidia-smi --query-gpu=name --format=csv,noheader')}))", timeout=30)
                line = next((v for v in probe['stdout'].splitlines() if v.startswith('DRAWING_READY:')), None)
                if probe.get('executionError') or not line or not json.loads(line[14:]).get('comfy'):
                    raise AdapterError('ComfyUI真实就绪探测失败')
                self._save(actual_gpu=json.loads(line[14:]).get('gpu'), error=None, disconnected_at=None)
                try:
                    await asyncio.wait_for(self.quota(force=True), timeout=8)
                except Exception:
                    pass
                self._health_failures = 0
                ready_ts = time.time()
                self.last_activity = ready_ts
                self._save(
                    ready_at=ready_ts,
                    last_activity=ready_ts,
                    next_retry_at=None,
                    stopped_at=None,
                    stop_reason=None,
                    stop_trigger=None,
                )
                await self._event('ready', 'ComfyUI已就绪')
                return self._public()
            except BaseException as exc:
                # Retain the owned endpoint so stop() can release after bootstrap failure.
                await self._record_start_failure(exc, '启动失败，请检查连接与初始化日志')
                raise
            finally:
                self._starting_task = None

    def _build_health_probe(self) -> tuple[str, str]:
        code = (
            "import requests,json,subprocess\n"
            "_ports=[]\n"
            "for _p in (8188,8189):\n"
            " try:\n"
            "  if requests.get(f'http://127.0.0.1:{_p}/system_stats',timeout=4).status_code==200: _ports.append(_p)\n"
            " except Exception: pass\n"
            "print('DRAWING_HEALTH:'+json.dumps({'ok':8188 in _ports,'ports':_ports,'memory':subprocess.getoutput('nvidia-smi --query-gpu=memory.used,memory.total --format=csv,noheader,nounits')}))"
        )
        return code, 'DRAWING_HEALTH:'

    def _build_health_patch(self, health: dict) -> dict:
        ok = bool(health.get('ok'))
        return {
            'state': 'ready' if ok else 'error',
            'worker_ports': health.get('ports') or ([8188] if ok else []),
            'error': None if ok else 'ComfyUI不可用，可重启进程',
            'message': 'ComfyUI已就绪' if ok else 'ComfyUI不可用，可重启进程',
            'disconnected_at': None,
        }

    async def status(self):
        result = await self._poll_runtime_status(compute_fallback_delta=True, backfill_ready_at=True)
        result['comfy_url'] = '/comfy/' if result['state'] == 'ready' else None
        return result

    async def restart_comfy(self):
        async with self.lifecycle_lock:
            await self._event('bootstrapping', '重启ComfyUI进程，保留GPU及模型')
            code = (ROOT / 'colab' / 'bootstrap.py').read_text(encoding='utf-8')
            try:
                workers = max(1, min(2, int(self.settings().get('comfy_workers', 1))))
            except (TypeError, ValueError):
                workers = 1
            result = await self.execute(code + f'\nrestart_comfy(workers={workers})', timeout=180)
            if result.get('executionError'):
                await self._event('error', 'ComfyUI重启失败')
                raise AdapterError('ComfyUI重启失败')
            ready_ts = time.time()
            self.last_activity = ready_ts
            self._save(ready_at=ready_ts, last_activity=ready_ts, stopped_at=None, stop_reason=None, stop_trigger=None)
            await self._event('ready', 'ComfyUI重启完成并已就绪')
            return await self.status()
