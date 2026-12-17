"""El filtro por proveedor de la bandeja de facturas (ticket #122): junto al selector de empresa, el
de proveedor lista a los que tienen comprobantes que quien mira ve en la empresa elegida, por
nombre y con cuántas facturas esperan que alguien las ligue. Elegir uno deja en las cinco
pestañas solo lo suyo, y los contadores de las pestañas y de las empresas lo siguen; el del menú,
no. El filtro viaja con las ligas de la bandeja y con lo que contestan sus acciones, y uno que
quien mira no puede ver en esa empresa vale como «Todos».

Los datos son los comunes del ticket (`g`): dos empresas, dos obras y cinco proveedores validados,
dados de alta en un orden que no es el de sus nombres ni el de sus RFC. Lucía liga en Torre Norte,
Mateo en Casa Pino, e Irene es la administradora, sin rol en ninguna obra.
"""

import re
from html import unescape
from types import SimpleNamespace

import pytest
from django.urls import reverse

from cfdi import estatus
from cfdi.memoria import CANCELADO
from compras import empresas, facturas
from compras.models import CfdiRelacionado, Comprobante
from compras.tests.cfdis import factura_por, uuid_de_la_factura
from compras.tests.test_bandeja_de_facturas import _liga_del_menu, _texto
from compras.tests.test_la_bandeja_de_cada_quien import (
    _cambiado,
    _egreso,
    _entre,
    _pago,
    _uuid,
    _validado,
)
from compras.tests.test_ligar_facturas import _pedido
from cuentas.acciones import Accion
from obras.tests.utiles import con_rol, crear_administrador, crear_obra, crear_usuario
from tests.elementos import elemento, elementos
from tests.recargar_al_elegir import MARCA, BotonDelSelector, botones_del_selector, carga_el_script

pytestmark = pytest.mark.django_db

URL = "compras:facturas"
ALFA, BETA = "CAL100101AB1", "IBE110202CD2"
PAPELERIA, CEMENTOS, MADERAS = "PCE140505IJ5", "CVA120303EF3", "MSU170808PQ8"
LADRILLERA, ACEROS = "ALB150606KL6", "ANO130404GH4"
PRECIO = "8620.69"  # sin IVA: con 16 % de IVA, un pedido de $10,000.00
LIGA = (Accion.EDITAR_PEDIDOS, Accion.VER_COSTOS)
PESTANAS = ("pedidos_por_facturar", "por_ligar", "ligadas", "no_son_de_pedido", "egresos_y_pagos")


def _factura(
    folio: str, emisor: str, subtotal: str, iva: str, dia: int, receptor=ALFA, sustituye=None
) -> bytes:
    """La factura `folio` («A101»: serie A, folio 101) de `emisor` a `receptor`, del `dia` de
    noviembre de 2026, con un importe con IVA de `subtotal` + `iva`; con `sustituye`, la que
    sustituye a la factura de ese número."""
    numero = int(folio[1:])
    relaciona = (("04", _uuid(sustituye)),) if sustituye else ()
    return _cambiado(
        factura_por(
            numero, subtotal, iva, fecha=f"2026-11-{dia:02d}T10:00:00", relaciona=relaciona
        ),
        {
            uuid_de_la_factura(numero).lower(): _uuid(numero),
            'Serie="A"': f'Serie="{folio[0]}"',
            **_entre(emisor, receptor),
        },
    )


def _subir(quien, **contenidos: bytes) -> dict[str, Comprobante]:
    """Sube los XML y devuelve sus comprobantes por folio: todos nuevos."""
    resultados = facturas.subir(quien, [(f"{folio}.xml", c) for folio, c in contenidos.items()])
    assert {r.que_paso for r in resultados} == {facturas.QuePaso.NUEVA}, resultados
    return {folio: r.comprobante for folio, r in zip(contenidos, resultados, strict=True)}


