"""La bandeja de facturas de cada quien (ADR 0002, enmienda del 2026-12-15): cada comprobante
(factura, egreso o complemento de pago) lo ve quien liga (edita pedidos y ve costos) en alguna obra
donde esa empresa le emitió un pedido a su proveedor, y el administrador los ve todos. Cuentan los
pedidos con fecha de emisión: el emitido, el cerrado y el cancelado después de emitirse; no el por
autorizar, el rechazado ni el cancelado mientras estaba por autorizar.

Los datos son los comunes del ticket #117 (`g`): dos empresas, tres obras, tres proveedores
validados con sus pedidos y los comprobantes de cada par, subidos por Irene, la administradora.
Lucía liga en Torre Norte; Mateo, en Casa Pino (en Torre Norte solo edita pedidos, sin ver costos);
Elena, en las dos; Sofía, en todas las obras; nadie, en Plaza Oriente. Raúl y Diego no abren la
bandeja.
"""

import datetime
import re
from types import SimpleNamespace

import pytest
from django.core.files.uploadedfile import SimpleUploadedFile
from django.test import Client
from django.urls import reverse
from django.utils import timezone

from cfdi import estatus
from compras import empresas, facturas, proveedores, token_del_script
from compras.models import Comprobante, EstadoDePedido, Pedido, SituacionDeLaFactura, TokenDelScript
from compras.tests.cfdis import (
    EMISOR,
    RECEPTOR,
    egreso_por,
    factura_por,
    uuid_de_la_factura,
    uuid_del_egreso,
    xml,
)
from compras.tests.test_bandeja_de_facturas import _liga_del_menu, _texto
from compras.tests.test_ligar_facturas import _pedido
from cuentas.acciones import Accion
from obras.tests.utiles import con_rol, crear_administrador, crear_obra, crear_usuario
from tests.elementos import elemento, elementos

pytestmark = pytest.mark.django_db

URL = "compras:facturas"
ALFA, BETA = "CAL100101AB1", "IBE110202CD2"
CEMENTOS, ACEROS, PAPELERIA = "CVA120303EF3", "ANO130404GH4", "PCE140505IJ5"
GASOLINERA = "GCA160707MN7"  # un emisor que no es proveedor
SIN_SUBIR = 999  # la factura que relaciona E7 y nunca se subió
PRECIO = "8620.69"  # sin IVA: con 16 % de IVA, un pedido de $10,000.00
LIGA = (Accion.EDITAR_PEDIDOS, Accion.VER_COSTOS)


def _uuid(numero: int) -> str:
    """El UUID del comprobante de ese número (los tres dígitos de su folio: 101 es A101)."""
    return f"00000000-0000-4000-8000-{numero:012d}"


def _cambiado(contenido: bytes, cambios: dict[str, str]) -> bytes:
    for antes, despues in cambios.items():
        assert antes.encode() in contenido, antes
        contenido = contenido.replace(antes.encode(), despues.encode())
    return contenido


def _entre(emisor: str, receptor: str) -> dict[str, str]:
    return {f'Rfc="{EMISOR}"': f'Rfc="{emisor}"', f'Rfc="{RECEPTOR}"': f'Rfc="{receptor}"'}


def _factura(folio: str, emisor: str, receptor: str, subtotal: str, iva: str, dia: int) -> bytes:
    """La factura `folio` («A101»: serie A, folio 101) de `emisor` a `receptor`, del `dia` de
    noviembre de 2026, con un importe con IVA de `subtotal` + `iva`, sin retenciones."""
    numero = int(folio[1:])
    return _cambiado(
        factura_por(numero, subtotal, iva, fecha=f"2026-11-{dia:02d}T10:00:00"),
        {
            uuid_de_la_factura(numero).lower(): _uuid(numero),
            'Serie="A"': f'Serie="{folio[0]}"',
            **_entre(emisor, receptor),
        },
    )


def _egreso(
    folio: str, emisor: str, receptor: str, subtotal: str, iva: str, dia: int, relaciona
) -> bytes:
    """El egreso `folio` («E7»), que relaciona (como bonificación) las facturas de esos números."""
    numero = int(folio[1:])
    return _cambiado(
        egreso_por(
            numero,
            subtotal,
            iva,
            tuple(("01", _uuid(n)) for n in relaciona),
            fecha=f"2026-11-{dia:02d}T10:15:00",
        ),
        {
            uuid_del_egreso(numero).lower(): _uuid(numero),
            f'Folio="{numero}"': f'Serie="{folio[0]}" Folio="{numero}"',
            **_entre(emisor, receptor),
        },
    )


def _pago(folio: str, emisor: str, receptor: str, paga: tuple[int, int]) -> bytes:
    """El complemento de pago `folio` («P9»), que paga documentos de esas dos facturas."""
    primera, segunda = paga
    return xml(
        "pago",
        uuid=_uuid(int(folio[1:])),
        emisor=emisor,
        receptor=receptor,
        cambios={
            'Folio="41"': f'Folio="{folio[1:]}"',
            'IdDocumento="5f3c9a1e-7b2d-4c8e-9a41-0d6e2b7c3f18"': f'IdDocumento="{_uuid(primera)}"',
            'IdDocumento="b3e8d1a6-9c2f-4a5b-8e7d-6f0a2c9b1e47"': f'IdDocumento="{_uuid(segunda)}"',
        },
    )


