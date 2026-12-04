"""La misma unidad de compra es nombre y factor (#864, spec #847): dos renglones de la requisición
con el mismo nombre de unidad y distinto factor no van en la misma unidad de compra. La
requisición por insumo los suma en la de Opus y «Editar cantidades» los trata como dos unidades;
elegir la unidad en su selector los deja a los dos en la de hoy. En el navegador:
`test_la_misma_unidad_de_compra_es_nombre_y_factor_en_navegador.py`.

El caso base, armado como pasa de verdad: el kilo del cemento gris vale 0.02 bulto; el residente
agrega 100 kilo en Muros del Edificio 1; el administrador corrige el factor a 0.025; el residente
agrega 100 kilo en Cimentación del Edificio 1. «Muros» pide 4 bulto por lote y «Cimentación»
61.20204: nada de lo que escriben estas pruebas rebasa el saldo."""

import datetime
from decimal import Decimal as D

import pytest
from django.urls import reverse

from almacen import unidades
from compras import propuestas, requisiciones
from compras.propuestas import Propuesto
from compras.tests.utiles import (
    arboleda,
    cantidad_en_su_lote,
    cemento_en_el_kilo_viejo_y_el_de_hoy,
    corregir_el_factor,
    editar_el_insumo,
    envio_de_la_edicion,
    kilo_del_cemento,
    selector_del_insumo,
)
from tests.elementos import elegida, elemento, elementos, texto

pytestmark = pytest.mark.django_db


@pytest.fixture
def g():
    return arboleda()


@pytest.fixture
def cemento(g):
    return g.insumo("MAT-CEM")


@pytest.fixture
def kilo(g):
    return kilo_del_cemento(g)


def _agregar(requisicion, partida, cemento, cantidad, kilo):
    (renglon,) = requisiciones.agregar(requisicion, [partida], cemento, D(cantidad), unidad=kilo)
    return renglon


def _borrador_del_caso_base(g, kilo, *, corregir=True):
    """El borrador del caso base (`cemento_en_el_kilo_viejo_y_el_de_hoy`): (borrador, el de Muros,
    el de Cimentación). Sin `corregir`, los dos renglones a 0.02."""
    borrador = requisiciones.crear(g.residente, g.obra)
    return borrador, *cemento_en_el_kilo_viejo_y_el_de_hoy(g, borrador, kilo, corregir=corregir)


def _url(requisicion) -> str:
    return reverse("compras:requisicion", args=[requisicion.pk])


def _pantalla(client, requisicion, **en_la_direccion) -> str:
    respuesta = client.get(_url(requisicion), en_la_direccion)
    assert respuesta.status_code == 200
    return respuesta.text


def _del_insumo(pantalla: str, insumo, marca: str) -> str:
    """El texto de `marca` en el renglón del insumo, en la lista de insumos."""
    suyo = elemento(elemento(pantalla, "[data-insumos]"), f'[data-insumo="{insumo.pk}"]')
    return texto(elemento(suyo, marca))


def _lotes(pantalla: str) -> list[tuple[str, str]]:
    return [
        (texto(elemento(uno, "[data-nombre]")), texto(elemento(uno, "[data-cantidad]")))
        for uno in elementos(elemento(pantalla, "[data-lotes]"), "[data-lote]")
    ]


# La requisición por insumo.


def test_dos_renglones_del_mismo_nombre_y_distinto_factor_suman_en_la_de_opus(
    client, g, cemento, kilo
):
    borrador, muros, cimentacion = _borrador_del_caso_base(g, kilo)
    client.force_login(g.residente)

    pantalla = _pantalla(client, borrador)

    assert _del_insumo(pantalla, cemento, "[data-total]") == "4.5 bulto"
    assert _lotes(pantalla) == [
        ("Todos los lotes 1", "4.5 bulto"),
        ("Entrega de Edificio 1", "4.5 bulto"),
    ]
    # Sus renglones siguen cada uno en su kilo, con su equivalente.
    assert cantidad_en_su_lote(client, borrador, muros) == "100 kilo = 2 bulto"
    assert cantidad_en_su_lote(client, borrador, cimentacion) == "100 kilo = 2.5 bulto"


