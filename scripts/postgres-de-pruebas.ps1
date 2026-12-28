# El Postgres nativo de las pruebas locales: binarios portátiles de EDB, sin servicio ni
# administrador, en %LOCALAPPDATA%\control-obra-pg, puerto 5433. Las pruebas llegan a él con
# POSTGRES_PRUEBAS_PORT=5433, POSTGRES_PRUEBAS_USER y POSTGRES_PRUEBAS_PASSWORD en el .env
# (config/settings.py); el servidor de desarrollo sigue en el Postgres de Docker. Responde en ~60 µs
# por consulta contra ~500 µs del de Docker en Windows.
#
# Las pruebas entran con el rol control_obra_pruebas, que no es superusuario: crea bases y roles,
# pero no administra el servidor ni corre programas en él. El superusuario de initdb, control_obra,
# tiene una clave al azar que solo guarda clave-del-superusuario.txt, en esa carpeta del perfil del
# administrador, y que el guion nunca muestra; la del rol de pruebas solo vive en los .env.
#
#   .\scripts\postgres-de-pruebas.ps1 instalar [-Zip ruta.zip]   # una vez; baja el zip si no se da
#   .\scripts\postgres-de-pruebas.ps1 env                        # la clave del rol en cada .env
#   .\scripts\postgres-de-pruebas.ps1 rotar                      # un cluster de antes: claves y rol
#   .\scripts\postgres-de-pruebas.ps1 arrancar                   # lo hace la tarea al iniciar sesión
#   .\scripts\postgres-de-pruebas.ps1 parar
#   .\scripts\postgres-de-pruebas.ps1 estado
#   .\scripts\postgres-de-pruebas.ps1 quitar                     # para, borra la tarea y la carpeta
# Con BOM: Windows PowerShell 5.1 lee sin él los acentos como ANSI.
param(
  [Parameter(Mandatory = $true, Position = 0)]
  [ValidateSet('instalar', 'rotar', 'env', 'arrancar', 'parar', 'estado', 'quitar')]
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
$SUPERUSUARIO = 'control_obra'
$ROL = 'control_obra_pruebas'
$CLAVE_DEL_SUPERUSUARIO = Join-Path $RAIZ 'clave-del-superusuario.txt'
# La que tenía el superusuario antes de `rotar`: la misma del Postgres de Docker y del CI.
$CLAVE_DE_ANTES = 'control_obra'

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

# Una clave al azar de 64 hex: sin comillas ni nada que haya que escapar en SQL o en un .env.
function Nueva-Clave {
  $bytes = New-Object byte[] 32
  $azar = [Security.Cryptography.RandomNumberGenerator]::Create()
  try { $azar.GetBytes($bytes) } finally { $azar.Dispose() }
  return (($bytes | ForEach-Object { $_.ToString('x2') }) -join '')
}

# Escribe la clave en el archivo, sin salto de línea (initdb --pwfile lee el primer renglón).
function Guardar-Clave([string]$archivo, [string]$clave) {
  [IO.File]::WriteAllText($archivo, $clave)
}

# Corre SQL en el Postgres de las pruebas como el superusuario y devuelve lo que contesta. La clave va
# por el ambiente y el SQL por la entrada: ninguno queda en los argumentos, que se ven en la lista de
# procesos.
function Correr-Sql([string]$clave, [string]$sql) {
  $env:PGPASSWORD = $clave
  try {
    $salida = $sql | & "$BIN\psql.exe" --no-psqlrc --quiet --tuples-only --no-align --set=ON_ERROR_STOP=1 -h 127.0.0.1 -p $PUERTO -U $SUPERUSUARIO -d postgres --file=-
    if ($LASTEXITCODE -ne 0) { throw "psql falló como $SUPERUSUARIO (mira el mensaje de arriba)." }
    return $salida
  } finally {
    Remove-Item Env:PGPASSWORD -ErrorAction SilentlyContinue
  }
}

# El SQL que crea el rol de las pruebas, o le devuelve sus atributos si ya existe. CREATEROLE: las
# pruebas crean roles sin LOGIN y entran a ellos con SET ROLE; en PostgreSQL 16 solo administra los
# que él crea, y createrole_self_grant le da SET sobre ellos. Ningún rol pg_*.
function Sql-Del-Rol([string]$clave) {
  $atributos = 'LOGIN CREATEDB CREATEROLE NOSUPERUSER NOREPLICATION NOBYPASSRLS'
  return @"
DO `$`$ BEGIN
  IF NOT EXISTS (SELECT FROM pg_roles WHERE rolname = '$ROL') THEN
    CREATE ROLE $ROL;
  END IF;
END `$`$;
ALTER ROLE $ROL $atributos PASSWORD '$clave';
ALTER ROLE $ROL SET createrole_self_grant = 'set, inherit';
"@
}

function Clave-Del-Superusuario {
  if (-not (Test-Path $CLAVE_DEL_SUPERUSUARIO)) {
    throw "No está ${CLAVE_DEL_SUPERUSUARIO}: corre antes 'rotar' (un cluster de antes) o 'instalar'."
  }
  return [IO.File]::ReadAllText($CLAVE_DEL_SUPERUSUARIO)
}

# Pone (o cambia) cada variable en un .env y deja lo demás como estaba, con sus mismos saltos de
# línea. No escribe nada en la consola: la clave no se muestra.
function Poner-Variables([string]$archivo, [System.Collections.IDictionary]$valores) {
  $texto = [IO.File]::ReadAllText($archivo)
  $salto = if ($texto.Contains("`r`n")) { "`r`n" } else { "`n" }
  $renglones = New-Object System.Collections.Generic.List[string]
  if ($texto.Length -gt 0) { $renglones.AddRange([string[]]($texto.TrimEnd("`r", "`n") -split '\r?\n')) }
  foreach ($nombre in $valores.Keys) {
    $nuevo = "$nombre=$($valores[$nombre])"
    $hallado = $false
    for ($i = 0; $i -lt $renglones.Count; $i++) {
      if ($renglones[$i] -match "^\s*$([regex]::Escape($nombre))\s*=") { $renglones[$i] = $nuevo; $hallado = $true }
    }
    if (-not $hallado) { $renglones.Add($nuevo) }
  }
  [IO.File]::WriteAllText($archivo, (($renglones -join $salto) + $salto))
}

# Los worktrees del repo, según git (el checkout principal incluido).
function Worktrees {
  return @(git -C $PSScriptRoot worktree list --porcelain | Where-Object { $_ -like 'worktree *' } | ForEach-Object { $_.Substring(9) })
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
    # El superusuario, con una clave al azar que solo guarda este archivo (no se muestra).
    Guardar-Clave $CLAVE_DEL_SUPERUSUARIO (Nueva-Clave)
    # Codificación y orden de texto como el de Docker (UTF8, en_US).
    & "$BIN\initdb.exe" -D $DATOS -U $SUPERUSUARIO --pwfile=$CLAVE_DEL_SUPERUSUARIO -A scram-sha-256 -E UTF8 --locale=en-US | Out-Null
    if ($LASTEXITCODE -ne 0) { throw 'initdb falló.' }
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
    # El rol de las pruebas, con una clave al azar que nadie conoce: `env` le pone la de los .env.
    Correr-Sql (Clave-Del-Superusuario) (Sql-Del-Rol (Nueva-Clave)) | Out-Null
    "Listo. En el .env: POSTGRES_PRUEBAS_PORT=$PUERTO; luego, con el .env de cada worktree ya copiado:"
    '  .\scripts\postgres-de-pruebas.ps1 env'
  }
  'rotar' {
    # Para un cluster instalado antes, con la clave del superusuario que es la del Postgres de Docker.
    if (-not (Esta-Arriba)) { throw 'No está arriba: arrancar primero.' }
    $actual = if (Test-Path $CLAVE_DEL_SUPERUSUARIO) { Clave-Del-Superusuario } else { $CLAVE_DE_ANTES }
    # La nueva se guarda antes de cambiarla: si se cortara a la mitad, no se pierde.
    $nueva = Nueva-Clave
    $pendiente = "$CLAVE_DEL_SUPERUSUARIO.nueva"
    Guardar-Clave $pendiente $nueva
    Correr-Sql $actual "ALTER ROLE $SUPERUSUARIO PASSWORD '$nueva';" | Out-Null
    Move-Item -Force $pendiente $CLAVE_DEL_SUPERUSUARIO
    "La clave de $SUPERUSUARIO cambió; la guarda $CLAVE_DEL_SUPERUSUARIO."
    Correr-Sql $nueva (Sql-Del-Rol (Nueva-Clave)) | Out-Null
    "Rol $ROL listo (sin superusuario)."
    # Las bases de pruebas de antes son de $SUPERUSUARIO y el rol nuevo no puede rehacerlas, ni
    # tomarlas sin poder volverse superusuario: se borran, y cada worktree pierde una vez su --reuse-db.
    $bases = @(Correr-Sql $nueva "SELECT datname FROM pg_database WHERE datname LIKE 'test\_%' ORDER BY 1;" | Where-Object { $_ -match '^test_[A-Za-z0-9_]+$' })
    if ($bases.Count -eq 0) { 'No hay bases test_* que borrar.' }
    elseif ((Read-Host "¿Borro las $($bases.Count) bases test_* (son de $SUPERUSUARIO)? Escribe sí") -eq 'sí') {
      foreach ($base in $bases) {
        # Sin FORCE: si alguien la usa, se queda y se reintenta después.
        try { Correr-Sql $nueva "DROP DATABASE `"$base`";" | Out-Null; "  borrada $base" }
        catch { "  $base sigue (tiene conexiones): vuelve a correr rotar cuando nadie la use." }
      }
    } else { 'No borré ninguna.' }
    'Luego: .\scripts\postgres-de-pruebas.ps1 env'
  }
  'env' {
    # Una clave nueva para el rol de las pruebas, en el .env de cada worktree. Las pruebas que estén
    # corriendo pierden la conexión: córrelo sin pruebas a medias.
    $clave = Nueva-Clave
    Correr-Sql (Clave-Del-Superusuario) "ALTER ROLE $ROL PASSWORD '$clave';" | Out-Null
    $valores = [ordered]@{ POSTGRES_PRUEBAS_USER = $ROL; POSTGRES_PRUEBAS_PASSWORD = $clave }
    foreach ($worktree in Worktrees) {
      $archivo = Join-Path $worktree '.env'
      if (-not (Test-Path $archivo)) { "  sin .env: $worktree"; continue }
      Poner-Variables $archivo $valores
      "  listo: $worktree"
      $ajustes = Join-Path $worktree 'config\settings.py'
      if ((Test-Path $ajustes) -and -not (Select-String -Quiet -LiteralPath $ajustes -SimpleMatch 'POSTGRES_PRUEBAS_USER')) {
        "    Su config\settings.py no lee POSTGRES_PRUEBAS_USER: sus pruebas fallan al autenticar hasta que traiga main."
      }
    }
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
    'Quitado. Borra POSTGRES_PRUEBAS_PORT, POSTGRES_PRUEBAS_USER y POSTGRES_PRUEBAS_PASSWORD del .env para volver al Postgres de Docker.'
  }
}
