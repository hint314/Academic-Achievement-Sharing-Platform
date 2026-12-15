$ErrorActionPreference = 'Stop'
$projectRoot = Split-Path $PSScriptRoot -Parent
$runtime = Join-Path $projectRoot 'runtime'
foreach ($name in @('ui', 'api')) {
    $path = Join-Path $runtime "$name.pid"
    if (-not (Test-Path -LiteralPath $path)) { continue }
    $processId = [int](Get-Content -LiteralPath $path)
    $process = Get-CimInstance Win32_Process -Filter "ProcessId=$processId" -ErrorAction SilentlyContinue
    if ($process) {
        $expected = $name -eq 'api' -and $process.ExecutablePath -eq "$projectRoot\.venv\Scripts\python.exe"
        if ($name -eq 'ui') { $expected = $process.Name -eq 'cmd.exe' -and $process.CommandLine.Contains($projectRoot) -and $process.CommandLine -match 'npm.cmd' }
        if (-not $expected) { throw "Saved $name PID belongs to another process. Inspect it manually." }
        & taskkill.exe /PID $processId /T /F | Out-Null
    }
    Remove-Item -LiteralPath $path
}
$settings = @{}
Get-Content (Join-Path $projectRoot '.env') | ForEach-Object {
    if ($_ -match '^([A-Z_]+)=(.*)$') { $settings[$matches[1]] = $matches[2] }
}
$mysql = if ($env:AASP_MYSQL_BIN) { $env:AASP_MYSQL_BIN } else { 'C:/Program Files/MySQL/MySQL Server 8.0/bin' }
function Get-LocalMySqlDataDirectory {
    # A stopped database is expected when stop-local is called again.
    $ErrorActionPreference = 'SilentlyContinue'
    $directory = & "$mysql/mysql.exe" --no-defaults --host=127.0.0.1 --port=33077 --user=root --connect-timeout=1 --batch --skip-column-names -e 'SELECT @@datadir' 2>$null
    if ($LASTEXITCODE -eq 0) { return $directory }
    return $null
}
$env:MYSQL_PWD = $settings['AASP_LOCAL_ROOT_PASSWORD']
try {
    $directory = Get-LocalMySqlDataDirectory
    if ($directory) {
        $expected = if ($env:AASP_MYSQL_DATA) { [IO.Path]::GetFullPath($env:AASP_MYSQL_DATA) } else { Join-Path $env:LOCALAPPDATA 'AASP/mysql' }
        if ([IO.Path]::GetFullPath($directory.Trim()).TrimEnd('\','/') -ne [IO.Path]::GetFullPath($expected).TrimEnd('\','/')) { throw 'Another MySQL instance occupies port 33077.' }
        & "$mysql/mysqladmin.exe" --no-defaults --host=127.0.0.1 --port=33077 --user=root shutdown
        if ($LASTEXITCODE -ne 0) { throw 'MySQL shutdown failed.' }
    }
} finally { Remove-Item Env:MYSQL_PWD -ErrorAction SilentlyContinue }
Write-Output 'Local AASP services stopped. Data is retained.'
