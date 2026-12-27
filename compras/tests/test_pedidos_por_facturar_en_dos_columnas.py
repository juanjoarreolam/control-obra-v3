"""«Pedidos por facturar» en dos columnas (ticket #152, spec #150): a la izquierda, la lista de
pedidos por el número de su folio, cada renglón con su proveedor, su falta por facturar (solo a
quien ve costos en la obra del pedido), su folio y su obra; a la derecha, el pedido elegido
(`?pedido=`; sin él, el primero), con el lugar del mensaje, su encabezado compacto y sus ligadas
con Desligar. Un pedido que no está en la lista y quien mira ve sale arriba de ella, elegido, con
su nota; uno que no ve, de otra empresa o que no está emitido ni cerrado, 404.

Los datos son los comunes de la spec (`compras.tests.ligar_en_facturas`): Constructora Encinal,
PE-98, PE-412 y PE-1003 en Torre Arce, y Tomás, Inés, Beto y Rosa."""

import re
from decimal import Decimal as D

import pytest
from django.urls import reverse

from compras import cuadre
from compras.models import Proveedor, TipoDeComprobante
from compras.tests.ligar_en_facturas import (
    ANTICIPO,
    PESTANA,
    Concepto,
    Encinal,
    Linea,
    en_diciembre,
    encinal,
    href_en,
    pestana_del_pedido,
)
from compras.tests.ligar_en_facturas import consultas_al_abrir as _consultas
from cuentas.acciones import Accion
from cuentas.models import Cambio
from obras.tests.utiles import con_rol, crear_usuario
from tests.elementos import elemento, elementos, etiqueta, mensajes, texto
from tests.envio import lo_que_manda

pytestmark = pytest.mark.django_db

LA_NOTA = "Abierto desde el pedido · no está por facturar"
YA_FACTURADO = "Ya quedó facturado"
LOS_CUATRO = ["PE-98", "PE-412", "PE-500", "PE-1003"]


@pytest.fixture
def e() -> Encinal:
    return encinal()


def _bandeja(client, quien, empresa, **parametros) -> str:
    client.force_login(quien)
    respuesta = client.get(
        reverse("compras:facturas"), {"empresa": empresa.pk, "pestana": PESTANA, **parametros}
    )
    assert respuesta.status_code == 200
    return respuesta.content.decode()


def _con(client, quien, e: Encinal, folio: str, **parametros) -> str:
    """La pestaña de Encinal con el pedido de `folio` elegido."""
    return _bandeja(client, quien, e.encinal, pedido=e[folio].pk, **parametros)


def _seguir(client, href: str) -> str:
    if href.startswith("?"):
        href = reverse("compras:facturas") + href
    respuesta = client.get(href)
    assert respuesta.status_code == 200
    return respuesta.content.decode()


def _lista(html: str) -> str:
    return elemento(html, "[data-pedidos-por-facturar]")


def _folios(html: str) -> list[str]:
    """Los folios de los renglones de la lista, en su orden."""
    return re.findall(r'data-pedido-por-facturar="([^"]+)"', _lista(html))


def _renglon(html: str, folio: str) -> str:
    return elemento(_lista(html), f"[data-pedido-por-facturar={folio}]")


def _distinguidos(html: str) -> list[str]:
    """Los folios de los renglones que se distinguen (`aria-current`)."""
    return [
        folio
        for folio in _folios(html)
        if 'aria-current="true"' in etiqueta(_renglon(html, folio), "[data-elegir]")
    ]


def _elegido(html: str) -> str:
    """El lado derecho: el pedido elegido."""
    return elemento(html, "[data-pedido-elegido]")


def _folio_elegido(html: str) -> str:
    return texto(elemento(_elegido(html), "[data-dato=folio]"))


def _encabezado(html: str) -> str:
    return elemento(_elegido(html), "[data-encabezado]")


def _dato(html: str, cual: str) -> str:
    return texto(elemento(_encabezado(html), f"[data-dato={cual}]"))


# La lista: por el número del folio, y cada renglón solo con lo suyo.


def test_la_lista_va_por_el_numero_del_folio_y_no_por_su_texto(client, e):
    folios = _folios(_bandeja(client, e.tomas, e.encinal))
    assert folios == LOS_CUATRO
    assert folios != ["PE-1003", "PE-412", "PE-500", "PE-98"]


