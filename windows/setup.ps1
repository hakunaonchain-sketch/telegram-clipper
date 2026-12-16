# ClipCut setup for Windows: Python, ffmpeg, deno, the bot's packages, your keys (.env) and auto-start at login.
$ErrorActionPreference = "Stop"
$ProgressPreference = "SilentlyContinue"
[Net.ServicePointManager]::SecurityProtocol = [Net.SecurityProtocolType]::Tls12
$Root = Split-Path -Parent $PSScriptRoot
Set-Location $Root
$Tools = Join-Path $Root "tools"
New-Item -ItemType Directory -Force -Path $Tools | Out-Null

function Say($t) { Write-Host ""; Write-Host "== $t" -ForegroundColor Cyan }
function Have($cmd) { return [bool](Get-Command $cmd -ErrorAction SilentlyContinue) }
function Refresh-Path { $env:Path = [Environment]::GetEnvironmentVariable("Path", "Machine") + ";" + [Environment]::GetEnvironmentVariable("Path", "User") }
function Winget-Install($id) {
  if (-not (Have "winget")) { return $false }
  try { winget install -e --id $id --scope user --accept-package-agreements --accept-source-agreements --silent | Out-Host } catch { }
  try { winget install -e --id $id --accept-package-agreements --accept-source-agreements --silent | Out-Host } catch { }
  Refresh-Path; return $true
}
function Find-Python {
  foreach ($c in @(@("py", "-3.12"), @("py", "-3"), @("python"))) {
    try {
      $exe = $c[0]; $a = @($c | Select-Object -Skip 1)
      $v = & $exe @a -c "import sys; print('%d.%d' % sys.version_info[:2])" 2>$null
      if ($LASTEXITCODE -eq 0 -and "$v" -match "^3\.(1[0-3])$") { return [pscustomobject]@{ Exe = $exe; Args = $a } }
    } catch { }
  }
  return $null
}

Write-Host "ClipCut setup. This takes about 5-10 minutes. Keep this window open." -ForegroundColor Green

# 1. Python 3.12
Say "1/6 Python"
$py = Find-Python
if (-not $py) {
  Write-Host "Installing Python 3.12 with winget..."
  Winget-Install "Python.Python.3.12" | Out-Null
  $py = Find-Python
}
if (-not $py) {
  Write-Host "winget didn't work, downloading Python from python.org..."
  $inst = Join-Path $env:TEMP "python-3.12.10-amd64.exe"
  Invoke-WebRequest "https://www.python.org/ftp/python/3.12.10/python-3.12.10-amd64.exe" -OutFile $inst
  Start-Process $inst -ArgumentList "/quiet InstallAllUsers=0 PrependPath=1 Include_launcher=1" -Wait
  Refresh-Path; $py = Find-Python
}
if (-not $py) { throw "Python could not be installed. Install Python 3.12 from python.org (tick 'Add python.exe to PATH'), then run setup.bat again." }
Write-Host "Python OK"

# 2. ffmpeg (video editing)
Say "2/6 ffmpeg"
if (-not (Have "ffmpeg") -and -not (Test-Path "$Tools\ffmpeg\bin\ffmpeg.exe")) {
  Write-Host "Installing ffmpeg with winget..."
  Winget-Install "Gyan.FFmpeg" | Out-Null
}
if (-not (Have "ffmpeg") -and -not (Test-Path "$Tools\ffmpeg\bin\ffmpeg.exe")) {
  Write-Host "winget didn't work, downloading ffmpeg from gyan.dev..."
  $zip = Join-Path $env:TEMP "ffmpeg.zip"
  Invoke-WebRequest "https://www.gyan.dev/ffmpeg/builds/ffmpeg-release-essentials.zip" -OutFile $zip
  $tmp = Join-Path $env:TEMP "ffmpeg-unzip"; Remove-Item -Recurse -Force $tmp -ErrorAction SilentlyContinue
  Expand-Archive $zip -DestinationPath $tmp
  $inner = Get-ChildItem $tmp -Directory | Select-Object -First 1
  Remove-Item -Recurse -Force "$Tools\ffmpeg" -ErrorAction SilentlyContinue
  Move-Item $inner.FullName "$Tools\ffmpeg"
}
if (Test-Path "$Tools\ffmpeg\bin\ffmpeg.exe") { $env:Path = "$Tools\ffmpeg\bin;" + $env:Path }
if (-not (Have "ffmpeg")) { throw "ffmpeg could not be installed. Check your internet and run setup.bat again." }
Write-Host "ffmpeg OK"

