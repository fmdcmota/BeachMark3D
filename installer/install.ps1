# Installs BeachMark3D for the person who runs it, or with -Remove takes it away again.
# No administrator rights are needed. Everything it writes is below -Dir, in the Start menu,
# on the desktop if asked, and below HKEY_CURRENT_USER\Software.
[CmdletBinding()]
param(
    [switch]$Remove,
    [string]$Dir,          # where the program goes
    [string]$Python,       # the Python to use
    [switch]$Desktop,      # an icon on the desktop as well
    [switch]$Yes,          # do not ask before numpy is downloaded
    [switch]$Offline,      # never download
    [switch]$Everything,   # with -Remove: the settings and recent designs as well
    # For trying it out without touching the real ones.
    [string]$MenuDir = [Environment]::GetFolderPath('Programs'),
    [string]$DesktopDir = [Environment]::GetFolderPath('Desktop'),
    [string]$Data = (Join-Path $env:LOCALAPPDATA 'BeachMark3D'),
    [string]$RegistryFile  # write the registry entries to this file instead
)
$ErrorActionPreference = 'Stop'
$here = $PSScriptRoot
$marker = 'installed.json'
$word = 'BeachMark3D install'  # in the record, so that another program's is not taken for ours
$apps = 'Software\Microsoft\Windows\CurrentVersion\Uninstall\BeachMark3D'
$classes = 'Software\Classes'
$env:PYTHONPATH = $null
$env:PYTHONHOME = $null

