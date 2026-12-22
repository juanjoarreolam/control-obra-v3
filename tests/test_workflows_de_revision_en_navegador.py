"""Los workflows de la revisión (`.claude/workflows/`), corridos en Chromium con agentes simulados:
cómo reparte `correccion-por-tamano` los hallazgos entre sus correctores, quién resuelve un choque
al fusionarlos y cuándo hay cierre; y desde dónde mide `revision-por-tamano`. Cada agente contesta
lo que la prueba le pone a su etiqueta."""

from pathlib import Path

import pytest

from obras.tests.utiles import crear_usuario

pytestmark = pytest.mark.django_db(transaction=True, serialized_rollback=True)

WORKFLOWS = Path(__file__).resolve().parent.parent / ".claude" / "workflows"
ARBOL = "C:/repo/arbol"
OPUS = ("opus", "xhigh")
SONNET = ("sonnet", "medium")

_CORRER = """async ({guion, args, respuestas}) => {
  const llamadas = []
  const agent = async (prompt, {label, model, effort}) => {
    llamadas.push({prompt, label, modelo: [model, effort]})
    return respuestas[label] ?? null
  }
  const Asincrona = (async () => {}).constructor
  const correr = new Asincrona('args', 'agent', 'log', 'phase', guion)
  return {resultado: await correr(args, agent, () => {}, () => {}), llamadas}
}"""


@pytest.fixture
def correr(navegador):
    """`correr(nombre, args, respuestas)`: lo que devuelve y lo que pidió a cada agente."""
    pagina = navegador(crear_usuario("quien-revisa"))

    def _correr(nombre, args, respuestas=None):
        guion = (WORKFLOWS / f"{nombre}.js").read_text(encoding="utf-8")
        guion = guion.replace("export const meta", "const meta", 1)
        args = {"rama": "spec/9-algo", "carpeta": "C:/notas", "spec": 9, **args}
        salida = pagina.evaluate(
            _CORRER, {"guion": guion, "args": args, "respuestas": respuestas or {}}
        )
        return salida["resultado"], salida["llamadas"]

    return _correr


def _hallazgo(id_, archivo, *relacionados, severidad="menor"):
    return {
        "id": id_,
        "eje": "standards",
        "tipo": "error",
        "severidad": severidad,
        "confianza": "alta",
        "archivo": archivo,
        "relacionados": list(relacionados),
        "resumen": f"lo de {id_}",
    }


@pytest.fixture
def reparto(correr):
    def _reparto(hallazgos):
        resultado, llamadas = correr(
            "correccion-por-tamano", {"hallazgos": hallazgos, "fase": "plan"}
        )
        assert llamadas == []
        return resultado["reparto"]

    return _reparto


# El reparto. Un menor pesa 2 y un grave, 3; va un corrector por cada 24.


def test_un_relacionado_comun_no_junta_todo_en_un_corrector(reparto):
    """24 menores de 24 archivos que además cambian `pagos.py`: 48 de peso, dos correctores. El
    primero llena su parte (24) y la holgura (3)."""
    hallazgos = [_hallazgo(f"S{n}", f"compras/a{n}.py", "compras/pagos.py") for n in range(24)]

    primero, segundo = reparto(hallazgos)

    assert (primero["carga"], segundo["carga"]) == (26, 22)
    assert sorted(primero["hallazgos"] + segundo["hallazgos"]) == sorted(h["id"] for h in hallazgos)
    assert primero["compartidos"] == segundo["compartidos"] == ["compras/pagos.py"]


def test_los_del_mismo_archivo_no_se_parten_aunque_pasen_de_la_carga(reparto):
    del_grande = [_hallazgo(f"G{n}", "compras/facturas.py") for n in range(14)]
    sueltos = [_hallazgo(f"S{n}", f"obras/a{n}.py") for n in range(3)]

    primero, segundo = reparto([*sueltos, *del_grande])

    assert sorted(primero["hallazgos"]) == sorted(h["id"] for h in del_grande)
    assert sorted(segundo["hallazgos"]) == ["S0", "S1", "S2"]
    assert primero["compartidos"] == segundo["compartidos"] == []


def test_los_que_cambian_los_mismos_archivos_van_juntos_si_caben(reparto):
    """Dos temas de 8 menores, uno alrededor de cada archivo, que llegan de dos en dos: por carga
    sola, cada par se partiría entre los dos correctores."""
    hallazgos = [
        _hallazgo(f"{tema}{n}", f"{tema}/a{n}.py", f"{tema}/views.py")
        for par in range(0, 8, 2)
        for tema in ("pagos", "avance")
        for n in (par, par + 1)
    ]

    primero, segundo = reparto(hallazgos)

    assert sorted(primero["hallazgos"]) == [f"pagos{n}" for n in range(8)]
    assert sorted(segundo["hallazgos"]) == [f"avance{n}" for n in range(8)]
    assert primero["compartidos"] == segundo["compartidos"] == []


def test_nunca_sale_un_corrector_sin_hallazgos(reparto):
    """50 de peso piden tres correctores, pero los dos archivos chicos van juntos: salen dos."""
    grande = [_hallazgo(f"G{n}", "compras/facturas.py") for n in range(20)]
    chicos = [_hallazgo(f"A{n}", "obras/a.py", "obras/views.py") for n in range(3)]
    chicos += [_hallazgo(f"B{n}", "obras/b.py", "obras/views.py") for n in range(2)]

    primero, segundo = reparto([*grande, *chicos])

    assert (primero["carga"], segundo["carga"]) == (40, 10)
    assert [primero["nombre"], segundo["nombre"]] == ["corr9_1", "corr9_2"]


