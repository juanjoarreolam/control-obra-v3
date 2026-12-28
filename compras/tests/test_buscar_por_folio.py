"""La búsqueda por folio de «Ligadas» y «No son de pedido» (ticket #200, spec #187): junto al filtro
por proveedor, el campo «Folio» y su botón «Buscar». Halla, en todas las páginas, las que traen lo
escrito en su serie y folio juntos y, de la que no trae ninguno de los dos, en su UUID. Viaja con
la persona dentro de la pestaña, se suelta al salir de ella y no cambia ningún número. Las otras
tres pestañas no la llevan. Todo, en la pantalla de Facturas.

Los datos comunes: en Constructora Encinal, «Ligadas» tiene 121 facturas: A1520 a A1639, de
Materiales del Bajío, una por día, del 1 Ago al 28 Nov 2026 (A1532 y A1533 quedan en la página
2), y B532, de Aceros del Norte, del 5 Nov 2026. En «No son de pedido», C-77 y C-78, de Materiales
del Bajío. Inmobiliaria Roble tiene ligadas D532 y D700, también de él. Los pedidos a Materiales
del Bajío son de Torre Arce, y el de Aceros del Norte, de Bosque Sur. Tomás liga en las dos obras;
Beto, solo en Bosque Sur; Inés es administradora.

Las facturas se guardan directo en la base, sin XML y en grupo, cada una con un concepto.
"""

import datetime
import itertools
import re
from decimal import Decimal as D
from html import unescape

import pytest
from django.urls import reverse
from django.utils import timezone

from cfdi import estatus
from compras import empresas, proveedores
from compras.models import Comprobante, ConceptoDelComprobante, TipoDeComprobante
from compras.tests.ligar_en_facturas import BAJIO, ENCINAL, NORTE, ROBLE, Encinal, Linea
from compras.tests.test_bandeja_de_facturas import _liga_del_menu
from compras.tests.test_facturas_en_paginas import (
    LIGA,
    LIGADAS,
    NO_SON,
    SITUACION,
    _abierta,
    _el,
    _empresa,
    _filtro,
    _lista,
    _ocultos,
    _pestana,
    _pie,
    _pulsar,
    _seguir,
    _ver,
)
from obras.tests.utiles import con_rol, crear_administrador, crear_obra, crear_usuario
from tests.elementos import elemento, elementos, mensajes, texto

pytestmark = pytest.mark.django_db

PESTANAS = ("pedidos_por_facturar", "por_ligar", LIGADAS, NO_SON, "egresos_y_pagos")
_UUIDS = itertools.count(1)


@pytest.fixture
def e(archivos_en_memoria) -> Encinal:
    admin = crear_administrador("ines")
    e = Encinal(
        admin,
        empresas.dar_de_alta(admin, "Constructora Encinal", clave="PE", rfc=ENCINAL),
        empresas.dar_de_alta(admin, "Inmobiliaria Roble", clave="IR", rfc=ROBLE),
        crear_obra("Torre Arce"),
        crear_obra("Bosque Sur"),
        proveedores.dar_de_alta(admin, "Materiales del Bajío", rfc=BAJIO),
        proveedores.dar_de_alta(admin, "Aceros del Norte", rfc=NORTE),
    )
    for proveedor in (e.bajio, e.norte):
        proveedores.validar(admin, proveedor)
    # Alcanza para las 120 ligadas y le falta por facturar.
    lineas = (Linea("Cemento gris", "100", "bulto", "1000.00"),)
    e.pedido("PE-1", e.torre_arce, lineas)
    e.pedido("PE-2", e.bosque_sur, lineas, proveedor=e.norte)
    e.pedido("IR-1", e.torre_arce, lineas, empresa=e.roble)
    e.ines = admin
    e.tomas = con_rol(admin, crear_usuario("tomas"), e.torre_arce, *LIGA)
    con_rol(admin, e.tomas, e.bosque_sur, *LIGA)
    e.beto = con_rol(admin, crear_usuario("beto"), e.bosque_sur, *LIGA)

    primero = _el(2026, 8, 1)
    _guardar(e, {("A", str(1520 + n)): primero + datetime.timedelta(n) for n in range(120)})
    _guardar(e, {("B", "532"): _el(2026, 11, 5)}, emisor=NORTE)
    _guardar(e, {("C-", "77"): _el(2026, 9, 2), ("C-", "78"): _el(2026, 9, 1)}, NO_SON)
    _guardar(e, {("D", "532"): _el(2026, 9, 2), ("D", "700"): _el(2026, 9, 1)}, de="IR-1")
    return e


