# Requires PowerShell 7. This test starts only the local app server: no browser,
# WSL project, configured command, Desktop shortcut or real user config is opened.
[CmdletBinding()]
param(
    [string] $Executable = (Join-Path $PSScriptRoot '..\dist\windows\AILaunch.App.exe'),
    [switch] $Portable
)

Set-StrictMode -Version Latest
$ErrorActionPreference = 'Stop'
if (-not $IsWindows) { throw 'This integration test must run on Windows.' }

$executablePath = (Resolve-Path -LiteralPath $Executable).Path
$configDirectory = Join-Path ([IO.Path]::GetTempPath()) ('AI-Launch Smoke ' + [Guid]::NewGuid().ToString('N'))
[void] [IO.Directory]::CreateDirectory($configDirectory)
$sessionFile = Join-Path $configDirectory 'session.json'
$configFile = Join-Path $configDirectory 'config.json'
$portableLocalData = Join-Path $configDirectory 'LocalAppData'
$portableAppRoot = (Join-Path $portableLocalData 'AI-Launch') + '\'
$script:appProcess = $null
$script:launcherProcess = $null
$script:runtimePath = $null
$script:session = $null
$script:passed = 0

function Assert-Check {
    param([bool] $Condition, [string] $Name)
    if (-not $Condition) { throw "FAIL: $Name" }
    $script:passed++
    Write-Host "PASS: $Name"
}

function Find-PortableApp {
    if ($null -eq $script:launcherProcess) { return $null }
    $launchProcessID = $script:launcherProcess.Id
    # Require the actual bootstrap parent PID, our private extraction directory,
    # and the unique test configuration path before following a child process.
    $children = Get-CimInstance -ClassName Win32_Process -Filter "Name = 'AILaunch.App.exe' AND ParentProcessId = $launchProcessID"
    foreach ($child in $children) {
        if ($child.ExecutablePath -and $child.CommandLine -and
            $child.ExecutablePath.StartsWith($portableAppRoot, [StringComparison]::OrdinalIgnoreCase) -and
            $child.CommandLine.Contains($configDirectory)) {
            $script:runtimePath = $child.ExecutablePath
            $backend = $null
            try {
                $backend = [Diagnostics.Process]::GetProcessById([int] $child.ProcessId)
                [void] $backend.Handle
                return $backend
            } catch {
                if ($null -ne $backend) { $backend.Dispose() }
            }
        }
    }
    return $null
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
    if ($Portable) {
        [void] [IO.Directory]::CreateDirectory($portableLocalData)
        $start.Environment['LOCALAPPDATA'] = $portableLocalData
        $script:launcherProcess = [Diagnostics.Process]::Start($start)
    } else {
        $script:appProcess = [Diagnostics.Process]::Start($start)
    }
    $startupTimeout = if ($Portable) { 90 } else { 30 }
    $deadline = [DateTime]::UtcNow.AddSeconds($startupTimeout)
    while ([DateTime]::UtcNow -lt $deadline) {
        $startedProcess = if ($Portable) { $script:launcherProcess } else { $script:appProcess }
        if ($startedProcess.HasExited -and (-not $Portable -or $startedProcess.ExitCode -ne 0)) {
            throw "The app exited before becoming ready (exit $($startedProcess.ExitCode))."
        }
        if (Test-Path -LiteralPath $sessionFile) {
            try {
                $candidate = Get-Content -LiteralPath $sessionFile -Raw -Encoding utf8 | ConvertFrom-Json
                $uri = [Uri] $candidate.url
                if ($uri.Scheme -eq 'http' -and $uri.Host -eq '127.0.0.1' -and $candidate.token.Length -eq 64) {
                    if ($Portable) {
                        $script:appProcess = Find-PortableApp
                        if ($null -eq $script:appProcess) { Start-Sleep -Milliseconds 100; continue }
                    }
                    $script:session = $candidate
                    return
                }
            } catch {
                # The initial session file may still be completing its write.
            }
        }
        Start-Sleep -Milliseconds 100
    }
    throw 'The app did not create a valid loopback session before the startup deadline.'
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
    if ($null -ne $script:launcherProcess) {
        if (-not $script:launcherProcess.WaitForExit(5000) -or $script:launcherProcess.ExitCode -ne 0) {
            throw 'The portable bootstrap did not exit successfully.'
        }
        $script:launcherProcess.Dispose()
        $script:launcherProcess = $null
    }
    $script:session = $null
}

