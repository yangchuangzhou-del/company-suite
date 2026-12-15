#!/usr/bin/env bash
set -euo pipefail
SCRIPT_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
cd "$SCRIPT_DIR"
source .env

BACKUP_DIR="$SCRIPT_DIR/data/backups"
mkdir -p "$BACKUP_DIR"
TS="$(date +%Y%m%d_%H%M%S)"
OUT_ZIP="$BACKUP_DIR/ServerBackup_${TS}.zip"
TMP_DIR="$(mktemp -d)"

mkdir -p "$TMP_DIR/sql"
docker exec cs-mariadb mariadb-dump -uroot -p"${DB_ROOT_PASSWORD}" --single-transaction --routines --triggers jsh_erp > "$TMP_DIR/sql/jsh_erp.sql"
docker exec cs-mariadb mariadb-dump -uroot -p"${DB_ROOT_PASSWORD}" --single-transaction --routines --triggers aliexpress_erp > "$TMP_DIR/sql/aliexpress_erp.sql"
cp -r data/storage/data "$TMP_DIR/data" || true

(cd "$TMP_DIR" && zip -qr "$OUT_ZIP" .)
rm -rf "$TMP_DIR"
sha256sum "$OUT_ZIP" > "${OUT_ZIP}.sha256"

# Keep last 30 backups
ls -1t "$BACKUP_DIR"/ServerBackup_*.zip 2>/dev/null | tail -n +31 | xargs -r rm -f
echo "[OK] Server backup created: $OUT_ZIP"
