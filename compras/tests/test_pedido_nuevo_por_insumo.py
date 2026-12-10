"""El pedido nuevo por insumo (spec #667, ticket #669): a la izquierda la lista de insumos del
pedido con su cantidad, su precio y su importe, y al pie (en la barra de envío) el total con IVA;
a la derecha cada insumo con su IVA, «Quitar del pedido», su tabla de lotes y su tabla de
partidas, con un campo por partida de control en un lote (spec #745; las dos tablas, en
`test_pedido_nuevo_por_lote_y_partida`). Aquí ningún lugar se repite: un campo por renglón.

El caso base es `cemento_en_tres_lotes`: R-1 pide cemento 6 bultos en Muros E2 y 4 en Muros E1
(capturados en ese orden); R-2, cemento 5 en Muros E3 y arena 0.8 m3 en Muros E1. Cemex cotiza el
cemento a $195 el bulto y la arena a $380 el m3. Las pantallas se prueban con el cliente de Django,
como las ve quien no corre JavaScript: todas las secciones a la vista."""

import re
from decimal import Decimal as D

import pytest
from django.urls import reverse

from compras import bolsa, cotizaciones, empresas, proveedores
from compras.cotizaciones import Precio
from compras.models import Pedido, RenglonDeRequisicion
from compras.tests.utiles import (
    arboleda,
    cantidad_en_el_pedido_nuevo,
    cemento_en_tres_lotes,
    clave_en_el_pedido_nuevo,
)
from cuentas.acciones import Accion
from cuentas.models import Rol
from cuentas.tests.montos import muestra_monto
from obras.tests.utiles import crear_administrador
from tests.elementos import elemento, elementos, texto

pytestmark = pytest.mark.django_db


@pytest.fixture
def g():
    return arboleda()


@pytest.fixture
def robledo():
    return empresas.dar_de_alta(
        crear_administrador(), "Constructora Robledo SA de CV", clave="CA", rfc="CAA010101AB1"
    )


@pytest.fixture
def cemex(g):
    return proveedores.obtener_o_dar_de_alta(g.compras, "Cemex")


@pytest.fixture
def caso(g, cemex, robledo):
    cemento_en_tres_lotes(g, cemex)
    return g


def _url(g, proveedor) -> str:
    return reverse("compras:nuevo_pedido", args=[g.obra.pk]) + f"?proveedor={proveedor.pk}"


def _renglon(g, folio: int, edificio: int, clave: str) -> RenglonDeRequisicion:
    return RenglonDeRequisicion.objects.get(
        requisicion__numero=folio, partida=g.muros(edificio), insumo=g.insumo(clave)
    )


def _muros(g, edificio: int) -> str:
    """«Muros · Entrega de Edificio n», a lo que se carga el renglón de ese lote."""
    partida = g.muros(edificio)
    return partida.en(partida.lote)


def _envio(client, url, empresa, **cambios) -> dict:
    """Lo que manda el navegador con el formulario recién abierto: cada campo con lo que trae
    (las casillas, sin marcar), con `cambios` encima."""
    form = client.get(url).context["form"]
    datos = {
        nombre: "" if form[nombre].value() is None else str(form[nombre].value())
        for nombre in form.fields
        if not nombre.startswith("quitar-")
    }
    datos["empresa"] = str(empresa.pk)
    datos.update(cambios)
    return datos


def _lista(html: str) -> dict[str, str]:
    """{nombre del insumo: el texto de su renglón en la lista}."""
    return {
        texto(elemento(r, "[data-nombre]")): texto(r)
        for r in elementos(elemento(html, "[data-insumos]"), "[data-renglon-de-insumo]")
    }


def _valor(html: str) -> str:
    """Lo que dice el campo de cantidad del renglón (Django pinta `name` antes que `value`)."""
    return re.search(r'name="cantidad-[^"]*"[^>]*value="([^"]*)"', html).group(1)


def _detalle(html: str, nombre: str) -> list[tuple[str, str]]:
    """Los renglones de la tabla de partidas de ese insumo: (a qué se carga, lo que dice su
    campo). A qué se carga, como `_muros`: la partida del renglón y el lote de su banda; en la
    bolsa, «bolsa de la obra»."""
    [seccion] = [s for s in elementos(html, "[data-de-insumo]") if nombre in texto(s)]
    tabla = elemento(seccion, "[data-partidas]")
    grupos = elementos(tabla, "[data-grupo]")
    if not grupos:  # la bolsa
        return [
            (texto(elemento(r, "[data-cargado-a]")), _valor(r))
            for r in elementos(tabla, "[data-campo-del-pedido]")
        ]
    return [
        (f"{texto(elemento(r, '[data-su-partida]'))} · {_lote(grupo)}", _valor(r))
        for grupo in grupos
        for r in elementos(grupo, "[data-campo-del-pedido]")
    ]


