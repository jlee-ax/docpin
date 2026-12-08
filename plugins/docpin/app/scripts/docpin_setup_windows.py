"""Windows prerequisites and the consent-bound, interactive Docker setup continuation."""
from __future__ import annotations

import ctypes
from ctypes import wintypes
from datetime import datetime, timezone
import hashlib
import json
import os
from pathlib import Path, PureWindowsPath
import re
import shutil
import subprocess
import tempfile
import time
import xml.etree.ElementTree as ET
import zipfile

from docpin_docker_desktop import ps_command, run_ps
from docpin_first_setup import plugin_files
import docpin_manage as manager
import docpin_toolchain as toolchain


SID = re.compile(r"S-1-\d+(?:-\d+){1,15}")
NONCE = re.compile(r"[0-9a-f]{32}")
MIN_WSL = (2, 1, 5)
TASK_FOLDER = "DocPin First Setup"
FILES = ("request.json", "candidate.zip", "python.tar.gz", "claimed.1", "claimed.2")


def _token_dwords(*fields):
    """Query fixed-size values from this process's primary token, using TOKEN_QUERY only."""
    kernel = ctypes.WinDLL("kernel32", use_last_error=True)
    security = ctypes.WinDLL("advapi32", use_last_error=True)
    kernel.GetCurrentProcess.argtypes = []
    kernel.GetCurrentProcess.restype = wintypes.HANDLE
    security.OpenProcessToken.argtypes = [wintypes.HANDLE, wintypes.DWORD, ctypes.POINTER(wintypes.HANDLE)]
    security.OpenProcessToken.restype = wintypes.BOOL
    security.GetTokenInformation.argtypes = [wintypes.HANDLE, ctypes.c_int, ctypes.c_void_p, wintypes.DWORD,
                                             ctypes.POINTER(wintypes.DWORD)]
    security.GetTokenInformation.restype = wintypes.BOOL
    kernel.CloseHandle.argtypes = [wintypes.HANDLE]
    kernel.CloseHandle.restype = wintypes.BOOL
    token = wintypes.HANDLE()
    if not security.OpenProcessToken(kernel.GetCurrentProcess(), 0x0008, ctypes.byref(token)):  # TOKEN_QUERY
        raise ctypes.WinError(ctypes.get_last_error())
    try:
        values = []
        for field in fields:
            value, size = wintypes.DWORD(), wintypes.DWORD()
            if not security.GetTokenInformation(token, field, ctypes.byref(value), ctypes.sizeof(value), ctypes.byref(size)):
                raise ctypes.WinError(ctypes.get_last_error())
            if size.value != ctypes.sizeof(value):
                raise manager.ManageError("Windows returned incomplete process token information")
            values.append(value.value)
        return values
    finally:
        kernel.CloseHandle(token)


def is_app_container() -> bool:
    flag, = _token_dwords(29)  # TokenIsAppContainer
    if flag not in (0, 1):
        raise manager.ManageError("Windows returned an invalid AppContainer token result")
    return bool(flag)


def require_standard_resume():
    elevation_type, elevated = _token_dwords(18, 20)  # TokenElevationType, TokenElevation
    if (elevation_type, elevated) == (1, 1):  # Default + elevated: no linked standard token
        raise manager.ManageError("This Windows account runs with administrator privileges at sign-in. "
                                  "DocPin needs a standard sign-in to continue Docker installation after a restart. "
                                  "Open DocPin Setup from a Windows account with a standard desktop session.")
    if (elevation_type, elevated) not in ((1, 0), (2, 1), (3, 0)):
        raise manager.ManageError("Windows could not verify a standard sign-in for restarting Docker setup")


