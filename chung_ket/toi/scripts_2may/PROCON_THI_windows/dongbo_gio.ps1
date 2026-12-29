# MAY PHU (admin): chi dong bo gio Windows voi server BTC ngay (khong dong vao card mang)
$w = "HKLM\SYSTEM\CurrentControlSet\Services\W32Time"
reg.exe add "$w\Config" /v MaxAllowedPhaseOffset /t REG_DWORD /d 0 /f | Out-Null
reg.exe add "$w\TimeProviders\NtpClient" /v SpecialPollInterval /t REG_DWORD /d 300 /f | Out-Null
w32tm /config /manualpeerlist:"procon26.vku.edu,0x9" /syncfromflags:manual /reliable:no /update | Out-Null
Restart-Service w32time -Force
Start-Sleep 2
for ($i = 0; $i -lt 3; $i++) { w32tm /resync /force; Start-Sleep 2 }
w32tm /stripchart /computer:procon26.vku.edu /samples:3 /dataonly
