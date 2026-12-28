"""«Tomar <número de identificación> como SKU» (spec #129, ticket #145; desde el ticket #161 de la
spec #150, en los pares de la barra desplegada de «Pedidos por facturar»), por HTTP: lo que ofrecen
las líneas y los conceptos «no está en el pedido», el aviso antes de confirmar, el rechazo de «esa
línea ya tiene SKU», el regreso con la selección, el aviso de la pareja de una ligada que cambió y
los permisos.

Datos comunes: `compras.tests.sku_al_ligar` (el PE-412 de Edificadora Cumbre a Tubos y Conexiones
Vértice en Los Olmos, sus candidatas y Marta, Rubén, Julián, Tomás e Inés). Las líneas se nombran
L1…L5 como en el ticket; en la pantalla van por la clave de su insumo y la bolsa al final.
"""

import datetime
import re

import pytest
from django.urls import reverse
from django.utils import timezone

from cfdi import estatus
from compras import comparacion_por_linea, pedidos, skus, tomar_el_sku
from compras.insumo_del_pedido import lineas_de_varios
from compras.models import Comprobante, ConceptoDelComprobante, RenglonDePedido, SkuRecordado
from compras.tests.ligar_en_facturas import href_en as _href
from compras.tests.ligar_en_facturas import pedir_las_casillas, pestana_del_pedido
from compras.tests.sku_al_ligar import (
    ALAMBRE,
    CODO,
    COPLE,
    DE_SESENTA,
    DE_SESENTA_Y_UNO,
    PEGAMENTO,
    PROVEEDOR,
    TUBO,
    Concepto,
    caso,
)
from compras.tests.utiles import tabla_del_pdf
from cuentas.models import Cambio
from tests.elementos import (
    elemento,
    elementos,
    etiqueta,
    mensajes_con_su_nivel,
    opciones,
    texto,
)
from tests.envio import a_donde_envia, lo_que_manda

pytestmark = pytest.mark.django_db

CIFRAS_CAMBIARON = "Las cifras cambiaron: se reordenaron las candidatas."


@pytest.fixture
def c():
    return caso()


# Ayudantes.


def _url(c, marcadas=(), desplegadas=()) -> str:
    """«Pedidos por facturar» con el PE-412 elegido, `marcadas` y la barra desplegada: desde el
    ticket #161, ahí se toma el SKU (en los pares de la barra, ticket #159)."""
    pares = [("marcada", c.facturas[f].pk) for f in marcadas] + [
        ("desplegada", c.facturas[f].pk) for f in desplegadas
    ]
    return pestana_del_pedido(c.pedido, [*pares, ("barra", "desplegada")])


def _de_vuelta(c, marcadas=(), desplegadas=()) -> str:
    """La pestaña a la que vuelve «Tomar»: la misma selección, la barra desplegada, en su ancla."""
    return _url(c, marcadas, desplegadas) + "#detalle"


def _abrir(client, quien, url) -> str:
    client.force_login(quien)
    respuesta = client.get(url)
    assert respuesta.status_code == 200
    return respuesta.content.decode()


def _pantalla(client, c, marcadas=(), desplegadas=(), quien=None) -> str:
    return _abrir(client, quien or c.marta, _url(c, marcadas, desplegadas))


def _numero(c, linea: str) -> int:
    """El número de la línea (desde 1) en el pedido, como lo dice la barra."""
    claves = [x.clave for x in lineas_de_varios([c.pedido])[c.pedido.pk].lineas]
    return claves.index(c.lineas[linea]) + 1


def _fila(html: str, c, linea: str) -> str:
    """Los pares de la línea en la barra desplegada; vacío si ninguna marcada la toca."""
    lineas = elementos(elemento(html, "[data-barra]"), "[data-lineas-que-tocan]")
    de_la_linea = lineas and elementos(lineas[0], f"[data-linea-de-la-barra={_numero(c, linea)}]")
    return de_la_linea[0] if de_la_linea else ""


def _ofrece(html: str, c, linea: str) -> list[str]:
    """Los «Tomar» de la línea, como se leen."""
    return [texto(a) for a in elementos(_fila(html, c, linea), "[data-tomar-sku]")]


def _sin_tomar(html: str, c, linea: str) -> str:
    return texto(elemento(_fila(html, c, linea), "[data-sin-tomar]"))


def _conceptos(html: str, c, linea: str) -> dict[str, str]:
    """Los conceptos de las marcadas que caen en la línea, por folio, como se leen."""
    return {
        re.search(r'data-par="([^"]+)"', par)[1]: texto(par)
        for par in elementos(_fila(html, c, linea), "[data-par]")
    }


def _de_la_factura(html: str, c, linea: str, folio: str) -> str:
    """Cómo se lee en la línea el concepto de `folio`, de una marcada; falla si no cae en ella."""
    return _conceptos(html, c, linea)[folio]


def _de_la_ligada(c, linea: str, folio: str) -> str:
    """El porqué y lo que dicen las casillas del concepto de la ligada `folio` que cae en la
    línea, como los lee la comparación por línea (la tabla de la pantalla solo pinta los de las
    marcadas); falla si no cae en ella."""
    (de_la_linea,) = [
        x
        for x in comparacion_por_linea.de(c.pedido, ve_costos=True).lineas
        if x.linea.clave == c.lineas[linea]
    ]
    (concepto,) = [k for k in de_la_linea.conceptos if k.factura.folio_mostrado == folio]
    casillas = concepto.casillas
    return " · ".join([concepto.por_que.value, casillas.sku.texto, casillas.cantidad.texto])


