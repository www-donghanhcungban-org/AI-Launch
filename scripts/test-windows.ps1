# Requires PowerShell 7. This test starts only the local app server: no browser,
# WSL project, configured command, Desktop shortcut or real user config is opened.
[CmdletBinding()]
param(
    [string] $Executable = (Join-Path $PSScriptRoot '..\dist\windows\AILaunch.App.exe')
)

Set-StrictMode -Version Latest
$ErrorActionPreference = 'Stop'
if (-not $IsWindows) { throw 'This integration test must run on Windows.' }

$executablePath = (Resolve-Path -LiteralPath $Executable).Path
$configDirectory = Join-Path ([IO.Path]::GetTempPath()) ('AI-Launch Smoke ' + [Guid]::NewGuid().ToString('N'))
[void] [IO.Directory]::CreateDirectory($configDirectory)
$sessionFile = Join-Path $configDirectory 'session.json'
$configFile = Join-Path $configDirectory 'config.json'
$script:appProcess = $null
$script:session = $null
$script:passed = 0

function Assert-Check {
    param([bool] $Condition, [string] $Name)
    if (-not $Condition) { throw "FAIL: $Name" }
    $script:passed++
    Write-Host "PASS: $Name"
}

function Start-TestApp {
    $script:session = $null
    $start = [Diagnostics.ProcessStartInfo]::new()
    $start.FileName = $executablePath
    $start.UseShellExecute = $false
    $start.CreateNoWindow = $true
    $start.ArgumentList.Add('--no-open')
    $start.ArgumentList.Add('--config-dir')
    $start.ArgumentList.Add($configDirectory)
    $script:appProcess = [Diagnostics.Process]::Start($start)
    $deadline = [DateTime]::UtcNow.AddSeconds(30)
    while ([DateTime]::UtcNow -lt $deadline) {
        if ($script:appProcess.HasExited) {
            throw "The app exited before becoming ready (exit $($script:appProcess.ExitCode))."
        }
        if (Test-Path -LiteralPath $sessionFile) {
            try {
                $candidate = Get-Content -LiteralPath $sessionFile -Raw -Encoding utf8 | ConvertFrom-Json
                $uri = [Uri] $candidate.url
                if ($uri.Scheme -eq 'http' -and $uri.Host -eq '127.0.0.1' -and $candidate.token.Length -eq 64) {
                    $script:session = $candidate
                    return
                }
            } catch {
                # The initial session file may still be completing its write.
            }
        }
        Start-Sleep -Milliseconds 100
    }
    throw 'The app did not create a valid loopback session within 30 seconds.'
}

function Invoke-TestRequest {
    param(
        [string] $Path,
        [string] $Method = 'GET',
        [object] $Body = $null,
        [int] $ExpectedStatus = 200,
        [string] $Token = $script:session.token,
        [string] $Origin = ''
    )
    $headers = @{ 'X-AILaunch-Token' = $Token }
    if ($Origin) { $headers['Origin'] = $Origin }
    $request = @{
        Uri = $script:session.url + $Path
        Method = $Method
        Headers = $headers
        TimeoutSec = 40
        NoProxy = $true
        SkipHttpErrorCheck = $true
    }
    if ($null -ne $Body) {
        $request['Body'] = [Text.Encoding]::UTF8.GetBytes(($Body | ConvertTo-Json -Depth 32 -Compress))
        $request['ContentType'] = 'application/json; charset=utf-8'
    }
    $response = Invoke-WebRequest @request
    if ([int] $response.StatusCode -ne $ExpectedStatus) {
        # Do not log session credentials or a complete configuration body.
        throw "Unexpected HTTP status for $Method ${Path}: expected $ExpectedStatus, received $($response.StatusCode)."
    }
    return $response
}

function Stop-TestApp {
    [void] (Invoke-TestRequest -Path '/api/quit' -Method POST -Body @{})
    if (-not $script:appProcess.WaitForExit(10000)) { throw 'The app did not shut down after /api/quit.' }
    if ($script:appProcess.ExitCode -ne 0) { throw "The app exited with code $($script:appProcess.ExitCode)." }
    $script:appProcess.Dispose()
    $script:appProcess = $null
    $script:session = $null
}

