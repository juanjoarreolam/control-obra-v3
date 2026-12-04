"""La explosión de un renglón con opciones: los tipos de recurso que se leen y la mano de obra a
salario base, a salario real o a ambos (spec #515, historias 1 a 7, 10, 11, 17, 19, 20, 22 y 23).

El muro del Edificio 1 del sintético (Muro × 40, renglón 22), calculado a mano:

| Insumo | Tipo de recurso | Cantidad | A salario real | Salario base | A salario base |
|---|---|---|---|---|---|
| MAT-ARE Arena | Material | 0.8 m3 | 240 | | |
| MAT-CEM Cemento gris | Material | 4 bultos | 800 | | |
| MO-ALB Albañil | Mano de obra | 4 jor | 2,000 | 369.14 (FSR 1.3545) | 1,476.56 |
| MO-PEON Peón | Mano de obra | 4 jor | 1,200 | 218.45 (FSR 1.37332) | 873.80 |
| HE-MEN Herramienta menor | Herramienta | `(%)mo` | 96 | | |
| EQ-REV Revolvedora | Equipo con costo horario | 2 horas | 200 | | |

Todo: $4,536.00 a salario real y $3,686.36 a salario base (dividir la mano de obra entre un solo
FSR daría otra cifra: 3,200 / 1.3545 = 2,362.50, no 2,350.36). Sin la herramienta (quien no ve la
bolsa): $4,440.00 y $3,590.36."""

import re

import pytest
from django.urls import reverse

from cuentas.tests.montos import muestra_monto
from obras.tests.utiles import asignar, crear_obra, crear_usuario
from presupuesto import partidas
from presupuesto.models import Insumo, PartidaDeControl
from presupuesto.tests.utiles import (
    ACERO,
    MUROS_DEL_1,
    archivo_sintetico,
    de_otro_archivo,
    modificado_en_opus,
    publicar_sin_el_peon,
    publicar_sin_el_peon_ni_el_fierrero,
    publicar_sin_salarios,
    publicar_sintetico,
    recursos_con,
    renglon_de_opus,
)
from tests.elementos import elemento, elementos, texto

pytestmark = pytest.mark.django_db

MURO = 22  # Muro × 40 del Edificio 1


@pytest.fixture
def obra():
    return crear_obra()


def _quien(client, rol, obra):
    usuario = crear_usuario(f"{rol}-explosion")
    asignar(usuario, rol, obra)
    client.force_login(usuario)
    return client


def _url(presupuesto, opus_id=MURO) -> str:
    return reverse(
        "presupuesto:explosion", args=[presupuesto.pk, renglon_de_opus(presupuesto, opus_id).pk]
    )


def _explosion(client, presupuesto, consulta="", opus_id=MURO) -> str:
    respuesta = client.get(_url(presupuesto, opus_id) + consulta)
    assert respuesta.status_code == 200
    return respuesta.text


def _claves(html) -> list[str]:
    return [texto(elemento(fila, "[data-clave]")) for fila in elementos(html, "[data-insumo]")]


def _casillas(html) -> list[tuple[str, str, bool]]:
    """(valor, texto, marcada) de cada casilla de tipo de recurso, en orden."""
    return [
        (re.search(r'data-tipo="([^"]*)"', casilla)[1], texto(casilla), " checked" in casilla)
        for casilla in elementos(elemento(html, "[data-opciones]"), "[data-tipo]")
    ]


def test_al_entrar_hay_una_casilla_marcada_por_cada_tipo_de_recurso_que_el_renglon_trae(
    client, obra
):
    presupuesto = publicar_sintetico(obra).presupuesto

    html = _explosion(_quien(client, "compras", obra), presupuesto)

    # Ni equipo, ni auxiliar, ni concepto: el muro no los trae (el mortero baja a sus materiales).
    assert _casillas(html) == [
        ("1", "Material", True),
        ("2", "Mano de obra", True),
        ("3", "Herramienta", True),
        ("5", "Equipo con costo horario", True),
    ]
    assert _claves(elemento(html, "[data-total]")) == [
        "EQ-REV",
        "HE-MEN",
        "MAT-ARE",
        "MAT-CEM",
        "MO-ALB",
        "MO-PEON",
    ]
    assert muestra_monto(elemento(html, "[data-total-a-salario-real]"), "4536.00")


