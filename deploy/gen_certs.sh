#!/usr/bin/env bash
# 为「IP 直连 + HTTPS」生成自建 CA 与服务器证书（SAN = 公网 IP）
# 用法： bash deploy/gen_certs.sh <公网IP>
#   - 首次运行会创建私有根证书 ca.crt（10 年）和服务器证书 server.crt（200 天）
#   - 再次运行只轮换服务器证书（根证书不变，已安装 CA 的设备无需重装）
# 产物：deploy/certs/{ca.key,ca.crt,ca.cer,server.key,server.crt,leaf.ext}
set -euo pipefail

IP="${1:?用法: bash deploy/gen_certs.sh <公网IP>}"
DIR="$(cd "$(dirname "$0")" && pwd)/certs"
mkdir -p "$DIR"
cd "$DIR"

if [ ! -f ca.key ] || [ ! -f ca.crt ]; then
  echo "[certs] 生成私有根证书 CA（10 年）..."
  openssl req -x509 -newkey rsa:2048 -nodes -sha256 -days 3650 \
    -keyout ca.key -out ca.crt \
    -subj "/C=CN/O=ZB2027 Personal/CN=ZB2027 Personal Root CA" >/dev/null 2>&1
  chmod 600 ca.key
fi

echo "[certs] 为 IP ${IP} 签发服务器证书（200 天）..."
openssl req -newkey rsa:2048 -nodes -sha256 \
  -keyout server.key -out server.csr \
  -subj "/C=CN/O=ZB2027 Personal/CN=${IP}" >/dev/null 2>&1

cat > leaf.ext <<EOF
basicConstraints=CA:FALSE
keyUsage=digitalSignature,keyEncipherment
extendedKeyUsage=serverAuth
subjectAltName=IP:${IP}
EOF

openssl x509 -req -in server.csr -CA ca.crt -CAkey ca.key -CAcreateserial \
  -out server.crt -days 200 -sha256 -extfile leaf.ext >/dev/null 2>&1

rm -f server.csr leaf.ext
chmod 600 server.key

# 供手机安装的根证书（DER 格式，文件名 .cer 在 Android / iOS 上更友好）
openssl x509 -in ca.crt -outform der -out ca.cer

echo "[certs] 完成："
echo "  根证书（给设备安装）: $DIR/ca.cer  （也可用 ca.crt）"
echo "  服务器证书           : $DIR/server.crt（有效期 200 天，到期前重跑本脚本）"
openssl x509 -in server.crt -noout -subject -dates -ext subjectAltName