def _no_estan(html: str) -> list[str]:
    """Los conceptos «no está en el pedido» del pie, como se leen; vacío si no sale la lista."""
    if "data-no-estan" not in html:
        return []
    return [texto(li) for li in elementos(elemento(html, "[data-no-estan]"), "[data-no-esta]")]


def _confirmacion(client, html: str, c, linea: str, numero: str) -> str:
    """Pulsa «Tomar `numero` como SKU» en la línea: la pantalla que pide confirmarlo."""
    return client.get(_href(_fila(html, c, linea), f"[data-tomar-sku={numero}]")).content.decode()


def _confirmacion_del_pie(client, html: str, c, numero: str, linea: str) -> str:
    """Elige `linea` en la lista del concepto «no está en el pedido» de `numero` y pulsa su
    «Tomar», sin JavaScript: envía el formulario de las casillas y sigue a la pestaña que pide
    confirmarlo."""
    boton = f"[data-tomar-sku={numero}]"
    metodo, direccion = a_donde_envia(html, CASILLAS, boton)
    assert metodo == "post"
    (no_esta,) = [
        li
        for li in elementos(elemento(html, "[data-no-estan]"), "[data-no-esta]")
        if f'data-tomar-sku="{numero}"' in li
    ]
    nombre = re.search(r'name="([^"]*)"', etiqueta(no_esta, "[data-lineas-sin-sku]"))[1]
    envio = [
        (n, c.lineas[linea] if n == nombre else valor)
        for n, valor in lo_que_manda(html, CASILLAS, boton)
    ]
    return client.post(direccion, _como_datos(envio), follow=True).content.decode()


def _aviso(pagina: str) -> str:
    return texto(elemento(elemento(pagina, "[data-confirmar-sku]"), "[data-aviso-del-sku]"))


CASILLAS = "[data-casillas]"  # el formulario de las casillas: «Confirmar» es uno de sus botones
CONFIRMAR = "[data-confirmar-tomar]"


def _confirmar(client, pagina: str):
    """Confirma el «Tomar» de la pantalla de confirmación, sin JavaScript: pulsa «Confirmar», que
    envía el formulario de las casillas."""
    metodo, direccion = a_donde_envia(pagina, CASILLAS, CONFIRMAR)
    assert metodo == "post"
    return client.post(
        direccion, _como_datos(lo_que_manda(pagina, CASILLAS, CONFIRMAR)), follow=True
    )


def _como_datos(pares) -> dict[str, list[str]]:
    datos: dict[str, list[str]] = {}
    for nombre, valor in pares:
        datos.setdefault(nombre, []).append(valor)
    return datos


def _tomar(client, c, linea: str, numero: str, marcadas=(), desplegadas=()):
    """Marta abre la pantalla con `marcadas`, pulsa «Tomar `numero` como SKU» en `linea` y lo
    confirma."""
    html = _pantalla(client, c, marcadas, desplegadas)
    return _confirmar(client, _confirmacion(client, html, c, linea, numero))


def _envio(c, linea: str, numero: str, marcadas=()) -> dict:
    return {
        "insumo": c.lineas[linea],
        "sku": numero,
        "marcada": [c.facturas[f].pk for f in marcadas],
    }


def _enviar(client, quien, c, linea: str, numero: str, marcadas=()):
    client.force_login(quien)
    return client.post(
        reverse("compras:tomar_sku", args=[c.pedido.pk]), _envio(c, linea, numero, marcadas)
    )


def _corregir_en_el_pedido(client, c, linea: str, sku: str, quien=None):
    """Julián (o `quien`) corrige el SKU de la línea desde la página del pedido, como hoy."""
    client.force_login(quien or c.julian)
    respuesta = client.post(
        reverse("compras:corregir_sku", args=[c.pedido.pk]),
        {"insumo": c.lineas[linea], "sku": sku},
        follow=True,
    )
    assert respuesta.status_code == 200
    return respuesta


def _historial() -> list[str]:
    return [
        cambio.descripcion
        for cambio in Cambio.objects.order_by("pk")
        if cambio.descripcion.startswith("Cambió el SKU")
    ]


def _en_el_pdf(c, descripcion: str) -> str:
    """El SKU de la línea de `descripcion` en el PDF del PE-412: la celda vacía no sale en el
    texto del PDF ("" sin SKU)."""
    (fila,) = [f for f in tabla_del_pdf(pedidos.pdf(c.pedido)) if descripcion in f]
    return fila[1] if fila[2] == descripcion else ""


def _recordado_en_sur(c) -> str:
    """Lo que propone un pedido nuevo a Tubos y Conexiones Vértice en Sur, del PVC-S4 en tramo:
    la misma lectura de la propuesta del pedido (`skus.recordados`)."""
    return skus.recordado(c.proveedor, c.insumos["Sur"], "tramo")


def _historial_de(descripcion: str, clave: str, anterior: str, nuevo: str) -> str:
    return (
        f"Cambió el SKU de «{descripcion}» ({clave}) en el pedido PE-412 de Los Olmos: "
        f"{anterior} → {nuevo}."
    )


# Criterio 1: desde la línea emparejada por otra regla.


def test_con_bv1321_l1_ofrece_tomar_tub_pvc_4_y_marta_lo_toma(client, c):
    html = _pantalla(client, c, ["BV-1321"])
    assert "Tomar TUB-PVC-4 como SKU" in _ofrece(html, c, "L1")

    respuesta = _tomar(client, c, "L1", "TUB-PVC-4", ["BV-1321"])

    assert c.sku("L1") == {"TUB-PVC-4"}
    assert ("SKU de «Tubo PVC sanitario 4 pulg» corregido: TUB-PVC-4.", "success") in (
        mensajes_con_su_nivel(respuesta.content.decode())
    )
    assert _historial() == [_historial_de(TUBO, "PVC-S4", "(sin SKU)", "TUB-PVC-4")]
    assert _en_el_pdf(c, TUBO) == "TUB-PVC-4"
    assert _en_el_pdf(c, CODO) == ""  # control: solo esa línea


