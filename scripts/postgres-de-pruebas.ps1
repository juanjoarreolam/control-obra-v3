# El Postgres nativo de las pruebas locales: binarios portátiles de EDB, sin servicio ni
# administrador, en %LOCALAPPDATA%\control-obra-pg, puerto 5433. Las pruebas llegan a él con
# POSTGRES_PRUEBAS_PORT=5433 en el .env (config/settings.py); el servidor de desarrollo sigue en el
# Postgres de Docker. Responde en ~60 µs por consulta contra ~500 µs del de Docker en Windows.
#
#   .\scripts\postgres-de-pruebas.ps1 instalar [-Zip ruta.zip]   # una vez; baja el zip si no se da
#   .\scripts\postgres-de-pruebas.ps1 arrancar                   # lo hace la tarea al iniciar sesión
#   .\scripts\postgres-de-pruebas.ps1 parar
#   .\scripts\postgres-de-pruebas.ps1 estado
#   .\scripts\postgres-de-pruebas.ps1 quitar                     # para, borra la tarea y la carpeta
# Con BOM: Windows PowerShell 5.1 lee sin él los acentos como ANSI.
param(
  [Parameter(Mandatory = $true, Position = 0)]
  [ValidateSet('instalar', 'arrancar', 'parar', 'estado', 'quitar')]
  [string]$orden,
  [string]$Zip = ''
)
$ErrorActionPreference = 'Stop'

$VERSION = '16.15-1'  # la mayor de producción y del CI (postgres:16); la menor, la del zip
# La huella SHA-256 del zip de $VERSION, para compararlo antes de descomprimirlo (cambian juntas).
# EDB no publica una: esta es la del archivo con que ya se corren las pruebas, y detecta cualquier
# cambio posterior a él.
$HUELLA = '25e6fcdfb8caec38691bf461125e7564508760666f7b8e5dc6a5f0818f58f81e'
$PUERTO = 5433
$RAIZ = Join-Path $env:LOCALAPPDATA 'control-obra-pg'
$BIN = Join-Path $RAIZ 'pgsql\bin'
$DATOS = Join-Path $RAIZ 'datos'
$BITACORA = Join-Path $RAIZ 'postgres.log'
$TAREA = 'control-obra-pg'

function Esta-Arriba {
  & "$BIN\pg_ctl.exe" status -D $DATOS *> $null
  return $LASTEXITCODE -eq 0
}

function Arrancar {
  if (Esta-Arriba) { "Ya está arriba en el puerto $PUERTO."; return }
  # En su propia ventana oculta: postgres hereda la salida de pg_ctl y la deja abierta mientras
  # corre, así que con `& pg_ctl ... | Out-Null` quien lo lanza espera para siempre.
  $p = Start-Process "$BIN\pg_ctl.exe" -ArgumentList 'start', '-D', "`"$DATOS`"", '-l', "`"$BITACORA`"", '-w' -WindowStyle Hidden -PassThru
  $p.WaitForExit()
  if ($p.ExitCode -ne 0) { throw "No arrancó; mira $BITACORA." }
  "Arriba en 127.0.0.1:$PUERTO."
}

function Parar {
  if (-not (Esta-Arriba)) { 'Ya estaba parado.'; return }
  & "$BIN\pg_ctl.exe" stop -D $DATOS -m fast -w | Out-Null
  'Parado.'
}

# Detiene la instalación si el SHA-256 del zip no es el que guarda el repo.
function Exigir-Huella([string]$archivo, [string]$huella) {
  $suya = (Get-FileHash -LiteralPath $archivo -Algorithm SHA256).Hash
  if ($suya -ne $huella) {
    throw "$archivo no es el que se esperaba (su SHA-256 es $suya y debe ser $huella): no lo uso."
  }
}

