#!/bin/bash
set -euo pipefail
STUDIO_DIR="${STUDIO_DIR:-/opt/drawing-studio}"
BACKUP_ROOT="${BACKUP_ROOT:-$STUDIO_DIR/backups}"
STAMP=$(date -u +%Y%m%dT%H%M%SZ)
DIR="$BACKUP_ROOT/drawing-studio-$STAMP"
mkdir -p "$DIR/workflows"
chmod 700 "$DIR"
cp -a "$STUDIO_DIR/compose.yaml" "$DIR/compose.yaml"
for state_file in admin-password runtime.json llm_runtime.json llm_config.json cu_ledger.json model_downloads.json; do
  [ -f "$STUDIO_DIR/data/$state_file" ] && cp -a "$STUDIO_DIR/data/$state_file" "$DIR/$state_file" || true
done
for sub_dir in workflows extensions plugins; do
  if [ -d "$STUDIO_DIR/data/$sub_dir" ]; then
    mkdir -p "$DIR/$sub_dir"
    cp -a "$STUDIO_DIR/data/$sub_dir/." "$DIR/$sub_dir/"
  fi
done
if [ -d "$STUDIO_DIR/config/private" ]; then
  mkdir -p "$DIR/config/private"
  chmod 700 "$DIR/config/private"
  cp -a "$STUDIO_DIR/config/private/." "$DIR/config/private/"
fi
# Online sqlite backup (container is running; do not copy wal hot)
python3 - << PY
import sqlite3, sys
src_path = "$STUDIO_DIR/data/studio.sqlite3"
dst_path = "$DIR/studio.sqlite3"
src = sqlite3.connect(f"file:{src_path}?mode=ro", uri=True)
dst = sqlite3.connect(dst_path)
src.backup(dst)
dst.close(); src.close()
con = sqlite3.connect(dst_path)
row = con.execute("PRAGMA integrity_check").fetchone()
print("integrity_check", row[0])
if row[0] != "ok":
    sys.exit(1)
print("rows", {k: n for k,n in con.execute("SELECT kind, count(*) FROM records GROUP BY kind")})
PY
# Record current image/compose for rollback
CONTAINER_NAME="drawing-studio"
if ! docker inspect "$CONTAINER_NAME" >/dev/null 2>&1; then
  CONTAINER_NAME="$(basename "$STUDIO_DIR")-drawing-studio-1"
fi
{ echo "stamp=$STAMP"; echo "dir=$DIR"; docker inspect "$CONTAINER_NAME" --format 'image={{.Config.Image}} id={{.Image}} status={{.State.Status}}' 2>/dev/null || true; cat "$STUDIO_DIR/compose.yaml"; } > "$DIR/live-state.txt"
echo "$DIR"
