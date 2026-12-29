#!/bin/bash
# MÁY PHÚ: bật máy 2 (KAI) + mở cửa sổ log trên KAI + kiểm tra, rồi GIỮ kết nối (tự nối lại khi rớt).
# BAT_DAU_THI.bat gọi file này; chạy tay:  ~/procon/phu_thi.sh   (để cửa sổ mở suốt buổi thi, Ctrl+C để dừng giữ)
set -uo pipefail
D="$(cd "$(dirname "$(readlink -f "$0")")" && pwd)"; cd "$D"
. "$D/kai_ssh.sh"
ts() { date +%H:%M:%S; }
# Chỉ MỘT cửa sổ giữ kết nối (tự chạy lúc đăng nhập + bấm BAT_DAU_THI.bat không đá nhau): cửa sổ sau chỉ kiểm tra
exec 9>"/tmp/procon_phu_thi.lock"
if ! flock -n 9; then
  echo "== $(ts) Đã có một cửa sổ đang GIỮ KẾT NỐI tới KAI (tự chạy lúc đăng nhập). Cửa sổ này chỉ kiểm tra."
  ./btc_ca.sh | sed 's/^/   /'; echo; ./kiemtra_2may.sh; exit $?
fi
ok2() { hexudon-tt/kiemtra_may2 >/dev/null 2>&1; }
# Phần Windows cần admin (mạng BTC, ghim tên server, giờ) chạy qua task PROCON_SETUP_PHU: không phải bấm Yes.
# Task do BAT_DAU_THI.bat tạo ở lần bấm Yes đầu tiên; chưa có task thì nhắc bấm BAT.
run_setup() {
  if (cd /mnt/c && schtasks.exe /run /tn PROCON_SETUP_PHU) >/dev/null 2>&1; then echo "$(ts) ↻ chạy lại phần Windows ($1)"
  else echo "$(ts) ⚠️ cần chạy phần Windows ($1) nhưng chưa có task PROCON_SETUP_PHU: bấm BAT_DAU_THI.bat một lần"; fi
}
btc_ip() {   # IP mạng BTC trên card Ethernet của Phú (không tính 10.99.99.2 và 169.254.x)
  (cd /mnt/c && timeout 15 powershell.exe -NoProfile -Command "(Get-NetIPAddress -InterfaceAlias Ethernet -AddressFamily IPv4 -ErrorAction SilentlyContinue).IPAddress" 2>/dev/null) \
    | tr -d '\r' | grep -v '^10\.99\.99\.\|^169\.254\.' | grep -m1 .
}
url_sig() { cat hexudon-tt/url.txt hexudon-tt/token.txt 2>/dev/null | md5sum | cut -c1-32; }

echo "== $(ts) Nối máy KAI ($KAI_IP) qua dây LAN"
for i in $(seq 30); do kai_route; "${SSH[@]}" exit 2>/dev/null && break
  [ "$i" = 1 ] && echo "   chờ KAI (bật máy KAI, cắm dây vào hub) ..."; sleep 2; done
echo "   đường SSH: $KAI_VIA"
if ok2; then echo "   máy 2 đã chạy sẵn, giữ nguyên"; else ./may2_lan.sh start >/dev/null 2>&1; ok2 && echo "   đã bật worker HEXA4U trên KAI + đường hầm" || echo "   ⚠️ chưa bật được máy 2 (xem kiểm tra bên dưới)"; fi
"${SSH[@]}" 'schtasks /run /tn PROCON_KAI_LOG' >/dev/null 2>&1 && echo "   đã mở cửa sổ log trên màn hình KAI"

if [ -z "$(btc_ip)" ]; then run_setup "lúc bật: chưa có IP mạng BTC"; sleep 25; fi
echo "== $(ts) Chứng chỉ server thi"; ./btc_ca.sh | sed 's/^/   /'
echo; ./kiemtra_2may.sh

echo; echo "== $(ts) ĐANG GIỮ KẾT NỐI tới KAI (kiểm tra mỗi 15 giây, rớt thì tự nối lại). ĐỂ CỬA SỔ NÀY MỞ. Ctrl+C để dừng."
echo "   Thi: mở Ubuntu khác →  cd ~/procon/hexudon-tt && ./thi <MATCH>"
bad=0; state=ok; usig=$(url_sig); tick=0; last_setup=0
while true; do
  sleep 15; tick=$((tick + 1))
  # Lưu url.txt hoặc token.txt (việc làm ngày thi): chạy phần Windows. Chưa có IP BTC thì xin IP (cắm dây BTC muộn);
  # đã có thì giữ nguyên IP, chỉ ghim tên server + giờ. Rồi lấy chứng chỉ. KHÔNG thử DHCP định kỳ: lúc thử, card bỏ
  # IP 10.99.99.2 ~15 s làm rớt KAI (09/12: ở nhà không có dây BTC, cứ 3 phút rớt một lần).
  if [ "$(url_sig)" != "$usig" ]; then usig=$(url_sig)
    echo "$(ts) url.txt/token.txt vừa lưu (server $(grep -m1 . hexudon-tt/url.txt)): cập nhật mạng BTC, tên server, giờ"
    run_setup "lưu url/token"; sleep 25
    [ -n "$(btc_ip)" ] && echo "$(ts) ✅ IP BTC $(btc_ip)" || echo "$(ts) ⚠️ chưa có IP BTC: dây BTC đã cắm vào hub chưa? (cắm rồi thì lưu lại url.txt)"
    ./btc_ca.sh | sed 's/^/   /'
  fi
  if ok2; then
    [ "$state" != ok ] && echo "$(ts) ✅ KAI trả lời lại"; bad=0; state=ok
  else
    bad=$((bad + 1)); echo "$(ts) ⚠️ KAI không trả lời (lần $bad)"; state=bad
    if [ $bad -ge 2 ]; then
      echo "$(ts) nối lại máy 2 ..."; ./may2_lan.sh start >/dev/null 2>&1
      ok2 && { echo "$(ts) ✅ đã nối lại"; bad=0; state=ok; } || echo "$(ts) ❌ chưa nối lại được; trọng tài vẫn nộp ALNS một mình"
    fi
  fi
done