def test_la_siguiente_factura_empareja_por_sku(client, c):
    antes = _pantalla(client, c, ["BV-1322"])
    assert any("BV-1322" in n for n in _no_estan(antes))
    assert "BV-1322" not in _conceptos(antes, c, "L1")

    _tomar(client, c, "L1", "TUB-PVC-4", ["BV-1321"])

    despues = _pantalla(client, c, ["BV-1322"])
    assert "por SKU" in _de_la_factura(despues, c, "L1", "BV-1322")
    assert _no_estan(despues) == []


def test_queda_recordado_para_el_proveedor_en_todas_las_obras(client, c):
    assert _recordado_en_sur(c) == ""

    _tomar(client, c, "L1", "TUB-PVC-4", ["BV-1321"])

    assert _recordado_en_sur(c) == "TUB-PVC-4"


def test_se_guarda_el_sku_y_no_la_pareja(client, c):
    _tomar(client, c, "L1", "TUB-PVC-4", ["BV-1321"])
    con_el_sku = _pantalla(client, c, ["BV-1322"])
    assert "por SKU" in _de_la_factura(con_el_sku, c, "L1", "BV-1322")

    _corregir_en_el_pedido(client, c, "L1", "TUB-4")

    despues = _pantalla(client, c, ["BV-1322"])
    assert "BV-1322" not in _conceptos(despues, c, "L1")
    assert any("BV-1322" in n for n in _no_estan(despues))


# Criterio 2: desde un concepto «no está en el pedido».


def test_el_concepto_que_no_esta_en_el_pedido_ofrece_tomar_su_numero(client, c):
    html = _pantalla(client, c, ["BV-1323"])

    (cople,) = elementos(elemento(html, "[data-no-estan]"), "[data-no-esta]")
    assert "Cople PVC 4 pulg" in texto(cople)
    assert "Tomar CPL-4 como SKU" in texto(elemento(cople, "[data-tomar-sku=CPL-4]"))


def test_la_lista_ofrece_las_lineas_sin_sku_y_no_la_que_ya_tiene(client, c):
    html = _pantalla(client, c, ["BV-1323"])

    lista = opciones(elemento(html, "[data-lineas-sin-sku]"))
    # Cada una con su número en el pedido: «2. Codo PVC 90° 4 pulg».
    descripciones = {re.sub(r"^\d+\. ", "", descripcion) for _, descripcion in lista}
    assert descripciones == {TUBO, CODO, COPLE, PEGAMENTO}
    assert ALAMBRE not in descripciones
    assert {clave for clave, _ in lista} == {c.lineas[n] for n in ("L1", "L2", "L3", "L5")}


def test_marta_elige_l3_y_al_volver_el_cople_va_por_sku(client, c):
    html = _pantalla(client, c, ["BV-1323"])

    respuesta = _confirmar(client, _confirmacion_del_pie(client, html, c, "CPL-4", "L3"))

    assert c.sku("L3") == {"CPL-4"}
    assert c.sku("L1") == {""}  # control: no fue a la primera de la lista
    al_volver = respuesta.content.decode()
    assert "por SKU" in _de_la_factura(al_volver, c, "L3", "BV-1323")
    assert _no_estan(al_volver) == []


def test_sin_tomar_nada_l3_sigue_sin_sku(client, c):
    html = _pantalla(client, c, ["BV-1323"])

    assert _no_estan(html)
    assert c.sku("L3") == {""}
    assert _historial() == []


# Criterio 3: el aviso antes de confirmar.


def test_antes_de_confirmar_avisa_que_se_guarda_en_todas_las_obras(client, c):
    html = _pantalla(client, c, ["BV-1321"])

    pagina = _confirmacion(client, html, c, "L1", "TUB-PVC-4")

    assert (
        "se guardará TUB-PVC-4 para Tubos y Conexiones Vértice en todas las obras; "
        "el PDF del pedido cambia"
    ) in _aviso(pagina)


def test_en_un_articulo_de_la_bolsa_avisa_que_no_se_recuerda(client, c):
    html = _pantalla(client, c, ["BV-1326"])
    assert _ofrece(html, c, "L5") == ["Tomar PEG-1L como SKU"]

    pagina = _confirmacion(client, html, c, "L5", "PEG-1L")

    aviso = _aviso(pagina)
    assert "PEG-1L se escribe como SKU en el pedido PE-412 y no se recuerda" in aviso
    assert "en todas las obras" not in aviso

    _confirmar(client, pagina)

    assert c.sku("L5") == {"PEG-1L"}
    assert _historial() == [_historial_de(PEGAMENTO, "B-7", "(sin SKU)", "PEG-1L")]
    assert not SkuRecordado.objects.filter(proveedor=c.proveedor).exists()


def test_desde_el_pie_el_aviso_depende_de_la_linea_elegida(client, c):
    html = _pantalla(client, c, ["BV-1323"])

    en_la_bolsa = _aviso(_confirmacion_del_pie(client, html, c, "CPL-4", "L5"))
    en_l3 = _aviso(_confirmacion_del_pie(client, html, c, "CPL-4", "L3"))

    assert "no se recuerda" in en_la_bolsa
    assert "en todas las obras" not in en_la_bolsa
    assert f"se guardará CPL-4 para {PROVEEDOR} en todas las obras" in en_l3


def test_sin_confirmar_nada_cambia(client, c):
    html = _pantalla(client, c, ["BV-1321"])

    pagina = _confirmacion(client, html, c, "L1", "TUB-PVC-4")

    assert _aviso(pagina)  # se llegó a la confirmación
    assert c.sku("L1") == {""}
    assert _historial() == []