def _lote(grupo: str) -> str:
    """El lote de un grupo de la tabla de partidas: su banda, sin la cuenta."""
    return texto(elemento(grupo, "[data-banda]")).rsplit(" ", 1)[0]


# La lista.


def test_la_lista_dice_la_cantidad_el_precio_y_el_importe_de_cada_insumo_y_el_total_con_iva(
    client, caso, cemex
):
    client.force_login(caso.compras)

    html = client.get(_url(caso, cemex)).text

    lista = _lista(html)
    assert list(lista) == ["Arena", "Cemento gris"]
    assert "15 bulto" in lista["Cemento gris"]
    assert "$195.00" in lista["Cemento gris"] and "$2,925.00" in lista["Cemento gris"]
    assert "0.8 m3" in lista["Arena"]
    assert "$380.00" in lista["Arena"] and "$304.00" in lista["Arena"]
    assert texto(elemento(elemento(html, "[data-total-del-pedido]"), "[data-total]")) == "$3,745.64"


def test_sin_costos_la_lista_dice_las_cantidades_sin_ningun_peso(client, caso, cemex):
    rol = Rol.objects.get(clave="compras")
    rol.permisos = [p for p in rol.permisos if p != Accion.VER_COSTOS]
    rol.save()
    client.force_login(caso.compras)

    html = client.get(_url(caso, cemex)).text

    lista = _lista(html)
    assert "15 bulto" in lista["Cemento gris"] and "0.8 m3" in lista["Arena"]
    assert "$" not in elemento(html, "[data-insumos]")
    assert "data-total-del-pedido" not in html


def test_con_costos_la_misma_lista_si_trae_pesos(client, caso, cemex):
    """El control de la negativa de arriba: la misma lista, con quien sí ve costos."""
    client.force_login(caso.compras)

    assert "$" in elemento(client.get(_url(caso, cemex)).text, "[data-insumos]")


# Los precios, los importes y el total del caso base, en cualquier parte de la página (también en
# un atributo del detalle): quien no ve costos no los recibe.
MONTOS = [D("195.00"), D("380.00"), D("2925.00"), D("304.00"), D("3745.64")]


@pytest.mark.parametrize("monto", MONTOS)
def test_sin_costos_ningun_monto_llega_a_la_pagina(client, caso, cemex, monto):
    rol = Rol.objects.get(clave="compras")
    rol.permisos = [p for p in rol.permisos if p != Accion.VER_COSTOS]
    rol.save()
    client.force_login(caso.compras)

    assert not muestra_monto(client.get(_url(caso, cemex)), monto)


@pytest.mark.parametrize("monto", MONTOS)
def test_con_costos_cada_monto_si_llega(client, caso, cemex, monto):
    """El control de la negativa de arriba."""
    client.force_login(caso.compras)

    assert muestra_monto(client.get(_url(caso, cemex)), monto)


# El detalle.


def test_el_detalle_del_insumo_trae_cada_lote_y_partida_con_lo_que_se_pide(client, caso, cemex):
    client.force_login(caso.compras)

    html = client.get(_url(caso, cemex)).text

    assert _detalle(html, "Cemento gris") == [
        (_muros(caso, 1), "4"),
        (_muros(caso, 2), "6"),
        (_muros(caso, 3), "5"),
    ]
    assert _detalle(html, "Arena") == [(_muros(caso, 1), "0.8")]


def test_el_detalle_no_dice_concepto(client, caso, cemex):
    client.force_login(caso.compras)

    html = client.get(_url(caso, cemex)).text

    assert "concepto" not in texto(elemento(html, "#contenido")).lower()
    # Control: cada insumo trae su tabla de lotes y su tabla de partidas (sus columnas, en
    # `test_pedido_nuevo_por_lote_y_partida`).
    assert (len(elementos(html, "[data-lotes]")), len(elementos(html, "[data-partidas]"))) == (2, 2)


def test_sin_javascript_salen_todos_los_insumos_con_sus_renglones(client, caso, cemex):
    client.force_login(caso.compras)

    html = client.get(_url(caso, cemex)).text

    secciones = elementos(html, "[data-de-insumo]")
    assert len(secciones) == 2
    assert not any(re.match(r"<[^>]*\bhidden\b", s) for s in secciones)
    assert len(elementos(html, "[data-campo-del-pedido]")) == 4
    assert "js/pedido-por-insumo.js" in html