def test_cada_lote_suma_en_la_de_opus_si_el_insumo_no_va_en_una_sola_unidad(
    client, g, cemento, kilo
):
    borrador, _, _ = _borrador_del_caso_base(g, kilo)
    _agregar(borrador, g.muros(2), cemento, "40", kilo)  # a 0.025: 1 bulto
    client.force_login(g.residente)

    pantalla = _pantalla(client, borrador)

    assert _del_insumo(pantalla, cemento, "[data-total]") == "5.5 bulto"
    assert _lotes(pantalla) == [
        ("Todos los lotes 2", "5.5 bulto"),
        ("Entrega de Edificio 1", "4.5 bulto"),
        ("Entrega de Edificio 2", "1 bulto"),
    ]


@pytest.mark.parametrize("corregir_antes", [False, True], ids=["a 0.02", "a 0.025"])
def test_dos_renglones_del_mismo_nombre_y_el_mismo_factor_suman_en_su_unidad(
    client, g, cemento, kilo, corregir_antes
):
    """Control: los mismos dos renglones, los dos con el mismo factor."""
    if corregir_antes:
        corregir_el_factor(kilo, "0.025")
    borrador, _, _ = _borrador_del_caso_base(g, kilo, corregir=False)
    client.force_login(g.residente)

    pantalla = _pantalla(client, borrador)

    assert _del_insumo(pantalla, cemento, "[data-total]") == "200 kilo"
    assert _lotes(pantalla) == [
        ("Todos los lotes 1", "200 kilo"),
        ("Entrega de Edificio 1", "200 kilo"),
    ]


def _renombrada(g, cemento, kilo):
    """El borrador con la otra mitad de la regla, el nombre: 100 kilo en Muros del Edificio 1; el
    catálogo renombra la unidad a «kilogramo», con el mismo factor; 60 kilogramo en Cimentación
    del Edificio 1. (borrador, el de Muros, el de Cimentación)."""
    borrador = requisiciones.crear(g.residente, g.obra)
    muros = _agregar(borrador, g.muros(1), cemento, "100", kilo)
    unidades.renombrar(kilo.del_catalogo, "kilogramo")
    kilo.refresh_from_db()  # lo que se capture después, con el nombre de hoy
    cimentacion = _agregar(borrador, g.cimentacion(1), cemento, "60", kilo)
    return borrador, muros, cimentacion


def test_dos_renglones_del_mismo_factor_y_distinto_nombre_suman_en_la_de_opus(
    client, g, cemento, kilo
):
    borrador, muros, cimentacion = _renombrada(g, cemento, kilo)
    client.force_login(g.residente)

    pantalla = _pantalla(client, borrador)

    # Con solo el factor los sumaría en la unidad de uno de los dos: 160.
    assert _del_insumo(pantalla, cemento, "[data-total]") == "3.2 bulto"
    assert _lotes(pantalla) == [
        ("Todos los lotes 1", "3.2 bulto"),
        ("Entrega de Edificio 1", "3.2 bulto"),
    ]
    assert cantidad_en_su_lote(client, borrador, muros) == "100 kilo = 2 bulto"
    assert cantidad_en_su_lote(client, borrador, cimentacion) == "60 kilogramo = 1.2 bulto"


def _propuesta_en_kilo(g, cemento, kilo, time_machine, *, corregir):
    """La propuesta con 4 bulto de cemento en Muros del Edificio 1, que el residente pasa a 200 kilo
    a 0.02; después (`corregir`: con el kilo ya a 0.025) agrega 100 kilo en Cimentación."""
    time_machine.move_to(datetime.datetime(2026, 10, 20, 15, tzinfo=datetime.UTC), tick=False)
    propuesta = propuestas.crear(
        g.obra,
        datetime.date(2026, 10, 26),
        [Propuesto(cemento, g.muros(1), D("4"))],
        necesidades={},
    )
    (propuesto,) = propuesta.renglones.filter(insumo=cemento)
    requisiciones.editar_cantidades(
        g.residente, propuesta, cemento, {propuesto.pk: D("200")}, unidad=kilo
    )
    if corregir:
        corregir_el_factor(kilo, "0.025")
    _agregar(propuesta, g.cimentacion(1), cemento, "100", kilo)
    return propuesta


def test_lo_propuesto_suma_en_la_de_opus_con_la_misma_regla(client, g, cemento, kilo, time_machine):
    propuesta = _propuesta_en_kilo(g, cemento, kilo, time_machine, corregir=True)
    client.force_login(g.residente)

    pantalla = _pantalla(client, propuesta)

    # Lo propuesto va en la unidad del total del insumo.
    assert _del_insumo(pantalla, cemento, "[data-total]") == "6.5 bulto"
    assert _del_insumo(pantalla, cemento, "[data-propuesto]") == "Propuesto: 4"


