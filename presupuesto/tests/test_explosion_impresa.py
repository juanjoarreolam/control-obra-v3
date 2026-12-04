"""La vista de impresión de la explosión de insumos y el documento para los maistros (spec #515,
historias 25 a 28): «Imprimir» abre la misma explosión, con las opciones de la URL, en una página
sin menú ni controles que el navegador imprime o guarda como PDF.

El prototipo de `con_partidas_de_opus` (lotes en el nivel 2). En el Edificio 1, solo mano de obra
(0.1 jornales de albañil y 0.1 de peón por m2 de muro; la décima parte por m2 de firme):

| Concepto | Cantidad | Jornales de cada uno | A salario base | Por m2 |
|---|---|---|---|---|
| Cimentación › Firme de concreto | 110 m2 | 1.1 | 406.054 + 240.295 = 646.349 | $5.88 |
| Muros › Muro de block | 50 m2 | 5 | 1,845.70 + 1,092.25 = 2,937.95 | $58.76 |
| Muro de block (directo en el lote) | 5 m2 | 0.5 | 184.57 + 109.225 = 293.795 | $58.76 |

El albañil es de $369.14 (FSR 1.3545) y el peón de $218.45 (FSR 1.37332): a salario real, el muro
de block es de $80 por m2 ($4,000.00 los 50 m2)."""

import datetime
import re
from decimal import Decimal as D
from html import unescape

import pytest
import time_machine
from django.urls import reverse

from cuentas.tests.montos import muestra_monto
from obras.tests.utiles import asignar, crear_obra, crear_usuario
from presupuesto import partidas
from presupuesto.tests.utiles import (
    CONTRALIGAS,
    EN_EL_ORDEN_COMUN,
    MUROS_DEL_1,
    archivo_sintetico,
    concepto_de_la_cimentacion,
    de_los_cuatro_presupuestos,
    de_otro_archivo,
    edificio,
    obra_de_dos_presupuestos,
    prototipo_de_cimentacion_y_losas,
    prototipo_de_partidas_de_opus,
    publicar_sin_el_peon,
    publicar_sin_el_peon_ni_el_fierrero,
    publicar_sin_salarios,
    publicar_sintetico,
    recursos_con,
    renglon_de_opus,
)
from tests.elementos import elemento, elementos, texto

pytestmark = pytest.mark.django_db

MURO = 22  # Muro × 40 del Edificio 1 del sintético (`publicar_sintetico`)


@pytest.fixture
def obra():
    return crear_obra()


def _quien(client, rol, obra):
    usuario = crear_usuario(f"{rol}-impresion")
    asignar(usuario, rol, obra)
    client.force_login(usuario)
    return client


def _url(ruta, presupuesto, opus_id) -> str:
    return reverse(
        f"presupuesto:{ruta}", args=[presupuesto.pk, renglon_de_opus(presupuesto, opus_id).pk]
    )


def _html(client, url) -> str:
    respuesta = client.get(url)
    assert respuesta.status_code == 200
    return respuesta.text


def _liga_de_imprimir(html) -> str:
    return unescape(re.search(r'href="([^"]*)"', elemento(html, "[data-imprimir]"))[1])


def _filas(html) -> list[str]:
    return [texto(fila) for fila in elementos(html, "[data-insumo]")]


def _total(html) -> list[str]:
    total = elemento(html, "[data-total]")
    return [
        texto(elemento(total, marca))
        for marca in ("[data-total-a-salario-base]", "[data-total-a-salario-real]")
    ]


def _de_la_division(html) -> list[str]:
    """El texto de cada sección de la división por partida de Opus o por concepto."""
    return [texto(s) for s in elementos(elemento(html, "[data-division]"), "[data-seccion]")]