def _subir(quien, **contenidos: bytes) -> dict[str, Comprobante]:
    """Sube los XML y devuelve sus comprobantes por folio: todos nuevos."""
    resultados = facturas.subir(quien, [(f"{folio}.xml", c) for folio, c in contenidos.items()])
    assert {r.que_paso for r in resultados} == {facturas.QuePaso.NUEVA}, resultados
    return {folio: r.comprobante for folio, r in zip(contenidos, resultados, strict=True)}


def _validado(quien, nombre: str, rfc: str):
    proveedor = proveedores.dar_de_alta(quien, nombre, rfc=rfc)
    proveedores.validar(quien, proveedor)
    return proveedor


@pytest.fixture
def g(archivos_en_memoria):
    irene = crear_administrador("irene")
    alfa = empresas.dar_de_alta(irene, "Constructora Alfa", clave="ALF", rfc=ALFA)
    beta = empresas.dar_de_alta(irene, "Inmobiliaria Beta", clave="BET", rfc=BETA)
    torre, casa = crear_obra("Torre Norte"), crear_obra("Casa Pino")
    # Sofía liga en todas las obras, incluidas las futuras, desde antes de Plaza Oriente.
    sofia = con_rol(irene, crear_usuario("sofia"), None, *LIGA)
    plaza = crear_obra("Plaza Oriente")
    cementos = _validado(irene, "Cementos del Valle", CEMENTOS)
    aceros = _validado(irene, "Aceros del Norte", ACEROS)
    papeleria = _validado(irene, "Papelería Centro", PAPELERIA)
    pedidos = {
        "ALF-1": _pedido(irene, torre, cementos, alfa, 1, PRECIO),
        "rechazado": _pedido(irene, torre, aceros, alfa, None, PRECIO, EstadoDePedido.RECHAZADO),
        "ALF-2": _pedido(irene, casa, aceros, alfa, 2, PRECIO, EstadoDePedido.CANCELADO),
        "ALF-3": _pedido(irene, plaza, papeleria, alfa, 3, PRECIO),
        "por autorizar": _pedido(
            irene, torre, papeleria, alfa, None, PRECIO, EstadoDePedido.POR_AUTORIZAR
        ),
        "BET-1": _pedido(irene, casa, cementos, beta, 1, PRECIO, EstadoDePedido.CERRADO),
    }
    lucia = con_rol(irene, crear_usuario("lucia"), torre, *LIGA)
    mateo = con_rol(irene, crear_usuario("mateo"), casa, *LIGA)
    con_rol(irene, mateo, torre, Accion.EDITAR_PEDIDOS)
    elena = con_rol(irene, crear_usuario("elena"), torre, *LIGA)
    con_rol(irene, elena, casa, *LIGA)
    raul = con_rol(irene, crear_usuario("raul"), torre, Accion.EDITAR_PEDIDOS)
    diego = con_rol(
        irene,
        crear_usuario("diego"),
        torre,
        Accion.VER_PEDIDOS,
        Accion.AUTORIZAR_PEDIDOS,
        Accion.VER_COSTOS,
    )
    comprobantes = _subir(
        irene,
        A101=_factura("A101", CEMENTOS, ALFA, "1000.00", "160.00", 2),
        B202=_factura("B202", ACEROS, ALFA, "2000.00", "320.00", 3),
        D404=_factura("D404", PAPELERIA, ALFA, "4000.00", "640.00", 4),
        A102=_factura("A102", CEMENTOS, ALFA, "5000.00", "800.00", 5),
        B203=_factura("B203", ACEROS, ALFA, "6000.00", "960.00", 6),
        C303=_factura("C303", CEMENTOS, BETA, "3000.00", "480.00", 7),
        E7=_egreso("E7", CEMENTOS, ALFA, "500.00", "80.00", 5, (102, 202, SIN_SUBIR)),
        E8=_egreso("E8", ACEROS, ALFA, "600.00", "96.00", 6, (202, 101)),
        P9=_pago("P9", ACEROS, ALFA, (203, 102)),
    )
    facturas.ligar(lucia, comprobantes["A102"], pedidos["ALF-1"])
    facturas.marcar(mateo, comprobantes["B203"])
    return SimpleNamespace(
        irene=irene,
        lucia=lucia,
        mateo=mateo,
        elena=elena,
        sofia=sofia,
        raul=raul,
        diego=diego,
        alfa=alfa,
        beta=beta,
        torre=torre,
        casa=casa,
        plaza=plaza,
        cementos=cementos,
        aceros=aceros,
        papeleria=papeleria,
        pedidos=pedidos,
        c=comprobantes,
    )


def _ver(client, quien, empresa, **pedido) -> str:
    """La bandeja de `empresa` como la ve `quien` (200), en «Por ligar» si no pide otra pestaña."""
    client.force_login(quien)
    respuesta = client.get(reverse(URL), {"empresa": empresa.pk, "pestana": "por_ligar", **pedido})
    assert respuesta.status_code == 200
    return respuesta.text


def _lista(html: str) -> list[str]:
    """El folio de cada factura de la lista de la pestaña, en su orden; ninguno sin lista."""
    return [
        _texto(elemento(f, "[data-folio]"))
        for lista in elementos(html, "[data-lista]")
        for f in elementos(lista, "[data-factura]")
    ]


def _egresos_y_pagos(html: str) -> list[str]:
    return [_texto(elemento(r, "[data-folio]")) for r in elementos(html, "[data-egreso-o-pago]")]


def _pestana(client, quien, empresa, clave: str) -> list[str]:
    """Los folios que `quien` ve en la pestaña `clave` de `empresa`."""
    html = _ver(client, quien, empresa, pestana=clave)
    return _egresos_y_pagos(html) if clave == "egresos_y_pagos" else _lista(html)


