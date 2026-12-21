"""El script que mide un diff (`scripts/medir_diff.py`): lo que el workflow de revisión lee para
decidir cuántos revisores lanza. Sus cifras salen del script, no de un agente: aquí se fijan con
un repo de git armado en la prueba."""

import importlib.util
import json
import subprocess
import sys
from pathlib import Path

import pytest

RAIZ = Path(__file__).resolve().parent.parent
SCRIPT = RAIZ / "scripts" / "medir_diff.py"


def _script():
    spec = importlib.util.spec_from_file_location("medir_diff", SCRIPT)
    modulo = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(modulo)
    return modulo


medir_diff = _script()


@pytest.mark.parametrize(
    ("ruta", "clase"),
    [
        ("compras/models.py", "py"),
        ("compras/tests/test_pedidos.py", "test"),
        ("compras/tests/utiles.py", "test"),
        ("tests/elementos.py", "test"),
        ("conftest.py", "test"),
        ("compras/migrations/0003_algo.py", "mig"),
        ("docs/adr/0032-doble-envio.md", "doc"),
        ("CLAUDE.md", "doc"),
        ("templates/compras/pedido.html", "front"),
        ("static/app.js", "front"),
        ("paleta-cima.css", "front"),
        ("static/htmx.min.js", "otro"),
        ("uv.lock", "otro"),
    ],
)
def test_cada_ruta_cae_en_su_clase(ruta, clase):
    assert medir_diff.clasificar(ruta) == clase


def test_una_prueba_dentro_de_una_app_no_cuenta_como_codigo_de_la_app():
    # El control positivo de arriba: compras/models.py es py. Aquí, el mismo prefijo es prueba.
    assert medir_diff.clasificar("compras/models.py") == "py"
    assert medir_diff.clasificar("compras/tests/test_models.py") == "test"


def test_el_numstat_con_renombrado_y_binario():
    # Un renombrado trae «a<TAB>d<TAB>», y luego el origen y el destino, cada uno con su NUL.
    partes = [
        "10\t2\tcompras/views.py",
        "0\t0\t",
        "viejo.py",
        "nuevo.py",
        "-\t-\tstatic/logo.png",
        "",
    ]
    salida = "\0".join(partes)
    assert medir_diff.leer_numstat(salida) == [
        ("compras/views.py", 10, 2),
        ("nuevo.py", 0, 0),
        ("static/logo.png", 0, 0),
    ]


def test_la_carga_pesa_un_cuarto_las_pruebas_y_no_cuenta_migraciones_ni_documentos():
    filas = [
        ("compras/views.py", 100, 20),  # py: 120
        ("templates/compras/p.html", 40, 10),  # front: 50
        ("compras/tests/test_p.py", 70, 10),  # test: 80
        ("compras/migrations/0002_x.py", 300, 200),  # mig: 500, no cuenta
        ("docs/notas.md", 200, 100),  # doc: 300, no cuenta
    ]
    resumen = medir_diff.resumir(filas)
    assert resumen["totales"] == {
        "py": 120,
        "front": 50,
        "test": 80,
        "mig": 500,
        "doc": 300,
        "otro": 0,
    }
    assert resumen["carga"] == 120 + 50 + 20
    por_unidad = {u["unidad"]: u for u in resumen["unidades"]}
    assert por_unidad["compras"]["carga"] == 120 + 20
    assert por_unidad["templates"]["carga"] == 50
    assert por_unidad["docs"]["carga"] == 0
    assert [u["unidad"] for u in resumen["unidades"]] == ["compras", "templates", "docs"]


def test_los_riesgos_salen_de_las_rutas_y_sin_ellas_no_hay_ninguno():
    con = medir_diff.resumir(
        [("cuentas/permisos.py", 3, 1), ("cuentas/doble_envio.py", 2, 0)],
        ["compras/migrations/0009_d.py"],
    )
    assert con["riesgos"] == ["permisos", "doble_envio", "migracion_de_datos"]
    sin = medir_diff.resumir([("compras/models.py", 3, 1), ("compras/migrations/0009_d.py", 5, 0)])
    assert sin["riesgos"] == []