def test_lo_desmarcado_sale_de_las_filas_y_del_total_y_lo_demas_sigue(client, obra):
    presupuesto = publicar_sintetico(obra).presupuesto

    html = _explosion(_quien(client, "compras", obra), presupuesto, "?tipos=1&tipos=3")

    assert _casillas(html) == [
        ("1", "Material", True),
        ("2", "Mano de obra", False),
        ("3", "Herramienta", True),
        ("5", "Equipo con costo horario", False),
    ]
    total = elemento(html, "[data-total]")
    assert _claves(total) == ["HE-MEN", "MAT-ARE", "MAT-CEM"]
    # 240 + 800 de material y 96 de herramienta.
    assert muestra_monto(elemento(total, "[data-total-a-salario-real]"), "1136.00")


def _con_muros_de_partida(obra):
    """El sintético con «Muros» del Edificio 1 (renglón 21) de partida de control: la explosión
    del Edificio 1 (20) trae su sección y la de lo sin partida (la cimentación, cuyo firme lleva
    0.1 m2 de muro por m2: 12.0004 m2, 1.20004 jornales de cada categoría)."""
    presupuesto = publicar_sintetico(obra).presupuesto
    control = crear_usuario("control")
    asignar(control, "control-de-obra", obra)
    partidas.elegir(control, presupuesto, [renglon_de_opus(presupuesto, 21)])
    return presupuesto, PartidaDeControl.objects.get(renglon__opus_id=21)


def test_el_filtro_tambien_sale_de_los_subtotales_por_partida_de_control(client, obra):
    presupuesto, muros = _con_muros_de_partida(obra)

    html = _explosion(
        _quien(client, "compras", obra),
        presupuesto,
        "?tipos=2&division=partida-de-control",
        opus_id=20,
    )

    de_muros = elemento(html, f"[data-partida={muros.pk}]")
    sin = elemento(html, "[data-sin-partida-de-control]")
    assert _claves(de_muros) == ["MO-ALB", "MO-PEON"]
    assert _claves(sin) == ["MO-ALB", "MO-PEON"]
    # 4 jornales × 500 + 4 × 300; 1.20004 × 500 + 1.20004 × 300 = 960.032.
    assert muestra_monto(elemento(de_muros, "[data-subtotal-a-salario-real]"), "3200.00")
    assert muestra_monto(elemento(sin, "[data-subtotal-a-salario-real]"), "960.03")
    assert muestra_monto(elemento(html, "[data-total-a-salario-real]"), "4160.03")
    # A salario base: 4 × 369.14 + 4 × 218.45 y 1.20004 × 369.14 + 1.20004 × 218.45 = 705.1315.
    assert muestra_monto(elemento(de_muros, "[data-subtotal-a-salario-base]"), "2350.36")
    assert muestra_monto(elemento(sin, "[data-subtotal-a-salario-base]"), "705.13")
    assert muestra_monto(elemento(html, "[data-total-a-salario-base]"), "3055.49")


def _fila(html, clave) -> str:
    (fila,) = [f for f in elementos(html, "[data-insumo]") if f">{clave}<" in f]
    return fila


def _celda(fila, columna) -> str:
    return texto(elemento(fila, f"[data-{columna}]"))


COLUMNAS = ("cantidad", "salario-base", "fsr", "importe-a-salario-base", "importe-a-salario-real")


def test_la_mano_de_obra_trae_jornales_salario_base_y_sus_dos_importes(client, obra):
    presupuesto = publicar_sintetico(obra).presupuesto

    total = elemento(_explosion(_quien(client, "compras", obra), presupuesto), "[data-total]")

    def celdas(clave):
        fila = _fila(total, clave)
        return [_celda(fila, c) for c in COLUMNAS]

    assert celdas("MO-ALB") == ["4", "369.14", "1.3545", "1,476.56", "2,000.00"]
    assert celdas("MO-PEON") == ["4", "218.45", "1.37332", "873.80", "1,200.00"]
    # Lo que no es mano de obra no tiene salario y entra igual a los dos totales.
    assert celdas("MAT-CEM") == ["4", "", "", "800.00", "800.00"]
    # Al entrar, ambos: los dos totales.
    assert muestra_monto(elemento(total, "[data-total-a-salario-base]"), "3686.36")
    assert muestra_monto(elemento(total, "[data-total-a-salario-real]"), "4536.00")