def _vacia(html: str) -> str:
    return _texto(elemento(html, "[data-vacio]"))


def _elegida(html: str) -> str:
    """El folio de la factura del detalle."""
    return _texto(elemento(html, "#factura-elegida")).split(" · ")[0]


# En «Por ligar», cada quien ve las de los proveedores a los que la empresa les emitió pedido en
# una obra donde liga; el administrador, todas.


def test_en_por_ligar_cada_quien_ve_las_de_los_pedidos_emitidos_en_sus_obras(client, g):
    assert _pestana(client, g.lucia, g.alfa, "por_ligar") == ["A101"]
    assert _pestana(client, g.mateo, g.alfa, "por_ligar") == ["B202"]
    assert _pestana(client, g.elena, g.alfa, "por_ligar") == ["A101", "B202"]
    assert _pestana(client, g.irene, g.alfa, "por_ligar") == ["A101", "B202", "D404"]


def test_el_pedido_rechazado_no_cuenta_y_el_cancelado_despues_de_emitirse_si(client, g):
    # Aceros del Norte: rechazado en Torre Norte (Lucía), el ALF-2 cancelado en Casa Pino (Mateo).
    assert "B202" not in _pestana(client, g.lucia, g.alfa, "por_ligar")
    assert "B202" in _pestana(client, g.mateo, g.alfa, "por_ligar")  # control


def test_el_pedido_por_autorizar_no_cuenta_hasta_que_se_emite(client, g):
    # El de Papelería Centro en Torre Norte, donde liga Lucía, está por autorizar; el emitido, el
    # ALF-3, está en Plaza Oriente.
    assert "D404" not in _pestana(client, g.lucia, g.alfa, "por_ligar")

    Pedido.objects.filter(pk=g.pedidos["por autorizar"].pk).update(
        estado=EstadoDePedido.EMITIDO, numero=5, emitido_en=timezone.now()
    )

    assert _pestana(client, g.lucia, g.alfa, "por_ligar") == ["A101", "D404"]


def test_el_pedido_cancelado_sin_emitirse_no_cuenta(client, g):
    Pedido.objects.filter(pk=g.pedidos["por autorizar"].pk).update(estado=EstadoDePedido.CANCELADO)

    assert "D404" not in _pestana(client, g.lucia, g.alfa, "por_ligar")
    # Control: el ALF-2, cancelado después de emitirse, sí cuenta para Mateo.
    assert _pestana(client, g.mateo, g.alfa, "por_ligar") == ["B202"]


def test_el_pedido_cerrado_cuenta(client, g):
    assert _pestana(client, g.mateo, g.beta, "por_ligar") == ["C303"]


def test_en_otra_empresa_cuenta_su_propio_pedido_aunque_el_proveedor_sea_el_mismo(client, g):
    # Lucía ve las de Cementos del Valle a Alfa (el ALF-1, en Torre Norte), pero el pedido de Beta
    # a Cementos del Valle está en Casa Pino.
    html = _ver(client, g.lucia, g.beta)
    assert _lista(html) == []
    assert _vacia(html).startswith("Nada aquí.")
    assert _pestana(client, g.mateo, g.beta, "por_ligar") == ["C303"]  # control
    assert _pestana(client, g.lucia, g.alfa, "por_ligar") == ["A101"]  # control


def test_cuenta_la_obra_del_pedido_donde_ademas_ve_costos(client, g):
    # El único pedido de Alfa a Cementos del Valle está en Torre Norte, donde Mateo edita pedidos
    # pero no ve costos.
    assert "A101" not in _pestana(client, g.mateo, g.alfa, "por_ligar")
    assert "A101" in _pestana(client, g.elena, g.alfa, "por_ligar")  # control


def test_quien_liga_en_todas_las_obras_ve_tambien_las_de_las_obras_nuevas(client, g):
    assert _pestana(client, g.sofia, g.alfa, "por_ligar") == ["A101", "B202", "D404"]
    assert _pestana(client, g.elena, g.alfa, "por_ligar") == ["A101", "B202"]  # control


# Las otras tres pestañas siguen la misma regla.


def test_las_ligadas_siguen_la_misma_regla(client, g):
    assert _pestana(client, g.lucia, g.alfa, "ligadas") == ["A102"]
    assert _pestana(client, g.mateo, g.alfa, "ligadas") == []
    assert _pestana(client, g.elena, g.alfa, "ligadas") == ["A102"]
    assert _pestana(client, g.irene, g.alfa, "ligadas") == ["A102"]


def test_las_que_no_son_de_pedido_siguen_la_misma_regla(client, g):
    assert _pestana(client, g.lucia, g.alfa, "no_son_de_pedido") == []
    assert _pestana(client, g.mateo, g.alfa, "no_son_de_pedido") == ["B203"]
    assert _pestana(client, g.elena, g.alfa, "no_son_de_pedido") == ["B203"]
    assert _pestana(client, g.irene, g.alfa, "no_son_de_pedido") == ["B203"]


def test_los_egresos_y_complementos_de_pago_siguen_la_misma_regla(client, g):
    assert _pestana(client, g.lucia, g.alfa, "egresos_y_pagos") == ["E7"]
    assert _pestana(client, g.mateo, g.alfa, "egresos_y_pagos") == ["E8", "P9"]
    assert _pestana(client, g.elena, g.alfa, "egresos_y_pagos") == ["E7", "E8", "P9"]
    assert _pestana(client, g.irene, g.alfa, "egresos_y_pagos") == ["E7", "E8", "P9"]