def test_el_renglon_del_pe412_dice_proveedor_falta_folio_y_obra(client, e):
    renglon = _renglon(_bandeja(client, e.tomas, e.encinal), "PE-412")
    assert texto(elemento(renglon, "[data-proveedor]")) == "Materiales del Bajío"
    assert texto(elemento(renglon, "[data-falta]")) == "$103,270.16"
    assert texto(elemento(renglon, "[data-folio]")) == "PE-412"
    assert texto(elemento(renglon, "[data-obra]")) == "Torre Arce"
    # Solo eso: ni candidatas ni nada más.
    assert texto(renglon) == "Materiales del Bajío $103,270.16 PE-412 · Torre Arce"


def test_la_lista_ya_no_dice_se_parecen_ni_candidatas(client, e):
    lista = _lista(_bandeja(client, e.tomas, e.encinal))
    assert "se parece" not in lista
    assert "candidata" not in lista
    # Control: el renglón sí dice su folio.
    assert texto(elemento(_renglon(lista, "PE-412"), "[data-folio]")) == "PE-412"


def test_el_contador_de_la_pestana_cuenta_los_cuatro(client, e):
    html = _bandeja(client, e.tomas, e.encinal)
    assert texto(elemento(html, f"[data-pestana={PESTANA}]")) == "Pedidos por facturar 4"


def test_no_salen_el_que_casi_no_falta_el_por_autorizar_ni_el_de_otra_obra(client, e):
    folios = _folios(_bandeja(client, e.tomas, e.encinal))
    assert "PE-415" not in folios  # falta $0.80
    assert "PE-417" not in folios  # por autorizar
    assert "PE-600" not in folios  # de Bosque Sur, donde Tomás no liga
    assert "PE-98" in folios  # control


def test_ines_ve_los_de_las_dos_obras_sin_la_falta(client, e):
    html = _bandeja(client, e.ines, e.encinal)
    assert _folios(html) == ["PE-98", "PE-412", "PE-500", "PE-600", "PE-1003"]
    assert not elementos(_lista(html), "[data-falta]")
    assert "$103,270.16" not in html
    # Control: Tomás sí recibe la falta.
    assert elementos(_lista(_bandeja(client, e.tomas, e.encinal)), "[data-falta]")


def test_con_el_filtro_de_aceros_del_norte_solo_el_pe500(client, e):
    html = _bandeja(client, e.tomas, e.encinal, proveedor=e.norte.pk)
    assert _folios(html) == ["PE-500"]
    assert texto(elemento(html, f"[data-pestana={PESTANA}]")) == "Pedidos por facturar 1"


# El pedido elegido.


def test_sin_pedido_en_la_direccion_queda_elegido_el_primero(client, e):
    html = _bandeja(client, e.tomas, e.encinal)
    assert _folio_elegido(html) == "PE-98"
    assert _distinguidos(html) == ["PE-98"]


def test_con_el_pe412_en_la_direccion_queda_elegido_y_su_renglon_se_distingue(client, e):
    html = _con(client, e.tomas, e, "PE-412")
    assert _folio_elegido(html) == "PE-412"
    assert _distinguidos(html) == ["PE-412"]


def test_cada_renglon_elige_su_pedido(client, e):
    html = _bandeja(client, e.tomas, e.encinal)
    html = _seguir(client, href_en(_renglon(html, "PE-1003"), "[data-elegir]"))
    assert _folio_elegido(html) == "PE-1003"
    assert _distinguidos(html) == ["PE-1003"]


def test_sin_pedidos_en_la_lista_no_hay_pedido_elegido(client, e):
    html = _bandeja(client, e.tomas, e.roble)
    assert texto(elemento(html, "[data-vacio]")) == "Nada aquí."
    assert not elementos(html, "[data-pedido-elegido]")


# Un pedido que no está en la lista.


