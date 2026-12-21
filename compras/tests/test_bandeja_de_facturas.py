"""La bandeja de facturas: «Facturas», en el menú general. Compras elige la empresa y ve sus
facturas de proveedores validados, por pestaña: la lista y el detalle de la elegida.

Quién la abre lo vigila la prueba genérica de la navegación; aquí, lo que muestra. Los XML son
los inventados de `compras.tests.cfdis`: el ingreso de María Rosales (importe con IVA 9,955.24,
total 9,847.18 tras retenciones) y la sustitución de Aceros del Arboleda (14,442.00, sin
retenciones), a Constructora Obra Demo.
"""

import re
from decimal import Decimal as D
from html import unescape

import pytest
from django.urls import reverse
from django.utils import timezone

from cfdi.memoria import CANCELADO
from compras import empresas, facturas
from compras.models import (
    Comprobante,
    EstadoDePedido,
    Pedido,
    Proveedor,
    SituacionDeLaFactura,
)
from compras.tests.cfdis import (
    EMISOR,
    OTRO_EMISOR,
    RECEPTOR,
    egreso_por,
    factura_por,
    uuid_de_la_factura,
    xml,
)
from cuentas.acciones import Accion
from cuentas.tests.montos import muestra_monto
from obras.tests.utiles import con_rol, crear_administrador, crear_obra, crear_usuario
from tests.elementos import elemento, elementos
from tests.proveedores_validados import proveedor_validado

pytestmark = pytest.mark.django_db

URL = "compras:facturas"
OTRA_EMPRESA = "CAA010101AB1"
SIN_REGISTRAR = "GAS850101AB3"  # una gasolinera: no es proveedor


@pytest.fixture
def admin():
    return crear_administrador()


@pytest.fixture
def obra():
    return crear_obra()


@pytest.fixture
def compras(admin, obra):
    """Edita pedidos y ve costos en una obra: abre la bandeja, y ve las facturas de los
    proveedores a los que una empresa les emitió un pedido ahí."""
    return con_rol(admin, crear_usuario("compras"), obra, Accion.EDITAR_PEDIDOS, Accion.VER_COSTOS)


@pytest.fixture
def demo(admin):
    return empresas.dar_de_alta(admin, "Constructora Obra Demo", clave="COD", rfc=RECEPTOR)


@pytest.fixture
def robledo(admin):
    return empresas.dar_de_alta(admin, "Constructora Robledo", clave="CA", rfc=OTRA_EMPRESA)


@pytest.fixture
def validados(admin, demo, obra):
    """Las emisoras de los XML de prueba: proveedores validados, con un pedido emitido de la Obra
    Demo en la obra donde liga compras."""
    proveedor_validado(demo, EMISOR, "María Rosales Gómez", quien=admin, obra=obra)
    proveedor_validado(demo, OTRO_EMISOR, "Aceros del Arboleda", quien=admin, obra=obra)


def _subir(quien, *contenidos: bytes) -> list:
    """Sube los XML y devuelve sus comprobantes, todos nuevos."""
    resultados = facturas.subir(quien, [(f"{i}.xml", c) for i, c in enumerate(contenidos)])
    assert {r.que_paso for r in resultados} == {facturas.QuePaso.NUEVA}, resultados
    return [r.comprobante for r in resultados]


def _sin_proveedor(comprobante) -> None:
    """Le pone a `comprobante` un emisor que no es proveedor, directo en la base: como lo dejaba
    la subida de antes del ADR 0033, que lo guardaba sin mostrarlo."""
    Comprobante.objects.filter(pk=comprobante.pk).update(rfc_emisor=SIN_REGISTRAR)


def _texto(html: str) -> str:
    return " ".join(unescape(re.sub(r"<[^>]+>", " ", html)).split())


def _liga_del_menu(html: str, url: str) -> str:
    """El texto de la liga a `url` en el menú, con su cuenta."""
    menu = elemento(html, "#menu")
    (liga,) = re.findall(rf'<a [^>]*href="{re.escape(url)}"[^>]*>(.*?)</a>', menu, re.S)
    return _texto(liga)