def test_imprimir_abre_la_explosion_del_renglon_con_sus_opciones_filas_y_totales(client, obra):
    presupuesto = prototipo_de_partidas_de_opus(obra)
    _quien(client, "compras", obra)
    consulta = "?tipos=2&tipos=1&salario=ambos&division=concepto"
    pantalla = _html(client, _url("explosion", presupuesto, edificio(1)) + consulta)

    liga = _liga_de_imprimir(pantalla)
    impresa = _html(client, liga)

    assert liga == _url("explosion_impresa", presupuesto, edificio(1)) + consulta
    # Las mismas filas y totales que la pantalla, con la mano de obra y el material marcados.
    del_total = _filas(elemento(impresa, "[data-total]"))
    assert del_total == _filas(elemento(pantalla, "[data-total]"))
    assert {fila.split()[0] for fila in del_total} == {"MAT-CEM", "MAT-ARE", "MO-ALB", "MO-PEON"}
    assert _total(impresa) == _total(pantalla)
    assert all(_total(impresa))
    assert _de_la_division(impresa) == _de_la_division(pantalla)
    assert len(_de_la_division(impresa)) == 3


# 23:30 del 13/11/2026 en la obra (America/Mexico_City): en UTC ya es el 14.
_DE_NOCHE = datetime.datetime(2026, 11, 14, 5, 30, tzinfo=datetime.UTC)


def test_el_encabezado_dice_el_alcance_la_fecha_y_las_opciones_y_no_hay_menu_ni_controles(
    client, obra
):
    presupuesto = prototipo_de_partidas_de_opus(obra)
    _quien(client, "compras", obra)
    url = _url("explosion_impresa", presupuesto, edificio(1))

    with time_machine.travel(_DE_NOCHE, tick=False):
        impresa = _html(client, url + "?tipos=1&tipos=2&salario=real&division=partida-de-opus")

    encabezado = elemento(impresa, "[data-encabezado]")

    def dato(marca):
        return texto(elemento(encabezado, marca))

    assert dato("[data-dato=obra]") == f"Obra {obra.nombre}"
    assert dato("[data-dato=presupuesto]") == "Presupuesto Arboleda sintético"
    assert dato("[data-dato=renglon]") == f"Renglón {renglon_de_opus(presupuesto, edificio(1))}"
    assert "Entrega de Edificio 1" in dato("[data-dato=renglon]")
    assert dato("[data-dato=version]") == "Versión vigente (1)"
    assert dato("[data-fecha]") == "13/11/2026"
    assert [texto(t) for t in elementos(encabezado, "[data-tipo]")] == ["Material", "Mano de obra"]
    assert dato("[data-opcion=salario]") == "Mano de obra a Salario real"
    assert dato("[data-opcion=division]") == "División Por partida de Opus"
    # Sin el menú ni los controles de la pantalla; control: la explosión sí está.
    for control in ('id="menu"', "<nav", "<form", "<input", "<button", "<details", "data-imprimir"):
        assert control not in impresa
    assert len(elementos(elemento(impresa, "[data-total]"), "[data-insumo]")) == 4
    assert elementos(elemento(impresa, "[data-division]"), "[data-seccion]") != []


def _secciones(html, division) -> dict[str, str]:
    """Cada sección de la división, por su etiqueta."""
    return {
        unescape(re.match(r'<tbody[^>]* data-seccion="([^"]*)"', s)[1]): s
        for s in elementos(elemento(html, f"[data-division={division}]"), "[data-seccion]")
    }


def _fila(html, clave) -> str:
    (fila,) = [f for f in elementos(html, "[data-insumo]") if f">{clave}<" in f]
    return fila


def _celdas(fila, *columnas) -> list[str]:
    return [texto(elemento(fila, f"[data-{columna}]")) for columna in columnas]


MAISTROS = "?tipos=2&salario=base&division=concepto"


