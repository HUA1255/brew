#Requires -Version 5.1
<#
.SYNOPSIS
    Install (or upgrade) Brew as a Windows service with WinSW and uv.

.DESCRIPTION
    Creates the fixed-root layout below -Root (default C:\Brew):
    app\ (git checkout), venv\, data\, secrets\, logs\. It stops and removes a
    previously installed service, clones or updates the application checkout,
    installs the locked Python environment with uv into <root>\venv, writes
    <root>\secrets\settings.env with a random Bearer token (only when no token
    exists yet), restricts the secrets directory to SYSTEM and Administrators,
    renders the WinSW XML, registers the service for automatic start with
    crash restart, starts it and polls /v1/health with the Bearer token.

    Brew uses bespoke defaults so it cannot collide with BeeBox:
    port 17498, service Brew, root C:\Brew (17496 is often held by IP Helper).

    -DryRun prints every planned step and changes nothing: no directories, no
    files, no downloads, no service calls and no administrator requirement.
    Missing uv/git are warnings in a dry run. Run it on macOS/Linux with pwsh
    to inspect the plan for a Windows host.

.PARAMETER Root
    Fixed install root. Default C:\Brew.

.PARAMETER Port
    HTTP port. Default 17498 (BeeBox uses 17494/17495/17497; IP Helper often holds 17496).

.PARAMETER BindAddress
    Listen address passed to brew.server. Default 0.0.0.0 (LAN/Tailscale plus
    loopback; the generated Bearer token protects the API).

.PARAMETER ServiceName
    Windows service name. Default Brew.

.PARAMETER AppSource
    Repository checkout used to validate the install and, unless -GitRemote is
    given, as the default clone source. Default the repository containing this
    script.

.PARAMETER GitRemote
    Git URL or local path cloned into <Root>\app. Default the origin URL of
    -AppSource, falling back to -AppSource itself.

.PARAMETER Tag
    Optional tag to check out. Without it a fresh clone stays on the remote's
    default branch and an existing checkout is updated to origin/HEAD.

.PARAMETER SettingsPath
    Machine settings file. Default <Root>\secrets\settings.env.

.PARAMETER SummaryModel
    Text model for summaries and type detection, written as
    BREW_SUMMARY_MODEL. Default deepseek-v4.1-flash. An upgrade keeps the
    value already present in the settings file.

.PARAMETER VisionModel
    Vision model for image reading, written as BREW_VISION_MODEL. Default
    qwen-vl-max. An upgrade keeps the value already present in the settings
    file.

.PARAMETER OpencodeBase
    opencode go gateway base URL, written as BREW_OPENCODE_BASE. Default
    https://opencode.ai. An upgrade keeps the value already present in the
    settings file.

.PARAMETER RetentionDays
    Days to keep collected data, written as BREW_RETENTION_DAYS. Default 30.
    An upgrade keeps the value already present in the settings file.

.PARAMETER XhsMinInterval
    Minimum seconds between XHS requests, written as
    BREW_XHS_MIN_INTERVAL. Default 6.0. An upgrade keeps the value already
    present in the settings file.

.PARAMETER WinSwSource
    Local WinSW-x64.exe (v2.12.0) to use instead of downloading it.

.PARAMETER HealthTimeoutSeconds
    How long to wait for /v1/health after starting the service. Default 180.

.PARAMETER Force
    Replace an existing <Root>\app directory that is not a git checkout.

.PARAMETER AccessMode
    Business access policy (token, local, trusted_network). New installs default
    to token. Omit to preserve the previous mode, binding and port on upgrade.

.PARAMETER TrustedIp
    One directly connected peer for trusted_network. No firewall changes.

.PARAMETER DryRun
    Print the plan without creating directories, writing files, downloading
    WinSW, touching the service or requiring administrator rights. Exits 0.

.EXAMPLE
    powershell -ExecutionPolicy Bypass -File .\deploy\install.ps1

.EXAMPLE
    .\deploy\install.ps1 -DryRun

.EXAMPLE
    .\deploy\install.ps1 -Root D:\Brew -Port 17498 -GitRemote https://github.com/HUA1255/brew.git -Tag v1.0.0

.EXAMPLE
    .\deploy\install.ps1 -VisionModel deepseek-v4.1-flash -SummaryModel deepseek-v4.1-flash
#>
[CmdletBinding()]
param(
    [string]$Root = 'C:\Brew',
    [int]$Port = 17498,
    [string]$BindAddress = '0.0.0.0',
    [string]$ServiceName = 'Brew',
    [string]$AppSource,
    [string]$GitRemote,
    [string]$Tag,
    [string]$SettingsPath,
    [string]$SummaryModel,
    [string]$VisionModel,
    [string]$OpencodeBase,
    [int]$RetentionDays,
    [double]$XhsMinInterval,
    [string]$WinSwSource,
    [int]$HealthTimeoutSeconds = 180,
    [switch]$Force,
    [string]$AccessMode,
    [string]$TrustedIp,
    [switch]$DryRun
)

$ErrorActionPreference = 'Stop'
Set-StrictMode -Version 2.0

$IsDryRun = [bool]$DryRun
$WinSwVersion = '2.12.0'
$WinSwDownloadUrl = 'https://github.com/winsw/winsw/releases/download/v2.12.0/WinSW-x64.exe'
$WinSwSha256 = '05b82d46ad331cc16bdc00de5c6332c1ef818df8ceefcd49c726553209b3a0da'
$script:IsWindowsHost = ([System.Environment]::OSVersion.Platform -eq [System.PlatformID]::Win32NT)
$script:UvCommand = $null
$script:GitCommand = $null

# ---------------------------------------------------------------------------
# Small helpers
# ---------------------------------------------------------------------------

function Write-Step {
    param([string]$Message)
    Write-Host "==> $Message" -ForegroundColor Cyan
}

function Write-Ok {
    param([string]$Message)
    Write-Host "    $Message" -ForegroundColor Green
}

function Write-Warn {
    param([string]$Message)
    Write-Host "    WARNING: $Message" -ForegroundColor Yellow
}

function Write-Info {
    param([string]$Message)
    Write-Host "    $Message"
}

function Write-DryRun {
    param([string]$Message)
    Write-Host "    [dry-run] $Message" -ForegroundColor DarkGray
}

function Test-WindowsStylePath {
    param([string]$Path)
    return ($Path -match '^[A-Za-z]:[\\/]' -or $Path.StartsWith('\\'))
}

function Join-BrewPath {
    <# Join paths with the separator of the target platform. #>
    param([string]$Base, [string]$Child)
    if (Test-WindowsStylePath $Base) {
        return $Base.TrimEnd([char[]]"\/") + '\' + $Child.TrimStart([char[]]"\/")
    }
    return [System.IO.Path]::Combine($Base, $Child)
}

