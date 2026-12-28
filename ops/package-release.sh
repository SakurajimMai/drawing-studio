#!/usr/bin/env bash
set -euo pipefail

# Build reproducible cross-platform release bundles (prebuilt, windows, macos, android-termux)
# and SHA-256 checksum manifest for Drawing Studio.
# Usage:
#   bash ops/package-release.sh [OUTPUT_DIR]

ROOT_DIR="$(cd "$(dirname "$0")/.." && pwd)"
cd "$ROOT_DIR"

VERSION="${DRAWING_VERSION:-1.1.2}"
OUT_DIR="${1:-$ROOT_DIR/artifacts/release-v${VERSION}}"
PREFIX="drawing-studio-${VERSION}"

if [ ! -f "$ROOT_DIR/web/dist/index.html" ]; then
  echo "[Build] Building production web frontend (web/dist)..."
  (cd "$ROOT_DIR/web" && npm ci && npm run build)
fi

rm -rf "$OUT_DIR"
mkdir -p "$OUT_DIR"

python3 - "$ROOT_DIR" "$OUT_DIR" "$VERSION" "$PREFIX" <<'PY'
import hashlib
import shutil
import sys
import zipfile
from pathlib import Path

root = Path(sys.argv[1])
out_dir = Path(sys.argv[2])
version = sys.argv[3]
prefix = sys.argv[4]

WINDOWS_GUIDE = (
    "============================================================\r\n"
    f"Drawing Studio v{version} · Windows 快速使用说明\r\n"
    "============================================================\r\n\r\n"
    "【前置要求】\r\n"
    "- Windows 10 / 11 + Python 3.10+（推荐 3.12，安装时务必勾选 Add Python to PATH）\r\n\r\n"
    "【一键启动】\r\n"
    "1. 解压本压缩包后，直接双击根目录的 start-windows.bat（或 ops\\start-windows.bat）。\r\n"
    "2. 如访问 Google OAuth / Drive / Civitai 需要本地代理，可用 PowerShell 指定参数：\r\n"
    "   powershell -ExecutionPolicy Bypass -File ops\\start-windows.ps1 -Port 7860 -Proxy http://127.0.0.1:7890\r\n"
    "3. 首次启动会自动创建 .venv、检查并安装依赖、合并已有 NO_PROXY、前台托管 uvicorn，\r\n"
    "   并在终端输出与保存初始管理员密码到 data\\admin-password，自动打开 http://127.0.0.1:7860。\r\n"
    "4. 内置独立 CLI 工具（Windows 默认端口为 7860，调用时请加 --base-url http://127.0.0.1:7860 或设 DRAWING_URL）：\r\n"
    "   .venv\\Scripts\\python ops\\download_models.py --base-url http://127.0.0.1:7860 --help\r\n"
    "   .venv\\Scripts\\python ops\\deploy_llm.py --base-url http://127.0.0.1:7860 --help\r\n\r\n"
    "【首次授权、多页漫画 & MCP / 扩展文档】\r\n"
    "- GCP OAuth 极简一键授权指南：docs\\OAUTH_SETUP.md\r\n"
    "- 全自动多页漫画使用指南：docs\\automatic-comics.md\r\n"
    "- 模块化架构与插件/JSON 热扩展开发指南：docs\\EXTENSIBILITY.md\r\n"
    "- API 密钥与 MCP 接入（Python 3.11+ 启用 /mcp）：打开网页端「设置 → API 密钥与 MCP」\r\n"
    "- 可选视频封面/短剧拼接支持（建议安装 FFmpeg）：winget install Gyan.FFmpeg\r\n"
    "- 数据位于 data\\，凭据位于 config\\private\\，升级请保留这两个目录。\r\n"
).encode("utf-8")

MACOS_GUIDE = (
    "============================================================\n"
    f"Drawing Studio v{version} · macOS 快速使用说明\n"
    "============================================================\n\n"
    "【前置要求】\n"
    "- macOS (Apple Silicon / Intel) + Python 3.10+（推荐 Homebrew 安装：brew install python@3.12 ffmpeg）\n\n"
    "【一键启动】\n"
    "1. 解压本压缩包后，直接双击根目录的 start-macos.command（或终端执行 bash start-macos.command）。\n"
    "   如遇 macOS Gatekeeper 拦截，可在终端执行：xattr -dr com.apple.quarantine . && bash start-macos.command\n"
    "2. 首次启动会自动创建 .venv、安装依赖、生成初始密码至 data/admin-password 并自动打开 http://127.0.0.1:8790。\n\n"
    "【首次授权、多页漫画 & MCP / 扩展文档】\n"
    "- GCP OAuth 极简一键授权指南：docs/OAUTH_SETUP.md\n"
    "- 全自动多页漫画使用指南：docs/automatic-comics.md\n"
    "- 模块化架构与插件/JSON 热扩展开发指南：docs/EXTENSIBILITY.md\n"
    "- API 密钥与 MCP 接入（Python 3.11+ 启用 /mcp）：打开网页端「设置 → API 密钥与 MCP」\n"
    "- 数据位于 data/，凭据位于 config/private/，升级请保留这两个目录。\n"
).encode("utf-8")


