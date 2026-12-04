"""La cotización respeta la unidad con que se requisitó, aunque su nombre se haya renombrado en el
catálogo, y la que ya no aplica (ADR 0019, consecuencia del 3 nov 2026).

En Arboleda se requisita cemento MAT-CEM en PZA y arena MAT-ARE en CUBETA. Para la que ya no
aplica, el cemento está en TON y se captura una cotización de 12 PZA a $85.50 y 20 CUBETA a $0.95.
El administrador publica una versión y toma la unidad del archivo, KG, así que PZA deja de
aplicar. Después se da de alta «1 COSTAL = 50 KG» y el administrador corrige el factor de PZA a
0.007 y la renombra PIEZA: lo capturado conserva 0.00672 y «PZA». Lo que hace el navegador al
dejarla (vacía lo escrito, sin regresar) lo prueba `test_unidad_que_ya_no_aplica_en_navegador.py`,
en la compra previa: aquí, que la cotización lleva la misma marca."""

import datetime
import re
from dataclasses import dataclass
from decimal import Decimal as D

import pytest
from django.urls import reverse

from almacen import unidades
from almacen.models import UnidadDeCompra
from compras import cotizaciones, proveedores, requisiciones
from compras.cotizaciones import Precio
from compras.models import Cotizacion
from compras.tests.utiles import Arboleda, arboleda, cemento_en_ton_con_pza, pza_deja_de_aplicar
from obras.tests.utiles import crear_administrador
from presupuesto.models import Insumo
from tests.elementos import elegida, elemento, opciones

pytestmark = pytest.mark.django_db


def _selector(pantalla: str, insumo) -> str:
    return elemento(
        elemento(pantalla, f"[data-renglon=i{insumo.pk}]"), f"[data-selector-de-unidad={insumo.pk}]"
    )


def _al_capturar(client, g: Arboleda) -> str:
    client.force_login(g.compras)
    return client.get(reverse("compras:nueva_cotizacion", args=[g.obra.pk])).text


# El nombre renombrado.


@pytest.fixture
def g() -> Arboleda:
    return arboleda()


@pytest.fixture
def pza(g) -> UnidadDeCompra:
    return unidades.definir(g.compras, g.insumo("MAT-CEM"), "PZA", D("0.00672"))


@pytest.fixture
def cubeta(g) -> UnidadDeCompra:
    return unidades.definir(g.compras, g.insumo("MAT-ARE"), "CUBETA", D("0.003"))


def _requisitar(g: Arboleda, *renglones) -> None:
    """Envía una requisición con `renglones`: [(clave, cantidad, unidad)], a los Muros de cada
    edificio, en ese orden."""
    requisicion = requisiciones.crear(g.residente, g.obra)
    for edificio, (clave, cantidad, unidad) in enumerate(renglones, start=1):
        requisiciones.agregar(
            requisicion, [g.muros(edificio)], g.insumo(clave), D(cantidad), unidad=unidad
        )
    requisiciones.enviar(g.residente, requisicion)


def test_capturar_propone_la_unidad_con_que_se_requisito_aunque_se_haya_renombrado(
    client, g, pza, cubeta
):
    _requisitar(g, ("MAT-CEM", "12", pza), ("MAT-ARE", "20", cubeta))

    unidades.renombrar(pza.del_catalogo, "PIEZA")

    pantalla = _al_capturar(client, g)
    assert elegida(_selector(pantalla, g.insumo("MAT-CEM"))) == str(pza.pk)
    # Control: la que no se renombró también arranca en la suya.
    assert elegida(_selector(pantalla, g.insumo("MAT-ARE"))) == str(cubeta.pk)


def test_el_nombre_que_otra_unidad_tomo_despues_no_la_confunde(client, g, pza):
    _requisitar(g, ("MAT-CEM", "12", pza))

    unidades.renombrar(pza.del_catalogo, "PIEZA")
    otra = unidades.definir(g.compras, g.insumo("MAT-CEM"), "PZA", D("0.01"))

    selector = _selector(_al_capturar(client, g), g.insumo("MAT-CEM"))
    assert elegida(selector) == str(pza.pk)
    # Control: la otra sí se ofrece; solo no es la que se requisitó.
    assert (str(otra.pk), str(otra)) in opciones(selector)


def test_de_varias_unidades_propone_la_mas_usada_en_lo_por_pedir(client, g, pza):
    kilo = unidades.definir(g.compras, g.insumo("MAT-CEM"), "KILO", D("0.02"))
    # La primera en kilo; las otras dos en PZA.
    _requisitar(g, ("MAT-CEM", "1", kilo), ("MAT-CEM", "12", pza), ("MAT-CEM", "20", pza))

    unidades.renombrar(pza.del_catalogo, "PIEZA")

    pantalla = _al_capturar(client, g)
    assert elegida(_selector(pantalla, g.insumo("MAT-CEM"))) == str(pza.pk)
    # Lo por pedir en PZA, con el nombre guardado: 32 PZA y 1 kilo (0.02 / 0.00672 PZA).
    assert "34.9762 PZA" in elemento(pantalla, f"[data-renglon=i{g.insumo('MAT-CEM').pk}]")