def test_un_pedido_ya_facturado_sale_arriba_elegido_con_su_nota(client, e):
    # Al PE-415 le faltan $0.80, dentro del peso de tolerancia: por eso no está en la lista.
    html = _con(client, e.tomas, e, "PE-415")
    assert _folios(html) == ["PE-415", *LOS_CUATRO]
    assert texto(elemento(_renglon(html, "PE-415"), "[data-nota]")) == YA_FACTURADO
    assert _distinguidos(html) == ["PE-415"]
    assert _folio_elegido(html) == "PE-415"
    # Los de la lista no llevan la nota, y el contador no cuenta al de arriba.
    assert not elementos(_renglon(html, "PE-98"), "[data-nota]")
    assert texto(elemento(html, f"[data-pestana={PESTANA}]")) == "Pedidos por facturar 4"


def test_a_quien_no_ve_costos_la_nota_no_le_dice_que_ya_se_facturo(client, e):
    # Inés, administradora sin rol en la obra, ve el pedido sin sus cifras.
    html = _con(client, e.ines, e, "PE-415")
    assert texto(elemento(_renglon(html, "PE-415"), "[data-nota]")) == LA_NOTA
    assert YA_FACTURADO not in html  # A Tomás, que las ve, sí: la prueba de arriba.


def test_al_elegir_otro_el_de_arriba_ya_no_sale(client, e):
    html = _con(client, e.tomas, e, "PE-415")
    html = _seguir(client, href_en(_renglon(html, "PE-98"), "[data-elegir]"))
    assert _folios(html) == LOS_CUATRO
    assert _folio_elegido(html) == "PE-98"
    assert LA_NOTA not in html and YA_FACTURADO not in html


def test_la_pestana_dice_que_pedidos_trae_y_donde_estan_los_demas(client, e):
    linea = (
        "Solo pedidos de proveedores con facturas por ligar. Los demás están en el Cuadre de los "
        "pedidos de cada obra."
    )
    assert texto(elemento(_bandeja(client, e.tomas, e.encinal), "[data-que-pedidos]")) == linea
    # Es de esa pestaña: la de las facturas por ligar no la lleva.
    por_ligar = _bandeja(client, e.tomas, e.encinal, pestana="por_ligar")
    assert "BV-2001" in por_ligar and "data-que-pedidos" not in por_ligar


def test_con_el_filtro_el_elegido_de_otro_proveedor_sale_arriba(client, e):
    html = _con(client, e.tomas, e, "PE-412", proveedor=e.norte.pk)
    assert _folios(html) == ["PE-412", "PE-500"]
    assert texto(elemento(_renglon(html, "PE-412"), "[data-nota]")) == LA_NOTA
    assert _folio_elegido(html) == "PE-412"


# Los 404.


def _pedida(client, quien, empresa, pedido) -> int:
    client.force_login(quien)
    return client.get(
        reverse("compras:facturas"), {"empresa": empresa.pk, "pestana": PESTANA, "pedido": pedido}
    ).status_code


def test_un_pedido_por_autorizar_da_404(client, e):
    assert _pedida(client, e.tomas, e.encinal, e["PE-417"].pk) == 404
    assert _pedida(client, e.tomas, e.encinal, e["PE-415"].pk) == 200  # control


def test_un_pedido_de_otra_empresa_da_404(client, e):
    assert _pedida(client, e.tomas, e.encinal, e["IR-7"].pk) == 404
    # Control: en la pestaña de Roble, IR-7 queda elegido.
    html = _bandeja(client, e.tomas, e.roble, pedido=e["IR-7"].pk)
    assert _folio_elegido(html) == "IR-7"


def test_un_pedido_de_una_obra_donde_no_tiene_rol_da_404(client, e):
    assert _pedida(client, e.tomas, e.encinal, e["PE-600"].pk) == 404
    # Control: Inés lo ve.
    html = _con(client, e.ines, e, "PE-600")
    assert _folio_elegido(html) == "PE-600"


@pytest.mark.parametrize("pedido", ["no-es-numero", "999999"])
def test_un_pedido_que_no_hay_da_404(client, e, pedido):
    assert _pedida(client, e.tomas, e.encinal, pedido) == 404


# Elegir otro pedido o cambiar el filtro suelta la selección.