switch ($orden) {
  'instalar' {
    if (Test-Path $DATOS) { throw "Ya está instalado en $RAIZ (para empezar de cero: quitar)." }
    New-Item -ItemType Directory -Force $RAIZ | Out-Null
    if (-not $Zip) {
      $Zip = Join-Path $RAIZ "postgresql-$VERSION-windows-x64-binaries.zip"
      "Bajando PostgreSQL $VERSION de EDB (~330 MB)..."
      $ProgressPreference = 'SilentlyContinue'  # la barra de progreso hace la descarga 10 veces más lenta
      Invoke-WebRequest "https://get.enterprisedb.com/postgresql/postgresql-$VERSION-windows-x64-binaries.zip" -OutFile $Zip
    }
    Exigir-Huella $Zip $HUELLA
    'Descomprimiendo...'
    # El tar de Windows, no Expand-Archive (minutos contra segundos); sin pgAdmin ni la documentación.
    tar.exe -xf $Zip -C $RAIZ --exclude 'pgsql/pgAdmin 4' --exclude 'pgsql/doc' --exclude 'pgsql/StackBuilder'
    if ($LASTEXITCODE -ne 0) { throw 'No se pudo descomprimir el zip.' }
    # Mismo usuario y contraseña que el de Docker y el CI (solo para desarrollo).
    $clave = Join-Path $RAIZ 'clave.txt'
    'control_obra' | Out-File -Encoding ascii $clave
    # Codificación y orden de texto como el de Docker (UTF8, en_US).
    & "$BIN\initdb.exe" -D $DATOS -U control_obra --pwfile=$clave -A scram-sha-256 -E UTF8 --locale=en-US | Out-Null
    if ($LASTEXITCODE -ne 0) { throw 'initdb falló.' }
    Remove-Item $clave
    # Como el docker-compose.yml: confirmar sin esperar al disco acelera las pruebas. fsync y
    # full_page_writes apagados: cada TRUNCATE de las pruebas transaccionales crea archivos nuevos
    # por tabla e índice, y esperar al disco en cada uno lo satura (cientos de escrituras chicas
    # por segundo). Sus bases son desechables: si un apagón las daña, quitar e instalar de nuevo.
    @"

# control-obra: Postgres de las pruebas locales (scripts/postgres-de-pruebas.ps1)
port = $PUERTO
listen_addresses = '127.0.0.1'
synchronous_commit = off
fsync = off
full_page_writes = off
"@ | Out-File -Append -Encoding ascii (Join-Path $DATOS 'postgresql.conf')
    # La tarea lo arranca al iniciar sesión; con batería también, y sin tope de tiempo. Corre una
    # copia de este script en $RAIZ: la del repo puede estar en un worktree que luego se borra.
    $copia = Join-Path $RAIZ 'postgres-de-pruebas.ps1'
    Copy-Item $PSCommandPath $copia -Force
    $accion = New-ScheduledTaskAction -Execute 'powershell.exe' -Argument "-NoProfile -WindowStyle Hidden -ExecutionPolicy Bypass -File `"$copia`" arrancar"
    $disparo = New-ScheduledTaskTrigger -AtLogOn -User "$env:USERDOMAIN\$env:USERNAME"
    $ajustes = New-ScheduledTaskSettingsSet -AllowStartIfOnBatteries -DontStopIfGoingOnBatteries -ExecutionTimeLimit ([TimeSpan]::Zero)
    Register-ScheduledTask -TaskName $TAREA -Action $accion -Trigger $disparo -Settings $ajustes -Description 'Arranca el Postgres nativo de las pruebas de control-obra.' -Force | Out-Null
    Arrancar
    "Listo. En el .env: POSTGRES_PRUEBAS_PORT=$PUERTO."
  }
  'arrancar' { Arrancar }
  'parar' { Parar }
  'estado' {
    if (Esta-Arriba) { "Arriba en 127.0.0.1:$PUERTO ($RAIZ)." } else { "Parado ($RAIZ)." }
    $t = Get-ScheduledTask -TaskName $TAREA -ErrorAction SilentlyContinue
    if ($t) { "Tarea al iniciar sesión: $($t.State)." } else { 'Sin tarea al iniciar sesión.' }
  }
  'quitar' {
    if (Test-Path $DATOS) { Parar }
    Unregister-ScheduledTask -TaskName $TAREA -Confirm:$false -ErrorAction SilentlyContinue
    if (Test-Path $RAIZ) { Remove-Item -Recurse -Force $RAIZ }
    'Quitado. Borra POSTGRES_PRUEBAS_PORT del .env para volver al Postgres de Docker.'
  }
}
