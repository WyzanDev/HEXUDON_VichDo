# MÁY PHÚ (PowerShell admin), NGÀY THI, sau khi cắm dây BTC vào hub: card Ethernet giữ IP của BTC VÀ 10.99.99.2 (nói với KAI).
#   BTC phát IP tự động (DHCP):  powershell -ExecutionPolicy Bypass -File phu_lan_btc.ps1
#   BTC cho IP cố định:          powershell -ExecutionPolicy Bypass -File phu_lan_btc.ps1 -BtcIp 192.168.10.23 -Prefix 24 -Gateway 192.168.10.1 [-Dns 192.168.10.1]
#   Thi xong, trả về như hôm thử: powershell -ExecutionPolicy Bypass -File phu_lan_btc.ps1 -Go
# Windows không cho thêm IP tĩnh vào card đang DHCP, nên với DHCP: xin IP của BTC trước rồi ghim lại thành tĩnh + thêm 10.99.99.2.
param([string]$BtcIp = "", [int]$Prefix = 24, [string]$Gateway = "", [string]$Dns = "", [switch]$Go,
      [string]$Nic = "Ethernet", [string]$LanIp = "10.99.99.2", [int]$Wait = 30)
$ErrorActionPreference = "Stop"
function Mask([int]$p) { ([ipaddress]([uint32]::MaxValue -shl (32 - $p) -band [uint32]::MaxValue)).IPAddressToString -replace '^(\d+)\.(\d+)\.(\d+)\.(\d+)$', '$4.$3.$2.$1' }
if ($Go) {
    netsh interface ipv4 set address name="$Nic" static $LanIp 255.255.255.0 | Out-Null
    netsh interface ipv4 set dnsservers name="$Nic" source=static address=none register=none | Out-Null
    "Da tra ve: $Nic = $LanIp/24 (chi LAN voi KAI)."; exit
}
if (-not $BtcIp) {
    "Xin IP tu DHCP cua BTC ..."
    netsh interface ipv4 set address name="$Nic" source=dhcp | Out-Null
    netsh interface ipv4 set dnsservers name="$Nic" source=dhcp | Out-Null
    $a = $null
    for ($i = 0; $i -lt $Wait -and -not $a; $i++) {
        Start-Sleep 1
        $a = Get-NetIPAddress -InterfaceAlias $Nic -AddressFamily IPv4 -ErrorAction SilentlyContinue | Where-Object PrefixOrigin -eq Dhcp
    }
    if (-not $a) {   # khong co DHCP (chua cam day BTC, hoac BTC cho IP co dinh): quay ve chi LAN voi KAI
        netsh interface ipv4 set address name="$Nic" static $LanIp 255.255.255.0 | Out-Null
        netsh interface ipv4 set dnsservers name="$Nic" source=static address=none register=none | Out-Null
        "Khong co DHCP tren day (chua cam day BTC?): giu chi LAN voi KAI $LanIp/24."; exit 2
    }
    $BtcIp = $a.IPAddress; $Prefix = $a.PrefixLength
    $Gateway = (Get-NetRoute -InterfaceAlias $Nic -DestinationPrefix 0.0.0.0/0 -ErrorAction SilentlyContinue | Select-Object -First 1).NextHop
    $Dns = ((Get-DnsClientServerAddress -InterfaceAlias $Nic -AddressFamily IPv4).ServerAddresses | Select-Object -First 1)
}
$m = Mask $Prefix
if ($Gateway) { netsh interface ipv4 set address name="$Nic" static $BtcIp $m $Gateway 1 | Out-Null }
else { netsh interface ipv4 set address name="$Nic" static $BtcIp $m | Out-Null }
netsh interface ipv4 add address name="$Nic" $LanIp 255.255.255.0 | Out-Null
if ($Dns) { netsh interface ipv4 set dnsservers name="$Nic" source=static address=$Dns register=none | Out-Null }
Start-Sleep 2
Get-NetIPAddress -InterfaceAlias $Nic -AddressFamily IPv4 | Format-Table -AutoSize IPAddress, PrefixLength, PrefixOrigin
"Phu: BTC $BtcIp/$Prefix (gateway '$Gateway'), LAN voi KAI $LanIp/24. Kiem tra: ping $Gateway va 'bash may2_lan.sh start' trong Ubuntu."
