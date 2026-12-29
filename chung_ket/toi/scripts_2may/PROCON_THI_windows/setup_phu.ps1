# MÁY PHÚ, phần Windows (cần admin; BAT_DAU_THI.bat tự xin quyền). TỰ ĐỘNG, không cần sửa gì:
#   - card Ethernet luôn có IP LAN 10.99.99.2 để nói với KAI;
#   - IP BTC xin qua DHCP (172.26.x.x, DNS 172.26.0.1) rồi ghim lại + thêm 10.99.99.2 (Ubuntu/WSL cần thế mới vào được server BTC);
#   - đồng bộ giờ Windows với server BTC (như timesync.cmd), ghim tên server vào hosts, tắt ngủ khi cắm sạc.
# Chỉ khi BTC bắt đặt IP tay: ghi vào btc.txt (cùng thư mục) một dòng "IP/PREFIX GATEWAY [DNS]", vd 192.168.10.23/24 192.168.10.1
param([string]$Nic = "Ethernet", [string]$LanIp = "10.99.99.2", [int]$Wait = 15)
$ErrorActionPreference = "Stop"
$self = $MyInvocation.MyCommand.Path
$here = Split-Path -Parent $self
$btcPs = Join-Path $here "phu_lan_btc.ps1"
function Ips { @(Get-NetIPAddress -InterfaceAlias $Nic -AddressFamily IPv4 -ErrorAction SilentlyContinue | ForEach-Object IPAddress) }
function Other { @(Ips | Where-Object { $_ -ne $LanIp -and -not $_.StartsWith("169.254.") }) }
$a = Get-NetAdapter -Name $Nic -ErrorAction SilentlyContinue
if (-not $a) { "LOI: khong co card '$Nic'"; exit 1 }

$static = $null
$f = Join-Path $here "btc.txt"
if (Test-Path $f) { $static = Get-Content $f | Where-Object { $_.Trim() -and -not $_.Trim().StartsWith("#") -and $_.Trim() -ine "dhcp" } | Select-Object -First 1 }

# Ten server thi lay tu url.txt trong Ubuntu (doi url.txt la du: Ubuntu goi lai file nay qua task PROCON_SETUP_PHU)
$h = $null
try {
    $urlFile = "\\wsl.localhost\Ubuntu\home\huy\procon\hexudon-tt\url.txt"
    $url = (Get-Content $urlFile -ErrorAction Stop | Where-Object { $_.Trim() -and -not $_.Trim().StartsWith("#") } | Select-Object -First 1).Trim()
    $h = ([uri]$url).Host
} catch { "CANH BAO: chua doc duoc url.txt trong Ubuntu: $($_.Exception.Message)" }
$probe = if ($h -and $h -notmatch '^\d+\.\d+\.\d+\.\d+$') { $h } else { "procon26.vku.edu" }