function Resolve-FullPath {
    param(
        [Parameter(Mandatory = $true)][string]$Path,
        [string]$BasePath = (Get-Location).Path
    )
    if ($script:IsWindowsHost) {
        if ([System.IO.Path]::IsPathRooted($Path)) {
            return [System.IO.Path]::GetFullPath($Path)
        }
        return [System.IO.Path]::GetFullPath((Join-Path $BasePath $Path))
    }
    # Dry runs on macOS/Linux may still describe a Windows target such as
    # C:\Brew. Leave drive/UNC paths untouched instead of rooting them at /.
    if (Test-WindowsStylePath $Path) {
        return $Path
    }
    if ([System.IO.Path]::IsPathRooted($Path)) {
        return [System.IO.Path]::GetFullPath($Path)
    }
    return [System.IO.Path]::GetFullPath((Join-Path $BasePath $Path))
}

function Test-PathQuiet {
    param(
        [Parameter(Mandatory = $true)][string]$Path,
        [ValidateSet('Any', 'Leaf', 'Container')][string]$PathType = 'Any'
    )
    try {
        return (Test-Path -LiteralPath $Path -PathType $PathType -ErrorAction Stop)
    }
    catch {
        return $false
    }
}

function Test-IsAdministrator {
    if (-not $script:IsWindowsHost) {
        return $false
    }
    try {
        $identity = [System.Security.Principal.WindowsIdentity]::GetCurrent()
        $principal = New-Object System.Security.Principal.WindowsPrincipal($identity)
        return $principal.IsInRole([System.Security.Principal.WindowsBuiltInRole]::Administrator)
    }
    catch {
        return $false
    }
}

function Assert-Administrator {
    if (-not (Test-IsAdministrator)) {
        throw 'This installer must run from an elevated Windows PowerShell prompt (Run as administrator). Use -DryRun to preview without elevation.'
    }
}