def setup_handoff(home, ports):
    defaults = {"app": 8765, "docling": 5001, "search": 8888}
    ports = {name: default if ports[name] is None else ports[name] for name, default in defaults.items()}
    if not home and ports == defaults:
        return {"state": "windows_user_setup_required", "launcher": "DocPin Setup.cmd",
                "message": "Open the installed DocPin plugin folder in File Explorer and choose DocPin Setup.cmd."}
    guidance = {"state": "windows_user_setup_required", "launcher": "DocPin Setup with Settings.cmd",
                "message": "Save the settings object as a JSON file, then open DocPin Setup with Settings.cmd "
                           "in the installed DocPin plugin folder and select that file."}
    folder = str(home) if home else None
    if folder is not None and (not re.match(r"^[a-zA-Z]:\\", folder) or re.search(r"[\x00-\x1f]", folder)
                               or ".." in PureWindowsPath(folder).parts or str(PureWindowsPath(folder)) != folder):
        return {**guidance, "message": "Correct the installation folder and request setup again.",
                "error": "Use an absolute local Windows installation folder."}
    if (any(type(port) is not int or not 1024 <= port <= 65535 for port in ports.values())
            or len(set(ports.values())) != 3):
        return {**guidance, "message": "Correct the ports and request setup again.",
                "error": "The three setup ports must be distinct integers from 1024 to 65535."}
    # Read only the manifest beside the running product. Never resolve the requested home in this process.
    manifest = Path(__file__).resolve().parents[2] / "docpin-release.json"
    try:
        digest = toolchain.digest(manifest)
    except OSError:
        return {**guidance, "message": "Check the installed DocPin plugin and request setup again.",
                "error": "The installed DocPin release manifest could not be read."}
    settings = {"schema": 1, "release_manifest_sha256": digest, "home": folder,
                "port": ports["app"], "docling_port": ports["docling"], "search_port": ports["search"]}
    return {**guidance, "settings": settings}


def _message_box(message, flags):
    show = ctypes.WinDLL("user32", use_last_error=True).MessageBoxW
    show.argtypes = [wintypes.HWND, wintypes.LPCWSTR, wintypes.LPCWSTR, wintypes.UINT]
    show.restype = ctypes.c_int
    answer = show(None, message, "DocPin Setup", flags)
    if not answer:
        raise ctypes.WinError(ctypes.get_last_error())
    return answer


def confirm_desktop_install(previous_uninstall):
    message = ("Install Docker Desktop for your Windows account so DocPin can analyze documents and run search?\n\n"
               "DocPin will use the official Docker installer and prepare WSL 2 if needed. "
               "Windows or Docker may ask you to approve a change or accept terms. "
               "If a restart is needed, sign back in to the same Windows account. Setup will continue and "
               "open DocPin in your default browser, even if Codex is closed.")
    if previous_uninstall:
        message += "\n\nWindows needs a restart to finish removing the previous Docker Desktop installation."
    return _yes_no(message)


def _yes_no(message):
    answer = _message_box(message, 0x004 | 0x020 | 0x100)  # MB_YESNO | MB_ICONQUESTION | MB_DEFBUTTON2
    if answer not in (6, 7, 2):  # IDYES, IDNO, IDCANCEL
        raise manager.ManageError("Windows could not confirm your setup choice")
    return answer == 6


def notify_restart(previous_uninstall):
    reason = (" to finish removing the previous Docker Desktop installation" if previous_uninstall
              else " to continue installing DocPin")
    _message_box("Save your work and restart Windows" + reason + ". Setup will continue when you sign back in. "
                 "To cancel before restarting, open this DocPin installer again with the same settings.", 0x040)


def confirm_cancel_restart(home):
    return _yes_no(f"Cancel the DocPin setup waiting for a Windows restart?\n\nInstallation folder: {home}\n\n"
                   "Yes cancels the scheduled continuation. No keeps it so setup can finish when you restart "
                   "and sign back in to the same Windows account.")


def notify_resume_result(state):
    messages = {
        "setup_in_progress": "The original DocPin setup is continuing. It will open DocPin in the default browser when it is ready.",
        "complete": "The original DocPin setup has finished and opened DocPin in your browser.",
        "cancelled": "The original DocPin setup was cancelled.",
        "superseded": "Another setup request has replaced the original DocPin setup.",
    }
    _message_box(messages[state], 0x040)


def confirm_existing_ports(home, requested, saved):
    labels = (("app", "DocPin"), ("docling", "Document analysis"), ("search", "Search"))
    lines = [f"{label}: requested {requested[key]}, saved {saved[key]}" for key, label in labels]
    return _yes_no(f"Continue with the saved ports for this existing DocPin installation?\n\n"
                   f"Installation folder: {home}\n\n" + "\n".join(lines))


def notify_window(url):
    _message_box("DocPin is running. If its browser window is closed, open " + url, 0x040)


def notify_failure(detail):
    _message_box("DocPin setup could not finish.\n\n" + str(detail)[:1600], 0x010)


