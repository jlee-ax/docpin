param(
    [ValidateSet('setup','install','channel','check-update','update','prepare','doctor','start','status','stop','uninstall','rollback')]
    [string]$Action = 'setup',
    [string]$DocPinHome = '',
    [int]$Port = 8765,
    [int]$DoclingPort = 5001,
    [int]$SearchPort = 8888,
    [switch]$Open,
    [switch]$InteractiveSetup,
    [switch]$SelectSetupSettings,
    [switch]$Cancel,
    [ValidateSet('install','later','cancel','opened')]
    [string]$DockerDecision,
    [ValidatePattern('^[0-9a-f]{32}$')]
    [string]$RequestId,
    [ValidatePattern('^[0-9a-f]{32}$')]
    [string]$Approve
)
$ErrorActionPreference = 'Stop'
if ($InteractiveSetup -or $SelectSetupSettings) {
    # Windows CPython monotonic_ns uses the same performance counter. Capture
    # entry before a settings picker, downloading or extracting the bootstrap.
    $setupEntryNs = [long]([decimal]::Floor(([decimal]([Diagnostics.Stopwatch]::GetTimestamp()) * 1000000000) / [Diagnostics.Stopwatch]::Frequency))
}
function Get-ArchiveSha256([string]$Path) {
    $stream = [IO.File]::OpenRead($Path)
    $algorithm = [Security.Cryptography.SHA256]::Create()
    try { return [BitConverter]::ToString($algorithm.ComputeHash($stream)).Replace('-', '').ToLowerInvariant() }
    finally { $stream.Dispose(); $algorithm.Dispose() }
}
function Read-DocPinSetupSettings([string]$Selected, [string]$ManifestHash) {
    if ($selected -notmatch '^[a-zA-Z]:\\' -or [IO.Path]::GetExtension($selected) -ine '.json') {
        throw 'Choose a local DocPin setup settings file.'
    }
    $info = Get-Item -LiteralPath $selected -Force
    if ($info.Length -gt 8192 -or ($info.Attributes -band [IO.FileAttributes]::ReparsePoint)) {
        throw 'Invalid DocPin setup settings file.'
    }
    $options = [IO.File]::ReadAllText($info.FullName, [Text.UTF8Encoding]::new($false,$true)) | ConvertFrom-Json
    $fields = @('schema','release_manifest_sha256','home','port','docling_port','search_port')
    if ($null -eq $options -or $options -isnot [pscustomobject] -or
        (Compare-Object $fields @($options.PSObject.Properties.Name) -CaseSensitive) -or
        ($options.schema -isnot [int] -and $options.schema -isnot [long]) -or $options.schema -ne 1 -or
        $options.release_manifest_sha256 -isnot [string] -or
        $options.release_manifest_sha256 -cne $ManifestHash) {
        throw 'These setup settings do not match this DocPin release.'
    }
    $ports = @($options.port,$options.docling_port,$options.search_port)
    foreach ($value in $ports) {
        if (($value -isnot [long] -and $value -isnot [int]) -or $value -lt 1024 -or $value -gt 65535) {
            throw 'The three DocPin ports must be integers from 1024 to 65535.'
        }
    }
    if (@($ports | Select-Object -Unique).Count -ne 3) { throw 'DocPin requires three different ports.' }
    if ($null -ne $options.home) {
        $invalidHome = 'Use an absolute local Windows installation folder.'
        if ($options.home -isnot [string] -or $options.home -notmatch '^[a-zA-Z]:\\' -or
            $options.home -match '[\x00-\x1F/]|\\\\|[ .](?:\\|$)') { throw $invalidHome }
        $full = [IO.Path]::GetFullPath($options.home)
        $comparison = [StringComparison]::OrdinalIgnoreCase
        if (-not [string]::Equals($full,$options.home,$comparison)) {
            # .NET Framework expands existing 8.3 names, even before a new installation folder.
            $prefix = [IO.Path]::GetPathRoot($full)
            $entered = $options.home.Substring(3).Split([char]'\')
            $expanded = $full.Substring($prefix.Length).Split([char]'\')
            if (-not [string]::Equals($prefix,$options.home.Substring(0,3),$comparison) -or
                $entered.Count -ne $expanded.Count -or
                ([IO.DriveInfo]::new($prefix)).DriveType -notin @('Fixed','Removable','Ram')) { throw $invalidHome }
            $fs = New-Object -ComObject Scripting.FileSystemObject
            for ($i=0; $i -lt $entered.Count; $i++) {
                $prefix = [IO.Path]::Combine($prefix,$expanded[$i])
                $changed = -not [string]::Equals($entered[$i],$expanded[$i],$comparison)
                try { $attrs = [IO.File]::GetAttributes($prefix) }
                catch [IO.FileNotFoundException], [IO.DirectoryNotFoundException] {
                    if ($changed -or $entered[$i] -match '~[0-9]+(?:\.[^.]{1,3})?$') { throw $invalidHome }
                    continue
                }
                if (($attrs -band [IO.FileAttributes]::ReparsePoint) -or
                    -not ($attrs -band [IO.FileAttributes]::Directory)) { throw $invalidHome }
                if ($changed) {
                    $folder = $fs.GetFolder($prefix)
                    if (-not [string]::Equals($folder.Name,$expanded[$i],$comparison) -or
                        -not [string]::Equals($folder.ShortName,$entered[$i],$comparison)) { throw $invalidHome }
                }
            }
        }
    }
    return $options
}
function Remove-DocPinTemporaryDirectory([string]$Path) {
    if ($Path.StartsWith('\\?\')) { $literal=$Path }
    elseif ($Path.StartsWith('\\')) { $literal='\\?\UNC\'+$Path.Substring(2) }
    else { $literal='\\?\'+$Path }
    try {
        try { [IO.Directory]::Delete($literal,$true) }
        catch [IO.DirectoryNotFoundException] { }
        catch [IO.IOException], [System.UnauthorizedAccessException] {
            # .NET can unlink a nested junction and report an error with only the empty root left.
            try { [IO.Directory]::Delete($literal,$false) }
            catch [IO.DirectoryNotFoundException] { }
        }
        try { $null=[IO.File]::GetAttributes($literal) }
        catch [IO.FileNotFoundException] { return }
        catch [IO.DirectoryNotFoundException] { return }
        throw 'The temporary setup directory still exists.'
    } catch {
        Write-Output (ConvertTo-Json -Compress -InputObject @{ok=$false;error='DocPin could not remove its temporary setup directory.'})
        throw
    }
}
$native = if ($env:PROCESSOR_ARCHITEW6432) { $env:PROCESSOR_ARCHITEW6432 } else { $env:PROCESSOR_ARCHITECTURE }
if ($native -ne 'AMD64') { throw 'DocPin supports Windows x64 and Apple Silicon macOS only.' }
if ($InteractiveSetup -or $SelectSetupSettings) {
    if ($Action -ne 'setup' -or $DockerDecision -or $RequestId -or $Cancel -or
        -not [Environment]::UserInteractive -or [Diagnostics.Process]::GetCurrentProcess().SessionId -eq 0) {
        throw 'Open DocPin Setup in your signed-in Windows desktop session.'
    }
    $InteractiveSetup = $true
    $Open = $true
}
if ($SelectSetupSettings) {
    foreach ($name in @('DocPinHome','Port','DoclingPort','SearchPort')) {
        if ($PSBoundParameters.ContainsKey($name)) { throw 'Choose one source of DocPin setup settings.' }
    }
    Add-Type -AssemblyName System.Windows.Forms
    $picker = New-Object System.Windows.Forms.OpenFileDialog
    try {
        $picker.Title = 'Open the DocPin setup settings saved for this request'
        $picker.Filter = 'DocPin setup settings (*.json)|*.json'
        $picker.CheckFileExists = $true
        if ($picker.ShowDialog() -ne 'OK') { exit 0 }
        $selected = $picker.FileName
    } finally { $picker.Dispose() }
    $options = Read-DocPinSetupSettings $selected (Get-ArchiveSha256 (Join-Path $PSScriptRoot 'docpin-release.json'))
    $DocPinHome = $options.home
    $Port = $options.port
    $DoclingPort = $options.docling_port
    $SearchPort = $options.search_port
    $location = if ($DocPinHome) { $DocPinHome } elseif ($env:DOCPIN_HOME) { $env:DOCPIN_HOME } else { 'Recorded installation or default folder' }
    $details = "Installation folder: $location`n`nRequested ports for a new installation:`nDocPin: $Port`nDocument analysis: $DoclingPort`nSearch: $SearchPort`n`nAn existing installation keeps its saved ports."
    if ([Windows.Forms.MessageBox]::Show($details,'Use these DocPin setup settings?','OKCancel','Information','Button2') -ne 'OK') {
        exit 0
    }
}
if (-not $DocPinHome) {
    $DocPinHome = $env:DOCPIN_HOME
}
$cacheHome = if ($DocPinHome) { [IO.Path]::GetFullPath($DocPinHome) } else { Join-Path $env:LOCALAPPDATA 'DocPin' }
$sha = 'c1876a9795d3a94ee49a1499a69cd91e26ca3e2829593f93fa6e4db90d05402b'
$url = 'https://github.com/astral-sh/python-build-standalone/releases/download/20261026/cpython-3.14.10%2B20261026-x86_64-pc-windows-msvc-install_only_stripped.tar.gz'
$temporary = Join-Path ([IO.Path]::GetTempPath()) ('docpin-bootstrap-' + [Guid]::NewGuid().ToString('N'))
$null = New-Item -ItemType Directory -Path $temporary
$exitCode = 1
try {
    $archive = Join-Path $temporary 'python.tar.gz'
    $cache = Join-Path ($cacheHome + '.runtime') ('archives/' + $sha)
    if ((Test-Path -LiteralPath $cache -PathType Leaf) -and ((Get-ArchiveSha256 $cache) -eq $sha)) {
        Copy-Item -LiteralPath $cache -Destination $archive
    } else {
        & "$env:SystemRoot\System32\curl.exe" --fail --location --silent --show-error --proto '=https' --proto-redir '=https' --connect-timeout 20 --max-time 900 --max-filesize 23294761 --output $archive $url
        if ($LASTEXITCODE -ne 0) { throw 'Python bootstrap download failed; existing app was not changed.' }
    }
    if ((Get-ArchiveSha256 $archive) -ne $sha) { throw 'Bootstrap checksum mismatch; nothing was installed.' }
    & "$env:SystemRoot\System32\tar.exe" -xzf $archive -C $temporary
    if ($LASTEXITCODE -ne 0) { throw 'Bootstrap archive could not be extracted.' }
    $arguments = @('-E', '-s', '-B', (Join-Path $PSScriptRoot 'app/scripts/docpin_setup.py'),
                   '--bootstrap-archive', $archive, '--bundle', $PSScriptRoot, $Action,
                   '--port', $Port, '--docling-port', $DoclingPort, '--search-port', $SearchPort)
    if ($DocPinHome) { $arguments += @('--home', [IO.Path]::GetFullPath($DocPinHome)) }
    if ($Open) { $arguments += '--open' }
    if ($InteractiveSetup) { $arguments += @('--interactive-setup', '--native-entry-ns', $setupEntryNs) }
    if ($Cancel) { $arguments += '--cancel' }
    if ($DockerDecision) { $arguments += @('--docker-decision', $DockerDecision) }
    if ($RequestId) { $arguments += @('--request-id', $RequestId) }
    if ($Approve) { $arguments += @('--approve', $Approve) }
    & (Join-Path $temporary 'python/python.exe') @arguments
    $exitCode = $LASTEXITCODE
} finally {
    Remove-DocPinTemporaryDirectory $temporary
}
exit $exitCode