# Criterio 4: «Tomar» no sale con más de 60 caracteres ni con un SKU ya puesto.


def test_un_numero_de_60_caracteres_se_toma(client, c):
    html = _pantalla(client, c, ["BV-1325"])
    assert _ofrece(html, c, "L2") == [f"Tomar {DE_SESENTA} como SKU"]

    _tomar(client, c, "L2", DE_SESENTA, ["BV-1325"])

    assert c.sku("L2") == {DE_SESENTA}


def test_uno_de_61_caracteres_no_sale_y_dice_el_tope(client, c):
    ConceptoDelComprobante.objects.filter(comprobante=c.facturas["BV-1325"]).update(
        no_identificacion=DE_SESENTA_Y_UNO
    )

    html = _pantalla(client, c, ["BV-1325"])

    assert _ofrece(html, c, "L2") == []
    assert "pasa de 60 caracteres, el tope del SKU" in _sin_tomar(html, c, "L2")
    # Control: el concepto sí cae en L2.
    assert "por precio" in _de_la_factura(html, c, "L2", "BV-1325")


def test_la_linea_con_sku_no_ofrece_tomar_y_lo_dice(client, c):
    html = _pantalla(client, c, ["BV-1324", "BV-1321"])

    assert "por precio" in _de_la_factura(html, c, "L4", "BV-1324")
    assert _ofrece(html, c, "L4") == []
    assert "Tomar ALAM-RC" not in html
    # Control: en la misma pantalla L1 sí lo ofrece.
    assert _ofrece(html, c, "L1") == ["Tomar TUB-PVC-4 como SKU"]


def test_la_linea_con_sku_que_recibe_su_concepto_por_sku_no_dice_el_motivo(client, c):
    """El motivo es para el concepto que cayó en la línea por otra regla: el que llegó por el SKU
    de la línea no tiene otro número que tomar."""
    c.factura("BV-1330", 13, Concepto("Alambre rec. cal. 16", "ALR-16", "20", "kg", "37.50"))

    html = _pantalla(client, c, ["BV-1330", "BV-1321"])

    assert "por SKU" in _de_la_factura(html, c, "L4", "BV-1330")
    assert _ofrece(html, c, "L4") == []
    # Control: con BV-1324 también marcada, que cae en L4 por precio, la línea tampoco lo ofrece.
    con_la_de_precio = _pantalla(client, c, ["BV-1330", "BV-1324"])
    assert "por SKU" in _de_la_factura(con_la_de_precio, c, "L4", "BV-1330")
    assert "por precio" in _de_la_factura(con_la_de_precio, c, "L4", "BV-1324")
    assert _ofrece(con_la_de_precio, c, "L4") == []


def test_el_concepto_en_empate_no_ofrece_tomar(client, c):
    # BV-1322 no toca ninguna línea: BV-1327 sigue en empate entre L1 y L4.
    html = _pantalla(client, c, ["BV-1327", "BV-1322"])

    # El concepto en empate va junto a sus dos líneas posibles, sin «Tomar».
    assert "BV-1327" in _conceptos(html, c, "L1")
    assert "BV-1327" in _conceptos(html, c, "L4")
    assert _ofrece(html, c, "L1") == []
    assert not any("BV-1327" in n for n in _no_estan(html))
    assert "Tomar MAT-01" not in html
    # Control: la misma pantalla sí ofrece el de BV-1322, al pie.
    assert "Tomar TUB-PVC-4 como SKU" in texto(elemento(html, "[data-no-estan]"))


# Criterio 5: si al enviar la línea ya tiene SKU, se rechaza y no cambia nada.


def test_si_otro_le_puso_sku_entre_tanto_se_rechaza(client, c):
    html = _pantalla(client, c, ["BV-1321"])
    pagina = _confirmacion(client, html, c, "L1", "TUB-PVC-4")
    _corregir_en_el_pedido(client, c, "L1", "TUB-4")
    client.force_login(c.marta)

    respuesta = _confirmar(client, pagina)

    assert respuesta.redirect_chain[-1][0] == _de_vuelta(c, ["BV-1321"])
    al_volver = respuesta.content.decode()
    (rechazo,) = [m for m, nivel in mensajes_con_su_nivel(al_volver) if nivel == "error"]
    assert "esa línea ya tiene SKU" in rechazo
    candidata = elemento(al_volver, f"[data-candidata={c.facturas['BV-1321'].pk}]")
    assert "checked" in etiqueta(candidata, "[data-casilla]")
    assert c.sku("L1") == {"TUB-4"}
    assert _en_el_pdf(c, TUBO) == "TUB-4"
    assert _historial() == [_historial_de(TUBO, "PVC-S4", "(sin SKU)", "TUB-4")]
    assert _recordado_en_sur(c) == "TUB-4"


def test_tras_el_rechazo_la_misma_pantalla_toma_otra_linea(client, c):
    html = _pantalla(client, c, ["BV-1321"])
    en_l1 = _confirmacion(client, html, c, "L1", "TUB-PVC-4")
    en_l2 = _confirmacion(client, html, c, "L2", "CDO-90-4")
    _corregir_en_el_pedido(client, c, "L1", "TUB-4")
    client.force_login(c.marta)
    _confirmar(client, en_l1)

    respuesta = _confirmar(client, en_l2)

    assert c.sku("L2") == {"CDO-90-4"}
    assert ("SKU de «Codo PVC 90° 4 pulg» corregido: CDO-90-4.", "success") in (
        mensajes_con_su_nivel(respuesta.content.decode())
    )
    assert _historial() == [
        _historial_de(TUBO, "PVC-S4", "(sin SKU)", "TUB-4"),
        _historial_de(CODO, "PVC-C90", "(sin SKU)", "CDO-90-4"),
    ]