def test_los_graves_van_primero_en_la_lista_de_su_corrector(reparto):
    (unico,) = reparto(
        [
            _hallazgo("M1", "obras/a.py"),
            _hallazgo("G1", "obras/b.py", severidad="grave"),
            _hallazgo("M2", "obras/b.py"),
        ]
    )

    assert unico["hallazgos"][0] == "G1"
    assert (unico["nombre"], unico["carga"]) == ("corr9", 7)


# La fusión y el cierre.


def _corregido(numero, *ids):
    return {
        "rama": f"icorr9_{numero}",
        "commit": f"c{numero}",
        "arreglados": list(ids),
        "descartados": [],
        "pendientes": [],
        "pruebas": "en verde",
    }


def _fusion(ok, *conflictos, antes="a" * 8, despues="b" * 8):
    return {
        "ok": ok,
        "antes": antes,
        "despues": despues,
        "conflictos": list(conflictos),
        "pruebas": "en verde",
    }


CIERRE = {"informe": "C:/notas/cierre_9/informe.md", "hallazgos": []}


@pytest.fixture
def corregir(correr):
    """Dos correctores de 12 menores, que comparten `pagos/views.py`: es del segundo."""

    def _corregir(**respuestas):
        hallazgos = [_hallazgo(f"A{n}", "compras/pagos.py", "pagos/views.py") for n in range(13)]
        hallazgos += [_hallazgo(f"B{n}", "pagos/views.py") for n in range(12)]
        fijas = {
            "corrector corr9_1": _corregido(1, "A0"),
            "corrector corr9_2": _corregido(2, "B0"),
            "fusionar corr9_1": _fusion(True),
            "fusionar corr9_2": _fusion(True, antes="b" * 8, despues="c" * 8),
            "revisor cierre": CIERRE,
        }
        resultado, llamadas = correr(
            "correccion-por-tamano",
            {"hallazgos": hallazgos, "arbol": ARBOL},
            {**fijas, **{k.replace("__", " "): v for k, v in respuestas.items()}},
        )
        return resultado, {llamada["label"]: llamada for llamada in llamadas}

    return _corregir


def test_a_cada_corrector_se_le_dice_que_archivos_comparte_y_de_quien_son(corregir):
    _, llamadas = corregir()

    del_primero = llamadas["corrector corr9_1"]["prompt"]
    del_segundo = llamadas["corrector corr9_2"]["prompt"]
    assert "pagos/views.py (también puede cambiarlo corr9_2)" in del_primero
    assert "pagos/views.py (es tuyo; también puede cambiarlo corr9_1)" in del_segundo
    # La punta que fusionan es la local: ahí están los correctores que ya terminaron.
    assert "git merge spec/9-algo, sin origin/" in del_primero


def test_sin_choque_fusiona_sonnet_y_lo_menor_no_pide_cierre(corregir):
    resultado, llamadas = corregir()

    assert tuple(llamadas["fusionar corr9_1"]["modelo"]) == SONNET
    assert not [etiqueta for etiqueta in llamadas if "choque" in etiqueta]
    assert "revisor cierre" not in llamadas
    assert "Sin revisión de cierre" in resultado["cierre"]
    assert "estado" not in resultado


def test_un_choque_lo_resuelve_opus_y_pide_cierre(corregir):
    respuestas = {
        "fusionar corr9_2": _fusion(False, "pagos/views.py"),
        "resolver el choque de corr9_2": _fusion(True, antes="b" * 8, despues="d" * 8),
    }

    resultado, llamadas = corregir(**{k.replace(" ", "__"): v for k, v in respuestas.items()})

    resuelve = llamadas["resolver el choque de corr9_2"]
    assert tuple(resuelve["modelo"]) == OPUS
    assert "Va a chocar en pagos/views.py" in resuelve["prompt"]
    del_cierre = llamadas["revisor cierre"]["prompt"]
    assert "pagos/views.py (al fusionar corr9_2)" in del_cierre
    assert f"{'a' * 8}...{'d' * 8}" in del_cierre
    assert resultado["cierre"]["informe"] == CIERRE["informe"]
    assert "estado" not in resultado


def test_un_choque_sin_resolver_deja_la_correccion_incompleta(corregir):
    resultado, _ = corregir(fusionar__corr9_2=_fusion(False, "pagos/views.py"))

    assert resultado["estado"] == "FUSIÓN INCOMPLETA: corr9_2 no quedó dentro de la rama"


# La medida del diff.


@pytest.mark.parametrize(
    ("args", "raiz"), [({"arbol": ARBOL}, ARBOL), ({}, "<raíz>")], ids=["con-arbol", "sin-arbol"]
)
def test_la_medida_dice_la_raiz_del_repo_en_cada_comando(correr, args, raiz):
    medida = '{"carga": 3, "archivos": 1, "plan": {"revisores": [], "riesgos": [], "motivo": "x"}}'

    resultado, (medir,) = correr(
        "revision-por-tamano", {**args, "fase": "plan"}, {"medir el diff": {"json": medida}}
    )

    assert f'git -C "{raiz}" fetch origin' in medir["prompt"]
    assert f'"{raiz}/scripts/medir_diff.py" origin/main origin/spec/9-algo' in medir["prompt"]
    assert ("git rev-parse --show-toplevel" in medir["prompt"]) == (not args)
    assert resultado["plan"]["carga"] == 3
