# MAY KAI - task PROCON_KAI_GIU_LAN (SYSTEM, khi bat may + moi phut): giu card Ethernet o che do "chi LAN".
# Neu ai/Windows doi card sang DHCP, mat IP 10.99.99.1, bat lai IPv6 hoac mat luat firewall -> chay lai kai_chi_lan.ps1.
# Dang dung thi KHONG dong vao gi (khong lam rot ket noi). Log: C:\PROCON\kai_giu_lan.log
$Nic = "Ethernet"; $Ip = "10.99.99.1"; $rule = "PROCON KAI chi LAN 10.99.99"
$here = Split-Path -Parent $MyInvocation.MyCommand.Path
$log = Join-Path $here "kai_giu_lan.log"
$why = @()
$ifc = Get-NetIPInterface -InterfaceAlias $Nic -AddressFamily IPv4 -ErrorAction SilentlyContinue
if (-not $ifc) { exit 0 }   # khong co card Ethernet: khong lam gi
if ($ifc.Dhcp -eq "Enabled") { $why += "card dang DHCP" }
$ips = @(Get-NetIPAddress -InterfaceAlias $Nic -AddressFamily IPv4 -ErrorAction SilentlyContinue | ForEach-Object IPAddress)
if ($ips -notcontains $Ip) { $why += "mat IP $Ip" }
if (@($ips | Where-Object { $_ -ne $Ip }).Count) { $why += "co them IP $($ips -join ',')" }
if (Get-NetRoute -InterfaceAlias $Nic -DestinationPrefix "0.0.0.0/0" -ErrorAction SilentlyContinue) { $why += "co gateway" }
$fr = Get-NetFirewallRule -DisplayName $rule -ErrorAction SilentlyContinue
if (-not $fr -or $fr.Enabled -ne "True") { $why += "mat luat firewall" }
if ((Get-NetAdapterBinding -Name $Nic -ComponentID ms_tcpip6 -ErrorAction SilentlyContinue).Enabled) { $why += "IPv6 bat lai" }
if (-not $why.Count) { exit 0 }
"$(Get-Date -Format s) SUA: $($why -join '; ')" | Add-Content $log
if (@(Get-NetRoute -InterfaceAlias $Nic -DestinationPrefix "0.0.0.0/0" -ErrorAction SilentlyContinue).Count) {
    Remove-NetRoute -InterfaceAlias $Nic -DestinationPrefix "0.0.0.0/0" -Confirm:$false -ErrorAction SilentlyContinue
}
try { & (Join-Path $here "kai_chi_lan.ps1") *>&1 | Out-String | Add-Content $log } catch { "$(Get-Date -Format s) LOI: $($_.Exception.Message)" | Add-Content $log }
