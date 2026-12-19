# Los pasos del asistente de instalación del script de facturas del SAT (scripts/asistente-sat.sh,
# ADR 0025). Cada uno corre en su propia ventana de PowerShell: «como administrador», tras el
# aviso del Control de cuentas de usuario, o «como la cuenta del script», tras teclear su
# contraseña. Cada paso dice qué hizo y cómo comprobarlo, y se puede repetir sin romper lo hecho.
#
# No se corre solo ni con -File (PowerShell 5.1 leería mal sus acentos): el asistente lo copia a
# C:\Users\Public después de los valores de la corrida ($Paso, $Cuenta, $Aviso, $Repo, $Hora,
# $App, $SidDelAdministrador, $ClonDelAdministrador), y la otra ventana lo corre solo si su
# SHA-256 es el que el asistente calculó.
#
# Ninguna contraseña ni token se recibe por argumento ni se escribe en un archivo: se teclean en
# la ventana que los usa y van al Administrador de credenciales de la cuenta del script (las de
# las e.firmas y el token, con los nombres de sat/servicios.py) o a Windows (la de la cuenta, al
# crearla y al registrar su tarea).

$ErrorActionPreference = 'Stop'

# Donde el script busca sus contraseñas y su token (sat/servicios.py: CREDENCIALES y TOKEN).
$Servicio = 'control-obra-sat'
$Token = 'token de la app'
$Tareas = '\control-obra-sat\'  # la carpeta de las dos tareas en el Programador de tareas

# El uv que instala y la huella SHA-256 de su zip, la que Astral publica junto a él en GitHub
# (uv-x86_64-pc-windows-msvc.zip.sha256). Al cambiar la versión se cambian las dos.
$VersionUv = '0.12.19'
$HuellaUv = '6dbb02d79e419522f1c500f0adb1cddcff0cda7d59b0d66ea7f5e3b4a1b2f5f0'

# Las identidades de github.com, las que GitHub publica en https://api.github.com/meta (ssh_keys):
# el clon solo habla con quien tenga una de ellas.
$IdentidadesDeGitHub = @(
    'github.com ssh-ed25519 AAAAC3NzaC1lZDI1NTE5AAAAIOMqqnkVzrm0SdG6UOoqKLsabgH5C9okWi0dh2l9GKJl'
    'github.com ecdsa-sha2-nistp256 AAAAE2VjZHNhLXNoYTItbmlzdHAyNTYAAAAIbmlzdHAyNTYAAABBBEmKSENjQEezOmxkZMy7opKgwFB9nkt5YRrYMjNuG5N87uRgg6CLrbo5wAdT/y6v0mKV0U2w0WZ2YB/++Tpockg='
)

function Decir([string] $texto) { Write-Host "  $texto" }
function Hecho([string] $texto) { Write-Host "  [hecho] $texto" -ForegroundColor Green }
function Comprobar([string] $texto) { Write-Host "  Para comprobarlo: $texto" -ForegroundColor Cyan }
function Titulo([string] $texto) { Write-Host ''; Write-Host "  $texto" -ForegroundColor Yellow }

function SiNo([string] $pregunta) {
    (Read-Host "  ¿$pregunta? [s/N]") -match '^[sS]'
}

function Exigir([string] $que) {
    if ($LASTEXITCODE -ne 0) { throw "$que terminó con el código $LASTEXITCODE." }
}

# Si el error de un cmdlet de cuentas locales es el que se espera (MemberExists, MemberNotFound).
function Es-Error($registro, [string] $cual) {
    $registro.FullyQualifiedErrorId -like "$cual,*" -or
    $registro.Exception.GetType().Name -eq "${cual}Exception"
}

function Texto-Plano([Security.SecureString] $seguro) {
    (New-Object System.Net.NetworkCredential('', $seguro)).Password
}

function Perfil-De([string] $sid) {
    $clave = "HKLM:\SOFTWARE\Microsoft\Windows NT\CurrentVersion\ProfileList\$sid"
    if (-not (Test-Path $clave)) {
        throw ("La cuenta $Cuenta aún no tiene perfil: corre antes la etapa 3. Si ni así, inicia " +
            'sesión una vez con ella (Cambiar de usuario), ciérrala y repite la etapa 3.')
    }
    (Get-ItemProperty $clave).ProfileImagePath
}