@pytest.fixture
def g(archivos_en_memoria, sat_en_memoria):
    irene = crear_administrador("irene")
    alfa = empresas.dar_de_alta(irene, "Constructora Alfa", clave="ALF", rfc=ALFA)
    beta = empresas.dar_de_alta(irene, "Inmobiliaria Beta", clave="BET", rfc=BETA)
    torre, casa = crear_obra("Torre Norte"), crear_obra("Casa Pino")
    papeleria = _validado(irene, "Papelería Centro", PAPELERIA)
    cementos = _validado(irene, "Cementos del Valle", CEMENTOS)
    maderas = _validado(irene, "Maderas del Sur", MADERAS)
    ladrillera = _validado(irene, "Ladrillera del Bajío", LADRILLERA)
    aceros = _validado(irene, "Aceros del Norte", ACEROS)
    pedidos = {
        "ALF-1": _pedido(irene, torre, cementos, alfa, 1, PRECIO),
        "ALF-2": _pedido(irene, torre, aceros, alfa, 2, "3000.00"),
        "ALF-3": _pedido(irene, torre, papeleria, alfa, 3, "400.00"),
        "ALF-4": _pedido(irene, torre, maderas, alfa, 4, "700.00"),
        "ALF-5": _pedido(irene, casa, ladrillera, alfa, 5, "5000.00"),
        "BET-1": _pedido(irene, torre, cementos, beta, 1, "4000.00"),
    }
    lucia = con_rol(irene, crear_usuario("lucia"), torre, *LIGA)
    mateo = con_rol(irene, crear_usuario("mateo"), casa, *LIGA)
    sat_en_memoria.responder(_uuid(104), CANCELADO)
    c = _subir(
        irene,
        A101=_factura("A101", CEMENTOS, "1000.00", "160.00", 2),
        A102=_factura("A102", CEMENTOS, "5000.00", "800.00", 2),
        A104=_factura("A104", CEMENTOS, "1500.00", "240.00", 3),
        A105=_factura("A105", CEMENTOS, "1750.00", "280.00", 4),
        A106=_factura("A106", CEMENTOS, "1750.00", "280.00", 6, sustituye=105),
        E7=_egreso("E7", CEMENTOS, ALFA, "500.00", "80.00", 7, (101,)),
        B202=_factura("B202", ACEROS, "2000.00", "320.00", 5),
        B203=_factura("B203", ACEROS, "6000.00", "960.00", 5),
        E8=_egreso("E8", ACEROS, ALFA, "600.00", "96.00", 8, (202,)),
        P9=_pago("P9", ACEROS, ALFA, (202, 203)),
        E4=_egreso("E4", PAPELERIA, ALFA, "250.00", "40.00", 9, (404,)),
        L1=_factura("L1", LADRILLERA, "3000.00", "480.00", 3),
        C303=_factura("C303", CEMENTOS, "3000.00", "480.00", 7, receptor=BETA),
    )
    facturas.ligar(lucia, c["A102"], pedidos["ALF-1"])
    facturas.marcar(lucia, c["B203"])
    return SimpleNamespace(
        irene=irene,
        lucia=lucia,
        mateo=mateo,
        alfa=alfa,
        beta=beta,
        papeleria=papeleria,
        cementos=cementos,
        maderas=maderas,
        ladrillera=ladrillera,
        aceros=aceros,
        pedidos=pedidos,
        c=c,
    )


def _ver(client, quien, empresa=None, proveedor=None, **pedido) -> str:
    """La bandeja de `empresa` (sin ella, la que abre sola) como la ve `quien`, con el filtro de
    `proveedor` (un proveedor o lo que traiga la dirección), en «Por ligar» si no pide otra
    pestaña; 200."""
    client.force_login(quien)
    pedido.setdefault("pestana", "por_ligar")
    if empresa is not None:
        pedido["empresa"] = empresa.pk
    if proveedor is not None:
        pedido["proveedor"] = getattr(proveedor, "pk", proveedor)
    respuesta = client.get(reverse(URL), pedido)
    assert respuesta.status_code == 200
    return respuesta.text


def _abrir(client, fragmento: str) -> str:
    """Sigue la primera liga de `fragmento`; la página, 200."""
    href = unescape(re.search(r'href="([^"]+)"', fragmento).group(1))
    respuesta = client.get(reverse(URL) + href if href.startswith("?") else href)
    assert respuesta.status_code == 200
    return respuesta.text


