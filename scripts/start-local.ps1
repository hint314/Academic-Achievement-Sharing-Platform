param([switch]$NoWeb)
$ErrorActionPreference = 'Stop'
$projectRoot = Split-Path $PSScriptRoot -Parent
$runtime = Join-Path $projectRoot 'runtime'
$python = Join-Path $projectRoot '.venv/Scripts/python.exe'
$mysqlBin = if ($env:AASP_MYSQL_BIN) { $env:AASP_MYSQL_BIN } else { 'C:/Program Files/MySQL/MySQL Server 8.0/bin' }
function Test-LocalMySql {
    # Windows PowerShell 5.1 turns redirected native stderr into error records.
    # A stopped database is an expected result during this readiness check.
    $ErrorActionPreference = 'SilentlyContinue'
    & "$mysqlBin/mysqladmin.exe" --no-defaults --host=127.0.0.1 --port=33077 --user=root --connect-timeout=1 ping 2>$null | Out-Null
    return $LASTEXITCODE -eq 0
}
if (-not (Test-Path $python)) { throw 'Create .venv and install backend/requirements.txt first.' }
if (-not (Test-Path "$mysqlBin/mysqld.exe")) { throw 'Install MySQL 8.0.16+ or configure DATABASE_URL for an existing instance.' }
New-Item -ItemType Directory -Force $runtime | Out-Null
$envPath = Join-Path $projectRoot '.env'
$data = if ($env:AASP_MYSQL_DATA) { [IO.Path]::GetFullPath($env:AASP_MYSQL_DATA) } else { Join-Path $env:LOCALAPPDATA 'AASP/mysql' }
$newDatabase = -not (Test-Path -LiteralPath $data)
if (-not (Test-Path $envPath)) {
    if (-not $newDatabase) { throw '.env is missing for an existing local database. Restore its credentials.' }
    $rootPassword = [guid]::NewGuid().ToString('N')
    $appPassword = [guid]::NewGuid().ToString('N')
    @("DATABASE_URL=mysql+pymysql://aasp:$appPassword@127.0.0.1:33077/aasp_local?charset=utf8mb4", "AASP_LOCAL_ROOT_PASSWORD=$rootPassword", 'AASP_HTTP_PROXY=', 'OPENALEX_API_KEY=') | Set-Content -Encoding utf8 $envPath
}
$settings = @{}
Get-Content $envPath | ForEach-Object {
    if ($_ -match '^([A-Z_]+)=(.*)$') { $settings[$matches[1]] = $matches[2] }
}
if (-not $settings.ContainsKey('AASP_LOCAL_ROOT_PASSWORD')) { throw 'Use app.cli migrate and your own MySQL service for a custom .env.' }
if ($newDatabase) {
    New-Item -ItemType Directory -Path $data | Out-Null
    & "$mysqlBin/mysqld.exe" --no-defaults --initialize-insecure "--datadir=$data" --console
    if ($LASTEXITCODE -ne 0) { throw 'MySQL initialization failed. Inspect runtime logs.' }
}
$env:MYSQL_PWD = $settings['AASP_LOCAL_ROOT_PASSWORD']
if ($newDatabase) { $env:MYSQL_PWD = '' }
if (-not (Test-LocalMySql)) {
    $arguments = @('--no-defaults', ('--datadir="' + $data + '"'), '--port=33077', '--bind-address=127.0.0.1', '--mysqlx=OFF', '--console')
    $process = Start-Process "$mysqlBin/mysqld.exe" -ArgumentList $arguments -WindowStyle Hidden -PassThru -RedirectStandardError "$runtime/mysql.log"
    $process.Id | Set-Content "$runtime/mysql.pid"
    $ready = $false
    for ($i = 0; $i -lt 40; $i++) {
        Start-Sleep -Milliseconds 250
        if (Test-LocalMySql) { $ready = $true; break }
    }
    if (-not $ready) { throw 'Local MySQL failed to start. See runtime/mysql.log.' }
}
if ($newDatabase) {
    $actualData = & "$mysqlBin/mysql.exe" --no-defaults --host=127.0.0.1 --port=33077 --user=root --batch --skip-column-names -e 'SELECT @@datadir'
    if ($LASTEXITCODE -ne 0 -or [IO.Path]::GetFullPath($actualData.Trim()).TrimEnd('\','/') -ne [IO.Path]::GetFullPath($data).TrimEnd('\','/')) { throw 'Port 33077 belongs to another database instance.' }
    $appPassword = ([uri]($settings['DATABASE_URL'] -replace '^mysql\+pymysql:', 'mysql:')).UserInfo.Split(':')[1]
    $rootPassword = $settings['AASP_LOCAL_ROOT_PASSWORD']
    "ALTER USER 'root'@'localhost' IDENTIFIED BY '$rootPassword'; CREATE DATABASE aasp_local CHARACTER SET utf8mb4 COLLATE utf8mb4_0900_ai_ci; CREATE USER 'aasp'@'127.0.0.1' IDENTIFIED BY '$appPassword'; GRANT ALL ON aasp_local.* TO 'aasp'@'127.0.0.1';" | & "$mysqlBin/mysql.exe" --no-defaults --host=127.0.0.1 --port=33077 --user=root
    if ($LASTEXITCODE -ne 0) { throw 'Local database provisioning failed.' }
}
Remove-Item Env:MYSQL_PWD -ErrorAction SilentlyContinue
Push-Location "$projectRoot/backend"
try {
    & $python -m app.cli migrate
    if ($LASTEXITCODE -ne 0) { throw 'Migration failed.' }
    if (-not $NoWeb) {
        $apiRunning = $false
        $uiRunning = $false
        if (Test-Path "$runtime/api.pid") {
            $existing = Get-CimInstance Win32_Process -Filter "ProcessId=$([int](Get-Content "$runtime/api.pid"))" -ErrorAction SilentlyContinue
            $apiRunning = $existing -and $existing.ExecutablePath -eq "$projectRoot\.venv\Scripts\python.exe"
        }
        if (Test-Path "$runtime/ui.pid") {
            $existing = Get-CimInstance Win32_Process -Filter "ProcessId=$([int](Get-Content "$runtime/ui.pid"))" -ErrorAction SilentlyContinue
            $uiRunning = $existing -and $existing.Name -eq 'cmd.exe' -and $existing.CommandLine.Contains($projectRoot)
        }
        if (-not $apiRunning) {
            $api = Start-Process $python -ArgumentList @('-m', 'uvicorn', 'app.main:app', '--host', '127.0.0.1', '--port', '8000') -WorkingDirectory "$projectRoot/backend" -WindowStyle Hidden -PassThru -RedirectStandardOutput "$runtime/api.log" -RedirectStandardError "$runtime/api-error.log"
            $api.Id | Set-Content "$runtime/api.pid"
        }
        if (-not $uiRunning) {
            $frontendPath = Join-Path $projectRoot 'frontend'
            $ui = Start-Process 'cmd.exe' -ArgumentList @('/c', ('npm.cmd --prefix "' + $frontendPath + '" run dev')) -WorkingDirectory $frontendPath -WindowStyle Hidden -PassThru -RedirectStandardOutput "$runtime/ui.log" -RedirectStandardError "$runtime/ui-error.log"
            $ui.Id | Set-Content "$runtime/ui.pid"
        }
        Write-Output 'Frontend http://127.0.0.1:5173 | API docs http://127.0.0.1:8000/docs'
    }
} finally { Pop-Location }
