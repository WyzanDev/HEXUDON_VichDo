#!/bin/bash
# MÁY PHÚ: kiểm tra toàn bộ setup thi 2 máy, mỗi mục in PASS / WARN / FAIL. Hết FAIL là sẵn sàng.
#   ./kiemtra_2may.sh        kiểm tra máy, LAN, KAI, đường hầm, gói thi
#   ./kiemtra_2may.sh 14     thêm ./kiemtra 14 (server BTC, token, match 14) ở cuối
# Mã thoát: 0 = không có FAIL.
set -uo pipefail
D="$(cd "$(dirname "$(readlink -f "$0")")" && pwd)"; cd "$D"
PHU_IP="${PHU_IP:-10.99.99.2}"
PORT="${PORT:-8765}"; NIC="${NIC:-Ethernet}"
. "$D/kai_ssh.sh"   # SSH=(...) và KAI_VIA
NP=0; NW=0; NF=0
pass() { printf '  \e[32mPASS\e[0m  %s\n' "$*"; NP=$((NP+1)); }
warn() { printf '  \e[33mWARN\e[0m  %s\n' "$*"; NW=$((NW+1)); }
fail() { printf '  \e[31mFAIL\e[0m  %s\n' "$*"; NF=$((NF+1)); }
sec()  { printf '\n\e[1m▶ %s\e[0m\n' "$*"; }
chk()  { if eval "$2" >/dev/null 2>&1; then pass "$1"; else fail "$1${3:+  → $3}"; fi; }
# PowerShell qua base64 (-EncodedCommand): không vướng $ và dấu nháy khi đi qua cmd của Windows
enc() { printf '%s' "$1" | iconv -f utf-8 -t utf-16le | base64 -w0; }
val() { grep -m1 "^$1=" <<<"$2" | cut -d= -f2- | tr -d '\r'; }

echo "KIỂM TRA THI 2 MÁY — $(date '+%d/%m %H:%M:%S')   (Phú $PHU_IP  ⇄  KAI $KAI_IP)"

sec "1. Máy Phú (Ubuntu WSL + Windows)"
chk "python3 có trong Ubuntu ($(python3 --version 2>&1))" "command -v python3"
PS_PHU=$(cd /mnt/c && timeout 25 powershell.exe -NoProfile -EncodedCommand "$(enc "
\$a = Get-NetAdapter -Name '$NIC' -ErrorAction SilentlyContinue
'link=' + \$a.Status; 'speed=' + \$a.LinkSpeed
'ip=' + ((Get-NetIPAddress -InterfaceAlias '$NIC' -AddressFamily IPv4 -ErrorAction SilentlyContinue).IPAddress -join ',')
'wifi=' + (Get-NetAdapter -Name 'Wi-Fi' -ErrorAction SilentlyContinue).Status
'dhcp=' + (Get-NetIPInterface -InterfaceAlias '$NIC' -AddressFamily IPv4 -ErrorAction SilentlyContinue).Dhcp
'dns=' + (@((Get-DnsClientServerAddress -InterfaceAlias '$NIC' -AddressFamily IPv4 -ErrorAction SilentlyContinue).ServerAddresses) -join ',')
'w32=' + (Get-ItemProperty 'HKLM:\\SYSTEM\\CurrentControlSet\\Services\\W32Time\\Parameters' -ErrorAction SilentlyContinue).NtpServer + ' ' + (Get-Service w32time -ErrorAction SilentlyContinue).Status
'gw=' + ((Get-NetRoute -DestinationPrefix 0.0.0.0/0 -ErrorAction SilentlyContinue | ForEach-Object { \$_.InterfaceAlias + '>' + \$_.NextHop }) -join ',')
")" 2>/dev/null)
[ "$(val link "$PS_PHU")" = "Up" ] && pass "Card $NIC của Phú cắm dây ($(val speed "$PS_PHU"))" || fail "Card $NIC của Phú chưa có dây/hub (trạng thái: $(val link "$PS_PHU"))"
IPS=$(val ip "$PS_PHU")
[[ ",$IPS," == *",$PHU_IP,"* ]] && pass "Phú có IP LAN $PHU_IP" || fail "Phú thiếu IP $PHU_IP trên $NIC (đang: ${IPS:-không có})  → chạy BAT_DAU_THI.bat trên Desktop"
BTCIP=$(tr ',' '\n' <<<"$IPS" | grep -v "^$PHU_IP$" | grep -v '^169\.254\.' | head -1)
[ -n "$BTCIP" ] && pass "Phú có IP mạng BTC: $BTCIP" || warn "Phú chưa có IP mạng BTC (bình thường nếu chưa cắm dây BTC; cắm dây BTC vào hub rồi lưu lại url.txt (hoặc bấm BAT_DAU_THI.bat): tự xin IP)"
if [ -n "$BTCIP" ]; then
  # Cố ý: IP BTC xin qua DHCP rồi ghim (DHCP + IP tĩnh cùng card thì Ubuntu/WSL NAT không vào được server BTC)
  [ "$(val dhcp "$PS_PHU")" = "Disabled" ] && pass "IP BTC $BTCIP lấy từ DHCP của BTC rồi ghim (Ubuntu cần thế để vào server)" || warn "Card $NIC đang DHCP cùng $PHU_IP: Ubuntu có thể không vào được server BTC  → bấm BAT_DAU_THI.bat trên Desktop"
  [[ ",$(val dns "$PS_PHU")," == *",172.26.0.1,"* ]] && pass "DNS của card $NIC là 172.26.0.1 (tự động từ BTC)" || warn "DNS của card $NIC: '$(val dns "$PS_PHU")', BTC phát 172.26.0.1  → bấm BAT_DAU_THI.bat trên Desktop"