def _guardar(
    e: Encinal,
    fechas: dict[tuple[str, str], datetime.datetime],
    pestana: str | None = LIGADAS,
    *,
    emisor: str = BAJIO,
    de: str = "PE-1",
    uuid: str = "",
) -> None:
    """Una factura de `emisor` por cada (serie, folio) de `fechas`, en la situación de `pestana`
    (sin ella, egresos), a la empresa del pedido `de`; las ligadas, a ese pedido o, de Aceros del
    Norte, al suyo. Con `uuid`, ese."""
    pedido = e["PE-2" if emisor == NORTE else de]
    decidida = pestana in (LIGADAS, NO_SON)
    guardadas = Comprobante.objects.bulk_create(
        Comprobante(
            uuid=uuid or f"7A3C0000-2D4F-4A6C-8E9B-FFFFFFFF{next(_UUIDS):04d}",
            tipo=TipoDeComprobante.FACTURA if pestana else TipoDeComprobante.EGRESO,
            empresa=pedido.empresa,
            rfc_emisor=emisor,
            nombre_emisor="DEL CFDI",
            serie=serie,
            folio=folio,
            fecha_emision=fecha,
            fecha_timbrado=fecha,
            moneda="MXN",
            subtotal=D("100.00"),
            descuento=D(0),
            trasladados=D("16.00"),
            retenidos=D(0),
            total=D("116.00"),
            sello="ABCD1234",
            xml="facturas/prueba.xml",
            subido_por=e.admin,
            situacion=SITUACION[pestana] if pestana else "",
            pedido=pedido if pestana == LIGADAS else None,
            decidida_por=e.admin if decidida else None,
            decidida_en=timezone.now() if decidida else None,
            estado=estatus.VIGENTE,
            codigo_estatus="S - Comprobante obtenido",
            validacion_efos="200",
            consultado_en=timezone.now(),
        )
        for (serie, folio), fecha in fechas.items()
    )
    ConceptoDelComprobante.objects.bulk_create(
        ConceptoDelComprobante(
            comprobante=c,
            clave_prod_serv="30111601",
            cantidad=D(1),
            clave_unidad="H87",
            unidad="pza",
            descripcion=f"MATERIAL DE {c.folio_mostrado}",
            valor_unitario=D("100.00"),
            importe=D("100.00"),
            descuento=D(0),
            objeto_imp="02",
        )
        for c in guardadas
    )
    e.facturas |= {c.folio_mostrado: c for c in guardadas}


def _las_a(desde: int, hasta: int) -> list[str]:
    """«A1639» a «A1540», de mayor a menor."""
    return [f"A{n}" for n in range(desde, hasta - 1, -1)]


def _abrir(client, direccion: str) -> str:
    """La pantalla en `direccion`, una consulta («?…»); 200."""
    respuesta = client.get(reverse("compras:facturas") + direccion)
    assert respuesta.status_code == 200
    return respuesta.text


def _seguir_la_liga(client, html: str) -> str:
    """A donde lleva la única liga de `html`, un recorte de la pantalla."""
    (href,) = re.findall(r'href="([^"]+)"', html)
    return _abrir(client, unescape(href))


def _enviar(client, html: str, marca: str, **campos) -> str:
    """Envía el formulario `marca` (la búsqueda o el filtro) con lo que trae y `campos`."""
    ocultos = {k: unescape(v) for k, v in _ocultos(elemento(html, marca)).items()}
    respuesta = client.get(reverse("compras:facturas"), ocultos | campos)
    assert respuesta.status_code == 200
    return respuesta.text