def test_una_pestana_sin_nada_visible_dice_nada_aqui(client, g):
    html = _ver(client, g.lucia, g.alfa, pestana="no_son_de_pedido")
    assert _vacia(html) == "Nada aquí."
    assert _pestana(client, g.mateo, g.alfa, "no_son_de_pedido") == ["B203"]  # control


def test_quien_ve_la_marcada_ve_su_detalle_como_hoy(client, g):
    html = _ver(client, g.mateo, g.alfa, pestana="no_son_de_pedido", factura=g.c["B203"].pk)
    detalle = elemento(html, "[data-detalle]")
    assert _elegida(html) == "B203"
    assert _texto(elemento(detalle, "[data-dato=importe]")) == "$6,960.00"
    assert elementos(detalle, "[data-concepto]")
    assert _texto(elemento(detalle, "[data-regresar]")) == "Regresar a por ligar"


# El administrador ve todos; quien no liga en ninguna obra sigue sin abrir la bandeja.


def test_el_administrador_sin_rol_en_ninguna_obra_ve_todos_con_sus_importes(client, g):
    assert "D404" in _pestana(client, g.irene, g.alfa, "por_ligar")
    assert "D404" not in _pestana(client, g.lucia, g.alfa, "por_ligar")  # control
    html = _ver(client, g.irene, g.alfa, factura=g.c["D404"].pk)
    assert _elegida(html) == "D404"
    assert _texto(elemento(elemento(html, "[data-detalle]"), "[data-dato=importe]")) == "$4,640.00"


def test_quien_no_liga_en_ninguna_obra_no_abre_la_bandeja_ni_la_ve_en_su_menu(client, g):
    url = reverse(URL)
    for quien in (g.raul, g.diego):
        client.force_login(quien)
        assert client.get(url).status_code == 403
        assert f'href="{url}"' not in client.get(reverse("inicio")).text
    client.force_login(g.lucia)  # control
    assert client.get(url).status_code == 200
    assert _liga_del_menu(client.get(reverse("inicio")).text, url).startswith("Facturas")


# Los contadores cuentan solo lo que quien mira ve.


def _empresas(html: str) -> dict[str, str]:
    """El selector de empresa: el texto de cada una, con su cuenta, por su clave."""
    return {clave: _texto(elemento(html, f"[data-empresa={clave}]")) for clave in ("ALF", "BET")}


PESTANAS = ("pedidos_por_facturar", "por_ligar", "ligadas", "no_son_de_pedido", "egresos_y_pagos")


def _cuentas(html: str) -> list[str]:
    """La cuenta de cada pestaña, en su orden."""
    return [_texto(elemento(html, f"[data-pestana={p}]")).rsplit(" ", 1)[1] for p in PESTANAS]


def _menu(client, quien) -> str:
    client.force_login(quien)
    return _liga_del_menu(client.get(reverse("inicio")).text, reverse(URL))


def test_el_selector_de_empresas_cuenta_las_por_ligar_que_ve_cada_quien(client, g):
    esperadas = {
        g.lucia: ("Constructora Alfa 1", "Inmobiliaria Beta 0"),
        g.mateo: ("Constructora Alfa 1", "Inmobiliaria Beta 1"),
        g.elena: ("Constructora Alfa 2", "Inmobiliaria Beta 1"),
        g.irene: ("Constructora Alfa 3", "Inmobiliaria Beta 1"),
    }
    for quien, (alfa, beta) in esperadas.items():
        assert _empresas(_ver(client, quien, g.alfa)) == {"ALF": alfa, "BET": beta}, quien


def test_cada_pestana_cuenta_lo_que_ve_cada_quien(client, g):
    esperadas = {
        # Pedidos por facturar: el ALF-1, de Torre Norte, para quien liga ahí; el ALF-3, de Plaza
        # Oriente, solo para Irene. El ALF-2 de Casa Pino se canceló.
        g.lucia: ["1", "1", "1", "0", "1"],
        g.mateo: ["0", "1", "0", "1", "2"],
        g.elena: ["1", "2", "1", "1", "3"],
        g.irene: ["2", "3", "1", "1", "3"],
    }
    for quien, cuentas in esperadas.items():
        assert _cuentas(_ver(client, quien, g.alfa)) == cuentas, quien


def test_el_menu_cuenta_las_por_ligar_que_ve_cada_quien_de_las_dos_empresas(client, g):
    assert _menu(client, g.lucia) == "Facturas 1"
    assert _menu(client, g.mateo) == "Facturas 2"
    assert _menu(client, g.elena) == "Facturas 3"
    assert _menu(client, g.irene) == "Facturas 4"


def test_lo_que_llega_y_no_ve_no_le_cambia_ninguna_cuenta(client, g):
    _subir(g.irene, F505=_factura("F505", PAPELERIA, ALFA, "1500.00", "240.00", 5))

    assert _menu(client, g.lucia) == "Facturas 1"
    assert _menu(client, g.irene) == "Facturas 5"  # control
    assert _empresas(_ver(client, g.lucia, g.alfa))["ALF"] == "Constructora Alfa 1"


# Lo que quien pide no ve contesta «no encontrado» (404) y no cambia nada.


def _pide(client, quien, empresa, **pedido):
    client.force_login(quien)
    return client.get(reverse(URL), {"empresa": empresa.pk, **pedido})


