"""«Ligadas» y «No son de pedido» en páginas de 100 (ticket #199, spec #187): la factura más nueva
primero y, con la misma fecha y hora, la última que se subió; el pie común, que conserva la
empresa, la pestaña y el proveedor, y no la factura abierta; la factura pedida abre la página
donde está; a dónde regresa cada acción. Las otras tres pestañas no llevan páginas. Todo, en la
pantalla de Facturas.

Los datos comunes: de Constructora Encinal, F-1 a F-101 son de Materiales del Bajío, una por día,
del 1 Sep al 10 Dic 2026, y N-1 a N-30, de Aceros del Norte, del 1 al 30 Ago 2026, todas a las
10:00. Los pedidos a Materiales del Bajío son de Torre Arce, y los de Aceros del Norte, de Bosque
Sur. Tomás liga en las dos obras; Beto, solo en Bosque Sur; Inés es administradora.

Las facturas se guardan directo en la base, sin XML y en grupo, cada una con un concepto.
"""

import datetime
import itertools
import re
from decimal import Decimal as D
from html import unescape
from urllib.parse import parse_qs, urlsplit

import pytest
from django.db import connection
from django.db.models.signals import post_init
from django.test.utils import CaptureQueriesContext
from django.urls import reverse
from django.utils import timezone

from cfdi import estatus
from compras import empresas, proveedores
from compras.models import (
    Comprobante,
    ConceptoDelComprobante,
    SituacionDeLaFactura,
    TipoDeComprobante,
)
from compras.tests.ligar_en_facturas import BAJIO, ENCINAL, NORTE, ROBLE, Encinal, Linea
from cuentas.acciones import Accion
from obras.tests.utiles import con_rol, crear_administrador, crear_obra, crear_usuario
from tests.elementos import elemento, elementos, mensajes, texto
from tests.envio import a_donde_envia, como_datos, lo_que_manda

pytestmark = pytest.mark.django_db

LIGADAS, NO_SON = "ligadas", "no_son_de_pedido"
SITUACION = {
    "por_ligar": SituacionDeLaFactura.POR_LIGAR,
    LIGADAS: SituacionDeLaFactura.LIGADA,
    NO_SON: SituacionDeLaFactura.NO_ES_DE_PEDIDO,
}
LIGA = (Accion.EDITAR_PEDIDOS, Accion.VER_COSTOS)
UNA_LINEA = (Linea("Cemento gris", "10", "bulto", "1000.00"),)
REVISAR = ("[data-revisar-estatus]", "[data-revisar-la-factura]")
REGRESAR = ("[data-regresar]", "[data-regresar-la-factura]")
_UUIDS = itertools.count(1)


@pytest.fixture
def e(archivos_en_memoria) -> Encinal:
    return _las_dos_obras(UNA_LINEA)


def _las_dos_obras(lineas: tuple[Linea, ...]) -> Encinal:
    """Las empresas, los proveedores, las obras y los usuarios de los datos comunes, con un pedido
    de `lineas` a cada proveedor: PE-1, a Materiales del Bajío, y PE-2, a Aceros del Norte."""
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
    e.pedido("PE-1", e.torre_arce, lineas)
    e.pedido("PE-2", e.bosque_sur, lineas, proveedor=e.norte)
    e.ines = admin
    e.tomas = con_rol(admin, crear_usuario("tomas"), e.torre_arce, *LIGA)
    con_rol(admin, e.tomas, e.bosque_sur, *LIGA)
    e.beto = con_rol(admin, crear_usuario("beto"), e.bosque_sur, *LIGA)
    return e


def _el(anio: int, mes: int, dia: int, hora: int = 10, minuto: int = 0) -> datetime.datetime:
    return timezone.make_aware(datetime.datetime(anio, mes, dia, hora, minuto))


