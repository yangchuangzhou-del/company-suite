#!/usr/bin/env bash
set -euo pipefail

ACTION="apply"
SERVER_IP=""
CS_DOMAIN="${CS_PRD_DOMAIN:-prd-suite.example.com}"
AE_DOMAIN="${AE_PRD_DOMAIN:-prd-ae.example.com}"

while [[ $# -gt 0 ]]; do
  case "$1" in
    --ip) SERVER_IP="$2"; shift 2 ;;
    --cs-domain) CS_DOMAIN="$2"; shift 2 ;;
    --ae-domain) AE_DOMAIN="$2"; shift 2 ;;
    --remove) ACTION="remove"; shift ;;
    -h|--help)
      echo "用法: sudo ./setup_prd_hosts.sh --ip <云端IP> [--cs-domain prd-suite.xxx] [--ae-domain prd-ae.xxx]"
      echo "清理: sudo ./setup_prd_hosts.sh --remove"
      exit 0
      ;;
    *) echo "未知参数: $1"; exit 1 ;;
  esac
done

HOSTS_FILE="/etc/hosts"
BEGIN_MARK="# >>> CompanySuite/AliExpress PRD >>>"
END_MARK="# <<< CompanySuite/AliExpress PRD <<<"

if [[ $EUID -ne 0 ]]; then
  echo "[提示] 正在通过 sudo 请求写入 ${HOSTS_FILE} ..."
  exec sudo "$0" "$@"
fi

TMP_FILE="$(mktemp)"
awk -v b="${BEGIN_MARK}" -v e="${END_MARK}" '
  $0 == b { skip = 1; next }
  $0 == e { skip = 0; next }
  !skip { print }
' "${HOSTS_FILE}" > "${TMP_FILE}"

if [[ "${ACTION}" == "apply" ]]; then
  if [[ -z "${SERVER_IP}" ]]; then
    read -r -p "请输入云端服务器 IP: " SERVER_IP
  fi
  if [[ -z "${SERVER_IP}" ]]; then
    rm -f "${TMP_FILE}"
    echo "[错误] 必须提供服务器 IP (--ip)"
    exit 1
  fi
  {
    cat "${TMP_FILE}"
    echo "${BEGIN_MARK}"
    echo "${SERVER_IP} ${CS_DOMAIN}"
    echo "${SERVER_IP} ${AE_DOMAIN}"
    echo "${END_MARK}"
  } > "${HOSTS_FILE}"
  rm -f "${TMP_FILE}"
  echo "[OK] 已更新 ${HOSTS_FILE}: ${SERVER_IP} -> ${CS_DOMAIN}, ${AE_DOMAIN}"
else
  cat "${TMP_FILE}" > "${HOSTS_FILE}"
  rm -f "${TMP_FILE}"
  echo "[OK] 已从 ${HOSTS_FILE} 清理 PRD 域名映射"
fi

if command -v dscacheutil >/dev/null 2>&1; then
  dscacheutil -flushcache || true
  killall -HUP mDNSResponder 2>/dev/null || true
elif command -v resolvectl >/dev/null 2>&1; then
  resolvectl flush-caches || true
fi