def test_lo_requisitado_en_la_de_opus_propone_la_de_opus_aunque_tenga_unidades(client, g, pza):
    _requisitar(g, ("MAT-CEM", "1", None))

    selector = _selector(_al_capturar(client, g), g.insumo("MAT-CEM"))

    assert elegida(selector) == ""
    assert (str(pza.pk), str(pza)) in opciones(selector)


# La que ya no aplica.


@dataclass
class Escenario:
    g: Arboleda
    cemento: Insumo
    arena: Insumo
    pza: UnidadDeCompra
    costal: UnidadDeCompra
    cubeta: UnidadDeCompra
    cotizacion: Cotizacion


@pytest.fixture
def e() -> Escenario:
    g = arboleda()
    pza = cemento_en_ton_con_pza(g)
    arena = g.insumo("MAT-ARE")
    cubeta = unidades.definir(g.compras, arena, "CUBETA", D("0.003"))
    _requisitar(g, ("MAT-CEM", "12", pza), ("MAT-ARE", "20", cubeta))
    cotizacion = cotizaciones.capturar(
        g.compras,
        g.obra,
        proveedores.dar_de_alta(g.compras, "Cemex"),
        [Precio(g.insumo("MAT-CEM"), D("85.5"), pza), Precio(arena, D("0.95"), cubeta)],
        fecha=datetime.date(2026, 8, 1),
    )

    costal = pza_deja_de_aplicar(g, pza)
    unidades.renombrar(pza.del_catalogo, "PIEZA")
    return Escenario(g, g.insumo("MAT-CEM"), arena, pza, costal, cubeta, cotizacion)


def test_capturar_propone_la_de_opus_y_no_ofrece_la_que_ya_no_aplica(client, e):
    pantalla = _al_capturar(client, e.g)

    selector = _selector(pantalla, e.cemento)
    assert elegida(selector) == ""
    assert opciones(selector) == [("", "KG (de Opus)"), (str(e.costal.pk), "1 COSTAL = 50 KG")]
    assert "data-ya-no-aplica" not in selector and "ya no aplica" not in selector
    # Control: la arena sigue arrancando en la unidad requisitada, que aún le aplica.
    assert elegida(_selector(pantalla, e.arena)) == str(e.cubeta.pk)


def _captura(e: Escenario, **cambios) -> dict:
    return {
        "proveedor": e.cotizacion.proveedor_id,
        "fecha": "2026-08-01",
        f"precio-i{e.cemento.pk}": "85.5",
        f"unidad-i{e.cemento.pk}": str(e.pza.pk),
        f"precio-i{e.arena.pk}": "0.95",
        f"unidad-i{e.arena.pk}": str(e.cubeta.pk),
        **cambios,
    }


def test_una_cotizacion_nueva_no_acepta_la_que_ya_no_aplica_y_si_una_que_aplica(client, e):
    nueva = reverse("compras:nueva_cotizacion", args=[e.g.obra.pk])
    client.force_login(e.g.compras)

    respuesta = client.post(nueva, _captura(e))
    assert respuesta.status_code == 200
    assert Cotizacion.objects.filter(obra=e.g.obra).count() == 1
    with pytest.raises(cotizaciones.CotizacionRechazada, match="no es una unidad"):
        cotizaciones.capturar(
            e.g.compras,
            e.g.obra,
            e.cotizacion.proveedor,
            [Precio(e.cemento, D("85.5"), e.pza)],
        )
    assert Cotizacion.objects.filter(obra=e.g.obra).count() == 1

    # Control: en una que aplica, se captura.
    respuesta = client.post(nueva, _captura(e, **{f"unidad-i{e.cemento.pk}": str(e.costal.pk)}))
    assert respuesta.status_code == 302
    assert Cotizacion.objects.filter(obra=e.g.obra).count() == 2


def _url_de(cotizacion: Cotizacion) -> str:
    return reverse("compras:cotizacion", args=[cotizacion.pk])


def _correccion(client, e: Escenario, cotizacion: Cotizacion | None = None) -> str:
    client.force_login(e.g.compras)
    return elemento(client.get(_url_de(cotizacion or e.cotizacion)).text, "[data-correccion]")