def test_el_documento_por_concepto_da_jornales_importe_a_salario_base_y_precio_sin_fsr(
    client, obra
):
    presupuesto = prototipo_de_partidas_de_opus(obra)
    _quien(client, "compras", obra)
    url = _url("explosion_impresa", presupuesto, edificio(1))

    impresa = _html(client, url + MAISTROS)
    ambos = _html(client, url + "?tipos=2&salario=ambos&division=concepto")

    secciones = _secciones(impresa, "concepto")
    assert list(secciones) == [
        "Muro de block",
        "Cimentación › Firme de concreto",
        "Muros › Muro de block",
    ]
    muros = secciones["Muros › Muro de block"]
    assert texto(elemento(muros, "[data-cantidad-de-la-seccion]")) == "50"
    # Cada categoría con sus jornales, su salario base y su importe a salario base.
    columnas = ("cantidad", "salario-base", "importe-a-salario-base")
    assert _celdas(_fila(muros, "MO-ALB"), *columnas) == ["5", "369.14", "1,845.70"]
    assert _celdas(_fila(muros, "MO-PEON"), *columnas) == ["5", "218.45", "1,092.25"]
    assert muestra_monto(elemento(muros, "[data-subtotal-a-salario-base]"), "2937.95")
    assert texto(elemento(muros, "[data-precio-por-unidad-a-salario-base]")) == "$58.76"
    cimentacion = secciones["Cimentación › Firme de concreto"]
    assert _celdas(_fila(cimentacion, "MO-PEON"), *columnas) == ["1.1000", "218.45", "240.30"]
    assert texto(elemento(cimentacion, "[data-precio-por-unidad-a-salario-base]")) == "$5.88"
    # Ni la columna a salario real ni el FSR, en ninguna parte de la hoja.
    for marca in ("data-fsr", 'data-columna="fsr"', "a-salario-real"):
        assert marca not in impresa
    for cifra in ("1.3545", "1.37332", "4,000.00", "80.00"):
        assert cifra not in impresa
    assert "salario real" not in texto(impresa).lower()
    assert "fsr" not in texto(impresa).lower()
    # Control: con «ambos» la misma hoja sí los pinta.
    muros_con_ambos = _secciones(ambos, "concepto")["Muros › Muro de block"]
    assert _celdas(_fila(muros_con_ambos, "MO-ALB"), "fsr", "importe-a-salario-real") == [
        "1.3545",
        "2,500.00",
    ]
    assert muestra_monto(elemento(muros_con_ambos, "[data-subtotal-a-salario-real]"), "4000.00")
    assert "salario real" in texto(ambos).lower()


@pytest.mark.parametrize("rol", ["compras", "control-de-obra"])
def test_la_hoja_de_los_maistros_da_el_precio_sin_la_herramienta_de_mano_de_obra(client, obra, rol):
    """El muro del Edificio 1 con la herramienta menor (HE-MEN, `(%)mo`, $96.00) traída de tipo 2:
    el precio a salario base es el de la mano de obra con jornales, 2,350.36 / 40, vea quien
    imprima la bolsa o no."""
    contenido = archivo_sintetico(recursos=recursos_con("HE-MEN", TipoRecurso=2))
    presupuesto = publicar_sintetico(obra, contenido).presupuesto
    _quien(client, rol, obra)

    impresa = _html(client, _url("explosion_impresa", presupuesto, MURO) + MAISTROS)

    (muro,) = _secciones(impresa, "concepto").values()
    assert texto(elemento(muro, "[data-precio-por-unidad-a-salario-base]")) == "$58.76"
    # El control: la herramienta sí está en la hoja, en la misma sección.
    assert ">HE-MEN<" in muro


# La tabla `ManoDeObra` de la cimentación: la cuadrilla de colado a $700 de salario base.
_SALARIOS_DE_LA_CIMENTACION = [
    {"RecursoId": 231, "SalarioBase": D("380"), "FactorDeSalarioReal": D("1.3158")},
    {"RecursoId": 232, "SalarioBase": D("760"), "FactorDeSalarioReal": D("1.3158")},
    {"RecursoId": 233, "SalarioBase": D("700"), "FactorDeSalarioReal": D("1.4286")},
]