def test_lo_propuesto_con_el_mismo_factor_suma_en_su_unidad(client, g, cemento, kilo, time_machine):
    """Control de la anterior: los dos renglones a 0.02."""
    propuesta = _propuesta_en_kilo(g, cemento, kilo, time_machine, corregir=False)
    client.force_login(g.residente)

    pantalla = _pantalla(client, propuesta)

    assert _del_insumo(pantalla, cemento, "[data-total]") == "300 kilo"
    assert _del_insumo(pantalla, cemento, "[data-propuesto]") == "Propuesto: 200"


# «Editar cantidades».


def _renglones(*renglones) -> list[tuple]:
    """(cantidad, unidad, factor, unidad de compra) de cada renglón, como quedó guardado."""
    for renglon in renglones:
        renglon.refresh_from_db()
    return [(r.cantidad, r.unidad, r.factor, r.unidad_de_compra) for r in renglones]


def test_editar_cantidades_abre_en_la_de_cada_renglon_y_guardar_sin_tocarla_deja_los_dos_factores(
    client, g, cemento, kilo
):
    borrador, muros, cimentacion = _borrador_del_caso_base(g, kilo)
    client.force_login(g.residente)

    url, edicion = editar_el_insumo(client, borrador, cemento)

    assert elegida(selector_del_insumo(edicion, cemento)) == "cada"
    client.post(url, envio_de_la_edicion(edicion))
    assert _renglones(muros, cimentacion) == [
        (D("100"), "kilo", D("0.02"), kilo),
        (D("100"), "kilo", D("0.025"), kilo),
    ]
    assert cantidad_en_su_lote(client, borrador, muros) == "100 kilo = 2 bulto"
    assert cantidad_en_su_lote(client, borrador, cimentacion) == "100 kilo = 2.5 bulto"
    assert _del_insumo(_pantalla(client, borrador), cemento, "[data-total]") == "4.5 bulto"


def test_editar_cantidades_con_el_mismo_factor_abre_en_su_unidad(client, g, cemento, kilo):
    """Control de la anterior: sin corregir el factor."""
    borrador, _, _ = _borrador_del_caso_base(g, kilo, corregir=False)
    client.force_login(g.residente)

    _, edicion = editar_el_insumo(client, borrador, cemento)

    assert elegida(selector_del_insumo(edicion, cemento)) == str(kilo.pk)


def test_elegir_kilo_deja_los_dos_renglones_en_el_kilo_de_hoy(client, g, cemento, kilo):
    borrador, muros, cimentacion = _borrador_del_caso_base(g, kilo)
    client.force_login(g.residente)
    url, edicion = editar_el_insumo(client, borrador, cemento)
    envio = envio_de_la_edicion(edicion, unidad=str(kilo.pk))
    # Con las cantidades que la pantalla pinta.
    assert (envio[f"cantidad-{muros.pk}"], envio[f"cantidad-{cimentacion.pk}"]) == ("100", "100")

    client.post(url, envio)

    assert _renglones(muros, cimentacion) == [
        (D("100"), "kilo", D("0.025"), kilo),
        (D("100"), "kilo", D("0.025"), kilo),
    ]
    assert cantidad_en_su_lote(client, borrador, muros) == "100 kilo = 2.5 bulto"
    assert cantidad_en_su_lote(client, borrador, cimentacion) == "100 kilo = 2.5 bulto"
    assert _del_insumo(_pantalla(client, borrador), cemento, "[data-total]") == "200 kilo"


def test_elegir_kilo_con_otras_cantidades_deja_cada_una_en_su_renglon(client, g, cemento, kilo):
    """Con 100 y 100 los dos renglones quedan iguales: cruzar sus cantidades no se vería."""
    borrador, muros, cimentacion = _borrador_del_caso_base(g, kilo)
    client.force_login(g.residente)
    url, edicion = editar_el_insumo(client, borrador, cemento)

    client.post(
        url,
        envio_de_la_edicion(
            edicion,
            unidad=str(kilo.pk),
            **{f"cantidad-{muros.pk}": "120", f"cantidad-{cimentacion.pk}": "70"},
        ),
    )

    assert _renglones(muros, cimentacion) == [
        (D("120"), "kilo", D("0.025"), kilo),
        (D("70"), "kilo", D("0.025"), kilo),
    ]
    assert cantidad_en_su_lote(client, borrador, muros) == "120 kilo = 3 bulto"
    assert cantidad_en_su_lote(client, borrador, cimentacion) == "70 kilo = 1.75 bulto"
    assert _del_insumo(_pantalla(client, borrador), cemento, "[data-total]") == "190 kilo"