def test_la_abre_quien_edita_pedidos_y_ve_costos_en_la_misma_obra_y_el_administrador(
    client, admin, compras
):
    """Lo que la prueba genérica no ve: que el menú y la pantalla pregunten lo mismo no dice cuál
    es la regla."""
    solo_edita = con_rol(admin, crear_usuario("solo-edita"), crear_obra("A"), Accion.EDITAR_PEDIDOS)
    en_obras_distintas = con_rol(
        admin, crear_usuario("en-obras-distintas"), crear_obra("B"), Accion.EDITAR_PEDIDOS
    )
    con_rol(admin, en_obras_distintas, crear_obra("C"), Accion.VER_COSTOS)
    url = reverse(URL)

    for usuario in (solo_edita, en_obras_distintas):
        client.force_login(usuario)
        assert client.get(url).status_code == 403
        assert f'href="{url}"' not in client.get(reverse("inicio")).text
    for usuario in (compras, admin):  # control
        client.force_login(usuario)
        assert client.get(url).status_code == 200
        assert _liga_del_menu(client.get(reverse("inicio")).text, url).startswith("Facturas")


def test_los_importes_los_ve_quien_abre_la_bandeja_aunque_no_vea_costos_en_ninguna_obra(
    client, admin, compras, demo, validados, archivos_en_memoria
):
    # ADR 0002, enmienda del 2026-11-10: la bandeja es de la empresa, no de una obra.
    _subir(admin, factura_por(1, "851426.14", "136228.18"))  # 987,654.32 con IVA
    monto = D("987654.32")
    edita_sin_costos = con_rol(
        admin, crear_usuario("edita-sin-costos"), crear_obra("A"), Accion.EDITAR_PEDIDOS
    )
    url = f"{reverse(URL)}?empresa={demo.pk}&pestana=por_ligar"

    client.force_login(edita_sin_costos)  # no abre la bandeja
    respuesta = client.get(url)
    assert respuesta.status_code == 403
    assert not muestra_monto(respuesta, monto)

    # El administrador, sin rol en ninguna obra, y compras, que ve costos en otra (control).
    for quien in (admin, compras):
        client.force_login(quien)
        assert muestra_monto(elemento(client.get(url).text, "[data-lista]"), monto)


def test_el_menu_cuenta_las_por_ligar_de_todas_las_empresas_de_proveedores_validados(
    client, admin, obra, compras, demo, robledo, validados, archivos_en_memoria
):
    proveedor_validado(robledo, EMISOR, quien=admin, obra=obra)
    *_, de_la_gasolinera, _ = _subir(
        admin,
        xml("ingreso"),
        xml("sustitucion"),
        xml("ingreso", uuid="11111111-1111-4111-8111-111111111111", receptor=OTRA_EMPRESA),
        xml("ingreso", uuid="22222222-2222-4222-8222-222222222222"),
        xml("egreso"),  # no es factura: no se liga
    )
    _sin_proveedor(de_la_gasolinera)
    client.force_login(compras)

    assert _liga_del_menu(client.get(reverse("inicio")).text, reverse(URL)) == "Facturas 3"


def _empresas(html: str) -> dict[str, str]:
    """El selector de empresa: el texto de cada una, por su clave."""
    return {clave: _texto(elemento(html, f"[data-empresa={clave}]")) for clave in ("COD", "CA")}


def _facturas(html: str) -> list[str]:
    return [_texto(f) for f in elementos(elemento(html, "[data-lista]"), "[data-factura]")]


def test_el_selector_cuenta_por_empresa_y_la_bandeja_solo_muestra_proveedores_validados(
    client, admin, obra, compras, demo, robledo, validados, archivos_en_memoria
):
    proveedor_validado(robledo, EMISOR, quien=admin, obra=obra)
    *_, de_la_gasolinera = _subir(
        admin,
        xml("ingreso"),
        xml("sustitucion"),
        xml("ingreso", uuid="11111111-1111-4111-8111-111111111111", receptor=OTRA_EMPRESA),
        xml("ingreso", uuid="22222222-2222-4222-8222-222222222222"),
    )
    _sin_proveedor(de_la_gasolinera)
    client.force_login(compras)
    url = f"{reverse(URL)}?empresa={demo.pk}&pestana=por_ligar"

    html = client.get(url).text
    assert _empresas(html) == {"COD": "Constructora Obra Demo 2", "CA": "Constructora Robledo 1"}
    assert [f.split(" ")[0] for f in _facturas(html)] == ["María", "Aceros"]


