#!/bin/bash
# MÁY PHÚ: server thi dùng HTTPS với CA tự ký thì Python không tin chứng chỉ (CERTIFICATE_VERIFY_FAILED).
# File này tải CA chính thức của BTC (http://<server>/procon26-ca.crt; không có thì lấy chứng chỉ trung gian server gửi), ghép với CA hệ thống thành
# hexudon-tt/btc_ca_bundle.pem; ./thi và ./kiemtra tự dùng nó (SSL_CERT_FILE) — chỉ cho client thi, không đổi hệ thống.
# Server có chứng chỉ thật (tin được sẵn) hoặc http:// thì xóa bundle, không làm gì. phu_thi.sh gọi file này mỗi lần bật.
set -uo pipefail
D="$(cd "$(dirname "$(readlink -f "$0")")" && pwd)"; P="$D/hexudon-tt"; B="$P/btc_ca_bundle.pem"
URL=$(grep -m1 . "$P/url.txt" 2>/dev/null | tr -d '\r ')
case "$URL" in https://*) ;; *) rm -f "$B"; echo "server thi không dùng HTTPS ($URL): không cần chứng chỉ"; exit 0 ;; esac
HP=${URL#https://}; HP=${HP%%/*}; H=${HP%%:*}; PORT=443; [[ "$HP" == *:* ]] && PORT=${HP##*:}
probe() { SSL_CERT_FILE="${1:-}" python3 - "$URL" <<'PY' 2>&1
import sys, ssl, urllib.request, urllib.error
try:
    urllib.request.urlopen(sys.argv[1] + "/", timeout=8); print("OK")
except urllib.error.HTTPError: print("OK")          # có trả lời HTTP (401/404...) = chứng chỉ đã tin được
except Exception as e: print("ERR", e)
PY
}
r=$(SSL_CERT_FILE= probe "")
if [[ "$r" == OK* ]]; then rm -f "$B"; echo "chứng chỉ của $H tin được sẵn: không cần bundle"; exit 0; fi
if [[ "$r" != *CERTIFICATE_VERIFY_FAILED* ]]; then echo "⚠️ chưa vào được $URL (${r#ERR }): chưa lấy chứng chỉ"; exit 1; fi
TMP=$(mktemp); trap 'rm -f "$TMP" "$TMP.b"' EXIT
# 1) Cách BTC hướng dẫn: tải CA chính thức http://<server>/procon26-ca.crt (lưu luôn hexudon-tt/procon26-ca.crt)
if curl -s -m 8 -o "$TMP" "http://$H/procon26-ca.crt" && openssl x509 -in "$TMP" -noout 2>/dev/null; then
  cat /etc/ssl/certs/ca-certificates.crt "$TMP" > "$TMP.b"
  r=$(probe "$TMP.b")
  if [[ "$r" == OK* ]]; then cp "$TMP" "$P/procon26-ca.crt"; cp "$TMP.b" "$B"
    echo "đã tin chứng chỉ của $H bằng CA chính thức của BTC ($(openssl x509 -in "$TMP" -noout -subject | sed 's/^subject=//')), hạn $(openssl x509 -in "$TMP" -noout -enddate | cut -d= -f2)"; exit 0; fi
fi
# 2) Dự phòng: lấy chứng chỉ trung gian mà server gửi kèm
echo | timeout 10 openssl s_client -connect "$H:$PORT" -servername "$H" -showcerts 2>/dev/null \
  | awk '/BEGIN CERT/{n++} n>=2 && /BEGIN CERT/,/END CERT/' > "$TMP"
[ -s "$TMP" ] || { echo "⚠️ server $H không gửi chứng chỉ trung gian: không tự tin được"; exit 1; }
cat /etc/ssl/certs/ca-certificates.crt "$TMP" > "$TMP.b"
r=$(probe "$TMP.b")
if [[ "$r" == OK* ]]; then cp "$TMP.b" "$B"; echo "đã tin chứng chỉ của $H (trung gian $(openssl x509 -in "$TMP" -noout -subject | sed 's/^subject=//')), hạn $(openssl x509 -in "$TMP" -noout -enddate | cut -d= -f2)"
else echo "⚠️ ghép chứng chỉ trung gian vẫn chưa tin được $H: ${r#ERR }"; exit 1; fi
