param(
    [ValidateSet('setup','install','update','prepare','doctor','start','status','stop','uninstall','rollback')]
    [string]$Action = 'setup',
    [string]$DocPinHome = '',
    [int]$Port = 8765,
    [int]$DoclingPort = 5001,
    [int]$SearchPort = 8888,
    [switch]$Open,
    [switch]$Cancel,
    [ValidateSet('install','later','cancel','opened')]
    [string]$DockerDecision,
    [ValidatePattern('^[0-9a-f]{32}$')]
    [string]$RequestId
)
$ErrorActionPreference = 'Stop'
function Get-ArchiveSha256([string]$Path) {
    $stream = [IO.File]::OpenRead($Path)
    $algorithm = [Security.Cryptography.SHA256]::Create()
    try { return [BitConverter]::ToString($algorithm.ComputeHash($stream)).Replace('-', '').ToLowerInvariant() }
    finally { $stream.Dispose(); $algorithm.Dispose() }
}
function Remove-DocPinTemporaryDirectory([string]$Path) {
    if ($Path.StartsWith('\\?\')) { $literal=$Path }
    elseif ($Path.StartsWith('\\')) { $literal='\\?\UNC\'+$Path.Substring(2) }
    else { $literal='\\?\'+$Path }
    try {
        try { [IO.Directory]::Delete($literal,$true) }
        catch [IO.DirectoryNotFoundException] { }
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
    if ($Cancel) { $arguments += '--cancel' }
    if ($DockerDecision) { $arguments += @('--docker-decision', $DockerDecision) }
    if ($RequestId) { $arguments += @('--request-id', $RequestId) }
    & (Join-Path $temporary 'python/python.exe') @arguments
    $exitCode = $LASTEXITCODE
} finally {
    Remove-DocPinTemporaryDirectory $temporary
}
exit $exitCode