def test_una_cancelada_por_ligar_sigue_en_la_lista_pero_no_cuenta_en_el_menu_ni_en_el_selector(
    client, admin, compras, demo, robledo, validados, archivos_en_memoria, sat_en_memoria
):
    sat_en_memoria.responder(uuid_de_la_factura(2), CANCELADO)
    _, cancelada, ligada, _ = _subir(
        admin,
        factura_por(1, "100.00", "16.00"),
        factura_por(2, "200.00", "32.00"),
        factura_por(3, "300.00", "48.00"),
        xml("egreso"),
    )
    pedido = Pedido.objects.create(
        obra=crear_obra("Real de Minas"),
        proveedor=Proveedor.objects.get(rfc=EMISOR),
        empresa=demo,
        estado=EstadoDePedido.EMITIDO,
        emitido_en=timezone.now(),
        creado_por=admin,
    )
    Comprobante.objects.filter(pk=ligada.pk).update(
        situacion=SituacionDeLaFactura.LIGADA, pedido=pedido
    )
    client.force_login(compras)

    html = client.get(reverse(URL), {"empresa": demo.pk, "pestana": "por_ligar"}).text

    # Ni la cancelada, ni la ligada, ni el egreso: solo la vigente por ligar.
    assert _liga_del_menu(html, reverse(URL)) == "Facturas 1"
    assert _empresas(html) == {"COD": "Constructora Obra Demo 1", "CA": "Constructora Robledo 0"}
    # Sigue en la lista, y su detalle la marca.
    assert [f.split(" · ")[0] for f in _facturas(html)] == [
        "María Rosales Gómez $116.00 A1",
        "María Rosales Gómez $232.00 A2",
    ]
    detalle = elemento(
        client.get(
            reverse(URL), {"empresa": demo.pk, "pestana": "por_ligar", "factura": cancelada.pk}
        ).text,
        "[data-detalle]",
    )
    assert elementos(detalle, "[data-cancelada]")


PESTANAS = ("por_ligar", "ligadas", "no_son_de_pedido", "egresos_y_pagos")


def _folios(html: str, marca: str) -> list[str]:
    """El folio de cada renglón `marca` de la pestaña, en su orden."""
    return [_texto(elemento(r, "[data-folio]")) for r in elementos(html, f"[{marca}]")]


