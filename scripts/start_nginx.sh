#!/usr/bin/env bash
set -euo pipefail

ROOT_DIR="$(cd "$(dirname "$0")/.." && pwd)"
PREFIX_DIR="${TA_NGINX_PREFIX:-${ROOT_DIR}/.runtime/nginx}"
CONF_FILE="${TA_NGINX_CONFIG_FILE:-${PREFIX_DIR}/nginx.conf}"

command -v nginx >/dev/null 2>&1 || {
  echo "nginx is required but not installed" >&2
  exit 1
}

mkdir -p \
  "${PREFIX_DIR}/logs" \
  "${PREFIX_DIR}/client_body_temp" \
  "${PREFIX_DIR}/proxy_temp" \
  "${PREFIX_DIR}/fastcgi_temp" \
  "${PREFIX_DIR}/uwsgi_temp" \
  "${PREFIX_DIR}/scgi_temp"

nginx -t -p "${PREFIX_DIR}" -c "${CONF_FILE}" >/dev/null

exec nginx -p "${PREFIX_DIR}" -c "${CONF_FILE}" -g 'daemon off;'