fi
[ "$(val wifi "$PS_PHU")" = "Up" ] && warn "Wi-Fi của Phú đang bật: BTC CẤM Wi-Fi/4G lúc thi, TẮT trước khi vào trận" || pass "Wi-Fi của Phú tắt"

sec "2. Dây LAN Phú ⇄ KAI"
chk "Đăng nhập SSH vào KAI ($KAI_VIA)" "${SSH[*]} exit" "KAI chưa bật / chưa cắm dây vào hub / KAI mất IP 10.99.99.1; còn IP BTC thì bấm lại BAT_DAU_THI.bat (mở cổng 2222)"

sec "3. Máy KAI (ẩn với BTC)"
PS_KAI=$("${SSH[@]}" "powershell -NoProfile -EncodedCommand $(enc "
'ip=' + ((Get-NetIPAddress -InterfaceAlias '$NIC' -AddressFamily IPv4 -ErrorAction SilentlyContinue).IPAddress -join ',')
'dhcp=' + (Get-NetIPInterface -InterfaceAlias '$NIC' -AddressFamily IPv4).Dhcp
'gw=' + @(Get-NetRoute -InterfaceAlias '$NIC' -DestinationPrefix 0.0.0.0/0 -ErrorAction SilentlyContinue).Count
'v6=' + (Get-NetAdapterBinding -Name '$NIC' -ComponentID ms_tcpip6).Enabled
'fw=' + (Get-NetFirewallRule -DisplayName 'PROCON KAI chi LAN 10.99.99' -ErrorAction SilentlyContinue).Enabled
'wifi=' + (Get-NetAdapter -Name 'Wi-Fi' -ErrorAction SilentlyContinue).Status
'logwin=' + (Get-ScheduledTask -TaskName PROCON_KAI_LOG -ErrorAction SilentlyContinue).State
")" 2>/dev/null | tr -d '\r')
[ "$(val ip "$PS_KAI")" = "$KAI_IP" ] && pass "KAI chỉ có IP tĩnh $KAI_IP trên $NIC" || fail "IP của KAI trên $NIC: '$(val ip "$PS_KAI")'  → chạy kai_chi_lan.ps1 trên KAI (Desktop\\PROCON_THI của Phú hoặc C:\\PROCON của KAI)"
[ "$(val dhcp "$PS_KAI")" = "Disabled" ] && [ "$(val gw "$PS_KAI")" = "0" ] && pass "KAI không xin DHCP, không gateway (BTC không cấp IP cho KAI)" || fail "KAI còn DHCP/gateway trên $NIC  → chạy kai_chi_lan.ps1"
[ "$(val v6 "$PS_KAI")" = "False" ] && pass "KAI tắt IPv6 trên $NIC" || fail "KAI còn IPv6 trên $NIC  → chạy kai_chi_lan.ps1"
[ "$(val fw "$PS_KAI")" = "True" ] && pass "Firewall KAI chặn mọi gói ra ngoài 10.99.99.0/24" || fail "Thiếu luật firewall 'PROCON KAI chi LAN 10.99.99'  → chạy kai_chi_lan.ps1"
[ "$(val wifi "$PS_KAI")" = "Up" ] && warn "Wi-Fi của KAI đang bật (đi thi nên tắt: KAI không được ra mạng)" || pass "Wi-Fi của KAI tắt"
KW=$("${SSH[@]}" 'wsl -d Ubuntu -u legion -- bash -lc "test -x ~/PROCON_TT/hexudon-tt/HEXA_4U/hexa4u/bin/hexa4u && echo hexa=1; pgrep -f [w]orker.py.--listen >/dev/null && echo worker=1; echo th=; nproc"' 2>/dev/null | tr -d '\r')
[ "$(val hexa "$KW")" = "1" ] && pass "KAI có gói ~/PROCON_TT và lõi HEXA4U" || fail "KAI thiếu ~/PROCON_TT hoặc lõi HEXA4U (trên KAI gói vẫn ở ~/PROCON_TT)"
[ "$(val worker "$KW")" = "1" ] && pass "Worker HEXA4U đang chạy trên KAI" || fail "Worker trên KAI chưa chạy  → ~/procon/may2_lan.sh start"