def test_elegir_otro_pedido_suelta_las_marcadas(client, e):
    html = _con(client, e.tomas, e, "PE-412", marcada=e["BV-2001"].pk)
    href = href_en(_renglon(html, "PE-1003"), "[data-elegir]")
    assert "marcada" not in href
    html = _seguir(client, href)
    assert _folio_elegido(html) == "PE-1003"


def test_cambiar_el_filtro_suelta_el_pedido_y_las_marcadas(client, e):
    html = _con(client, e.tomas, e, "PE-412", marcada=e["BV-2001"].pk)
    enviado = dict(lo_que_manda(html, "[data-filtro-de-proveedor]"))
    assert set(enviado) == {"empresa", "pestana", "proveedor"}
    enviado["proveedor"] = e.norte.pk
    client.force_login(e.tomas)
    html = client.get(reverse("compras:facturas"), enviado).content.decode()
    assert _folios(html) == ["PE-500"]
    assert _folio_elegido(html) == "PE-500"


def test_cambiar_de_empresa_o_de_pestana_suelta_el_pedido(client, e):
    html = _con(client, e.tomas, e, "PE-412")
    for marca in ("[data-empresa=IR]", f"[data-pestana={PESTANA}]"):
        assert "pedido=" not in href_en(html, marca)


# El encabezado compacto.


def test_el_encabezado_del_pe412_a_tomas(client, e):
    html = _con(client, e.tomas, e, "PE-412")
    assert _dato(html, "folio") == "PE-412"
    assert _dato(html, "proveedor") == "Materiales del Bajío"
    assert _dato(html, "estado") == "Emitido"
    assert _dato(html, "obra") == "Torre Arce"
    assert _dato(html, "falta") == "Falta por facturar $103,270.16"
    encabezado = _encabezado(html)
    assert texto(elemento(encabezado, "[data-contra-lo-recibido]")) == (
        "contra lo recibido: falta $67,600.16"
    )
    assert texto(elemento(encabezado, "[data-cifras]")) == (
        "Total $104,673.76 · Recibido $69,003.76 · Ya facturado $1,403.60"
    )
    assert texto(elemento(encabezado, "[data-se-emitio]")) == "se emitió $104,896.48"
    otras = elemento(encabezado, "[data-otras-ligadas]")
    assert texto(elemento(otras, "[data-cuantas]")) == (
        "2 facturas de este proveedor ligadas a otros pedidos"
    )
    assert [texto(a) for a in elementos(otras, "[data-otra-ligada]")] == ["BV-1970", "BV-1980"]


def test_las_otras_ligadas_llevan_a_su_pedido_en_la_pestana(client, e):
    html = _con(client, e.tomas, e, "PE-412")
    otras = elemento(_encabezado(html), "[data-otras-ligadas]")
    href = href_en(elementos(otras, "[data-otra-ligada]")[1], "[data-otra-ligada]")
    assert _folio_elegido(_seguir(client, href)) == "PE-1003"


def _otras_ligadas(html: str) -> tuple[str, list[str], str | None]:
    """El renglón de las otras ligadas del encabezado: cuántas dice, los folios que enlaza y, si
    lo dice, cuántas quedan en obras que quien mira no ve."""
    otras = elemento(_encabezado(html), "[data-otras-ligadas]")
    fuera = elementos(otras, "[data-en-obras-que-no-ves]")
    return (
        texto(elemento(otras, "[data-cuantas]")),
        [texto(a) for a in elementos(otras, "[data-otra-ligada]")],
        texto(fuera[0]) if fuera else None,
    )


def test_la_otra_ligada_de_bosque_sur_tomas_la_cuenta_sin_folio_ni_enlace(client, e):
    """BV-1960, la más antigua, ligada al PE-600 de Bosque Sur, donde Tomás no tiene rol."""
    e.factura(
        "BV-1960",
        en_diciembre(1, 9),
        Concepto("", "ARENA DE RIO", "2", "m3", "300.00"),
        pedido=e["PE-600"],
    )

    html = _con(client, e.tomas, e, "PE-412")

    assert _otras_ligadas(html) == (
        "3 facturas de este proveedor ligadas a otros pedidos",
        ["BV-1970", "BV-1980"],
        "y 1 en obras que no ves",
    )
    assert "BV-1960" not in html
    assert "PE-600" not in html
    assert f"pedido={e['PE-600'].pk}" not in html.replace("&amp;", "&")
    # Control: Inés, administradora, las ve en todas las obras, cada una con su enlace.
    assert _otras_ligadas(_con(client, e.ines, e, "PE-412")) == (
        "3 facturas de este proveedor ligadas a otros pedidos",
        ["BV-1960", "BV-1970", "BV-1980"],
        None,
    )