def _filtro(html: str) -> str:
    return elemento(html, "[data-filtro-de-proveedor]")


def _opciones(html: str) -> list[str]:
    """El texto de cada opción del selector de proveedor, en su orden."""
    return [_texto(o) for o in elementos(_filtro(html), "[data-opcion]")]


def _elegido(html: str) -> str:
    """El texto de la opción elegida del selector de proveedor: debe haber una sola."""
    (elegida,) = [
        o for o in elementos(_filtro(html), "[data-opcion]") if " selected" in o.split(">")[0]
    ]
    return _texto(elegida)


def _elige(client, html: str, proveedor) -> str:
    """Elige `proveedor` en el selector: envía su formulario, con sus campos ocultos."""
    filtro = _filtro(html)
    datos = dict(re.findall(r'<input type="hidden" name="([^"]+)" value="([^"]*)"', filtro))
    respuesta = client.get(reverse(URL), {**datos, "proveedor": proveedor.pk})
    assert respuesta.status_code == 200
    return respuesta.text


def _lista(html: str) -> list[str]:
    """El folio de cada factura de la lista de la pestaña, en su orden; ninguno sin lista."""
    return [
        _texto(elemento(f, "[data-folio]"))
        for lista in elementos(html, "[data-lista]")
        for f in elementos(lista, "[data-factura]")
    ]


def _pedidos_por_facturar(html: str) -> list[str]:
    """El folio de cada pedido de la pestaña «Pedidos por facturar», en su orden."""
    return [
        folio
        for tabla in elementos(html, "[data-pedidos-por-facturar]")
        for folio in re.findall(r'data-pedido-por-facturar="([^"]+)"', tabla)
    ]


def _egresos_y_pagos(html: str) -> list[str]:
    return [_texto(elemento(r, "[data-folio]")) for r in elementos(html, "[data-egreso-o-pago]")]


def _vacia(html: str) -> str:
    return _texto(elemento(html, "[data-vacio]"))


def _elegida(html: str) -> str:
    """El folio de la factura del detalle."""
    return _texto(elemento(elemento(html, "[data-detalle]"), "#factura-elegida")).split(" · ")[0]


def _pestana_actual(html: str) -> str:
    (actual,) = [p for p in PESTANAS if "aria-current" in elemento(html, f"[data-pestana={p}]")]
    return actual


def _empresa_actual(html: str) -> str:
    (actual,) = [
        c for c in ("ALF", "BET") if "aria-current" in elemento(html, f"[data-empresa={c}]")
    ]
    return actual


def _cuentas(html: str) -> list[str]:
    """La cuenta de cada pestaña, en su orden."""
    return [_texto(elemento(html, f"[data-pestana={p}]")).rsplit(" ", 1)[1] for p in PESTANAS]


def _empresas(html: str) -> dict[str, str]:
    """La cuenta de cada empresa del selector, por su clave."""
    return {
        c: _texto(elemento(html, f"[data-empresa={c}]")).rsplit(" ", 1)[1] for c in ("ALF", "BET")
    }


def _menu(client, quien) -> str:
    client.force_login(quien)
    return _liga_del_menu(client.get(reverse("inicio")).text, reverse(URL))


def _tras(client, quien, accion: str, factura, **datos) -> str:
    """La bandeja a la que vuelve `quien` tras pulsar `accion` sobre `factura`, con su mensaje."""
    client.force_login(quien)
    url = reverse(f"compras:{accion}", args=[factura.pk])
    respuesta = client.post(url, datos, follow=True)
    assert respuesta.redirect_chain and respuesta.status_code == 200
    return respuesta.text


def _mensaje(html: str) -> str:
    return _texto(elemento(html, "[data-mensajes]"))


# El selector: los proveedores con comprobantes que quien mira ve en la empresa elegida.

TODOS = "Todos"


