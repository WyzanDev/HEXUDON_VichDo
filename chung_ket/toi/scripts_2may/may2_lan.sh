#!/bin/bash
# MÁY 1 (Phú): bật máy 2 (KAI) qua dây LAN và nối trọng tài với nó. Không cần mirrored/portproxy/firewall trên KAI.
#   ./may2_lan.sh start    bật worker HEXA4U trên KAI + đường hầm ssh cổng 8765 + ghi hexudon-tt/may2.txt + kiemtra_may2
#   ./may2_lan.sh stop     tắt đường hầm và worker trên KAI
#   ./may2_lan.sh status
# Mạng: LAN riêng 10.99.99.0/24 trên hub (Phú 10.99.99.2, KAI 10.99.99.1, KAI không có gateway).
# Trên KAI xem nhật ký worker: tail -f ~/PROCON_TT/hexudon-tt/trongtai/worker.log
# Đổi IP/khóa ssh bằng biến: KAI_IP=... KAI_USER=... KAI_KEY=...
set -uo pipefail
D="$(cd "$(dirname "$(readlink -f "$0")")" && pwd)"; cd "$D"
PORT="${PORT:-8765}"
. "$D/kai_ssh.sh"   # SSH=(...) tới KAI: thẳng 10.99.99.1:22 hoặc qua Windows :2222
# Lệnh gửi sang KAI đi qua cmd của Windows: không dùng $ hay \" trong đó. [w]orker để pkill không bắt trúng chính nó.
WSL='wsl -d Ubuntu -u legion -- bash -lc'
KILL_OLD="pkill -f [w]orker.py.--listen.127.0.0.1"
stop() {
  [ -f .may2.pid ] && kill "$(cat .may2.pid)" 2>/dev/null; rm -f .may2.pid
  # có hạn giờ: ngay sau khi KAI bật máy, wsl bên KAI có thể treo lâu (09/12: ssh kẹt 7 phút 43 giây không có timeout)
  timeout 45 "${SSH[@]}" -o ServerAliveInterval=5 -o ServerAliveCountMax=3 "$WSL \"$KILL_OLD\"" 2>/dev/null
}
case "${1:-start}" in
  start)
    stop; sleep 1
    # worker nghe 127.0.0.1 của WSL bên KAI (WSL tự chuyển sang 127.0.0.1 của Windows KAI), ssh -L đưa nó về 127.0.0.1:8765 ở đây
    nohup "${SSH[@]}" -o ExitOnForwardFailure=yes -o ServerAliveInterval=5 -o ServerAliveCountMax=3 -L "$PORT:127.0.0.1:$PORT" \
      "$WSL \"cd ~/PROCON_TT/hexudon-tt && python3 -u trongtai/worker.py --listen 127.0.0.1 --port $PORT 2>&1 | tee -a trongtai/worker.log\"" \
      > may2_lan.log 2>&1 < /dev/null & echo $! > .may2.pid
    # Ubuntu bên KAI vừa bật máy có thể mất 30-60 s mới chạy; ssh chết thì thôi chờ
    for i in $(seq 180); do grep -q "http://" may2_lan.log && break; kill -0 "$(cat .may2.pid)" 2>/dev/null || break; sleep 0.5; done
    KEY=$(grep -o 'http://[^ ]* [0-9a-f]\{16,\}' may2_lan.log | head -1 | awk '{print $2}')
    [ -n "$KEY" ] || { echo "❌ KAI chưa bật được worker:"; cat may2_lan.log; stop; exit 1; }
    echo "http://127.0.0.1:$PORT $KEY" > hexudon-tt/may2.txt
    echo "may2.txt: http://127.0.0.1:$PORT (SSH $KAI_VIA)"
    hexudon-tt/kiemtra_may2 ;;
  stop) stop; echo "đã tắt máy 2" ;;
  status) ps -p "$(cat .may2.pid 2>/dev/null || echo 1)" -o pid=,etime=,args= | cut -c1-90; tail -5 may2_lan.log ;;
  *) sed -n 2,6p "$0" ;;
esac