def test_a_quien_solo_abre_bosque_sur_las_de_torre_arce_se_le_cuentan_sin_folio_ni_enlace(
    client, e
):
    """Quien liga solo en Bosque Sur abre el PE-600: las cuatro ligadas del proveedor a pedidos
    de Torre Arce (BV-1970, BV-1980, BV-1990 y BV-1991) son de una obra que no ve."""
    solo_en_bosque_sur = con_rol(
        e.admin,
        crear_usuario("solo-en-bosque-sur"),
        e.bosque_sur,
        Accion.EDITAR_PEDIDOS,
        Accion.VER_COSTOS,
    )

    html = _con(client, solo_en_bosque_sur, e, "PE-600")

    assert _otras_ligadas(html) == (
        "4 facturas de este proveedor ligadas a otros pedidos",
        [],
        "y 4 en obras que no ves",
    )
    for folio in ("BV-1970", "BV-1980", "BV-1990", "BV-1991"):
        assert folio not in html
    # Control: Beto, que también abre Torre Arce, las ve con su folio.
    assert _otras_ligadas(_con(client, e.beto, e, "PE-600")) == (
        "4 facturas de este proveedor ligadas a otros pedidos",
        ["BV-1970", "BV-1980", "BV-1990", "BV-1991"],
        None,
    )


def test_el_pe98_sin_ligadas_ni_recepciones(client, e):
    html = _con(client, e.tomas, e, "PE-98")
    encabezado = _encabezado(html)
    assert _dato(html, "falta") == "Falta por facturar $5,800.00"
    assert texto(elemento(encabezado, "[data-sin-recepciones]")) == "sin recepciones"
    assert not elementos(encabezado, "[data-contra-lo-recibido]")
    assert not elementos(encabezado, "[data-se-emitio]")
    assert texto(elemento(encabezado, "[data-cifras]")) == (
        "Total $5,800.00 · Recibido $0.00 · Ya facturado $0.00"
    )


# «sin recepciones» o el renglón contra lo recibido: lo decide que existan recepciones, no la cifra.

REBASA_LO_RECIBIDO = cuadre.TipoDeDiferencia.FACTURADO_SOBRE_RECIBIDO.label


def _del_encabezado(html: str, marca: str) -> str | None:
    """El texto del renglón `marca` del encabezado, o None si no sale."""
    hallados = elementos(_encabezado(html), f"[{marca}]")
    return texto(hallados[0]) if hallados else None


def test_sin_ligadas_lo_decide_la_existencia_de_recepciones_y_no_la_cifra(client, e):
    e.pe433_devuelto()

    con_recepcion = _con(client, e.tomas, e, "PE-433")
    sin_recepciones = _con(client, e.tomas, e, "PE-98")

    # Los dos: $0.00 recibido y $0.00 facturado.
    for html in (con_recepcion, sin_recepciones):
        assert "Recibido $0.00 · Ya facturado $0.00" in texto(
            elemento(_encabezado(html), "[data-cifras]")
        )
    assert _del_encabezado(con_recepcion, "data-contra-lo-recibido") == "contra lo recibido: igual"
    assert _del_encabezado(con_recepcion, "data-sin-recepciones") is None
    assert _del_encabezado(sin_recepciones, "data-sin-recepciones") == "sin recepciones"
    assert _del_encabezado(sin_recepciones, "data-contra-lo-recibido") is None


def test_con_la_recepcion_devuelta_entera_dice_el_renglon_contra_cero(client, e):
    e.pe433_devuelto()
    e.factura(
        "FD-755",
        en_diciembre(1),
        Concepto("", "VALVULA CHECK 2", "1", "pza", "500.00"),
        pedido=e["PE-433"],
    )

    html = _con(client, e.tomas, e, "PE-433")

    assert _del_encabezado(html, "data-contra-lo-recibido") == f"{REBASA_LO_RECIBIDO} por $580.00"
    assert _del_encabezado(html, "data-sin-recepciones") is None