def test_con_salario_base_o_real_el_total_usa_esa_cifra(client, obra):
    presupuesto = publicar_sintetico(obra).presupuesto
    _quien(client, "compras", obra)

    base = elemento(_explosion(client, presupuesto, "?salario=base"), "[data-total]")
    real = elemento(_explosion(client, presupuesto, "?salario=real"), "[data-total]")

    assert muestra_monto(elemento(base, "[data-total-a-salario-base]"), "3686.36")
    assert elementos(base, "[data-total-a-salario-real]") == []
    assert muestra_monto(elemento(real, "[data-total-a-salario-real]"), "4536.00")
    assert elementos(real, "[data-total-a-salario-base]") == []
    # Las filas siguen trayendo las dos cifras de la mano de obra.
    assert _celda(_fila(real, "MO-ALB"), "importe-a-salario-base") == "1,476.56"
    assert _celda(_fila(base, "MO-ALB"), "importe-a-salario-real") == "2,000.00"


def test_la_opcion_de_salario_marcada_es_la_elegida_y_al_entrar_ambos(client, obra):
    presupuesto = publicar_sintetico(obra).presupuesto
    _quien(client, "compras", obra)

    def marcada(consulta):
        opciones = elemento(_explosion(client, presupuesto, consulta), "[data-opciones]")
        return [
            re.search(r'data-salario="([^"]*)"', o)[1]
            for o in elementos(opciones, "[data-salario]")
            if " checked" in o
        ]

    assert marcada("") == ["ambos"]
    assert marcada("?salario=base") == ["base"]
    assert marcada("?salario=real") == ["real"]


def test_en_una_version_sin_salarios_el_salario_base_no_esta_disponible_y_lo_avisa(client, obra):
    con = publicar_sintetico(obra).presupuesto
    sin = publicar_sintetico(obra, de_otro_archivo(mano_de_obra=[])).presupuesto
    _quien(client, "compras", obra)

    html = _explosion(client, sin)
    con_salarios = _explosion(client, con)

    albanil = _fila(elemento(html, "[data-total]"), "MO-ALB")
    assert _celda(albanil, "salario-base") == "no disponible"
    assert _celda(albanil, "importe-a-salario-base") == "no disponible"
    assert _celda(albanil, "importe-a-salario-real") == "2,000.00"
    assert texto(elemento(html, "[data-total-a-salario-base]")) == "no disponible"
    assert muestra_monto(elemento(html, "[data-total-a-salario-real]"), "4536.00")
    assert "publicar otra versión" in texto(elemento(html, "[data-sin-salarios]"))
    # Con salarios, sin aviso.
    assert muestra_monto(elemento(con_salarios, "[data-total-a-salario-base]"), "3686.36")
    assert elementos(con_salarios, "[data-sin-salarios]") == []


def test_si_a_una_categoria_le_falta_el_salario_en_opus_el_aviso_la_nombra_y_pide_capturarlo(
    client, obra
):
    """Spec #566: la versión sin la fila del peón guardó el del albañil; le falta en Opus el del
    peón, y volver a publicar el mismo archivo no lo arregla."""
    sin_peon = publicar_sin_el_peon(obra).presupuesto
    _quien(client, "compras", obra)

    html = _explosion(client, sin_peon)

    aviso = texto(elemento(html, "[data-sin-salarios]"))
    assert "«Peón» (MO-PEON)" in aviso
    assert "en Opus" in aviso
    assert "capturar su salario en Opus" in aviso
    assert "importador de hoy" not in aviso
    assert "Albañil" not in aviso
    total = elemento(html, "[data-total]")
    assert _celda(_fila(total, "MO-PEON"), "salario-base") == "no disponible"
    assert _celda(_fila(total, "MO-PEON"), "importe-a-salario-base") == "no disponible"
    assert _celda(_fila(total, "MO-ALB"), "salario-base") == "369.14"
    assert _celda(_fila(total, "MO-ALB"), "importe-a-salario-base") == "1,476.56"
    assert texto(elemento(html, "[data-total-a-salario-base]")) == "no disponible"


def test_cada_version_dice_su_causa_y_la_completa_no_avisa(client, obra):
    """En la misma obra: la versión anterior al importador habla del importador y no de Opus; la
    de la categoría sin salario, de Opus; la completa no avisa y da su total a salario base."""
    completo = publicar_sintetico(obra).presupuesto
    ninguno = publicar_sin_salarios(obra).presupuesto
    sin_peon = publicar_sin_el_peon(obra).presupuesto
    _quien(client, "compras", obra)

    anterior = texto(elemento(_explosion(client, ninguno), "[data-sin-salarios]"))
    en_opus = texto(elemento(_explosion(client, sin_peon), "[data-sin-salarios]"))
    con_salarios = _explosion(client, completo)

    assert "se publicó antes de que el importador leyera salarios" in anterior
    assert "publicar otra versión del presupuesto, generada con el importador de hoy" in anterior
    assert "en Opus" not in anterior
    assert "Peón" not in anterior
    assert "Albañil" not in anterior
    assert "«Peón» (MO-PEON)" in en_opus
    assert "importador" not in en_opus
    assert elementos(con_salarios, "[data-sin-salarios]") == []
    assert muestra_monto(elemento(con_salarios, "[data-total-a-salario-base]"), "3686.36")