def _buscar(client, html: str, folio: str) -> str:
    """Escribe `folio` en el campo de `html` y pulsa «Buscar»."""
    return _enviar(client, html, "[data-buscar-folio]", folio=folio)


def _elegir_proveedor(client, html: str, proveedor) -> str:
    """Elige `proveedor` en el filtro de `html`; None, «Todos»."""
    elegido = proveedor.pk if proveedor else ""
    return _enviar(client, html, "[data-filtro-de-proveedor]", proveedor=elegido)


def _abrir_la_factura(client, html: str, folio: str) -> str:
    """Pulsa la factura `folio` en la lista de `html`."""
    (renglon,) = [
        r
        for r in elementos(elemento(html, "[data-lista]"), "[data-factura]")
        if texto(elemento(r, "[data-folio]")) == folio
    ]
    return _seguir_la_liga(client, renglon)


def _escrito(html: str) -> str:
    """Lo que trae escrito el campo «Folio»."""
    (campo,) = re.findall(r'<input [^>]*name="folio"[^>]*>', elemento(html, "[data-buscar-folio]"))
    return unescape(re.search(r'value="([^"]*)"', campo).group(1))


def _halladas(html: str) -> list[str]:
    """Los folios de la lista; [] si dice «Nada aquí.»."""
    if elementos(html, "[data-vacio]"):
        assert texto(elemento(html, "[data-vacio]")) == "Nada aquí."
        assert not elementos(html, "[data-lista]")
        return []
    return _lista(html)


# Halla por una parte de la serie y el folio juntos, en todas las páginas.


def test_halla_en_todas_las_paginas(client, e):
    html = _buscar(client, _ver(client, e.tomas, e), "532")

    assert _halladas(html) == ["B532", "A1532"]
    assert _escrito(html) == "532"
    # Control: sin buscar, A1532 está en la página 2, con A1533.
    segunda = _lista(_ver(client, e.tomas, e, pagina=2))
    assert "A1532" in segunda
    assert "A1533" in segunda


def test_la_serie_y_el_folio_juntos(client, e):
    html = _buscar(client, _ver(client, e.tomas, e), "A1532")

    assert _halladas(html) == ["A1532"]
    assert _abierta(html) == "A1532"


def test_todas_las_que_empiezan_igual_en_una_pagina(client, e):
    html = _buscar(client, _ver(client, e.tomas, e), "A15")

    assert _halladas(html) == _las_a(1599, 1520)
    assert _pie(html) is None


@pytest.mark.parametrize("folio", ["9999", "%", "A_532", "\\"])
def test_sin_resultados_dice_nada_aqui_y_deja_lo_escrito(client, e, folio):
    html = _buscar(client, _ver(client, e.tomas, e), folio)

    assert _halladas(html) == []
    assert _escrito(html) == folio


def test_en_no_son_de_pedido(client, e):
    html = _buscar(client, _ver(client, e.tomas, e, NO_SON), "77")

    assert _halladas(html) == ["C-77"]
    assert _escrito(html) == "77"


# Ni las mayúsculas ni los espacios en las orillas importan.


@pytest.mark.parametrize("folio", ["a1532", "  A1532  "])
def test_no_distingue_mayusculas_ni_espacios_en_las_orillas(client, e, folio):
    assert _halladas(_buscar(client, _ver(client, e.tomas, e), folio)) == ["A1532"]


def test_solo_espacios_es_la_lista_completa(client, e):
    html = _buscar(client, _ver(client, e.tomas, e), "   ")

    assert _pie(html) == "Página 1 de 2 Más antiguos"
    assert len(_lista(html)) == 100
    assert _escrito(html) == ""
    assert _lista(_seguir(client, html, "Más antiguos")) == _las_a(1540, 1520)


def test_el_caracter_nulo_no_rompe_la_busqueda(client, e):
    assert _halladas(_ver(client, e.tomas, e, folio="A15\x0032")) == ["A1532"]


# El UUID solo cuenta en la que no trae serie ni folio, que es la que se nombra por él.


def test_la_que_no_trae_serie_ni_folio_se_halla_por_su_uuid(client, e):
    uuid = "7C1E0000-1111-4222-8333-444455556666"
    _guardar(e, {("", ""): _el(2026, 10, 1)}, uuid=uuid)

    assert _halladas(_buscar(client, _ver(client, e.tomas, e), "7c1e")) == [uuid]


