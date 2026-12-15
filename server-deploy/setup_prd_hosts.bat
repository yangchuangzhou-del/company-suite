@echo off
chcp 65001 >nul
title 云端 PRD 域名一键配置 Hosts 工具
setlocal EnableDelayedExpansion

:: 自动请求管理员权限 (UAC)
net session >nul 2>&1
if %errorlevel% neq 0 (
    echo [提示] 正在请求管理员权限以更新系统 hosts 与 DNS 缓存...
    if "%~1"=="" (
        powershell -NoProfile -Command "Start-Process -FilePath '%~f0' -Verb RunAs"
    ) else (
        powershell -NoProfile -Command "Start-Process -FilePath '%~f0' -ArgumentList @('%~1','%~2','%~3','%~4') -Verb RunAs"
    )
    exit /b
)

set "ACTION=APPLY"
set "SERVER_IP=%~1"
set "CS_DOMAIN=%~2"
set "AE_DOMAIN=%~3"

if /I "%~1"=="--remove" set "ACTION=REMOVE"
if /I "%~1"=="remove" set "ACTION=REMOVE"

if "%ACTION%"=="REMOVE" goto DO_UPDATE

echo ==========================================================
echo   云端 PRD 独立域名一键配置 hosts 工具 (Windows)
echo ==========================================================
echo   用法: setup_prd_hosts.bat [云端IP] [Suite域名] [AE域名]
echo   清理: setup_prd_hosts.bat --remove
echo ==========================================================
echo.

if "%SERVER_IP%"=="" (
    set /p SERVER_IP=请输入云端服务器公网/内网 IP (例如 47.100.1.2): 
)
if "%SERVER_IP%"=="" (
    echo [错误] 未输入服务器 IP，已取消。
    pause
    exit /b 1
)

if "%CS_DOMAIN%"=="" (
    set /p CS_DOMAIN=请输入 CompanySuite PRD 域名 [默认 prd-suite.example.com]: 
)
if "%CS_DOMAIN%"=="" set "CS_DOMAIN=prd-suite.example.com"

if "%AE_DOMAIN%"=="" (
    set /p AE_DOMAIN=请输入 AliExpress PRD 域名 [默认 prd-ae.example.com]: 
)
if "%AE_DOMAIN%"=="" set "AE_DOMAIN=prd-ae.example.com"

:DO_UPDATE
powershell -NoProfile -ExecutionPolicy Bypass -Command ^
  "$hostsPath = \"$env:SystemRoot\System32\drivers\etc\hosts\"; " ^
  "$beginMark = '# >>> CompanySuite/AliExpress PRD >>>'; " ^
  "$endMark   = '# <<< CompanySuite/AliExpress PRD <<<'; " ^
  "$raw = Get-Content $hostsPath -Raw -Encoding UTF8 -ErrorAction SilentlyContinue; " ^
  "if ($null -eq $raw) { $raw = '' }; " ^
  "$pattern = '(?ms)\r?\n?' + [regex]::Escape($beginMark) + '.*?' + [regex]::Escape($endMark) + '\r?\n?'; " ^
  "$cleaned = [regex]::Replace($raw, $pattern, \"`r`n\"); " ^
  "$action = '%ACTION%'; " ^
  "if ($action -eq 'REMOVE') { " ^
  "  Set-Content -Path $hostsPath -Value $cleaned.TrimEnd() -Encoding Ascii; " ^
  "  ipconfig /flushdns | Out-Null; " ^
  "  Write-Host '[OK] 已清理 CompanySuite/AliExpress PRD hosts 映射并刷新 DNS'; " ^
  "} else { " ^
  "  $ip = '%SERVER_IP%'.Trim(); $cs = '%CS_DOMAIN%'.Trim(); $ae = '%AE_DOMAIN%'.Trim(); " ^
  "  $block = \"`r`n$beginMark`r`n$ip`t$cs`r`n$ip`t$ae`r`n$endMark`r`n\"; " ^
  "  Set-Content -Path $hostsPath -Value ($cleaned.TrimEnd() + $block) -Encoding Ascii; " ^
  "  $reg = 'HKCU:\Software\Microsoft\Windows\CurrentVersion\Internet Settings'; " ^
  "  $ov = (Get-ItemProperty $reg -Name ProxyOverride -ErrorAction SilentlyContinue).ProxyOverride; " ^
  "  if ($null -ne $ov) { " ^
  "    foreach ($d in @($cs, $ae)) { if ($ov -notmatch [regex]::Escape($d)) { $ov = $ov.TrimEnd(';') + ';' + $d } } " ^
  "    Set-ItemProperty -Path $reg -Name ProxyOverride -Value $ov; " ^
  "  } " ^
  "  ipconfig /flushdns | Out-Null; " ^
  "  Write-Host \"[OK] hosts 已绑定: $ip -> $cs , $ae\"; " ^
  "}"

echo.
if not "%ACTION%"=="REMOVE" (
    echo 配置完成！现在可直接访问（请确保云端服务与 HTTPS/80 端口已放行）：
    echo   * CompanySuite: https://%CS_DOMAIN%
    echo   * AliExpress:   https://%AE_DOMAIN%
)
echo.
pause
