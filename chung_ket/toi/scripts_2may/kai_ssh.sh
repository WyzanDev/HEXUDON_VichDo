# Dùng chung (source): chọn đường SSH từ Ubuntu của Phú tới KAI, đặt mảng SSH và KAI_VIA.
#   - thẳng qua dây LAN: 10.99.99.1:22 (khi card Ethernet của Phú chỉ có IP LAN);
#   - khi card Phú còn IP BTC, Ubuntu (WSL NAT) không ra được dải 10.99.99.x: đi qua Windows, cổng 2222
#     (setup_phu.ps1 đặt netsh portproxy 2222 -> 10.99.99.1:22, chỉ mở cho card ảo của WSL).
KAI_IP="${KAI_IP:-10.99.99.1}"; KAI_USER="${KAI_USER:-legion}"; KAI_KEY="${KAI_KEY:-$HOME/.ssh/id_kai}"
kai_route() {
  local gw
  if timeout 3 bash -c "</dev/tcp/$KAI_IP/22" 2>/dev/null; then
    KAI_HOST=$KAI_IP; KAI_PORT=22; KAI_VIA="thẳng dây LAN $KAI_IP:22"
  else
    gw=$(ip route | awk '/^default/{print $3; exit}')
    if [ -n "$gw" ] && timeout 3 bash -c "</dev/tcp/$gw/2222" 2>/dev/null; then
      KAI_HOST=$gw; KAI_PORT=2222; KAI_VIA="qua Windows $gw:2222 → $KAI_IP:22"
    else
      KAI_HOST=$KAI_IP; KAI_PORT=22; KAI_VIA="KHÔNG tới được (thẳng $KAI_IP:22 và qua Windows :2222 đều hỏng)"
    fi
  fi
  SSH=(ssh -o BatchMode=yes -o LogLevel=ERROR -o ConnectTimeout=6 -o StrictHostKeyChecking=accept-new
       -o HostKeyAlias="$KAI_IP" -p "$KAI_PORT" -i "$KAI_KEY" "$KAI_USER@$KAI_HOST")
}
kai_route
