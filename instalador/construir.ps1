<#
Crea dist\ReelsClipStudio-Setup.exe.
Necesita: Python 3.12, Inno Setup 6 y FFmpeg (winget install Gyan.FFmpeg).
Uso: powershell -ExecutionPolicy Bypass -File instalador\construir.ps1 [-Rapido]
  -Rapido   comprime menos: tarda poco y sirve para probar
#>
param([switch]$Rapido)
$ErrorActionPreference = 'Stop'
$ProgressPreference = 'SilentlyContinue'
$raiz = Split-Path $PSScriptRoot -Parent
$build = Join-Path $raiz 'build'
$tools = Join-Path $build 'tools'
$salida = Join-Path $raiz 'dist'
New-Item -ItemType Directory -Force $tools, $salida | Out-Null

function Test-Salida($que) { if ($LASTEXITCODE) { throw "$que falló (código $LASTEXITCODE)" } }

$iscc = "$env:LOCALAPPDATA\Programs\Inno Setup 6\ISCC.exe", "${env:ProgramFiles(x86)}\Inno Setup 6\ISCC.exe", "$env:ProgramFiles\Inno Setup 6\ISCC.exe" |
    Where-Object { Test-Path $_ } | Select-Object -First 1
if (-not $iscc) { throw 'Falta Inno Setup 6: winget install JRSoftware.InnoSetup' }

Write-Output '1/4 Dependencias de Python'
$py = Join-Path $build 'venv\Scripts\python.exe'
if (-not (Test-Path $py)) { python -m venv (Join-Path $build 'venv'); Test-Salida 'Crear el entorno' }
& $py -m pip install -q --disable-pip-version-check -r (Join-Path $raiz 'requirements-build.txt'); Test-Salida 'pip'

Write-Output '2/4 Herramientas (FFmpeg, yt-dlp y deno)'
foreach ($n in 'ffmpeg', 'ffprobe') {
    $cmd = Get-Command "$n.exe" -ErrorAction SilentlyContinue
    if (-not $cmd) { throw "Falta $n`: winget install Gyan.FFmpeg (y abre otra terminal)" }
    $exe = Get-Item $cmd.Source
    if ($exe.Target) { $exe = Get-Item @($exe.Target)[0] }   # winget puede dejar un enlace
    if ($exe.Length -lt 30MB) { throw "$($exe.FullName) no es una versión estática de FFmpeg" }
    Copy-Item $exe.FullName (Join-Path $tools "$n.exe") -Force
}
$licencia = Join-Path (Split-Path (Split-Path $exe.FullName)) 'LICENSE'
if (-not (Test-Path $licencia)) { throw "No encuentro la licencia de FFmpeg en $licencia" }
Copy-Item $licencia (Join-Path $tools 'FFmpeg-LICENSE.txt') -Force
Copy-Item (Join-Path $raiz 'AVISOS_DE_TERCEROS.md') (Join-Path $tools 'AVISOS_DE_TERCEROS.txt') -Force
Copy-Item (Join-Path $build 'venv\Scripts\deno.exe') $tools -Force

$url = 'https://github.com/yt-dlp/yt-dlp/releases/latest/download'
$sumas = Join-Path $build 'SHA2-256SUMS'
$yt = Join-Path $tools 'yt-dlp.exe'
curl.exe -sSfL --retry 5 --retry-all-errors -o $sumas "$url/SHA2-256SUMS"; Test-Salida 'Descargar las sumas de yt-dlp'
$esperado = ((Get-Content $sumas | Where-Object { $_ -match ' yt-dlp\.exe$' }) -split '\s+')[0]
if (-not (Test-Path $yt) -or (Get-FileHash $yt).Hash -ne $esperado) {
    curl.exe -sSfL --retry 5 --retry-all-errors -o $yt "$url/yt-dlp.exe"; Test-Salida 'Descargar yt-dlp'
    if ((Get-FileHash $yt).Hash -ne $esperado) { Remove-Item $yt; throw 'yt-dlp.exe no coincide con su suma SHA-256' }
}

Write-Output '3/4 Empaquetar la app'
$icono = Join-Path $build 'icono.ico'
& $py (Join-Path $PSScriptRoot 'icono.py') $icono; Test-Salida 'Crear el icono'
& $py -m PyInstaller --noconfirm --log-level ERROR --windowed --onedir --name ReelsClipStudio `
    --icon $icono --add-data "$raiz\src\index.html;." `
    --exclude-module PIL --exclude-module tkinter --exclude-module selftest --exclude-module yt_dlp `
    --distpath "$build\app" --workpath "$build\work" --specpath $build "$raiz\src\app.py"
Test-Salida 'PyInstaller'

Write-Output '4/4 Crear el instalador (sin -Rapido tarda varios minutos)'
$opciones = @('/Q', "/DOrigen=$build\app\ReelsClipStudio", "/DTools=$tools", "/DIcono=$icono", "/O$salida")
if ($Rapido) { $opciones += '/DRapido' }
& $iscc @opciones (Join-Path $PSScriptRoot 'instalador.iss'); Test-Salida 'Inno Setup'
$setup = Get-Item (Join-Path $salida 'ReelsClipStudio-Setup.exe')
Write-Output ("Listo: {0} ({1:N0} MB)`nSHA-256: {2}" -f $setup.FullName, ($setup.Length / 1MB), (Get-FileHash $setup).Hash)
