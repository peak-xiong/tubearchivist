#!/usr/bin/env bash
set -euo pipefail

ROOT_DIR="$(cd "$(dirname "$0")" && pwd)"
ENV_FILE="${ROOT_DIR}/.env"
COMPOSE_FILE="${ROOT_DIR}/docker-compose.pm2.yml"
PM2_FILE="${ROOT_DIR}/ecosystem.config.js"
TEMPLATE_FILE="${ROOT_DIR}/deploy/nginx.host.conf.template"
RUNTIME_DIR="${ROOT_DIR}/.runtime"
NGINX_DIR="${RUNTIME_DIR}/nginx"
NGINX_CONF="${NGINX_DIR}/nginx.conf"
LOG_DIR="${RUNTIME_DIR}/logs"
BACKEND_DIR="${ROOT_DIR}/backend"
VENV_DIR="${ROOT_DIR}/.venv"
VENV_BIN="${VENV_DIR}/bin"
PYTHON_BIN="${VENV_BIN}/python"
DOCKER_CMD=(docker)

RED='\033[0;31m'; GREEN='\033[0;32m'; YELLOW='\033[1;33m'; CYAN='\033[0;36m'; NC='\033[0m'
info()    { printf "%b\n" "${CYAN}[INFO]${NC}  $*"; }
success() { printf "%b\n" "${GREEN}[OK]${NC}    $*"; }
warn()    { printf "%b\n" "${YELLOW}[WARN]${NC}  $*"; }
error()   { printf "%b\n" "${RED}[ERROR]${NC} $*" >&2; }

require_file() {
  local file_path="$1"
  [[ -f "$file_path" ]] || {
    error "缺少文件: $file_path"
    exit 1
  }
}

load_env() {
  require_file "$ENV_FILE"
  set -a
  # shellcheck disable=SC1090
  source "$ENV_FILE"
  set +a

  export ES_URL="${ES_URL:-http://127.0.0.1:9200}"
  export REDIS_CON="${REDIS_CON:-redis://127.0.0.1:6379}"
  export TA_PORT="${TA_PORT:-8001}"
  export TA_BACKEND_PORT="${TA_BACKEND_PORT:-8080}"
  export TA_MEDIA_DIR="${TA_MEDIA_DIR:-/mnt/tubearchivist-s3}"
  export TA_CACHE_DIR="${TA_CACHE_DIR:-${ROOT_DIR}/data/cache}"
  export TA_APP_DIR="${TA_APP_DIR:-${BACKEND_DIR}}"
  export TA_NGINX_PREFIX="${TA_NGINX_PREFIX:-${NGINX_DIR}}"
  export TA_NGINX_CONFIG_FILE="${TA_NGINX_CONFIG_FILE:-${NGINX_CONF}}"
}

check_deps() {
  for cmd in docker pm2 python3 curl; do
    command -v "$cmd" >/dev/null 2>&1 || {
      error "缺少依赖: $cmd"
      exit 1
    }
  done
  if ! docker compose version >/dev/null 2>&1 && ! sudo docker compose version >/dev/null 2>&1; then
    error "需要 Docker Compose V2"
    exit 1
  fi
}

configure_docker_cmd() {
  if docker info >/dev/null 2>&1; then
    DOCKER_CMD=(docker)
    return
  fi

  if sudo docker info >/dev/null 2>&1; then
    DOCKER_CMD=(sudo docker)
    return
  fi

  error "无法访问 Docker daemon"
  exit 1
}

ensure_venv() {
  if [[ ! -x "$PYTHON_BIN" ]]; then
    error "Python 虚拟环境不存在，请先运行 ./setup_host.sh"
    exit 1
  fi
}

