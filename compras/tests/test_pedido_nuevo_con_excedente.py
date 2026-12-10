"""La pantalla «Pedido nuevo» deja pedir de más (spec #78, ticket #80): el total del insumo puede
pasar de lo por pedir si completa todos sus renglones en el pedido, con un motivo por insumo; los
campos de partida y lote siguen topados en lo suyo, y el detalle del pedido muestra el excedente y
el motivo de cada insumo.

El caso es el de `test_pedido_con_excedente` (ticket #79): el cemento en TON con dos renglones en
el pedido a Cemex, **A** (R-1, la requisición más antigua, Muros E1) con 3 TON por pedir y **B**
(R-2, Muros E2) con 1. Donde hace falta otro insumo en el mismo pedido, R-2 pide además arena
0.8 m3 en Muros E1, que Cemex cotiza a $380."""

from decimal import Decimal as D

import pytest
from django.urls import reverse

from almacen import unidades
from compras import bolsa, cotizaciones, pedidos
from compras.cotizaciones import Precio
from compras.forms_pedidos import SIN_MOTIVO_DEL_EXCEDENTE
from compras.models import EstadoDeRenglon, Pedido, RenglonDeRequisicion
from compras.tests import test_pedido_con_excedente as excedente
from compras.tests import test_pedido_nuevo_por_insumo as nuevo
from compras.tests import test_pedido_nuevo_por_lote_y_partida as por_lote
from compras.tests.utiles import (
    MOTIVO_DE_AUTORIZACION,
    cantidad_en_el_pedido_nuevo,
    cemento_en_a_y_b,
    clave_en_el_pedido_nuevo,
)
from tests.elementos import elemento, texto

pytestmark = pytest.mark.django_db

g, robledo, cemex = nuevo.g, nuevo.robledo, nuevo.cemex

MOTIVO = excedente.MOTIVO


def _con_arena(g, cemex) -> tuple:
    """A y B como en el caso, y la arena 0.8 m3 en R-2. Da (A, B)."""
    return cemento_en_a_y_b(
        g, cemex, con_b=[(g.muros(1), "MAT-ARE", "0.8")], precios={"MAT-ARE": "380"}
    )


def _seccion(html: str, g, clave: str) -> str:
    """La sección de un insumo en la pantalla «Pedido nuevo»."""
    return elemento(html, f"[data-de-insumo={clave_en_el_pedido_nuevo(g.insumo(clave))}]")


# Un total por encima de lo por pedir, con motivo, crea el pedido dividido en proporción. El caso
# «Total 5 con motivo → A 3.75, B 1.25» lo vigila `test_pedido_con_excedente`
# (`test_se_piden_5_de_3_y_1`).


def test_total_5_sin_motivo_no_crea_el_pedido_y_el_error_sale_en_el_insumo(
    client, g, cemex, robledo
):
    _con_arena(g, cemex)

    respuesta = excedente._pedir(client, g, cemex, robledo, total="5")

    assert respuesta.status_code == 200
    assert not Pedido.objects.exists()
    assert SIN_MOTIVO_DEL_EXCEDENTE in texto(_seccion(respuesta.text, g, "MAT-CEM"))
    # La arena va en el mismo pedido sin excedente: su sección no lleva el error.
    assert SIN_MOTIVO_DEL_EXCEDENTE not in texto(_seccion(respuesta.text, g, "MAT-ARE"))


def test_al_regresar_la_lista_la_tabla_de_lotes_y_el_total_cuentan_el_excedente(
    client, g, cemex, robledo
):
    """El total 5 sin motivo regresa con su error: la pantalla pinta lo que se pediría, 5 TON
    ($975.00, $1,131.00 con IVA), y cada lote con su parte del excedente. Con solo lo que dicen
    los campos serían 4, 3 y 1."""
    excedente._caso(g, cemex)

    respuesta = excedente._pedir(client, g, cemex, robledo, total="5")

    assert respuesta.status_code == 200
    html = respuesta.text
    assert por_lote._lotes(html, "Cemento gris") == [
        ("Todos los lotes 2", "5 TON", "4 TON"),
        ("Entrega de Edificio 1", "3.75 TON", "3 TON"),
        ("Entrega de Edificio 2", "1.25 TON", "1 TON"),
    ]
    en_la_lista = elemento(elemento(html, "[data-insumos]"), "[data-insumo]")
    assert texto(elemento(en_la_lista, "[data-total-del-insumo]")) == "5 TON"
    assert texto(elemento(en_la_lista, "[data-importe]")) == "$975.00"
    assert texto(elemento(elemento(html, "[data-total-del-pedido]"), "[data-total]")) == "$1,131.00"


# Los campos de partida y lote siguen topados en lo suyo.


