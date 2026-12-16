#!/usr/bin/env bash
# 每日数据库快照 + 上传资料周备份（供 cron 调用，宿主路径按 /opt/zb2027 约定）
# 用法： bash /opt/zb2027/deploy/backup.sh
# 依赖：sqlite3 命令行（apt install sqlite3）
set -euo pipefail

BASE="${ZB_BASE:-/opt/zb2027}"
DATA="$BASE/data"
BK="$BASE/backups"
TS="$(date +%Y%m%d-%H%M%S)"
mkdir -p "$BK"

# 1) 数据库一致性快照（sqlite3 .backup 会正确处理 WAL，比直接 cp 安全）
if [ -f "$DATA/app.db" ]; then
  TMP="$BK/db-$TS.db"
  sqlite3 "$DATA/app.db" ".backup '$TMP'"
  gzip -f "$TMP"
  chmod 600 "$TMP.gz"
  echo "[$(date '+%F %T')] db snapshot -> $(basename "$TMP.gz") ($(du -h "$TMP.gz" | cut -f1))"
else
  echo "[$(date '+%F %T')] WARN: $DATA/app.db 不存在，跳过"
fi

# 2) 上传资料（data/uploads）周备份：仅周日的日期运行 + 目录非空时打包
if [ "$(date +%u)" = "7" ] && [ -d "$DATA/uploads" ] && [ -n "$(ls -A "$DATA/uploads" 2>/dev/null)" ]; then
  TAR="$BK/uploads-$TS.tar.gz"
  tar -czf "$TAR" -C "$DATA" uploads
  chmod 600 "$TAR"
  echo "[$(date '+%F %T')] uploads backup -> $(basename "$TAR")"
fi

# 3) 清理：db 快照保留 30 天，uploads 归档保留 8 周
find "$BK" -maxdepth 1 -name 'db-*.db.gz' -mtime +30 -delete
find "$BK" -maxdepth 1 -name 'uploads-*.tar.gz' -mtime +56 -delete