def test_cada_comprobante_sale_en_una_sola_de_las_cuatro_pestanas(
    client, admin, compras, demo, validados, archivos_en_memoria
):
    _, _, no_es, ligada, _, _, de_la_gasolinera = _subir(
        admin,
        xml("ingreso"),
        xml("sustitucion"),
        xml(
            "ingreso",
            uuid="33333333-3333-4333-8333-333333333333",
            cambios={'Folio="1532"': 'Folio="1600"'},
        ),
        xml(
            "ingreso",
            uuid="44444444-4444-4444-8444-444444444444",
            cambios={'Folio="1532"': 'Folio="1601"'},
        ),
        xml("egreso"),
        xml("pago"),
        # De un emisor que no es proveedor, en la misma empresa (`_sin_proveedor`): no sale ni
        # cuenta en ninguna pestaña.
        xml("ingreso", uuid="77777777-7777-4777-8777-777777777777"),
    )
    _sin_proveedor(de_la_gasolinera)
    pedido = Pedido.objects.create(
        obra=crear_obra("Real de Minas"),
        proveedor=Proveedor.objects.get(rfc=EMISOR),
        empresa=demo,
        estado=EstadoDePedido.EMITIDO,
        emitido_en=timezone.now(),
        creado_por=admin,
    )
    Comprobante.objects.filter(pk=no_es.pk).update(situacion=SituacionDeLaFactura.NO_ES_DE_PEDIDO)
    Comprobante.objects.filter(pk=ligada.pk).update(
        situacion=SituacionDeLaFactura.LIGADA, pedido=pedido
    )
    client.force_login(compras)

    def pestana(clave: str) -> str:
        return client.get(reverse(URL), {"empresa": demo.pk, "pestana": clave}).text

    html = pestana("por_ligar")
    assert [_texto(elemento(html, f"[data-pestana={p}]")) for p in PESTANAS] == [
        "Por ligar 2",
        "Ligadas 1",
        "No son de pedido 1",
        "Egresos y complementos de pago 2",
    ]
    assert _folios(html, "data-factura") == ["A1532", "B207"]
    assert _folios(pestana("ligadas"), "data-factura") == ["A1601"]
    assert _folios(pestana("no_son_de_pedido"), "data-factura") == ["A1600"]

    # Los egresos y los complementos de pago dicen qué facturas relacionan: la que se subió, por
    # su folio; la que no, por su UUID.
    html = pestana("egresos_y_pagos")
    assert not elementos(html, "[data-factura]")
    assert _folios(html, "data-egreso-o-pago") == ["88", "P41"]
    nc88, p41 = [
        _texto(elemento(r, "[data-relaciona]")) for r in elementos(html, "[data-egreso-o-pago]")
    ]
    assert "A1532" in nc88 and "C1B8F0D2-6E4A-4B9C-A3D7-5E2F8A0B6C94" in nc88
    assert "A1532" in p41 and "B3E8D1A6-9C2F-4A5B-8E7D-6F0A2C9B1E47" in p41
    assert "C1B8F0D2" not in p41
    # Del egreso, su importe con IVA; del complemento, lo que pagó: 5,000.00 + 2,000.00 + 4,847.18.
    nc88, p41 = elementos(html, "[data-egreso-o-pago]")
    assert _texto(elemento(nc88, "[data-importe]")) == "$580.00"
    assert _texto(elemento(p41, "[data-importe]")) == "$11,847.18"


def test_cada_egreso_dice_si_resta_y_de_que_pedido_y_cada_complemento_que_no_entra_al_cuadre(
    client, admin, compras, demo, validados, archivos_en_memoria
):
    obra, rosales = crear_obra("Real de Minas"), Proveedor.objects.get(rfc=EMISOR)
    uno, otro = (
        Pedido.objects.create(
            obra=obra,
            proveedor=rosales,
            empresa=demo,
            numero=numero,
            estado=EstadoDePedido.EMITIDO,
            emitido_en=timezone.now(),
            creado_por=admin,
        )
        for numero in (7, 8)
    )
    del_uno, del_otro, sin_ligar = _subir(
        admin,
        factura_por(1, "1000.00", "160.00"),
        factura_por(2, "500.00", "80.00"),
        factura_por(3, "200.00", "32.00"),
    )
    for factura, pedido in ((del_uno, uno), (del_otro, otro)):
        Comprobante.objects.filter(pk=factura.pk).update(
            situacion=SituacionDeLaFactura.LIGADA, pedido=pedido
        )
    _subir(
        admin,
        egreso_por(88, "100.00", "16.00", (("01", del_uno.uuid),)),
        egreso_por(89, "50.00", "8.00", (("01", del_uno.uuid), ("01", del_otro.uuid))),
        egreso_por(90, "20.00", "3.20", (("03", sin_ligar.uuid),)),
        xml("pago"),
    )

    def en_el_cuadre(quien) -> dict[str, str]:
        client.force_login(quien)
        html = client.get(reverse(URL), {"empresa": demo.pk, "pestana": "egresos_y_pagos"}).text
        return {
            _texto(elemento(r, "[data-folio]")): _texto(elemento(r, "[data-en-el-cuadre]"))
            for r in elementos(html, "[data-egreso-o-pago]")
        }

    assert en_el_cuadre(admin) == {
        "88": "Resta del pedido COD-7",
        "89": "No resta de ningún pedido",
        "90": "No resta de ningún pedido",
        "P41": "No entra al cuadre",
    }
    # Compras no abre los pedidos de Real de Minas: de ese no lee el folio.
    assert en_el_cuadre(compras) == en_el_cuadre(admin) | {"88": "De un pedido de otra obra"}