# Las rutas de la cuenta del script, que corre esta ventana. El perfil, las carpetas temporales y
# el PATH se fijan en los de esta cuenta, venga de donde venga el ambiente, y se quita lo que
# podría mandar a git, uv o Python a otro lado.
function Usar-ElPerfilDeLaCuenta {
    $yo = [Security.Principal.WindowsIdentity]::GetCurrent()
    if ($yo.Name -notlike "*\$Cuenta") {
        throw "Esta ventana corre como $($yo.Name), no como $Cuenta."
    }
    $perfil = Perfil-De $yo.User.Value
    Get-ChildItem env: |
        Where-Object { $_.Name -match '^(UV_|PYTHON|VIRTUAL_ENV|GIT_|SSH_|CONDA)' } |
        ForEach-Object { Remove-Item "env:$($_.Name)" }
    $env:USERPROFILE = $perfil
    $env:HOME = $perfil
    $env:HOMEDRIVE = Split-Path -Qualifier $perfil
    $env:HOMEPATH = Split-Path -NoQualifier $perfil
    $env:USERNAME = $Cuenta
    $env:APPDATA = Join-Path $perfil 'AppData\Roaming'
    $env:LOCALAPPDATA = Join-Path $perfil 'AppData\Local'
    $env:TEMP = Join-Path $perfil 'AppData\Local\Temp'
    $env:TMP = $env:TEMP
    New-Item -ItemType Directory -Force -Path $env:TEMP | Out-Null
    $env:Path = [Environment]::GetEnvironmentVariable('Path', 'Machine')
    Set-Location $perfil
    $base = Join-Path $perfil 'sat'
    @{
        Sid           = $yo.User.Value
        Perfil        = $perfil
        Base          = $base
        Efirmas       = Join-Path $base 'efirmas'
        Trabajo       = Join-Path $base 'trabajo'
        Codigo        = Join-Path $base 'codigo'
        Python        = Join-Path $base 'codigo\.venv\Scripts\python.exe'
        Configuracion = Join-Path $base 'configuracion.toml'
        Llave         = Join-Path $base 'github'
        Uv            = Join-Path $base 'uv\uv.exe'
    }
}

# Como administrador: la cuenta, estándar, sin vencimiento de contraseña.
function Paso-Cuenta {
    $usuario = Get-LocalUser -Name $Cuenta -ErrorAction SilentlyContinue
    if ($usuario) {
        Hecho "La cuenta $Cuenta ya existía: no cambié su contraseña."
        Decir 'Si la olvidaste, no la restablezcas aquí: Windows perdería sus credenciales guardadas.'
        Decir 'Ve al README, «Script de facturas del SAT», antes de hacer nada.'
    } else {
        Decir "La contraseña nueva de $Cuenta, dos veces (no se ve al escribir)."
        Decir 'Guárdala fuera de tu cuenta de Windows: en papel o en el gestor del celular.'
        while ($true) {
            $una = Read-Host '  Contraseña' -AsSecureString
            $otra = Read-Host '  Otra vez' -AsSecureString
            if ($una.Length -eq 0) { Decir 'No puede ir vacía.'; continue }
            if ((Texto-Plano $una) -ceq (Texto-Plano $otra)) { break }
            Decir 'No coinciden; otra vez.'
        }
        New-LocalUser -Name $Cuenta -Password $una -PasswordNeverExpires -AccountNeverExpires `
            -FullName 'Script de facturas del SAT' `
            -Description 'Baja del SAT las facturas (control-obra)' | Out-Null
        Hecho "Creé la cuenta $Cuenta; su contraseña no vence."
    }
    Set-LocalUser -Name $Cuenta -PasswordNeverExpires $true
    try {
        Add-LocalGroupMember -SID 'S-1-5-32-545' -Member $Cuenta  # Usuarios
        Hecho "La agregué al grupo Usuarios: con eso abre su sesión."
    } catch {
        if (-not (Es-Error $_ 'MemberExists')) { throw }
        Hecho 'Ya era del grupo Usuarios.'
    }
    try {
        Remove-LocalGroupMember -SID 'S-1-5-32-544' -Member $Cuenta  # Administradores
        Hecho 'La quité del grupo Administradores: es una cuenta estándar.'
    } catch {
        if (-not (Es-Error $_ 'MemberNotFound')) { throw }
        Hecho 'No es del grupo Administradores: es una cuenta estándar.'
    }
    Comprobar "net user $Cuenta (miembro de Usuarios, no de Administradores; la contraseña no expira)."
}