# 3. deno (helps yt-dlp open YouTube links)
Say "3/6 deno (for YouTube links)"
if (-not (Have "deno")) { Winget-Install "DenoLand.Deno" | Out-Null }
if (-not (Have "deno") -and -not (Test-Path "$Tools\deno\deno.exe")) {
  try {
    $dz = Join-Path $env:TEMP "deno.zip"
    Invoke-WebRequest "https://github.com/denoland/deno/releases/latest/download/deno-x86_64-pc-windows-msvc.zip" -OutFile $dz
    New-Item -ItemType Directory -Force -Path "$Tools\deno" | Out-Null
    Expand-Archive $dz -DestinationPath "$Tools\deno" -Force
  } catch { Write-Host "deno skipped (optional). Some YouTube links may fail; Google Drive links still work." -ForegroundColor Yellow }
}
Write-Host "deno step done"

# 4. The bot's packages
Say "4/6 Bot packages"
if (-not (Test-Path ".venv\Scripts\python.exe")) {
  $pa = @($py.Args)
  & $py.Exe @pa -m venv .venv
}
& ".venv\Scripts\python.exe" -m pip install --upgrade pip --quiet
& ".venv\Scripts\python.exe" -m pip install -r requirements.txt "yt-dlp[default]" faster-whisper --quiet
if ($LASTEXITCODE -ne 0) { throw "Installing the bot's packages failed. Check your internet and run setup.bat again." }
Write-Host "Packages OK"

# 5. Keys (.env)
Say "5/6 Your keys"
$envFile = Join-Path $Root ".env"
$cur = @{}
if (Test-Path $envFile) { Get-Content $envFile | ForEach-Object { if ($_ -match "^\s*([A-Z_]+)\s*=\s*(.*)$") { $cur[$matches[1]] = $matches[2].Trim() } } }
function Ask($name, $help, $optional) {
  if ($cur[$name]) { $a = Read-Host "$name is already saved. Press Enter to keep it, or paste a new one"; if ($a) { $cur[$name] = $a.Trim() }; return }
  Write-Host $help -ForegroundColor Gray
  do { $a = Read-Host "Paste $name (right-click pastes) then Enter$(if ($optional) {' (or just Enter to skip)'})" } while (-not $a -and -not $optional)
  $cur[$name] = "$a".Trim()
}
Ask "TELEGRAM_BOT_TOKEN" "From @BotFather in Telegram: /mybots > your bot > API Token. Do NOT press 'Revoke'." $false
Ask "ALLOWED_USER_ID" "Your Telegram number ID (message @userinfobot to see it). Only this account can use the bot." $true
Ask "GROQ_API_KEY" "From console.groq.com/keys (Create API Key)." $false
Ask "GEMINI_API_KEY" "From aistudio.google.com/apikey (Create API key). Optional but recommended for long episodes." $true
$lines = @("# ClipCut keys. Keep this file private.")
foreach ($k in @("TELEGRAM_BOT_TOKEN", "ALLOWED_USER_ID", "GROQ_API_KEY", "GEMINI_API_KEY")) { $lines += "$k=$($cur[$k])" }
Set-Content -Path $envFile -Value $lines -Encoding ASCII
try {
  $me = Invoke-RestMethod "https://api.telegram.org/bot$($cur['TELEGRAM_BOT_TOKEN'])/getMe"
  Write-Host "Telegram token works: @$($me.result.username)" -ForegroundColor Green
} catch { Write-Host "Telegram did not accept that token. Run setup.bat again and paste it carefully." -ForegroundColor Red }

# 6. Start automatically when you log in
Say "6/6 Auto-start"
$startup = [Environment]::GetFolderPath("Startup")
$lnk = Join-Path $startup "ClipCut bot.lnk"
$sh = New-Object -ComObject WScript.Shell
$s = $sh.CreateShortcut($lnk)
$s.TargetPath = Join-Path $Root "start-clipcut.bat"
$s.WorkingDirectory = $Root
$s.WindowStyle = 7
$s.Save()
Write-Host "ClipCut will start by itself (minimised) every time you log in to Windows."

Write-Host ""
Write-Host "Setup finished." -ForegroundColor Green
$go = Read-Host "Start ClipCut now? (Y/n)"
if ($go -ne "n" -and $go -ne "N") { Start-Process (Join-Path $Root "start-clipcut.bat") -WorkingDirectory $Root }