def _envia(client, quien, accion: str, factura, **datos):
    """`quien` pulsa `accion` sobre `factura`; la respuesta, sin seguir la redirección."""
    client.force_login(quien)
    return client.post(reverse(f"compras:{accion}", args=[factura.pk]), datos)


def _mensaje(client, quien, accion: str, factura, **datos) -> str:
    """El mensaje con el que `quien` vuelve a la bandeja tras pulsar `accion`."""
    client.force_login(quien)
    url = reverse(f"compras:{accion}", args=[factura.pk])
    return _texto(elemento(client.post(url, datos, follow=True).text, "[data-mensajes]"))


def _situacion(factura) -> tuple:
    factura.refresh_from_db()
    return factura.situacion, factura.pedido


def test_abrir_el_detalle_de_una_que_no_ve_contesta_no_encontrado(client, g):
    assert _pide(client, g.lucia, g.alfa, factura=g.c["B202"].pk).status_code == 404
    html = _ver(client, g.mateo, g.alfa, factura=g.c["B202"].pk)  # control
    assert _elegida(html) == "B202"


def test_pedir_una_factura_que_no_hay_o_que_no_es_un_numero_contesta_no_encontrado(client, g):
    for pedida in ("999999", "abc"):
        assert _pide(client, g.lucia, g.alfa, factura=pedida).status_code == 404, pedida
    assert _elegida(_ver(client, g.lucia, g.alfa, factura=g.c["A101"].pk)) == "A101"  # control


def test_pedir_una_que_ve_pero_esta_en_otra_pestana_abre_la_primera_como_hoy(client, g):
    html = _ver(client, g.lucia, g.alfa, factura=g.c["A102"].pk)  # está en Ligadas
    assert _elegida(html) == "A101"


def test_marcar_una_que_no_ve_contesta_no_encontrado_y_no_la_marca(client, g):
    assert _envia(client, g.lucia, "marcar_factura", g.c["B202"]).status_code == 404
    assert _situacion(g.c["B202"]) == (SituacionDeLaFactura.POR_LIGAR, None)

    assert _mensaje(client, g.lucia, "marcar_factura", g.c["A101"]) == (
        "Marcaste la factura A101 como «no es de pedido»."
    )


def test_regresar_una_que_no_ve_contesta_no_encontrado_y_no_la_regresa(client, g):
    b203 = g.c["B203"]
    assert _envia(client, g.lucia, "regresar_factura", b203).status_code == 404
    assert _situacion(b203) == (SituacionDeLaFactura.NO_ES_DE_PEDIDO, None)

    assert _mensaje(client, g.mateo, "regresar_factura", b203) == (
        "Regresaste la factura B203 a por ligar."
    )
    assert _situacion(b203) == (SituacionDeLaFactura.POR_LIGAR, None)


def test_desligar_una_que_no_ve_contesta_no_encontrado_y_no_la_desliga(client, g):
    a102 = g.c["A102"]
    # Mateo liga en Casa Pino (el BET-1 es de ahí), pero no ve A102.
    respuesta = _envia(client, g.mateo, "desligar_factura", a102, pedido=g.pedidos["BET-1"].pk)
    assert respuesta.status_code == 404
    assert _situacion(a102) == (SituacionDeLaFactura.LIGADA, g.pedidos["ALF-1"])

    mensaje = _mensaje(client, g.lucia, "desligar_factura", a102, pedido=g.pedidos["ALF-1"].pk)
    assert mensaje.startswith("Desligaste A102: ")  # control
    assert _situacion(a102) == (SituacionDeLaFactura.POR_LIGAR, None)


def test_revisar_el_estatus_de_una_que_no_ve_contesta_no_encontrado_sin_preguntarle_al_sat(
    client, g, sat_en_memoria
):
    a101 = g.c["A101"]
    consultada, preguntas = a101.consultado_en, len(sat_en_memoria.expresiones)

    assert _envia(client, g.mateo, "revisar_estatus_de_la_factura", a101).status_code == 404

    a101.refresh_from_db()
    assert a101.consultado_en == consultada
    assert len(sat_en_memoria.expresiones) == preguntas
    mensaje = _mensaje(client, g.lucia, "revisar_estatus_de_la_factura", a101)  # control
    assert mensaje.startswith("Estatus de la factura A101 en el SAT:")
    assert len(sat_en_memoria.expresiones) == preguntas + 1


def _ligada_al_alf_4(g):
    """A102 pasa del ALF-1 al ALF-4: uno emitido de Alfa a Cementos del Valle en Casa Pino."""
    alf_4 = _pedido(g.irene, g.casa, g.cementos, g.alfa, 4, PRECIO)
    facturas.desligar(g.lucia, g.c["A102"], g.pedidos["ALF-1"])
    facturas.ligar(g.mateo, g.c["A102"], alf_4)
    return alf_4


def test_desligar_una_que_ve_ligada_a_un_pedido_de_otra_obra_no_la_desliga(client, g):
    alf_4 = _ligada_al_alf_4(g)
    a102 = g.c["A102"]

    # Lucía la ve por el ALF-1, de Torre Norte, pero no liga en Casa Pino: desde la pantalla del
    # ALF-1, donde sí liga, ya no está ligada a ese pedido (sin nombrar el otro), y la del ALF-4
    # no la abre.
    mensaje = _mensaje(client, g.lucia, "desligar_factura", a102, pedido=g.pedidos["ALF-1"].pk)
    assert mensaje == "La factura A102 ya no está ligada a este pedido."
    assert _envia(client, g.lucia, "desligar_factura", a102, pedido=alf_4.pk).status_code == 404
    assert _situacion(a102) == (SituacionDeLaFactura.LIGADA, alf_4)
    mensaje = _mensaje(client, g.mateo, "desligar_factura", a102, pedido=alf_4.pk)  # control
    assert mensaje.startswith("Desligaste A102: ")