def test_corregir_abre_en_la_que_ya_no_aplica_rotulada_con_su_precio(client, e):
    correccion = _correccion(client, e)

    selector = _selector(correccion, e.cemento)
    assert opciones(selector) == [
        ("", "KG (de Opus)"),
        (str(e.costal.pk), "1 COSTAL = 50 KG"),
        (str(e.pza.pk), "PZA (ya no aplica)"),
    ]
    assert elegida(selector) == str(e.pza.pk)
    assert 'value="85.5"' in elemento(correccion, f"[data-renglon=i{e.cemento.pk}]")
    # Control: la arena sigue en su unidad, que aplica, sin rótulo.
    de_la_arena = _selector(correccion, e.arena)
    assert elegida(de_la_arena) == str(e.cubeta.pk)
    assert "ya no aplica" not in de_la_arena
    assert "data-ya-no-aplica" not in de_la_arena


def test_su_selector_lleva_lo_que_lee_capturas_js_para_vaciar_el_precio_al_dejarla(client, e):
    correccion = _correccion(client, e)

    selector = _selector(correccion, e.cemento)
    # La marca en el `<select>`, con la opción que no se convierte.
    (select,) = re.findall(r"<select[^>]*>", selector)
    assert f'data-ya-no-aplica="{e.pza.pk}"' in select
    # `convertirAlCambiar` solo toca el precio si el componente trae los decimales del suyo, y lo
    # busca en la misma captura.
    assert 'data-decimales-del-precio="4"' in selector
    renglon = elemento(correccion, f"[data-renglon=i{e.cemento.pk}]")
    assert "data-captura" in renglon and f'name="precio-i{e.cemento.pk}"' in renglon


def _renglones(cotizacion: Cotizacion) -> dict:
    return {
        r.item.clave: (r.unidad_de_compra, r.unidad, r.factor, r.precio)
        for r in cotizacion.renglones.select_related("insumo", "unidad_de_compra")
    }


def test_guardar_sin_tocarla_conserva_la_unidad_y_el_precio_con_el_factor_guardado(client, e):
    client.force_login(e.g.compras)

    respuesta = client.post(_url_de(e.cotizacion), _captura(e, otras_condiciones="LAB obra"))

    assert respuesta.status_code == 302
    assert _renglones(e.cotizacion) == {
        "MAT-CEM": (e.pza, "PZA", D("0.00672"), D("85.5")),
        "MAT-ARE": (e.cubeta, "CUBETA", D("0.003"), D("0.95")),
    }
    # Control: lo que sí se tocó, cambió.
    e.cotizacion.refresh_from_db()
    assert e.cotizacion.otras_condiciones == "LAB obra"


def test_otro_precio_en_la_que_ya_no_aplica_la_conserva_con_el_nombre_y_el_factor_guardados(
    client, e
):
    client.force_login(e.g.compras)

    respuesta = client.post(_url_de(e.cotizacion), _captura(e, **{f"precio-i{e.cemento.pk}": "90"}))

    assert respuesta.status_code == 302
    assert _renglones(e.cotizacion)["MAT-CEM"] == (e.pza, "PZA", D("0.00672"), D("90"))


def test_corregir_un_precio_no_reescribe_los_demas_con_el_factor_de_hoy(client, e):
    unidades.cambiar_factor(crear_administrador("admin-2"), e.cubeta, D("0.004"), obra=e.g.obra)
    unidades.renombrar(e.cubeta.del_catalogo, "BOTE")
    client.force_login(e.g.compras)

    respuesta = client.post(_url_de(e.cotizacion), _captura(e, **{f"precio-i{e.cemento.pk}": "90"}))

    assert respuesta.status_code == 302
    # La arena aún aplica y nadie la tocó: sigue con lo que se capturó.
    assert _renglones(e.cotizacion)["MAT-ARE"] == (e.cubeta, "CUBETA", D("0.003"), D("0.95"))
    # Control: el precio tocado sí cambió.
    assert _renglones(e.cotizacion)["MAT-CEM"][3] == D("90")


def test_elegir_otra_que_aplica_guarda_el_precio_en_ella_y_deja_de_ofrecer_la_anterior(client, e):
    client.force_login(e.g.compras)

    respuesta = client.post(
        _url_de(e.cotizacion),
        _captura(
            e,
            **{f"precio-i{e.cemento.pk}": "900", f"unidad-i{e.cemento.pk}": str(e.costal.pk)},
        ),
    )

    assert respuesta.status_code == 302
    assert _renglones(e.cotizacion)["MAT-CEM"] == (e.costal, "COSTAL", D("50"), D("900"))
    selector = _selector(_correccion(client, e), e.cemento)
    assert elegida(selector) == str(e.costal.pk)
    assert opciones(selector) == [("", "KG (de Opus)"), (str(e.costal.pk), "1 COSTAL = 50 KG")]
    assert "data-ya-no-aplica" not in selector