def _git(raiz, *args):
    return subprocess.run(
        ["git", "-C", str(raiz), "-c", "user.name=t", "-c", "user.email=t@t", *args],
        capture_output=True,
        text=True,
        check=True,
    )


def _escribir(raiz, ruta, lineas):
    destino = Path(raiz) / ruta
    destino.parent.mkdir(parents=True, exist_ok=True)
    destino.write_text("".join(f"linea {n}\n" for n in range(lineas)), encoding="utf-8")


@pytest.fixture
def repo(tmp_path):
    _git(tmp_path, "init", "-b", "main")
    _escribir(tmp_path, "compras/models.py", 5)
    _git(tmp_path, "add", ".")
    _git(tmp_path, "commit", "-m", "base")
    _git(tmp_path, "switch", "-c", "rama")
    _escribir(tmp_path, "compras/views.py", 10)
    _escribir(tmp_path, "compras/tests/test_views.py", 8)
    _escribir(tmp_path, "cuentas/permisos.py", 2)
    _escribir(tmp_path, "docs/nota.md", 5)
    migracion = tmp_path / "compras" / "migrations" / "0002_datos.py"
    migracion.parent.mkdir(parents=True)
    migracion.write_text("operations = [RunPython(f)]\n", encoding="utf-8")
    _git(tmp_path, "add", ".")
    _git(tmp_path, "commit", "-m", "cambios")
    return tmp_path


def test_mide_un_repo_real(repo):
    resumen = medir_diff.medir("main", "rama", str(repo))
    assert resumen["archivos"] == 5
    assert resumen["totales"] == {"py": 12, "front": 0, "test": 8, "mig": 1, "doc": 5, "otro": 0}
    assert resumen["carga"] == 12 + 2
    assert [(u["unidad"], u["carga"]) for u in resumen["unidades"]] == [
        ("compras", 12),
        ("cuentas", 2),
        ("docs", 0),
    ]
    assert resumen["riesgos"] == ["permisos", "migracion_de_datos"]
    assert resumen["migraciones_de_datos"] == ["compras/migrations/0002_datos.py"]
    punta = _git(repo, "rev-parse", "rama").stdout.strip()
    assert resumen["punta_sha"] == punta
    assert resumen["base_sha"] == _git(repo, "rev-parse", "main").stdout.strip()
    assert resumen["punta_sha"] != resumen["base_sha"]


def test_una_migracion_sin_runpython_no_es_riesgo(repo):
    _escribir(repo, "compras/migrations/0002_datos.py", 4)
    _git(repo, "add", ".")
    _git(repo, "commit", "-m", "la migración ya no es de datos")
    assert "migracion_de_datos" not in medir_diff.medir("main", "rama", str(repo))["riesgos"]


def test_el_script_imprime_el_json_en_una_linea(repo):
    corrida = subprocess.run(
        [sys.executable, "-I", str(SCRIPT), "main", "rama", "--raiz", str(repo)],
        capture_output=True,
        text=True,
        encoding="utf-8",
        check=True,
    )
    assert len(corrida.stdout.strip().splitlines()) == 1
    assert json.loads(corrida.stdout)["carga"] == 14


def test_una_referencia_que_no_existe_falla_con_su_nombre(repo):
    with pytest.raises(SystemExit, match="no-existe"):
        medir_diff.medir("main", "no-existe", str(repo))


def _pares(*pares):
    """Las filas de numstat y el detalle de un diff armado a mano: (ruta, líneas agregadas)."""
    filas = [(ruta, lineas, 0) for ruta, lineas in pares]
    detalle = [{"ruta": ruta, "lineas": lineas} for ruta, lineas in pares]
    return filas, detalle


def _plan(pares, tickets=(), esfuerzo_alto=False, de_datos=()):
    filas, detalle = _pares(*pares)
    resumen = medir_diff.resumir(filas, de_datos)
    return medir_diff.planear(resumen, detalle, tickets, esfuerzo_alto)


def _ids(plan):
    return [r["id"] for r in plan["revisores"]]


def test_una_carga_de_cuarenta_no_pide_revisor_y_una_de_cuarenta_y_una_pide_uno():
    assert _ids(_plan([("compras/models.py", 40)])) == []
    assert _ids(_plan([("compras/models.py", 41)])) == ["standards"]


