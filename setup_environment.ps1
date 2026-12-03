<#  setup_environment.ps1

    Interactive installer. Detects what it can, asks about what it cannot
    guess, writes the answers to moonback.toml, registers the hourly
    "MoonlightSonata" task and runs it once.

    Idempotent: re-running it re-asks the questions, showing your current
    answers as the defaults. -ResetPreferences forgets them and starts from
    the stock defaults instead.

    Menus take Up/Down and Enter where the console supports it, and a typed
    number everywhere else.

    Unattended (CI, reinstall scripts) - every question has a parameter, and
    -Unattended accepts the defaults for anything not passed:

        .\setup_environment.ps1 -Unattended
        .\setup_environment.ps1 -Unattended -SizeProfile large -OnError quiet `
            -LocationName Bogota -Latitude 4.71 -Longitude -74.07
        .\setup_environment.ps1 -Unattended -NoEclipseImagery -NoLocation
        .\setup_environment.ps1 -Unattended -CraterLabels
#>

[CmdletBinding()]
param(
    [switch] $Unattended,
    # Not -Profile: $Profile is an automatic variable in Windows PowerShell.
    [ValidateSet('standard', 'large')] [string] $SizeProfile,
    [ValidateSet('report', 'quiet')]   [string] $OnError,
    [ValidateSet('bottom-right', 'bottom-left', 'top-right', 'top-left')]
    [string] $CaptionCorner,
    # Negative switch, like -NoLocation: [bool] parameters bind awkwardly in
    # PowerShell and read badly at a call site.
    [switch] $NoEclipseImagery,
    # Positive, unlike the one above: the labels are off unless asked for.
    [switch] $CraterLabels,
    [string] $MagickPath,
    [string] $LocationName,
    [double] $Latitude,
    [double] $Longitude,
    [switch] $NoLocation,
    # Forget the previous answers and ask everything from defaults.
    [switch] $ResetPreferences
)

$ErrorActionPreference = 'Stop'

$ascii = @'
 ****     ****   *******     *******   ****     **       ******     ********
/**/**   **/**  **/////**   **/////** /**/**   /**      /*////**   **//////**
/**//** ** /** **     //** **     //**/**//**  /**      /*   /**  **      //
/** //***  /**/**      /**/**      /**/** //** /**      /******  /**
/**  //*   /**/**      /**/**      /**/**  //**/**      /*//// **/**    *****
/**   /    /**//**     ** //**     ** /**   //****      /*    /**//**  ////**
/**        /** //*******   //*******  /**    //***      /*******  //********
//         //   ///////     ///////   //      ///       ///////    ////////
'@
Write-Host $ascii -ForegroundColor Cyan
Write-Host "By: Pedro Lobato" -ForegroundColor DarkYellow
Write-Host

$repo         = $PSScriptRoot
$taskName     = 'MoonlightSonata'
$settingsPath = Join-Path $repo 'moonback.toml'

# --------- Helpers ----------------------------------------------------
# Shared with uninstall.ps1 so the two scripts cannot drift apart.
. "$PSScriptRoot\scripts\shared.ps1"

function Read-ExistingSettings {
    <#  Previous answers become this run's defaults. A deliberately small
        TOML reader - we only ever read what this script wrote.  #>
    param([string] $Path)
    $found = @{}
    if (-not (Test-Path $Path)) { return $found }
    foreach ($line in Get-Content $Path) {
        if ($line -match '^\s*([a-z_]+)\s*=\s*"?([^"#]*?)"?\s*(#.*)?$') {
            $found[$Matches[1]] = $Matches[2].Trim()
        }
    }
    return $found
}

$script:NonInteractive = $Unattended.IsPresent

if ($ResetPreferences -and (Test-Path $settingsPath)) {
    Remove-Item $settingsPath -Force
    Write-Host "Cleared the previous answers - starting from defaults." -ForegroundColor DarkGray
}

$existing = Read-ExistingSettings -Path $settingsPath
if ($existing.Count -and -not $Unattended) {
    Write-Host "Found an existing moonback.toml - your current answers are the defaults." -ForegroundColor DarkGray
}

# --------- Prerequisite: uv -------------------------------------------
if (-not (Get-Command uv -ErrorAction SilentlyContinue)) {
    Write-Host "uv is not installed. Install it with:" -ForegroundColor Red
    Write-Host '  winget install --id=astral-sh.uv -e' -ForegroundColor Yellow
    Write-Host "then reopen this shell and run setup again."
    exit 1
}

# --------- Prerequisite: ImageMagick ----------------------------------
# Detect first, ask second: nobody should have to type a path we can find.
$magick = $null
if ($MagickPath) {
    $magick = $MagickPath
} elseif ($found = Get-Command magick -ErrorAction SilentlyContinue) {
    $magick = $found.Source
    Write-Host "Found ImageMagick on PATH: $magick" -ForegroundColor Green
} else {
    $guesses = @(
        (Get-ChildItem 'C:\Program Files\ImageMagick-*\magick.exe' -ErrorAction SilentlyContinue)
        (Get-ChildItem "$env:LOCALAPPDATA\Programs\ImageMagick-*\magick.exe" -ErrorAction SilentlyContinue)
    ) | Where-Object { $_ } | Select-Object -First 1

    if ($guesses) {
        $magick = $guesses.FullName
        Write-Host "ImageMagick is not on PATH, but it is installed here:" -ForegroundColor Yellow
        Write-Host "  $magick" -ForegroundColor Yellow
        Write-Host "Recording that path in moonback.toml so the scheduled task can find it."
    } else {
        Write-Host "ImageMagick was not found." -ForegroundColor Red
        Write-Host "  It composites the Moon onto the star field - nothing works without it."
        Write-Host "  Install it with:  winget install --id=ImageMagick.ImageMagick -e" -ForegroundColor Yellow
        $magick = Read-Text -Question "Full path to magick.exe (or blank to abort)" -Default ''
        if (-not $magick) { exit 1 }
    }
}

if (-not (Test-Path $magick) -and -not (Get-Command $magick -ErrorAction SilentlyContinue)) {
    Write-Host "'$magick' does not exist. Aborting." -ForegroundColor Red
    exit 1
}

# --------- Question: what to do when an hourly run fails --------------
$onErrorChoice = if ($OnError) { $OnError } else {
    Read-Choice -Question "When an hourly update fails, what should happen?" `
        -Detail ("Failures happen: the laptop is offline, NASA is down, ImageMagick errors.`n" +
                 "Either way the reason is always written to mbg.log.") `
        -Default (Get-OrDefault $existing['on_error'] 'report') `
        -Options @(
            @{ Value = 'report'
               Label = 'Tell me something went wrong'
               Help  = 'Task Scheduler''s "Last Run Result" shows the failure, so you notice a tool that quietly stopped working.' }
            @{ Value = 'quiet'
               Label = 'Keep the last wallpaper and say nothing'
               Help  = 'A missed hour is invisible. Better on a laptop that is often offline - but a permanent breakage stays hidden too.' }
        )
}