def test_a_3_5_y_b_1_en_los_campos_sin_total_rebasa_lo_por_pedir_en_a(client, g, cemex, robledo):
    a, b = excedente._caso(g, cemex)

    respuesta = excedente._pedir(
        client,
        g,
        cemex,
        robledo,
        total="",
        **{cantidad_en_el_pedido_nuevo(a): "3.5", cantidad_en_el_pedido_nuevo(b): "1"},
    )

    assert respuesta.status_code == 200
    assert not Pedido.objects.exists()
    errores = excedente._errores(respuesta)
    [error] = errores[cantidad_en_el_pedido_nuevo(a)]
    assert error.startswith("Rebasa lo por pedir: 3 TON")
    # B lleva lo suyo: su campo no tiene error.
    assert cantidad_en_el_pedido_nuevo(b) not in errores


# Un renglón quitado del pedido no recibe excedente. El caso «Se quita B, total 3.4 → A 3.4, B
# fuera» lo vigila `test_pedido_con_excedente`
# (`test_un_renglon_que_las_partidas_dejan_fuera_no_recibe_excedente`).


def test_sin_quitar_b_un_total_de_4_4_se_divide_entre_los_dos(client, g, cemex, robledo):
    """El control positivo del renglón quitado: con B en el pedido, el excedente 0.4 se divide
    3 a 1. Todo a A daría 3.4 y 1."""
    a, b = excedente._caso(g, cemex)

    respuesta = excedente._pedir(client, g, cemex, robledo, total="4.4", motivo=MOTIVO)

    assert respuesta.status_code == 302
    assert excedente._pedido(a, b) == [
        (D("3.3"), D("0.3"), MOTIVO),
        (D("1.1"), D("0.1"), MOTIVO),
    ]


# Si otro pedido tomó a B mientras la pantalla estaba abierta, el envío se juzga contra lo por
# pedir de hoy.


def test_si_otro_pedido_tomo_a_b_el_total_5_no_crea_el_pedido_y_el_aviso_nombra_a_b(
    client, g, cemex, robledo
):
    """Contra lo por pedir de hoy, A solo tiene 3: el total 5 ya no es el mismo pedido."""
    _, b = excedente._caso(g, cemex)
    client.force_login(g.compras)
    url = nuevo._url(g, cemex)
    clave = clave_en_el_pedido_nuevo(g.insumo("MAT-CEM"))
    abierta = nuevo._envio(
        client,
        url,
        robledo,
        **{f"total-{clave}": "5", f"motivo-{clave}": MOTIVO},
        motivo_de_autorizacion=MOTIVO_DE_AUTORIZACION,
    )
    otro = por_lote._otro_pedido_toma(g, cemex, robledo, b)

    respuesta = client.post(url, abierta)

    assert respuesta.status_code == 200
    assert list(Pedido.objects.all()) == [otro]
    errores = por_lote._errores(respuesta.text)
    assert por_lote._cambio_en("Muros · Entrega de Edificio 2") in errores
    assert "Entrega de Edificio 1" not in errores


# El detalle del pedido muestra el excedente y el motivo de su insumo, y solo de ese insumo.


def _detalle(client, g, pedido) -> str:
    client.force_login(g.compras)
    return client.get(reverse("compras:pedido", args=[pedido.pk])).text


def _del_insumo(html: str, primero) -> str:
    """La sección de un insumo en el detalle del pedido, por el renglón de requisición de menor
    pk entre los suyos (`InsumoDelPedido.clave`)."""
    return elemento(html, f"[data-detalle-del-insumo=r{primero.pk}]")


def test_el_detalle_muestra_el_excedente_y_el_motivo_solo_del_insumo_que_lo_lleva(
    client, g, cemex, robledo
):
    a, _ = _con_arena(g, cemex)
    excedente._pedir(client, g, cemex, robledo, total="5", motivo=MOTIVO)

    html = _detalle(client, g, Pedido.objects.get())

    cemento = _del_insumo(html, a)
    arena = _del_insumo(html, RenglonDeRequisicion.objects.get(insumo=g.insumo("MAT-ARE")))
    assert texto(elemento(cemento, "[data-excedente-del-insumo]")) == (
        f"Excedente del pedido 1 TON: {MOTIVO}"
    )
    assert "data-excedente-del-insumo" not in arena
    assert MOTIVO not in texto(arena)
    # La arena sí sale en el detalle, con lo pedido.
    assert "Pedido 0.8 m3" in texto(elemento(arena, "[data-linea-del-pedido]"))


