# MÁY KAI (PowerShell admin): card Ethernet chỉ nói chuyện với Phú trong LAN riêng 10.99.99.0/24, BTC không thấy KAI.
#   powershell -ExecutionPolicy Bypass -File kai_chi_lan.ps1        # bật
#   powershell -ExecutionPolicy Bypass -File kai_chi_lan.ps1 -Go    # gỡ, trả card về DHCP như cũ
param([switch]$Go, [string]$Nic = "Ethernet", [string]$Ip = "10.99.99.1")
$ErrorActionPreference = "Stop"
$rule = "PROCON KAI chi LAN 10.99.99"
$bind = "ms_tcpip6", "ms_lldp", "ms_rspndr", "ms_lltdio", "ms_server", "ms_msclient"
if ($Go) {
    Remove-NetFirewallRule -DisplayName $rule -ErrorAction SilentlyContinue
    Enable-NetAdapterBinding -Name $Nic -ComponentID $bind
    netsh interface ipv4 set address name="$Nic" source=dhcp | Out-Null
    "Da go: $Nic ve DHCP, bat lai IPv6/chia se file, xoa luat firewall."
    exit
}
# IP tinh, KHONG gateway, KHONG DNS: khong xin DHCP cua BTC, khong co duong ra mang BTC
netsh interface ipv4 set address name="$Nic" static $Ip 255.255.255.0 | Out-Null
netsh interface ipv4 set dnsservers name="$Nic" source=static address=none register=none | Out-Null
# Tat cac thu tu phat goi ra day: IPv6 (DHCPv6/RS), LLDP, LLTD, NetBIOS/chia se file
Disable-NetAdapterBinding -Name $Nic -ComponentID $bind
# Chan moi goi gui ra card nay toi dia chi ngoai 10.99.99.0/24 (ke ca broadcast/multicast cua Windows)
Remove-NetFirewallRule -DisplayName $rule -ErrorAction SilentlyContinue
New-NetFirewallRule -DisplayName $rule -Direction Outbound -Action Block -InterfaceAlias $Nic -Profile Any `
    -RemoteAddress "0.0.0.0-10.99.98.255", "10.99.100.0-255.255.255.255" | Out-Null
powercfg /change standby-timeout-ac 0 | Out-Null; powercfg /change hibernate-timeout-ac 0 | Out-Null   # KAI khong tu ngu khi cam sac
Get-NetIPAddress -InterfaceAlias $Nic -AddressFamily IPv4 | Format-Table -AutoSize IPAddress, PrefixLength, PrefixOrigin
"KAI chi LAN: $Nic = $Ip/24, khong gateway, khong IPv6, chan ra ngoai 10.99.99.0/24."