def test_un_articulo_de_la_bolsa_sale_en_la_lista_como_un_insumo_de_un_renglon(client, caso, cemex):
    guantes = bolsa.pedir(caso.residente, caso.obra, "Guantes de carnaza", "par", D("2"))
    cotizaciones.capturar(caso.compras, caso.obra, cemex, [Precio(guantes, D("40"))])
    client.force_login(caso.compras)

    html = client.get(_url(caso, cemex)).text

    assert list(_lista(html)) == ["Arena", "Cemento gris", "Guantes de carnaza"]
    assert "2 par" in _lista(html)["Guantes de carnaza"]
    assert _detalle(html, "Guantes de carnaza") == [("bolsa de la obra", "2")]


# El IVA, uno por insumo.


def test_el_iva_se_escribe_una_vez_por_insumo_y_vale_para_todos_sus_renglones(
    client, caso, cemex, robledo
):
    client.force_login(caso.compras)
    url = _url(caso, cemex)
    html = client.get(url).text
    assert len(re.findall(r'<select name="iva-', html)) == 2  # uno por insumo, no por renglón
    cemento = clave_en_el_pedido_nuevo(caso.insumo("MAT-CEM"))
    arena = clave_en_el_pedido_nuevo(caso.insumo("MAT-ARE"))

    respuesta = client.post(
        url, _envio(client, url, robledo, **{f"iva-{cemento}": "8", f"iva-{arena}": "16"})
    )

    assert respuesta.status_code == 302
    pedido = Pedido.objects.get()
    tasas = {
        (r.descripcion, r.renglon_de_requisicion.partida_id): r.tasa_de_iva
        for r in pedido.renglones.all()
    }
    assert tasas == {
        ("Cemento gris", caso.muros(1).pk): 8,
        ("Cemento gris", caso.muros(2).pk): 8,
        ("Cemento gris", caso.muros(3).pk): 8,
        ("Arena", caso.muros(1).pk): 16,
    }
    assert pedido.total == D("3511.64")


# Lo que no se pide.


def _pedido(pedido) -> list[tuple[str, str, D]]:
    """(insumo, a qué se carga, cantidad) de cada renglón del pedido."""
    return sorted(
        (r.descripcion, r.renglon_de_requisicion.cargado_a, r.cantidad)
        for r in pedido.renglones.select_related("renglon_de_requisicion")
    )


def test_un_lote_en_cero_no_se_pide_y_sigue_por_pedir(client, caso, cemex, robledo):
    client.force_login(caso.compras)
    url = _url(caso, cemex)
    e2 = _renglon(caso, 1, 2, "MAT-CEM")

    respuesta = client.post(
        url, _envio(client, url, robledo, **{cantidad_en_el_pedido_nuevo(e2): "0"})
    )

    assert respuesta.status_code == 302
    assert _pedido(Pedido.objects.get()) == [
        ("Arena", _muros(caso, 1), D("0.8")),
        ("Cemento gris", _muros(caso, 1), D("4")),
        ("Cemento gris", _muros(caso, 3), D("5")),
    ]
    e2.refresh_from_db()
    assert e2.por_pedir == D("6")


def test_un_lote_vacio_tampoco_se_pide(client, caso, cemex, robledo):
    client.force_login(caso.compras)
    url = _url(caso, cemex)
    e3 = _renglon(caso, 2, 3, "MAT-CEM")

    client.post(url, _envio(client, url, robledo, **{cantidad_en_el_pedido_nuevo(e3): ""}))

    assert [c for _, c, _ in _pedido(Pedido.objects.get())].count(_muros(caso, 3)) == 0
    assert len(_pedido(Pedido.objects.get())) == 3


def test_quitar_del_pedido_saca_el_insumo_entero(client, caso, cemex, robledo):
    client.force_login(caso.compras)
    url = _url(caso, cemex)
    arena = clave_en_el_pedido_nuevo(caso.insumo("MAT-ARE"))

    respuesta = client.post(url, _envio(client, url, robledo, **{f"quitar-{arena}": "on"}))

    assert respuesta.status_code == 302
    assert _pedido(Pedido.objects.get()) == [
        ("Cemento gris", _muros(caso, 1), D("4")),
        ("Cemento gris", _muros(caso, 2), D("6")),
        ("Cemento gris", _muros(caso, 3), D("5")),
    ]
    assert _renglon(caso, 2, 1, "MAT-ARE").por_pedir == D("0.8")


def test_todo_en_cero_no_crea_ningun_pedido(client, caso, cemex, robledo):
    client.force_login(caso.compras)
    url = _url(caso, cemex)
    datos = _envio(client, url, robledo)
    datos.update({nombre: "0" for nombre in datos if nombre.startswith("cantidad-")})

    respuesta = client.post(url, datos)

    assert respuesta.status_code == 200
    assert "Incluye al menos un renglón" in texto(
        elemento(respuesta.text, "[data-errores-del-pedido]")
    )
    assert not Pedido.objects.exists()