def collect_common_files() -> list[Path]:
    rels: list[Path] = []
    for name in (
        "LICENSE",
        "README.md",
        "README_EN.md",
        "requirements.txt",
        "requirements-termux.txt",
        "run-termux.sh",
    ):
        if (root / name).is_file():
            rels.append(Path(name))

    for pkg in ("backend", "colab"):
        for p in sorted((root / pkg).rglob("*.py")):
            if "__pycache__" in p.parts or p.name.startswith("test_"):
                continue
            rels.append(p.relative_to(root))

    for p in sorted((root / "workflows").glob("*.json")):
        rels.append(p.relative_to(root))

    for p in sorted((root / "ops").iterdir()):
        if p.is_file() and not p.name.endswith(".pyc"):
            rels.append(p.relative_to(root))

    tracked_docs = None
    if (root / ".git").exists():
        import subprocess
        res = subprocess.run(
            ["git", "-C", str(root), "ls-files", "-z", "--", "docs/*.md"],
            capture_output=True,
            text=True,
            encoding="utf-8",
            check=False,
        )
        if res.returncode == 0:
            tracked_docs = [Path(entry) for entry in res.stdout.split("\0") if entry.strip()]
    for p in (tracked_docs if tracked_docs is not None else sorted((root / "docs").glob("*.md"))):
        if (root / p).is_file():
            rels.append(p if not p.is_absolute() else p.relative_to(root))

    for p in sorted((root / "web" / "dist").rglob("*")):
        if p.is_file():
            rels.append(p.relative_to(root))

    return rels


def add_bytes(zf: zipfile.ZipFile, arcname: str, data: bytes, mode: int = 0o644) -> None:
    info = zipfile.ZipInfo(arcname, date_time=(2026, 12, 26, 16, 0, 0))
    info.compress_type = zipfile.ZIP_DEFLATED
    info.create_system = 3
    info.external_attr = (0o100000 | mode) << 16
    zf.writestr(info, data)


def is_exec(rel: Path) -> bool:
    return rel.suffix in (".sh", ".command")


common = collect_common_files()

bundles = {
    f"{prefix}-prebuilt.zip": {
        "extra_repo": [
            Path(".dockerignore"),
            Path("Dockerfile"),
            Path("Dockerfile.release"),
            Path("HANDOVER.md"),
            Path("compose.yaml"),
            *sorted(p.relative_to(root) for p in (root / "docs" / "screenshots").glob("*.webp")),
        ],
        "synthetic": [],
    },
    f"{prefix}-windows.zip": {
        "extra_repo": [],
        "synthetic": [
            ("start-windows.bat", (root / "ops" / "start-windows.bat").read_bytes(), 0o644),
            ("Windows-使用说明.txt", WINDOWS_GUIDE, 0o644),
        ],
    },
    f"{prefix}-macos.zip": {
        "extra_repo": [],
        "synthetic": [
            ("start-macos.command", (root / "ops" / "start-macos.command").read_bytes(), 0o755),
            ("macOS-使用说明.txt", MACOS_GUIDE, 0o644),
        ],
    },
    f"{prefix}-android-termux.zip": {
        "extra_repo": [],
        "synthetic": [
            ("TERMUX-使用说明.txt", (root / "ops" / "README-TERMUX.md").read_bytes(), 0o644),
        ],
    },
}

manifest_lines = []
for zip_name, spec in bundles.items():
    zip_path = out_dir / zip_name
    with zipfile.ZipFile(zip_path, "w", compression=zipfile.ZIP_DEFLATED) as zf:
        for rel in sorted(set(common + spec["extra_repo"])):
            src = root / rel
            if not src.is_file():
                continue
            mode = 0o755 if is_exec(rel) else 0o644
            add_bytes(zf, f"{prefix}/{rel.as_posix()}", src.read_bytes(), mode=mode)
        for name, raw_bytes, mode in spec["synthetic"]:
            add_bytes(zf, f"{prefix}/{name}", raw_bytes, mode=mode)
    digest = hashlib.sha256(zip_path.read_bytes()).hexdigest()
    manifest_lines.append(f"{digest}  {zip_name}")
    print(f"[OK] {zip_name} ({zip_path.stat().st_size} bytes, sha256={digest[:16]}...)")

oneclick_dst = out_dir / "termux-oneclick.sh"
shutil.copyfile(root / "ops" / "termux-oneclick.sh", oneclick_dst)
oneclick_dst.chmod(0o755)
oneclick_hash = hashlib.sha256(oneclick_dst.read_bytes()).hexdigest()
manifest_lines.append(f"{oneclick_hash}  termux-oneclick.sh")

sha_path = out_dir / f"{prefix}.sha256"
sha_path.write_text("\n".join(manifest_lines) + "\n", encoding="utf-8")
print(f"[OK] {sha_path.name} written to {out_dir}")
PY