def test_el_selector_de_lucia_en_alfa_lista_sus_proveedores_por_nombre_con_sus_por_ligar(client, g):
    html = _ver(client, g.lucia, g.alfa)

    # Ni el orden de alta ni el de los RFC: el de los nombres. Sin Maderas del Sur (solo tiene un
    # pedido) ni Ladrillera del Bajío (su único pedido está en Casa Pino, donde Lucía no liga).
    assert _opciones(html) == [
        TODOS,
        "Aceros del Norte · 1 por ligar",
        "Cementos del Valle · 2 por ligar",
        "Papelería Centro · 0 por ligar",
    ]
    assert _texto(elemento(_filtro(html), "[data-etiqueta-del-filtro]")) == "Proveedor"


def test_la_cuenta_del_selector_no_cuenta_la_cancelada_ni_la_sustituida(client, g):
    def de_cementos() -> str:
        return _opciones(_ver(client, g.lucia, g.alfa))[2]

    # A101, A104, A105 y A106 están por ligar; A104 está cancelada y A105, sustituida por A106.
    assert de_cementos() == "Cementos del Valle · 2 por ligar"
    Comprobante.objects.filter(pk=g.c["A104"].pk).update(estado=estatus.VIGENTE)
    assert de_cementos() == "Cementos del Valle · 3 por ligar"
    CfdiRelacionado.objects.filter(comprobante=g.c["A106"]).delete()  # A106 ya no sustituye
    assert de_cementos() == "Cementos del Valle · 4 por ligar"


def test_mateo_en_alfa_solo_ve_a_la_ladrillera(client, g):
    assert _opciones(_ver(client, g.mateo, g.alfa)) == [TODOS, "Ladrillera del Bajío · 1 por ligar"]


def test_la_administradora_ve_a_todos_los_que_tienen_comprobantes_en_alfa(client, g):
    assert _opciones(_ver(client, g.irene, g.alfa)) == [
        TODOS,
        "Aceros del Norte · 1 por ligar",
        "Cementos del Valle · 2 por ligar",
        "Ladrillera del Bajío · 1 por ligar",
        "Papelería Centro · 0 por ligar",
    ]


def test_el_selector_es_de_la_empresa_elegida(client, g):
    assert _opciones(_ver(client, g.lucia, g.beta)) == [TODOS, "Cementos del Valle · 1 por ligar"]


def test_sin_elegir_proveedor_el_elegido_es_todos(client, g):
    assert _elegido(_ver(client, g.lucia, g.alfa)) == TODOS
    # Control: con uno elegido, el elegido es ese.
    assert _elegido(_ver(client, g.lucia, g.alfa, g.cementos)) == "Cementos del Valle · 2 por ligar"


def test_el_selector_recarga_al_elegir_y_sin_javascript_lleva_ver(client, g):
    html = _ver(client, g.lucia, g.alfa, pestana="ligadas")

    assert elemento(html, f"[{MARCA}]") == _filtro(html)
    assert botones_del_selector(html) == [BotonDelSelector("Ver", "submit", [])]
    assert carga_el_script(html)


# El filtro vale en las cinco pestañas.


def _pestanas(client, quien, empresa, proveedor=None) -> dict[str, list[str] | str]:
    """Lo que `quien` ve en cada pestaña: los folios; en una de facturas o de pedidos sin
    ninguno, «Nada aquí.», que es como empieza su aviso."""
    vistas = {}
    for clave in PESTANAS:
        html = _ver(client, quien, empresa, proveedor, pestana=clave)
        if clave == "egresos_y_pagos":
            vistas[clave] = _egresos_y_pagos(html)
        elif clave == "pedidos_por_facturar":
            vistas[clave] = _pedidos_por_facturar(html) or _vacia(html)
        elif folios := _lista(html):
            vistas[clave] = folios
        else:
            vistas[clave] = _vacia(html)[: len("Nada aquí.")]
    return vistas


def test_con_cementos_del_valle_cada_pestana_solo_trae_lo_suyo(client, g):
    assert _pestanas(client, g.lucia, g.alfa, g.cementos) == {
        "pedidos_por_facturar": ["ALF-1"],
        "por_ligar": ["A101", "A104", "A105", "A106"],
        "ligadas": ["A102"],
        "no_son_de_pedido": "Nada aquí.",
        "egresos_y_pagos": ["E7"],
    }