def _ps_value(expression: str) -> str:
    result = run_ps("[Console]::OutputEncoding=[Text.UTF8Encoding]::new($false); " + expression)
    if result.returncode:
        raise manager.ManageError("Windows could not verify the requested system information")
    return result.stdout.strip()


def user_sid() -> str:
    value = _ps_value("[Security.Principal.WindowsIdentity]::GetCurrent().User.Value")
    if not SID.fullmatch(value):
        raise manager.ManageError("Unable to identify the signed-in Windows user")
    return value


def boot_id() -> str:
    value = _ps_value("(Get-CimInstance Win32_OperatingSystem).LastBootUpTime.ToUniversalTime().Ticks")
    if not re.fullmatch(r"[0-9]{15,19}", value):
        raise manager.ManageError("Unable to identify the current Windows boot")
    return value


def _vmp_enabled() -> bool:
    # Win32_OptionalFeature can be queried by the installing user without elevation.
    value = _ps_value("(Get-CimInstance Win32_OptionalFeature -Filter "
                      "\"Name='VirtualMachinePlatform'\").InstallState")
    if value not in ("1", "2", "3"):
        raise manager.ManageError("Windows could not establish the Virtual Machine Platform feature state")
    return value == "1"


def _wsl_version():
    # The inbox WSL stub can offer to install software and wait for a key even
    # for --version. Only invoke it when the servicing package is actually present.
    installed = _ps_value(
        "$svc=Get-CimInstance Win32_Service -Filter \"Name='WslService'\" -Property Name; "
        "$msi=Test-Path -LiteralPath (Join-Path ([Environment]::GetFolderPath('ProgramFiles')) 'WSL/wsl.exe'); "
        "$store=Get-AppxPackage -Name MicrosoftCorporationII.WindowsSubsystemForLinux; "
        "if ($svc -or $msi -or $store) {'present'} else {'absent'}")
    if installed == "absent":
        return None
    if installed != "present":
        raise manager.ManageError("Windows could not establish whether the WSL package is installed")
    binary = Path(os.environ["SYSTEMROOT"]) / "System32/wsl.exe"
    result = subprocess.run([str(binary), "--version"], capture_output=True, stdin=subprocess.DEVNULL,
                            timeout=25, creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0))
    if result.returncode:
        raise manager.ManageError("The installed WSL package could not report its version")
    raw = result.stdout
    text = raw.decode("utf-16-le" if b"\0" in raw or raw.startswith(b"\xff\xfe") else "utf-8-sig",
                      errors="replace").lstrip("\ufeff").strip()
    first = text.splitlines()[0] if text else ""
    match = re.search(r"(?i)WSL[^0-9\n]{0,80}(\d+)\.(\d+)\.(\d+)(?:\.\d+)?\s*$", first)
    if not match:
        raise manager.ManageError("Windows returned an unrecognized WSL version")
    return tuple(map(int, match.groups()))


def wsl_action():
    if not _vmp_enabled():
        return "install"
    version = _wsl_version()
    if version is None:
        return "install"
    return "update" if version < MIN_WSL else None


def _native_elevated(filename: str, arguments: tuple[str, ...]) -> bool:
    # Only the named Microsoft executable receives elevation, with fixed arguments.
    flags = ",".join("'" + arg + "'" for arg in arguments)
    result = run_ps(
        f"$p=Start-Process -FilePath (Join-Path $env:SystemRoot 'System32/{filename}') "
        f"-ArgumentList @({flags}) -Verb RunAs -PassThru -Wait; exit $p.ExitCode", timeout=1200)
    if result.returncode not in (0, 3010, 1641):
        raise manager.ManageError(f"The Windows prerequisite was cancelled or failed (exit {result.returncode})")
    return result.returncode in (3010, 1641)


def prepare_wsl(action: str, check=lambda: None) -> bool:
    if action not in ("install", "update"):
        raise manager.ManageError("Unknown WSL preparation step")
    vmp = _vmp_enabled()
    version = _wsl_version()
    if version is None:
        if action != "install":
            raise manager.ManageError("WSL installation state changed during setup")
        check()
        restart = _native_elevated("wsl.exe", ("--install", "--no-distribution"))
        return restart or not vmp
    if not vmp:
        if action != "install":
            raise manager.ManageError("The required Windows feature state changed during setup")
        check()
        _native_elevated("dism.exe", ("/Online", "/Enable-Feature", "/FeatureName:VirtualMachinePlatform",
                                     "/All", "/NoRestart"))
    if version < MIN_WSL:
        check()
        restart = _native_elevated("wsl.exe", ("--update",))
        return restart or not vmp
    return not vmp