sec "4. Đường hầm Phú → KAI và trọng tài"
chk "Đường hầm 127.0.0.1:$PORT đang mở" "ss -ltn | grep -q '127.0.0.1:$PORT '" "~/procon/may2_lan.sh start"
chk "may2.txt trỏ vào đường hầm" "grep -q '^http://127.0.0.1:$PORT [0-9a-f]' hexudon-tt/may2.txt"
K2=$(hexudon-tt/kiemtra_may2 2>&1); RC=$?
RTT=$(grep -o 'khứ hồi ~[0-9]* ms' <<<"$K2")
[ $RC -eq 0 ] && grep -q '✅ máy 2 trả lời' <<<"$K2" && pass "Trọng tài gọi được KAI ($RTT)" || fail "Trọng tài không gọi được KAI: $(grep -m1 '❌' <<<"$K2")"
grep -q '✅ lõi HEXA4U' <<<"$K2" && pass "KAI báo có lõi HEXA4U" || fail "KAI không báo lõi HEXA4U"
MS=$(grep -o '[0-9]*' <<<"$RTT" | head -1)
[ -n "$MS" ] && [ "$MS" -gt 150 ] && warn "Khứ hồi $MS ms > 150 ms (dây LAN chập chờn?)"

sec "5. Gói thi trên Phú"
chk "Solver của client là trọng tài (solver.txt = trongtai/arbiter.sh)" "grep -qx 'trongtai/arbiter.sh' hexudon-tt/solver.txt"
chk "Lõi ALNS chạy được (solution/bin/m2_solve)" "test -x hexudon-tt/solution/bin/m2_solve -a -x hexudon-tt/solution/bin/hexudon_m2"
PICK=$(grep -v '^#' hexudon-tt/chon_xe.txt 2>/dev/null | grep -m1 . | tr -d ' \r')
[ -n "$PICK" ] && pass "Chọn xe theo: $PICK (hexudon-tt/chon_xe.txt)" || warn "chon_xe.txt trống: mặc định alns"
chk "url.txt có địa chỉ server: $(head -1 hexudon-tt/url.txt 2>/dev/null)" "test -s hexudon-tt/url.txt"
chk "token.txt có token" "test -s hexudon-tt/token.txt"
URL=$(head -1 hexudon-tt/url.txt 2>/dev/null | tr -d '\r ')
CA=(); [ -s hexudon-tt/btc_ca_bundle.pem ] && CA=(--cacert hexudon-tt/btc_ca_bundle.pem)
CODE=$(curl -s "${CA[@]}" -o /dev/null -m 6 -w '%{http_code}' "$URL/" 2>/dev/null)
[[ "$CODE" =~ ^[234] ]] && pass "Server thi $URL trả lời (HTTP $CODE)" || fail "Chưa vào được server thi $URL (HTTP ${CODE:-000})  → sai url.txt, chưa có mạng BTC, hoặc chứng chỉ: chạy ~/procon/btc_ca.sh"
H=${URL#*://}; H=${H%%/*}; H=${H%%:*}
RES=$(getent ahostsv4 "$H" 2>/dev/null | awk 'NR==1{print $1}')
[ "$RES" = "172.26.0.1" ] && pass "Tên $H → 172.26.0.1 (đúng hướng dẫn BTC)" || warn "Tên $H → '${RES:-không phân giải được}', BTC nói phải là 172.26.0.1"
# Lệch giờ Ubuntu (giờ client dùng tính hạn nộp) so với server BTC: hỏi NTP của server, không được thì đọc header Date
OFF=$(timeout 8 python3 "$D/ntp_lech.py" "$H" 2>/dev/null)
if [[ "$OFF" == ntp* ]]; then O=${OFF#ntp }; A=$(awk -v o="$O" 'BEGIN{print (o<0?-o:o)*1000}')
  if awk -v a="$A" 'BEGIN{exit !(a<500)}'; then pass "Giờ Ubuntu lệch server BTC ${O}s (NTP; BTC: xanh < 1s)"
  elif awk -v a="$A" 'BEGIN{exit !(a<1000)}'; then warn "Giờ Ubuntu lệch server BTC ${O}s (< 1s nhưng nên đồng bộ: bấm BAT_DAU_THI.bat)"
  else fail "Giờ Ubuntu lệch server BTC ${O}s (≥ 1s)  → bấm BAT_DAU_THI.bat trên Desktop (đồng bộ giờ Windows); vẫn lệch: wsl --shutdown rồi mở lại"; fi
else
  SD=$(curl -s "${CA[@]}" -m 6 -I "$URL/" 2>/dev/null | grep -i '^date:' | cut -d' ' -f2- | tr -d '\r')
  if [ -n "$SD" ]; then DS=$(( $(date +%s) - $(date -d "$SD" +%s) ))
    [ "${DS#-}" -le 1 ] && warn "NTP server BTC không trả lời; theo header Date lệch ~${DS}s (độ phân giải 1 s)" || fail "Giờ Ubuntu lệch server BTC ~${DS}s  → bấm BAT_DAU_THI.bat trên Desktop"
  else warn "Không đo được lệch giờ với server BTC (chưa có mạng BTC?)"; fi
fi
W32=$(val w32 "$PS_PHU")
[[ "$W32" == *"$H"*Running* ]] && pass "Windows lấy giờ từ $H (dịch vụ giờ đang chạy)" || warn "Windows chưa lấy giờ từ $H (đang: '${W32:-không rõ}')  → bấm BAT_DAU_THI.bat trên Desktop (tự đồng bộ giờ như timesync.cmd)"
LEFT=$(pgrep -fc "[o]nline_pvp_client|[r]un_mock14|[r]un_host.py")
[ "$LEFT" = "0" ] && pass "Không có client/test cũ đang chạy trên Phú" || warn "Có $LEFT tiến trình client/test cũ đang chạy (pgrep -af online_pvp_client)"

if [ -n "${1:-}" ]; then sec "6. ./kiemtra $1 (server BTC, token, match)"; (cd hexudon-tt && ./kiemtra "$1") && pass "./kiemtra $1 không có lỗi" || fail "./kiemtra $1 có lỗi (xem ở trên)"; fi

echo; echo "======================================================================"
if [ $NF -eq 0 ]; then printf '\e[32m✅ PASS HẾT: %d PASS, %d WARN, 0 FAIL — sẵn sàng thi: cd ~/procon/hexudon-tt && ./thi <MATCH>\e[0m\n' $NP $NW
else printf '\e[31m❌ %d FAIL, %d WARN, %d PASS — sửa các dòng FAIL rồi chạy lại\e[0m\n' $NF $NW $NP; fi
[ $NF -eq 0 ]