def _guardar(
    e: Encinal,
    fechas: dict[tuple[str, str], datetime.datetime],
    pestana: str | None = LIGADAS,
    *,
    emisor: str = BAJIO,
    de: str = "PE-1",
    uuid: str = "",
) -> dict[str, Comprobante]:
    """Una factura de `emisor` por cada (serie, folio) de `fechas`, en la situación de `pestana`
    (sin ella, egresos), subidas en ese orden, a la empresa del pedido `de`; las ligadas, a ese
    pedido o, de Aceros del Norte, al suyo. Con `uuid`, ese. Las da por su folio mostrado."""
    pedido = e["PE-2" if emisor == NORTE else de]
    decidida = pestana in (LIGADAS, NO_SON)
    guardadas = Comprobante.objects.bulk_create(
        Comprobante(
            uuid=uuid or f"7A3C1E5B-2D4F-4A6C-8E9B-{next(_UUIDS):012d}",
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
    nuevas = {c.folio_mostrado: c for c in guardadas}
    e.facturas |= nuevas
    return nuevas


def _las_f(e: Encinal, pestana: str | None, desde: int = 1, hasta: int = 101) -> None:
    """F-desde a F-hasta, de Materiales del Bajío: F-1, del 1 Sep 2026, y una por día."""
    primero = _el(2026, 9, 1)
    dias = {("F-", str(n)): primero + datetime.timedelta(n - 1) for n in range(desde, hasta + 1)}
    _guardar(e, dias, pestana)


def _las_n(e: Encinal, pestana: str) -> None:
    """N-1 a N-30, de Aceros del Norte, del 1 al 30 Ago 2026."""
    _guardar(e, {("N-", str(n)): _el(2026, 8, n) for n in range(1, 31)}, pestana, emisor=NORTE)


def _folios(letra: str, desde: int, hasta: int) -> list[str]:
    """«F-101» a «F-2», de mayor a menor."""
    return [f"{letra}-{n}" for n in range(desde, hasta - 1, -1)]


def _ver(client, quien, e: Encinal, pestana: str = LIGADAS, **parametros) -> str:
    client.force_login(quien)
    return _pedir(client, e, pestana, **parametros)


def _pedir(client, e: Encinal, pestana: str, **parametros) -> str:
    """La pantalla, como quien ya entró; 200."""
    respuesta = client.get(
        reverse("compras:facturas"),
        {"empresa": e.encinal.pk, "pestana": pestana} | parametros,
    )
    assert respuesta.status_code == 200
    return respuesta.text


def _lista(html: str) -> list[str]:
    """Los folios de la lista, en su orden."""
    renglones = elementos(elemento(html, "[data-lista]"), "[data-factura]")
    return [texto(elemento(r, "[data-folio]")) for r in renglones]


def _abierta(html: str) -> str:
    """El folio de la factura del detalle, que es la marcada en la lista y la de sus conceptos."""
    detalle = elemento(html, "[data-detalle]")
    folio = texto(elemento(detalle, "#factura-elegida")).split(" · ")[0]
    (marcada,) = [
        r
        for r in elementos(elemento(html, "[data-lista]"), "[data-factura]")
        if "aria-current" in r
    ]
    assert texto(elemento(marcada, "[data-folio]")) == folio
    assert [texto(c) for c in elementos(detalle, "[data-concepto]")] == [
        f"1 pza MATERIAL DE {folio} $100.00"
    ]
    return folio


def _pestana(html: str) -> str:
    """La pestaña abierta, como se lee: «Ligadas 101»."""
    (actual,) = [
        p
        for clave in ("pedidos_por_facturar", "por_ligar", LIGADAS, NO_SON, "egresos_y_pagos")
        for p in elementos(html, f"[data-pestana={clave}]")
        if "aria-current" in p
    ]
    return texto(actual)


def _pie(html: str) -> str | None:
    """El pie, como se lee; None si no sale."""
    pies = elementos(html, "[data-paginas]")
    return texto(elemento(html, "[data-paginas]")) if pies else None


# Cien por página, la más nueva primero.


@pytest.mark.parametrize(("pestana", "dice"), [(LIGADAS, "Ligadas"), (NO_SON, "No son de pedido")])
def test_van_cien_por_pagina_con_la_mas_nueva_primero(client, e, pestana, dice):
    _las_f(e, pestana)

    primera = _ver(client, e.tomas, e, pestana)
    assert _lista(primera) == _folios("F", 101, 2)
    assert _abierta(primera) == "F-101"
    assert _pestana(primera) == f"{dice} 101"

    segunda = _ver(client, e.tomas, e, pestana, pagina=2)
    assert _lista(segunda) == ["F-1"]
    assert _abierta(segunda) == "F-1"
    assert _pestana(segunda) == f"{dice} 101"


# El pie.


def _seguir(client, html: str, texto_de_la_liga: str) -> str:
    """La página a la que lleva la liga del pie que dice `texto_de_la_liga`; 200."""
    respuesta = client.get(reverse("compras:facturas") + _liga_del_pie(html, texto_de_la_liga))
    assert respuesta.status_code == 200
    return respuesta.text


def _liga_del_pie(html: str, texto_de_la_liga: str) -> str:
    pie = elemento(html, "[data-paginas]")
    (href,) = re.findall(rf'href="([^"]+)">{texto_de_la_liga}</a>', pie)
    return unescape(href)


def _filtro(html: str) -> str:
    """El proveedor elegido en el selector, por su pk; "" con «Todos»."""
    (elegida,) = re.findall(
        r'<option value="([^"]*)"[^>]* selected>', elemento(html, "[data-filtro-de-proveedor]")
    )
    return elegida


def _empresa(html: str) -> str:
    """La clave de la empresa abierta."""
    (clave,) = [c for c in ("PE", "IR") if "aria-current" in elemento(html, f"[data-empresa={c}]")]
    return clave


def test_el_pie_dice_la_pagina_y_lleva_a_las_vecinas(client, e):
    _las_f(e, LIGADAS)

    assert _pie(_ver(client, e.tomas, e)) == "Página 1 de 2 Más antiguos"
    assert _pie(_ver(client, e.tomas, e, pagina=2)) == "Más recientes Página 2 de 2"

    _las_f(e, LIGADAS, 102, 301)
    en_medio = _ver(client, e.tomas, e, pagina=2)
    assert _pie(en_medio) == "Más recientes Página 2 de 4 Más antiguos"
    assert _lista(_seguir(client, en_medio, "Más recientes")) == _folios("F", 301, 202)
    assert _lista(_seguir(client, en_medio, "Más antiguos")) == _folios("F", 101, 2)


@pytest.mark.parametrize("pestana", [LIGADAS, NO_SON])
def test_con_cien_van_en_una_pagina_sin_pie(client, e, pestana):
    _las_f(e, pestana, hasta=100)

    html = _ver(client, e.tomas, e, pestana)
    assert _lista(html) == _folios("F", 100, 1)
    assert _pie(html) is None


@pytest.mark.parametrize("pestana", [LIGADAS, NO_SON])
def test_el_pie_conserva_la_empresa_la_pestana_y_el_proveedor(client, e, pestana):
    # Encinal no es la primera empresa: sin ella en la liga, se abriría la otra.
    empresas.dar_de_alta(e.admin, "Constructora Abeto", clave="CA", rfc="CAB010101AB1")
    _las_f(e, pestana)
    _las_n(e, pestana)

    primera = _ver(client, e.tomas, e, pestana, proveedor=e.bajio.pk)
    segunda = _seguir(client, primera, "Más antiguos")
    assert _empresa(segunda) == "PE"
    assert _pestana(segunda).endswith(" 101")  # de los 131, los de Materiales del Bajío
    assert elemento(segunda, f"[data-pestana={pestana}]").count("aria-current") == 1
    assert _filtro(segunda) == str(e.bajio.pk)
    assert _pie(segunda) == "Más recientes Página 2 de 2"
    assert _lista(segunda) == ["F-1"]

    # Control: sin filtro, la página 2 trae las dos, y el pie no inventa un proveedor.
    sin_filtro = _ver(client, e.tomas, e, pestana)
    assert "proveedor" not in _liga_del_pie(sin_filtro, "Más antiguos")
    todas = _seguir(client, sin_filtro, "Más antiguos")
    assert _lista(todas) == ["F-1", *_folios("N", 30, 1)]


def test_el_pie_no_conserva_la_factura_abierta(client, e):
    _las_f(e, LIGADAS)

    segunda = _ver(client, e.tomas, e, factura=e["F-1"].pk)
    assert _abierta(segunda) == "F-1"  # control: la dirección la pide
    assert "factura" not in parse_qs(urlsplit(_liga_del_pie(segunda, "Más recientes")).query)
    primera = _seguir(client, segunda, "Más recientes")
    assert _pie(primera) == "Página 1 de 2 Más antiguos"
    assert _abierta(primera) == "F-101"


def test_una_pagina_que_no_existe(client, e):
    _las_f(e, LIGADAS)

    de_mas = _ver(client, e.tomas, e, pagina=9)
    assert (_pie(de_mas), _lista(de_mas)) == ("Más recientes Página 2 de 2", ["F-1"])
    no_es_numero = _ver(client, e.tomas, e, pagina="abc")
    assert _pie(no_es_numero) == "Página 1 de 2 Más antiguos"
    assert _abierta(no_es_numero) == "F-101"


# La factura pedida abre la página donde está.


@pytest.mark.parametrize("pestana", [LIGADAS, NO_SON])
def test_la_liga_a_una_factura_abre_su_pagina(client, e, pestana):
    _las_f(e, pestana)

    de_f1 = _ver(client, e.tomas, e, pestana, factura=e["F-1"].pk)
    assert (_pie(de_f1), _abierta(de_f1)) == ("Más recientes Página 2 de 2", "F-1")
    # F-101 es la primera de la página 1 y F-2, la última: el borde.
    for folio in ("F-101", "F-2"):
        html = _ver(client, e.tomas, e, pestana, factura=e[folio].pk)
        assert (_pie(html), _abierta(html)) == ("Página 1 de 2 Más antiguos", folio)


def test_la_factura_pedida_manda_sobre_la_pagina_pedida(client, e):
    _las_f(e, LIGADAS)

    html = _ver(client, e.tomas, e, factura=e["F-1"].pk, pagina=1)
    assert (_pie(html), _abierta(html)) == ("Más recientes Página 2 de 2", "F-1")


def test_la_pagina_de_la_factura_se_cuenta_en_la_lista_filtrada(client, e):
    _las_f(e, LIGADAS)
    _las_n(e, LIGADAS)
    n1 = e["N-1"].pk

    sin_filtro = _ver(client, e.tomas, e, factura=n1)
    assert (_pie(sin_filtro), _abierta(sin_filtro)) == ("Más recientes Página 2 de 2", "N-1")
    del_norte = _ver(client, e.tomas, e, factura=n1, proveedor=e.norte.pk)
    assert _lista(del_norte) == _folios("N", 30, 1)
    assert (_pie(del_norte), _abierta(del_norte)) == (None, "N-1")


def test_una_factura_que_no_esta_en_la_lista_abre_la_primera(client, e):
    _las_f(e, LIGADAS)
    _las_n(e, LIGADAS)
    _guardar(e, {("F-", "500"): _el(2026, 9, 1)}, "por_ligar")

    de_otro = _ver(client, e.tomas, e, factura=e["F-1"].pk, proveedor=e.norte.pk)
    assert _lista(de_otro) == _folios("N", 30, 1)
    assert _abierta(de_otro) == "N-30"

    por_ligar = _ver(client, e.tomas, e, factura=e["F-500"].pk)
    assert (_pie(por_ligar), _abierta(por_ligar)) == ("Página 1 de 2 Más antiguos", "F-101")
    # Control: la ve, en su pestaña.
    assert _abierta(_ver(client, e.tomas, e, "por_ligar", factura=e["F-500"].pk)) == "F-500"


# El orden.


def test_va_por_la_fecha_de_la_factura_y_no_por_cuando_se_ligo(client, e):
    _las_f(e, LIGADAS)
    _guardar(e, {("F-", "200"): _el(2026, 8, 15)})

    assert _lista(_ver(client, e.tomas, e, pagina=2)) == ["F-1", "F-200"]


def test_cerca_de_medianoche_va_primero_la_del_dia_siguiente(client, e):
    # La del 10 se sube antes: quien ordenara por la subida, o solo por el día y la subida, no
    # daría lo mismo.
    _guardar(
        e,
        {("F-", "2"): _el(2026, 12, 10, 0, 10), ("F-", "1"): _el(2026, 12, 9, 23, 50)},
    )

    assert _lista(_ver(client, e.tomas, e)) == ["F-2", "F-1"]


def test_con_la_misma_fecha_y_hora_va_primero_la_ultima_que_se_subio(client, e):
    # Se guardan de la última a la primera: su pk va al revés de cuándo se subieron.
    iguales = _guardar(e, {("F-", str(n)): _el(2026, 10, 5) for n in range(101, 0, -1)})
    for n in range(1, 102):
        subida = _el(2026, 10, 6) + datetime.timedelta(minutes=n)
        Comprobante.objects.filter(pk=iguales[f"F-{n}"].pk).update(subido_en=subida)

    assert _lista(_ver(client, e.tomas, e)) == _folios("F", 101, 2)
    assert _lista(_ver(client, e.tomas, e, pagina=2)) == ["F-1"]
    de_f1 = _ver(client, e.tomas, e, factura=e["F-1"].pk)
    assert (_pie(de_f1), _abierta(de_f1)) == ("Más recientes Página 2 de 2", "F-1")

    # Si también se subieron a la vez, la última guardada (F-1).
    Comprobante.objects.filter(pk__in=[c.pk for c in iguales.values()]).update(
        subido_en=_el(2026, 10, 6)
    )
    assert _lista(_ver(client, e.tomas, e)) == [f"F-{n}" for n in range(1, 101)]
    de_f101 = _ver(client, e.tomas, e, factura=e["F-101"].pk)
    assert (_pie(de_f101), _abierta(de_f101)) == ("Más recientes Página 2 de 2", "F-101")


# Lo que lee.


def _al_abrir(client, e: Encinal, pestana: str) -> tuple[int, set[int], set[int], str]:
    """(cuántas consultas, qué comprobantes lee de la base, de cuáles lee conceptos, el HTML)."""
    leidos: set[int] = set()
    con_conceptos: set[int] = set()

    def un_comprobante(instance, **_):
        leidos.add(instance.pk)

    def un_concepto(instance, **_):
        con_conceptos.add(instance.comprobante_id)

    post_init.connect(un_comprobante, sender=Comprobante)
    post_init.connect(un_concepto, sender=ConceptoDelComprobante)
    try:
        with CaptureQueriesContext(connection) as capturadas:
            html = _pedir(client, e, pestana)
    finally:
        post_init.disconnect(un_comprobante, sender=Comprobante)
        post_init.disconnect(un_concepto, sender=ConceptoDelComprobante)
    return len(capturadas), leidos, con_conceptos, html


@pytest.mark.parametrize("pestana", [LIGADAS, NO_SON])
def test_solo_lee_la_pagina_que_se_ve(client, e, pestana):
    client.force_login(e.tomas)
    _las_f(e, pestana)
    con_101, leidos, con_conceptos, html = _al_abrir(client, e, pestana)
    assert _abierta(html) == "F-101"
    assert leidos == {e[folio].pk for folio in _folios("F", 101, 2)}
    assert con_conceptos == {e["F-101"].pk}

    _las_f(e, pestana, 102, 301)
    con_301, leidos, con_conceptos, html = _al_abrir(client, e, pestana)
    assert _abierta(html) == "F-301"
    assert leidos == {e[folio].pk for folio in _folios("F", 301, 202)}
    assert con_conceptos == {e["F-301"].pk}
    assert con_301 == con_101


# Cada quien pagina las suyas.


def test_quien_liga_en_una_obra_pagina_solo_las_suyas(client, e):
    _las_f(e, LIGADAS)
    _las_n(e, LIGADAS)

    html = _ver(client, e.beto, e)
    assert _pestana(html) == "Ligadas 30"
    assert _lista(html) == _folios("N", 30, 1)
    assert _pie(html) is None
    del_admin = _ver(client, e.ines, e)
    assert _pestana(del_admin) == "Ligadas 131"
    assert _pie(del_admin) == "Página 1 de 2 Más antiguos"

    client.force_login(e.beto)
    ajena = {"empresa": e.encinal.pk, "pestana": LIGADAS, "factura": e["F-1"].pk}
    assert client.get(reverse("compras:facturas"), ajena).status_code == 404
    assert _abierta(_pedir(client, e, LIGADAS, factura=e["N-1"].pk)) == "N-1"


# A dónde regresa cada acción.


def _pulsar(client, html: str, accion: tuple[str, str]) -> str:
    """Pulsa en el detalle el botón de `accion` (las marcas de su formulario y del botón) y sigue a
    donde regresa; 200."""
    detalle = elemento(html, "[data-detalle]")
    metodo, direccion = a_donde_envia(detalle, *accion)
    assert metodo == "post"
    respuesta = client.post(direccion, como_datos(lo_que_manda(detalle, *accion)), follow=True)
    assert respuesta.status_code == 200
    assert respuesta.redirect_chain
    return respuesta.text


@pytest.mark.parametrize("pestana", [LIGADAS, NO_SON])
def test_revisar_estatus_regresa_a_la_misma_pagina(client, e, pestana):
    _las_f(e, pestana)
    _las_n(e, pestana)
    filtro = {"proveedor": e.bajio.pk}

    f1 = _ver(client, e.tomas, e, pestana, factura=e["F-1"].pk, **filtro)
    html = _pulsar(client, f1, REVISAR)
    assert mensajes(html) == ["Estatus de la factura F-1 en el SAT: Vigente."]
    assert elemento(html, f"[data-pestana={pestana}]").count("aria-current") == 1
    assert _filtro(html) == str(e.bajio.pk)
    assert (_pie(html), _abierta(html)) == ("Más recientes Página 2 de 2", "F-1")

    # Control: con F-101, a la página 1.
    f101 = _ver(client, e.tomas, e, pestana, factura=e["F-101"].pk, **filtro)
    html = _pulsar(client, f101, REVISAR)
    assert (_pie(html), _abierta(html)) == ("Página 1 de 2 Más antiguos", "F-101")


def test_cambiar_de_proveedor_regresa_a_la_primera_pagina(client, e):
    _las_f(e, LIGADAS)
    _las_n(e, LIGADAS)

    segunda = _ver(client, e.tomas, e, pagina=2)
    assert _abierta(segunda) == "F-1"
    enviado = dict(lo_que_manda(segunda, "[data-filtro-de-proveedor]"))
    respuesta = client.get(reverse("compras:facturas"), enviado | {"proveedor": e.bajio.pk})
    html = respuesta.text
    assert _pestana(html) == "Ligadas 101"
    assert _filtro(html) == str(e.bajio.pk)
    assert (_pie(html), _abierta(html)) == ("Página 1 de 2 Más antiguos", "F-101")


def test_regresar_a_por_ligar_regresa_a_la_primera_pagina(client, e):
    _las_f(e, NO_SON)
    _las_n(e, NO_SON)

    n1 = _ver(client, e.tomas, e, NO_SON, factura=e["N-1"].pk)
    assert _pie(n1) == "Más recientes Página 2 de 2"
    html = _pulsar(client, n1, REGRESAR)
    assert _pestana(html) == "No son de pedido 130"
    assert (_pie(html), _abierta(html)) == ("Página 1 de 2 Más antiguos", "F-101")


def test_sacar_de_la_app_regresa_a_la_primera_pagina(client, e):
    _las_f(e, NO_SON)
    _las_n(e, NO_SON)

    n1 = _ver(client, e.ines, e, NO_SON, factura=e["N-1"].pk)
    assert _pie(n1) == "Más recientes Página 2 de 2"
    (liga,) = [re.search(r'href="([^"]+)"', a).group(1) for a in elementos(n1, "[data-sacar]")]
    respuesta = client.post(liga, {"motivo": "No es de la empresa"}, follow=True)
    assert respuesta.redirect_chain
    html = respuesta.text
    assert not Comprobante.objects.filter(pk=e["N-1"].pk).exists()
    assert _pestana(html) == "No son de pedido 130"
    assert (_pie(html), _abierta(html)) == ("Página 1 de 2 Más antiguos", "F-101")


# Las otras tres pestañas no llevan páginas.


@pytest.mark.parametrize("pagina", [{}, {"pagina": 2}])
def test_por_ligar_va_en_una_lista_de_la_mas_antigua_a_la_mas_nueva(client, e, pagina):
    _las_f(e, "por_ligar")

    html = _ver(client, e.tomas, e, "por_ligar", **pagina)
    assert _lista(html) == [f"F-{n}" for n in range(1, 102)]
    assert _pie(html) is None


def test_los_egresos_van_en_una_lista(client, e):
    _las_f(e, None)

    html = _ver(client, e.tomas, e, "egresos_y_pagos")
    folios = [texto(elemento(r, "[data-folio]")) for r in elementos(html, "[data-egreso-o-pago]")]
    assert folios == [f"F-{n}" for n in range(1, 102)]
    assert _pie(html) is None


def test_los_pedidos_por_facturar_van_en_una_lista(client, e):
    for n in range(3, 103):  # con PE-1, 101
        e.pedido(f"PE-{n}", e.torre_arce, UNA_LINEA)
    _las_f(e, "por_ligar", hasta=1)

    html = _ver(client, e.tomas, e, "pedidos_por_facturar")
    lista = elemento(html, "[data-pedidos-por-facturar]")
    assert re.findall(r'data-pedido-por-facturar="([^"]+)"', lista) == [
        "PE-1",
        *(f"PE-{n}" for n in range(3, 103)),
    ]
    assert _pie(html) is None