def test_con_aceros_del_norte_cada_pestana_solo_trae_lo_suyo(client, g):
    assert _pestanas(client, g.lucia, g.alfa, g.aceros) == {
        "pedidos_por_facturar": ["ALF-2"],
        "por_ligar": ["B202"],
        "ligadas": "Nada aquí.",
        "no_son_de_pedido": ["B203"],
        "egresos_y_pagos": ["E8", "P9"],
    }


def test_con_papeleria_centro_sale_su_egreso_aunque_no_tenga_facturas(client, g):
    vistas = _pestanas(client, g.lucia, g.alfa, g.papeleria)
    assert vistas["pedidos_por_facturar"] == "Nada aquí."
    assert vistas["por_ligar"] == "Nada aquí."
    assert vistas["egresos_y_pagos"] == ["E4"]
    # El aviso de la lista vacía habla del proveedor elegido, no de toda la empresa.
    assert _vacia(_ver(client, g.lucia, g.alfa, g.papeleria)) == (
        "Nada aquí. Todas las facturas de Papelería Centro en esta empresa que ves están ligadas"
        " o marcadas."
    )


def test_sin_filtro_lucia_ve_todas_las_por_ligar_por_fecha(client, g):
    assert _lista(_ver(client, g.lucia, g.alfa)) == ["A101", "A104", "A105", "B202", "A106"]


# Los contadores de las pestañas y los de las empresas siguen el filtro; el del menú, no.


def test_los_contadores_de_las_pestanas_siguen_el_filtro(client, g):
    esperadas = {
        None: ["2", "5", "1", "1", "4"],
        g.cementos: ["1", "4", "1", "0", "1"],
        g.aceros: ["1", "1", "0", "1", "2"],
        g.papeleria: ["0", "0", "0", "0", "1"],
    }
    for proveedor, cuentas in esperadas.items():
        assert _cuentas(_ver(client, g.lucia, g.alfa, proveedor)) == cuentas, proveedor


def test_los_contadores_de_las_empresas_siguen_el_filtro(client, g):
    esperadas = {
        None: {"ALF": "3", "BET": "1"},
        g.cementos: {"ALF": "2", "BET": "1"},
        g.aceros: {"ALF": "1", "BET": "0"},
        g.papeleria: {"ALF": "0", "BET": "0"},
    }
    for proveedor, cuentas in esperadas.items():
        assert _empresas(_ver(client, g.lucia, g.alfa, proveedor)) == cuentas, proveedor


def test_el_menu_no_sigue_el_filtro(client, g):
    for proveedor in (None, g.cementos, g.aceros, g.papeleria):
        _ver(client, g.lucia, g.alfa, proveedor)
        assert _menu(client, g.lucia) == "Facturas 4", proveedor


# El filtro se conserva al moverse por la bandeja y tras cada acción.


def test_al_cambiar_de_pestana_y_al_abrir_una_factura_el_filtro_se_queda(client, g):
    html = _ver(client, g.lucia, g.alfa, g.cementos)

    ligadas = _abrir(client, elemento(html, "[data-pestana=ligadas]"))
    assert _lista(ligadas) == ["A102"]
    assert _elegido(ligadas) == "Cementos del Valle · 2 por ligar"

    (a106,) = [
        f
        for f in elementos(elemento(html, "[data-lista]"), "[data-factura]")
        if _texto(elemento(f, "[data-folio]")) == "A106"
    ]
    detalle = _abrir(client, a106)
    assert _elegida(detalle) == "A106"
    assert _lista(detalle) == ["A101", "A104", "A105", "A106"]
    assert _elegido(detalle) == "Cementos del Valle · 2 por ligar"


def _saltar(client, html: str) -> str:
    """La página a la que lleva «Saltar» del detalle."""
    return _abrir(client, elemento(elemento(html, "[data-detalle]"), "[data-saltar]"))