@pytest.mark.parametrize(
    ("serie", "folio", "uuid", "del_uuid", "suyo"),
    [
        ("A", "1533", "9D2F0000-1111-4222-8333-444455556666", "9d2f", "1533"),
        ("", "1700", "5A6B0000-1111-4222-8333-444455556666", "5a6b", "1700"),
        ("G", "", "8E3D0000-1111-4222-8333-444455556666", "8e3d", "G"),
    ],
)
def test_la_que_trae_serie_o_folio_no_se_halla_por_su_uuid(
    client, e, serie, folio, uuid, del_uuid, suyo
):
    if serie == "A":  # es una de las de siempre
        Comprobante.objects.filter(pk=e["A1533"].pk).update(uuid=uuid)
    else:
        _guardar(e, {(serie, folio): _el(2026, 10, 1)}, uuid=uuid)
    html = _ver(client, e.tomas, e)

    assert _halladas(_buscar(client, html, del_uuid)) == []
    # Control: por lo suyo, sí.
    assert _halladas(_buscar(client, html, suyo)) == [f"{serie}{folio}"]


# Se cruza con el filtro por proveedor, con la empresa y con lo que ve quien mira.


def test_con_el_filtro_por_proveedor(client, e):
    del_bajio = _ver(client, e.tomas, e, proveedor=e.bajio.pk)
    html = _buscar(client, del_bajio, "532")
    assert _halladas(html) == ["A1532"]
    assert _filtro(html) == str(e.bajio.pk)

    del_norte = _ver(client, e.tomas, e, proveedor=e.norte.pk)
    assert _halladas(_buscar(client, del_norte, "532")) == ["B532"]


def test_solo_halla_las_que_ve_quien_mira(client, e):
    html = _ver(client, e.beto, e)

    assert _halladas(_buscar(client, html, "1532")) == []
    assert _halladas(_buscar(client, html, "532")) == ["B532"]
    # Control: quien liga en las dos obras sí halla A1532.
    assert _halladas(_buscar(client, _ver(client, e.tomas, e), "1532")) == ["A1532"]


def test_solo_halla_las_de_la_empresa_elegida(client, e):
    de_encinal = _ver(client, e.tomas, e)
    de_roble = _abrir(client, f"?empresa={e.roble.pk}&pestana={LIGADAS}")

    html = _buscar(client, de_roble, "532")
    assert _halladas(html) == ["D532"]
    assert _empresa(html) == "IR"
    assert _halladas(_buscar(client, de_encinal, "532")) == ["B532", "A1532"]


# Viaja con la persona dentro de la pestaña.


def test_viaja_al_cambiar_de_pagina(client, e):
    primera = _buscar(client, _ver(client, e.tomas, e), "A1")
    assert _pie(primera) == "Página 1 de 2 Más antiguos"
    assert _lista(primera) == _las_a(1639, 1540)

    segunda = _seguir(client, primera, "Más antiguos")
    assert _pie(segunda) == "Más recientes Página 2 de 2"
    assert _lista(segunda) == _las_a(1539, 1520)
    assert _escrito(segunda) == "A1"


def test_al_abrir_una_factura_su_pagina_es_la_de_la_busqueda(client, e):
    buscada = _buscar(client, _ver(client, e.tomas, e), "A1")

    html = _abrir_la_factura(client, buscada, "A1540")
    assert (_pie(html), _abierta(html)) == ("Página 1 de 2 Más antiguos", "A1540")
    assert _escrito(html) == "A1"
    # Control: sin búsqueda, B532 va antes y A1540 es la 101.
    html = _ver(client, e.tomas, e, factura=e["A1540"].pk)
    assert (_pie(html), _abierta(html)) == ("Más recientes Página 2 de 2", "A1540")


def test_al_abrir_una_factura_la_lista_sigue_siendo_la_buscada(client, e):
    buscada = _buscar(client, _ver(client, e.tomas, e), "532")

    html = _abrir_la_factura(client, buscada, "A1532")
    assert _halladas(html) == ["B532", "A1532"]
    assert _abierta(html) == "A1532"


