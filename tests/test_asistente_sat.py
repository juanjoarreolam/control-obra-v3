"""Lo que el asistente de instalación del script del SAT corre como la cuenta del script: la cuenta
solo corre código que el administrador ya revisó (historia 28 de la spec #446). Y la prueba de
«recordar» al registrar su tarea. El asistente no se prueba entero en CI; esto revisa su texto y
corre, con dobles, las funciones que se pueden correr sueltas."""

import base64
import hashlib
import re
import zipfile
from pathlib import Path

import pytest
from django.conf import settings

from tests.en_bash import correr_en_bash, funcion_de_bash
from tests.en_powershell import correr_en_powershell, funcion_de_powershell

RAIZ = Path(settings.BASE_DIR)
ASISTENTE = RAIZ / "scripts" / "asistente-sat.ps1"
ASISTENTE_SH = RAIZ / "scripts" / "asistente-sat.sh"


def test_el_asistente_instala_uv_de_una_version_fija_con_su_huella():
    texto = ASISTENTE.read_text(encoding="utf-8")

    assert re.search(r"^\$VersionUv = '\d+\.\d+\.\d+'$", texto, re.MULTILINE)
    assert re.search(r"^\$HuellaUv = '[0-9a-f]{64}'$", texto, re.MULTILINE)
    descargas = re.findall(r"https://\S*/uv/\S*", texto)
    assert descargas == [
        'https://github.com/astral-sh/uv/releases/download/$VersionUv/uv-x86_64-pc-windows-msvc.zip"'
    ], "uv se baja solo de la versión fija: el «latest» cambia sin que nadie lo revise"
    assert "Invoke-Expression" not in texto  # nada de lo bajado se corre sin comparar


@pytest.mark.parametrize(("alterado", "queda"), [(False, True), (True, False)])
def test_uv_solo_se_instala_si_su_zip_tiene_la_huella_del_repo(tmp_path, alterado, queda):
    """Con un zip en lugar del de GitHub: si no es el de la huella, ni se descomprime ni queda."""
    bajado = tmp_path / "bajado.zip"
    with zipfile.ZipFile(bajado, "w") as zip_de_uv:
        zip_de_uv.writestr("uv.exe", "uv de prueba")
    huella = hashlib.sha256(bajado.read_bytes()).hexdigest()
    if alterado:
        with zipfile.ZipFile(bajado, "a") as zip_de_uv:
            zip_de_uv.writestr("otro.exe", "no venía")
    texto = ASISTENTE.read_text(encoding="utf-8")

    resultado = correr_en_powershell(
        tmp_path,
        "$ErrorActionPreference = 'Stop'",
        f"$env:TEMP = '{tmp_path}'",
        f"$VersionUv = '1.2.3'; $HuellaUv = '{huella}'",
        f"function Invoke-WebRequest($Uri, $OutFile, [switch] $UseBasicParsing) {{ "
        f"Write-Host \"baja $Uri\"; Copy-Item '{bajado}' $OutFile }}",
        funcion_de_powershell(texto, "Exigir-Huella"),
        funcion_de_powershell(texto, "Instalar-Uv"),
        f"Instalar-Uv '{tmp_path / 'uv'}'",
    )

    assert "/download/1.2.3/uv-x86_64-pc-windows-msvc.zip" in resultado.stdout  # sí llegó a bajarlo
    assert (resultado.returncode == 0) is queda, resultado.stdout + resultado.stderr
    assert (tmp_path / "uv" / "uv.exe").exists() is queda
    assert [z.name for z in tmp_path.glob("*.zip")] == ["bajado.zip"]  # no deja su descarga