def test_saltar_va_a_la_siguiente_que_espera_del_proveedor(client, g):
    con_filtro = _ver(client, g.lucia, g.alfa, g.cementos, factura=g.c["A101"].pk)
    siguiente = _saltar(client, con_filtro)
    # Se salta la cancelada A104, la sustituida A105 y B202, que es de otro proveedor.
    assert _elegida(siguiente) == "A106"
    assert _elegido(siguiente) == "Cementos del Valle · 2 por ligar"

    sin_filtro = _ver(client, g.lucia, g.alfa, factura=g.c["A101"].pk)  # control
    assert _elegida(_saltar(client, sin_filtro)) == "B202"


def test_ligar_sin_pedido_vuelve_a_la_factura_con_el_filtro(client, g):
    html = _tras(client, g.lucia, "ligar_factura", g.c["A101"], proveedor=g.cementos.pk)

    assert _mensaje(html) == "Elige el pedido al que se liga la factura."
    assert _elegida(html) == "A101"
    assert _elegido(html) == "Cementos del Valle · 2 por ligar"


def test_ligar_rechazado_vuelve_a_la_factura_con_el_filtro(client, g):
    # El ALF-2 es de Aceros del Norte: A101 no se le liga.
    html = _tras(
        client,
        g.lucia,
        "ligar_factura",
        g.c["A101"],
        pedido=g.pedidos["ALF-2"].pk,
        proveedor=g.cementos.pk,
    )

    assert _situacion(g.c["A101"]) == "por_ligar"
    assert _elegida(html) == "A101"
    assert _elegido(html) == "Cementos del Valle · 2 por ligar"


def _situacion(factura) -> str:
    factura.refresh_from_db()
    return factura.situacion


def test_ligar_vuelve_a_por_ligar_con_el_filtro_y_la_siguiente_del_proveedor(client, g):
    html = _tras(
        client,
        g.lucia,
        "ligar_factura",
        g.c["A101"],
        pedido=g.pedidos["ALF-1"].pk,
        proveedor=g.cementos.pk,
    )

    assert _mensaje(html) == "Ligaste la factura A101 al pedido ALF-1."
    assert _pestana_actual(html) == "por_ligar"
    assert _elegida(html) == "A106"  # sin filtro habría sido B202
    assert _elegido(html) == "Cementos del Valle · 1 por ligar"


def test_ligar_sin_filtro_va_a_la_siguiente_de_cualquier_proveedor(client, g):
    html = _tras(client, g.lucia, "ligar_factura", g.c["A101"], pedido=g.pedidos["ALF-1"].pk)

    assert _elegida(html) == "B202"
    assert _elegido(html) == TODOS


@pytest.mark.parametrize("accion", ["ligar_factura", "marcar_factura"])
def test_tras_la_de_en_medio_sigue_la_siguiente_del_proveedor_y_no_la_primera(client, g, accion):
    # Con A104 vigente, de Cementos del Valle esperan A101, A104 y A106; sin filtro, tras A104
    # seguiría B202, que no está en la lista filtrada.
    Comprobante.objects.filter(pk=g.c["A104"].pk).update(estado=estatus.VIGENTE)

    html = _tras(
        client,
        g.lucia,
        accion,
        g.c["A104"],
        pedido=g.pedidos["ALF-1"].pk,
        proveedor=g.cementos.pk,
    )

    assert _elegida(html) == "A106"
    assert _elegido(html) == "Cementos del Valle · 2 por ligar"


def test_marcar_vuelve_a_por_ligar_con_el_filtro_y_la_siguiente_del_proveedor(client, g):
    html = _tras(client, g.lucia, "marcar_factura", g.c["A101"], proveedor=g.cementos.pk)

    assert _mensaje(html) == "Marcaste la factura A101 como «no es de pedido»."
    assert _pestana_actual(html) == "por_ligar"
    assert _elegida(html) == "A106"
    assert _elegido(html) == "Cementos del Valle · 1 por ligar"


def test_regresar_vuelve_a_las_que_no_son_de_pedido_con_el_filtro(client, g):
    html = _tras(client, g.lucia, "regresar_factura", g.c["B203"], proveedor=g.aceros.pk)

    assert _mensaje(html) == "Regresaste la factura B203 a por ligar."
    assert _pestana_actual(html) == "no_son_de_pedido"
    assert _vacia(html) == "Nada aquí."
    assert _elegido(html) == "Aceros del Norte · 2 por ligar"


