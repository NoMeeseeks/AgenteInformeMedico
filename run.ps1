param(
    [switch]$CheckNotion,
    [switch]$Form,
    [ValidateSet("DEBUG", "INFO", "WARNING", "ERROR")]
    [string]$LogLevel = "INFO"
)

$uv = Get-Command uv -ErrorAction SilentlyContinue

if (-not $uv) {
    $wingetUv = Join-Path $env:LOCALAPPDATA "Microsoft\WinGet\Packages\astral-sh.uv_Microsoft.Winget.Source_8wekyb3d8bbwe\uv.exe"
    if (Test-Path $wingetUv) {
        $uvPath = $wingetUv
    } else {
        Write-Error "uv no esta instalado. Instala con: winget install --id astral-sh.uv -e --source winget"
        exit 1
    }
} else {
    $uvPath = $uv.Source
}

$arguments = @("run", "python", "-m", "app.main", "--log-level", $LogLevel)
if ($CheckNotion) {
    $arguments += "--check-notion"
}
if ($Form) {
    $arguments += "--form"
}

& $uvPath @arguments
