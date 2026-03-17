#!/usr/bin/env bash
# ============================================================
# TubeArchivist 自定义镜像构建 & 部署脚本
# 用法: ./build-custom.sh [build|deploy|build-deploy|sync-upstream]
# ============================================================
set -euo pipefail

SRC_DIR="$(cd "$(dirname "$0")" && pwd)"
DEPLOY_DIR="/www/wwwroot/tubearchivist"
IMAGE_NAME="peak-xiong/tubearchivist"
IMAGE_TAG="custom"
FULL_IMAGE="${IMAGE_NAME}:${IMAGE_TAG}"

RED='\033[0;31m'; GREEN='\033[0;32m'; YELLOW='\033[1;33m'; CYAN='\033[0;36m'; NC='\033[0m'
info()    { echo -e "${CYAN}[INFO]${NC}  $*"; }
success() { echo -e "${GREEN}[OK]${NC}    $*"; }
warn()    { echo -e "${YELLOW}[WARN]${NC}  $*"; }
error()   { echo -e "${RED}[ERROR]${NC} $*" >&2; }

cmd_build() {
  cd "$SRC_DIR"
  info "当前分支: $(git branch --show-current)"
  info "最新提交: $(git log -1 --oneline)"
  echo ""
  info "开始构建镜像: ${FULL_IMAGE} ..."
  docker build \
    --label "git.branch=$(git branch --show-current)" \
    --label "git.commit=$(git rev-parse --short HEAD)" \
    --label "build.date=$(date -u +%Y-%m-%dT%H:%M:%SZ)" \
    -t "${FULL_IMAGE}" \
    -t "${IMAGE_NAME}:$(git rev-parse --short HEAD)" \
    .
  success "镜像构建成功: ${FULL_IMAGE}"
}

cmd_deploy() {
  cd "$DEPLOY_DIR"
  info "切换到部署目录: ${DEPLOY_DIR}"
  info "重新启动服务..."
  docker compose up -d --remove-orphans tubearchivist
  success "部署完成！"
}

cmd_sync_upstream() {
  cd "$SRC_DIR"
  CURRENT_BRANCH=$(git branch --show-current)

  if [[ "$CURRENT_BRANCH" != "custom" && "$CURRENT_BRANCH" != "main" ]]; then
    warn "当前在分支: ${CURRENT_BRANCH}，建议在 custom 或 main 分支操作"
    read -rp "继续？[y/N] " ans
    [[ "${ans,,}" != "y" ]] && exit 0
  fi

  info "拉取官方上游更新..."
  git fetch upstream

  info "更新 main 分支..."
  git checkout main
  git merge upstream/main --ff-only || {
    warn "无法 fast-forward，尝试 rebase..."
    git rebase upstream/main
  }
  git push origin main
  success "main 分支已同步官方最新代码"
  echo ""

  info "将 custom 分支 rebase 到最新 main..."
  git checkout custom
  git rebase main && {
    success "rebase 成功！你的自定义代码已叠加在最新官方代码之上"
    git push origin custom --force-with-lease
  } || {
    error "rebase 遇到冲突，请手动解决："
    echo "  1. 解决冲突文件"
    echo "  2. git add <冲突文件>"
    echo "  3. git rebase --continue"
    echo "  4. git push origin custom --force-with-lease"
    exit 1
  }
}

case "${1:-help}" in
  build)
    cmd_build ;;
  deploy)
    cmd_deploy ;;
  build-deploy)
    cmd_build
    echo ""
    cmd_deploy ;;
  sync-upstream)
    cmd_sync_upstream ;;
  help|--help|-h|*)
    echo ""
    echo "TubeArchivist 自定义构建脚本"
    echo ""
    echo "用法: $0 <命令>"
    echo ""
    echo "  build           从源码构建自定义 Docker 镜像"
    echo "  deploy          重启部署目录中的服务（使用已构建镜像）"
    echo "  build-deploy    构建镜像并立即部署（常用）"
    echo "  sync-upstream   同步官方最新代码并 rebase 你的修改"
    echo ""
    echo "镜像名: ${FULL_IMAGE}"
    echo "源码目录: ${SRC_DIR}"
    echo "部署目录: ${DEPLOY_DIR}"
    echo "" ;;
esac