def test_desligar_ya_no_vuelve_a_la_bandeja_sino_a_la_pantalla_del_pedido(client, g):
    # «Ligadas» con el filtro enlaza a la pantalla del pedido, donde vive Desligar (#138).
    ligadas = _ver(client, g.lucia, g.alfa, g.cementos, pestana="ligadas")
    pantalla = reverse("compras:ligar_facturas", args=[g.pedidos["ALF-1"].pk])
    assert f'href="{pantalla}"' in elemento(ligadas, "[data-a-la-pantalla]")

    html = _tras(
        client,
        g.lucia,
        "desligar_factura",
        g.c["A102"],
        pedido=g.pedidos["ALF-1"].pk,
        proveedor=g.cementos.pk,
    )

    assert _mensaje(html).startswith("Desligaste A102: ")
    assert _situacion(g.c["A102"]) == "por_ligar"
    assert elemento(html, "[data-titulo]")  # en la pantalla del pedido, no en la bandeja
    assert not elementos(html, "[data-pestana]")


def test_revisar_el_estatus_vuelve_a_la_factura_con_el_filtro(client, g):
    html = _tras(
        client, g.lucia, "revisar_estatus_de_la_factura", g.c["A101"], proveedor=g.cementos.pk
    )

    assert _mensaje(html).startswith("Estatus de la factura A101 en el SAT:")
    assert _pestana_actual(html) == "por_ligar"
    assert _elegida(html) == "A101"
    assert _elegido(html) == "Cementos del Valle · 2 por ligar"


def test_los_formularios_del_detalle_mandan_el_proveedor_elegido(client, g):
    html = _ver(client, g.lucia, g.alfa, g.cementos)
    oculto = f'<input type="hidden" name="proveedor" value="{g.cementos.pk}">'
    detalle = elemento(html, "[data-detalle]")
    for formulario in ("[data-revisar-estatus]", "[data-ligar]", "[data-marcar]"):
        assert oculto in elemento(detalle, formulario), formulario
    ligadas = elemento(
        _ver(client, g.lucia, g.alfa, g.cementos, pestana="ligadas"), "[data-detalle]"
    )
    assert not elementos(ligadas, "[data-desligar]")  # Desligar vive en la pantalla del pedido
    aceros = f'<input type="hidden" name="proveedor" value="{g.aceros.pk}">'
    marcadas = _ver(client, g.lucia, g.alfa, g.aceros, pestana="no_son_de_pedido")
    assert aceros in elemento(elemento(marcadas, "[data-detalle]"), "[data-regresar]")
    # Control: sin filtro no mandan ninguno.
    assert 'name="proveedor"' not in elemento(_ver(client, g.lucia, g.alfa), "[data-detalle]")


def test_elegir_un_proveedor_conserva_la_pestana_y_la_empresa(client, g):
    ligadas = _elige(client, _ver(client, g.lucia, g.alfa, pestana="ligadas"), g.aceros)
    assert _pestana_actual(ligadas) == "ligadas"
    assert _empresa_actual(ligadas) == "ALF"
    assert _vacia(ligadas) == "Nada aquí."
    assert _elegido(ligadas) == "Aceros del Norte · 1 por ligar"

    a101 = _ver(client, g.lucia, g.alfa, factura=g.c["A101"].pk)
    assert _elegida(a101) == "A101"
    por_ligar = _elige(client, a101, g.aceros)
    assert _pestana_actual(por_ligar) == "por_ligar"
    assert _elegida(por_ligar) == "B202"  # la primera que espera de ese proveedor


# Al cambiar de empresa, el filtro se queda si el proveedor tiene ahí comprobantes visibles.


