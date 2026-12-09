# 创建/更新每日任务 "KIT-Studium-Sync"：每天 17:00 运行 run_sync.ps1
# 仅在你登录时运行（交互式，2FA 提示会出现在可见窗口），不使用最高权限；错过时间后尽快补跑。
# 删除任务：Unregister-ScheduledTask -TaskName KIT-Studium-Sync -Confirm:$false

$action = New-ScheduledTaskAction -Execute 'powershell.exe' `
  -Argument ('-NoProfile -ExecutionPolicy Bypass -File "' + (Join-Path $PSScriptRoot 'run_sync.ps1') + '"') `
  -WorkingDirectory $PSScriptRoot
$trigger = New-ScheduledTaskTrigger -Daily -At 17:00
$settings = New-ScheduledTaskSettingsSet -StartWhenAvailable -AllowStartIfOnBatteries -DontStopIfGoingOnBatteries `
  -ExecutionTimeLimit (New-TimeSpan -Hours 2) -MultipleInstances IgnoreNew
$principal = New-ScheduledTaskPrincipal -UserId "$env:USERDOMAIN\$env:USERNAME" -LogonType Interactive -RunLevel Limited
Register-ScheduledTask -TaskName 'KIT-Studium-Sync' -Action $action -Trigger $trigger -Settings $settings `
  -Principal $principal -Description 'KIT ILIAS 课件同步 + INBOX' -Force | Out-Null
Get-ScheduledTask KIT-Studium-Sync | Get-ScheduledTaskInfo | Select-Object TaskName, NextRunTime
Write-Host "任务已创建。" -ForegroundColor Green