def test_con_tickets_el_unico_revisor_lleva_los_dos_ejes_hasta_tres_tickets_y_setecientos():
    assert _ids(_plan([("compras/models.py", 700)], tickets=[10, 11, 12])) == ["ambos"]
    # Un ticket más y cuatro tickets ya piden un revisor por eje; con la carga pasa igual.
    assert _ids(_plan([("compras/models.py", 700)], tickets=[10, 11, 12, 13])) == [
        "standards",
        "spec",
    ]
    assert _ids(_plan([("compras/models.py", 701)], tickets=[10, 11, 12])) == ["standards", "spec"]


def test_el_unico_revisor_trae_los_tickets_y_todo_el_diff():
    (revisor,) = _plan([("compras/models.py", 100)], tickets=[10, 11])["revisores"]
    assert revisor["eje"] == "ambos"
    assert revisor["tickets"] == [10, 11]
    assert revisor["archivos"] is None


def test_el_riesgo_nunca_deja_menos_de_un_revisor_por_eje():
    pequeno = ("cuentas/permisos.py", 5)
    assert _ids(_plan([("cuentas/models.py", 5)], tickets=[10, 11])) == []
    assert _ids(_plan([pequeno], tickets=[10, 11])) == ["standards", "spec"]
    # Sin tickets no hay eje Spec: el riesgo deja el de Standards.
    assert _ids(_plan([pequeno])) == ["standards"]


def test_el_esfuerzo_alto_no_vuelve_revisable_un_diff_sin_codigo():
    # Con carga 40 (el borde) el esfuerzo alto no pide revisor; con 41 sí pide los dos ejes.
    assert _ids(_plan([("compras/models.py", 40)], tickets=[10, 11], esfuerzo_alto=True)) == []
    assert _ids(_plan([("compras/models.py", 41)], tickets=[10, 11], esfuerzo_alto=True)) == [
        "standards",
        "spec",
    ]
    # El control: un cambio de permisos de carga 5 sí pide revisor, con o sin esfuerzo.
    assert _ids(_plan([("cuentas/permisos.py", 5)], tickets=[10, 11])) == ["standards", "spec"]


def test_una_migracion_de_datos_y_el_esfuerzo_alto_cuentan_como_riesgo():
    chico = [("compras/models.py", 100)]
    assert _ids(_plan(chico, tickets=[10, 11])) == ["ambos"]
    assert _ids(_plan(chico, tickets=[10, 11], esfuerzo_alto=True)) == ["standards", "spec"]
    con_datos = _plan(chico, tickets=[10, 11], de_datos=["compras/migrations/0003_d.py"])
    assert _ids(con_datos) == ["standards", "spec"]
    assert con_datos["riesgos"] == ["migracion_de_datos"]