try {
    Start-TestApp
    $initial = (Invoke-TestRequest -Path '/api/state').Content | ConvertFrom-Json
    Assert-Check ($initial.config.version -eq 1 -and @($initial.config.projects).Count -eq 3 -and $initial.system.platform -eq 'windows') 'default configuration loads in the Windows app'

    $page = Invoke-TestRequest -Path '/'
    Assert-Check ($page.Content.Contains('AI-Launch') -and $page.Headers.ContainsKey('Content-Security-Policy')) 'embedded UI assets are served with security headers'

    [void] (Invoke-TestRequest -Path '/api/state' -Token 'not-a-valid-session' -ExpectedStatus 401)
    Assert-Check $true 'API rejects an invalid session token'
    [void] (Invoke-TestRequest -Path '/api/heartbeat' -Method POST -Body @{} -Origin 'https://example.invalid' -ExpectedStatus 403)
    Assert-Check $true 'API rejects a foreign origin'

    $config = $initial.config
    $sample = [pscustomobject] @{
        id = 'ci-unicode-project'
        name = 'Dự án kiểm tra'
        description = 'Configuration round trip with Unicode and quotes'
        path = '~/projects/Dự án ''A'' $(printf literal)'
        distro = ''
        color = '#a8f0c6'
        icon = 'terminal'
        favorite = $true
        commands = @([pscustomobject] @{
            id = 'ci-command'
            label = 'Custom command'
            command = "printf '%s\n' 'xin chào'`nprintf '%s\n' 'second line'"
        })
        defaultCommandId = 'ci-command'
        lastOpened = ''
    }
    $config.projects = @($config.projects) + $sample
    [void] (Invoke-TestRequest -Path '/api/config' -Method POST -Body $config)
    $saved = (Invoke-TestRequest -Path '/api/state').Content | ConvertFrom-Json
    $savedSample = @($saved.config.projects | Where-Object id -eq 'ci-unicode-project')
    Assert-Check ($savedSample.Count -eq 1 -and $savedSample[0].path -ceq $sample.path -and $savedSample[0].commands[0].command -ceq $sample.commands[0].command) 'configuration preserves Unicode, quotes and multiline commands'

    $backup = Get-Content -LiteralPath (Join-Path $configDirectory 'config.backup.json') -Raw -Encoding utf8 | ConvertFrom-Json
    Assert-Check (@($backup.projects).Count -eq 3) 'saving preserves the previous configuration backup'
    $validHash = (Get-FileHash -LiteralPath $configFile -Algorithm SHA256).Hash
    $invalid = $config | ConvertTo-Json -Depth 32 | ConvertFrom-Json
    $invalid.projects[0].path = 'relative/path'
    [void] (Invoke-TestRequest -Path '/api/config' -Method POST -Body $invalid -ExpectedStatus 400)
    Assert-Check ((Get-FileHash -LiteralPath $configFile -Algorithm SHA256).Hash -ceq $validHash) 'invalid configuration cannot overwrite saved data'

    $preview = (Invoke-TestRequest -Path '/api/preview' -Method POST -Body @{ projectId = $sample.id; commandId = 'ci-command' }).Content | ConvertFrom-Json
    Assert-Check ($preview.display.Contains('wsl.exe') -and $preview.script.Contains('base64') -and $preview.script.Contains('builtin cd')) 'command preview is generated without executing the configured command'
    $exported = (Invoke-TestRequest -Path '/api/export').Content | ConvertFrom-Json
    Assert-Check (@($exported.projects).Count -eq 4) 'export includes the saved projects'

    Stop-TestApp
    Assert-Check (-not (Test-Path -LiteralPath $sessionFile)) 'normal shutdown removes the session file'
    Start-TestApp
    $reloaded = (Invoke-TestRequest -Path '/api/state').Content | ConvertFrom-Json
    $restored = @($reloaded.config.projects | Where-Object id -eq 'ci-unicode-project')
    Assert-Check ($restored.Count -eq 1 -and $restored[0].path -ceq $sample.path -and $restored[0].commands[0].command -ceq $sample.commands[0].command) 'configuration persists across a real process restart'
    Stop-TestApp
    Write-Host "Windows smoke checks passed: $script:passed. No project command or browser was launched."
} finally {
    if ($null -ne $script:appProcess) {
        if (-not $script:appProcess.HasExited) {
            # Only terminate the child created by this test, never another app.
            $script:appProcess.Kill()
            [void] $script:appProcess.WaitForExit(5000)
        }
        $script:appProcess.Dispose()
    }
    Remove-Item -LiteralPath $configDirectory -Recurse -Force -ErrorAction SilentlyContinue
}