def test_el_clon_solo_acepta_las_identidades_que_publica_github():
    """Las huellas son las de «GitHub's SSH key fingerprints», en la documentación de GitHub."""
    texto = ASISTENTE.read_text(encoding="utf-8")
    llaves = re.findall(r"'github\.com (\S+) (\S+)'", texto)

    huellas = {
        tipo: base64.b64encode(hashlib.sha256(base64.b64decode(llave)).digest()).decode()
        for tipo, llave in llaves
    }
    assert huellas == {
        "ssh-ed25519": "+DiY3wvvV6TuJJhbpZisF/zLDA0zPMSvHdkr4UvCOqU=",
        "ecdsa-sha2-nistp256": "p2QAMXNIC1TJYWeIOttrVc98/R1BUFWu3/LiyKgUfQM=",
    }
    clon = texto[texto.index("\nfunction Paso-Clon {") :]
    assert re.findall(r"StrictHostKeyChecking=(\w+)", texto) == ["yes"]
    assert clon.index("WriteAllLines($conocidos, $IdentidadesDeGitHub)") < clon.index("git clone")


# Anota el cargador que recibe la otra ventana y guarda el archivo del paso como ella lo leería.
OTRA_VENTANA = r"""
printf '%s' "$ASISTENTE_CARGADOR" > "$BITACORA"
cp "$PASO_PS1" "$BITACORA.ps1"
"""
# Algo cambia el archivo del paso, si ya está escrito, justo antes de que se calcule una huella.
SHA256SUM = r"""
if [[ -f "$PASO_PS1" ]]; then printf '# cambiado\n' >> "$PASO_PS1"; fi
exec /usr/bin/sha256sum "$@"
"""


def test_la_huella_del_paso_es_la_de_lo_que_el_asistente_armo_no_la_del_archivo(tmp_path):
    """La otra ventana, que puede ser la elevada, compara el archivo con esa huella: si se calculara
    del archivo ya escrito, aceptaría lo que algo le hubiera cambiado en medio."""
    sh = ASISTENTE_SH.read_text(encoding="utf-8")
    paso = tmp_path / "paso.ps1"
    bitacora = tmp_path / "cargador"
    guion = tmp_path / "guion.sh"
    guion.write_text(
        "set -euo pipefail\n"
        "note() { :; }\n"
        "CUENTA=cuenta-x AVISO='C:\\aviso' REPO=uno/dos HORA=02:00 APP= SID_ADMIN=S-1 LANZADOR=x\n"
        f"CLON='{RAIZ.as_posix()}' PASOS='{ASISTENTE.as_posix()}' PASO_WIN='C:\\paso.ps1'\n"
        + "".join(funcion_de_bash(sh, f) for f in ("correr_paso",))
        + "codificar() { printf x; }\n"
        'texto_ps() { printf "\'%s\'" "$1"; }\n'
        "correr_paso elevado cuenta\n",
        encoding="utf-8",
        newline="\n",
    )

    resultado = correr_en_bash(
        guion.as_posix(),
        dobles={
            "powershell.exe": OTRA_VENTANA,
            "sha256sum": SHA256SUM,
            "cygpath": 'printf "%s" "$2"',
        },
        carpeta=tmp_path / "dobles",
        PASO_PS1=paso.as_posix(),
        BITACORA=bitacora.as_posix(),
    )

    assert resultado.returncode == 0, resultado.stdout.decode()
    escrito = Path(f"{bitacora}.ps1").read_bytes()
    armado = escrito.replace(b"# cambiado\n", b"")
    assert armado.startswith(b"$Paso = 'cuenta'\n$Cuenta = 'cuenta-x'\n")
    assert armado.endswith(ASISTENTE.read_bytes().replace(b"\r\n", b"\n"))
    [huella] = re.findall(r"-ne'([0-9a-f]{64})'", bitacora.read_text(encoding="utf-8"))
    assert huella == hashlib.sha256(armado).hexdigest()
    assert not paso.exists()  # al terminar no lo deja


def _funcion(texto: str, nombre: str) -> str:
    """El cuerpo de una función de bash del asistente."""
    inicio = texto.index(f"\n{nombre}() {{\n")
    return texto[inicio : texto.index("\n}\n", inicio)]