function Coex { [bool]((netsh interface ipv4 show interface "$Nic") -match 'coexistence\s*:\s*enabled') }
# KHONG dung coexistence: da thu 09/12, Ubuntu (WSL NAT) gui goi bang IP 10.99.99.2 -> khong vao duoc server BTC.
# Nen: xin IP qua DHCP cua BTC (lease moi) roi ghim lai thanh tinh + them 10.99.99.2 (cach da chay on).
$coex = $false
# XIN_DHCP.bat dat co xin_dhcp.flag: bo IP dang ghim, xin lai DHCP cua BTC ngay (chu dong)
# Co nam ngoai OneDrive (Desktop dong bo OneDrive: xoa file co the hong) va chi tinh khi moi dat < 2 phut,
# de co sot lai khong bao gio lam doi IP giua tran.
$flag = "C:\Users\Public\procon_xin_dhcp.flag"
$force = (Test-Path $flag) -and ((Get-Date) - (Get-Item $flag).LastWriteTime).TotalSeconds -lt 120
Remove-Item $flag -Force -ErrorAction SilentlyContinue
if ($force) { "XIN_DHCP: bo IP dang ghim, xin lai DHCP cua BTC" }
netsh interface ipv4 set interface "$Nic" dhcpstaticipcoexistence=disabled 2>$null | Out-Null
if ($static -and $a.Status -eq "Up" -and (Other).Count -eq 0) {
    $p = $static.Trim() -split '\s+'; $ip, $pre = $p[0] -split '/'; if (-not $pre) { $pre = 24 }
    $args2 = @{ Nic = $Nic; LanIp = $LanIp; BtcIp = $ip; Prefix = [int]$pre }
    if ($p.Count -ge 2) { $args2.Gateway = $p[1] }; if ($p.Count -ge 3) { $args2.Dns = $p[2] }
    "IP BTC dat tay theo btc.txt: $static"
    & $btcPs @args2 | Out-Null
} elseif ($coex) {
    if ((Get-NetIPInterface -InterfaceAlias $Nic -AddressFamily IPv4).Dhcp -ne "Enabled") {
        "Chuyen card $Nic ve DHCP + DNS tu dong (dung huong dan BTC), van giu $LanIp cho KAI"
        netsh interface ipv4 set address name="$Nic" source=dhcp | Out-Null
    }
    netsh interface ipv4 set dnsservers name="$Nic" source=dhcp | Out-Null
    if ((Ips) -notcontains $LanIp) { netsh interface ipv4 add address name="$Nic" $LanIp 255.255.255.0 | Out-Null }
    if ($a.Status -ne "Up") { "CANH BAO: card $Nic chua cam day (trang thai $($a.Status)). Cam day vao hub: tu nhan IP BTC." }
    elseif ((Other).Count -eq 0) {
        "Cho DHCP cua BTC (toi da $Wait s) ..."
        for ($i = 0; $i -lt $Wait -and (Other).Count -eq 0; $i++) { Start-Sleep 1 }
        if ((Other).Count -eq 0) { "Chua co IP BTC (chua cam day BTC?). Van noi duoc KAI; cam day BTC vao hub la tu nhan IP." }
    }
} elseif ($a.Status -ne "Up") {
    "CANH BAO: card $Nic chua cam day (trang thai $($a.Status)). Cam day vao hub roi bam lai."
    if ((Ips) -notcontains $LanIp) { netsh interface ipv4 set address name="$Nic" static $LanIp 255.255.255.0 | Out-Null }
} else {
    # Windows cu khong co coexistence: xin DHCP roi ghim lai thanh tinh (cach cu)
    $gw = (Get-NetRoute -InterfaceAlias $Nic -DestinationPrefix 0.0.0.0/0 -ErrorAction SilentlyContinue | Select-Object -First 1).NextHop
    $isStatic = (Get-NetIPInterface -InterfaceAlias $Nic -AddressFamily IPv4).Dhcp -eq "Disabled"
    # khong co gateway (BTC 172.26.0.0/16): IP ghim chi giu neu DNS cua BTC con tra loi (doi phong/doi mang thi xin DHCP lai)
    $dns0 = @((Get-DnsClientServerAddress -InterfaceAlias $Nic -AddressFamily IPv4).ServerAddresses) | Select-Object -First 1
    $alive = if ($gw) { Test-Connection $gw -Count 2 -Quiet -ErrorAction SilentlyContinue }
             elseif ($dns0) {   # 3 lan: DNS cham mot nhip khong duoc lam doi IP giua tran
                 $okd = $false
                 for ($k = 0; $k -lt 3 -and -not $okd; $k++) {
                     $okd = [bool](Resolve-DnsName $probe -Server $dns0 -Type A -DnsOnly -QuickTimeout -ErrorAction SilentlyContinue)
                     if (-not $okd) { Start-Sleep 2 }
                 }
                 $okd }
             else { $false }
    $keep = (Other).Count -gt 0 -and $isStatic -and $alive -and -not $force
    if ($keep) {
        "Da co mang BTC: $((Other) -join ', '), giu nguyen"
        if ((Ips) -notcontains $LanIp) { netsh interface ipv4 add address name="$Nic" $LanIp 255.255.255.0 | Out-Null }
    } else {
        "Do mang BTC qua DHCP (toi da $(if ($force) { 30 } else { $Wait }) s) ..."
        & $btcPs -Nic $Nic -LanIp $LanIp -Wait $(if ($force) { 30 } else { $Wait }) | Select-Object -Last 1
    }
}
# Ubuntu (WSL, NAT) khong ra duoc dai 10.99.99.x khi card con IP BTC: Windows chuyen tiep cong 2222 -> KAI:22.
# Chi mo cho card ao cua WSL (khong mo cho mang BTC). may2_lan.sh tu dung duong nay khi khong vao thang duoc KAI.
# Chi sua khi thieu/sai: xoa roi tao lai cong 2222 se cat duong ham toi KAI dang chay giua tran.
Start-Service iphlpsvc -ErrorAction SilentlyContinue   # dich vu chay portproxy
$pp = (netsh interface portproxy show v4tov4) -join "`n"
if ($pp -notmatch '0\.0\.0\.0\s+2222\s+10\.99\.99\.1\s+22') {
    netsh interface portproxy delete v4tov4 listenport=2222 listenaddress=0.0.0.0 2>$null | Out-Null
    netsh interface portproxy add v4tov4 listenport=2222 listenaddress=0.0.0.0 connectport=22 connectaddress=10.99.99.1 | Out-Null
    "Tao lai chuyen tiep cong 2222 -> 10.99.99.1:22"
}
$rule = "PROCON WSL->KAI 2222"
$wslNic = (Get-NetAdapter | Where-Object Name -like "vEthernet (WSL*" | Select-Object -First 1).Name
$fr = Get-NetFirewallRule -DisplayName $rule -ErrorAction SilentlyContinue
$frNic = if ($fr) { ($fr | Get-NetFirewallInterfaceFilter).InterfaceAlias } else { $null }
if ($wslNic -and (-not $fr -or $frNic -ne $wslNic -or $fr.Enabled -ne "True")) {
    Remove-NetFirewallRule -DisplayName $rule -ErrorAction SilentlyContinue
    New-NetFirewallRule -DisplayName $rule -Direction Inbound -Protocol TCP -LocalPort 2222 -InterfaceAlias $wslNic -Action Allow -Profile Any | Out-Null
    "Tao lai luat firewall cong 2222 cho card $wslNic"
}
"Chuyen tiep WSL -> KAI: cong 2222 -> 10.99.99.1:22 (chi card $wslNic)"
# Ghim ten server thi (url.txt) vao file hosts cua Windows, hoi DNS cua BTC tren card Ethernet: Wi-Fi con bat thi Windows
# co the hoi nham DNS cua Wi-Fi (ten BTC khong co) -> client chap chon HTTP 000. Ubuntu (WSL) hoi DNS qua Windows nen an theo.
try {
    if (-not $h) { throw "khong co ten server (url.txt)" }
    $hostsFile = "$env:WINDIR\System32\drivers\etc\hosts"
    $lines = @(Get-Content $hostsFile -ErrorAction SilentlyContinue | Where-Object { $_ -notmatch '#\s*PROCON-BTC\s*$' })
    $dns = @((Get-DnsClientServerAddress -InterfaceAlias $Nic -AddressFamily IPv4).ServerAddresses) | Select-Object -First 1
    $ip = $null
    if ($h -match '^\d+\.\d+\.\d+\.\d+$') { "Server thi la IP ($h): khong can ghim ten" }
    elseif ($dns) {
        $ip = (Resolve-DnsName $h -Server $dns -Type A -DnsOnly -ErrorAction SilentlyContinue | Where-Object IPAddress | Select-Object -First 1).IPAddress
        if ($ip) { $lines += "$ip`t$h`t# PROCON-BTC"; "Ghim ten server thi: $h -> $ip (DNS BTC $dns)" }
        else { "CANH BAO: DNS BTC $dns khong tra loi ten $h" }
    } else { "Chua co DNS BTC tren ${Nic}: khong ghim ten $h" }
    Set-Content -Path $hostsFile -Value $lines -Encoding ASCII
    ipconfig /flushdns | Out-Null
} catch { "CANH BAO: khong ghim duoc ten server thi: $($_.Exception.Message)" }
# Dong bo gio voi server BTC (giong timesync.cmd cua BTC): client tinh han nop theo gio may, lech la mat thoi gian.
try {
    $ts = if ($h) { $h } else { "procon26.vku.edu" }
    $w = "HKLM\SYSTEM\CurrentControlSet\Services\W32Time"
    sc.exe config w32time start= auto | Out-Null
    reg.exe add "$w\Config" /v MaxPosPhaseCorrection /t REG_DWORD /d 0xFFFFFFFF /f | Out-Null
    reg.exe add "$w\Config" /v MaxNegPhaseCorrection /t REG_DWORD /d 0xFFFFFFFF /f | Out-Null
    # lệch < MaxAllowedPhaseOffset (mặc định 1 s) thì Windows chỉnh rất chậm (đo 09/12: kẹt -0.37 s); = 0 thì đặt giờ ngay mỗi lần đồng bộ
    reg.exe add "$w\Config" /v MaxAllowedPhaseOffset /t REG_DWORD /d 0 /f | Out-Null
    reg.exe add "$w\TimeProviders\NtpClient" /v SpecialPollInterval /t REG_DWORD /d 300 /f | Out-Null
    Restart-Service w32time -Force -ErrorAction SilentlyContinue; Start-Service w32time -ErrorAction SilentlyContinue
    w32tm /config /manualpeerlist:"$ts,0x9" /syncfromflags:manual /reliable:no /update | Out-Null
    Restart-Service w32time -Force -ErrorAction SilentlyContinue
    $ok = $false
    for ($i = 0; $i -lt 5 -and -not $ok; $i++) { w32tm /resync /force | Out-Null; $ok = $LASTEXITCODE -eq 0; if (-not $ok) { Start-Sleep 2 } }
    $off = (w32tm /stripchart /computer:$ts /samples:1 /dataonly | Select-Object -Last 1)
    if ($ok) { "Dong bo gio voi ${ts}: OK, lech $off" } else { "CANH BAO: chua dong bo duoc gio voi $ts (chua co mang BTC?) $off" }
} catch { "CANH BAO: khong dong bo duoc gio: $($_.Exception.Message)" }
# Task admin PROCON_SETUP_PHU: chay lai file nay KHONG can bam Yes (khi dang nhap Windows, va khi Ubuntu goi:
# doi url.txt, cam day BTC sau khi bat may). Tao/cap nhat moi lan file nay chay voi quyen admin.
try {
    $tn = "PROCON_SETUP_PHU"
    $me = "$env:USERDOMAIN\$env:USERNAME"
    $log = Join-Path $here "setup_phu.log"
    $arg = "-NoProfile -ExecutionPolicy Bypass -WindowStyle Hidden -Command `"& '$self' *> '$log'`""
    $cur = Get-ScheduledTask -TaskName $tn -ErrorAction SilentlyContinue
    if (-not $cur -or $cur.Actions[0].Arguments -ne $arg) {
        $act = New-ScheduledTaskAction -Execute "powershell.exe" -Argument $arg
        $trg = New-ScheduledTaskTrigger -AtLogOn -User $me
        $pr = New-ScheduledTaskPrincipal -UserId $me -LogonType Interactive -RunLevel Highest
        $set = New-ScheduledTaskSettingsSet -AllowStartIfOnBatteries -DontStopIfGoingOnBatteries `
            -ExecutionTimeLimit (New-TimeSpan -Minutes 5) -MultipleInstances IgnoreNew
        Register-ScheduledTask -TaskName $tn -Action $act -Trigger $trg -Principal $pr -Settings $set -Force | Out-Null
        "Da tao task $tn (tu chay khi dang nhap; Ubuntu goi lai khi doi url / cam day BTC; khong can bam Yes)"
    }
} catch { "CANH BAO: khong tao duoc task PROCON_SETUP_PHU: $($_.Exception.Message)" }
# Khong cho Phu tu ngu khi cam sac (dang thi ma ngu la mat bai)
powercfg /change standby-timeout-ac 0 | Out-Null; powercfg /change hibernate-timeout-ac 0 | Out-Null
Start-Sleep 1
$o = Other
"Phu: $Nic = $((Ips) -join ', ')" + $(if ($o.Count) { "   -> CO mang BTC ($($o -join ', '))" } else { "   -> chi LAN voi KAI (chua co mang BTC)" })