def _stage_path(nonce: str) -> Path:
    if not NONCE.fullmatch(nonce):
        raise manager.ManageError("Invalid DocPin setup request ID")
    local = Path(_ps_value("[Environment]::GetFolderPath('LocalApplicationData')"))
    if not local.is_absolute() or str(local).startswith("\\\\"):
        raise manager.ManageError("A local per-user AppData directory is required for reboot recovery")
    return manager.safe_path(local / TASK_FOLDER / nonce)


def _binding(request) -> dict:
    keys = ("id", "user", "release", "package_sha256", "home", "expires_at", "ports")
    value = {key: request.get(key) for key in keys}
    if request.get("native_ui") is True:
        value["native_ui"] = True
    if (any(not isinstance(value[key], str) for key in ("id", "user", "release", "package_sha256", "home")) or
            not NONCE.fullmatch(value["id"]) or not SID.fullmatch(value["user"]) or
            not manager.HEX.fullmatch(value["release"]) or not manager.HEX.fullmatch(value["package_sha256"]) or
            type(value["expires_at"]) is not int):
        raise manager.ManageError("Invalid Windows setup binding")
    if value["user"] != user_sid():
        raise manager.ManageError("Only the Windows user who approved setup can continue it")
    home = manager.safe_path(Path(value["home"]))
    if str(home) != value["home"] or str(home).startswith("\\\\"):
        raise manager.ManageError("The Windows setup target must be an absolute local path")
    ports = value["ports"]
    if (not isinstance(ports, dict) or set(ports) != {"app", "docling", "search"} or
            any(type(port) is not int or not 1024 <= port <= 65535 for port in ports.values()) or
            len(set(ports.values())) != 3):
        raise manager.ManageError("The approved Windows setup ports are invalid")
    return value


def _freeze_bundle(bundle: Path, release: dict, target: Path, expected_package: str):
    verified = manager.verify_bundle(bundle)
    if verified["payload_sha256"] != release["payload_sha256"] or verified["version"] != release["version"]:
        raise manager.ManageError("DocPin release changed during Docker setup")
    inventory = plugin_files(bundle, verified)
    if manager.payload_digest(inventory) != expected_package:
        raise manager.ManageError("The DocPin plugin package changed after Docker setup was approved")
    python_item = None
    with zipfile.ZipFile(target, "x", compression=zipfile.ZIP_STORED) as output:
        for rel, expected in sorted(inventory.items()):
            data = manager.safe_path(bundle / rel).read_bytes()
            if hashlib.sha256(data).hexdigest() != expected:
                raise manager.ManageError("A DocPin file changed before staging")
            if rel == "docpin-release.json" and {**json.loads(data), "payload_bytes": verified["payload_bytes"]} != verified:
                raise manager.ManageError("The DocPin release manifest changed before staging")
            output.writestr(rel, data)
            if rel == "app/scripts/docpin_toolchain.json":
                python_item = json.loads(data)["platforms"]["win32-x64"]["python"]
    if (not isinstance(python_item, dict) or python_item.get("executable") != "python/python.exe"
            or python_item.get("format") != "tar.gz" or type(python_item.get("size")) is not int
            or not 0 < python_item["size"] < 100 * 1024**2
            or not manager.HEX.fullmatch(str(python_item.get("sha256", "")))):
        raise manager.ManageError("The approved bundle lacks a pinned Windows Python bootstrap")
    return python_item


