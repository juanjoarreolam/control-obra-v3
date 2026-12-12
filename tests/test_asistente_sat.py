"""Lo que el asistente de instalación del script del SAT corre como la cuenta del script: la cuenta
solo corre código que el administrador ya revisó (historia 28 de la spec #446). Y la prueba de
«recordar» al registrar su tarea. El asistente no se prueba en CI; esto revisa su texto."""

import re
from pathlib import Path

from django.conf import settings

RAIZ = Path(settings.BASE_DIR)
ASISTENTE = RAIZ / "scripts" / "asistente-sat.ps1"
ASISTENTE_SH = RAIZ / "scripts" / "asistente-sat.sh"


def test_el_asistente_instala_uv_de_una_version_fija():
    texto = ASISTENTE.read_text(encoding="utf-8")
    instaladores = re.findall(r"https://astral\.sh/uv/[^'\"\s]*install\.ps1", texto)

    assert instaladores, "el asistente ya no instala uv: revisa esta guarda"
    for instalador in instaladores:
        assert re.fullmatch(r"https://astral\.sh/uv/\d+\.\d+\.\d+/install\.ps1", instalador), (
            f"{instalador}: el instalador «latest» cambia sin que nadie lo revise; fija la versión"
        )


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