def test_sin_recepciones_no_dice_el_renglon_aunque_el_cuadre_diga_que_rebasa(client, e):
    """El PE-1003 no tiene recepciones y sí una ligada, BV-1980 ($1,160.00): su cuadre dice que lo
    facturado rebasa lo recibido, y el encabezado, «sin recepciones»."""
    html = _con(client, e.tomas, e, "PE-1003")

    assert _del_encabezado(html, "data-sin-recepciones") == "sin recepciones"
    assert _del_encabezado(html, "data-contra-lo-recibido") is None
    assert "contra lo recibido" not in _encabezado(html)
    assert REBASA_LO_RECIBIDO not in _encabezado(html)
    # Control: el cuadre del pedido, en su página, sí lo dice.
    pagina = client.get(reverse("compras:pedido", args=[e["PE-1003"].pk])).content.decode()
    diferencias = [
        texto(d) for d in elementos(elemento(pagina, "[data-cuadre]"), "[data-diferencia]")
    ]
    assert f"{REBASA_LO_RECIBIDO} por $1,160.00" in diferencias


def test_los_egresos_que_restan_salen_en_el_encabezado(client, e):
    e.factura(
        "NC-30",
        en_diciembre(15),
        Concepto("", "DESCUENTO", "1", "ACT", "100.00", clave=ANTICIPO, clave_unidad="ACT"),
        tipo=TipoDeComprobante.EGRESO,
        acredita=("BV-1990",),
    )
    html = _con(client, e.tomas, e, "PE-412")
    restan = texto(elemento(_encabezado(html), "[data-egresos-que-restan]"))
    assert restan.startswith("Egresos que restan:")
    assert restan.endswith("$116.00")
    assert _dato(html, "falta") == "Falta por facturar $103,386.16"


def test_ines_ve_el_encabezado_sin_las_cifras(client, e):
    html = _con(client, e.ines, e, "PE-412")
    assert _dato(html, "folio") == "PE-412"
    assert _dato(html, "proveedor") == "Materiales del Bajío"
    assert _dato(html, "estado") == "Emitido"
    assert _dato(html, "obra") == "Torre Arce"
    encabezado = _encabezado(html)
    for marca in (
        "[data-dato=falta]",
        "[data-contra-lo-recibido]",
        "[data-sin-recepciones]",
        "[data-cifras]",
        "[data-se-emitio]",
    ):
        assert not elementos(encabezado, marca), marca
    for monto in ("$103,270.16", "$67,600.16", "$104,673.76", "$69,003.76", "$104,896.48"):
        assert monto not in html, monto
    # Las otras ligadas no son montos: también a ella.
    assert elementos(encabezado, "[data-otras-ligadas]")
    # Control: Tomás sí ve las cifras.
    assert elementos(_encabezado(_con(client, e.tomas, e, "PE-412")), "[data-cifras]")


def test_beto_ve_las_cifras_porque_ve_costos_en_torre_arce(client, e):
    html = _con(client, e.beto, e, "PE-412")
    assert _dato(html, "falta") == "Falta por facturar $103,270.16"
    assert texto(elemento(_encabezado(html), "[data-cifras]")) == (
        "Total $104,673.76 · Recibido $69,003.76 · Ya facturado $1,403.60"
    )


# Las ligadas, con Desligar, y desligar vuelve a la pestaña.


def _ligadas(html: str) -> str:
    return elemento(_elegido(html), "[data-ligadas]")


def _folios_ligados(html: str) -> list[str]:
    return [texto(elemento(f, "[data-folio]")) for f in elementos(_ligadas(html), "[data-ligada]")]


def _desligar(client, quien, html: str, folio: str, e: Encinal) -> str:
    """Pulsa el Desligar de `folio` en la pestaña `html`: envía lo que manda su formulario."""
    factura = e[folio]
    desligar = elemento(_ligadas(html), f"[data-desligar={factura.pk}]")
    client.force_login(quien)
    respuesta = client.post(
        reverse("compras:desligar_factura", args=[factura.pk]),
        dict(lo_que_manda(desligar, "[data-formulario-de-desligar]")),
        follow=True,
    )
    assert respuesta.status_code == 200
    assert respuesta.redirect_chain[-1][0].startswith(reverse("compras:facturas"))
    return respuesta.content.decode()