def test_el_aviso_nombra_solo_lo_que_falta_en_las_filas_que_se_leen(client, obra):
    """Con solo los materiales elegidos no hay mano de obra en las filas: sin aviso; con la mano
    de obra, sí."""
    sin_peon = publicar_sin_el_peon(obra).presupuesto
    _quien(client, "compras", obra)

    materiales = _explosion(client, sin_peon, "?tipos=1")
    con_mano_de_obra = _explosion(client, sin_peon, "?tipos=2")

    assert elementos(materiales, "[data-sin-salarios]") == []
    assert _claves(elemento(materiales, "[data-total]")) == ["MAT-ARE", "MAT-CEM"]
    assert "«Peón» (MO-PEON)" in texto(elemento(con_mano_de_obra, "[data-sin-salarios]"))


def test_el_aviso_nombra_las_categorias_del_alcance_y_no_todas_las_de_la_version(client, obra):
    """La versión guardó el salario del albañil y no los del peón ni el fierrero. El acero solo
    usa al fierrero: su explosión no trae ningún salario y aun así la causa es la de la versión
    («le falta en Opus»), y nombra solo al fierrero; el muro, solo al peón."""
    presupuesto = publicar_sin_el_peon_ni_el_fierrero(obra).presupuesto
    _quien(client, "compras", obra)

    del_acero = _explosion(client, presupuesto, opus_id=ACERO)
    del_muro = texto(elemento(_explosion(client, presupuesto), "[data-sin-salarios]"))

    aviso = texto(elemento(del_acero, "[data-sin-salarios]"))
    assert _claves(elemento(del_acero, "[data-total]")) == ["MO-FIE"]
    assert aviso.startswith("A «Fierrero» (MO-FIE) le falta el salario base en Opus,")
    assert "capturar su salario en Opus" in aviso
    assert "importador" not in aviso
    assert "Peón" not in aviso
    assert del_muro.startswith("A «Peón» (MO-PEON) le falta el salario base en Opus,")
    assert "Fierrero" not in del_muro


def test_si_les_falta_a_varias_categorias_el_aviso_las_nombra_a_todas_en_plural(client, obra):
    """«Muros» del Edificio 1 con el acero usa al albañil (con salario), al peón y al fierrero."""
    presupuesto = publicar_sin_el_peon_ni_el_fierrero(obra).presupuesto
    _quien(client, "compras", obra)

    html = _explosion(client, presupuesto, opus_id=MUROS_DEL_1)

    aviso = texto(elemento(html, "[data-sin-salarios]"))
    assert aviso.startswith(
        "A «Fierrero» (MO-FIE) y «Peón» (MO-PEON) les falta el salario base en Opus,"
    )
    assert "Para leerla hay que capturar sus salarios en Opus, generar el archivo" in aviso
    assert "Albañil" not in aviso
    # El control: el albañil sí está en las filas, con su salario.
    assert _celda(_fila(elemento(html, "[data-total]"), "MO-ALB"), "salario-base") == "369.14"


def test_a_quien_no_ve_costos_no_le_sale_el_aviso_de_los_salarios(client, obra):
    """El aviso habla de cifras: sale solo a quien ve costos (ticket #569)."""
    ninguno = publicar_sin_salarios(obra).presupuesto
    sin_peon = publicar_sin_el_peon(obra).presupuesto

    almacenista = _quien(client, "almacenista", obra)
    sin_costos = [_explosion(almacenista, p, "?salario=base") for p in (ninguno, sin_peon)]
    compras = _quien(client, "compras", obra)
    con_costos = [_explosion(compras, p, "?salario=base") for p in (ninguno, sin_peon)]

    for html in sin_costos:
        assert elementos(html, "[data-sin-salarios]") == []
        # El control: la explosión sí salió, con sus jornales.
        assert _celda(_fila(elemento(html, "[data-total]"), "MO-PEON"), "cantidad") == "4"
    # El control: a compras, las mismas dos le avisan.
    assert [len(elementos(html, "[data-sin-salarios]")) for html in con_costos] == [1, 1]