# --------- Question: render size ---------------------------------------
$profileChoice = if ($SizeProfile) { $SizeProfile } else {
    Read-Choice -Question "Which wallpaper size?" `
        -Detail "Both come from the same NASA render; 'large' just downloads more pixels." `
        -Default (Get-OrDefault $existing['profile'] 'standard') `
        -Options @(
            @{ Value = 'standard'; Label = 'Standard - 5461x3640 canvas'; Help = 'About 4 MB per hour. Right for any normal display.' }
            @{ Value = 'large';    Label = 'Large - 8192x5461 canvas';    Help = 'About 9 MB per hour. For very high-DPI or multi-monitor spans.' }
        )
}

# --------- Question: which corner for the text -------------------------
# The taskbar is detected at run time and the text is pushed clear of it
# automatically; this only picks which corner to start from.
$taskbarEdge = 'unknown'
try {
    $abd = Add-Type -PassThru -Namespace MB -Name Bar -MemberDefinition @'
[DllImport("shell32.dll")] public static extern IntPtr SHAppBarMessage(uint m, ref APPBARDATA d);
[StructLayout(LayoutKind.Sequential)] public struct APPBARDATA {
  public uint cbSize; public IntPtr hWnd; public uint uCallbackMessage;
  public uint uEdge; public RECT rc; public IntPtr lParam; }
[StructLayout(LayoutKind.Sequential)] public struct RECT {
  public int left, top, right, bottom; }
'@ -ErrorAction Stop
    $d = New-Object MB.Bar+APPBARDATA
    $d.cbSize = [Runtime.InteropServices.Marshal]::SizeOf($d)
    if ([MB.Bar]::SHAppBarMessage(5, [ref] $d) -ne [IntPtr]::Zero) {
        $taskbarEdge = @('left', 'top', 'right', 'bottom')[$d.uEdge]
        $thick = if ($taskbarEdge -in 'top', 'bottom') { $d.rc.bottom - $d.rc.top }
                 else { $d.rc.right - $d.rc.left }
        Write-Host "Taskbar detected on the $taskbarEdge, $thick px thick." -ForegroundColor DarkGray
    }
} catch {
    Write-Host "Could not read the taskbar position; the text will use plain margins." -ForegroundColor DarkGray
}

$cornerChoice = if ($CaptionCorner) { $CaptionCorner } else {
    Read-Choice -Question "Which corner should the text sit in?" `
        -Detail "Whichever you pick, it is pushed clear of the taskbar automatically." `
        -Default (Get-OrDefault $existing['caption_corner'] 'bottom-right') `
        -Options @(
            @{ Value = 'bottom-right'; Label = 'Bottom right'; Help = 'The classic spot, and where desktop icons usually are not.' }
            @{ Value = 'bottom-left';  Label = 'Bottom left';  Help = 'Good if your taskbar is docked on the right.' }
            @{ Value = 'top-right';    Label = 'Top right';    Help = 'Clear of a bottom taskbar entirely.' }
            @{ Value = 'top-left';     Label = 'Top left';     Help = 'Usually where desktop icons live - they may overlap.' }
        )
}

