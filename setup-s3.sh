#!/usr/bin/env bash
# ============================================================
# rclone S3 配置向导
# 运行此脚本完成 rclone 与 Amazon S3 的连接配置
# ============================================================

set -euo pipefail

GREEN='\033[0;32m'; CYAN='\033[0;36m'; YELLOW='\033[1;33m'; RED='\033[0;31m'; NC='\033[0m'
info()    { echo -e "${CYAN}[INFO]${NC}  $*"; }
success() { echo -e "${GREEN}[OK]${NC}    $*"; }
warn()    { echo -e "${YELLOW}[WARN]${NC}  $*"; }
error()   { echo -e "${RED}[ERROR]${NC} $*" >&2; }

RCLONE_REMOTE="s3-tubearchivist"
BUCKET_NAME="tubearchivist"
MOUNT_POINT="/mnt/tubearchivist-s3"
CONFIG_FILE="$HOME/.config/rclone/rclone.conf"

echo ""
echo -e "${CYAN}══════════════════════════════════════════════${NC}"
echo -e "${CYAN}   TubeArchivist S3 挂载配置向导${NC}"
echo -e "${CYAN}══════════════════════════════════════════════${NC}"
echo ""

# ── 读取 AWS 凭证 ─────────────────────────
echo -e "${YELLOW}请输入你的 AWS 凭证（在 IAM → 用户 → 安全凭证 中创建）${NC}"
echo ""
read -rp "  AWS Access Key ID:     " AWS_ACCESS_KEY_ID
read -rsp "  AWS Secret Access Key: " AWS_SECRET_ACCESS_KEY
echo ""
read -rp "  S3 存储桶所在区域 (如 us-east-1, ap-northeast-1): " AWS_REGION

echo ""
info "正在写入 rclone 配置..."

mkdir -p "$(dirname "$CONFIG_FILE")"

# 如果已有同名 remote，先删除
if grep -q "^\[${RCLONE_REMOTE}\]" "$CONFIG_FILE" 2>/dev/null; then
  warn "已存在同名配置 [${RCLONE_REMOTE}]，将覆盖..."
  # 删除旧配置段
  sed -i "/^\[${RCLONE_REMOTE}\]/,/^\[/{ /^\[${RCLONE_REMOTE}\]/d; /^\[/!d }" "$CONFIG_FILE" 2>/dev/null || true
fi

# 写入配置
cat >> "$CONFIG_FILE" <<EOF

[${RCLONE_REMOTE}]
type = s3
provider = AWS
access_key_id = ${AWS_ACCESS_KEY_ID}
secret_access_key = ${AWS_SECRET_ACCESS_KEY}
region = ${AWS_REGION}
location_constraint = ${AWS_REGION}
acl = private
server_side_encryption = AES256
storage_class = STANDARD
EOF

success "rclone 配置已写入: $CONFIG_FILE"

# ── 测试连接 ──────────────────────────────
echo ""
info "测试连接到 S3 存储桶 ${BUCKET_NAME} ..."
if rclone lsd "${RCLONE_REMOTE}:${BUCKET_NAME}" --max-depth 1 2>/dev/null; then
  success "连接成功！"
else
  warn "连接测试警告（存储桶可能为空或权限受限，通常无需担心）"
fi

# ── 创建挂载点 ────────────────────────────
echo ""
info "创建挂载点: $MOUNT_POINT"
sudo mkdir -p "$MOUNT_POINT"
sudo chown "$(whoami):$(whoami)" "$MOUNT_POINT"

# ── 创建 systemd 服务 ─────────────────────
echo ""
info "创建 systemd 自动挂载服务..."

RCLONE_BIN=$(which rclone)
CURRENT_USER=$(whoami)
CURRENT_UID=$(id -u)
CURRENT_GID=$(id -g)

sudo tee /etc/systemd/system/rclone-tubearchivist-s3.service > /dev/null <<EOF
[Unit]
Description=Rclone mount TubeArchivist S3 bucket
Documentation=https://rclone.org/commands/rclone_mount/
After=network-online.target
Wants=network-online.target

[Service]
Type=notify
User=${CURRENT_USER}
Group=${CURRENT_USER}
ExecStartPre=/bin/mkdir -p ${MOUNT_POINT}
ExecStart=${RCLONE_BIN} mount \\
    ${RCLONE_REMOTE}:${BUCKET_NAME} \\
    ${MOUNT_POINT} \\
    --config ${CONFIG_FILE} \\
    --vfs-cache-mode full \\
    --vfs-cache-max-size 10G \\
    --vfs-cache-max-age 24h \\
    --vfs-read-chunk-size 128M \\
    --vfs-read-chunk-size-limit 2G \\
    --buffer-size 256M \\
    --transfers 8 \\
    --uid ${CURRENT_UID} \\
    --gid ${CURRENT_GID} \\
    --allow-other \\
    --dir-cache-time 72h \\
    --poll-interval 15s \\
    --log-level INFO \\
    --log-file /var/log/rclone-tubearchivist.log
ExecStop=/bin/fusermount3 -u ${MOUNT_POINT}
Restart=on-failure
RestartSec=10s
KillMode=process

[Install]
WantedBy=multi-user.target
EOF

# 允许 allow-other（需要 /etc/fuse.conf）
if ! grep -q "^user_allow_other" /etc/fuse.conf 2>/dev/null; then
  echo "user_allow_other" | sudo tee -a /etc/fuse.conf
  info "已启用 fuse user_allow_other"
fi

# ── 启动服务 ──────────────────────────────
echo ""
info "启用并启动挂载服务..."
sudo systemctl daemon-reload
sudo systemctl enable rclone-tubearchivist-s3.service
sudo systemctl start rclone-tubearchivist-s3.service

sleep 3

if systemctl is-active --quiet rclone-tubearchivist-s3.service; then
  success "S3 挂载服务已启动！"
  echo ""
  info "挂载状态:"
  df -h "$MOUNT_POINT" 2>/dev/null || ls -la "$MOUNT_POINT"
else
  error "服务启动失败，查看日志:"
  sudo journalctl -u rclone-tubearchivist-s3.service -n 30
  exit 1
fi

echo ""
echo -e "${GREEN}══════════════════════════════════════════════${NC}"
echo -e "${GREEN}  S3 挂载配置完成！${NC}"
echo -e "${GREEN}══════════════════════════════════════════════${NC}"
echo ""
echo -e "  挂载点:    ${CYAN}${MOUNT_POINT}${NC}"
echo -e "  S3 存储桶: ${CYAN}s3://${BUCKET_NAME}${NC}"
echo ""
echo -e "  后续操作:"
echo -e "  1. 编辑 .env 设置 TA_HOST 等配置"
echo -e "  2. 运行 ${CYAN}./manage.sh start${NC} 启动 TubeArchivist"
echo ""
echo -e "  查看挂载日志: ${YELLOW}sudo journalctl -u rclone-tubearchivist-s3.service -f${NC}"
echo ""
