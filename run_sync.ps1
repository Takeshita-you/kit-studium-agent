# KIT ILIAS 课件同步 + INBOX 生成（任务计划 "KIT-Studium-Sync" 每天 17:00 运行）
# 手动运行：powershell -ExecutionPolicy Bypass -File "<安装目录>\run_sync.ps1"
# 密码在 Windows 凭据管理器（PFERD-KIT-ILIAS）；ILIAS 会话过期时窗口会提示输入 2FA 码，
# 10 分钟内没人输入就跳过当天 ILIAS 同步，并在 今日更新.md 里写明“需要 2FA，未同步”。不存储任何 TOTP 密钥。
# 只读下载：不报名、不加入、不提交；已有文件不会被删除，本地改动优先（on_conflict = local-first）。

$ErrorActionPreference = 'Continue'
$here = Split-Path -Parent $MyInvocation.MyCommand.Path
$data = if ($env:KIT_AGENT_DATA) { $env:KIT_AGENT_DATA } else { Join-Path $here 'data' }
$env:UV_CACHE_DIR = Join-Path $data 'cache\uv'
$env:PYTHONIOENCODING = 'utf-8'
$env:PYTHONUNBUFFERED = '1'
$py = Join-Path $here '.venv\Scripts\python.exe'
$logDir = Join-Path $data 'work\logs'
New-Item -ItemType Directory -Force $logDir | Out-Null
$log = Join-Path $logDir ((Get-Date -Format 'yyyy-MM-dd') + '.log')
$flag = Join-Path $data 'work\tfa_timeout.flag'
function Write-Log($m) { "$(Get-Date -Format 'HH:mm:ss') $m" | Out-File -Append -Encoding utf8 $log; Write-Host $m -ForegroundColor Cyan }

Set-Location $here
$host.UI.RawUI.WindowTitle = 'KIT-Studium-Sync（如提示 TFA code，请输入 2FA 6 位码）'
Remove-Item $flag -ErrorAction SilentlyContinue
Write-Log "=== 开始同步 ==="

# 1) 若有 ILIAS 课程缺 ref_id，先读取课程列表
$missing = Select-String -Path (Join-Path $here 'courses.yaml') -Pattern '^\s*ref_id:\s*$'
if ($missing) {
    Write-Log "第 1 步：读取 ILIAS 课程列表"
    & $py pferd_run.py discover
    Write-Log "discover 退出码 $LASTEXITCODE"
}

# 2) 同步 ILIAS 课件（若上一步已因 2FA 超时放弃则跳过）
if (-not (Test-Path $flag)) {
    Write-Log "第 2 步：同步 ILIAS 课件"
    & $py pferd_run.py sync
    $pferdExit = $LASTEXITCODE
    Write-Log "PFERD 退出码 $pferdExit"
} else { $pferdExit = 3 }
if ($pferdExit -eq 3) { Write-Log "需要 2FA，10 分钟内未输入：今天跳过 ILIAS 同步" }

# 2b) 识别同一份资料的新版本：ILIAS 下载的旧版移到回收站（可还原）并让 PFERD 以后忽略；Nextcloud 共享目录只标记、不删除
Write-Log "第 2b 步：识别资料新版本"
& $py dedupe_versions.py 2>&1 | ForEach-Object { Write-Log $_ }

# 3) 生成 INBOX（Nextcloud 来源照常处理）
Write-Log "第 3 步：生成 INBOX"
& $py make_inbox.py 2>&1 | ForEach-Object { Write-Log $_ }

# 4) 更新每门课的 _course\INDEX.md（分层摘要：AI 先读 INDEX + MEMORY，再按需打开旧笔记的相关小节；
#    MEMORY.md 超过上限时把术语表原样移到 GLOSSARY.md，先备份）
Write-Log "第 4 步：更新 INDEX"
& $py build_index.py --no-reader 2>&1 | ForEach-Object { Write-Log $_ }

# 5) 更新离线笔记阅读页（data\outputs\course_notes.html，可在桌面建快捷方式指向它）；每日讲解任务写完笔记后运行 build_index.py 时会再更新一次
Write-Log "第 5 步：更新笔记阅读页"
& $py build_reader.py 2>&1 | ForEach-Object { Write-Log $_ }
Write-Log "=== 完成。汇总见 data\outputs ==="
if ($pferdExit -ne 0 -and $pferdExit -ne 3) { Write-Host "同步有报错（退出码 $pferdExit），请把上面的报错发给 Claude。" -ForegroundColor Yellow }
Start-Sleep -Seconds 15