# Folders are made full here, as removing moves to TEMP before it deletes: a name like "My App"
# would then mean another folder. A backslash at the end would eat the quote after it in the
# command that the list of apps runs.
function Get-Full([string]$folder) {
    if (-not $folder) { return $folder }
    $full = $ExecutionContext.SessionState.Path.GetUnresolvedProviderPathFromPSPath($folder)
    if ($full.Length -gt 3) { $full = $full.TrimEnd('\') }
    return $full
}
$Dir = Get-Full $Dir
$Data = Get-Full $Data

function Stop-Install([string]$why) {
    Write-Host ''
    Write-Host $why
    exit 1
}

# ------------------------------------------------------------- the registry, or its stand-in

function Read-Entries {
    $all = @{}
    if (Test-Path -LiteralPath $RegistryFile) {
        $saved = Get-Content -LiteralPath $RegistryFile -Raw -Encoding UTF8 | ConvertFrom-Json
        foreach ($key in $saved.PSObject.Properties) {
            $all[$key.Name] = @{}
            foreach ($value in $key.Value.PSObject.Properties) { $all[$key.Name][$value.Name] = $value.Value }
        }
    }
    return $all
}

function Write-Entries($all) {
    ConvertTo-Json $all -Depth 4 | Out-File -LiteralPath $RegistryFile -Encoding utf8
}

function Set-Entry([string]$key, [string]$name, $value) {
    if ($RegistryFile) {
        $all = Read-Entries
        if (-not $all.ContainsKey($key)) { $all[$key] = @{} }
        # A JSON name cannot be empty, so the default value of a key is written as (default).
        if ($name) { $all[$key][$name] = $value } else { $all[$key]['(default)'] = $value }
        Write-Entries $all
        return
    }
    $open = [Microsoft.Win32.Registry]::CurrentUser.CreateSubKey($key)
    $open.SetValue($name, $value)
    $open.Close()
}

function Get-Entry([string]$key, [string]$name) {
    if ($RegistryFile) {
        $all = Read-Entries
        $named = if ($name) { $name } else { '(default)' }
        if ($all.ContainsKey($key)) { return $all[$key][$named] }
        return $null
    }
    $open = [Microsoft.Win32.Registry]::CurrentUser.OpenSubKey($key)
    if (-not $open) { return $null }
    $found = $open.GetValue($name)
    $open.Close()
    return $found
}

# A key that is ours, with everything below it.
function Remove-Key([string]$key) {
    if ($RegistryFile) {
        $all = Read-Entries
        @($all.Keys) | Where-Object { $_ -eq $key -or $_.StartsWith("$key\") } | ForEach-Object { $all.Remove($_) }
        Write-Entries $all
        return
    }
    [Microsoft.Win32.Registry]::CurrentUser.DeleteSubKeyTree($key, $false)
}

# Our value in a key that others use. The key goes only if nothing is left in it.
function Remove-Value([string]$key, [string]$name) {
    if ($RegistryFile) {
        $all = Read-Entries
        if (-not $all.ContainsKey($key)) { return }
        $named = if ($name) { $name } else { '(default)' }
        $all[$key].Remove($named)
        if ($all[$key].Count -eq 0 -and -not (@($all.Keys) | Where-Object { $_.StartsWith("$key\") })) { $all.Remove($key) }
        Write-Entries $all
        return
    }
    $open = [Microsoft.Win32.Registry]::CurrentUser.OpenSubKey($key, $true)
    if (-not $open) { return }
    $open.DeleteValue($name, $false)
    $empty = $open.ValueCount -eq 0 -and $open.SubKeyCount -eq 0
    $open.Close()
    if ($empty) { [Microsoft.Win32.Registry]::CurrentUser.DeleteSubKey($key, $false) }
}

# Explorer reads the file types again.
function Send-Changed {
    if ($RegistryFile) { return }
    try {
        $shell = Add-Type -Namespace BeachMark -Name Shell -PassThru -MemberDefinition '[System.Runtime.InteropServices.DllImport("shell32.dll")] public static extern void SHChangeNotify(int what, int flags, System.IntPtr a, System.IntPtr b);'
        $shell::SHChangeNotify(0x08000000, 0, [IntPtr]::Zero, [IntPtr]::Zero)
    } catch { }
}

# ------------------------------------------------------------- what is there

function Assert-NotRunning {
    $inside = $Dir.TrimEnd('\') + '\'
    $running = Get-CimInstance Win32_Process -Filter "Name LIKE 'python%' OR Name LIKE 'beachmark%'" |
        Where-Object { "$($_.ExecutablePath) $($_.CommandLine)".IndexOf($inside, [StringComparison]::OrdinalIgnoreCase) -ge 0 }
    if ($running) { Stop-Install 'BeachMark3D is running. Close it, then try again.' }
}

# The record of an install of ours, or nothing: another program may use the same file name.
function Read-Record {
    try {
        $made = Get-Content -LiteralPath (Join-Path $Dir $marker) -Raw -Encoding UTF8 | ConvertFrom-Json
        if ($made.word -ceq $word) { return $made }
    } catch { }
}

function Write-Record($links) {
    ConvertTo-Json @{ word = $word; shortcuts = @($links) } |
        Out-File -LiteralPath (Join-Path $Dir $marker) -Encoding utf8
}

# ------------------------------------------------------------- removing

function Remove-BeachMark {
    $made = Read-Record
    if (-not $made) { Stop-Install "BeachMark3D is not installed in $Dir" }
    Assert-NotRunning
    foreach ($link in @($made.shortcuts)) {
        if ($link -and (Test-Path -LiteralPath $link)) { Remove-Item -LiteralPath $link -Force }
    }
    foreach ($kind in 'beach', 'step') {
        Remove-Key "$classes\BeachMark3D.$kind"
    }
    if ((Get-Entry "$classes\.beach" '') -eq 'BeachMark3D.beach') { Remove-Value "$classes\.beach" '' }
    Remove-Value "$classes\.beach\OpenWithProgids" 'BeachMark3D.beach'
    foreach ($end in '.step', '.stp') { Remove-Value "$classes\$end\OpenWithProgids" 'BeachMark3D.step' }
    foreach ($end in '.beach', '.step', '.stp') {
        # Takes the key away only if it has nothing left in it.
        Remove-Value "$classes\$end" 'BeachMark3D.none'
    }
    Remove-Key $apps
    Send-Changed
    Set-Location ([IO.Path]::GetTempPath())
    # Only what was written here, by name, and the record last so that a second try can finish.
    foreach ($name in 'python', 'python.old', 'install.ps1', 'icon.ico', $marker) {
        $written = Join-Path $Dir $name
        if (Test-Path -LiteralPath $written) { Remove-Item -LiteralPath $written -Recurse -Force }
    }
    $stays = @(Get-ChildItem -LiteralPath $Dir -Force | ForEach-Object { $_.Name })
    if (-not $stays) { Remove-Item -LiteralPath $Dir -Force }
    else { Write-Host "These are not BeachMark3D's and stay in ${Dir}: $($stays -join ', ')" }
    if ($Everything -and ((Test-Path -LiteralPath (Join-Path $Data 'window.json')) -or (Test-Path -LiteralPath (Join-Path $Data 'icon.ico')))) {
        Remove-Item -LiteralPath $Data -Recurse -Force
        Write-Host 'BeachMark3D is removed, with its settings and list of recent designs.'
    } else {
        Write-Host "BeachMark3D is removed. Your designs are untouched, and its settings are kept in $Data"
    }
}

# ------------------------------------------------------------- finding Python

function Test-Python([string]$exe) {
    $code = "import sys,struct,venv,ensurepip; print(sys.version_info[0], sys.version_info[1], struct.calcsize('P') * 8, ascii(sys.base_prefix), sep='|')"
    $before = $ErrorActionPreference
    $ErrorActionPreference = 'SilentlyContinue'
    try { $said = & $exe -c $code 2>$null; $ok = $LASTEXITCODE -eq 0 } catch { $ok = $false }
    $ErrorActionPreference = $before
    if (-not $ok -or -not $said) { return $null }
    $major, $minor, $bits, $base = "$said".Split('|')
    if ([int]$major -ne 3 -or [int]$minor -lt 11 -or $bits -ne '64') { return $null }
    return [pscustomobject]@{
        Exe = $exe; Minor = [int]$minor
        Store = "$exe $base" -like '*\WindowsApps*'
    }
}

function Find-Python([string]$tag) {
    if ($Python) {
        $given = Test-Python $Python
        if (-not $given) { Stop-Install "$Python is not a 64-bit Python 3.11 or newer with venv." }
        return $given
    }
    $found = @()
    foreach ($hive in 'HKCU:', 'HKLM:') {
        Get-ChildItem "$hive\Software\Python\*\*\InstallPath" -ErrorAction SilentlyContinue | ForEach-Object {
            $folder = $_.GetValue('')
            if ($folder) { $found += Join-Path $folder 'python.exe' }
        }
    }
    foreach ($name in 'python', 'python3') {
        Get-Command $name -CommandType Application -ErrorAction SilentlyContinue | ForEach-Object { $found += $_.Source }
    }
    $good = @($found | Select-Object -Unique | ForEach-Object { Test-Python $_ } | Where-Object { $_ })
    if (-not $good) {
        Stop-Install @'
BeachMark3D needs 64-bit Python 3.11 or newer, and none was found on this computer.
Get it from https://www.python.org/downloads/windows/ (the "Windows installer (64-bit)",
which needs no administrator rights), then run this again.
'@
    }
    # One that fits the numpy beside this script, then one that is not from the Store, then the newest.
    return $good | Sort-Object @{ e = { -not $tag -or "cp3$($_.Minor)" -eq $tag }; Descending = $true },
        @{ e = { $_.Store }; Descending = $false }, @{ e = { $_.Minor }; Descending = $true } |
        Select-Object -First 1
}

# ------------------------------------------------------------- installing

function Invoke-Python([string]$exe, [string[]]$arguments, [string]$failed) {
    & $exe @arguments
    if ($LASTEXITCODE -ne 0) { Stop-Install "$failed The lines above say why." }
}

function Install-BeachMark {
    $bundled = Join-Path $here 'python'
    $carried = Test-Path -LiteralPath (Join-Path $bundled 'python.exe')
    $numpy = $null
    $tag = $null
    if (-not $carried) {
        $wheel = Get-ChildItem -LiteralPath $here -Filter 'beachmark3d-*.whl' | Select-Object -First 1
        if (-not $wheel) { Stop-Install "The file beachmark3d-*.whl is missing from $here" }
        $numpy = Get-ChildItem -LiteralPath $here -Filter 'numpy-*.whl' | Select-Object -First 1
        if ($numpy) { $tag = $numpy.BaseName.Split('-')[2] }
        $chosen = Find-Python $tag
        if ($numpy -and "cp3$($chosen.Minor)" -ne $tag) { $numpy = $null }
        if (-not $numpy) {
            if ($Offline) { Stop-Install "There is no numpy beside this script for Python 3.$($chosen.Minor), and -Offline was given." }
            if (-not $Yes) {
                Write-Host 'numpy, which BeachMark3D needs, is not beside this script.'
                $answer = Read-Host 'Download it from pypi.org now, about 15 MB? [y/N]'
                if ($answer -notmatch '^\s*y') { Stop-Install 'Nothing was installed.' }
            }
        }
    }
    if (-not $Dir) {
        # A Python from the Microsoft Store keeps what it writes below AppData to itself.
        $under = if (-not $carried -and $chosen.Store) { $env:USERPROFILE } else { Join-Path $env:LOCALAPPDATA 'Programs' }
        $script:Dir = Join-Path $under 'BeachMark3D'
    }
    $old = Read-Record
    if ($old) {
        Assert-NotRunning
    } elseif ((Test-Path -LiteralPath $Dir) -and (Get-ChildItem -LiteralPath $Dir -Force)) {
        $there = (Get-ChildItem -LiteralPath $Dir -Force | Select-Object -First 5 | ForEach-Object { $_.Name }) -join ', '
        Stop-Install "$Dir holds other files ($there). Move them, or give an empty folder with -Dir."
    }
    Write-Host "Installing BeachMark3D in $Dir"
    New-Item -ItemType Directory -Force $Dir | Out-Null
    # Written first, so that -Remove can clear away an install that stopped half way.
    $links = @()
    if ($old) { $links = @($old.shortcuts) }
    Write-Record $links
    Copy-Item -LiteralPath $PSCommandPath (Join-Path $Dir 'install.ps1') -Force
    $env_dir = Join-Path $Dir 'python'
    # The environment cannot be moved once it is made, so the one that works steps aside and
    # comes back if any step fails. One already aside is from a run that was cut off.
    $aside = Join-Path $Dir 'python.old'
    if (Test-Path -LiteralPath $aside) {
        if (Test-Path -LiteralPath $env_dir) { Remove-Item -LiteralPath $env_dir -Recurse -Force }
        Rename-Item -LiteralPath $aside 'python'
    }
    if (Test-Path -LiteralPath $env_dir) { Rename-Item -LiteralPath $env_dir 'python.old' }
    $done = $false
    try {

        if ($carried) {
            Copy-Item -LiteralPath $bundled -Destination $env_dir -Recurse
            $py = Join-Path $env_dir 'python.exe'
            $start = Join-Path $env_dir 'pythonw.exe'
            $module = '-m beachmark3d.desktop '
        } else {
            Invoke-Python $chosen.Exe @('-m', 'venv', $env_dir) 'Python could not make its environment.'
            $py = Join-Path $env_dir 'Scripts\python.exe'
            $start = Join-Path $env_dir 'Scripts\BeachMark3D.exe'
            $module = ''
            $pip = @('-m', 'pip', 'install', '--disable-pip-version-check', '--quiet')
            if ($numpy) {
                Invoke-Python $py ($pip + @('--no-index', '--no-deps', $numpy.FullName)) 'numpy could not be installed.'
            } else {
                Invoke-Python $py ($pip + @('--only-binary=:all:', 'numpy>=1.26')) 'numpy could not be downloaded.'
            }
            Invoke-Python $py ($pip + @('--no-index', '--no-deps', $wheel.FullName)) 'BeachMark3D could not be installed.'
        }

        # The icon and the shortcuts are made by the program itself, which gives them the id of
        # its window, so that the taskbar takes them for one program.
        $make = "import sys; from pathlib import Path; from beachmark3d.desktop import icon, shortcut; " +
            "icon.write(Path(sys.argv[1]), 'icon.ico'); " +
            "shortcut.install(where={'menu': Path(sys.argv[2]), 'desktop': Path(sys.argv[3])}, desktop=sys.argv[4] == '1')"
        $before = $env:BEACHMARK3D_HOME
        $env:BEACHMARK3D_HOME = $Data
        $wanted = if ($Desktop) { '1' } else { '0' }
        Invoke-Python $py @('-c', $make, $Dir, $MenuDir, $DesktopDir, $wanted) 'The Start menu entry could not be made.'
        $env:BEACHMARK3D_HOME = $before
        $links = @(Join-Path $MenuDir 'BeachMark3D.lnk')
        if ($Desktop -or (Test-Path -LiteralPath (Join-Path $DesktopDir 'BeachMark3D.lnk'))) {
            $links += Join-Path $DesktopDir 'BeachMark3D.lnk'
        }
        $done = $true
    } finally {
        if (-not $done -and (Test-Path -LiteralPath $aside)) {
            if (Test-Path -LiteralPath $env_dir) { Remove-Item -LiteralPath $env_dir -Recurse -Force }
            Rename-Item -LiteralPath $aside 'python'
            Write-Host 'The version that was installed before is still there.'
        }
    }
    if (Test-Path -LiteralPath $aside) { Remove-Item -LiteralPath $aside -Recurse -Force }
    Write-Record $links

    $ico = Join-Path $Dir 'icon.ico'
    $open = "`"$start`" $module`"%1`""
    foreach ($kind in @(@('beach', 'BeachMark3D project'), @('step', 'STEP assembly'))) {
        $key = "$classes\BeachMark3D.$($kind[0])"
        Set-Entry $key '' $kind[1]
        Set-Entry "$key\DefaultIcon" '' $ico
        Set-Entry "$key\shell\open\command" '' $open
    }
    # Ours by default. A CAD program keeps .step: we only join its "Open with" list.
    if (-not (Get-Entry "$classes\.beach" '')) { Set-Entry "$classes\.beach" '' 'BeachMark3D.beach' }
    Set-Entry "$classes\.beach\OpenWithProgids" 'BeachMark3D.beach' ''
    foreach ($end in '.step', '.stp') { Set-Entry "$classes\$end\OpenWithProgids" 'BeachMark3D.step' '' }

    $say = "import importlib.metadata as m; print(m.version('beachmark3d'))"
    $version = & $py -c $say
    $size = (Get-ChildItem -LiteralPath $Dir -Recurse -File | Measure-Object Length -Sum).Sum
    $remove = "powershell.exe -NoProfile -ExecutionPolicy Bypass -File `"$(Join-Path $Dir 'install.ps1')`" -Remove -Dir `"$Dir`""
    Set-Entry $apps 'DisplayName' 'BeachMark3D'
    Set-Entry $apps 'DisplayVersion' "$version"
    Set-Entry $apps 'DisplayIcon' $ico
    Set-Entry $apps 'Publisher' 'BeachMark3D'
    Set-Entry $apps 'InstallLocation' $Dir
    Set-Entry $apps 'UninstallString' $remove
    Set-Entry $apps 'EstimatedSize' ([int]($size / 1KB))
    Set-Entry $apps 'NoModify' 1
    Set-Entry $apps 'NoRepair' 1
    Send-Changed
    Write-Host 'Done. BeachMark3D is in the Start menu.'
}

if ($Remove) {
    if (-not $Dir) { $Dir = $here }
    Remove-BeachMark
} else {
    Install-BeachMark
}