# Como la cuenta: su carpeta con permisos solo para ella, la carpeta del aviso y la llave de
# GitHub. La primera vez que corre algo como la cuenta, Windows crea su perfil.
function Paso-Carpeta {
    foreach ($carpeta in $R.Base, $R.Efirmas, $R.Trabajo) {
        New-Item -ItemType Directory -Force -Path $carpeta | Out-Null
    }
    # Sin lo heredado del perfil (SYSTEM y Administradores): solo esta cuenta, y todo lo de
    # adentro lo hereda.
    icacls $R.Base /inheritance:r /grant:r "*$($R.Sid):(OI)(CI)F" /Q | Out-Null
    Exigir 'icacls'
    Hecho "Creé $($R.Base), con efirmas\ y trabajo\; solo $Cuenta tiene permiso:"
    icacls $R.Base | Out-Host
    Comprobar 'el asistente intenta abrirla con tu cuenta y debe decir que no puede.'

    Titulo "La carpeta del aviso, ${Aviso}: esta cuenta escribe y la tuya solo lee."
    New-Item -ItemType Directory -Force -Path $Aviso | Out-Null
    try {
        $duena = (Get-Acl $Aviso).Owner
    } catch {
        throw "No puedo leer los permisos de $Aviso. Bórrala como administrador y repite esta etapa."
    }
    if ($duena -notlike "*\$Cuenta") {
        throw "$Aviso es de $duena, no de $Cuenta. Bórrala como administrador y repite esta etapa."
    }
    icacls $Aviso /inheritance:r /grant:r "*$($R.Sid):(OI)(CI)F" "*$($SidDelAdministrador):(OI)(CI)RX" /Q |
        Out-Null
    Exigir 'icacls'
    Hecho "Dejé $Aviso con permiso de escribir solo para $Cuenta y de leer para tu cuenta:"
    icacls $Aviso | Out-Host
    Comprobar 'el asistente lee esa carpeta con tu cuenta e intenta escribir en ella: no debe poder.'

    Titulo 'La llave con que su clon baja de GitHub (solo lectura, solo este repo).'
    $keygen = Join-Path $env:SystemRoot 'System32\OpenSSH\ssh-keygen.exe'
    if (-not (Test-Path $keygen)) {
        throw ('Falta el cliente OpenSSH de Windows: Configuración > Sistema > Características ' +
            'opcionales > Cliente OpenSSH.')
    }
    if (Test-Path $R.Llave) {
        Hecho "La llave ya existía en $($R.Llave): la dejé."
    } else {
        & $keygen -t ed25519 -N '""' -C "control-obra-sat@$env:COMPUTERNAME" -f $R.Llave -q
        Exigir 'ssh-keygen'
        Hecho "Creé la llave en $($R.Llave), sin frase: la protege el permiso de la carpeta."
    }
    $publica = (Get-Content "$($R.Llave).pub" -Raw).Trim()
    Decir 'Su parte pública, que el asistente agrega en GitHub:'
    Write-Host ''
    Write-Host "  $publica"
    Write-Host ''
    try {
        Set-Clipboard -Value $publica
        Decir 'Ya está en el portapapeles.'
    } catch {
        Decir 'No pude ponerla en el portapapeles: selecciónala con el ratón y cópiala con Enter.'
    }
}

# Detiene el paso si el SHA-256 de un archivo bajado no es el que guarda el repo.
function Exigir-Huella([string] $archivo, [string] $huella) {
    $suya = (Get-FileHash -LiteralPath $archivo -Algorithm SHA256).Hash
    if ($suya -ne $huella) {
        throw "$archivo no es el que se esperaba (su SHA-256 es $suya y debe ser $huella): no lo uso."
    }
}