# This is the entire scheduled action. No command or executable is read from
# the consent journal. Only validated ASCII IDs and hashes are inserted here.
# Untrusted paths from the approved JSON are passed as individual .exe arguments.
_RESUME = r"""
$ErrorActionPreference='Stop'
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
$identity=[Security.Principal.WindowsIdentity]::GetCurrent()
if ($identity.User.Value -cne '@SID@') { exit 2 }
$principal=[Security.Principal.WindowsPrincipal]::new($identity)
if ($principal.IsInRole([Security.Principal.WindowsBuiltInRole]::Administrator)) { exit 2 }
if ([DateTimeOffset]::UtcNow.ToUnixTimeSeconds() -ge @EXPIRES@) { exit 2 }
$boot=(Get-CimInstance Win32_OperatingSystem).LastBootUpTime.ToUniversalTime().Ticks
if ($boot -eq @BOOT@) { exit 0 }
$stage=Join-Path ([Environment]::GetFolderPath('LocalApplicationData')) 'DocPin First Setup\@ID@'
foreach ($p in @((Split-Path $stage),$stage)) {
    if (([IO.File]::GetAttributes($p) -band [IO.FileAttributes]::ReparsePoint) -ne 0) { exit 3 }
}
# Each actual boot can claim only once. The second slot is reserved for a
# subsequent reboot specifically requested by the official Docker installer.
$claimed=$false
foreach ($slot in 1,2) {
    $path=Join-Path $stage ('claimed.'+$slot)
    if ([IO.File]::Exists($path)) {
        if ([IO.File]::ReadAllText($path) -eq [string]$boot) { exit 0 }
        continue
    }
    $claim=[IO.File]::Open($path,[IO.FileMode]::CreateNew)
    try {
        $bytes=[Text.Encoding]::ASCII.GetBytes([string]$boot)
        $claim.Write($bytes,0,$bytes.Length)
        $claim.Flush($true)
    } finally { $claim.Dispose() }
    $claimed=$true
    break
}
if (-not $claimed) { exit 2 }
@NATIVE_TRY@$work=Join-Path ([IO.Path]::GetTempPath()) ('docpin-resume-'+[Guid]::NewGuid().ToString('N'))
$code=1
$pending=$false
$workCreated=$false
try {
    $null=New-Item -ItemType Directory -Path $work -ErrorAction Stop
    $workCreated=$true
    foreach ($file in @('request.json','candidate.zip','python.tar.gz')) {
        $src=Join-Path $stage $file
        if (([IO.File]::GetAttributes($src) -band [IO.FileAttributes]::ReparsePoint) -ne 0) { throw 'Unexpected setup link' }
        [IO.File]::Copy($src,(Join-Path $work $file))
    }
    $cfg=Join-Path $work 'request.json'
    $bundle=Join-Path $work 'candidate.zip'
    $archive=Join-Path $work 'python.tar.gz'
    if ((Get-FileHash -LiteralPath $cfg -Algorithm SHA256).Hash -ne '@CFG@') { throw 'Setup binding changed' }
    $r=[IO.File]::ReadAllText($cfg) | ConvertFrom-Json
    if ((Get-FileHash -LiteralPath $archive -Algorithm SHA256).Hash -ne $r.python_sha256 -or
        (Get-FileHash -LiteralPath $bundle -Algorithm SHA256).Hash -ne $r.candidate_sha256) { throw 'Setup files changed' }
    & (Join-Path $env:SystemRoot 'System32/tar.exe') -xzf $archive -C $work
    if ($LASTEXITCODE -ne 0) { throw 'Private Python extraction failed' }
    Add-Type -AssemblyName System.IO.Compression.FileSystem
    $root=Join-Path $work 'candidate'
    [IO.Compression.ZipFile]::ExtractToDirectory($bundle,$root)
    $python=Join-Path $work 'python/python.exe'
    $setup=Join-Path $root 'app/scripts/docpin_setup.py'
    Write-Host 'Continuing your approved DocPin installation'
    $argsForSetup=@('-E','-s','-B',$setup,'--home',$r.home,'--bundle',$root,'--bootstrap-archive',$archive,
                    'setup','--docker-decision','resume','--request-id',$r.id,'--port',$r.ports.app,
                    '--docling-port',$r.ports.docling,'--search-port',$r.ports.search,'--open')
    $lastLine=''
    & $python @argsForSetup | ForEach-Object { $lastLine=[string]$_; Write-Host $lastLine }
    $code=$LASTEXITCODE
    if ($code -eq 0) {
        $code=1
        if ($lastLine.TrimStart().StartsWith('{')) {
            $result=ConvertFrom-Json -InputObject $lastLine -ErrorAction Stop
            if ($result.ok -is [bool] -and $result.ok -and $result.request_id -is [string] -and
                $result.request_id -ceq '@ID@' -and $result.state -is [string]) {
                $pending=($slot -eq 1 -and $result.state -ceq 'restart_pending' -and
                          [DateTimeOffset]::UtcNow.ToUnixTimeSeconds() -lt @EXPIRES@)
                if ($pending -or $result.state -cin @('opened_in_browser','already_completed')) { $code=0 }
            }
        }
    }
} finally {
    try {
        if (-not $pending) {
            $service=New-Object -ComObject 'Schedule.Service'
            $service.Connect()
            $folder=$service.GetFolder('\')
            try {
                $task=$folder.GetTask('DocPin First Setup @ID@')
                if ($task.Definition.RegistrationInfo.Source -cne '@SOURCE@') { throw 'Setup task identity changed' }
                $folder.DeleteTask('DocPin First Setup @ID@',0)
            } catch { if ($_.Exception.GetBaseException().HResult -ne -2147024894) { throw } }
            if ([IO.Directory]::Exists($stage)) {
                foreach ($name in @('request.json','candidate.zip','python.tar.gz','claimed.1','claimed.2')) { [IO.File]::Delete((Join-Path $stage $name)) }
                [IO.Directory]::Delete($stage)
            }
        }
    } finally {
        if ($workCreated) { Remove-DocPinTemporaryDirectory $work }
    }
}
@NATIVE_NOTICE@exit $code
""".strip()