def _desligados() -> int:
    return Cambio.objects.filter(descripcion__startswith="Desligó").count()


def test_las_ligadas_van_al_final_con_desligar_y_su_aviso(client, e):
    html = _con(client, e.tomas, e, "PE-412")
    assert _folios_ligados(html) == ["BV-1990", "BV-1991"]
    for folio in ("BV-1990", "BV-1991"):
        ligada = elemento(_ligadas(html), f"[data-ligada={e[folio].pk}]")
        assert elementos(ligada, f"[data-desligar={e[folio].pk}]")
        assert texto(elemento(ligada, "[data-aviso-de-desligar]")).startswith(
            f"Al desligar {folio}, con lo pagado al"
        )
    # Al final del lado derecho: después del encabezado.
    elegido = _elegido(html)
    assert elegido.index("data-encabezado") < elegido.index("data-ligadas")


def test_desligar_vuelve_a_la_pestana_con_el_mismo_pedido_y_el_mensaje_a_la_derecha(client, e):
    html = _con(client, e.tomas, e, "PE-412")
    html = _desligar(client, e.tomas, html, "BV-1990", e)

    assert _folio_elegido(html) == "PE-412"
    elegido = _elegido(html)
    (mensaje,) = mensajes(elegido)
    assert mensaje.startswith("Desligaste BV-1990")
    assert elegido.index("data-mensajes") < elegido.index("data-encabezado")
    assert _dato(html, "falta") == "Falta por facturar $103,954.56"
    assert _folios_ligados(html) == ["BV-1991"]
    assert _desligados() == 1


def test_desligar_con_el_filtro_vuelve_con_el_filtro(client, e):
    html = _con(client, e.tomas, e, "PE-412", proveedor=e.bajio.pk)
    html = _desligar(client, e.tomas, html, "BV-1991", e)
    assert _folio_elegido(html) == "PE-412"
    elegido_del_filtro = re.search(
        r'<option value="(\d+)"[^>]* selected', elemento(html, "[data-filtro-de-proveedor]")
    )
    assert elegido_del_filtro[1] == str(e.bajio.pk)


def test_el_segundo_envio_del_mismo_desligar_vuelve_con_el_aviso_sin_otro_renglon(client, e):
    html = _con(client, e.tomas, e, "PE-412")
    _desligar(client, e.tomas, html, "BV-1990", e)
    html = _desligar(client, e.tomas, html, "BV-1990", e)  # la misma pantalla, otra vez

    assert _folio_elegido(html) == "PE-412"
    assert mensajes(_elegido(html)) == ["La factura BV-1990 ya no está ligada a este pedido."]
    assert _desligados() == 1


def test_sin_volver_desligar_tambien_vuelve_a_la_pestana(client, e):
    """Desde el ticket #161 ya no hay pantalla vieja: sin `volver` (un formulario de antes),
    desligar también vuelve a la pestaña con el pedido elegido."""
    pe412 = e["PE-412"]
    client.force_login(e.tomas)
    respuesta = client.post(
        reverse("compras:desligar_factura", args=[e["BV-1990"].pk]), {"pedido": pe412.pk}
    )
    assert respuesta.url == pestana_del_pedido(pe412, ancla="detalle")


@pytest.mark.parametrize("quien", ["ines", "beto"])
def test_quien_no_liga_en_la_obra_no_ve_desligar(client, e, quien):
    html = _con(client, getattr(e, quien), e, "PE-412")
    assert _folios_ligados(html) == ["BV-1990", "BV-1991"]  # control: ve las ligadas
    assert not elementos(html, "[data-desligar]")
    assert "/desligar/" not in html
    # Control: Tomás sí.
    assert elementos(_con(client, e.tomas, e, "PE-412"), "[data-desligar]")


# Quién usa el lado derecho.


def test_beto_lista_solo_el_pe600_y_abre_el_pe412_para_comparar(client, e):
    html = _bandeja(client, e.beto, e.encinal)
    assert _folios(html) == ["PE-600"]
    html = _con(client, e.beto, e, "PE-412")
    assert _folio_elegido(html) == "PE-412"
    assert texto(elemento(_renglon(html, "PE-412"), "[data-nota]")) == LA_NOTA