# uv en $carpeta, del zip de su versión en GitHub: se descomprime solo si su huella es $HuellaUv.
function Instalar-Uv([string] $carpeta) {
    $zip = Join-Path $env:TEMP "uv-$VersionUv.zip"
    $ProgressPreference = 'SilentlyContinue'  # con la barra, la descarga tarda mucho más
    try {
        Invoke-WebRequest -UseBasicParsing -OutFile $zip `
            -Uri "https://github.com/astral-sh/uv/releases/download/$VersionUv/uv-x86_64-pc-windows-msvc.zip"
        Exigir-Huella $zip $HuellaUv
        Expand-Archive -LiteralPath $zip -DestinationPath $carpeta -Force
    } finally {
        Remove-Item -LiteralPath $zip -ErrorAction SilentlyContinue
    }
}

# Como la cuenta: su clon de main, uv en su carpeta y las dependencias del script.
function Paso-Clon {
    if (-not (Get-Command git.exe -ErrorAction SilentlyContinue)) {
        throw 'Esta cuenta no encuentra git: instala Git for Windows para todos los usuarios.'
    }
    $ssh = (Join-Path $env:SystemRoot 'System32\OpenSSH\ssh.exe') -replace '\\', '/'
    $llave = $R.Llave -replace '\\', '/'
    $conocidos = (Join-Path $R.Base 'known_hosts') -replace '\\', '/'
    [IO.File]::WriteAllLines($conocidos, $IdentidadesDeGitHub)
    $comando = "'$ssh' -i '$llave' -o IdentitiesOnly=yes -o UserKnownHostsFile='$conocidos' " +
        '-o StrictHostKeyChecking=yes'
    if (Test-Path (Join-Path $R.Codigo '.git')) {
        git -C $R.Codigo config core.sshCommand $comando
        Exigir 'git config'
        git -C $R.Codigo switch main
        Exigir 'git switch main'
        git -C $R.Codigo pull --ff-only origin main
        Exigir 'git pull'
        Hecho "Traje al día el clon de $($R.Codigo) desde main."
    } else {
        git clone --branch main --single-branch --config "core.sshCommand=$comando" $Repo $R.Codigo
        Exigir 'git clone'
        Hecho "Cloné main en $($R.Codigo)."
    }
    $commit = git -C $R.Codigo log -1 --format='%h %s'
    Decir "El clon quedó en: $commit"
    Comprobar 'que ese commit sea el de main que el asistente muestra de GitHub.'

    Titulo "uv, en $($R.Base)\uv, y las dependencias del script."
    if (Test-Path $R.Uv) {
        Hecho "uv ya estaba en $($R.Uv)."
    } else {
        # De una versión fija, no el «latest»: la cuenta del script solo corre lo ya revisado.
        Instalar-Uv (Split-Path $R.Uv)
        if (-not (Test-Path $R.Uv)) { throw "El zip de uv no traía $($R.Uv)." }
        Hecho "Instalé uv $VersionUv en $($R.Uv)."
    }
    Push-Location $R.Codigo
    try {
        # Las de uv.lock, sin las de desarrollo ni el importador; con un Python que uv baja a esta
        # cuenta, no uno del equipo.
        & $R.Uv sync --locked --no-dev --no-group importador --managed-python
        Exigir 'uv sync'
        & $R.Python -c 'import keyring, requests, satcfdi, sat.revision'
        Exigir 'La prueba de las dependencias'
    } finally {
        Pop-Location
    }
    Hecho "Instalé las dependencias en $($R.Codigo)\.venv."
    Comprobar 'la última etapa, «revisar la instalación», las usa todas.'
}

function Preguntar([string] $pregunta, [scriptblock] $valida, [string] $ayuda) {
    while ($true) {
        $valor = (Read-Host "  $pregunta").Trim().Trim('"')
        if (& $valida $valor) { return $valor }
        Decir $ayuda
    }
}

# La configuración en TOML, como la lee sat/configuracion.py: las rutas, relativas a su carpeta;
# la del aviso, la de $Aviso.
function Texto-DeLaConfiguracion($empresas) {
    $lineas = @(
        '# La configuración del script de facturas del SAT (sat/configuracion.py).'
        '# La escribió el asistente de instalación (scripts/asistente-sat.sh).'
        'carpeta = "trabajo"'
        "app = `"$App`""
        "aviso = '$(Join-Path $Aviso 'estado.json')'"
    )
    foreach ($empresa in $empresas) {
        $lineas += @(
            ''
            '[[empresas]]'
            "clave = `"$($empresa.clave)`""
            "rfc = `"$($empresa.rfc)`""
            "cer = `"efirmas/$($empresa.clave).cer`""
            "key = `"efirmas/$($empresa.clave).key`""
            "arranque = $($empresa.arranque)"
        )
    }
    ($lineas -join "`n") + "`n"
}