def test_al_registrar_recordar_el_asistente_lo_corre_como_su_tarea_con_el_estado_de_ejemplo():
    sh = ASISTENTE_SH.read_text(encoding="utf-8")
    probar = _funcion(sh, "probar_recordar")
    [ejemplo] = re.findall(r'^EJEMPLO="\$CLON/([^"]+)"', sh, re.MULTILINE)

    # La tarea: el pythonw.exe del clon del administrador, desde ese clon.
    assert re.search(
        r"Join-Path \$ClonDelAdministrador '\.venv\\Scripts\\pythonw\.exe'\) `\s+"
        r'-Argument "-m sat recordar .*-WorkingDirectory \$ClonDelAdministrador',
        ASISTENTE.read_text(encoding="utf-8"),
    )
    # La prueba: lo mismo, con el estado de ejemplo, el que prueba
    # tests/test_recordar_sin_el_nucleo.py.
    assert 'pythonw="$CLON/.venv/Scripts/pythonw.exe"' in probar
    assert '(cd "$CLON" && "$pythonw" -m sat recordar "$(cygpath -w "$EJEMPLO")")' in probar
    assert (RAIZ / ejemplo).is_file(), ejemplo
    # Corre al registrar la tarea, en la etapa 8.
    etapa_8 = _funcion(sh, "etapa_8")
    assert etapa_8.index("hacer elevado tareas") < etapa_8.index("probar_recordar")


def test_si_recordar_falla_el_asistente_lo_repite_con_python_para_que_se_vea_la_traza():
    """pythonw.exe no escribe en la consola: «lo de arriba dice qué falló» solo es cierto si antes
    corre lo mismo con el python.exe del mismo .venv, que sí la escribe."""
    probar = _funcion(ASISTENTE_SH.read_text(encoding="utf-8"), "probar_recordar")

    assert 'python="$CLON/.venv/Scripts/python.exe"' in probar
    con_python = '(cd "$CLON" && "$python" -m sat recordar "$(cygpath -w "$EJEMPLO")")'
    assert con_python in probar
    assert probar.index(con_python) < probar.index("Lo de arriba dice qué falló")


def test_la_ventana_de_la_cuenta_se_abre_y_se_espera_con_process_start():
    """Con -Credential, «Start-Process -Wait» de Windows PowerShell da «Acceso denegado» a quien no
    corre como administrador: la ventana se abre, el asistente cree que no y borra su paso."""
    sh = ASISTENTE_SH.read_text(encoding="utf-8")
    [lanzador] = re.findall(r"^LANZADOR=\$\(cat <<'PS'\n(.*?)^PS$", sh, re.MULTILINE | re.DOTALL)
    codigo = "\n".join(r for r in lanzador.splitlines() if not r.lstrip().startswith("#"))

    # Start-Process queda solo para la ventana elevada.
    assert re.findall(r"Start-Process \$powershell (-\w+)", codigo) == ["-Verb"]
    assert "$inicio.LoadUserProfile = $true" in codigo
    assert "$p = [System.Diagnostics.Process]::Start($inicio)" in codigo
    assert "$p.WaitForExit()" in codigo


def test_antes_de_registrar_descargar_la_cuenta_recibe_el_permiso_de_trabajo_por_lotes():
    """Sin él la tarea se registra sin queja y no arranca nunca (0x80070569): el grupo Usuarios no
    lo da, y «Usuarios del registro de rendimiento» (S-1-5-32-559) sí."""
    ps1 = ASISTENTE.read_text(encoding="utf-8")
    tareas = ps1[ps1.index("\nfunction Paso-Tareas {") :]
    alta = "Add-LocalGroupMember -SID 'S-1-5-32-559' -Member $Cuenta"
    registro = "Register-ScheduledTask -TaskPath $Tareas -TaskName 'descargar'"

    assert alta in tareas
    assert tareas.index(alta) < tareas.index(registro)