def test_desde_el_pie_si_otro_le_puso_sku_entre_tanto_se_rechaza(client, c):
    html = _pantalla(client, c, ["BV-1323"])
    pagina = _confirmacion_del_pie(client, html, c, "CPL-4", "L3")
    _corregir_en_el_pedido(client, c, "L3", "CP-4")
    client.force_login(c.marta)

    respuesta = _confirmar(client, pagina)

    assert any(
        "esa línea ya tiene SKU" in m
        for m, nivel in mensajes_con_su_nivel(respuesta.content.decode())
        if nivel == "error"
    )
    assert c.sku("L3") == {"CP-4"}


def test_con_el_mismo_numero_tambien_se_rechaza(client, c):
    html = _pantalla(client, c, ["BV-1321"])
    pagina = _confirmacion(client, html, c, "L1", "TUB-PVC-4")
    _corregir_en_el_pedido(client, c, "L1", "TUB-PVC-4")
    client.force_login(c.marta)

    respuesta = _confirmar(client, pagina)

    assert any(
        "esa línea ya tiene SKU" in m
        for m, nivel in mensajes_con_su_nivel(respuesta.content.decode())
        if nivel == "error"
    )
    assert _historial() == [_historial_de(TUBO, "PVC-S4", "(sin SKU)", "TUB-PVC-4")]


def test_con_otro_numero_de_la_misma_linea_se_rechaza(client, c):
    html = _pantalla(client, c, ["BV-1321", "BV-1328"])
    assert _ofrece(html, c, "L1") == ["Tomar TUB-PVC-4 como SKU", "Tomar TUBO-4S como SKU"]
    tub = _confirmacion(client, html, c, "L1", "TUB-PVC-4")
    _confirmar(client, _confirmacion(client, html, c, "L1", "TUBO-4S"))

    respuesta = _confirmar(client, tub)  # desde la página que tenía abierta

    assert any(
        "esa línea ya tiene SKU" in m
        for m, nivel in mensajes_con_su_nivel(respuesta.content.decode())
        if nivel == "error"
    )
    assert c.sku("L1") == {"TUBO-4S"}
    assert _historial() == [_historial_de(TUBO, "PVC-S4", "(sin SKU)", "TUBO-4S")]
    assert _recordado_en_sur(c) == "TUBO-4S"


def test_la_correccion_de_la_pagina_del_pedido_no_cambia(client, c):
    _corregir_en_el_pedido(client, c, "L1", "TUB-4")

    _corregir_en_el_pedido(client, c, "L1", "TUB-PVC-4")

    assert c.sku("L1") == {"TUB-PVC-4"}
    assert _historial() == [
        _historial_de(TUBO, "PVC-S4", "(sin SKU)", "TUB-4"),
        _historial_de(TUBO, "PVC-S4", "TUB-4", "TUB-PVC-4"),
    ]


# Criterio 6: un «Tomar» por cada número distinto.


def test_dos_numeros_distintos_en_la_linea_ofrecen_dos(client, c):
    html = _pantalla(client, c, ["BV-1321", "BV-1328"])
    assert _ofrece(html, c, "L1") == ["Tomar TUB-PVC-4 como SKU", "Tomar TUBO-4S como SKU"]

    respuesta = _confirmar(client, _confirmacion(client, html, c, "L1", "TUBO-4S"))

    assert c.sku("L1") == {"TUBO-4S"}
    al_volver = respuesta.content.decode()
    assert _ofrece(al_volver, c, "L1") == []
    assert "por SKU" in _de_la_factura(al_volver, c, "L1", "BV-1328")
    assert "por precio" in _de_la_factura(al_volver, c, "L1", "BV-1321")


def test_el_mismo_numero_en_dos_conceptos_ofrece_uno(client, c):
    html = _pantalla(client, c, ["BV-1321", "BV-1329"])

    assert _ofrece(html, c, "L1") == ["Tomar TUB-PVC-4 como SKU"]
    # Control: L1 sí lleva los dos conceptos.
    assert _de_la_factura(html, c, "L1", "BV-1321")
    assert _de_la_factura(html, c, "L1", "BV-1329")


def test_con_bv1321_sola_l1_ofrece_uno(client, c):
    html = _pantalla(client, c, ["BV-1321"])

    assert _ofrece(html, c, "L1") == ["Tomar TUB-PVC-4 como SKU"]
    assert not elementos(_fila(html, c, "L1"), "[data-en-conceptos]")  # con uno no lo dice


def test_un_concepto_en_grupo_no_ofrece_tomar(client, c):
    # L2 y L3 a $38.00 la pz: «Pieza varia» de BV-1340 empata en precio con las dos, ni el importe,
    # ni la cantidad, ni la descripción eligen una, y se compara contra su suma (el grupo).
    RenglonDePedido.objects.filter(pedido=c.pedido, descripcion__in=[CODO, COPLE]).update(
        precio="38.00"
    )
    c.factura("BV-1340", 13, Concepto("Pieza varia", "PZ-VAR", "20", "pz", "38.00"))

    html = _pantalla(client, c, ["BV-1340", "BV-1321"])

    assert _de_la_factura(html, c, "L2", "BV-1340")
    assert _de_la_factura(html, c, "L3", "BV-1340")
    assert "Tomar PZ-VAR" not in html
    # Control: en la misma pantalla L1, emparejada sola, sí ofrece.
    assert _ofrece(html, c, "L1") == ["Tomar TUB-PVC-4 como SKU"]