def test_el_documento_por_partida_de_control_da_la_de_varios_conceptos_en_una_seccion(client, obra):
    """Las cuatro contraligas del Edificio 1, juntas en una partida, con la cuadrilla de colado
    (`mano_de_obra_en_los_colados`): 157.133 m de CT-0 25x40 y 11.818 de CT-3 a 0.5 jornales,
    9.952 de CT-0 25x35 y 5.664 de CT-2 a 0.1: 86.0371 jornales, $60,225.97 a salario base."""
    presupuesto = prototipo_de_cimentacion_y_losas(
        obra, mano_de_obra_en_los_colados=True, mano_de_obra=_SALARIOS_DE_LA_CIMENTACION
    )
    control = crear_usuario("control")
    asignar(control, "control-de-obra", obra)
    contraligas = [concepto_de_la_cimentacion(1, cual) for cual in CONTRALIGAS]
    partidas.juntar(
        control,
        presupuesto,
        [renglon_de_opus(presupuesto, c) for c in contraligas],
        "Contraligas",
    )
    _quien(client, "compras", obra)
    url = _url("explosion_impresa", presupuesto, edificio(1))

    impresa = _html(client, url + "?tipos=2&salario=base&division=partida-de-control")

    por_partida = elemento(impresa, "[data-por-partida]")
    (partida,) = elementos(por_partida, "[data-partida]")
    assert "Contraligas" in texto(elemento(partida, "[data-banda]"))
    assert _celdas(_fila(partida, "MO-COLADO"), "cantidad", "salario-base") == [
        "86.0371",
        "700.00",
    ]
    assert muestra_monto(elemento(partida, "[data-subtotal-a-salario-base]"), "60225.97")
    # Ninguna contraliga sale aparte; lo demás de la cimentación va sin partida de control.
    for c in contraligas:
        assert str(renglon_de_opus(presupuesto, c).descripcion) not in texto(por_partida)
    sin_partida = elemento(por_partida, "[data-sin-partida-de-control]")
    claves = {texto(elemento(f, "[data-clave]")) for f in elementos(sin_partida, "[data-insumo]")}
    assert claves == {"MO-EXCAVADOR", "MO-COLADO", "MO-CIMBRERO"}
    assert "data-fsr" not in impresa
    assert "1.4286" not in impresa


def test_por_partida_de_control_cada_lote_del_prototipo_sale_abierto_bajo_su_titulo(client, obra):
    presupuesto = prototipo_de_cimentacion_y_losas(obra)
    control = crear_usuario("control")
    asignar(control, "control-de-obra", obra)
    # En la rama modelo: la partida se replica en el Edificio 2.
    contraligas = [concepto_de_la_cimentacion(1, cual) for cual in CONTRALIGAS]
    partidas.juntar(
        control, presupuesto, [renglon_de_opus(presupuesto, c) for c in contraligas], "Contraligas"
    )
    _quien(client, "compras", obra)
    consulta = "?division=partida-de-control"
    vertical = 3  # «Vivienda vertical», con los dos edificios

    impresa = _html(client, _url("explosion_impresa", presupuesto, vertical) + consulta)
    pantalla = _html(client, _url("explosion", presupuesto, vertical) + consulta)

    lotes = elementos(elemento(impresa, "[data-por-partida]"), "[data-lote]")
    assert [texto(re.search(r"<h3>.*?</h3>", lote)[0]) for lote in lotes] == [
        "Entrega de Edificio 1 1 partida",
        "Entrega de Edificio 2 1 partida",
    ]
    assert [len(elementos(lote, "[data-partida]")) for lote in lotes] == [1, 1]
    assert "<details" not in impresa
    # Control: la pantalla los pliega.
    assert "<details" in elemento(pantalla, "[data-por-partida]")


@pytest.mark.parametrize("salario", ["base", "ambos"])
def test_quien_no_ve_costos_la_imprime_con_las_cantidades_sin_importes_ni_salarios(
    client, obra, salario
):
    presupuesto = prototipo_de_partidas_de_opus(obra)
    _quien(client, "almacenista", obra)
    url = _url("explosion_impresa", presupuesto, edificio(1))

    impresa = _html(client, url + f"?tipos=2&salario={salario}&division=concepto")

    muros = _secciones(impresa, "concepto")["Muros › Muro de block"]
    assert texto(elemento(muros, "[data-cantidad-de-la-seccion]")) == "50"
    assert _celdas(_fila(muros, "MO-ALB"), "cantidad") == ["5"]
    assert _celdas(_fila(elemento(impresa, "[data-total]"), "MO-PEON"), "cantidad") == ["6.6000"]
    for marca in (
        "data-salario-base",
        "data-importe-a-salario-base",
        "data-importe-a-salario-real",
        "data-subtotal-de-grupo",
        "data-precio-por-unidad",
        "data-total-a-salario-base",
    ):
        assert marca not in impresa
    for cifra in ("369.14", "218.45", "1,845.70", "2,937.95", "58.76", "1.3545"):
        assert cifra not in impresa