def test_quien_no_abre_la_bandeja_sigue_sin_poder_marcar(client, g):
    assert _envia(client, g.raul, "marcar_factura", g.c["A101"]).status_code == 403
    assert _situacion(g.c["A101"]) == (SituacionDeLaFactura.POR_LIGAR, None)


# «Siguiente», «Saltar» y la que abre el detalle recorren solo las que quien mira ve.


def _tras(client, quien, accion: str, factura, **datos) -> str:
    """La bandeja a la que vuelve `quien` tras pulsar `accion` sobre `factura`."""
    client.force_login(quien)
    url = reverse(f"compras:{accion}", args=[factura.pk])
    return client.post(url, datos, follow=True).text


def _saltar(g, html: str) -> str:
    """El folio de la factura a la que lleva «Saltar»."""
    (pk,) = re.findall(r"factura=(\d+)", elemento(html, "[data-saltar]"))
    return Comprobante.objects.get(pk=pk).folio_mostrado


def test_tras_marcar_sigue_la_siguiente_que_ve(client, g):
    assert _elegida(_tras(client, g.elena, "marcar_factura", g.c["A101"])) == "B202"


def test_tras_marcar_la_ultima_que_ve_vuelve_a_la_primera(client, g):
    assert _elegida(_tras(client, g.elena, "marcar_factura", g.c["B202"])) == "A101"


def test_saltar_recorre_las_que_ve_el_administrador(client, g):
    b202, d404 = g.c["B202"], g.c["D404"]
    assert _saltar(g, _ver(client, g.irene, g.alfa, factura=b202.pk)) == "D404"
    assert _saltar(g, _ver(client, g.irene, g.alfa, factura=d404.pk)) == "A101"


def test_tras_marcar_quien_ve_mas_sigue_a_una_que_otro_no_ve(client, g):
    assert _elegida(_tras(client, g.sofia, "marcar_factura", g.c["B202"])) == "D404"


def test_tras_marcar_quien_no_ve_la_siguiente_vuelve_a_la_primera_que_ve(client, g):
    # Control de la anterior: Elena no ve D404.
    assert _elegida(_tras(client, g.elena, "marcar_factura", g.c["B202"])) == "A101"


def test_sin_elegir_abre_la_primera_que_ve_y_sin_otra_no_hay_saltar(client, g):
    html = _ver(client, g.lucia, g.alfa)
    assert _elegida(html) == "A101"
    assert not elementos(html, "[data-saltar]")
    # Control: el administrador, en la misma, sí tiene «Saltar».
    assert _saltar(g, _ver(client, g.irene, g.alfa, factura=g.c["A101"].pk)) == "B202"


def test_ligada_la_unica_que_ve_su_lista_queda_vacia(client, g):
    facturas.ligar(g.lucia, g.c["A101"], g.pedidos["ALF-1"])
    html = _ver(client, g.lucia, g.alfa, pestana="por_ligar")

    assert _vacia(html) == (
        "Nada aquí. Todas las facturas de esta empresa que ves están ligadas o marcadas."
    )
    assert "Todas las facturas de esta empresa están ligadas o marcadas." not in html
    assert _lista(html) == []
    assert not elementos(html, "[data-detalle]")
    assert "B202" not in html and "D404" not in html


def test_marcada_la_unica_que_ve_su_lista_dice_nada_aqui(client, g):
    html = _tras(client, g.mateo, "marcar_factura", g.c["B202"])
    assert _vacia(html).startswith("Nada aquí.")
    assert _lista(html) == []


# Las facturas que relaciona un egreso o un complemento de pago: la que quien mira no ve, solo con
# su UUID.


def _relaciona(html: str, folio: str) -> list[str]:
    """Lo que dice cada factura que relaciona el egreso o el complemento de pago `folio`."""
    (renglon,) = [
        r for r in elementos(html, "[data-egreso-o-pago]") if _egresos_y_pagos(r) == [folio]
    ]
    celda = elemento(renglon, "[data-relaciona]")
    return [_texto(r) for r in elementos(celda, "[data-relacionada]")]


def _renglon(html: str, folio: str) -> str:
    (renglon,) = [
        r for r in elementos(html, "[data-egreso-o-pago]") if _egresos_y_pagos(r) == [folio]
    ]
    return _texto(renglon)


SIN_SUBIR_TEXTO = f"sin subir: {_uuid(SIN_SUBIR)}"


def test_el_egreso_nombra_por_su_folio_las_que_ve_y_por_su_uuid_las_que_no(client, g):
    html = _ver(client, g.irene, g.alfa, pestana="egresos_y_pagos")
    assert _relaciona(html, "E7") == ["A102", "B202", SIN_SUBIR_TEXTO]

    html = _ver(client, g.lucia, g.alfa, pestana="egresos_y_pagos")
    assert _relaciona(html, "E7") == ["A102", _uuid(202), SIN_SUBIR_TEXTO]
    assert "B202" not in _renglon(html, "E7")