# --------- Question: eclipse imagery -----------------------------------
# The year-long Dial-A-Moon render models phase and libration only, so it
# stays grey through totality. NASA publishes a separate telescopic sequence
# for major eclipses that does show the red Moon - real imagery, not synthetic.
$eclipseImagery = if ($NoEclipseImagery) { 'false' } else {
    Read-Choice -Question "During a lunar eclipse, show NASA's eclipse imagery?" `
        -Detail ("The picture used the rest of the year models the Moon's phase, not Earth's`n" +
                 "shadow, so it stays grey right through totality. NASA renders a separate`n" +
                 "telescopic sequence for major eclipses that shows the real coppery-red Moon.") `
        -Default (Get-OrDefault $existing['eclipse_imagery'] 'true') `
        -Options @(
            @{ Value = 'true'
               Label = 'Yes - show the eclipse as it looks'
               Help  = 'Swaps in NASA''s telescopic render for those few hours. Still NASA imagery, nothing invented. Only exists for major eclipses; the rest fall back automatically.' }
            @{ Value = 'false'
               Label = 'No - keep the same view all year'
               Help  = 'Every hour comes from one consistent sequence. Eclipses are still named in the caption, the Moon just stays grey.' }
        )
}

# --------- Question: crater labels -------------------------------------
# NASA publishes a transparent overlay, registered to the same frames, that
# names the craters along the terminator and the Apollo landing sites.
$craterLabels = if ($CraterLabels) { 'true' } else {
    Read-Choice -Question "Label the craters on the Moon?" `
        -Detail ("NASA publishes an overlay that names the craters along the day/night line,`n" +
                 "where the shadows make them easiest to see, plus the Apollo landing sites.") `
        -Default (Get-OrDefault $existing['crater_labels'] 'false') `
        -Options @(
            @{ Value = 'false'
               Label = 'No - just the Moon'
               Help  = 'The picture stays clean; only the caption is drawn over it.' }
            @{ Value = 'true'
               Label = 'Yes - name the craters'
               Help  = 'NASA''s own labels, in English, moving with the terminator through the month. Skipped during eclipse imagery.' }
        )
}