@pytest.mark.parametrize("de", ["renglon", "obra"])
def test_sin_salarios_el_aviso_sale_solo_si_se_pidio_el_salario_base(client, obra, de):
    sin = publicar_sintetico(obra, de_otro_archivo(mano_de_obra=[])).presupuesto
    _quien(client, "compras", obra)
    if de == "renglon":
        url = _url(sin)
    else:
        url = reverse("presupuesto:explosion_de_la_obra", args=[obra.pk])

    def aviso(salario):
        respuesta = client.get(f"{url}?salario={salario}")
        assert respuesta.status_code == 200
        return elementos(respuesta.text, "[data-sin-salarios]")

    real = client.get(f"{url}?salario=real").text

    assert aviso("real") == []
    assert texto(elemento(real, "[data-total-a-salario-real]")).startswith("$")
    # El control: con salario base, o con ambos, sí avisa.
    assert len(aviso("base")) == 1
    assert len(aviso("ambos")) == 1


def test_lo_que_va_en_porcentaje_de_tipo_mano_de_obra_no_es_mano_de_obra_a_salario_base(
    client, obra
):
    """Historias 22 y 23: la herramienta menor (`(%)mo`, $96) traída de tipo 2 no tiene jornales
    ni salario base: entra con su importe a los dos totales, como si fuera de tipo 3, sin aviso."""
    contenido = archivo_sintetico(recursos=recursos_con("HE-MEN", TipoRecurso=2))
    presupuesto = publicar_sintetico(obra, contenido).presupuesto
    _quien(client, "compras", obra)

    ambos = _explosion(client, presupuesto)
    base = _explosion(client, presupuesto, "?salario=base")

    for html in (ambos, base):
        total = elemento(html, "[data-total]")
        assert _celda(_fila(total, "HE-MEN"), "importe-a-salario-base") == "96.00"
        assert texto(elemento(total, "[data-total-a-salario-base]")) == "$3,686.36"
        assert elementos(html, "[data-sin-salarios]") == []
    assert _celda(_fila(elemento(ambos, "[data-total]"), "HE-MEN"), "importe-a-salario-real") == (
        "96.00"
    )
    # El control: la herramienta sí es de tipo 2, y la mano de obra con jornales sigue a su
    # salario base.
    solo_mano_de_obra = elemento(_explosion(client, presupuesto, "?tipos=2"), "[data-total]")
    assert _claves(solo_mano_de_obra) == ["HE-MEN", "MO-ALB", "MO-PEON"]
    assert _celda(_fila(elemento(ambos, "[data-total]"), "MO-ALB"), "importe-a-salario-base") == (
        "1,476.56"
    )


def test_sin_mano_de_obra_marcada_el_total_a_salario_base_existe_y_no_hay_aviso(client, obra):
    sin = publicar_sintetico(obra, archivo_sintetico(mano_de_obra=[])).presupuesto

    html = _explosion(_quien(client, "compras", obra), sin, "?tipos=1")

    assert muestra_monto(elemento(html, "[data-total-a-salario-base]"), "1040.00")
    assert elementos(html, "[data-sin-salarios]") == []


def test_una_opcion_desconocida_vale_lo_que_vale_al_entrar(client, obra):
    presupuesto = publicar_sintetico(obra).presupuesto
    _quien(client, "compras", obra)
    al_entrar = _explosion(client, presupuesto)

    # Un tipo que el muro no trae (equipo), uno que no es número y un salario que no existe.
    html = _explosion(client, presupuesto, "?tipos=4&tipos=uno&salario=quincenal")
    # Ninguna casilla marcada es lo mismo que entrar: todas.
    sin_casillas = _explosion(client, presupuesto, "?salario=base")

    assert _casillas(html) == _casillas(al_entrar)
    assert all(marcada for _, _, marcada in _casillas(html))
    assert _claves(elemento(html, "[data-total]")) == _claves(elemento(al_entrar, "[data-total]"))
    assert muestra_monto(elemento(html, "[data-total-a-salario-base]"), "3686.36")
    assert muestra_monto(elemento(html, "[data-total-a-salario-real]"), "4536.00")
    assert all(marcada for _, _, marcada in _casillas(sin_casillas))
    # Lo conocido de la misma consulta sí vale: el control de que la consulta se lee.
    con_un_tipo_conocido = _explosion(client, presupuesto, "?tipos=4&tipos=2")
    assert _claves(elemento(con_un_tipo_conocido, "[data-total]")) == ["MO-ALB", "MO-PEON"]