def test_dos_insumos_con_excedente_llevan_cada_uno_su_motivo(client, g, cemex, robledo):
    """El cemento, 5 de 4 TON, y la arena, 1 de 0.8 m3, cada uno con su motivo: el de uno no se
    guarda ni se muestra en el otro."""
    a, _ = _con_arena(g, cemex)
    de_la_arena = "El camión trae el metro entero"
    arena = clave_en_el_pedido_nuevo(g.insumo("MAT-ARE"))

    respuesta = excedente._pedir(
        client,
        g,
        cemex,
        robledo,
        total="5",
        motivo=MOTIVO,
        **{f"total-{arena}": "1", f"motivo-{arena}": de_la_arena},
    )

    assert respuesta.status_code == 302
    pedido = Pedido.objects.get()
    assert sorted(
        (r.renglon_de_requisicion.insumo.clave, r.excedente, r.motivo_del_excedente)
        for r in pedido.renglones.all()
    ) == [
        ("MAT-ARE", D("0.2"), de_la_arena),
        ("MAT-CEM", D("0.25"), MOTIVO),
        ("MAT-CEM", D("0.75"), MOTIVO),
    ]
    html = _detalle(client, g, pedido)
    en_la_arena = _del_insumo(html, RenglonDeRequisicion.objects.get(insumo=g.insumo("MAT-ARE")))
    assert texto(elemento(_del_insumo(html, a), "[data-excedente-del-insumo]")) == (
        f"Excedente del pedido 1 TON: {MOTIVO}"
    )
    assert texto(elemento(en_la_arena, "[data-excedente-del-insumo]")) == (
        f"Excedente del pedido 0.2 m3: {de_la_arena}"
    )


def test_un_articulo_de_la_bolsa_se_pide_de_mas_y_el_detalle_lo_muestra(client, g, cemex, robledo):
    """La misma regla en la bolsa: un solo renglón, sin tope en su total, con motivo."""
    guantes = bolsa.pedir(g.residente, g.obra, "Guantes de carnaza", "par", D("2"))
    cotizaciones.capturar(g.compras, g.obra, cemex, [Precio(guantes, D("85"))])
    client.force_login(g.compras)
    url = nuevo._url(g, cemex)
    clave = clave_en_el_pedido_nuevo(guantes)
    envio = nuevo._envio(
        client,
        url,
        robledo,
        **{f"total-{clave}": "3", f"motivo-{clave}": MOTIVO},
        motivo_de_autorizacion=MOTIVO_DE_AUTORIZACION,
    )

    respuesta = client.post(url, envio)

    assert respuesta.status_code == 302
    pedido = Pedido.objects.get()
    [renglon] = pedido.renglones.all()
    assert (renglon.cantidad, renglon.excedente, renglon.motivo_del_excedente) == (
        D("3"),
        D("1"),
        MOTIVO,
    )
    detalle = elemento(_detalle(client, g, pedido), f"[data-detalle-del-insumo=a{guantes.pk}]")
    assert texto(elemento(detalle, "[data-excedente-del-insumo]")) == (
        f"Excedente del pedido 1 par: {MOTIVO}"
    )


def test_sin_excedente_el_detalle_no_lo_muestra(client, g, cemex, robledo):
    a, _ = excedente._caso(g, cemex)
    excedente._pedir(client, g, cemex, robledo, total="4")

    cemento = _del_insumo(_detalle(client, g, Pedido.objects.get()), a)
    assert "data-excedente-del-insumo" not in cemento
    assert "Pedido 4 TON" in texto(elemento(cemento, "[data-linea-del-pedido]"))


# El excedente se escribe en cualquier unidad de compra del insumo (historia 14).


def test_en_atados_de_3_bultos_el_excedente_se_divide_y_al_cancelar_vuelve_lo_requisitado(
    client, g, cemex, robledo
):
    """A 10 y B 5 bultos, cotizados por atado de 3 bultos: lo por pedir es 3.3333333333 y
    1.6666666667 atados, y el «Máx», 5. Con el total en 6, el atado de más se divide en proporción,
    0.6666666667 y 0.3333333333, y se piden 4 y 2 atados. Los orígenes quedan pedidos con sus 10 y
    5 bultos y, al cancelar, vuelven 10 y 5, no 12 y 6."""
    atado = unidades.definir(g.compras, g.insumo("MAT-CEM"), "atado", D("3"))
    a, b = cemento_en_a_y_b(g, cemex, "10", "5", en_ton=False, precio="585", unidad=atado)

    respuesta = excedente._pedir(client, g, cemex, robledo, total="6", motivo=MOTIVO)

    assert respuesta.status_code == 302
    assert excedente._pedido(a, b) == [
        (D("4"), D("0.6666666667"), MOTIVO),
        (D("2"), D("0.3333333333"), MOTIVO),
    ]
    a.refresh_from_db()
    b.refresh_from_db()
    assert (a.cantidad_pedida, b.cantidad_pedida) == (D("10"), D("5"))
    assert (a.estado, b.estado) == (EstadoDeRenglon.PEDIDO, EstadoDeRenglon.PEDIDO)

    pedidos.cancelar(g.compras, Pedido.objects.get(), "Otro proveedor")

    a.refresh_from_db()
    b.refresh_from_db()
    assert (a.por_pedir, b.por_pedir) == (D("10"), D("5"))