# Criterio 7: de uno en uno y nunca en automático.


def test_cada_sku_se_toma_por_separado(client, c):
    html = _pantalla(client, c, ["BV-1321"])
    assert _ofrece(html, c, "L1") == ["Tomar TUB-PVC-4 como SKU"]
    assert _ofrece(html, c, "L2") == ["Tomar CDO-90-4 como SKU"]
    assert len(elementos(html, "[data-tomar-sku]")) == 2  # ningún otro botón los toma juntos

    respuesta = _confirmar(client, _confirmacion(client, html, c, "L1", "TUB-PVC-4"))

    assert c.sku("L1") == {"TUB-PVC-4"}
    assert c.sku("L2") == {""}
    assert _ofrece(respuesta.content.decode(), c, "L2") == ["Tomar CDO-90-4 como SKU"]


def test_abrir_marcar_y_comparar_no_cambia_ningun_sku(client, c):
    _pantalla(client, c)
    html = _pantalla(client, c, ["BV-1321", "BV-1323"])

    assert _ofrece(html, c, "L1")  # se compararon
    assert {n: c.sku(n) for n in ("L1", "L2", "L3")} == {n: {""} for n in ("L1", "L2", "L3")}
    assert _historial() == []


# Criterio 8: vuelve con la selección y lo desplegado.


def test_vuelve_a_la_pantalla_de_ligar_con_la_seleccion(client, c):
    respuesta = _tomar(client, c, "L1", "TUB-PVC-4", ["BV-1321", "BV-1323"], ["BV-1324"])

    assert respuesta.redirect_chain[-1][0] == _de_vuelta(c, ["BV-1321", "BV-1323"], ["BV-1324"])
    html = respuesta.content.decode()
    for folio in c.facturas:
        candidata = elemento(html, f"[data-candidata={c.facturas[folio].pk}]")
        marcada = "checked" in etiqueta(candidata, "[data-casilla]")
        desplegada = "data-desplegada" in etiqueta(html, f"[data-candidata={c.facturas[folio].pk}]")
        # En la pestaña, marcar no despliega (ticket #153): va desplegada la que lo estaba.
        assert (folio, marcada, desplegada) == (
            folio,
            folio in ("BV-1321", "BV-1323"),
            folio == "BV-1324",
        )


def test_tomar_conserva_a_la_marcada_que_ya_no_se_liga(client, c):
    """Entre pulsar «Tomar» y confirmar, el SAT reporta canceladas a BV-1323 (marcada) y a BV-1324
    (desplegada sin marcar): la marcada vuelve marcada, con su motivo; la otra ya no es
    candidata."""
    html = _pantalla(client, c, ["BV-1321", "BV-1323"], ["BV-1324"])
    pagina = _confirmacion(client, html, c, "L1", "TUB-PVC-4")
    Comprobante.objects.filter(pk__in=[c.facturas[f].pk for f in ("BV-1323", "BV-1324")]).update(
        estado=estatus.CANCELADO, consultado_en=timezone.now()
    )

    respuesta = _confirmar(client, pagina)

    assert c.sku("L1") == {"TUB-PVC-4"}  # control: el SKU sí se tomó
    assert respuesta.redirect_chain[-1][0] == _de_vuelta(c, ["BV-1321", "BV-1323"])
    candidata = elemento(respuesta.content.decode(), f"[data-candidata={c.facturas['BV-1323'].pk}]")
    assert "checked" in etiqueta(candidata, "[data-casilla]")
    assert texto(elemento(candidata, "[data-ya-no-se-liga]")) == (
        "La factura BV-1323 está cancelada en el SAT: ya no se liga."
    )


def test_confirmar_y_cancelar_envian_el_formulario_de_las_casillas(client, c):
    """«Confirmar» y «Cancelar» son botones del formulario de las casillas: envían las marcadas
    en ese momento, no las de cuando se pulsó «Tomar». La confirmación no guarda otra copia de la
    selección, que se quedaría atrás al marcar otra. En el navegador:
    `test_tomar_el_sku_al_ligar_en_navegador.py`."""
    bv1321, bv1324 = c.facturas["BV-1321"], c.facturas["BV-1324"]
    html = _pantalla(client, c, ["BV-1321"], ["BV-1324"])
    pagina = _confirmacion(client, html, c, "L1", "TUB-PVC-4")

    assert a_donde_envia(pagina, CASILLAS, CONFIRMAR) == (
        "post",
        reverse("compras:tomar_sku", args=[c.pedido.pk]),
    )
    assert a_donde_envia(pagina, CASILLAS, "[data-cancelar]") == (
        "post",
        reverse("compras:comparar_las_marcadas", args=[c.pedido.pk]),
    )
    envio = _como_datos(lo_que_manda(pagina, CASILLAS, CONFIRMAR))
    assert (envio["insumo"], envio["sku"]) == ([str(c.lineas["L1"])], ["TUB-PVC-4"])
    assert (envio["marcada"], envio["desplegada"]) == ([str(bv1321.pk)], [str(bv1324.pk)])
    confirmacion = elemento(pagina, "[data-confirmar-sku]")
    assert 'name="marcada"' not in confirmacion and 'name="desplegada"' not in confirmacion


def test_cancelar_vuelve_con_la_seleccion_y_sin_tomar_el_sku(client, c):
    html = _pantalla(client, c, ["BV-1321"], ["BV-1324"])
    pagina = _confirmacion(client, html, c, "L1", "TUB-PVC-4")
    _, direccion = a_donde_envia(pagina, CASILLAS, "[data-cancelar]")

    respuesta = client.post(
        direccion, _como_datos(lo_que_manda(pagina, CASILLAS, "[data-cancelar]")), follow=True
    )

    assert respuesta.redirect_chain[-1][0] == _de_vuelta(c, ["BV-1321"], ["BV-1324"])
    assert not elementos(respuesta.content.decode(), "[data-confirmar-sku]")
    assert c.sku("L1") == {""}
    # Control: la confirmación sí estaba, y «Confirmar» sí lo toma.
    assert elementos(pagina, "[data-confirmar-sku]")
    _confirmar(client, pagina)
    assert c.sku("L1") == {"TUB-PVC-4"}