def test_una_cantidad_negativa_se_rechaza_en_su_renglon(client, caso, cemex, robledo):
    client.force_login(caso.compras)
    url = _url(caso, cemex)
    e1 = _renglon(caso, 1, 1, "MAT-CEM")

    campo = cantidad_en_el_pedido_nuevo(e1)

    respuesta = client.post(url, _envio(client, url, robledo, **{campo: "-1"}))

    assert respuesta.status_code == 200
    [renglon] = [
        r for r in elementos(respuesta.text, "[data-campo-del-pedido]") if f'name="{campo}"' in r
    ]
    assert "mayor o igual a 0" in texto(renglon)
    assert not Pedido.objects.exists()


# Un envío con error.


def test_un_envio_con_error_regresa_con_lo_escrito_en_cada_insumo_y_lote(
    client, caso, cemex, robledo
):
    client.force_login(caso.compras)
    url = _url(caso, cemex)
    cemento = clave_en_el_pedido_nuevo(caso.insumo("MAT-CEM"))
    arena = clave_en_el_pedido_nuevo(caso.insumo("MAT-ARE"))
    e1 = _renglon(caso, 1, 1, "MAT-CEM")
    datos = _envio(
        client,
        url,
        robledo,
        **{cantidad_en_el_pedido_nuevo(e1): "3", f"iva-{cemento}": "8", f"quitar-{arena}": "on"},
    )
    datos["empresa"] = ""

    respuesta = client.post(url, datos)

    assert respuesta.status_code == 200
    assert not Pedido.objects.exists()
    html = respuesta.text
    assert _detalle(html, "Cemento gris") == [
        (_muros(caso, 1), "3"),
        (_muros(caso, 2), "6"),
        (_muros(caso, 3), "5"),
    ]
    [del_cemento] = [s for s in elementos(html, "[data-de-insumo]") if "Cemento gris" in texto(s)]
    assert re.search(r'<option value="8" selected>', del_cemento)
    [de_la_arena] = [s for s in elementos(html, "[data-de-insumo]") if "Arena" in texto(s)]
    assert re.search(rf'name="quitar-{arena}"[^>]*checked', de_la_arena)
    assert "obligatorio" in texto(elemento(html, "[data-empresa]"))


@pytest.mark.parametrize(
    ("quitar_la_arena", "total"),
    [
        (False, "$3,511.64"),  # el cemento al 8 %: 2,925.00 + 234.00, y la arena 304.00 + 48.64
        (True, "$3,159.00"),  # solo el cemento al 8 %
    ],
)
def test_al_regresar_con_error_el_total_lleva_el_iva_de_cada_insumo_y_no_los_quitados(
    client, caso, cemex, robledo, quitar_la_arena, total
):
    client.force_login(caso.compras)
    url = _url(caso, cemex)
    cemento = clave_en_el_pedido_nuevo(caso.insumo("MAT-CEM"))
    arena = clave_en_el_pedido_nuevo(caso.insumo("MAT-ARE"))
    cambios = {f"iva-{cemento}": "8"} | ({f"quitar-{arena}": "on"} if quitar_la_arena else {})
    datos = _envio(client, url, robledo, **cambios)
    datos["empresa"] = ""

    respuesta = client.post(url, datos)

    assert respuesta.status_code == 200
    assert texto(elemento(elemento(respuesta.text, "[data-total-del-pedido]"), "[data-total]")) == (
        total
    )


# Demasiados campos para un envío (los bordes, en `test_pedido_nuevo_tope_de_campos`).


def test_con_mas_campos_de_los_que_caben_en_un_envio_lo_avisa(client, caso, cemex, settings):
    client.force_login(caso.compras)
    url = _url(caso, cemex)
    # El campo del CSRF, 5 del pedido y su ajuste de IVA (quien ve costos), el IVA, el «Total», el
    # motivo del excedente y el SKU (spec #86) de cada insumo y 1 por partida de control en un lote
    # (aquí, uno por renglón): 19. «Quitar del pedido» sin marcar no viaja.
    settings.DATA_UPLOAD_MAX_NUMBER_FIELDS = 18
    aviso = elemento(client.get(url).text, "[data-demasiados-campos]")
    assert "lleva 19 campos y en un envío caben 18" in texto(aviso)

    settings.DATA_UPLOAD_MAX_NUMBER_FIELDS = 19
    assert "data-demasiados-campos" not in client.get(url).text