def test_un_tipo_que_la_app_no_conoce_tiene_su_casilla_con_su_numero(client, obra):
    presupuesto = publicar_sintetico(obra).presupuesto
    Insumo.objects.filter(obra=obra, clave="EQ-REV").update(tipo=9)

    html = _explosion(_quien(client, "compras", obra), presupuesto, "?tipos=9")

    assert ("9", "Tipo 9 de Opus", True) in _casillas(html)
    assert ("1", "Material", False) in _casillas(html)
    assert _claves(elemento(html, "[data-total]")) == ["EQ-REV"]


def test_fuera_de_la_vigente_las_opciones_conservan_la_version(client, obra):
    presupuesto = publicar_sintetico(obra).presupuesto
    publicar_sintetico(obra, modificado_en_opus())
    _quien(client, "compras", obra)

    anterior = _explosion(client, presupuesto, "?version=1&tipos=1")
    en_la_vigente = _explosion(client, presupuesto, "?tipos=1")

    opciones = elemento(anterior, "[data-opciones]")
    assert '<input type="hidden" name="version" value="1">' in opciones
    assert _claves(elemento(anterior, "[data-total]")) == ["MAT-ARE", "MAT-CEM"]
    assert 'name="version"' not in elemento(en_la_vigente, "[data-opciones]")
    assert _claves(elemento(en_la_vigente, "[data-total]")) == ["MAT-ARE", "MAT-CEM"]


@pytest.mark.parametrize("consulta", ["", "?salario=base", "?salario=real&tipos=2"])
def test_quien_no_ve_costos_tiene_las_mismas_opciones_sin_importes_ni_salarios(
    client, obra, consulta
):
    presupuesto = publicar_sintetico(obra).presupuesto

    html = _explosion(_quien(client, "almacenista", obra), presupuesto, consulta)

    total = elemento(html, "[data-total]")
    # Las opciones y las cantidades sí.
    assert [valor for valor, _, _ in _casillas(html)] == ["1", "2", "3", "5"]
    assert len(elementos(elemento(html, "[data-opciones]"), "[data-salario]")) == 3
    assert _celda(_fila(total, "MO-ALB"), "cantidad") == "4"
    # Ni importes, ni salarios, ni FSR, ni totales.
    for columna in ("salario-base", "fsr", "importe-a-salario-base", "importe-a-salario-real"):
        assert elementos(html, f"[data-{columna}]") == []
    for marca in ("[data-total-a-salario-base]", "[data-total-a-salario-real]"):
        assert elementos(html, marca) == []
    for monto in ("369.14", "1476.56", "2000.00", "3686.36", "4536.00", "3200.00", "2350.36"):
        assert not muestra_monto(html, monto)
    assert "1.3545" not in html


@pytest.mark.parametrize(
    "consulta, a_salario_base, a_salario_real",
    [
        ("", "3590.36", "4440.00"),
        ("?salario=base", "3590.36", None),
        ("?salario=real", None, "4440.00"),
        ("?tipos=1&tipos=3", "1040.00", "1040.00"),
    ],
)
def test_a_quien_no_ve_la_bolsa_lo_que_va_en_porcentaje_le_sigue_sin_importe_y_fuera_del_total(
    client, obra, consulta, a_salario_base, a_salario_real
):
    presupuesto = publicar_sintetico(obra).presupuesto
    _quien(client, "compras", obra)
    con_bolsa = _explosion(client, presupuesto, consulta)

    html = _explosion(_quien(client, "residente", obra), presupuesto, consulta)

    total = elemento(html, "[data-total]")
    herramienta = _fila(total, "HE-MEN")
    assert _celda(herramienta, "importe-a-salario-base") == "bolsa de la obra"
    assert _celda(herramienta, "importe-a-salario-real") == "bolsa de la obra"
    assert "sin lo que va en porcentaje" in texto(total)
    for marca, monto in (
        ("[data-total-a-salario-base]", a_salario_base),
        ("[data-total-a-salario-real]", a_salario_real),
    ):
        if monto is None:
            assert elementos(total, marca) == []
        else:
            assert muestra_monto(elemento(total, marca), monto)
    # Los 96 de la herramienta: quien ve la bolsa sí los ve.
    assert not muestra_monto(html, "96.00")
    assert muestra_monto(_fila(elemento(con_bolsa, "[data-total]"), "HE-MEN"), "96.00")