def test_al_cambiar_de_empresa_el_filtro_se_queda_si_el_proveedor_tiene_comprobantes_ahi(client, g):
    beta = _abrir(client, elemento(_ver(client, g.lucia, g.alfa, g.cementos), "[data-empresa=BET]"))

    assert _empresa_actual(beta) == "BET"
    assert _pestana_actual(beta) == "pedidos_por_facturar"  # el selector de empresas no la nombra
    assert _elegido(beta) == "Cementos del Valle · 1 por ligar"
    assert _lista(_abrir(client, elemento(beta, "[data-pestana=por_ligar]"))) == ["C303"]


def test_al_cambiar_de_empresa_sin_comprobantes_del_proveedor_ahi_se_ve_sin_filtro(client, g):
    beta = _abrir(client, elemento(_ver(client, g.lucia, g.alfa, g.aceros), "[data-empresa=BET]"))

    assert _empresa_actual(beta) == "BET"
    assert _pestana_actual(beta) == "pedidos_por_facturar"
    assert _elegido(beta) == TODOS
    assert _lista(_abrir(client, elemento(beta, "[data-pestana=por_ligar]"))) == ["C303"]


def test_la_bandeja_es_de_una_sola_empresa_y_sin_empresa_abre_la_primera_con_el_filtro(client, g):
    html = _ver(client, g.lucia, proveedor=g.cementos)

    assert [e for e in ("ALF", "BET") if elementos(html, f"[data-empresa={e}]")] == ["ALF", "BET"]
    assert len(elementos(html, "[data-empresa]")) == 2  # sin «todas»
    assert _empresa_actual(html) == "ALF"
    assert _elegido(html) == "Cementos del Valle · 2 por ligar"
    assert _lista(html) == ["A101", "A104", "A105", "A106"]


# «Todos» es la bandeja de siempre, y un proveedor que quien mira no puede ver vale como «Todos».

SIN_FILTRO = ["A101", "A104", "A105", "B202", "A106"]


def test_con_el_proveedor_vacio_es_la_bandeja_de_siempre(client, g):
    for html in (_ver(client, g.lucia, g.alfa), _ver(client, g.lucia, g.alfa, "")):
        assert _lista(html) == SIN_FILTRO
        assert _elegido(html) == TODOS


def test_un_proveedor_sin_comprobantes_que_vea_vale_como_todos(client, g):
    html = _ver(client, g.lucia, g.alfa, g.ladrillera)

    assert _lista(html) == SIN_FILTRO  # sin L1
    assert _elegido(html) == TODOS
    assert _cuentas(html) == ["2", "5", "1", "1", "4"]
    assert _empresas(html) == {"ALF": "3", "BET": "1"}
    assert "proveedor" not in elemento(html, "[data-empresa=BET]")
    # Control: Mateo, que sí ve lo de la ladrillera, la tiene elegida.
    html = _ver(client, g.mateo, g.alfa, g.ladrillera)
    assert _lista(html) == ["L1"]
    assert _elegido(html) == "Ladrillera del Bajío · 1 por ligar"
    assert "proveedor" in elemento(html, "[data-empresa=BET]")


def test_un_proveedor_sin_comprobantes_vale_como_todos(client, g):
    html = _ver(client, g.lucia, g.alfa, g.maderas)

    assert _lista(html) == SIN_FILTRO
    assert _elegido(html) == TODOS


@pytest.mark.parametrize("proveedor", ["999999", "abc"])
def test_un_proveedor_que_no_existe_o_que_no_es_numero_vale_como_todos(client, g, proveedor):
    html = _ver(client, g.lucia, g.alfa, proveedor)

    assert _lista(html) == SIN_FILTRO
    assert _elegido(html) == TODOS


def test_un_proveedor_que_no_sale_en_su_selector_vale_como_todos(client, g):
    html = _ver(client, g.mateo, g.alfa, g.cementos)

    assert _lista(html) == ["L1"]
    assert _elegido(html) == TODOS


def test_pedir_una_factura_de_otro_proveedor_abre_la_primera_de_la_lista_filtrada(client, g):
    html = _ver(client, g.lucia, g.alfa, g.cementos, factura=g.c["B202"].pk)

    assert _lista(html) == ["A101", "A104", "A105", "A106"]
    assert _elegida(html) == "A101"