def test_otro_egreso_con_las_que_ve_cada_quien(client, g):
    html = _ver(client, g.mateo, g.alfa, pestana="egresos_y_pagos")
    assert _relaciona(html, "E8") == ["B202", _uuid(101)]
    assert "A101" not in _renglon(html, "E8")

    html = _ver(client, g.elena, g.alfa, pestana="egresos_y_pagos")
    assert _relaciona(html, "E8") == ["B202", "A101"]


def test_el_complemento_de_pago_nombra_por_su_folio_las_que_ve_y_por_su_uuid_las_que_no(client, g):
    html = _ver(client, g.mateo, g.alfa, pestana="egresos_y_pagos")
    assert _relaciona(html, "P9") == ["B203", _uuid(102)]
    assert "A102" not in _renglon(html, "P9")

    html = _ver(client, g.irene, g.alfa, pestana="egresos_y_pagos")
    assert _relaciona(html, "P9") == ["B203", "A102"]


# «En el cuadre»: de qué pedido resta un egreso lo lee quien abre los pedidos de su obra.


def _en_el_cuadre(client, quien, g, folio: str) -> str:
    html = _ver(client, quien, g.alfa, pestana="egresos_y_pagos")
    (renglon,) = [
        r for r in elementos(html, "[data-egreso-o-pago]") if _egresos_y_pagos(r) == [folio]
    ]
    return _texto(elemento(renglon, "[data-en-el-cuadre]"))


def test_el_egreso_de_un_pedido_de_otra_obra_no_dice_cual_ni_si_le_resta(client, g):
    # E6 acredita la A102, que pasa al ALF-4, de Casa Pino. Lucía los ve por el ALF-1.
    e6 = _subir(g.irene, E6=_egreso("E6", CEMENTOS, ALFA, "300.00", "48.00", 6, (102,)))["E6"]
    _pedido(g.irene, g.casa, g.cementos, g.alfa, 5, PRECIO)  # por él, Mateo también ve E6
    # Mateo, en Torre Norte, edita pedidos sin ver costos: abre el ALF-1.
    for quien in (g.lucia, g.mateo):
        assert _en_el_cuadre(client, quien, g, "E6") == "Resta del pedido ALF-1"
    _ligada_al_alf_4(g)

    assert _en_el_cuadre(client, g.lucia, g, "E6") == "De un pedido de otra obra"
    # Control: Mateo, que liga en Casa Pino, e Irene, que abre todos en «Pedidos por facturar».
    for quien in (g.mateo, g.irene):
        assert _en_el_cuadre(client, quien, g, "E6") == "Resta del pedido ALF-4"
    # E7, que también acredita una sin ligar, no es de ningún pedido: se dice como a todos.
    assert _en_el_cuadre(client, g.lucia, g, "E7") == "No resta de ningún pedido"

    Comprobante.objects.filter(pk=e6.pk).update(estado=estatus.CANCELADO)

    assert _en_el_cuadre(client, g.lucia, g, "E6") == "De un pedido de otra obra"
    assert _en_el_cuadre(client, g.mateo, g, "E6") == (  # control
        "Del pedido ALF-4 · no resta: está cancelado"
    )


# Los pedidos que se proponen siguen siendo los de las obras donde liga quien mira.


def _propuestos(html: str) -> list[str]:
    detalle = elemento(html, "[data-detalle]")
    return [_texto(p).split(" ")[0] for p in elementos(detalle, "[data-propuesto]")]


def test_se_proponen_solo_los_pedidos_de_las_obras_donde_liga(client, g):
    _pedido(g.irene, g.casa, g.cementos, g.alfa, 4, PRECIO)  # el ALF-4, en Casa Pino

    html = _ver(client, g.lucia, g.alfa, factura=g.c["A101"].pk)
    assert _propuestos(html) == ["ALF-1"]
    assert _texto(elemento(html, "[data-otros-pedidos]")) == (
        "Hay 1 pedido más de este proveedor en obras que no ves."
    )

    html = _ver(client, g.elena, g.alfa, factura=g.c["A101"].pk)
    assert sorted(_propuestos(html)) == ["ALF-1", "ALF-4"]
    assert not elementos(html, "[data-otros-pedidos]")


def test_de_la_ligada_a_un_pedido_de_otra_obra_no_ve_el_pedido_ni_su_obra(client, g):
    _ligada_al_alf_4(g)

    html = _ver(client, g.lucia, g.alfa, pestana="ligadas", factura=g.c["A102"].pk)
    detalle = elemento(html, "[data-detalle]")
    assert _texto(elemento(detalle, "[data-ligada]")).startswith("Ligada a un pedido de otra obra")
    assert "ALF-4" not in detalle and "Casa Pino" not in detalle
    assert not elementos(detalle, "[data-a-la-pantalla]")

    html = _ver(client, g.mateo, g.alfa, pestana="ligadas", factura=g.c["A102"].pk)  # control
    detalle = elemento(html, "[data-detalle]")
    assert _texto(elemento(detalle, "[data-ligada]")).startswith(
        "Ligada al pedido ALF-4 · Casa Pino"
    )
    assert elementos(detalle, "[data-a-la-pantalla]")
    assert not elementos(detalle, "[data-desligar]")  # Desligar vive en la pantalla del pedido


def test_un_pedido_cancelado_no_se_propone_ni_se_cuenta(client, g):
    # Mateo ve B202 por el ALF-2, cancelado después de emitirse.
    html = _ver(client, g.mateo, g.alfa, factura=g.c["B202"].pk)
    detalle = _texto(elemento(html, "[data-detalle]"))
    assert "Sin pedidos de este proveedor en tus obras." in detalle
    assert not elementos(html, "[data-otros-pedidos]")