_NATIVE_RESUME_NOTICE = """} catch {
    $code=1
    Write-Error -ErrorRecord $_ -ErrorAction Continue
}
if ($code -ne 0 -or $pending) {
    Add-Type -AssemblyName System.Windows.Forms
    if ($code -ne 0) {
        $text='DocPin setup could not finish after the restart. Check the messages in the setup window.'
        $icon=[System.Windows.Forms.MessageBoxIcon]::Error
    } else {
        $text='Save your work and restart Windows again. DocPin setup will continue when you sign back in.'
        $icon=[System.Windows.Forms.MessageBoxIcon]::Information
    }
    $null=[System.Windows.Forms.MessageBox]::Show($text,'DocPin Setup',[System.Windows.Forms.MessageBoxButtons]::OK,$icon)
}
"""


def _source(binding):
    digest = manager.payload_digest(binding)
    return f"DocPin First Setup/{binding['id']}/{digest}"


def _task_xml(binding, cfg_hash, boot):
    # A logon trigger for this SID, no password and no administrative token.
    task = ET.Element("Task", version="1.3", xmlns="http://schemas.microsoft.com/windows/2004/02/mit/task")
    info = ET.SubElement(task, "RegistrationInfo")
    ET.SubElement(info, "Description").text = "Finish the Docker setup approved for DocPin after this Windows restart."
    ET.SubElement(info, "Source").text = _source(binding)
    trigger = ET.SubElement(ET.SubElement(task, "Triggers"), "LogonTrigger")
    until = datetime.fromtimestamp(binding["expires_at"], timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")
    ET.SubElement(trigger, "EndBoundary").text = until
    ET.SubElement(trigger, "UserId").text = binding["user"]
    principal = ET.SubElement(ET.SubElement(task, "Principals"), "Principal", id="Owner")
    ET.SubElement(principal, "UserId").text = binding["user"]
    ET.SubElement(principal, "LogonType").text = "InteractiveToken"
    ET.SubElement(principal, "RunLevel").text = "LeastPrivilege"
    settings = ET.SubElement(task, "Settings")
    for key, value in (("MultipleInstancesPolicy", "IgnoreNew"), ("DisallowStartIfOnBatteries", "false"),
                       ("StopIfGoingOnBatteries", "false"), ("AllowStartOnDemand", "false"),
                       ("DeleteExpiredTaskAfter", "PT1M"), ("ExecutionTimeLimit", "PT3H")):
        ET.SubElement(settings, key).text = value
    action = ET.SubElement(ET.SubElement(task, "Actions", Context="Owner"), "Exec")
    ET.SubElement(action, "Command").text = ps_command()
    native_ui = binding.get("native_ui") is True
    script = _RESUME.replace("@NATIVE_TRY@", "try {\n" if native_ui else "")
    script = script.replace("@NATIVE_NOTICE@", _NATIVE_RESUME_NOTICE if native_ui else "")
    fields = {"SID": binding["user"], "EXPIRES": str(binding["expires_at"]), "BOOT": boot,
              "ID": binding["id"], "CFG": cfg_hash, "SOURCE": _source(binding)}
    for name, value in fields.items():
        script = script.replace("@" + name + "@", value)
    # The native command line accepts one final PowerShell -Command argument.
    # The fixed launcher contains no embedded double quotes.
    ET.SubElement(action, "Arguments").text = '-NoLogo -NoProfile -NonInteractive -Command "' + script + '"'
    return ET.tostring(task, encoding="unicode")


def _task(binding, xml=None, *, inspect=False):
    # GetTask throws HRESULT_FROM_WIN32(ERROR_FILE_NOT_FOUND) for an absent task.
    # An unavailable service or a differently owned registration must stay visible.
    script = r"""
$s=New-Object -ComObject 'Schedule.Service'
$s.Connect()
$f=$s.GetFolder('\')
try { $task=$f.GetTask($env:DOCPIN_TASK_NAME) }
catch { if ($_.Exception.GetBaseException().HResult -ne -2147024894) { throw }; $task=$null }
if ($null -ne $task -and $task.Definition.RegistrationInfo.Source -cne $env:DOCPIN_TASK_SOURCE) { exit 2 }
"""
    env = {"DOCPIN_TASK_NAME": "DocPin First Setup " + binding["id"], "DOCPIN_TASK_SOURCE": _source(binding)}
    if inspect:
        env["DOCPIN_TASK_SID"] = binding["user"]
        script += r"""
if ($null -ne $task) {
    $definition=$task.Definition
    $principal=$definition.Principal
    $action=$definition.Actions.Item(1)
    $trigger=$definition.Triggers.Item(1)
    $owner=@($env:DOCPIN_TASK_SID,[Security.Principal.WindowsIdentity]::GetCurrent().Name)
    $eligible=($task.Enabled -and $principal.LogonType -eq 3 -and $principal.RunLevel -eq 0 -and
        $principal.UserId -in $owner -and $definition.Triggers.Count -eq 1 -and $trigger.Type -eq 9 -and
        $trigger.Enabled -and $trigger.UserId -in $owner -and $definition.Actions.Count -eq 1 -and $action.Type -eq 0)
    [Console]::OutputEncoding=[Text.UTF8Encoding]::new($false)
    [pscustomobject]@{eligible=[bool]$eligible;command=$action.Path;arguments=$action.Arguments;state=[int]$task.State} | ConvertTo-Json -Compress
}
"""
    elif xml is None:
        script += ("if ($null -ne $task) { try { $f.DeleteTask($env:DOCPIN_TASK_NAME,0) } "
                   "catch { if ($_.Exception.GetBaseException().HResult -ne -2147024894) { throw } } }")
    else:
        env["DOCPIN_TASK_XML"] = xml
        # TASK_CREATE=2 refuses to replace an existing task; INTERACTIVE_TOKEN=3.
        script += ("if ($null -ne $task) { exit 3 }; "
                   "$null=$f.RegisterTask($env:DOCPIN_TASK_NAME,$env:DOCPIN_TASK_XML,2,$null,$null,3,$null)")
    result = run_ps(script, env)
    if result.returncode == 2:
        raise manager.ManageError("A different Windows task uses this name; it was preserved")
    if result.returncode:
        raise manager.ManageError("Windows could not verify or change this user's DocPin resume registration")
    if inspect and result.stdout.strip():
        return json.loads(result.stdout)
    return None


def _stage_config(stage, binding):
    # Refuse unexpected entries or aliases before reading or removing any files.
    if not stage.exists():
        return None
    if not stage.is_dir():
        raise manager.ManageError("The Windows recovery directory was replaced")
    for path in stage.iterdir():
        manager.safe_path(path)
        if path.name not in FILES or not path.is_file() or path.stat().st_nlink != 1:
            raise manager.ManageError("The Windows recovery directory contains an unowned file")
    config = stage / "request.json"
    if not config.exists():
        return None
    try:
        record = manager.read_json(config, maximum=16384)
    except manager.ManageError:
        return None
    if any(key in record and record[key] != value for key, value in binding.items()):
        raise manager.ManageError("The stored Windows request belongs to a different setup")
    return record if binding.keys() <= record.keys() else None


def resume_available(request) -> bool:
    """Check the real task and the bytes its action will authenticate, without modifying either."""
    binding = _binding(request)
    stage = _stage_path(binding["id"])
    try:
        return _can_resume(stage, binding, request)
    except FileNotFoundError:
        # Task cleanup may race a new setup's read-only check.
        return False


def _can_resume(stage, binding, request):
    record = _stage_config(stage, binding)
    if (not record or time.time() >= binding["expires_at"] or
            not isinstance(record.get("registration_boot"), str) or
            not re.fullmatch(r"[0-9]{15,19}", record["registration_boot"])):
        return False
    cfg_hash = toolchain.digest(stage / "request.json")
    expected = ET.fromstring(_task_xml(binding, cfg_hash, record["registration_boot"]))
    command = expected.findtext(".//{*}Command")
    arguments = expected.findtext(".//{*}Arguments")
    for name, field, limit in (("python.tar.gz", "python_sha256", 100 * 1024**2),
                               ("candidate.zip", "candidate_sha256", 560 * 1024**2)):
        path = stage / name
        if not path.is_file() or not 0 < path.stat().st_size <= limit or toolchain.digest(path) != record.get(field):
            return False
    # The task becomes running before it can create a claim. Observe claim
    # files first so a new claim can never be paired with an earlier ready state.
    can_wait = _can_wait_for_logon(stage, request)
    for _ in range(3):  # Two logon slots can change during the inspection.
        live = _task(binding, inspect=True)
        if (not live or live.get("eligible") is not True or not isinstance(live.get("command"), str)
                or not isinstance(live.get("arguments"), str) or live["command"].casefold() != command.casefold()
                or live["arguments"].replace("\r\n", "\n") != arguments):
            return False
        if live.get("state") == 4:  # Running with the authenticated action and files.
            return True
        if live.get("state") not in (2, 3):
            return False
        after = _can_wait_for_logon(stage, request)
        if after == can_wait:
            return can_wait
        can_wait = after
    raise manager.ManageError("The Windows setup claims kept changing during inspection")


def _can_wait_for_logon(stage, request):
    if (stage / "claimed.2").exists():
        return False
    first = stage / "claimed.1"
    if first.exists():
        # A forcibly stopped launcher might not execute finally. A spent claim
        # can wait for another boot only after a genuine Docker restart handoff.
        saved_boot = request.get("boot")
        if not isinstance(saved_boot, str) or not re.fullmatch(r"[0-9]{15,19}", saved_boot):
            return False
        waiting = (request.get("phase") == "docker_restart" or
                   request.get("phase") == "docker_installer" and boot_id() != saved_boot)
        return (request.get("resume_count") == 1 and waiting and first.stat().st_size <= 19
                and first.read_bytes() == saved_boot.encode("ascii"))
    return True


def _remove_files(stage: Path):
    if stage.exists():
        for name in FILES:
            manager.safe_path(stage / name).unlink(missing_ok=True)
        try:
            stage.rmdir()
        except FileNotFoundError:
            pass


def register_resume(home, bundle, release, request, python_archive):
    binding = _binding(request)
    if (binding["home"] != str(manager.safe_path(home)) or release["payload_sha256"] != binding["release"] or
            not time.time() < binding["expires_at"] <= time.time() + 86400):
        raise manager.ManageError("The Windows setup approval is expired or belongs to another target")
    boot = boot_id()
    stage = _stage_path(binding["id"])
    if stage.is_relative_to(bundle) or stage.is_relative_to(Path(tempfile.gettempdir()).resolve()):
        raise manager.ManageError("Windows setup recovery requires durable local storage")
    stage.parent.mkdir(parents=True, exist_ok=True, mode=0o700)
    # Exclusive creation also prevents a second caller from replacing an approved candidate.
    stage.mkdir(mode=0o700)
    try:
        item = _freeze_bundle(bundle, release, stage / "candidate.zip", binding["package_sha256"])
        archive = python_archive or toolchain.tools_home(home) / "archives" / item["sha256"]
        if not toolchain.archive_valid(archive, item):
            raise manager.ManageError("The pinned Windows Python bootstrap archive is unavailable")
        saved = stage / "python.tar.gz"
        shutil.copyfile(archive, saved)
        if not toolchain.archive_valid(saved, item):
            raise manager.ManageError("The frozen Windows bootstrap checksum did not match")
        candidate = {**binding, "registration_boot": boot, "python_sha256": item["sha256"],
                     "candidate_sha256": toolchain.digest(stage / "candidate.zip")}
        manager.write_json(stage / "request.json", candidate)
        xml = _task_xml(binding, toolchain.digest(stage / "request.json"), boot)
        _task(binding, xml)
    except BaseException:
        _remove_files(stage)
        raise


def unregister_resume(request):
    binding = _binding(request)
    stage = _stage_path(binding["id"])
    _stage_config(stage, binding)
    _task(binding)
    _remove_files(stage)