def _de_cada_presupuesto(html) -> dict[str, tuple[list[str], str]]:
    """Por presupuesto de la obra dividida: el texto de sus secciones y el de su subtotal."""
    return {
        re.search(r'data-presupuesto="(\d+)"', suyo)[1]: (
            [texto(s) for s in elementos(suyo, "[data-seccion]")],
            texto(elemento(suyo, "[data-subtotal-del-presupuesto]")),
        )
        for suyo in elementos(html, "[data-presupuesto]")
    }


def test_imprimir_abre_la_explosion_de_la_obra_con_los_presupuestos_marcados(client, obra):
    vivienda, urbanizacion = obra_de_dos_presupuestos(obra)
    _quien(client, "compras", obra)
    consulta = f"?presupuestos={vivienda.pk}&tipos=1&tipos=2&salario=ambos&division=concepto"
    pantalla = _html(client, reverse("presupuesto:explosion_de_la_obra", args=[obra.pk]) + consulta)

    liga = _liga_de_imprimir(pantalla)
    with time_machine.travel(_DE_NOCHE, tick=False):
        impresa = _html(client, liga)

    assert liga == reverse("presupuesto:explosion_de_la_obra_impresa", args=[obra.pk]) + consulta
    assert _filas(elemento(impresa, "[data-total]")) == _filas(elemento(pantalla, "[data-total]"))
    assert _total(impresa) == _total(pantalla)
    del_presupuesto = _de_cada_presupuesto(impresa)
    assert list(del_presupuesto) == [str(vivienda.pk)]
    assert del_presupuesto == _de_cada_presupuesto(pantalla)
    # Los seis conceptos de la vivienda, de la tabla de `test_explosion_dividida.py`.
    assert len(del_presupuesto[str(vivienda.pk)][0]) == 6
    # El encabezado lleva la obra y los presupuestos marcados en lugar de presupuesto y renglón.
    encabezado = elemento(impresa, "[data-encabezado]")
    assert texto(elemento(encabezado, "[data-dato=obra]")) == f"Obra {obra.nombre}"
    marcados = elementos(encabezado, "[data-presupuesto-marcado]")
    assert [texto(p) for p in marcados] == [f"{vivienda.nombre} (versión vigente 1)"]
    assert urbanizacion.nombre not in encabezado
    assert texto(elemento(encabezado, "[data-fecha]")) == "13/11/2026"
    assert texto(elemento(encabezado, "[data-opcion=division]")) == "División Por concepto"
    assert elementos(encabezado, "[data-dato=renglon]") == []
    for control in ('id="menu"', "<form", "<input", "<details", "data-imprimir"):
        assert control not in impresa
    # Control: la pantalla sí ofrece la urbanización.
    assert urbanizacion.nombre in elemento(pantalla, "[data-presupuestos]")


def test_la_de_la_obra_a_salario_base_no_pinta_la_columna_a_salario_real_ni_el_fsr(client, obra):
    obra_de_dos_presupuestos(obra)
    _quien(client, "compras", obra)
    url = reverse("presupuesto:explosion_de_la_obra_impresa", args=[obra.pk])

    base = _html(client, url + "?tipos=2&salario=base&division=partida-de-opus")
    ambos = _html(client, url + "?tipos=2&salario=ambos&division=partida-de-opus")

    for marca in ("data-fsr", "a-salario-real"):
        assert marca not in base
        assert marca in ambos
    assert "salario real" not in texto(base).lower()
    assert "fsr" not in texto(base).lower()
    # Control: los dos presupuestos, con su subtotal a salario base.
    assert len(elementos(base, "[data-subtotal-del-presupuesto-a-salario-base]")) == 2
    assert elementos(elemento(base, "[data-total]"), "[data-insumo]") != []


