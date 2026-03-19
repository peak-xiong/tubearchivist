#!/usr/bin/env bash
# ============================================================
# S3 跨账户迁移脚本
# 将 tubearchivist 存储桶内容迁移到另一个 AWS 账户的新存储桶
# ============================================================

set -euo pipefail

GREEN='\033[0;32m'; CYAN='\033[0;36m'; YELLOW='\033[1;33m'; RED='\033[0;31m'; NC='\033[0m'
info()    { echo -e "${CYAN}[INFO]${NC}  $*"; }
success() { echo -e "${GREEN}[OK]${NC}    $*"; }
warn()    { echo -e "${YELLOW}[WARN]${NC}  $*"; }
error()   { echo -e "${RED}[ERROR]${NC} $*" >&2; }

# ── 源配置（已有的 S3，无需改动）─────────────────
SRC_REMOTE="s3-tubearchivist"
SRC_BUCKET="tubearchivist"

# ── 目标配置（新账户）─────────────────────────────
DST_REMOTE="s3-tubearchivist-new"
CONFIG_FILE="$HOME/.config/rclone/rclone.conf"

echo ""
echo -e "${CYAN}══════════════════════════════════════════════${NC}"
echo -e "${CYAN}   TubeArchivist S3 跨账户迁移向导${NC}"
echo -e "${CYAN}══════════════════════════════════════════════${NC}"
echo ""
echo -e "  源存储桶:  ${YELLOW}s3://${SRC_BUCKET}${NC}  (当前账户, ap-southeast-1)"
echo ""

# ── 读取目标账户凭证 ───────────────────────────────
echo -e "${YELLOW}请输入目标 AWS 账户凭证（新账户 IAM → 安全凭证）${NC}"
echo ""
read -rp  "  目标 AWS Access Key ID:     " DST_ACCESS_KEY
read -rsp "  目标 AWS Secret Access Key: " DST_SECRET_KEY
echo ""
read -rp  "  目标 S3 存储桶所在区域 (如 ap-southeast-1): " DST_REGION
read -rp  "  目标 S3 存储桶名称 (如 tubearchivist):      " DST_BUCKET

echo ""
info "正在写入目标账户 rclone 配置..."

# 如果已存在同名 remote，先删除
if grep -q "^\[${DST_REMOTE}\]" "$CONFIG_FILE" 2>/dev/null; then
  warn "已存在同名配置 [${DST_REMOTE}]，将覆盖..."
  sed -i "/^\[${DST_REMOTE}\]/,/^\[/{ /^\[${DST_REMOTE}\]/d; /^\[/!d }" "$CONFIG_FILE" 2>/dev/null || true
fi

# 写入目标 remote 配置
cat >> "$CONFIG_FILE" <<EOF

[${DST_REMOTE}]
type = s3
provider = AWS
access_key_id = ${DST_ACCESS_KEY}
secret_access_key = ${DST_SECRET_KEY}
region = ${DST_REGION}
location_constraint = ${DST_REGION}
acl = private
server_side_encryption = AES256
storage_class = STANDARD
EOF

success "目标 remote 配置已写入: $CONFIG_FILE"

# ── 确认目标存储桶是否存在 ────────────────────────
echo ""
info "检测目标存储桶 s3://${DST_BUCKET} 是否存在..."
if rclone lsd "${DST_REMOTE}:" 2>/dev/null | grep -q " ${DST_BUCKET}$"; then
  success "目标存储桶已存在，直接同步。"
else
  warn "目标存储桶不存在，尝试自动创建..."
  if rclone mkdir "${DST_REMOTE}:${DST_BUCKET}" 2>/dev/null; then
    success "存储桶 ${DST_BUCKET} 创建成功！"
  else
    error "无法创建存储桶，请手动在目标账户控制台创建后重试。"
    exit 1
  fi
fi

# ── 统计源数据量 ──────────────────────────────────
echo ""
info "正在统计源存储桶数据量（约需 10-30 秒）..."
SRC_STATS=$(rclone size "${SRC_REMOTE}:${SRC_BUCKET}" --json 2>/dev/null)
SRC_COUNT=$(echo "$SRC_STATS" | python3 -c "import sys,json; d=json.load(sys.stdin); print(d['count'])")
SRC_GB=$(echo "$SRC_STATS" | python3 -c "import sys,json; d=json.load(sys.stdin); print(round(d['bytes']/1024/1024/1024,2))")

echo ""
echo -e "  源数据量: ${YELLOW}${SRC_COUNT} 个文件 / ${SRC_GB} GB${NC}"
echo ""
read -rp "确认开始迁移？[y/N] " CONFIRM
[[ "${CONFIRM,,}" != "y" ]] && { warn "已取消"; exit 0; }

# ── 开始迁移（copy = 保留源不删除）────────────────
echo ""
LOG_FILE="/var/log/rclone-s3-migrate-$(date +%Y%m%d-%H%M%S).log"
info "开始跨账户数据复制，日志: ${LOG_FILE}"
echo ""

rclone copy \
  "${SRC_REMOTE}:${SRC_BUCKET}" \
  "${DST_REMOTE}:${DST_BUCKET}" \
  --transfers 8 \
  --checkers 16 \
  --s3-chunk-size 64M \
  --s3-upload-concurrency 8 \
  --retries 5 \
  --retries-sleep 10s \
  --stats 10s \
  --log-level INFO \
  --log-file "${LOG_FILE}" \
  --progress

echo ""
success "数据复制完成！"

# ── 校验文件数量 ──────────────────────────────────
echo ""
info "校验目标存储桶文件数量..."
DST_STATS=$(rclone size "${DST_REMOTE}:${DST_BUCKET}" --json 2>/dev/null)
DST_COUNT=$(echo "$DST_STATS" | python3 -c "import sys,json; d=json.load(sys.stdin); print(d['count'])")
DST_GB=$(echo "$DST_STATS" | python3 -c "import sys,json; d=json.load(sys.stdin); print(round(d['bytes']/1024/1024/1024,2))")

echo ""
echo -e "  源:  ${SRC_COUNT} 个文件 / ${SRC_GB} GB"
echo -e "  目标: ${DST_COUNT} 个文件 / ${DST_GB} GB"

if [ "$SRC_COUNT" -eq "$DST_COUNT" ]; then
  success "文件数量一致，迁移验证通过！"
else
  warn "文件数量不一致（源 ${SRC_COUNT} vs 目标 ${DST_COUNT}），请检查日志: ${LOG_FILE}"
fi

# ── 迁移后操作提示 ────────────────────────────────
echo ""
echo -e "${GREEN}══════════════════════════════════════════════${NC}"
echo -e "${GREEN}  迁移完成！${NC}"
echo -e "${GREEN}══════════════════════════════════════════════${NC}"
echo ""
echo -e "  目标存储桶: ${CYAN}s3://${DST_BUCKET}${NC}  (${DST_REGION})"
echo -e "  迁移日志:   ${YELLOW}${LOG_FILE}${NC}"
echo ""
echo -e "  ${YELLOW}后续操作建议:${NC}"
echo -e "  1. 确认数据无误后，在目标账户重新运行 setup-s3.sh 挂载新桶"
echo -e "  2. 更新 TubeArchivist 配置指向新存储桶"
echo -e "  3. 确认业务正常后，再删除源账户的旧存储桶"
echo ""