def test_una_factura_que_la_busqueda_no_halla_abre_la_primera(client, e):
    html = _ver(client, e.tomas, e, folio="532", factura=e["A1533"].pk)

    assert _halladas(html) == ["B532", "A1532"]
    assert _abierta(html) == "B532"


def test_viaja_al_cambiar_de_proveedor(client, e):
    buscada = _buscar(client, _ver(client, e.tomas, e), "532")

    del_bajio = _elegir_proveedor(client, buscada, e.bajio)
    assert _halladas(del_bajio) == ["A1532"]
    assert _escrito(del_bajio) == "532"
    de_todos = _elegir_proveedor(client, del_bajio, None)
    assert _halladas(de_todos) == ["B532", "A1532"]
    assert _escrito(de_todos) == "532"


def test_revisar_estatus_regresa_a_la_misma_pagina_de_la_busqueda(client, e):
    buscada = _buscar(client, _ver(client, e.tomas, e), "A1")
    segunda = _seguir(client, buscada, "Más antiguos")
    a1525 = _abrir_la_factura(client, segunda, "A1525")

    html = _pulsar(client, a1525, "[data-revisar-estatus]")
    assert mensajes(html) == ["Estatus de la factura A1525 en el SAT: Vigente."]
    assert _escrito(html) == "A1"
    assert (_pie(html), _abierta(html)) == ("Más recientes Página 2 de 2", "A1525")
    assert _lista(html) == _las_a(1539, 1520)


def test_viaja_entera_aunque_traiga_signos_de_una_direccion(client, e):
    _guardar(e, {("X&", "1#5+"): _el(2026, 10, 1), ("X", "2"): _el(2026, 10, 2)})
    folio = "X&1#5+"

    buscada = _buscar(client, _ver(client, e.tomas, e), folio)
    abierta = _abrir_la_factura(client, buscada, folio)
    assert (_halladas(abierta), _escrito(abierta)) == ([folio], folio)
    revisada = _enviar_revisar(client, abierta)
    assert (_halladas(revisada), _escrito(revisada)) == ([folio], folio)


def _enviar_revisar(client, html: str) -> str:
    """«Revisar estatus» con lo que manda el navegador: los campos, ya sin escapar."""
    formulario = elemento(html, "[data-revisar-estatus]")
    (accion,) = re.findall(r'action="([^"]+)"', formulario)
    ocultos = {k: unescape(v) for k, v in _ocultos(formulario).items()}
    respuesta = client.post(accion, ocultos, follow=True)
    assert respuesta.redirect_chain
    return respuesta.text


# Se suelta al salir de la pestaña o de la empresa, y con lo que saca la factura de la lista.


def test_se_suelta_al_cambiar_de_pestana(client, e):
    del_bajio = _ver(client, e.tomas, e, proveedor=e.bajio.pk)
    buscada = _buscar(client, del_bajio, "532")
    assert _halladas(buscada) == ["A1532"]

    html = _seguir_la_liga(client, elemento(buscada, f"[data-pestana={NO_SON}]"))
    assert _halladas(html) == ["C-77", "C-78"]
    assert _escrito(html) == ""
    assert _filtro(html) == str(e.bajio.pk)  # control: el filtro sí se conserva


def test_se_suelta_al_cambiar_de_empresa(client, e):
    del_bajio = _ver(client, e.tomas, e, proveedor=e.bajio.pk)
    buscada = _buscar(client, del_bajio, "532")

    de_roble = _seguir_la_liga(client, elemento(buscada, "[data-empresa=IR]"))
    html = _seguir_la_liga(client, elemento(de_roble, f"[data-pestana={LIGADAS}]"))
    assert _empresa(html) == "IR"
    assert _halladas(html) == ["D532", "D700"]
    assert _escrito(html) == ""
    assert _filtro(html) == str(e.bajio.pk)  # control: el filtro sí se conserva


