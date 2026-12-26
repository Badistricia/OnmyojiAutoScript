<#
.SYNOPSIS
    注册或卸载 Windows 任务计划程序，每日定时静默运行 OAS 一键每日批跑。
.EXAMPLE
    .\register_daily_schedule.ps1 -Time "08:30"
    .\register_daily_schedule.ps1 -Uninstall
#>
param(
    [string]$TaskName = "OAS_Daily_Batch_oas1",
    [string]$Time = "08:30",
    [string]$Config = "oas1",
    [switch]$Uninstall
)

$ErrorActionPreference = "Stop"
$RepoRoot = Split-Path -Parent $MyInvocation.MyCommand.Path
$CmdPath = Join-Path $RepoRoot "一键每日任务.cmd"

if ($Uninstall) {
    Unregister-ScheduledTask -TaskName $TaskName -Confirm:$false -ErrorAction SilentlyContinue
    Write-Host "[OK] 已卸载定时任务: $TaskName"
    exit 0
}

if (-not (Test-Path $CmdPath)) {
    throw "未找到入口脚本: $CmdPath"
}

$Action = New-ScheduledTaskAction -Execute "cmd.exe" -Argument "/c `"$CmdPath`" --config $Config" -WorkingDirectory $RepoRoot
$Trigger = New-ScheduledTaskTrigger -Daily -At $Time
$Settings = New-ScheduledTaskSettingsSet -AllowStartIfOnBatteries -DontStopIfGoingOnBatteries -StartWhenAvailable

Register-ScheduledTask -TaskName $TaskName -Action $Action -Trigger $Trigger -Settings $Settings -Force | Out-Null
Write-Host "[OK] 已注册每日定时任务 '$TaskName'，每天 $Time 执行 ($Config)"