def _impresa_de_la_obra(obra) -> str:
    return reverse("presupuesto:explosion_de_la_obra_impresa", args=[obra.pk])


@pytest.mark.parametrize("de", ["renglon", "obra"])
def test_quien_no_ve_presupuestos_no_abre_la_hoja_y_quien_si_la_abre(client, obra, de):
    vivienda, _ = obra_de_dos_presupuestos(obra)
    if de == "renglon":
        url = _url("explosion_impresa", vivienda, edificio(1))
    else:
        url = _impresa_de_la_obra(obra)

    sin_presupuestos = _quien(client, "recursos-humanos", obra).get(url)
    con_presupuestos = _quien(client, "compras", obra).get(url)

    assert sin_presupuestos.status_code == 403
    assert con_presupuestos.status_code == 200
    assert "MO-ALB" in " ".join(_filas(elemento(con_presupuestos.text, "[data-total]")))


def test_quien_no_ve_costos_imprime_la_de_la_obra_con_las_cantidades_sin_importes(client, obra):
    """Las cifras de la obra de `test_explosion_de_la_obra.py`: 38.53012 jornales de albañil, a
    $500 ($19,265.06) y a $369.14 ($14,223.01)."""
    vivienda, _ = obra_de_dos_presupuestos(obra)
    url = _impresa_de_la_obra(obra) + "?division=partida-de-opus"

    con_costos = _html(_quien(client, "compras", obra), url)
    sin_costos = _html(_quien(client, "almacenista", obra), url)

    total = elemento(sin_costos, "[data-total]")
    assert _celdas(_fila(total, "MO-ALB"), "cantidad") == ["38.5301"]
    assert elementos(sin_costos, f"[data-presupuesto={vivienda.pk}]") != []
    for marca in (
        "data-salario-base",
        "data-importe-a-salario-base",
        "data-importe-a-salario-real",
        "data-total-a-salario-real",
        "data-subtotal-de-grupo",
        "data-subtotal-del-presupuesto",
    ):
        assert marca not in sin_costos
        assert marca in con_costos
    for monto in ("19265.06", "14223.01", "369.14"):
        assert not muestra_monto(sin_costos, monto)
        assert muestra_monto(con_costos, monto)


def _herramienta_y_total(html) -> tuple[list[str], list[str], str]:
    """Los importes de la herramienta (va en porcentaje), los del total y el texto del total."""
    total = elemento(html, "[data-total]")
    importes = ("importe-a-salario-base", "importe-a-salario-real")
    return _celdas(_fila(total, "HE-MEN"), *importes), _total(html), texto(total)


def test_a_quien_no_ve_la_bolsa_la_hoja_del_renglon_le_deja_lo_de_porcentaje_fuera(client, obra):
    """El Muro × 40 del Edificio 1 (`test_explosion_con_opciones.py`): la herramienta, en
    porcentaje, es de $96; el total, de $3,686.36 a salario base y $4,536.00 a salario real."""
    presupuesto = publicar_sintetico(obra).presupuesto
    url = _url("explosion_impresa", presupuesto, MURO)

    con_bolsa = _html(_quien(client, "compras", obra), url)
    sin_bolsa = _html(_quien(client, "residente", obra), url)

    herramienta, total, rotulo = _herramienta_y_total(sin_bolsa)
    assert herramienta == ["bolsa de la obra", "bolsa de la obra"]
    assert total == ["$3,590.36", "$4,440.00"]
    assert "sin lo que va en porcentaje" in rotulo
    assert not muestra_monto(elemento(sin_bolsa, "[data-total]"), "96.00")
    # El control: quien ve la bolsa la imprime con su importe y dentro del total.
    herramienta, total, rotulo = _herramienta_y_total(con_bolsa)
    assert herramienta == ["96.00", "96.00"]
    assert total == ["$3,686.36", "$4,536.00"]
    assert "sin lo que va en porcentaje" not in rotulo