def _pago_de_un_documento() -> bytes:
    """El complemento P42: el pago de ejemplo sin su primer pago, de modo que solo le queda el que
    liquida la A1532 con 4,847.18."""
    contenido = xml(
        "pago",
        uuid="99999999-9999-4999-8999-999999999999",
        cambios={
            'Folio="41"': 'Folio="42"',
            'MontoTotalPagos="11847.18"': 'MontoTotalPagos="4847.18"',
        },
    )
    sin_el_primero, quitados = re.subn(
        rb"<pago20:Pago [^>]*Monto=\"7000\.00\">.*?</pago20:Pago>\s*", b"", contenido, flags=re.S
    )
    assert quitados == 1
    return sin_el_primero


def test_el_complemento_de_pago_dice_su_importe_sin_xxx_y_el_egreso_en_dolares_su_moneda(
    client, admin, compras, demo, validados, archivos_en_memoria
):
    # La Moneda de todo complemento de pago es «XXX»: el SAT marca así que no lleva moneda propia.
    _subir(
        admin,
        xml("pago"),
        _pago_de_un_documento(),
        egreso_por(88, "500.00", "80.00", ()),
        egreso_por(89, "1000.00", "160.00", (), moneda="USD"),
    )
    client.force_login(compras)

    html = client.get(reverse(URL), {"empresa": demo.pk, "pestana": "egresos_y_pagos"}).text

    renglones = {
        _texto(elemento(r, "[data-folio]")): r for r in elementos(html, "[data-egreso-o-pago]")
    }
    importes = {folio: _texto(elemento(r, "[data-importe]")) for folio, r in renglones.items()}
    assert importes == {
        "P41": "$11,847.18",  # 5,000.00 + 2,000.00 + 4,847.18
        "P42": "$4,847.18",
        "88": "$580.00",
        "89": "$1,160.00 USD",  # control: el egreso en dólares sí dice su moneda
    }
    assert "XXX" not in _texto(renglones["P41"])
    assert "XXX" not in _texto(renglones["P42"])


def test_el_egreso_dice_su_importe_con_iva_y_ademas_su_total_si_es_otro(
    client, admin, compras, demo, validados, archivos_en_memoria
):
    _subir(
        admin,
        xml("pago"),
        egreso_por(88, "500.00", "80.00", ()),
        egreso_por(89, "1000.00", "160.00", (), locales=("30.00", "0.00")),
        egreso_por(90, "2000.00", "320.00", (), retenido="25.00"),
        egreso_por(91, "300.00", "48.00", (), moneda="USD", locales=("9.00", "0.00")),
    )
    client.force_login(compras)

    html = client.get(reverse(URL), {"empresa": demo.pk, "pestana": "egresos_y_pagos"}).text

    assert {
        _texto(elemento(r, "[data-folio]")): _texto(elemento(r, "[data-importe]"))
        for r in elementos(html, "[data-egreso-o-pago]")
    } == {
        "P41": "$11,847.18",
        "88": "$580.00",  # control: su total es su importe con IVA
        "89": "$1,160.00 Total: $1,190.00",
        "90": "$2,320.00 Total: $2,295.00",
        "91": "$348.00 USD Total: $357.00 USD",
    }


def _dato(detalle: str, cual: str) -> str:
    return _texto(elemento(detalle, f"[data-dato={cual}]"))