# Un solo botón principal por pantalla (DESIGN.md): el de ligar.


def _principales(html: str) -> list[str]:
    """Los botones principales (`class="boton"`, sin variante) del contenido de la página, como
    se leen."""
    contenido = elemento(html, "#contenido")
    return [texto(b) for b in re.findall(r'<button[^>]*class="boton"[^>]*>.*?</button>', contenido)]


def test_el_unico_boton_principal_de_la_pantalla_es_el_de_ligar(client, c):
    """Con BV-1321 y BV-1323 marcadas salen a la vez el botón de ligar, el «Tomar» del concepto
    que no está en el pedido (uno por concepto) y, al pulsar un «Tomar», «Confirmar»."""
    html = _pantalla(client, c, ["BV-1321", "BV-1323"])
    confirmando = _confirmacion(client, html, c, "L1", "TUB-PVC-4")

    for pagina in (html, confirmando):
        (principal,) = _principales(pagina)
        assert principal.startswith("Ligar 2 facturas")
        # No se pinta como principal con una clase que la hoja de estilos no conoce.
        assert "boton--primario" not in pagina
    # Control: los otros botones están, como secundarios.
    del_pie = elemento(html, "[data-tomar-sku=CPL-4]")
    assert re.findall(r'<button[^>]*class="([^"]*)"[^>]*>([^<]*)<', del_pie) == [
        ("boton boton--secundario", "Tomar CPL-4 como SKU")
    ]
    confirmar = elemento(confirmando, "[data-tomar-el-sku]")
    assert re.findall(r'<button[^>]*class="([^"]*)"[^>]*>([^<]*)<', confirmar) == [
        ("boton boton--secundario", "Confirmar"),
        ("boton boton--secundario", "Cancelar"),
    ]


# La respuesta parcial de las casillas repinta la tabla, con sus «Tomar».


def _parcial(client, c, marcadas=(), quien=None) -> str:
    """La respuesta parcial de las casillas con `marcadas` y la barra desplegada."""
    marcadas = [c.facturas[f].pk for f in marcadas]
    respuesta = pedir_las_casillas(client, quien or c.marta, c.pedido, marcadas, barra="desplegada")
    return respuesta.content.decode()


def _marcadas_que_manda(html: str, selector: str) -> set[str]:
    return {valor for nombre, valor in lo_que_manda(html, selector) if nombre == "marcada"}


def test_al_marcar_la_respuesta_parcial_trae_los_tomar_con_las_marcadas_de_ahora(client, c):
    tabla = _parcial(client, c, ["BV-1321", "BV-1323"])

    assert _ofrece(tabla, c, "L1") == ["Tomar TUB-PVC-4 como SKU"]
    pagina = _confirmacion(client, tabla, c, "L1", "TUB-PVC-4")
    assert "se guardará TUB-PVC-4" in _aviso(pagina)
    las_dos = {str(c.facturas[f].pk) for f in ("BV-1321", "BV-1323")}
    assert _marcadas_que_manda(pagina, CASILLAS) == las_dos
    # El del concepto que no está en el pedido también sale: es un botón del formulario de las
    # casillas, que lleva las marcadas de ese momento.
    assert "Tomar CPL-4 como SKU" in texto(elemento(tabla, "[data-no-estan]"))


def test_al_desmarcar_la_respuesta_parcial_ya_no_trae_sus_tomar(client, c):
    tabla = _parcial(client, c, ["BV-1323"])

    assert _ofrece(tabla, c, "L1") == []
    assert "Tomar TUB-PVC-4" not in tabla
    # Control: el de la que sigue marcada, sí.
    assert "Tomar CPL-4 como SKU" in texto(elemento(tabla, "[data-no-estan]"))


# Criterio 9: si cambia la pareja de un concepto de una ligada, lo avisa.


def test_si_cambia_la_pareja_de_una_ligada_lo_avisa(client, c):
    c.bv1290()
    antes = _pantalla(client, c, ["BV-1321"])
    assert "por precio" in _de_la_ligada(c, "L2", "BV-1290")
    assert _ofrece(antes, c, "L1") == ["Tomar TUB-PVC-4 como SKU"]

    respuesta = _tomar(client, c, "L1", "TUB-PVC-4", ["BV-1321"])

    al_volver = respuesta.content.decode()
    assert "por SKU" in _de_la_ligada(c, "L1", "BV-1290")
    (aviso,) = [m for m, nivel in mensajes_con_su_nivel(al_volver) if nivel == "warning"]
    assert "BV-1290" in aviso
    assert CIFRAS_CAMBIARON in aviso


def test_si_la_ligada_sigue_en_su_linea_no_avisa(client, c):
    c.bv1290()

    respuesta = _tomar(client, c, "L2", "CDO-90-4", ["BV-1321"])

    al_volver = respuesta.content.decode()
    de_bv1290 = _de_la_ligada(c, "L2", "BV-1290")
    assert "por precio" in de_bv1290
    assert "TUB-PVC-4 contra CDO-90-4" in de_bv1290
    niveles = [nivel for _, nivel in mensajes_con_su_nivel(al_volver)]
    assert niveles == ["success"]