tune_system() {
  local cur
  cur=$(sysctl -n vm.max_map_count 2>/dev/null || echo 0)
  if [[ "$cur" -lt 262144 ]]; then
    info "设置 vm.max_map_count=262144 (Elasticsearch 需要)..."
    sudo sysctl -w vm.max_map_count=262144 >/dev/null
    if ! grep -q "vm.max_map_count=262144" /etc/sysctl.conf 2>/dev/null; then
      printf 'vm.max_map_count=262144\n' | sudo tee -a /etc/sysctl.conf >/dev/null
    fi
    success "vm.max_map_count 设置完成"
  fi
}

ensure_dirs() {
  mkdir -p \
    "$LOG_DIR" \
    "$NGINX_DIR/logs" \
    "$NGINX_DIR/client_body_temp" \
    "$NGINX_DIR/proxy_temp" \
    "$NGINX_DIR/fastcgi_temp" \
    "$NGINX_DIR/uwsgi_temp" \
    "$NGINX_DIR/scgi_temp" \
    "$TA_CACHE_DIR" \
    "${TA_ES_DATA_DIR:-${ROOT_DIR}/data/es}" \
    "${TA_REDIS_DATA_DIR:-${ROOT_DIR}/data/redis}"
}

escape_sed() {
  printf '%s' "$1" | sed 's/[\\&|]/\\&/g'
}

generate_nginx_conf() {
  require_file "$TEMPLATE_FILE"
  local media_dir cache_dir static_root frontend_dist nginx_prefix

  media_dir="$(escape_sed "${TA_MEDIA_DIR%/}")"
  cache_dir="$(escape_sed "${TA_CACHE_DIR%/}")"
  static_root="$(escape_sed "${BACKEND_DIR}/staticfiles")"
  frontend_dist="$(escape_sed "${ROOT_DIR}/frontend/dist")"
  nginx_prefix="$(escape_sed "${TA_NGINX_PREFIX%/}")"

  sed \
    -e "s|__TA_PORT__|$(escape_sed "$TA_PORT")|g" \
    -e "s|__TA_BACKEND_PORT__|$(escape_sed "$TA_BACKEND_PORT")|g" \
    -e "s|__MEDIA_DIR__|${media_dir}|g" \
    -e "s|__CACHE_DIR__|${cache_dir}|g" \
    -e "s|__STATIC_ROOT__|${static_root}|g" \
    -e "s|__FRONTEND_DIST__|${frontend_dist}|g" \
    -e "s|__NGINX_PREFIX__|${nginx_prefix}|g" \
    "$TEMPLATE_FILE" > "$TA_NGINX_CONFIG_FILE"
}

dc() {
  "${DOCKER_CMD[@]}" compose -f "$COMPOSE_FILE" --env-file "$ENV_FILE" "$@"
}

container_exists() {
  "${DOCKER_CMD[@]}" container inspect "$1" >/dev/null 2>&1
}

container_running() {
  [[ "$("${DOCKER_CMD[@]}" inspect -f '{{.State.Running}}' "$1" 2>/dev/null || true)" == "true" ]]
}