def test_la_lista_y_el_detalle_de_la_elegida_con_sus_conceptos(
    client, admin, compras, demo, validados, archivos_en_memoria
):
    _, sustitucion, en_dolares = _subir(
        admin,
        xml("ingreso"),
        xml("sustitucion"),
        xml(
            "ingreso",
            uuid="55555555-5555-4555-8555-555555555555",
            cambios={
                'Folio="1532"': 'Folio="1700"',
                'Moneda="MXN"': 'Moneda="USD" TipoCambio="18.25"',
            },
        ),
    )
    client.force_login(compras)

    def bandeja(**pedido) -> str:
        return client.get(reverse(URL), {"empresa": demo.pk, "pestana": "por_ligar", **pedido}).text

    # La lista: proveedor, importe con IVA, folio y fecha (la que escribió el emisor: el ingreso
    # es de las 23:47 del 31 de octubre y se timbró ya el 1 de noviembre).
    html = bandeja()
    assert _facturas(html) == [
        "María Rosales Gómez $9,955.24 A1532 · 31 Oct 2026",
        "María Rosales Gómez $9,955.24 USD A1700 · 31 Oct 2026",
        "Aceros del Arboleda $14,442.00 B207 · 6 Nov 2026",
    ]

    # Sin elegir, el detalle es de la primera: con retenciones, el total de la factura difiere.
    detalle = elemento(html, "[data-detalle]")
    assert "Total de la factura" in _texto(detalle)
    assert "CFDI" not in _texto(detalle)  # glosario: «CFDI», no en pantalla
    assert _dato(detalle, "rfc") == "ROGM750312K45"
    assert _dato(detalle, "fecha") == "31 Oct 2026"
    assert _dato(detalle, "subtotal") == "$9,076.00"
    assert _dato(detalle, "importe") == "$9,955.24"
    assert _dato(detalle, "retenciones") == "$108.06"
    assert _dato(detalle, "total") == "$9,847.18"
    assert [_texto(c) for c in elementos(detalle, "[data-concepto]")] == [
        "40 Bulto Cemento gris CPC 30 R, bulto de 50 kg $8,620.00",
        "12 Garrafón Agua purificada, garrafón de 20 L $456.00",
    ]

    # La de Aceros, sin retenciones: ni retenciones ni total aparte.
    detalle = elemento(bandeja(factura=sustitucion.pk), "[data-detalle]")
    assert _dato(detalle, "rfc") == "AMA0907223T8"
    assert _dato(detalle, "fecha") == "6 Nov 2026"
    assert _dato(detalle, "subtotal") == "$12,450.00"
    assert _dato(detalle, "importe") == "$14,442.00"
    assert not elementos(detalle, "[data-dato=retenciones]")
    assert not elementos(detalle, "[data-dato=total]")
    assert [_texto(c) for c in elementos(detalle, "[data-concepto]")] == [
        "1.5 Tonelada Varilla corrugada de 3/8, grado 42 $12,450.00"
    ]

    # La de dólares dice su moneda en cada monto.
    detalle = elemento(bandeja(factura=en_dolares.pk), "[data-detalle]")
    assert _dato(detalle, "subtotal") == "$9,076.00 USD"
    assert _dato(detalle, "importe") == "$9,955.24 USD"
    assert _dato(detalle, "total") == "$9,847.18 USD"
    assert _texto(elementos(detalle, "[data-concepto]")[0]).endswith("$8,620.00 USD")


def test_una_factura_sin_serie_ni_folio_se_nombra_por_su_uuid_en_la_lista_y_en_el_detalle(
    client, admin, compras, demo, validados, archivos_en_memoria
):
    sin_folio, con_folio = _subir(
        admin,
        xml(
            "ingreso",
            uuid="66666666-6666-4666-8666-666666666666",
            cambios={'Serie="A" Folio="1532" ': " "},  # sin ninguno de los dos
        ),
        xml("sustitucion"),
    )
    client.force_login(compras)

    html = client.get(
        reverse(URL), {"empresa": demo.pk, "pestana": "por_ligar", "factura": sin_folio.pk}
    ).text

    uuid = "66666666-6666-4666-8666-666666666666".upper()
    assert _folios(html, "data-factura") == [uuid, "B207"]  # control: la otra, por su folio
    assert _texto(elemento(html, "#factura-elegida")) == f"{uuid} · María Rosales Gómez"
    assert con_folio.folio_mostrado == "B207"


def test_solo_quien_sube_facturas_ve_la_liga_a_subir_desde_la_bandeja(client, admin, compras, demo):
    subir = reverse("compras:subir_facturas")
    client.force_login(compras)
    html = client.get(reverse(URL)).text
    assert elementos(html, "[data-ultima-corrida]")  # sí ve la bandeja (control)
    assert f'href="{subir}"' not in html

    client.force_login(admin)
    html = client.get(reverse(URL)).text
    assert f'href="{subir}"' in elemento(html, "[data-subir]")