def test_sin_ligadas_no_avisa(client, c):
    respuesta = _tomar(client, c, "L1", "TUB-PVC-4", ["BV-1321"])

    assert [nivel for _, nivel in mensajes_con_su_nivel(respuesta.content.decode())] == ["success"]


def test_las_ligadas_que_cambiaron_se_juzgan_con_la_regla_de_quien_ve_costos(c):
    """Solo toma un SKU quien liga, que ve costos: las ligadas que cambiaron de pareja se juzgan
    con la regla completa, también la que hoy empareja por precio (ADR 0034, enmienda del
    2026-12-21). El codo de BV-1291 va con L2 por su precio y, con CDO-90-4 como SKU de L2, sigue
    en ella; el de BV-1292 va con L3 por su precio y pasa a L2 por su SKU. Sin costos, el de
    BV-1291 no tendría pareja antes y también se nombraría."""
    nueve = timezone.make_aware(datetime.datetime(2026, 12, 2, 9))
    c.factura(
        "BV-1291", 1, Concepto("Codo 90 corto", "CDO-90-4", "8", "pz", "50.00"), ligada_el=nueve
    )
    c.factura(
        "BV-1292",
        1,
        Concepto('Codo 90 4" reforzado', "CDO-90-4", "5", "pz", "35.00"),
        ligada_el=nueve + datetime.timedelta(hours=1),
    )
    assert "por precio" in _de_la_ligada(c, "L2", "BV-1291")
    assert "por precio" in _de_la_ligada(c, "L3", "BV-1292")

    tomado = tomar_el_sku.tomar(c.marta, c.pedido, c.lineas["L2"], "CDO-90-4")

    assert [f.folio_mostrado for f in tomado.cambiaron] == ["BV-1292"]
    assert "por SKU" in _de_la_ligada(c, "L2", "BV-1291")
    assert "por SKU" in _de_la_ligada(c, "L2", "BV-1292")


# Criterio 10: quien no liga en la obra del pedido.


def test_contabilidad_no_recibe_la_candidata_ni_ve_tomar_y_su_envio_es_403(client, c):
    """Contabilidad no abre la bandeja de facturas, así que no recibe candidatas
    (`facturas.candidatas`, por `bandeja.visibles`): no hay concepto de una marcada junto al cual
    ofrecerle «Tomar». Esa es la regla que la deja sin «Tomar», y la que esta negativa vigila. Que
    quien no liga no vea «Tomar» aunque reciba las candidatas lo vigila la gemela de la
    administradora."""
    bv1321 = c.facturas["BV-1321"]

    client.force_login(c.ruben)
    respuesta = client.get(_url(c, ["BV-1321"]))

    # Desde el ticket #161 se toma en la pestaña, que contabilidad no abre.
    assert respuesta.status_code == 403
    assert "Tomar" not in respuesta.content.decode()
    # Control: con la misma dirección quien liga recibe BV-1321 marcada y ve «Tomar» en L1.
    de_marta = _pantalla(client, c, ["BV-1321"])
    assert texto(elemento(elemento(de_marta, f"[data-candidata={bv1321.pk}]"), "[data-folio]")) == (
        "BV-1321"
    )
    assert _ofrece(de_marta, c, "L1") == ["Tomar TUB-PVC-4 como SKU"]

    assert _enviar(client, c.ruben, c, "L1", "TUB-PVC-4", ["BV-1321"]).status_code == 403
    assert c.sku("L1") == {""}


def test_la_administradora_sin_rol_no_ve_tomar_y_su_envio_es_403(client, c):
    html = _pantalla(client, c, ["BV-1321"], quien=c.ines)
    assert "Tomar" not in html
    assert elementos(html, "[data-linea]")  # control: la pantalla sí pinta las líneas

    assert _enviar(client, c.ines, c, "L1", "TUB-PVC-4").status_code == 403
    assert c.sku("L1") == {""}


def test_quien_edita_pedidos_sin_ver_costos_recibe_403_y_si_corrige_en_el_pedido(client, c):
    assert _enviar(client, c.julian, c, "L1", "TUB-PVC-4").status_code == 403
    assert c.sku("L1") == {""}

    _corregir_en_el_pedido(client, c, "L1", "TUB-PVC-4")

    assert c.sku("L1") == {"TUB-PVC-4"}


def test_sin_rol_en_la_obra_del_pedido_es_404(client, c):
    assert _enviar(client, c.tomas, c, "L1", "TUB-PVC-4").status_code == 404
    assert c.sku("L1") == {""}


def test_quien_liga_ve_tomar_y_su_envio_lo_toma(client, c):
    assert _ofrece(_pantalla(client, c, ["BV-1321"]), c, "L1") == ["Tomar TUB-PVC-4 como SKU"]

    respuesta = _enviar(client, c.marta, c, "L1", "TUB-PVC-4", ["BV-1321"])

    assert respuesta.status_code == 302
    assert c.sku("L1") == {"TUB-PVC-4"}


# Criterio 11: un segundo envío no cambia nada.


def test_un_segundo_envio_del_mismo_tomar_se_rechaza(client, c):
    pagina = _confirmacion(client, _pantalla(client, c, ["BV-1321"]), c, "L1", "TUB-PVC-4")

    primero = _confirmar(client, pagina)
    segundo = _confirmar(client, pagina)

    assert [n for _, n in mensajes_con_su_nivel(primero.content.decode())] == ["success"]
    assert [
        "esa línea ya tiene SKU" in m
        for m, nivel in mensajes_con_su_nivel(segundo.content.decode())
        if nivel == "error"
    ] == [True]
    assert c.sku("L1") == {"TUB-PVC-4"}
    assert _historial() == [_historial_de(TUBO, "PVC-S4", "(sin SKU)", "TUB-PVC-4")]