def test_a_quien_no_ve_la_bolsa_la_hoja_de_la_obra_le_deja_lo_de_porcentaje_fuera(client, obra):
    """La herramienta de la obra: $2.40 por m2 de muro y $0.24 por m2 de firme, de 312 y 733.012
    m2 ($924.72); la mano de obra, 38.53012 jornales de cada categoría por $800 ($30,824.10)."""
    obra_de_dos_presupuestos(obra)
    url = _impresa_de_la_obra(obra) + "?tipos=3&tipos=2&salario=real&division=concepto"

    con_bolsa = _html(_quien(client, "compras", obra), url)
    sin_bolsa = _html(_quien(client, "residente", obra), url)

    total = elemento(sin_bolsa, "[data-total]")
    assert _celdas(_fila(total, "HE-MEN"), "importe-a-salario-real") == ["bolsa de la obra"]
    assert texto(elemento(total, "[data-total-a-salario-real]")) == "$30,824.10"
    assert "sin lo que va en porcentaje" in texto(total)
    assert not muestra_monto(sin_bolsa, "924.72")
    # El control: quien ve la bolsa, con su importe y dentro del total.
    total = elemento(con_bolsa, "[data-total]")
    assert _celdas(_fila(total, "HE-MEN"), "importe-a-salario-real") == ["924.72"]
    assert texto(elemento(total, "[data-total-a-salario-real]")) == "$31,748.82"


def test_sin_salarios_la_hoja_avisa_que_hay_que_publicar_otra_version(client, obra):
    """Historia 22: el renglón de una versión sin salarios y la obra con la urbanización sin
    ellos dicen que la cifra a salario base no está disponible y que hay que publicar otra."""
    con = publicar_sintetico(obra).presupuesto
    sin = publicar_sintetico(obra, de_otro_archivo(mano_de_obra=[])).presupuesto
    _quien(client, "compras", obra)

    del_renglon = _html(client, _url("explosion_impresa", sin, MURO))
    de_la_obra = _html(client, _impresa_de_la_obra(obra))
    con_salarios = _html(client, _url("explosion_impresa", con, MURO))

    for hoja in (del_renglon, de_la_obra):
        aviso = texto(elemento(hoja, "[data-sin-salarios]"))
        assert "no está disponible" in aviso
        assert "publicar otra versión" in aviso
    assert texto(elemento(del_renglon, "[data-total-a-salario-base]")) == "no disponible"
    assert f"«{sin.nombre}»" in texto(elemento(de_la_obra, "[data-sin-salarios]"))
    assert f"«{con.nombre}»" not in texto(elemento(de_la_obra, "[data-sin-salarios]"))
    # El control: la versión con salarios no avisa.
    assert elementos(con_salarios, "[data-sin-salarios]") == []
    assert texto(elemento(con_salarios, "[data-total-a-salario-base]")) == "$3,686.36"


def test_la_hoja_va_siempre_en_el_tema_claro_aunque_el_sistema_este_en_oscuro(client, obra):
    """Los tokens de noche (texto claro) sobre papel blanco no se leen: la hoja fija el tema."""
    presupuesto = publicar_sintetico(obra).presupuesto
    _quien(client, "compras", obra)

    impresa = _html(client, _url("explosion_impresa", presupuesto, MURO))
    pantalla = _html(client, _url("explosion", presupuesto, MURO))

    assert re.search(r'<html[^>]* data-theme="light"', impresa)
    # El control: la pantalla sigue al tema del sistema.
    assert re.search(r"<html[^>]*>", pantalla)
    assert "data-theme" not in re.search(r"<html[^>]*>", pantalla)[0]