try {
    if ($Portable) {
        Write-Host ('Portable EXE SHA256: ' + (Get-FileHash -LiteralPath $executablePath -Algorithm SHA256).Hash)
    }
    Start-TestApp
    $initial = (Invoke-TestRequest -Path '/api/state').Content | ConvertFrom-Json
    Assert-Check ($initial.config.version -eq 1 -and @($initial.config.projects).Count -eq 3 -and $initial.config.settings.theme -ceq 'dark' -and $initial.system.platform -eq 'windows') 'default configuration and Mint theme load in the Windows app'
    if ($Portable) {
        $firstRuntimePath = $script:runtimePath
        $payloadDirectory = Split-Path -Parent $firstRuntimePath
        $buildLog = Join-Path $payloadDirectory 'build.log'
        Assert-Check ((Test-Path -LiteralPath $buildLog) -and (Test-Path -LiteralPath (Join-Path $payloadDirectory 'backend\Program.cs')) -and (Test-Path -LiteralPath (Join-Path $payloadDirectory 'ui\app.js'))) 'downloadable EXE extracts and compiles a working app into an isolated fresh cache'
        $firstRuntimeWrite = [IO.File]::GetLastWriteTimeUtc($firstRuntimePath).Ticks
        $firstBuildLogWrite = [IO.File]::GetLastWriteTimeUtc($buildLog).Ticks
    }

    $page = Invoke-TestRequest -Path '/'
    Assert-Check ($page.Content.Contains('AI-Launch') -and $page.Headers.ContainsKey('Content-Security-Policy')) 'embedded UI assets are served with security headers'

    [void] (Invoke-TestRequest -Path '/api/state' -Token 'not-a-valid-session' -ExpectedStatus 401)
    Assert-Check $true 'API rejects an invalid session token'
    [void] (Invoke-TestRequest -Path '/api/heartbeat' -Method POST -Body @{} -Origin 'https://example.invalid' -ExpectedStatus 403)
    Assert-Check $true 'API rejects a foreign origin'

    $cloneRequest = @{ url = 'https://example.invalid/team/repo.git'; path = '~/projects/../repo'; distro = '' }
    [void] (Invoke-TestRequest -Path '/api/clone' -Method POST -Body $cloneRequest -ExpectedStatus 400)
    $cloneRequest.path = '~/projects/repo'
    $cloneRequest.url = 'file:///tmp/repo'
    [void] (Invoke-TestRequest -Path '/api/clone' -Method POST -Body $cloneRequest -ExpectedStatus 400)
    $cloneRequest.url = 'https://user:example-test-secret@example.invalid/repo.git'
    $invalidClone = Invoke-TestRequest -Path '/api/clone' -Method POST -Body $cloneRequest -ExpectedStatus 400
    Assert-Check ($invalidClone.Content -notmatch 'example-test-secret') 'clone rejects traversal, local URLs and embedded credentials without exposing them'

    $legacy = $initial.config | ConvertTo-Json -Depth 32 | ConvertFrom-Json
    $legacy.settings.PSObject.Properties.Remove('theme')
    $legacy.settings.PSObject.Properties.Remove('defaultProjectPath')
    $legacySaved = (Invoke-TestRequest -Path '/api/config' -Method POST -Body $legacy).Content | ConvertFrom-Json
    Assert-Check ($legacySaved.config.settings.theme -ceq 'dark' -and $legacySaved.config.settings.defaultProjectPath -ceq '~') 'older configuration without a theme retains the Mint default'

    $config = $initial.config
    $config.settings.theme = 'sakura'
    $config.settings.defaultProjectPath = '/home/liend'
    $sample = [pscustomobject] @{
        id = 'ci-unicode-project'
        showOnLauncher = $false
        launcherMode = 'editor'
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
    Assert-Check ($savedSample.Count -eq 1 -and $savedSample[0].path -ceq $sample.path -and $savedSample[0].commands[0].command -ceq $sample.commands[0].command -and $saved.config.settings.theme -ceq 'sakura' -and $saved.config.settings.defaultProjectPath -ceq '/home/liend') 'configuration preserves Unicode, multiline commands and the selected theme'

    $backup = Get-Content -LiteralPath (Join-Path $configDirectory 'config.backup.json') -Raw -Encoding utf8 | ConvertFrom-Json
    Assert-Check (@($backup.projects).Count -eq 3) 'saving preserves the previous configuration backup'
    $validHash = (Get-FileHash -LiteralPath $configFile -Algorithm SHA256).Hash
    $invalid = $config | ConvertTo-Json -Depth 32 | ConvertFrom-Json
    $invalid.projects[0].path = 'relative/path'
    [void] (Invoke-TestRequest -Path '/api/config' -Method POST -Body $invalid -ExpectedStatus 400)
    Assert-Check ((Get-FileHash -LiteralPath $configFile -Algorithm SHA256).Hash -ceq $validHash) 'invalid configuration cannot overwrite saved data'
    $invalidRoot = $config | ConvertTo-Json -Depth 32 | ConvertFrom-Json
    $invalidRoot.settings.defaultProjectPath = 'relative/path'
    [void] (Invoke-TestRequest -Path '/api/config' -Method POST -Body $invalidRoot -ExpectedStatus 400)
    Assert-Check ((Get-FileHash -LiteralPath $configFile -Algorithm SHA256).Hash -ceq $validHash) 'invalid default project path cannot overwrite saved data'
    $unknownTheme = $config | ConvertTo-Json -Depth 32 | ConvertFrom-Json
    $unknownTheme.settings.theme = 'not-a-supported-theme'
    [void] (Invoke-TestRequest -Path '/api/config' -Method POST -Body $unknownTheme -ExpectedStatus 400)
    Assert-Check ((Get-FileHash -LiteralPath $configFile -Algorithm SHA256).Hash -ceq $validHash) 'an unsupported theme is rejected without overwriting the saved configuration'

    $preview = (Invoke-TestRequest -Path '/api/preview' -Method POST -Body @{ projectId = $sample.id; commandId = 'ci-command' }).Content | ConvertFrom-Json
    Assert-Check ($preview.display.Contains('wsl.exe') -and $preview.script.Contains('base64') -and $preview.script.Contains('builtin cd')) 'command preview is generated without executing the configured command'
    $exported = (Invoke-TestRequest -Path '/api/export').Content | ConvertFrom-Json
    $exportedShortcut = $exported.projects | Where-Object id -eq 'ci-unicode-project'
    Assert-Check ($exportedShortcut.showOnLauncher -eq $false -and $exportedShortcut.launcherMode -ceq 'editor') 'export keeps the launcher visibility and action'
    Assert-Check (@($exported.projects).Count -eq 4 -and $exported.settings.theme -ceq 'sakura') 'export includes the saved projects and selected theme'

    Stop-TestApp
    Assert-Check (-not (Test-Path -LiteralPath $sessionFile)) 'normal shutdown removes the session file'
    Start-TestApp
    $reloaded = (Invoke-TestRequest -Path '/api/state').Content | ConvertFrom-Json
    $restored = @($reloaded.config.projects | Where-Object id -eq 'ci-unicode-project')
    Assert-Check ($restored.Count -eq 1 -and $restored[0].path -ceq $sample.path -and $restored[0].commands[0].command -ceq $sample.commands[0].command -and $reloaded.config.settings.theme -ceq 'sakura' -and $reloaded.config.settings.defaultProjectPath -ceq '/home/liend') 'projects and selected theme persist across a real process restart'
    Assert-Check ($restored[0].showOnLauncher -eq $false -and $restored[0].launcherMode -ceq 'editor') 'launcher preferences survive a restart'
    Assert-Check ($null -eq $reloaded.config.projects[0].showOnLauncher -and $reloaded.config.projects[0].launcherMode -ceq 'terminal') 'older projects receive the default launcher action'
    if ($Portable) {
        Assert-Check ($script:runtimePath -ceq $firstRuntimePath -and [IO.File]::GetLastWriteTimeUtc($firstRuntimePath).Ticks -eq $firstRuntimeWrite -and [IO.File]::GetLastWriteTimeUtc($buildLog).Ticks -eq $firstBuildLogWrite) 'cached portable restart reuses the compiled app without running the compiler again'
    }
    Stop-TestApp
    Write-Host "Windows smoke checks passed: $script:passed. No project command or browser was launched."
} finally {
    if ($Portable -and $null -eq $script:appProcess -and $null -ne $script:launcherProcess) {
        try { $script:appProcess = Find-PortableApp }
        catch { Write-Warning 'Could not inspect the portable child during cleanup.' }
    }
    if ($null -ne $script:appProcess) {
        if (-not $script:appProcess.HasExited) {
            # Only terminate the child created by this test, never another app.
            $script:appProcess.Kill()
            [void] $script:appProcess.WaitForExit(5000)
        }
        $script:appProcess.Dispose()
    }
    if ($null -ne $script:launcherProcess) {
        if (-not $script:launcherProcess.HasExited) {
            $script:launcherProcess.Kill($true)
            [void] $script:launcherProcess.WaitForExit(5000)
        }
        $script:launcherProcess.Dispose()
    }
    Remove-Item -LiteralPath $configDirectory -Recurse -Force -ErrorAction SilentlyContinue
}
