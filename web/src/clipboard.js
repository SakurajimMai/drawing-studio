function unavailable(message) {
  return Object.assign(new Error(message), { code: 'clipboard_unavailable' });
}

// HTTP deployments and some WebViews only support copying the current selection.
function copySelection(text) {
  if (typeof document === 'undefined' || !document.body || !document.execCommand) return false;
  const active = document.activeElement;
  const selection = document.getSelection?.();
  const ranges = Array.from({ length: selection?.rangeCount || 0 }, (_, i) => selection.getRangeAt(i).cloneRange());
  const input = document.createElement('textarea');
  input.value = text;
  input.readOnly = true;
  input.tabIndex = -1;
  input.setAttribute('aria-hidden', 'true');
  Object.assign(input.style, {
    position: 'fixed', left: '0', top: '0', width: '2px', height: '2px',
    padding: '0', opacity: '0', fontSize: '16px', userSelect: 'text', webkitUserSelect: 'text',
  });
  try {
    (active?.closest?.('[role="dialog"]') || document.body).appendChild(input);
    input.focus({ preventScroll: true });
    input.select();
    input.setSelectionRange(0, input.value.length);
    return document.execCommand('copy') === true;
  } catch {
    return false;
  } finally {
    input.remove();
    active?.focus?.({ preventScroll: true });
    if (ranges.length && !['INPUT', 'TEXTAREA'].includes(active?.tagName)) {
      selection.removeAllRanges();
      for (const range of ranges) selection.addRange(range);
    }
  }
}

export async function copyToClipboard(text) {
  const value = String(text ?? '');
  try {
    const clipboard = globalThis.navigator?.clipboard;
    if (clipboard?.writeText) {
      await clipboard.writeText(value);
      return;
    }
  } catch {
    // Permission can be denied even when the API is present.
  }
  if (!copySelection(value)) throw unavailable('浏览器限制了复制，请手动复制');
}

export async function readFromClipboard() {
  const clipboard = globalThis.navigator?.clipboard;
  if (!clipboard?.readText) throw unavailable('浏览器限制了读取剪贴板');
  return String((await clipboard.readText()) ?? '');
}

export async function pasteInto(input, onText) {
  let message;
  try {
    const text = await readFromClipboard();
    if (text.trim()) {
      onText(text);
      return '已粘贴';
    }
    message = '剪贴板为空';
  } catch {
    message = '浏览器限制了剪贴板读取';
  }
  if (input?.isConnected !== false) {
    input?.focus();
    input?.select?.();
  }
  return message + '，请在输入框中手动粘贴';
}