function Test-PathPrefix {
    <# True when $Path equals $Prefix or lives below it. #>
    param([string]$Path, [string]$Prefix)
    $cleanPath = $Path.TrimEnd([char[]]"\/")
    $cleanPrefix = $Prefix.TrimEnd([char[]]"\/")
    if ($cleanPath -eq $cleanPrefix) {
        return $true
    }
    return (
        $cleanPath.StartsWith($cleanPrefix + '\', [System.StringComparison]::OrdinalIgnoreCase) -or
        $cleanPath.StartsWith($cleanPrefix + '/', [System.StringComparison]::OrdinalIgnoreCase)
    )
}

function Assert-AppSource {
    param([string]$Path)
    foreach ($required in @('pyproject.toml', 'uv.lock')) {
        if (-not (Test-PathQuiet -Path (Join-BrewPath $Path $required) -PathType Leaf)) {
            throw "AppSource '$Path' does not look like a Brew checkout (missing $required)."
        }
    }
    $serverPath = Join-BrewPath (Join-BrewPath $Path 'brew') 'server.py'
    if (-not (Test-PathQuiet -Path $serverPath -PathType Leaf)) {
        throw "AppSource '$Path' does not look like a Brew checkout (missing brew\server.py)."
    }
}

function Assert-SafeRoot {
    param([string]$InstallRoot, [string]$Source)
    $trimmed = $InstallRoot.TrimEnd([char[]]"\/")
    $driveRoot = [System.IO.Path]::GetPathRoot($InstallRoot)
    if ($driveRoot) {
        $trimmedDriveRoot = $driveRoot.TrimEnd([char[]]"\/")
        if ($trimmed -eq $trimmedDriveRoot) {
            throw "Refusing to install into the drive root '$InstallRoot'. Choose a dedicated directory."
        }
    }
    if (Test-PathPrefix -Path $Source -Prefix $InstallRoot) {
        throw "AppSource '$Source' must not live inside the install root '$InstallRoot'."
    }
    if (Test-PathPrefix -Path $InstallRoot -Prefix $Source) {
        throw "The install root '$InstallRoot' must not live inside AppSource '$Source'."
    }
}

function Write-BeeBoxConflictWarnings {
    param([string]$InstallRoot, [int]$HttpPort, [string]$Name)
    $trimmed = $InstallRoot.TrimEnd([char[]]"\/")
    if ($trimmed -ieq 'C:\BeeBox') {
        Write-Warn "Root '$InstallRoot' is BeeBox's install root. Pick a dedicated Brew directory (C:\Brew)."
    }
    if (@(17494, 17495, 17497) -contains $HttpPort) {
        Write-Warn "Port $HttpPort belongs to BeeBox (17494 prod, 17495 dev, 17497 console smoke). Brew defaults to 17498."
    }
    if ($Name -ieq 'BeeBox') {
        Write-Warn "Service name 'BeeBox' collides with BeeBox. Brew defaults to 'Brew'."
    }
}

function Get-PortListenState {
    <#
    $true when something listens on the port, $false when nothing does, and
    $null when Get-NetTCPConnection is unavailable (for example pwsh on macOS).
    #>
    param([int]$LocalPort)
    if ($null -eq (Get-Command Get-NetTCPConnection -ErrorAction SilentlyContinue)) {
        return $null
    }
    try {
        $listeners = @(Get-NetTCPConnection -LocalPort $LocalPort -State Listen -ErrorAction SilentlyContinue)
        return ($listeners.Count -gt 0)
    }
    catch {
        return $null
    }
}

function Assert-PortAvailable {
    <#
    Fail before stopping anything when the port is held by a process that is
    not the service being replaced. An existing service is assumed to own the
    port because this script is about to stop it.
    #>
    param([int]$LocalPort, [string]$Name)
    if (-not (Get-PortListenState -LocalPort $LocalPort)) {
        return
    }
    if ($null -ne (Get-InstalledService -Name $Name)) {
        Write-Warn "Port $LocalPort is in use; the existing '$Name' service is assumed to own it and will be stopped."
        return
    }
    throw "Port $LocalPort is already in use by another process and no '$Name' service exists to stop. Choose a different port with -Port (for example -Port 17499)."
}

function New-BrewToken {
    $bytes = New-Object byte[] 32
    $rng = [System.Security.Cryptography.RandomNumberGenerator]::Create()
    try {
        $rng.GetBytes($bytes)
    }
    finally {
        $rng.Dispose()
    }
    return [Convert]::ToBase64String($bytes).TrimEnd('=').Replace('+', '-').Replace('/', '_')
}

function Read-EnvFile {
    param([Parameter(Mandatory = $true)][string]$Path)

    $values = [ordered]@{}
    if (-not (Test-Path -LiteralPath $Path -ErrorAction Stop)) {
        return $values
    }
    try {
        $lines = Get-Content -LiteralPath $Path -Encoding UTF8 -ErrorAction Stop
    }
    catch {
        throw "Cannot read existing settings"
    }
    foreach ($line in $lines) {
        $trimmed = $line.Trim()
        if (-not $trimmed -or $trimmed.StartsWith('#')) {
            continue
        }
        $separator = $trimmed.IndexOf('=')
        if ($separator -lt 1) {
            continue
        }
        $key = $trimmed.Substring(0, $separator).Trim()
        $value = $trimmed.Substring($separator + 1).Trim()
        if ($value.Length -ge 2) {
            $quoted = ($value.StartsWith('"') -and $value.EndsWith('"')) -or ($value.StartsWith("'") -and $value.EndsWith("'"))
            if ($quoted) {
                $value = $value.Substring(1, $value.Length - 2)
            }
        }
        $values[$key] = $value
    }
    return $values
}

function Write-EnvFile {
    param(
        [Parameter(Mandatory = $true)][string]$Path,
        [Parameter(Mandatory = $true)][System.Collections.Specialized.OrderedDictionary]$Values
    )

    $lines = New-Object System.Collections.Generic.List[string]
    $lines.Add('# Brew machine settings. Generated by deploy/install.ps1. Do not commit this file.')
    foreach ($key in $Values.Keys) {
        $lines.Add("$key=$([string]($Values[$key]))")
    }
    $text = ($lines -join [Environment]::NewLine) + [Environment]::NewLine
    $utf8NoBom = New-Object System.Text.UTF8Encoding($false)
    [System.IO.File]::WriteAllText($Path, $text, $utf8NoBom)
}

# The renderer is a separate file so deployment tests can load it alone.
. (Join-Path $PSScriptRoot 'render-service-xml.ps1')

function Invoke-NativeCapture {
    <#
    Run a native command and capture stdout and stderr as text. Windows
    PowerShell 5.1 turns native stderr into NativeCommandError under
    $ErrorActionPreference = 'Stop'; redirect it to a temp file per call.
    #>
    param(
        [Parameter(Mandatory = $true)][string]$FilePath,
        [string[]]$Arguments = @(),
        [string]$WorkingDirectory
    )

    $stderrFile = [System.IO.Path]::GetTempFileName()
    $pushed = $false
    $previousEap = $ErrorActionPreference
    try {
        if ($WorkingDirectory) {
            Push-Location -LiteralPath $WorkingDirectory
            $pushed = $true
        }
        $ErrorActionPreference = 'Continue'
        $stdout = & $FilePath @Arguments 2> $stderrFile
        $exitCode = $LASTEXITCODE
        if ($null -eq $exitCode) {
            $exitCode = 0
        }
        $stderr = @(Get-Content -LiteralPath $stderrFile -ErrorAction SilentlyContinue)
        $text = (@($stdout) + $stderr | ForEach-Object { [string]$_ }) -join [Environment]::NewLine
        return [pscustomobject]@{
            ExitCode = $exitCode
            Text     = $text.Trim()
        }
    }
    finally {
        $ErrorActionPreference = $previousEap
        if ($pushed) {
            Pop-Location
        }
        Remove-Item -LiteralPath $stderrFile -Force -ErrorAction SilentlyContinue
    }
}

function Invoke-NativeCommand {
    param(
        [Parameter(Mandatory = $true)][string]$FilePath,
        [string[]]$Arguments = @(),
        [string]$WorkingDirectory,
        [hashtable]$Environment = @{}
    )

    $previous = @{}
    foreach ($key in $Environment.Keys) {
        $previous[$key] = [Environment]::GetEnvironmentVariable($key, 'Process')
        [Environment]::SetEnvironmentVariable($key, [string]$Environment[$key], 'Process')
    }
    $pushed = $false
    $stderrFile = [System.IO.Path]::GetTempFileName()
    $previousEap = $ErrorActionPreference
    try {
        if ($WorkingDirectory) {
            Push-Location -LiteralPath $WorkingDirectory
            $pushed = $true
        }
        $ErrorActionPreference = 'Continue'
        & $FilePath @Arguments 2> $stderrFile
        $exitCode = $LASTEXITCODE
        if ($null -eq $exitCode) {
            $exitCode = 0
        }
        $stderr = (@(Get-Content -LiteralPath $stderrFile -ErrorAction SilentlyContinue) -join [Environment]::NewLine).Trim()
        if ($stderr) {
            Write-Host $stderr
        }
        if ($exitCode -ne 0) {
            throw "Command failed with exit code ${exitCode}: $FilePath $($Arguments -join ' ')$([Environment]::NewLine)$stderr"
        }
    }
    finally {
        $ErrorActionPreference = $previousEap
        if ($pushed) {
            Pop-Location
        }
        Remove-Item -LiteralPath $stderrFile -Force -ErrorAction SilentlyContinue
        foreach ($key in $Environment.Keys) {
            [Environment]::SetEnvironmentVariable($key, $previous[$key], 'Process')
        }
    }
}

function Set-PrivateDirectoryAcl {
    param([Parameter(Mandatory = $true)][string]$Path)

    # Locale-independent builtin SIDs: SYSTEM and Administrators. The service
    # runs as LocalSystem, so this is enough for it to read the token while
    # normal users cannot.
    & icacls.exe $Path /inheritance:r /grant:r '*S-1-5-18:(OI)(CI)F' '*S-1-5-32-544:(OI)(CI)F' '/T' '/C' | Out-Null
    if ($LASTEXITCODE -ne 0) {
        throw "Failed to restrict permissions on $Path (icacls exit code $LASTEXITCODE)."
    }
    # icacls does not apply (OI)(CI) rights to plain files; with /inheritance:r
    # they would be left with an empty DACL (not even SYSTEM could read them).
    foreach ($file in @(Get-ChildItem -LiteralPath $Path -Recurse -File -ErrorAction SilentlyContinue)) {
        & icacls.exe $file.FullName /grant:r '*S-1-5-18:F' '*S-1-5-32-544:F' '/C' | Out-Null
        if ($LASTEXITCODE -ne 0) {
            throw "Failed to grant access to $($file.FullName) (icacls exit code $LASTEXITCODE)."
        }
    }
}

function Get-InstalledService {
    param([Parameter(Mandatory = $true)][string]$Name)
    return Get-Service -Name $Name -ErrorAction SilentlyContinue
}

function Wait-ServiceState {
    param(
        [Parameter(Mandatory = $true)][string]$Name,
        [Parameter(Mandatory = $true)][string]$State,
        [int]$TimeoutSeconds = 60
    )
    $deadline = (Get-Date).AddSeconds($TimeoutSeconds)
    while ((Get-Date) -lt $deadline) {
        $service = Get-InstalledService -Name $Name
        if ($null -eq $service) {
            if ($State -eq 'Missing') {
                return $true
            }
            Start-Sleep -Milliseconds 500
            continue
        }
        if ($service.Status.ToString() -eq $State) {
            return $true
        }
        Start-Sleep -Milliseconds 500
    }
    return $false
}

function Resolve-GitRemote {
    param([string]$Source, [string]$Explicit)
    if ($Explicit) {
        return $Explicit
    }
    if ($null -ne $script:GitCommand) {
        $result = Invoke-NativeCapture -FilePath $script:GitCommand.Source -Arguments @('-C', $Source, 'config', '--get', 'remote.origin.url')
        if ($result.ExitCode -eq 0 -and $result.Text) {
            return (@($result.Text -split "`r?`n")[0]).Trim()
        }
    }
    Write-Warn "No origin remote was found in $Source; using the local path as the clone source."
    return $Source
}

function Install-AppCheckout {
    param(
        [string]$Remote,
        [string]$Destination,
        [string]$TagName,
        [switch]$DryRun
    )

    if (Test-PathQuiet -Path $Destination -PathType Container) {
        if (Test-PathQuiet -Path (Join-BrewPath $Destination '.git')) {
            if ($DryRun) {
                Write-DryRun "Fetch tags in the existing checkout $Destination."
                if ($TagName) {
                    Write-DryRun "git -C `"$Destination`" checkout --detach `"refs/tags/$TagName`"."
                }
                else {
                    Write-DryRun "Update the existing checkout $Destination to origin/HEAD (no -Tag given)."
                }
                return
            }
            $fetch = Invoke-NativeCapture -FilePath $script:GitCommand.Source -Arguments @('-C', $Destination, 'fetch', '--tags', '--prune', '--force', 'origin')
            if ($fetch.ExitCode -ne 0) {
                Write-Warn "git fetch failed in the existing checkout: $($fetch.Text). Keeping the current commit."
            }
            if ($TagName) {
                $checkout = Invoke-NativeCapture -FilePath $script:GitCommand.Source -Arguments @('-C', $Destination, 'checkout', '--quiet', '--detach', "refs/tags/$TagName")
                if ($checkout.ExitCode -ne 0) {
                    throw "Tag '$TagName' was not found in the existing checkout at $Destination.$([Environment]::NewLine)$($checkout.Text)"
                }
                Write-Ok "Checked out tag '$TagName' in $Destination."
                return
            }
            $verify = Invoke-NativeCapture -FilePath $script:GitCommand.Source -Arguments @('-C', $Destination, 'rev-parse', '--verify', '--quiet', 'refs/remotes/origin/HEAD')
            if ($verify.ExitCode -ne 0) {
                $null = Invoke-NativeCapture -FilePath $script:GitCommand.Source -Arguments @('-C', $Destination, 'remote', 'set-head', 'origin', '--auto')
                $verify = Invoke-NativeCapture -FilePath $script:GitCommand.Source -Arguments @('-C', $Destination, 'rev-parse', '--verify', '--quiet', 'refs/remotes/origin/HEAD')
            }
            if ($verify.ExitCode -eq 0) {
                $checkout = Invoke-NativeCapture -FilePath $script:GitCommand.Source -Arguments @('-C', $Destination, 'checkout', '--quiet', '--detach', 'refs/remotes/origin/HEAD')
                if ($checkout.ExitCode -ne 0) {
                    throw "Could not update the existing checkout at $Destination to origin/HEAD.$([Environment]::NewLine)$($checkout.Text)"
                }
                Write-Ok "Updated the existing checkout at $Destination to origin/HEAD."
            }
            else {
                Write-Warn "Could not resolve origin/HEAD in $Destination; keeping the current commit. Pass -Tag to pin a release."
            }
            return
        }
        $entries = @(Get-ChildItem -LiteralPath $Destination -Force -ErrorAction SilentlyContinue)
        if ($entries.Count -gt 0) {
            if (-not $Force) {
                throw "App directory '$Destination' exists but is not a git checkout. Move it out of the way (for example to '$Destination.old') and rerun, or pass -Force to replace it."
            }
            if ($DryRun) {
                Write-DryRun "Remove the non-checkout directory $Destination (because -Force was given)."
            }
            else {
                Remove-Item -LiteralPath $Destination -Recurse -Force
                Write-Ok "Removed the non-checkout directory $Destination (because -Force was given)."
            }
        }
    }

    if ($DryRun) {
        Write-DryRun "git clone `"$Remote`" `"$Destination`" (a full checkout so upgrades can switch tags)."
        if ($TagName) {
            Write-DryRun "git -C `"$Destination`" checkout --detach `"refs/tags/$TagName`"."
        }
        return
    }

    $clone = Invoke-NativeCapture -FilePath $script:GitCommand.Source -Arguments @('clone', '--quiet', $Remote, $Destination)
    if ($clone.ExitCode -ne 0) {
        throw "git clone from '$Remote' failed with exit code $($clone.ExitCode).$([Environment]::NewLine)$($clone.Text)"
    }
    if ($TagName) {
        $checkout = Invoke-NativeCapture -FilePath $script:GitCommand.Source -Arguments @('-C', $Destination, 'checkout', '--quiet', '--detach', "refs/tags/$TagName")
        if ($checkout.ExitCode -ne 0) {
            throw "Tag '$TagName' was not found in '$Remote'.$([Environment]::NewLine)$($checkout.Text)"
        }
    }
    Write-Ok "Application checkout at $Destination."
}

function Get-CheckoutCommit {
    param([string]$Destination)
    $result = Invoke-NativeCapture -FilePath $script:GitCommand.Source -Arguments @('-C', $Destination, 'rev-parse', 'HEAD')
    if ($result.ExitCode -ne 0 -or -not $result.Text) {
        throw "Could not resolve the application commit in $Destination after cloning.$([Environment]::NewLine)$($result.Text)"
    }
    return (@($result.Text -split "`r?`n")[0]).Trim()
}

function Get-WinSwExecutable {
    param(
        [string]$ServiceDirectory,
        [string]$LocalSource,
        [switch]$DryRun
    )
    $target = Join-BrewPath $ServiceDirectory 'BrewService.exe'

    if ($LocalSource) {
        $resolved = Resolve-FullPath $LocalSource
        if (-not (Test-PathQuiet -Path $resolved -PathType Leaf)) {
            throw "WinSwSource '$resolved' does not exist."
        }
        if ($DryRun) {
            Write-DryRun "Copy WinSW from $resolved to $target."
            return $target
        }
        New-Item -ItemType Directory -Force -Path $ServiceDirectory | Out-Null
        Copy-Item -LiteralPath $resolved -Destination $target -Force
        Write-Ok "WinSW copied to $target."
        return $target
    }

    if ((Test-PathQuiet -Path $target -PathType Leaf) -and
        ((Get-FileHash -LiteralPath $target -Algorithm SHA256).Hash.ToUpperInvariant() -eq $WinSwSha256.ToUpperInvariant())) {
        Write-Ok "WinSW $WinSwVersion already present (SHA256 verified)."
        return $target
    }

    if ($DryRun) {
        Write-DryRun "Download WinSW $WinSwVersion from $WinSwDownloadUrl and verify SHA256 $WinSwSha256."
        return $target
    }

    Write-Step "Downloading WinSW $WinSwVersion"
    $download = Join-Path ([System.IO.Path]::GetTempPath()) ("brew-winsw-" + [Guid]::NewGuid().ToString('N') + '.exe')
    try {
        [Net.ServicePointManager]::SecurityProtocol = [Net.SecurityProtocolType]::Tls12
        Invoke-WebRequest -Uri $WinSwDownloadUrl -OutFile $download -UseBasicParsing
        $hash = (Get-FileHash -LiteralPath $download -Algorithm SHA256).Hash
        if ($hash.ToUpperInvariant() -ne $WinSwSha256.ToUpperInvariant()) {
            throw "WinSW download SHA256 mismatch: expected $WinSwSha256, got $hash. Refusing to install."
        }
        New-Item -ItemType Directory -Force -Path $ServiceDirectory | Out-Null
        Move-Item -LiteralPath $download -Destination $target -Force
    }
    finally {
        Remove-Item -LiteralPath $download -Force -ErrorAction SilentlyContinue
    }
    Write-Ok "WinSW $WinSwVersion stored at $target."
    return $target
}

function Stop-ExistingService {
    param([string]$Name, [string]$WinSwExecutable)

    $existing = Get-InstalledService -Name $Name
    if ($null -eq $existing) {
        Write-Info "No existing '$Name' service."
        return
    }
    if ($existing.Status.ToString() -eq 'Stopped') {
        Write-Ok "Existing '$Name' service is already stopped."
    }
    else {
        $null = Invoke-NativeCapture -FilePath 'sc.exe' -Arguments @('stop', $Name)
        if (-not (Wait-ServiceState -Name $Name -State 'Stopped' -TimeoutSeconds 60)) {
            throw "The existing '$Name' service did not stop within 60 seconds; refusing to replace locked files."
        }
        Write-Ok "Existing '$Name' service stopped."
    }
    if (Test-PathQuiet -Path $WinSwExecutable -PathType Leaf) {
        $null = Invoke-NativeCapture -FilePath $WinSwExecutable -Arguments @('uninstall')
    }
    if ($null -ne (Get-InstalledService -Name $Name)) {
        $null = Invoke-NativeCapture -FilePath 'sc.exe' -Arguments @('delete', $Name)
    }
    if (-not (Wait-ServiceState -Name $Name -State 'Missing' -TimeoutSeconds 30)) {
        throw "Could not remove the existing '$Name' service."
    }
    Write-Ok "Removed the existing '$Name' service."
}

function Install-BrewService {
    param([string]$WinSwExecutable, [string]$Name)

    $existing = Get-InstalledService -Name $Name
    if ($null -ne $existing) {
        if ($existing.Status.ToString() -ne 'Stopped') {
            $null = Invoke-NativeCapture -FilePath 'sc.exe' -Arguments @('stop', $Name)
            $null = Wait-ServiceState -Name $Name -State 'Stopped' -TimeoutSeconds 60
        }
        $null = Invoke-NativeCapture -FilePath 'sc.exe' -Arguments @('delete', $Name)
        if (-not (Wait-ServiceState -Name $Name -State 'Missing' -TimeoutSeconds 30)) {
            throw "Could not remove the leftover '$Name' service."
        }
    }

    Write-Step "Registering the '$Name' Windows service"
    $install = Invoke-NativeCapture -FilePath $WinSwExecutable -Arguments @('install')
    if ($install.ExitCode -ne 0) {
        throw "WinSW could not install the '$Name' service (exit code $($install.ExitCode)).$([Environment]::NewLine)$($install.Text)"
    }
    # Automatic start at boot without an interactive login; LocalSystem account.
    $null = Invoke-NativeCapture -FilePath 'sc.exe' -Arguments @('config', $Name, 'start=', 'auto')

    Write-Step "Starting the '$Name' service"
    $start = Invoke-NativeCapture -FilePath $WinSwExecutable -Arguments @('start')
    if ($start.ExitCode -ne 0) {
        throw "WinSW could not start the '$Name' service (exit code $($start.ExitCode)).$([Environment]::NewLine)$($start.Text)"
    }
}

function Wait-BrewHealth {
    param([string]$Url, [string]$Token, [int]$TimeoutSeconds)
    $deadline = (Get-Date).AddSeconds($TimeoutSeconds)
    $lastError = 'no response yet'
    while ((Get-Date) -lt $deadline) {
        try {
            $headers = @{ Authorization = "Bearer $Token" }
            $response = Invoke-WebRequest -Uri $Url -UseBasicParsing -Headers $headers -TimeoutSec 5
            if ($response.StatusCode -eq 200) {
                return ($response.Content | ConvertFrom-Json)
            }
            $lastError = "HTTP $($response.StatusCode)"
        }
        catch {
            $lastError = $_.Exception.Message
        }
        Start-Sleep -Seconds 2
    }
    throw "Health check failed for $Url within $TimeoutSeconds seconds. Last error: $lastError"
}

function Show-FailureContext {
    param([string]$Name, [string]$LogDirectory)
    $null = Invoke-NativeCapture -FilePath 'sc.exe' -Arguments @('query', $Name)
    if (Test-PathQuiet -Path $LogDirectory -PathType Container) {
        Get-ChildItem -LiteralPath $LogDirectory -File -ErrorAction SilentlyContinue |
            Sort-Object LastWriteTime -Descending |
            Select-Object -First 5 |
            ForEach-Object {
                Write-Warn "Log file: $($_.FullName)"
                Get-Content -LiteralPath $_.FullName -Tail 20 -ErrorAction SilentlyContinue |
                    ForEach-Object { Write-Info "  $_" }
            }
    }
}

function ConvertTo-DirectIp {
    param([string]$Value, [string]$Key)
    # TryParse alone accepts legacy IPv4 forms including decimal integers.
    $parsed = $null
    if ($Value -cnotmatch '^[0-9a-fA-F:.]+\z' -or
        -not [Net.IPAddress]::TryParse($Value, [ref]$parsed) -or
        ((-not $Value.Contains(':') -or $Value.Contains('.')) -and $Value -cne $parsed.ToString()) -or
        $parsed.IsIPv4MappedToIPv6) {
        throw "$Key must be one literal IPv4 or IPv6 address."
    }
    return $parsed
}

function Set-EffectiveSetting {
    <#
    Apply the installer precedence for one settings key:
    explicit parameter > value already in the settings file > built-in default.
    An unbound parameter never overwrites an existing value.
    #>
    param(
        [Parameter(Mandatory = $true)][System.Collections.Specialized.OrderedDictionary]$Values,
        [Parameter(Mandatory = $true)][string]$Key,
        [Parameter(Mandatory = $true)][string]$Parameter,
        [bool]$Bound,
        [string]$Override,
        [Parameter(Mandatory = $true)][string]$Default
    )

    if ($Bound) {
        if ([string]::IsNullOrWhiteSpace($Override)) {
            throw "-$Parameter needs a non-empty value."
        }
        $Values[$Key] = $Override.Trim()
        return
    }
    # Empty model names explicitly disable that capability on upgrades.
    if (-not $Values.Contains($Key) -or
        ($Key -eq 'BREW_OPENCODE_BASE' -and [string]::IsNullOrWhiteSpace([string]($Values[$Key])))) {
        $Values[$Key] = $Default
    }
}

function Show-SettingsPlan {
    param(
        [System.Collections.Specialized.OrderedDictionary]$Values,
        [string]$Path,
        [bool]$TokenPresent,
        [bool]$ApiKeyPresent,
        [bool]$ApiKeyFromEnv,
        [string]$SecretsPath
    )
    Write-Info "Settings file: $Path"
    Write-Info 'Keys (secret values are never printed):'
    # Upgrades preserve arbitrary keys, including credentials and proxy URLs.
    $visible = @(
        'BREW_ROOT', 'BREW_DATA_DIR', 'BREW_SECRETS_DIR', 'BREW_LOG_DIR',
        'BREW_HOST', 'BREW_PORT', 'BREW_GIT_COMMIT', 'BREW_OPENCODE_BASE',
        'BREW_SUMMARY_MODEL', 'BREW_VISION_MODEL', 'BREW_RETENTION_DAYS',
        'BREW_XHS_MIN_INTERVAL', 'BREW_SEARCH_PROVIDER', 'BREW_ACCESS_MODE'
    )
    foreach ($key in $Values.Keys) {
        if ($key -in @('BREW_SEARCH_API_KEY', 'BREW_BUSINESS_TOKEN') -and
            -not [string]::IsNullOrWhiteSpace([string]$Values[$key])) {
            Write-Info "  $key (preserved, value not printed)"
        }
        if ($key -notin $visible) {
            continue
        }
        $value = [string]($Values[$key])
        if ($key -eq 'BREW_OPENCODE_BASE' -and $value -match '[@?#]') {
            Write-Info "  $key (URL may contain credentials, value not printed)"
            continue
        }
        if ($key -eq 'BREW_GIT_COMMIT' -and -not $value) {
            $value = '(resolved from the checkout during install)'
        }
        Write-Info "  $key=$value"
    }
    if ($TokenPresent) {
        Write-Info '  BREW_API_TOKEN (preserved, value not printed)'
    }
    else {
        Write-Info '  BREW_API_TOKEN (generated at install, value not printed)'
    }
    if ($ApiKeyPresent) {
        if ($ApiKeyFromEnv) {
            Write-Info '  BREW_OPENCODE_API_KEY (from BREW_OPENCODE_API_KEY in the environment, written at install, value not printed)'
        }
        else {
            Write-Info '  BREW_OPENCODE_API_KEY (preserved, value not printed)'
        }
    }
    else {
        Write-Info '  BREW_OPENCODE_API_KEY (optional, collection only)'
    }
    Write-DryRun "Restrict ACL on $SecretsPath to SYSTEM and Administrators."
}

# ---------------------------------------------------------------------------
# Resolve configuration
# ---------------------------------------------------------------------------

$Root = Resolve-FullPath $Root
if (-not $AppSource) {
    $AppSource = Resolve-FullPath (Join-BrewPath $PSScriptRoot '..')
}
else {
    $AppSource = Resolve-FullPath $AppSource
}
if (-not $SettingsPath) {
    $SettingsPath = Join-BrewPath (Join-BrewPath $Root 'secrets') 'settings.env'
}
else {
    $SettingsPath = Resolve-FullPath $SettingsPath
}

$existingSettings = Read-EnvFile -Path $SettingsPath
if (-not $PSBoundParameters.ContainsKey('BindAddress') -and $existingSettings.Contains('BREW_HOST')) {
    $BindAddress = $existingSettings['BREW_HOST']
}
if (-not $PSBoundParameters.ContainsKey('Port') -and $existingSettings.Contains('BREW_PORT')) {
    $Port = [int]$existingSettings['BREW_PORT']
}
if ($PSBoundParameters.ContainsKey('AccessMode')) {
    $existingSettings['BREW_ACCESS_MODE'] = $AccessMode
}
elseif (-not $existingSettings.Contains('BREW_ACCESS_MODE')) {
    $existingSettings['BREW_ACCESS_MODE'] = 'token'
}

$AccessMode = $existingSettings['BREW_ACCESS_MODE']
if ($AccessMode -cnotin @('token', 'local', 'trusted_network')) {
    throw 'Invalid BREW_ACCESS_MODE.'
}
if ($Port -lt 1 -or $Port -gt 65535) {
    throw 'Invalid BREW_PORT.'
}
if ($BindAddress -ne 'localhost' -or $AccessMode -eq 'local') {
    $bindIp = ConvertTo-DirectIp $BindAddress 'BREW_HOST'
    if ($AccessMode -eq 'local' -and -not [Net.IPAddress]::IsLoopback($bindIp)) {
        throw 'BREW_HOST must be loopback for local access.'
    }
    $BindAddress = $bindIp.ToString()
}
if ($existingSettings.Contains('BREW_BUSINESS_TOKEN')) {
    $biz = $existingSettings['BREW_BUSINESS_TOKEN']
    if ($biz -cnotmatch '^[!-~]+\z' -or $biz -ceq ([string]$existingSettings['BREW_API_TOKEN']).Trim()) {
        throw 'Invalid BREW_BUSINESS_TOKEN.'
    }
}

if ($PSBoundParameters.ContainsKey('TrustedIp')) {
    if ($AccessMode -ne 'trusted_network') {
        throw 'Only trusted_network accepts -TrustedIp.'
    }
    $existingSettings['BREW_TRUSTED_IP'] = $TrustedIp
}
if ($AccessMode -eq 'trusted_network') {
    $peer = ConvertTo-DirectIp $existingSettings['BREW_TRUSTED_IP'] 'BREW_TRUSTED_IP'
    $bytes = $peer.GetAddressBytes()
    if ([Net.IPAddress]::IsLoopback($peer) -or
        $peer.ToString() -in @('::', '0.0.0.0') -or
        $peer.IsIPv6LinkLocal -or $peer.IsIPv6Multicast -or
        ($bytes.Length -eq 4 -and ($bytes[0] -ge 224 -or ($bytes[0] -eq 169 -and $bytes[1] -eq 254)))) {
        throw 'BREW_TRUSTED_IP must be one remote unicast address.'
    }
}

$AppDirectory = Join-BrewPath $Root 'app'
$VenvDirectory = Join-BrewPath $Root 'venv'
$DataDirectory = Join-BrewPath $Root 'data'
$SecretsDirectory = Join-BrewPath $Root 'secrets'
$LogDirectory = Join-BrewPath $Root 'logs'
$ServiceDirectory = Join-BrewPath $SecretsDirectory 'winsw'
$ServiceXmlPath = Join-BrewPath $ServiceDirectory 'BrewService.xml'
$WinSwExecutable = Join-BrewPath $ServiceDirectory 'BrewService.exe'
$PythonPath = Join-BrewPath (Join-BrewPath $VenvDirectory 'Scripts') 'python.exe'
$ServerArguments = "-m brew.server --host $BindAddress --port $Port"
$appCommit = ''

$healthHost = $BindAddress
if ($BindAddress -eq '::') {
    $healthHost = '[::1]'
}
elseif ($BindAddress.Contains(':')) {
    $healthHost = "[$BindAddress]"
}
elseif ($BindAddress -eq '0.0.0.0') {
    $healthHost = '127.0.0.1'
}
$healthUrl = "http://${healthHost}:$Port/v1/health"

# ---------------------------------------------------------------------------
# Header
# ---------------------------------------------------------------------------

Write-Step 'Brew Windows installer'
Write-Info "Root:      $Root"
Write-Info "AppSource: $AppSource"
if ($GitRemote) {
    Write-Info "GitRemote: $GitRemote"
}
else {
    Write-Info 'GitRemote: (origin of AppSource, or AppSource itself)'
}
Write-Info "Tag:       $(if ($Tag) { $Tag } else { '(none)' })"
Write-Info "Data:      $DataDirectory"
Write-Info "Secrets:   $SecretsDirectory"
Write-Info "Logs:      $LogDirectory"
Write-Info "Settings:  $SettingsPath"
Write-Info "Service:   $ServiceName"
Write-Info "Port:      $Port"
Write-Info "Bind:      $BindAddress"
Write-Info "Health:    $healthUrl"
if ($IsDryRun) {
    Write-Warn 'DRY RUN: no directories, files, downloads or services will be changed.'
}

# ---------------------------------------------------------------------------
# Preflight
# ---------------------------------------------------------------------------

Write-Step 'Checking prerequisites'
$script:UvCommand = Get-Command uv -ErrorAction SilentlyContinue
if ($null -eq $script:UvCommand) {
    if ($IsDryRun) {
        Write-Warn 'uv was not found on PATH. A real install requires uv (https://docs.astral.sh/uv/) to create the locked environment.'
    }
    else {
        throw 'uv is required. Install it from https://docs.astral.sh/uv/ and rerun this script.'
    }
}
else {
    Write-Ok "uv: $($script:UvCommand.Source)"
}

$script:GitCommand = Get-Command git -ErrorAction SilentlyContinue
if ($null -eq $script:GitCommand) {
    if ($IsDryRun) {
        Write-Warn 'git was not found on PATH. A real install requires Git for Windows so the app checkout can be cloned or updated.'
    }
    else {
        throw 'git is required. Install Git for Windows (https://git-scm.com/download/win) and rerun this script.'
    }
}
else {
    Write-Ok "git: $($script:GitCommand.Source)"
}

if ($IsDryRun) {
    Write-Info "Administrator: $(Test-IsAdministrator)"
}
else {
    if (-not $script:IsWindowsHost) {
        throw 'Brew runs as a Windows service; run a real install on Windows. Use -DryRun to preview the plan on another platform.'
    }
    Assert-Administrator
    Write-Ok 'Running elevated.'
}

Assert-AppSource -Path $AppSource
Assert-SafeRoot -InstallRoot $Root -Source $AppSource
Write-BeeBoxConflictWarnings -InstallRoot $Root -HttpPort $Port -Name $ServiceName

if ($IsDryRun) {
    $portListenState = Get-PortListenState -LocalPort $Port
    if ($null -eq $portListenState) {
        Write-Info "Port check: cannot inspect TCP listeners on this platform."
    }
    elseif ($portListenState) {
        Write-Warn "Port check: $Port is already listening on this host. A real install will fail unless that listener is the '$ServiceName' service that this script stops."
    }
    else {
        Write-Info "Port check: $Port is free."
    }
}
else {
    Assert-PortAvailable -LocalPort $Port -Name $ServiceName
}

$resolvedRemote = Resolve-GitRemote -Source $AppSource -Explicit $GitRemote
if (-not $GitRemote) {
    Write-Info "GitRemote resolved to: $resolvedRemote"
}

# ---------------------------------------------------------------------------
# Layout
# ---------------------------------------------------------------------------

Write-Step 'Creating the fixed-root layout'
$directories = @($Root, $AppDirectory, $VenvDirectory, $DataDirectory, $SecretsDirectory, $LogDirectory)
foreach ($directory in $directories) {
    if ($IsDryRun) {
        Write-DryRun "Create directory $directory"
    }
    else {
        New-Item -ItemType Directory -Force -Path $directory | Out-Null
    }
}

# ---------------------------------------------------------------------------
# Existing service
# ---------------------------------------------------------------------------

Write-Step 'Stopping a previously installed service'
if ($IsDryRun) {
    Write-DryRun "Stop and remove the existing '$ServiceName' service before replacing files (no-op when absent)."
}
else {
    Stop-ExistingService -Name $ServiceName -WinSwExecutable $WinSwExecutable
}

# ---------------------------------------------------------------------------
# Application checkout
# ---------------------------------------------------------------------------

Write-Step 'Installing the application checkout'
if ($IsDryRun) {
    Install-AppCheckout -Remote $resolvedRemote -Destination $AppDirectory -TagName $Tag -DryRun
    Write-DryRun 'BREW_GIT_COMMIT in settings is resolved from the checkout during a real install.'
}
else {
    Install-AppCheckout -Remote $resolvedRemote -Destination $AppDirectory -TagName $Tag
    $appCommit = Get-CheckoutCommit -Destination $AppDirectory
    Write-Ok "Checkout commit: $appCommit"
}

# ---------------------------------------------------------------------------
# Python environment
# ---------------------------------------------------------------------------

Write-Step 'Installing the locked Python environment'
if ($IsDryRun) {
    Write-DryRun "uv sync --frozen in $AppDirectory with UV_PROJECT_ENVIRONMENT=$VenvDirectory."
    Write-DryRun "Expect the interpreter at $PythonPath."
}
else {
    Invoke-NativeCommand -FilePath $script:UvCommand.Source `
        -Arguments @('sync', '--frozen') `
        -WorkingDirectory $AppDirectory `
        -Environment @{ UV_PROJECT_ENVIRONMENT = $VenvDirectory }
    if (-not (Test-PathQuiet -Path $PythonPath -PathType Leaf)) {
        throw "uv finished but $PythonPath was not created."
    }
    Write-Ok "Locked environment installed in $VenvDirectory."
}

# ---------------------------------------------------------------------------
# Settings
# ---------------------------------------------------------------------------

Write-Step 'Preparing machine settings and the Bearer token'
$settings = [ordered]@{}
foreach ($key in $existingSettings.Keys) {
    $settings[$key] = $existingSettings[$key]
}

$managedValues = [ordered]@{
    'BREW_ROOT'        = $Root
    'BREW_DATA_DIR'    = $DataDirectory
    'BREW_SECRETS_DIR' = $SecretsDirectory
    'BREW_LOG_DIR'     = $LogDirectory
    'BREW_HOST'        = $BindAddress
    'BREW_PORT'        = [string]$Port
    'BREW_GIT_COMMIT'  = $appCommit
}
foreach ($key in $managedValues.Keys) {
    $settings[$key] = $managedValues[$key]
}

Set-EffectiveSetting -Values $settings -Key 'BREW_OPENCODE_BASE' -Parameter 'OpencodeBase' `
    -Bound $PSBoundParameters.ContainsKey('OpencodeBase') -Override $OpencodeBase `
    -Default 'https://opencode.ai'
Set-EffectiveSetting -Values $settings -Key 'BREW_SUMMARY_MODEL' -Parameter 'SummaryModel' `
    -Bound $PSBoundParameters.ContainsKey('SummaryModel') -Override $SummaryModel `
    -Default 'deepseek-v4.1-flash'
Set-EffectiveSetting -Values $settings -Key 'BREW_VISION_MODEL' -Parameter 'VisionModel' `
    -Bound $PSBoundParameters.ContainsKey('VisionModel') -Override $VisionModel `
    -Default 'qwen-vl-max'
if ($PSBoundParameters.ContainsKey('RetentionDays')) {
    if ($RetentionDays -lt 1) {
        throw '-RetentionDays must be 1 or more.'
    }
    $settings['BREW_RETENTION_DAYS'] = [string]$RetentionDays
}
elseif (-not $settings.Contains('BREW_RETENTION_DAYS') -or [string]::IsNullOrWhiteSpace([string]($settings['BREW_RETENTION_DAYS']))) {
    $settings['BREW_RETENTION_DAYS'] = '30'
}
if ($PSBoundParameters.ContainsKey('XhsMinInterval')) {
    if ([double]::IsNaN($XhsMinInterval) -or [double]::IsInfinity($XhsMinInterval) -or $XhsMinInterval -lt 0) {
        throw '-XhsMinInterval must be a number of seconds, zero or more.'
    }
    $settings['BREW_XHS_MIN_INTERVAL'] = $XhsMinInterval.ToString([System.Globalization.CultureInfo]::InvariantCulture)
}
elseif (-not $settings.Contains('BREW_XHS_MIN_INTERVAL') -or [string]::IsNullOrWhiteSpace([string]($settings['BREW_XHS_MIN_INTERVAL']))) {
    $settings['BREW_XHS_MIN_INTERVAL'] = '6.0'
}

# Optional search settings. Keep existing values through upgrades.
foreach ($name in @('BREW_SEARCH_PROVIDER', 'BREW_SEARCH_API_KEY')) {
    if (-not $settings.Contains($name) -or [string]::IsNullOrWhiteSpace([string]$settings[$name])) {
        $candidate = [Environment]::GetEnvironmentVariable($name)
        if (-not [string]::IsNullOrWhiteSpace($candidate)) {
            $settings[$name] = $candidate
        }
    }
}
if (-not $settings.Contains('BREW_SEARCH_PROVIDER')) {
    $settings['BREW_SEARCH_PROVIDER'] = 'tavily'
}

$tokenWasPresent = $settings.Contains('BREW_API_TOKEN') -and -not [string]::IsNullOrWhiteSpace([string]($settings['BREW_API_TOKEN']))
$apiKeyWasPresent = $settings.Contains('BREW_OPENCODE_API_KEY') -and -not [string]::IsNullOrWhiteSpace([string]($settings['BREW_OPENCODE_API_KEY']))
$apiKeyFromEnv = $false
if (-not $apiKeyWasPresent -and -not [string]::IsNullOrWhiteSpace($env:BREW_OPENCODE_API_KEY)) {
    $settings['BREW_OPENCODE_API_KEY'] = $env:BREW_OPENCODE_API_KEY
    $apiKeyWasPresent = $true
    $apiKeyFromEnv = $true
}

if ($IsDryRun) {
    Show-SettingsPlan -Values $settings -Path $SettingsPath -TokenPresent $tokenWasPresent -ApiKeyPresent $apiKeyWasPresent -ApiKeyFromEnv $apiKeyFromEnv -SecretsPath $SecretsDirectory
}
else {
    if (-not $tokenWasPresent) {
        $settings['BREW_API_TOKEN'] = New-BrewToken
    }
    $settingsParent = Split-Path -Parent $SettingsPath
    if ($settingsParent -and -not (Test-PathQuiet -Path $settingsParent -PathType Container)) {
        New-Item -ItemType Directory -Force -Path $settingsParent | Out-Null
    }
    Write-EnvFile -Path $SettingsPath -Values $settings
    Set-PrivateDirectoryAcl -Path $SecretsDirectory
    if ($tokenWasPresent) {
        Write-Ok "Kept the existing Bearer token in $SettingsPath."
    }
    else {
        Write-Ok "Generated a new Bearer token in $SettingsPath."
    }
    if ($apiKeyFromEnv) {
        Write-Ok 'Wrote BREW_OPENCODE_API_KEY from the environment.'
    }
    Write-Ok "Wrote settings keys: $(@($settings.Keys) -join ', ')."
    $settingsDir = Split-Path -Parent $SettingsPath
    if ($settingsDir -and -not (Test-PathPrefix -Path $SettingsPath -Prefix $SecretsDirectory)) {
        Write-Warn "SettingsPath is outside $SecretsDirectory; the private ACL only covers $SecretsDirectory."
    }
}

# ---------------------------------------------------------------------------
# WinSW service definition and registration
# ---------------------------------------------------------------------------

Write-Step 'Configuring the WinSW service'
if ($IsDryRun) {
    $null = Get-WinSwExecutable -ServiceDirectory $ServiceDirectory -LocalSource $WinSwSource -DryRun
    Write-DryRun "Write WinSW XML $ServiceXmlPath (service '$ServiceName', LocalSystem, Automatic start, restart after 5 s, resetfailure 1 hour, logs in $LogDirectory)."
    Write-DryRun "Inject only BREW_SETTINGS_FILE=$SettingsPath (plus UTF-8 settings) as service environment; the token and optional model key stay in the settings file."
    Write-DryRun "Register service '$ServiceName' pointing at $PythonPath and start it."
}
else {
    $winSwExecutable = Get-WinSwExecutable -ServiceDirectory $ServiceDirectory -LocalSource $WinSwSource
    Write-ServiceXml -TemplatePath (Join-BrewPath $PSScriptRoot 'BrewService.xml.template') `
        -Destination $ServiceXmlPath `
        -SettingsPath $SettingsPath `
        -PythonPath $PythonPath `
        -Arguments $ServerArguments `
        -WorkingDirectory $AppDirectory `
        -LogDirectory $LogDirectory `
        -ServiceId $ServiceName `
        -DisplayName $ServiceName
    Set-PrivateDirectoryAcl -Path $ServiceDirectory
    Write-Ok "Wrote $ServiceXmlPath."
    Install-BrewService -WinSwExecutable $winSwExecutable -Name $ServiceName
}

# ---------------------------------------------------------------------------
# Health check
# ---------------------------------------------------------------------------

Write-Step 'Checking service health'
if ($IsDryRun) {
    Write-DryRun "Poll $healthUrl until it reports 200 (timeout ${HealthTimeoutSeconds}s)."
}
else {
    $token = [string]($settings['BREW_API_TOKEN'])
    try {
        $health = Wait-BrewHealth -Url $healthUrl -Token $token -TimeoutSeconds $HealthTimeoutSeconds
    }
    catch {
        Write-Warn $_.Exception.Message
        Show-FailureContext -Name $ServiceName -LogDirectory $LogDirectory
        throw
    }
    Write-Ok "Health check passed: $($health | ConvertTo-Json -Compress -Depth 5)"
}

# ---------------------------------------------------------------------------
# Summary
# ---------------------------------------------------------------------------

Write-Step 'Installation summary'
Write-Info "Root:      $Root"
Write-Info "App:       $AppDirectory (git checkout)"
if ($appCommit) {
    Write-Info "Commit:    $appCommit"
}
Write-Info "Venv:      $VenvDirectory"
Write-Info "Data:      $DataDirectory"
Write-Info "Logs:      $LogDirectory (UTF-8, size-rotated)"
Write-Info "Settings:  $SettingsPath (contains the Bearer token and optional model key; SYSTEM/Administrators only)"
Write-Info "Service:   $ServiceName"
Write-Info "Health:    $healthUrl"
Write-Info "Manage:    `"$WinSwExecutable`" {status|start|stop|restart|uninstall}"
Write-Info 'Token:     read it from the settings file in an elevated shell; it is never printed by this script.'

if ($IsDryRun) {
    Write-Ok 'Dry run finished: nothing was changed.'
}
else {
    Write-Ok 'Brew is installed and running as a Windows service.'
}