def test_rosa_no_abre_la_bandeja(client, e):
    client.force_login(e.rosa)
    respuesta = client.get(
        reverse("compras:facturas"), {"pestana": PESTANA, "pedido": e["PE-412"].pk}
    )
    assert respuesta.status_code == 403
    # Control: Tomás sí la abre.
    assert _con(client, e.tomas, e, "PE-412")


# Las consultas.


def test_la_lista_en_un_numero_fijo_de_consultas(client, e):
    _consultas(client, e.tomas, e)  # lo que la sesión lee una sola vez
    con_4, html = _consultas(client, e.tomas, e)
    assert len(_folios(html)) == 4
    for n in range(4):
        e.pedido(f"PE-{700 + n}", e.torre_arce, (Linea("Cemento gris", "10", "bulto", "240.00"),))
    con_8, html = _consultas(client, e.tomas, e)
    assert len(_folios(html)) == 8
    assert _folio_elegido(html) == "PE-98"
    assert con_8 == con_4


@pytest.mark.parametrize("quien", ["beto", "ines"])
def test_el_lado_derecho_en_un_numero_fijo_de_consultas(client, e, quien):
    """El PE-412, con 10 líneas y 2 ligadas, y el PE-1003, con 2 líneas y 1 ligada, a quien lo
    abre sin desligar (con las cifras, Beto; sin ellas, Inés). No el PE-98, sin ligadas: lo que
    tiene el pedido (ticket #154) no lee los conceptos de ligadas que no hay, y son dos consultas
    menos que no dicen que crezca."""
    quien = getattr(e, quien)
    _consultas(client, quien, e)
    con_el_412, html = _consultas(client, quien, e, pedido=e["PE-412"].pk)
    assert _folios_ligados(html) == ["BV-1990", "BV-1991"]
    con_el_1003, html = _consultas(client, quien, e, pedido=e["PE-1003"].pk)
    assert _folios_ligados(html) == ["BV-1980"]
    assert con_el_1003 == con_el_412


def test_el_lado_derecho_de_quien_desliga_no_crece_con_las_ligadas_ni_las_lineas(client, e):
    """A quien desliga, el aviso de lo que mueve cada ligada se calcula en un lote, sean cuantas
    sean (`facturas.al_desligar`; sin ligadas, no se calcula): el PE-412, con 10 líneas y 2
    ligadas, y el PE-1003, con 2 líneas y 1 ligada."""
    _consultas(client, e.tomas, e)
    con_el_412, html = _consultas(client, e.tomas, e, pedido=e["PE-412"].pk)
    assert _folios_ligados(html) == ["BV-1990", "BV-1991"]
    con_el_1003, html = _consultas(client, e.tomas, e, pedido=e["PE-1003"].pk)
    assert _folios_ligados(html) == ["BV-1980"]
    assert con_el_1003 == con_el_412


def test_los_datos_comunes_cuadran(e):
    """Las cifras del encabezado salen de los datos, no de la pantalla: si los datos cambian, el
    caso deja de ser el del ticket."""
    pe412 = cuadre.de(e["PE-412"])
    assert pe412.pedido == D("104673.76")
    assert e["PE-412"].total_al_emitirlo == D("104896.48")
    assert pe412.recibido == D("69003.76")
    assert pe412.facturado == D("1403.60")
    assert cuadre.de(e["PE-500"]).falta_por_facturar == D("7000.00")
    assert cuadre.de(e["PE-415"]).falta_por_facturar == D("0.80")
    assert cuadre.de(e["PE-1003"]).falta_por_facturar == D("12760.00")
    assert Proveedor.objects.get(rfc=e.bajio.rfc).nombre == "Materiales del Bajío"
    importes = {f: e[f].importe_con_iva for f in ("BV-2004", "BV-2005", "BV-2008", "NC-21")}
    assert importes == {
        "BV-2004": D("63533.20"),
        "BV-2005": D("1802.48"),
        "BV-2008": D("9883.20"),
        "NC-21": D("1160.00"),
    }
