#!/usr/bin/env bash
set -euo pipefail

ROOT_DIR="$(cd "$(dirname "$0")" && pwd)"
BACKEND_DIR="${ROOT_DIR}/backend"
FRONTEND_DIR="${ROOT_DIR}/frontend"
ENV_FILE="${ROOT_DIR}/.env"
VENV_DIR="${ROOT_DIR}/.venv"

RED='\033[0;31m'; GREEN='\033[0;32m'; YELLOW='\033[1;33m'; CYAN='\033[0;36m'; NC='\033[0m'
info()    { printf "%b\n" "${CYAN}[INFO]${NC}  $*"; }
success() { printf "%b\n" "${GREEN}[OK]${NC}    $*"; }
warn()    { printf "%b\n" "${YELLOW}[WARN]${NC}  $*"; }
error()   { printf "%b\n" "${RED}[ERROR]${NC} $*" >&2; }

[[ -f "$ENV_FILE" ]] || {
  error "请先复制 .env.example 为 .env 并填写参数"
  exit 1
}

for cmd in python3 pip3 npm docker pm2; do
  command -v "$cmd" >/dev/null 2>&1 || {
    error "缺少依赖: $cmd"
    exit 1
  }
done

info "安装系统依赖..."
sudo apt-get update
sudo apt-get install -y \
  build-essential \
  pkg-config \
  libldap2-dev \
  libsasl2-dev \
  libssl-dev \
  ffmpeg \
  nginx

info "创建 Python 虚拟环境..."
python3 -m venv "$VENV_DIR"

info "安装 Python 依赖..."
"$VENV_DIR/bin/pip" install --upgrade pip wheel setuptools
"$VENV_DIR/bin/pip" install torch torchaudio --index-url https://download.pytorch.org/whl/cpu
"$VENV_DIR/bin/pip" install -r "$BACKEND_DIR/requirements.txt"
"$VENV_DIR/bin/pip" install -r "$BACKEND_DIR/requirements.plugins.txt"

info "安装前端依赖并构建..."
npm --prefix "$FRONTEND_DIR" install
npm --prefix "$FRONTEND_DIR" run build:deploy

info "准备运行目录..."
mkdir -p "$ROOT_DIR/.runtime/logs" "$ROOT_DIR/data/cache"

success "宿主机依赖准备完成"
info "下一步: ./manage.sh start"