# El encabezado dice la última corrida del script: la última vez que usó el token vigente.


def _corrida(client, quien, empresa) -> str:
    return _texto(elemento(_ver(client, quien, empresa), "[data-ultima-corrida]"))


def _usado(cuando: datetime.datetime) -> None:
    TokenDelScript.objects.update(usado_en=cuando)


def _utc(dia: int, hora: int, minuto: int) -> datetime.datetime:
    return datetime.datetime(2026, 11, dia, hora, minuto, tzinfo=datetime.UTC)


NO_LO_HA_USADO = "El script no ha usado el token vigente"


def test_dice_la_ultima_vez_que_el_script_uso_el_token_vigente_igual_para_todos(client, g):
    token_del_script.generar(g.irene)
    _usado(_utc(8, 5, 30))  # en la hora de la app (UTC-6), el 7 a las 23:30

    for quien in (g.lucia, g.mateo, g.irene):
        assert _corrida(client, quien, g.alfa) == "Última corrida del script: 7 Nov 2026, 23:30"


def test_la_ultima_corrida_en_el_borde_de_la_medianoche(client, g):
    token_del_script.generar(g.irene)
    _usado(_utc(8, 5, 59))
    assert _corrida(client, g.lucia, g.alfa) == "Última corrida del script: 7 Nov 2026, 23:59"
    _usado(_utc(8, 6, 0))
    assert _corrida(client, g.lucia, g.alfa) == "Última corrida del script: 8 Nov 2026, 00:00"


def test_sin_token_vigente_o_sin_usarlo_dice_que_el_script_no_lo_ha_usado(client, g):
    assert _corrida(client, g.lucia, g.alfa) == NO_LO_HA_USADO  # nunca se generó

    token_del_script.generar(g.irene)
    assert _corrida(client, g.lucia, g.alfa) == NO_LO_HA_USADO  # generado y nunca usado

    _usado(_utc(8, 5, 30))
    token_del_script.revocar(g.irene)
    assert _corrida(client, g.lucia, g.alfa) == NO_LO_HA_USADO  # revocado


def test_al_regenerar_el_token_el_uso_del_anterior_no_cuenta(client, g):
    token_del_script.generar(g.irene)
    _usado(_utc(7, 18, 0))
    assert _corrida(client, g.irene, g.alfa).startswith("Última corrida del script:")  # control

    token_del_script.generar(g.irene)

    assert _corrida(client, g.irene, g.alfa) == NO_LO_HA_USADO


def test_la_subida_a_mano_no_cambia_la_ultima_corrida(client, g, monkeypatch):
    token_del_script.generar(g.irene)
    _usado(_utc(8, 5, 30))

    client.force_login(g.irene)
    with monkeypatch.context() as parche:
        parche.setattr(timezone, "now", lambda: _utc(9, 18, 0))
        archivo = _factura("F505", PAPELERIA, ALFA, "1500.00", "240.00", 5)
        respuesta = client.post(
            reverse("compras:subir_facturas"),
            {"xml": [SimpleUploadedFile("F505.xml", archivo, content_type="text/xml")]},
        )
    assert respuesta.status_code == 200
    assert Comprobante.objects.filter(uuid=_uuid(505).upper()).exists()

    for quien in (g.lucia, g.irene):
        assert _corrida(client, quien, g.alfa) == "Última corrida del script: 7 Nov 2026, 23:30"


def _por_el_script(token: str, *archivos: tuple[str, bytes]):
    script = Client(enforce_csrf_checks=True)
    datos = {"xml": [SimpleUploadedFile(n, c, content_type="text/xml") for n, c in archivos]}
    return script.post(
        reverse("compras:entrada_del_script"),
        datos,
        headers={"Authorization": f"Bearer {token}"},
    )


def test_la_corrida_del_script_es_la_misma_para_todos_y_no_dice_que_llego(client, g, monkeypatch):
    token = token_del_script.generar(g.irene)
    _usado(_utc(8, 5, 30))

    with monkeypatch.context() as parche:
        parche.setattr(timezone, "now", lambda: _utc(10, 5, 30))
        archivo = _factura("F505", PAPELERIA, ALFA, "1500.00", "240.00", 5)
        assert _por_el_script(token, ("F505.xml", archivo)).status_code == 200

    # Lo que subió solo lo ve Irene.
    assert "F505" in _pestana(client, g.irene, g.alfa, "por_ligar")
    assert "F505" not in _pestana(client, g.lucia, g.alfa, "por_ligar")
    for quien in (g.lucia, g.irene):
        assert _corrida(client, quien, g.alfa) == "Última corrida del script: 9 Nov 2026, 23:30"


def test_una_subida_con_el_token_anterior_no_cambia_la_ultima_corrida(client, g):
    anterior = token_del_script.generar(g.irene)
    token_del_script.generar(g.irene)
    _usado(_utc(8, 5, 30))

    archivo = _factura("F505", PAPELERIA, ALFA, "1500.00", "240.00", 5)
    assert _por_el_script(anterior, ("F505.xml", archivo)).status_code == 401

    assert _corrida(client, g.lucia, g.alfa) == "Última corrida del script: 7 Nov 2026, 23:30"


def test_la_bandeja_ya_no_dice_la_ultima_subida(client, g):
    html = _ver(client, g.irene, g.alfa)
    assert _texto(elemento(html, "[data-ultima-corrida]")) == NO_LO_HA_USADO  # control
    assert "Última subida" not in html
    assert "Aún no se ha subido ninguna factura" not in html
