param(
    [Parameter(Mandatory = $true, Position = 0)]
    [ValidateSet('setup', 'start', 'check', 'migrate', 'dev', 'snapshots', 'smoke', 'stop')]
    [string]$Action,

    [ValidateSet('docker', 'native')]
    [string]$Database = 'docker'
)

$ErrorActionPreference = 'Stop'
$repo = (Resolve-Path (Join-Path $PSScriptRoot '..')).Path
Set-Location -LiteralPath $repo
$venvPython = Join-Path $repo '.venv\Scripts\python.exe'

function Import-ProjectEnv {
    $envPath = Join-Path $repo '.env'
    if (-not (Test-Path -LiteralPath $envPath) -and -not $env:BILLING_PASSWORD) {
        throw 'Missing .env. Run setup or copy .env.example to .env and edit it.'
    }
    if (Test-Path -LiteralPath $envPath) {
        foreach ($line in Get-Content -LiteralPath $envPath) {
            if ($line -match '^\s*([A-Za-z_][A-Za-z0-9_]*)\s*=\s*(.*)\s*$') {
                [Environment]::SetEnvironmentVariable($Matches[1], $Matches[2], 'Process')
            }
        }
    }
    $env:PYTHONPATH = Join-Path $repo 'src'
    $env:DBT_SEND_ANONYMOUS_USAGE_STATS = 'false'
}

switch ($Action) {
    'setup' {
        if (-not (Test-Path -LiteralPath (Join-Path $repo '.env'))) {
            Copy-Item -LiteralPath (Join-Path $repo '.env.example') -Destination (Join-Path $repo '.env')
            Write-Host 'Created .env with local development defaults. Edit it if needed.'
        }
        if (-not (Test-Path -LiteralPath (Join-Path $repo '.venv\Scripts\python.exe'))) {
            python -m venv (Join-Path $repo '.venv')
            if ($LASTEXITCODE -ne 0) { throw 'Could not create the virtual environment.' }
        }
        & $venvPython -m pip install -r (Join-Path $repo 'requirements.txt')
        if ($LASTEXITCODE -ne 0) { throw 'Dependency installation failed.' }
        Write-Host 'Setup complete. Docker PostgreSQL can be started with: .\scripts\quickstart.ps1 start'
    }
    'start' {
        Import-ProjectEnv
        if ($Database -ne 'docker') { throw 'start only applies to Docker PostgreSQL.' }
        docker compose --project-directory $repo --env-file (Join-Path $repo '.env') up -d --wait postgres
        if ($LASTEXITCODE -ne 0) { throw 'Docker PostgreSQL did not become healthy.' }
    }
    'check' {
        Import-ProjectEnv
        if (-not (Test-Path -LiteralPath $venvPython)) { throw 'Run setup first.' }
        & $venvPython (Join-Path $repo 'scripts\check_connection.py')
        if ($LASTEXITCODE -ne 0) { throw 'Connection check failed.' }
    }
    'migrate' {
        Import-ProjectEnv
        if (-not (Test-Path -LiteralPath $venvPython)) { throw 'Run setup first.' }
        & $venvPython (Join-Path $repo 'scripts\run_migrations.py')
        if ($LASTEXITCODE -ne 0) { throw 'Test database migrations failed.' }
    }
    'dev' {
        Import-ProjectEnv
        & $venvPython (Join-Path $repo 'scripts\run_migrations.py') --target dev
        if ($LASTEXITCODE -ne 0) { throw 'Development migration failed.' }
    }
    'snapshots' {
        Import-ProjectEnv
        & $venvPython (Join-Path $repo 'scripts\build_snapshots.py')
        if ($LASTEXITCODE -ne 0) { throw 'Fixture build failed.' }
    }
    'smoke' {
        Import-ProjectEnv
        if (-not (Test-Path -LiteralPath $venvPython)) { throw 'Run setup first.' }
        & $venvPython (Join-Path $repo 'scripts\check_connection.py') --test
        if ($LASTEXITCODE -ne 0) { throw 'Test database isolation check failed.' }
        & $venvPython (Join-Path $repo 'scripts\run_migrations.py')
        if ($LASTEXITCODE -ne 0) { throw 'Test database migration check failed.' }
        $env:REVENUEIQ_INTEGRATION = '1'
        & $venvPython -m pytest -q (Join-Path $repo 'tests')
        if ($LASTEXITCODE -ne 0) { throw 'Smoke test failed.' }
    }
    'stop' {
        if ($Database -ne 'docker') { Write-Host 'Native PostgreSQL is managed by its local installation.'; break }
        docker compose --project-directory $repo --env-file (Join-Path $repo '.env') stop postgres
        if ($LASTEXITCODE -ne 0) { throw 'Could not stop PostgreSQL.' }
    }
}