def test_elegir_la_de_opus_nueva_guarda_el_precio_en_ella_sin_convertir(client, e):
    client.force_login(e.g.compras)

    client.post(
        _url_de(e.cotizacion),
        _captura(e, **{f"precio-i{e.cemento.pk}": "17", f"unidad-i{e.cemento.pk}": ""}),
    )

    assert _renglones(e.cotizacion)["MAT-CEM"] == (None, "KG", D("1"), D("17"))


def test_una_que_aun_aplica_conserva_el_factor_guardado_si_se_corrige_su_precio(client, e):
    unidades.cambiar_factor(crear_administrador("admin-2"), e.cubeta, D("0.004"), obra=e.g.obra)
    unidades.renombrar(e.cubeta.del_catalogo, "BOTE")
    client.force_login(e.g.compras)

    client.post(_url_de(e.cotizacion), _captura(e, **{f"precio-i{e.arena.pk}": "1.25"}))

    assert _renglones(e.cotizacion)["MAT-ARE"] == (e.cubeta, "CUBETA", D("0.003"), D("1.25"))


def test_solo_conserva_la_que_el_renglon_ya_tenia_y_si_acepta_una_que_aplica(client, e):
    en_costal = cotizaciones.capturar(
        e.g.compras,
        e.g.obra,
        proveedores.dar_de_alta(e.g.compras, "Holcim"),
        [Precio(e.cemento, D("900"), e.costal)],
        fecha=datetime.date(2026, 8, 2),
    )
    client.force_login(e.g.compras)

    # En pantalla no es una opción: el formulario se pinta de nuevo y no cambia nada.
    datos = {
        "proveedor": en_costal.proveedor_id,
        "fecha": "2026-08-02",
        f"precio-i{e.cemento.pk}": "85.5",
        f"unidad-i{e.cemento.pk}": str(e.pza.pk),
    }
    respuesta = client.post(_url_de(en_costal), datos)
    assert respuesta.status_code == 200
    assert _renglones(en_costal) == {"MAT-CEM": (e.costal, "COSTAL", D("50"), D("900"))}
    # Tampoco si se pide directo.
    with pytest.raises(cotizaciones.CotizacionRechazada, match="no es una unidad"):
        cotizaciones.corregir(
            e.g.compras,
            en_costal,
            [Precio(e.cemento, D("85.5"), e.pza)],
            fecha=datetime.date(2026, 8, 2),
        )
    assert _renglones(en_costal) == {"MAT-CEM": (e.costal, "COSTAL", D("50"), D("900"))}

    # Control: esa misma cotización sí acepta otra que aplica.
    bolsa = unidades.definir(e.g.compras, e.cemento, "BOLSA", D("25"))
    respuesta = client.post(
        _url_de(en_costal),
        {**datos, f"unidad-i{e.cemento.pk}": str(bolsa.pk), f"precio-i{e.cemento.pk}": "450"},
    )
    assert respuesta.status_code == 302
    assert _renglones(en_costal) == {"MAT-CEM": (bolsa, "BOLSA", D("25"), D("450"))}


def test_corregir_otra_cotizacion_que_no_tenia_el_cemento_no_ofrece_la_que_ya_no_aplica(client, e):
    solo_arena = cotizaciones.capturar(
        e.g.compras,
        e.g.obra,
        proveedores.dar_de_alta(e.g.compras, "Holcim"),
        [Precio(e.arena, D("0.95"), e.cubeta)],
        fecha=datetime.date(2026, 8, 2),
    )

    selector = _selector(_correccion(client, e, solo_arena), e.cemento)

    # Por cotizar: como en una nueva, en la de Opus. Y sin la marca.
    assert elegida(selector) == ""
    assert opciones(selector) == [("", "KG (de Opus)"), (str(e.costal.pk), "1 COSTAL = 50 KG")]
    assert "data-ya-no-aplica" not in selector
    # Control: la cotización que sí la tiene la ofrece, en el mismo insumo.
    assert (str(e.pza.pk), "PZA (ya no aplica)") in opciones(
        _selector(_correccion(client, e), e.cemento)
    )


def test_lo_cotizado_en_la_de_opus_anterior_no_se_toma_por_una_unidad_de_compra(client, e):
    """Sin unidad de compra no hay pk que conservar: se guarda en la de Opus de hoy."""
    e.cotizacion.renglones.filter(insumo=e.cemento).update(
        unidad_de_compra=None, unidad="TON", factor=D("1"), precio=D("3000")
    )
    client.force_login(e.g.compras)

    client.post(
        _url_de(e.cotizacion),
        _captura(e, **{f"precio-i{e.cemento.pk}": "3", f"unidad-i{e.cemento.pk}": ""}),
    )

    assert _renglones(e.cotizacion)["MAT-CEM"] == (None, "KG", D("1"), D("3"))
    assert unidades.de(e.cemento) == [e.costal]