def test_elegir_la_unidad_renombrada_deja_los_dos_renglones_con_el_nombre_de_hoy(
    client, g, cemento, kilo
):
    borrador, muros, cimentacion = _renombrada(g, cemento, kilo)
    client.force_login(g.residente)
    url, edicion = editar_el_insumo(client, borrador, cemento)
    assert elegida(selector_del_insumo(edicion, cemento)) == "cada"

    client.post(url, envio_de_la_edicion(edicion, unidad=str(kilo.pk)))

    # El de Muros iba en ella con el mismo factor y otro nombre: también pasa a la de hoy.
    assert _renglones(muros, cimentacion) == [
        (D("100"), "kilogramo", D("0.02"), kilo),
        (D("60"), "kilogramo", D("0.02"), kilo),
    ]
    assert _del_insumo(_pantalla(client, borrador), cemento, "[data-total]") == "160 kilogramo"


def _en_otras_mayusculas(g, cemento, kilo):
    """El borrador con un nombre que el catálogo lee igual: 100 kilo en Muros del Edificio 1; el
    catálogo renombra la unidad a «Kilo», con el mismo factor; 60 Kilo en Cimentación del
    Edificio 1. (borrador, el de Muros, el de Cimentación)."""
    borrador = requisiciones.crear(g.residente, g.obra)
    muros = _agregar(borrador, g.muros(1), cemento, "100", kilo)
    unidades.renombrar(kilo.del_catalogo, "Kilo")
    kilo.refresh_from_db()
    cimentacion = _agregar(borrador, g.cimentacion(1), cemento, "60", kilo)
    assert (muros.unidad, cimentacion.unidad) == ("kilo", "Kilo")
    return borrador, muros, cimentacion


def test_dos_renglones_de_nombres_que_el_catalogo_lee_igual_suman_en_su_unidad(
    client, g, cemento, kilo
):
    """«kilo» y «Kilo» son el mismo nombre del catálogo (sin mayúsculas, acentos, espacios ni
    puntos), como los cuenta el comparativo: con el mismo factor, la misma unidad de compra."""
    borrador, _, _ = _en_otras_mayusculas(g, cemento, kilo)
    client.force_login(g.residente)

    pantalla = _pantalla(client, borrador)

    # Comparando el nombre tal cual serían dos unidades: 3.2 bulto. Lleva el nombre del primer
    # renglón en el orden del árbol, el de Cimentación.
    assert _del_insumo(pantalla, cemento, "[data-total]") == "160 Kilo"
    assert _lotes(pantalla) == [
        ("Todos los lotes 1", "160 Kilo"),
        ("Entrega de Edificio 1", "160 Kilo"),
    ]


def test_editar_cantidades_con_nombres_que_el_catalogo_lee_igual_abre_en_su_unidad(
    client, g, cemento, kilo
):
    borrador, _, _ = _en_otras_mayusculas(g, cemento, kilo)
    client.force_login(g.residente)

    _, edicion = editar_el_insumo(client, borrador, cemento)

    assert elegida(selector_del_insumo(edicion, cemento)) == str(kilo.pk)


def test_elegir_la_unidad_deja_como_esta_el_renglon_cuyo_nombre_el_catalogo_lee_igual(
    client, g, cemento, kilo
):
    """Con otro renglón en bulto la edición abre en «La de cada renglón», y elegir «Kilo» es
    elegirla: el de Muros ya va en ella, con el mismo nombre del catálogo y el mismo factor."""
    borrador, muros, cimentacion = _en_otras_mayusculas(g, cemento, kilo)
    (en_bulto,) = requisiciones.agregar(borrador, [g.muros(2)], cemento, D("1"))
    client.force_login(g.residente)
    url, edicion = editar_el_insumo(client, borrador, cemento)
    assert elegida(selector_del_insumo(edicion, cemento)) == "cada"
    # Su campo no viaja con JavaScript si nadie lo cambia: no va en otra que la de hoy.
    assert "data-no-es-la-de-hoy" not in elemento(edicion, f"#renglon-{muros.pk}")

    client.post(
        url, envio_de_la_edicion(edicion, unidad=str(kilo.pk), **{f"cantidad-{en_bulto.pk}": "50"})
    )

    assert _renglones(muros, cimentacion, en_bulto) == [
        (D("100"), "kilo", D("0.02"), kilo),
        (D("60"), "Kilo", D("0.02"), kilo),
        (D("50"), "Kilo", D("0.02"), kilo),
    ]
    assert _del_insumo(_pantalla(client, borrador), cemento, "[data-total]") == "210 Kilo"