def test_regresar_a_por_ligar_la_suelta(client, e):
    buscada = _buscar(client, _ver(client, e.tomas, e, NO_SON), "77")
    assert _abierta(buscada) == "C-77"

    html = _pulsar(client, buscada, "[data-regresar]")
    assert _pestana(html) == "No son de pedido 1"
    assert _halladas(html) == ["C-78"]
    assert _escrito(html) == ""


def test_sacar_de_la_app_la_suelta(client, e):
    buscada = _buscar(client, _ver(client, e.ines, e, NO_SON), "77")
    assert _abierta(buscada) == "C-77"

    (sacar,) = re.findall(r'href="([^"]+)"', elemento(buscada, "[data-sacar]"))
    html = client.post(sacar, {"motivo": "No es de la empresa"}, follow=True).text
    assert _pestana(html) == "No son de pedido 1"
    assert _halladas(html) == ["C-78"]
    assert _escrito(html) == ""


# Los números cuentan todo.


def _numeros(html: str) -> list[str]:
    """Los de las pestañas, los de las empresas y el del menú, como se leen."""
    return [
        *(texto(elemento(html, f"[data-pestana={clave}]")) for clave in PESTANAS),
        *(texto(elemento(html, f"[data-empresa={clave}]")) for clave in ("PE", "IR")),
        _liga_del_menu(html, reverse("compras:facturas")),
    ]


def test_la_busqueda_no_cambia_ningun_numero(client, e):
    _guardar(e, {("P", "1"): _el(2026, 9, 1), ("P", "2"): _el(2026, 9, 2)}, "por_ligar")
    _guardar(e, {("Q", "1"): _el(2026, 9, 1)}, "por_ligar", de="IR-1")
    _guardar(e, {("NC", "1"): _el(2026, 9, 1)}, None)
    html = _ver(client, e.tomas, e)
    numeros = [
        "Pedidos por facturar 1",
        "Por ligar 2",
        "Ligadas 121",
        "No son de pedido 2",
        "Egresos y complementos de pago 1",
        "Constructora Encinal 2",
        "Inmobiliaria Roble 1",
        "Facturas 3",
    ]
    assert _numeros(html) == numeros

    con_dos = _buscar(client, html, "532")
    assert len(_halladas(con_dos)) == 2
    assert _numeros(con_dos) == numeros
    sin_ninguna = _buscar(client, html, "9999")
    assert _halladas(sin_ninguna) == []
    assert _numeros(sin_ninguna) == numeros


# Solo esas dos pestañas la llevan.


@pytest.mark.parametrize("pestana", [LIGADAS, NO_SON])
def test_el_campo_dice_folio_y_su_boton_buscar(client, e, pestana):
    formulario = elemento(_ver(client, e.tomas, e, pestana), "[data-buscar-folio]")

    (etiqueta,) = re.findall(r'<label for="([^"]+)">Folio</label>', formulario)
    assert re.search(rf'<input [^>]*id="{etiqueta}"[^>]*>', formulario)
    assert re.findall(r"<button ([^>]*)>([^<]*)</button>", formulario) == [
        ('type="submit" class="boton boton--secundario"', "Buscar")
    ]
    # Lo escrito sin buscar no reaparece al cambiar de proveedor: la lista no lo seguiría.
    assert "data-no-recordar" in formulario


@pytest.mark.parametrize("pestana", ["pedidos_por_facturar", "por_ligar", "egresos_y_pagos"])
def test_las_otras_tres_no_llevan_el_campo(client, e, pestana):
    _guardar(e, {("P", "1"): _el(2026, 9, 1), ("P", "2"): _el(2026, 9, 2)}, "por_ligar")

    html = _ver(client, e.tomas, e, pestana, folio="532")
    assert not elementos(html, "[data-buscar-folio]")
    assert 'name="folio"' not in html
    assert _filtro(html) == ""  # control: el filtro por proveedor sí está


def test_por_ligar_no_sigue_una_busqueda_en_la_direccion(client, e):
    _guardar(e, {("P", "1"): _el(2026, 9, 1), ("P", "2"): _el(2026, 9, 2)}, "por_ligar")

    assert _lista(_ver(client, e.tomas, e, "por_ligar", folio="P1")) == ["P1", "P2"]