ensure_dependency_containers() {
  local existing=()
  local missing=()

  for name in archivist-es archivist-redis; do
    if container_exists "$name"; then
      existing+=("$name")
    else
      missing+=("$name")
    fi
  done

  if [[ ${#existing[@]} -gt 0 ]]; then
    info "启动已存在的 Docker 依赖容器: ${existing[*]}"
    "${DOCKER_CMD[@]}" start "${existing[@]}" >/dev/null
  fi

  if [[ ${#missing[@]} -gt 0 ]]; then
    info "创建缺失的 Docker 依赖容器: ${missing[*]}"
    dc up -d "${missing[@]}"
  fi
}

init_app() {
  info "初始化 Django 数据和静态资源..."
  ensure_venv
  (
    cd "$BACKEND_DIR"
    "$PYTHON_BIN" manage.py ta_stop_on_error
    "$PYTHON_BIN" manage.py migrate
    "$PYTHON_BIN" manage.py collectstatic --noinput -c
    "$PYTHON_BIN" manage.py ta_envcheck
    "$PYTHON_BIN" manage.py ta_connection
    "$PYTHON_BIN" manage.py ta_startup
  )
}

start_pm2() {
  info "启动 PM2 进程..."
  stop_pm2
  pm2 start "$PM2_FILE" --update-env
  pm2 save >/dev/null
}

stop_pm2() {
  pm2 delete ta-nginx ta-backend ta-celery ta-beat >/dev/null 2>&1 || true
}

cmd_start() {
  check_deps
  configure_docker_cmd
  load_env
  tune_system
  ensure_dirs
  generate_nginx_conf

  info "启动 Docker 依赖服务..."
  ensure_dependency_containers

  init_app
  start_pm2

  success "TubeArchivist 已改为 PM2 启动"
  info "本地访问: http://127.0.0.1:${TA_PORT}"
  info "PM2 状态: pm2 status"
}

cmd_stop() {
  load_env
  stop_pm2
  success "PM2 应用已停止"
}

cmd_restart() {
  load_env
  ensure_dirs
  generate_nginx_conf
  init_app
  if pm2 describe ta-nginx >/dev/null 2>&1 \
    && pm2 describe ta-backend >/dev/null 2>&1 \
    && pm2 describe ta-celery >/dev/null 2>&1 \
    && pm2 describe ta-beat >/dev/null 2>&1; then
    if ! pm2 restart ta-nginx ta-backend ta-celery ta-beat --update-env; then
      warn "检测到 PM2 进程缺失或异常，改为重新拉起全部应用"
      start_pm2
      return
    fi
    pm2 save >/dev/null
  else
    start_pm2
  fi
  success "PM2 应用已重启"
}

cmd_status() {
  load_env
  configure_docker_cmd
  info "Docker 依赖服务"
  dc ps
  echo
  info "PM2 应用"
  pm2 status
}

cmd_logs() {
  local target="${2:-all}"
  case "$target" in
    deps)
      load_env
      dc logs -f --tail=100 archivist-es archivist-redis
      ;;
    ta-nginx|ta-backend|ta-celery|ta-beat)
      pm2 logs "$target"
      ;;
    all)
      pm2 logs
      ;;
    *)
      error "未知日志目标: $target"
      exit 1
      ;;
  esac
}

cmd_deps() {
  check_deps
  configure_docker_cmd
  load_env
  tune_system
  ensure_dirs
  case "${2:-status}" in
    start)
      dc up -d archivist-es archivist-redis
      success "Docker 依赖服务已启动"
      ;;
    stop)
      dc stop archivist-es archivist-redis
      success "Docker 依赖服务已停止"
      ;;
    restart)
      dc restart archivist-es archivist-redis
      success "Docker 依赖服务已重启"
      ;;
    logs)
      dc logs -f --tail=100 archivist-es archivist-redis
      ;;
    status)
      dc ps
      ;;
    pull)
      dc pull archivist-es archivist-redis
      success "Docker 依赖镜像已更新"
      ;;
    *)
      error "未知 deps 子命令: ${2}"
      exit 1
      ;;
  esac
}

case "${1:-help}" in
  start)
    cmd_start
    ;;
  stop)
    cmd_stop
    ;;
  restart)
    cmd_restart
    ;;
  status)
    cmd_status
    ;;
  logs)
    cmd_logs "$@"
    ;;
  deps)
    cmd_deps "$@"
    ;;
  help|--help|-h|*)
    cat <<'EOF'

TubeArchivist PM2 管理脚本

用法: ./manage.sh <命令>

  start             启动 Docker 依赖 + 初始化 Django + 启动 PM2
  stop              停止 PM2 应用
  restart           重新生成配置并重启 PM2 应用
  status            查看 Docker 与 PM2 状态
  logs [target]     查看日志: all | deps | ta-nginx | ta-backend | ta-celery | ta-beat
  deps <subcmd>     管理 Docker 依赖: start | stop | restart | status | logs | pull

EOF
    ;;
esac
