#!/usr/bin/env bash
set -euo pipefail

BUNDLE=""
APP_ENV="prd"
CS_DOMAIN="prd-suite.example.com"
AE_DOMAIN="prd-ae.example.com"
DOMAIN=""

while [[ $# -gt 0 ]]; do
  case "$1" in
    --bundle) BUNDLE="$2"; shift 2 ;;
    --env) APP_ENV="$2"; shift 2 ;;
    --cs-domain) CS_DOMAIN="$2"; shift 2 ;;
    --ae-domain) AE_DOMAIN="$2"; shift 2 ;;
    --domain) DOMAIN="$2"; CS_DOMAIN="$2"; shift 2 ;;
    *) echo "Unknown arg: $1"; exit 1 ;;
  esac
done

if [[ -z "${DOMAIN}" ]]; then
  if [[ "${APP_ENV}" == "dev" ]]; then
    DOMAIN="http://${CS_DOMAIN}"
    AE_SITE="http://${AE_DOMAIN}"
  else
    DOMAIN="https://${CS_DOMAIN}"
    AE_SITE="https://${AE_DOMAIN}"
  fi
else
  AE_SITE="http://${AE_DOMAIN}"
fi

SCRIPT_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
cd "$SCRIPT_DIR"

if [[ ! -f .env ]]; then
  cat > .env <<EOF
APP_ENV=${APP_ENV}
DB_ROOT_PASSWORD=$(openssl rand -hex 16)
REDIS_PASSWORD=$(openssl rand -hex 16)
INTERNAL_SECRET=$(openssl rand -hex 24)
CLASSFINAL_PASSWORD=CompanySuite2026!Secret
CS_DEV_DOMAIN=dev-suite.local
CS_PRD_DOMAIN=${CS_DOMAIN}
AE_DEV_DOMAIN=dev-ae.local
AE_PRD_DOMAIN=${AE_DOMAIN}
SITE_ADDRESS=${DOMAIN}
AE_SITE_ADDRESS=${AE_SITE}
AE_LICENSE_MODE=off
EOF
  echo "[OK] 已生成高强度随机 .env 安全配置 (APP_ENV=${APP_ENV})"
fi

source .env
mkdir -p data/mysql data/redis data/erp data/storage/data/uploads data/storage/data/sku_images data/storage/backups

echo "[1/4] 启动 MariaDB 与 Redis..."
docker compose up -d mariadb redis

echo "[2/4] 等待 MariaDB 就绪..."
until docker exec cs-mariadb mariadb -uroot -p"${DB_ROOT_PASSWORD}" -e "SELECT 1" >/dev/null 2>&1; do
  sleep 2
done

docker exec cs-mariadb mariadb -uroot -p"${DB_ROOT_PASSWORD}" -e "
  CREATE DATABASE IF NOT EXISTS jsh_erp DEFAULT CHARACTER SET utf8mb4 COLLATE utf8mb4_general_ci;
  CREATE DATABASE IF NOT EXISTS aliexpress_erp DEFAULT CHARACTER SET utf8mb4 COLLATE utf8mb4_general_ci;
"

if [[ -n "$BUNDLE" ]]; then
  echo "[3/4] 正在从迁移包还原数据: $BUNDLE"
  TMP_DIR="$(mktemp -d)"
  unzip -q "$BUNDLE" -d "$TMP_DIR"
  if [[ -f "$TMP_DIR/sql/jsh_erp.sql" ]]; then
    docker exec -i cs-mariadb mariadb -uroot -p"${DB_ROOT_PASSWORD}" jsh_erp < "$TMP_DIR/sql/jsh_erp.sql"
  fi
  if [[ -f "$TMP_DIR/sql/aliexpress_erp.sql" ]]; then
    docker exec -i cs-mariadb mariadb -uroot -p"${DB_ROOT_PASSWORD}" aliexpress_erp < "$TMP_DIR/sql/aliexpress_erp.sql"
  fi
  if [[ -d "$TMP_DIR/data/uploads" ]]; then
    cp -rn "$TMP_DIR/data/uploads/." data/storage/data/uploads/ || true
  fi
  if [[ -d "$TMP_DIR/data/sku_images" ]]; then
    cp -rn "$TMP_DIR/data/sku_images/." data/storage/data/sku_images/ || true
  fi
  rm -rf "$TMP_DIR"
  echo "[OK] 迁移包导入完成"
else
  echo "[3/4] 未传入 --bundle，初始化空ERP表结构（若尚未建表）..."
  HAS_TABLES=$(docker exec cs-mariadb mariadb -uroot -p"${DB_ROOT_PASSWORD}" -N -B -e "SELECT COUNT(*) FROM information_schema.tables WHERE table_schema='jsh_erp';")
  if [[ "$HAS_TABLES" -eq 0 && -f "../erp-boot/docs/jsh_erp.sql" ]]; then
    docker exec -i cs-mariadb mariadb -uroot -p"${DB_ROOT_PASSWORD}" jsh_erp < "../erp-boot/docs/jsh_erp.sql"
  fi
fi

echo "[4/4] 同步业务插件并构建启动全部 Web 服务..."
AE_SRC_BACKEND="${SCRIPT_DIR}/../../aliExpress/backend"
PLUGIN_STAGE_BACKEND="${SCRIPT_DIR}/../plugins/aliexpress/backend"
rm -rf "${SCRIPT_DIR}/../plugins/aliexpress"
if [[ "${AE_PLUGIN_ENABLED:-1}" != "0" && -f "${AE_SRC_BACKEND}/ae_plugin.py" ]]; then
  mkdir -p "${PLUGIN_STAGE_BACKEND}"
  cp -f "${AE_SRC_BACKEND}"/*.py "${PLUGIN_STAGE_BACKEND}/"
  echo "[OK] 已暂存 aliExpress 业务插件到 plugins/aliexpress/backend/"
else
  echo "[INFO] 未检测到 aliExpress 插件或 AE_PLUGIN_ENABLED=0，将以纯净版景芯智ERP 构建部署"
fi
docker compose up -d --build
SERVER_IP_HINT=$(hostname -I 2>/dev/null | awk '{print $1}')
echo "=========================================================="
echo "  CompanySuite 服务器 Web 版上线完成 (环境: ${APP_ENV})"
echo "  * CompanySuite: ${DOMAIN}"
echo "  * AliExpress:   ${AE_SITE}"
if [[ "${APP_ENV}" == "prd" && -n "${SERVER_IP_HINT}" ]]; then
  echo "  * 若暂未配置公网 DNS，客户机一键写入 hosts："
  echo "    - Windows: setup_prd_hosts.bat ${SERVER_IP_HINT} ${CS_DOMAIN} ${AE_DOMAIN}"
  echo "    - macOS/Linux: sudo ./setup_prd_hosts.sh --ip ${SERVER_IP_HINT} --cs-domain ${CS_DOMAIN} --ae-domain ${AE_DOMAIN}"
fi
echo "=========================================================="
