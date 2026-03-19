#!/usr/bin/env bash
set -euo pipefail

ROOT_DIR="$(cd "$(dirname "$0")" && pwd)"
ENV_FILE="${ROOT_DIR}/.env"
COOKIE_SRC="${1:-/tmp/cookie.google.txt}"

[[ -f "$ENV_FILE" ]] || {
  echo "缺少 ${ENV_FILE}，请先创建 .env" >&2
  exit 1
}

set -a
# shellcheck disable=SC1090
source "$ENV_FILE"
set +a

CACHE_DIR="${TA_CACHE_DIR:-${ROOT_DIR}/data/cache}"
COOKIE_DST="${CACHE_DIR}/cookie.google.txt"

[[ -f "$COOKIE_SRC" ]] || {
  echo "未找到 Cookie 文件: ${COOKIE_SRC}" >&2
  exit 1
}

mkdir -p "$CACHE_DIR"
cp "$COOKIE_SRC" "$COOKIE_DST"
chmod 644 "$COOKIE_DST"

echo "Cookie 已部署到: ${COOKIE_DST}"