@pytest.mark.parametrize(
    ("carga", "de_standards"),
    [(2500, 1), (2501, 2), (5000, 2), (5001, 3), (7500, 3), (20000, 3)],
)
def test_un_revisor_de_standards_por_cada_dos_mil_quinientos_de_carga_con_tope_de_tres(
    carga, de_standards
):
    # Cada función pesa 500: el reparto tiene de dónde partir.
    funciones = [(f"compras/f{n:02d}.py", 500) for n in range(carga // 500)]
    resto = [("compras/resto.py", carga % 500)] if carga % 500 else []
    plan = _plan([*funciones, *resto])
    assert [r["eje"] for r in plan["revisores"]].count("standards") == de_standards
    assert plan["carga"] == carga


@pytest.mark.parametrize(
    ("tickets", "grupos"),
    [
        (5, [[1, 2, 3, 4, 5]]),
        (6, [[1, 2, 3], [4, 5, 6]]),
        (11, [[1, 2, 3, 4], [5, 6, 7, 8], [9, 10, 11]]),
        (16, [[1, 2, 3, 4, 5, 6], [7, 8, 9, 10, 11, 12], [13, 14, 15, 16]]),
    ],
)
def test_un_revisor_de_spec_por_cada_cinco_tickets_con_tope_de_tres_y_en_orden(tickets, grupos):
    plan = _plan([("compras/models.py", 1000)], tickets=list(range(1, tickets + 1)))
    de_spec = [r for r in plan["revisores"] if r["eje"] == "spec"]
    assert [r["tickets"] for r in de_spec] == grupos
    assert [r["id"] for r in de_spec] == (
        ["spec"] if len(grupos) == 1 else [f"spec{n}" for n in range(1, len(grupos) + 1)]
    )


def test_el_reparto_junta_el_modulo_su_prueba_y_su_plantilla_y_no_repite_archivos():
    detalle = [
        {"ruta": "almacen/salidas.py", "lineas": 600},
        {"ruta": "almacen/tests/test_salidas.py", "lineas": 1200},  # carga 300
        {"ruta": "compras/ligar.py", "lineas": 400},
        {"ruta": "compras/tests/test_ligar.py", "lineas": 800},  # carga 200
        {"ruta": "templates/compras/ligar.html", "lineas": 300},
        {"ruta": "pagos/nomina.py", "lineas": 900},
        {"ruta": "docs/nota.md", "lineas": 50},
        {"ruta": "compras/migrations/0002_x.py", "lineas": 30},
    ]
    tramos = medir_diff.repartir_archivos(detalle, 3)
    assert tramos == [
        [
            "almacen/salidas.py",
            "almacen/tests/test_salidas.py",
            "compras/migrations/0002_x.py",
            "docs/nota.md",
        ],
        ["compras/ligar.py", "compras/tests/test_ligar.py", "templates/compras/ligar.html"],
        ["pagos/nomina.py"],
    ]
    todos = [ruta for tramo in tramos for ruta in tramo]
    assert sorted(todos) == sorted(d["ruta"] for d in detalle)


def test_con_menos_funciones_que_tramos_salen_menos_tramos_y_ninguno_solo_de_documentos():
    detalle = [
        {"ruta": "compras/ligar.py", "lineas": 400},
        {"ruta": "compras/tests/test_ligar.py", "lineas": 800},
        {"ruta": "docs/nota.md", "lineas": 50},
    ]
    assert medir_diff.repartir_archivos(detalle, 3) == [
        ["compras/ligar.py", "compras/tests/test_ligar.py", "docs/nota.md"]
    ]


def test_un_diff_grande_reparte_los_archivos_entre_los_revisores_de_standards():
    pares = [(f"compras/f{n}.py", 1200) for n in range(6)]  # carga 7200: tres de Standards
    plan = _plan(pares, tickets=[1, 2])
    de_standards = [r for r in plan["revisores"] if r["eje"] == "standards"]
    assert [r["id"] for r in de_standards] == ["standards1", "standards2", "standards3"]
    assert [r["archivos"] for r in de_standards] == [
        ["compras/f0.py", "compras/f1.py"],
        ["compras/f2.py", "compras/f3.py"],
        ["compras/f4.py", "compras/f5.py"],
    ]
    assert "7200" in plan["motivo"]


def test_el_script_deja_porciones_json_con_los_archivos_de_cada_revisor_y_no_los_imprime(
    repo, tmp_path
):
    carpeta = tmp_path / "salida"
    corrida = subprocess.run(
        [
            sys.executable,
            "-I",
            str(SCRIPT),
            "main",
            "rama",
            "--raiz",
            str(repo),
            "--tickets",
            "7,8,9,10",
            "--salida",
            str(carpeta),
        ],
        capture_output=True,
        text=True,
        encoding="utf-8",
        check=True,
    )
    impreso = json.loads(corrida.stdout)["plan"]
    # La carga (14) es chica, pero el diff trae permisos y una migración de datos: dos ejes.
    assert [r["id"] for r in impreso["revisores"]] == ["standards", "spec"]
    assert impreso["revisores"][1]["tickets"] == [7, 8, 9, 10]
    assert "detalle" not in json.loads(corrida.stdout)
    porciones = json.loads((carpeta / "porciones.json").read_text(encoding="utf-8"))
    assert [r["id"] for r in porciones["revisores"]] == ["standards", "spec"]
    assert porciones["punta"] == "rama"