def _rotulo(pantalla: str, renglon) -> str:
    """El rótulo del campo de `renglon` en la edición: en qué unidad va lo que trae."""
    return texto(elemento(elemento(pantalla, f"#renglon-{renglon.pk}"), "[data-unidad-del-campo]"))


def test_elegida_la_unidad_renombrada_el_campo_del_renglon_viejo_la_nombra_con_el_nombre_de_hoy(
    client, g, cemento, kilo
):
    """Un envío que no se guardó (rebasa y falta el motivo) repinta la edición con «kilogramo»
    elegida: guardar pasaría a ella el renglón de Muros, guardado en «kilo», y su campo lo dice."""
    borrador, muros, cimentacion = _renombrada(g, cemento, kilo)
    client.force_login(g.residente)
    url, edicion = editar_el_insumo(client, borrador, cemento)
    assert _rotulo(edicion, muros) == "kilo"  # con «La de cada renglón», la suya

    repintada = client.post(
        url,
        envio_de_la_edicion(edicion, unidad=str(kilo.pk), **{f"cantidad-{muros.pk}": "400"}),
    ).text

    assert "Rebasa el saldo por requisitar" in texto(elemento(repintada, "[data-motivo]"))
    assert (_rotulo(repintada, muros), _rotulo(repintada, cimentacion)) == (
        "kilogramo",
        "kilogramo",
    )


def test_abierta_en_la_unidad_renombrada_el_campo_dice_el_nombre_guardado_si_no_se_elige(
    client, g, cemento, kilo
):
    """Control de la anterior: los dos renglones en «kilo» abren en la unidad, que no se elige: un
    envío que no se guardó sin tocar el selector no los pasa a «kilogramo», y su campo no la
    nombra."""
    borrador = requisiciones.crear(g.residente, g.obra)
    muros = _agregar(borrador, g.muros(1), cemento, "100", kilo)
    _agregar(borrador, g.cimentacion(1), cemento, "60", kilo)
    unidades.renombrar(kilo.del_catalogo, "kilogramo")
    client.force_login(g.residente)
    url, edicion = editar_el_insumo(client, borrador, cemento)
    assert elegida(selector_del_insumo(edicion, cemento)) == str(kilo.pk)
    assert _rotulo(edicion, muros) == "kilo"

    repintada = client.post(
        url, envio_de_la_edicion(edicion, **{f"cantidad-{muros.pk}": "400"})
    ).text

    assert "Rebasa el saldo por requisitar" in texto(elemento(repintada, "[data-motivo]"))
    assert _rotulo(repintada, muros) == "kilo"


def test_dos_unidades_de_compra_con_el_mismo_nombre_y_factor_abren_en_la_de_cada_renglon(
    client, g, cemento, kilo
):
    """El selector elige por unidad de compra: dos renglones del mismo nombre y factor, pero cada
    uno en la suya (la primera se renombró y otra tomó su nombre), no caben en una opción."""
    borrador = requisiciones.crear(g.residente, g.obra)
    _agregar(borrador, g.muros(1), cemento, "100", kilo)
    unidades.renombrar(kilo.del_catalogo, "kilogramo")
    otro_kilo = unidades.definir(g.compras, cemento, "kilo", D("0.02"))
    _agregar(borrador, g.cimentacion(1), cemento, "60", otro_kilo)
    client.force_login(g.residente)

    _, edicion = editar_el_insumo(client, borrador, cemento)

    assert elegida(selector_del_insumo(edicion, cemento)) == "cada"
    # Control: son la misma unidad entera, y el insumo las suma en ella.
    assert _del_insumo(_pantalla(client, borrador), cemento, "[data-total]") == "160 kilo"


def test_elegir_kilo_sin_la_cantidad_del_renglon_viejo_la_convierte_sin_cambiar_su_cargo(
    g, client, cemento, kilo
):
    borrador, muros, cimentacion = _borrador_del_caso_base(g, kilo)

    requisiciones.editar_cantidades(
        g.residente, borrador, cemento, {cimentacion.pk: D("100")}, unidad=kilo
    )

    assert _renglones(muros, cimentacion) == [
        (D("80"), "kilo", D("0.025"), kilo),
        (D("100"), "kilo", D("0.025"), kilo),
    ]
    client.force_login(g.residente)
    assert cantidad_en_su_lote(client, borrador, muros) == "80 kilo = 2 bulto"