# --------- Question: where you are (for eclipse visibility) ------------
# NASA's frames never show an eclipse, so the caption is the only signal.
# Knowing where you are turns "there is an eclipse" into "you can see it".
$useLocation = -not $NoLocation
if ($LocationName) { $useLocation = $true }

if ($useLocation -and -not $LocationName) {
    $useLocation = (Read-Choice -Question "Announce lunar eclipses that are visible from where you are?" `
        -Detail ("NASA's imagery never shows an eclipse, so without this you would sit through one`n" +
                 "and never know. With a location, the wallpaper only shouts when the Moon is`n" +
                 "actually above your horizon at the time.") `
        -Default 'yes' `
        -Options @(
            @{ Value = 'yes'; Label = 'Yes - tell me when I can go outside and look'; Help = 'Needs a rough latitude and longitude. City-level precision is plenty.' }
            @{ Value = 'no';  Label = 'No - just the phase and eclipse type';          Help = 'No location stored. Eclipses are still captioned, without the visibility line.' }
        )) -eq 'yes'
}

$place = $null
if ($useLocation) {
    if ($LocationName) {
        $place = @{ name = $LocationName; latitude = $Latitude; longitude = $Longitude }
    } else {
        Write-Host
        Write-Host "Look up your coordinates at https://www.latlong.net if you are not sure." -ForegroundColor DarkGray
        Write-Host "South is a negative latitude; west is a negative longitude." -ForegroundColor DarkGray
        $place = @{
            name      = Read-Text   -Question "City or place name (shown on the wallpaper)" `
                                    -Default (Get-OrDefault $existing['name'] 'Bogota')
            latitude  = Read-Number -Question "Latitude"  -Min -90  -Max 90 `
                                    -Default ([double] (Get-OrDefault $existing['latitude'] 4.71))
            longitude = Read-Number -Question "Longitude" -Min -180 -Max 180 `
                                    -Default ([double] (Get-OrDefault $existing['longitude'] -74.07))
        }
    }
}

# --------- Write moonback.toml -----------------------------------------
$inv = [Globalization.CultureInfo]::InvariantCulture
$lines = @(
    "# Written by setup_environment.ps1. Re-run it to change these answers,",
    "# or edit by hand. Environment variables (MOONBACK_*) override anything here.",
    "",
    ("profile        = `"{0}`"" -f $profileChoice),
    ("on_error       = `"{0}`"" -f $onErrorChoice),
    ("caption_corner = `"{0}`"" -f $cornerChoice),
    ("eclipse_imagery = {0}"    -f $eclipseImagery),
    ("crater_labels  = {0}"     -f $craterLabels),
    ("magick         = `"{0}`"" -f $magick.Replace('\', '\\'))
)
if ($place) {
    $lines += @(
        "",
        "# Used only to decide whether a lunar eclipse is above your horizon.",
        "[location]",
        ("name      = `"{0}`"" -f $place.name),
        ("latitude  = {0}"    -f $place.latitude.ToString($inv)),
        ("longitude = {0}"    -f $place.longitude.ToString($inv))
    )
}
# WriteAllText with an explicit no-BOM encoder: Set-Content -Encoding UTF8 on
# Windows PowerShell 5.1 emits a BOM, and a BOM is not valid TOML.
[IO.File]::WriteAllText($settingsPath, ($lines -join "`r`n") + "`r`n",
                        (New-Object Text.UTF8Encoding $false))
Write-Host
Write-Host "Wrote $settingsPath" -ForegroundColor Green

# --------- Dependencies -------------------------------------------------
Invoke-Native { uv sync --project $repo } 'uv sync'
Write-Host "Dependencies installed" -ForegroundColor Green

$pythonw = Join-Path $repo '.venv\Scripts\pythonw.exe'
if (-not (Test-Path $pythonw)) { throw "uv sync did not produce $pythonw" }

# --------- A genuinely windowless interpreter -------------------------
# uv builds BOTH .venv\Scripts\python.exe and pythonw.exe as console
# executables (PE subsystem 3, byte-identical trampolines). Windows therefore
# allocates a console the moment the scheduled task starts, and you get a black
# PseudoConsoleWindow on top of your work, once an hour, forever.
#
# uv's *base* interpreter does ship a real GUI pythonw.exe (subsystem 2).
# Copying it into the venv -- next to pyvenv.cfg, with its runtime DLL -- gives
# an interpreter that still resolves the venv and its editable install, but can
# never own a console. Verified: the trampoline shows a PseudoConsoleWindow,
# this does not.
#
# Named distinctly so `uv sync` never has an opinion about it. Neither
# [project.gui-scripts] nor uvw.exe fixes this: both end up re-launching the
# console trampoline.
$quietPython = Join-Path $repo '.venv\Scripts\pythonw-gui.exe'
$venvHome = ((Get-Content (Join-Path $repo '.venv\pyvenv.cfg') |
              Select-String '^home\s*=') -replace '^home\s*=\s*', '').Trim()
$basePythonw = Join-Path $venvHome 'pythonw.exe'

if (Test-Path $basePythonw) {
    Copy-Item $basePythonw $quietPython -Force
    # The copy needs its runtime beside it: python313.dll and friends live with
    # the base interpreter, not in the venv.
    Get-ChildItem (Join-Path $venvHome 'python*.dll') -ErrorAction SilentlyContinue |
        Where-Object { $_.Name -match '^python\d' } |
        ForEach-Object { Copy-Item $_.FullName (Join-Path $repo '.venv\Scripts') -Force }
    $pythonw = $quietPython
    Write-Host "Using a windowless interpreter, so no console appears each hour" -ForegroundColor Green
} else {
    Write-Host "No GUI interpreter found beside $venvHome" -ForegroundColor Yellow
    Write-Host "  Falling back to $pythonw - expect a console window each run." -ForegroundColor Yellow
}

# --------- Task XML -----------------------------------------------------
# Start at the next whole hour: NASA publishes one frame per hour, so there is
# nothing new to fetch between them. No EndBoundary, so the task never expires.
$start = (Get-Date).Date.AddHours((Get-Date).Hour + 1).ToString('yyyy-MM-ddTHH:mm:ss')
$xmlTemp = [IO.Path]::Combine($env:TEMP, "$taskName.xml")

(Get-Content "$repo\wtask.template.xml" -Raw -Encoding Unicode) `
  -replace '@@PYTHON@@',  [Security.SecurityElement]::Escape($pythonw) `
  -replace '@@WORKDIR@@', [Security.SecurityElement]::Escape($repo) `
  -replace '@@START@@',   $start `
| Set-Content -Encoding Unicode -Path $xmlTemp

# --------- Register -----------------------------------------------------
# Unregister-ScheduledTask rather than `schtasks /delete ... 2>$null`: under
# $ErrorActionPreference='Stop', redirecting a native command's stderr in
# PowerShell 5.1 raises NativeCommandError even on success.
try {
    Unregister-ScheduledTask -TaskName $taskName -Confirm:$false -ErrorAction Stop | Out-Null
    Write-Host "Removed the previous '$taskName' task"
} catch {
    # Not registered yet - the normal path on a first install.
}

Invoke-Native { schtasks /create /tn $taskName /xml "$xmlTemp" /f } "registering $taskName"
Write-Host "Task '$taskName' registered, first run at $start" -ForegroundColor Green

Remove-Item $xmlTemp -Force

# --------- Run once now --------------------------------------------------
Write-Host "Running once now..." -ForegroundColor Cyan
try {
    Invoke-Native { uv run --project $repo moonback } 'the first run'
} catch {
    Write-Host "The first run failed - see $repo\mbg.log" -ForegroundColor Red
    Write-Host "  $($_.Exception.Message)" -ForegroundColor Red
    exit 1
}

Write-Host
Write-Host "Setup complete - thanks!" -ForegroundColor Cyan
if ($place) {
    Write-Host ("Eclipse alerts are on for {0}." -f $place.name) -ForegroundColor DarkGray
}