def test_la_hoja_dice_la_causa_de_cada_version_como_la_pantalla(client, obra):
    """Spec #566: la versión sin la fila del peón lo nombra y habla de Opus; la publicada sin
    ningún salario, del importador."""
    completo = publicar_sintetico(obra).presupuesto
    ninguno = publicar_sin_salarios(obra).presupuesto
    sin_peon = publicar_sin_el_peon(obra).presupuesto
    _quien(client, "compras", obra)

    def aviso(presupuesto):
        hoja = _html(client, _url("explosion_impresa", presupuesto, MURO))
        return texto(elemento(hoja, "[data-sin-salarios]"))

    en_opus = aviso(sin_peon)
    anterior = aviso(ninguno)

    assert "«Peón» (MO-PEON)" in en_opus
    assert "en Opus" in en_opus
    assert "Albañil" not in en_opus
    assert "importador" not in en_opus
    assert "antes de que el importador leyera salarios" in anterior
    assert "importador de hoy" in anterior
    assert "Opus" not in anterior
    assert "Peón" not in anterior
    # El control: la versión completa no avisa.
    con_salarios = _html(client, _url("explosion_impresa", completo, MURO))
    assert elementos(con_salarios, "[data-sin-salarios]") == []
    assert texto(elemento(con_salarios, "[data-total-a-salario-base]")) == "$3,686.36"


def test_la_hoja_nombra_en_plural_a_las_categorias_sin_salario(client, obra):
    """«Muros» del Edificio 1 con el acero: el albañil trae salario; el peón y el fierrero, no."""
    presupuesto = publicar_sin_el_peon_ni_el_fierrero(obra).presupuesto
    _quien(client, "compras", obra)

    hoja = _html(client, _url("explosion_impresa", presupuesto, MUROS_DEL_1))

    aviso = texto(elemento(hoja, "[data-sin-salarios]"))
    assert aviso.startswith(
        "A «Fierrero» (MO-FIE) y «Peón» (MO-PEON) les falta el salario base en Opus,"
    )
    assert "hay que capturar sus salarios en Opus" in aviso
    assert "Albañil" not in aviso
    # El control: el albañil sí está en las filas.
    assert "MO-ALB" in " ".join(_filas(elemento(hoja, "[data-total]")))


@pytest.mark.parametrize("de", ["renglon", "obra"])
def test_a_quien_no_ve_costos_la_hoja_no_le_avisa_de_los_salarios(client, obra, de):
    ninguno = publicar_sin_salarios(obra).presupuesto
    hojas = {"renglon": _url("explosion_impresa", ninguno, MURO), "obra": _impresa_de_la_obra(obra)}
    url = hojas[de]

    sin_costos = _html(_quien(client, "almacenista", obra), url + "?salario=base")
    con_costos = _html(_quien(client, "compras", obra), url + "?salario=base")

    assert elementos(sin_costos, "[data-sin-salarios]") == []
    # El control: la hoja sí salió, con sus jornales, y a compras sí le avisa.
    assert "MO-PEON" in " ".join(_filas(elemento(sin_costos, "[data-total]")))
    assert len(elementos(con_costos, "[data-sin-salarios]")) == 1


# El orden común de los presupuestos de una obra (spec #572, `EN_EL_ORDEN_COMUN`), con los de
# `de_los_cuatro_presupuestos`.


def test_la_hoja_de_la_obra_nombra_y_divide_los_presupuestos_en_el_orden_comun(client, obra):
    publicados = de_los_cuatro_presupuestos(obra)
    _quien(client, "compras", obra)
    # Marcados en un orden que no es el común ni el de alta: seguir el de la URL daría otro.
    marcados_en_la_url = ("Accesos", "Prototipo 10", "Prototipo 2")
    sin_banquetas = "&".join(f"presupuestos={publicados[n].pk}" for n in marcados_en_la_url)

    todos = _html(client, _impresa_de_la_obra(obra) + "?division=concepto")
    tres = _html(client, f"{_impresa_de_la_obra(obra)}?division=concepto&{sin_banquetas}")

    marcados = elementos(elemento(todos, "[data-encabezado]"), "[data-presupuesto-marcado]")
    assert [texto(p) for p in marcados] == [f"{n} (versión vigente 1)" for n in EN_EL_ORDEN_COMUN]
    assert list(_de_cada_presupuesto(todos)) == [str(publicados[n].pk) for n in EN_EL_ORDEN_COMUN]
    assert list(_de_cada_presupuesto(tres)) == [
        str(publicados[n].pk) for n in EN_EL_ORDEN_COMUN[:3]
    ]
    # Control: «Banquetas» desmarcado no sale en la hoja.
    assert "Banquetas" not in tres