# Como la cuenta: la configuración (sat/configuracion.py) y una copia de cada .cer y .key.
function Paso-Configuracion {
    if (Test-Path $R.Configuracion) {
        Decir "Ya hay configuración en $($R.Configuracion):"
        Get-Content $R.Configuracion -Encoding UTF8 | ForEach-Object { Decir "    $_" }
        if (-not (SiNo 'La escribo de nuevo')) {
            Hecho 'La dejé como estaba.'
            return
        }
    }
    Decir 'Por empresa: su clave (con la que la nombran los avisos), su RFC, su .cer y su .key, y'
    Decir 'la fecha de arranque. Los .cer y .key, de la USB: no los copies antes a tu cuenta.'
    $empresas = @()
    while ($true) {
        Titulo "Empresa $($empresas.Count + 1)"
        $clave = (Read-Host '  Clave (p. ej. CIMA; Enter si ya no hay más)').Trim().ToUpper()
        if (-not $clave) {
            if ($empresas.Count) { break }
            Decir 'Hace falta al menos una.'
            continue
        }
        if ($clave -notmatch '^[A-Z0-9]{2,10}$') { Decir 'De 2 a 10 letras o números.'; continue }
        if ($empresas.clave -contains $clave) { Decir 'Esa clave ya está.'; continue }
        $rfc = (Preguntar 'RFC' { param($v) $v.ToUpper() -match '^[A-ZÑ&]{3,4}\d{6}[A-Z\d]{3}$' } `
                'No parece un RFC (12 o 13 caracteres, como CIM150311QX2).').ToUpper()
        $cer = Preguntar "Ruta del .cer de $clave (p. ej. E:\efirmas\$clave.cer)" `
            { param($v) $v -like '*.cer' -and (Test-Path -LiteralPath $v -PathType Leaf) } `
            'No encuentro ese .cer.'
        $key = Preguntar "Ruta del .key de $clave" `
            { param($v) $v -like '*.key' -and (Test-Path -LiteralPath $v -PathType Leaf) } `
            'No encuentro ese .key.'
        $arranque = Preguntar 'Fecha de arranque, AAAA-MM-DD (lo sugerido: la del primer pedido emitido en la app)' `
            { param($v) $f = [datetime]::MinValue
                $v -match '^\d{4}-\d{2}-\d{2}$' -and
                [datetime]::TryParseExact($v, 'yyyy-MM-dd', $null, 'None', [ref] $f) } `
            'Con la forma AAAA-MM-DD, p. ej. 2026-10-01.'
        $empresas += [pscustomobject]@{ clave = $clave; rfc = $rfc; cer = $cer; key = $key; arranque = $arranque }
    }
    foreach ($empresa in $empresas) {
        Copy-Item -LiteralPath $empresa.cer -Destination (Join-Path $R.Efirmas "$($empresa.clave).cer") -Force
        Copy-Item -LiteralPath $empresa.key -Destination (Join-Path $R.Efirmas "$($empresa.clave).key") -Force
    }
    # En UTF-8 sin BOM: así lo lee tomllib.
    [IO.File]::WriteAllText($R.Configuracion, (Texto-DeLaConfiguracion $empresas), (New-Object Text.UTF8Encoding $false))
    Hecho "Copié el .cer y el .key de cada empresa a $($R.Efirmas) y escribí $($R.Configuracion):"
    Get-Content $R.Configuracion -Encoding UTF8 | ForEach-Object { Decir "    $_" }
    Comprobar 'la última etapa, «revisar la instalación», la lee y abre cada e.firma.'
    Decir 'Saca la USB y guárdala aparte: es tu copia de las e.firmas.'
}

function Esta-Guardada([string] $usuario) {
    & $R.Python -c 'import sys, keyring; sys.exit(0 if keyring.get_password(sys.argv[1], sys.argv[2]) else 1)' `
        $Servicio $usuario
    $LASTEXITCODE -eq 0
}

# Como la cuenta: las contraseñas de las e.firmas y el token, tecleados aquí, al Administrador
# de credenciales de esta cuenta. `keyring set` los pide sin mostrarlos.
function Paso-Credenciales {
    Push-Location $R.Codigo
    try {
        $claves = @(& $R.Python -c (
                'import sys; from pathlib import Path; from sat.configuracion import leer; ' +
                '[print(e.clave) for e in leer(Path(sys.argv[1])).empresas]') $R.Configuracion)
        Exigir 'Leer la configuración'
        $pendientes = @($claves | ForEach-Object { "efirma $_" }) + $Token
        foreach ($usuario in $pendientes) {
            Titulo $usuario
            if ((Esta-Guardada $usuario) -and -not (SiNo "Ya está guardada «$usuario». La cambio")) {
                Hecho "Dejé «$usuario» como estaba."
                continue
            }
            if ($usuario -eq $Token) {
                Decir 'Genera el token en «Subir facturas» (el asistente la abrió en tu navegador), cópialo'
                Decir 'y pégalo aquí con clic derecho. No se ve al pegarlo.'
            } else {
                Decir "La contraseña de la e.firma de $($usuario -replace '^efirma ', ''). No se ve al escribirla."
            }
            & $R.Python -m keyring set $Servicio $usuario
            Exigir 'keyring set'
            if (-not (Esta-Guardada $usuario)) { throw "«$usuario» quedó vacía." }
            Hecho "Guardé «$usuario» en el Administrador de credenciales de $Cuenta."
        }
    } finally {
        Pop-Location
    }
    Comprobar 'la última etapa abre cada e.firma con su contraseña y prueba el token con la app.'
}

# Como administrador: la tarea de madrugada a nombre de la cuenta del script y la de inicio de
# sesión a nombre del administrador.
function Paso-Tareas {
    $usuario = Get-LocalUser -Name $Cuenta
    $base = Join-Path (Perfil-De $usuario.SID.Value) 'sat'
    $codigo = Join-Path $base 'codigo'
    $descargar = New-ScheduledTaskAction -Execute (Join-Path $codigo '.venv\Scripts\python.exe') `
        -Argument "-m sat descargar `"$(Join-Path $base 'configuracion.toml')`"" -WorkingDirectory $codigo
    $cadaNoche = New-ScheduledTaskTrigger -Daily -At $Hora
    # Lo antes posible si el equipo estaba apagado a su hora; también con la batería.
    $ajustes = New-ScheduledTaskSettingsSet -StartWhenAvailable -AllowStartIfOnBatteries `
        -DontStopIfGoingOnBatteries -ExecutionTimeLimit (New-TimeSpan -Hours 3) -MultipleInstances IgnoreNew
    # Una tarea con contraseña pide «Iniciar sesión como trabajo por lotes», que el grupo
    # Usuarios no da: sin él, «descargar» no arranca nunca (0x80070569). Este grupo lo trae, sin
    # hacerla administradora.
    try {
        Add-LocalGroupMember -SID 'S-1-5-32-559' -Member $Cuenta  # Usuarios del registro de rendimiento
        Hecho 'La agregué a «Usuarios del registro de rendimiento»: con eso su tarea puede arrancar.'
    } catch {
        if (-not (Es-Error $_ 'MemberExists')) { throw }
        Hecho 'Ya era de «Usuarios del registro de rendimiento».'
    }
    Decir "La contraseña de ${Cuenta}: con ella la tarea corre aunque nadie haya iniciado sesión."
    Decir 'Windows la guarda aparte, donde tu cuenta no la lee.'
    for ($intento = 1; ; $intento++) {
        $clave = Read-Host '  Contraseña' -AsSecureString
        try {
            Register-ScheduledTask -TaskPath $Tareas -TaskName 'descargar' -Force `
                -Description 'Baja del SAT las facturas recibidas y las sube a la app (python -m sat descargar).' `
                -Action $descargar -Trigger $cadaNoche -Settings $ajustes `
                -User "$env:COMPUTERNAME\$Cuenta" -Password (Texto-Plano $clave) -RunLevel Limited | Out-Null
            break
        } catch {
            if ($intento -ge 3) { throw }
            Decir "Windows no la aceptó ($($_.Exception.Message.Trim())). Otra vez."
        }
    }
    Hecho "Registré «descargar»: cada día a las $Hora, como $Cuenta, haya o no sesión abierta."

    $administrador = (New-Object Security.Principal.SecurityIdentifier $SidDelAdministrador).Translate(
        [Security.Principal.NTAccount]).Value
    $recordar = New-ScheduledTaskAction -Execute (Join-Path $ClonDelAdministrador '.venv\Scripts\pythonw.exe') `
        -Argument "-m sat recordar `"$(Join-Path $Aviso 'estado.json')`"" -WorkingDirectory $ClonDelAdministrador
    $alEntrar = New-ScheduledTaskTrigger -AtLogOn -User $administrador
    $alEntrar.Delay = 'PT1M'
    Register-ScheduledTask -TaskPath $Tareas -TaskName 'recordar' -Force `
        -Description 'Avisa con un cuadro si el script de facturas del SAT falla (python -m sat recordar).' `
        -Action $recordar -Trigger $alEntrar `
        -Principal (New-ScheduledTaskPrincipal -UserId $administrador -LogonType Interactive -RunLevel Limited) `
        -Settings (New-ScheduledTaskSettingsSet -AllowStartIfOnBatteries -DontStopIfGoingOnBatteries) | Out-Null
    Hecho "Registré «recordar»: al iniciar sesión $administrador, sin elevar, desde $ClonDelAdministrador."

    Get-ScheduledTask -TaskPath $Tareas | ForEach-Object {
        $info = Get-ScheduledTaskInfo -InputObject $_
        Decir ("{0}: como {1} ({2}); siguiente: {3}" -f $_.TaskName, $_.Principal.UserId,
            $_.Principal.LogonType, $(if ($info.NextRunTime) { $info.NextRunTime } else { 'al iniciar sesión' }))
    }
    Comprobar ('el Programador de tareas, abierto como administrador: Biblioteca > control-obra-sat. ' +
        '«descargar» dice «Ejecutar tanto si el usuario inició sesión como si no» y, en ' +
        'Configuración, «Ejecutar la tarea lo antes posible si no se realizó un inicio programado».')
}

# Como la cuenta: «revisar la instalación»; la ventana termina con su código.
function Paso-Revisar {
    Push-Location $R.Codigo
    try {
        & $R.Python -m sat revisar $R.Configuracion
        $Resultado.Codigo = $LASTEXITCODE
    } finally {
        Pop-Location
    }
}

$Host.UI.RawUI.WindowTitle = "Script de facturas del SAT: $Paso, como " +
    [Security.Principal.WindowsIdentity]::GetCurrent().Name
$Resultado = @{ Codigo = 0 }
try {
    if ($Paso -in 'carpeta', 'clon', 'configuracion', 'credenciales', 'revisar') {
        $R = Usar-ElPerfilDeLaCuenta
    }
    & "Paso-$Paso"
} catch {
    Write-Host ''
    Write-Host "  No terminó: $($_.Exception.Message)" -ForegroundColor Red
    $Resultado.Codigo = 1
}
Write-Host ''
Read-Host '  Enter para cerrar esta ventana y volver al asistente' | Out-Null
exit $Resultado.Codigo
