"""Crear un pedido con excedente (spec #78, ticket #79): el total del insumo puede pasar de lo por
pedir de sus renglones si los completa a todos, con un motivo. Lo que cubre lo por pedir se reparte
en orden; el excedente, en proporción a lo por pedir de cada renglón, con el residuo de decimales
al último (enmienda del 2026-12-10 al ADR 0027). Cada renglón de pedido guarda su parte y el
motivo; al apartar, cada origen aparta solo lo suyo y queda «Pedido».

El caso: el cemento en TON, con dos renglones en el pedido a Cemex: **A**, de R-1 (la requisición
más antigua) en Muros E1, y **B**, de R-2 en Muros E2; 3 y 1 TON por pedir, salvo donde se dice
otra cosa. Cemex lo cotiza a $195 la TON."""

import dataclasses
from decimal import Decimal as D

import pytest

from compras import pedidos, saldo
from compras.models import EstadoDeRenglon, Pedido, RenglonDeRequisicion
from compras.tests import test_pedido_nuevo_por_insumo as nuevo
from compras.tests import test_requisicion_enviada_por_insumo as requisicion
from compras.tests.utiles import (
    MOTIVO_DE_AUTORIZACION,
    MOTIVO_DEL_EXCEDENTE,
    cantidad_en_el_pedido_nuevo,
    cemento_en_a_y_b,
    clave_en_el_pedido_nuevo,
    requisitar,
)
from tests.elementos import elemento, texto

pytestmark = pytest.mark.django_db

g, robledo, cemex = nuevo.g, nuevo.robledo, nuevo.cemex

MOTIVO = MOTIVO_DEL_EXCEDENTE


def _caso(g, cemex, a: str = "3", b: str | None = "1") -> tuple:
    """A (R-1, Muros E1) y B (R-2, Muros E2) con `a` y `b` TON por pedir; sin `b`, solo A.
    Da (A, B) como renglones de requisición (B None sin él)."""
    return cemento_en_a_y_b(g, cemex, a, b)


def _pedir(client, g, cemex, robledo, **cambios):
    """Compras manda el pedido nuevo a Cemex con `cambios` sobre lo que abre la pantalla; `total`
    y `motivo` van a los campos del cemento."""
    client.force_login(g.compras)
    url = nuevo._url(g, cemex)
    clave = clave_en_el_pedido_nuevo(g.insumo("MAT-CEM"))
    for campo in ("total", "motivo"):
        if campo in cambios:
            cambios[f"{campo}-{clave}"] = cambios.pop(campo)
    cambios.setdefault("motivo_de_autorizacion", MOTIVO_DE_AUTORIZACION)
    return client.post(url, nuevo._envio(client, url, robledo, **cambios))


def _pedido(*origenes) -> list[tuple[D, D, str]]:
    """De cada origen, en ese orden, su renglón del pedido: (cantidad, excedente, motivo)."""
    pedido = Pedido.objects.get()
    return [
        (r.cantidad, r.excedente, r.motivo_del_excedente)
        for o in origenes
        for r in pedido.renglones.filter(renglon_de_requisicion=o)
    ]


def _errores(respuesta) -> dict:
    return respuesta.context["form"].errors


def _motivo_del_cemento(g) -> str:
    return f"motivo-{clave_en_el_pedido_nuevo(g.insumo('MAT-CEM'))}"


# El excedente se divide en proporción a lo por pedir de cada renglón; el residuo, al último.


def test_se_piden_5_de_3_y_1(client, g, cemex, robledo):
    a, b = _caso(g, cemex)

    respuesta = _pedir(client, g, cemex, robledo, total="5", motivo=MOTIVO)

    assert respuesta.status_code == 302
    assert _pedido(a, b) == [(D("3.75"), D("0.75"), MOTIVO), (D("1.25"), D("0.25"), MOTIVO)]


def test_se_piden_4_de_2_5_y_1_2_y_la_suma_da_exactamente_4(client, g, cemex, robledo):
    """En partes iguales saldría 2.65 y 1.35; todo al último, 2.5 y 1.5."""
    a, b = _caso(g, cemex, "2.5", "1.2")

    respuesta = _pedir(client, g, cemex, robledo, total="4", motivo=MOTIVO)

    assert respuesta.status_code == 302
    pedido = _pedido(a, b)
    assert [cantidad for cantidad, _, _ in pedido] == [D("2.7027027027"), D("1.2972972973")]
    assert sum(cantidad for cantidad, _, _ in pedido) == D("4")
    assert [excedente for _, excedente, _ in pedido] == [D("0.2027027027"), D("0.0972972973")]


def test_un_solo_renglon_con_3_se_piden_3_4(client, g, cemex, robledo):
    a, _ = _caso(g, cemex, "3", None)

    respuesta = _pedir(client, g, cemex, robledo, total="3.4", motivo=MOTIVO)

    assert respuesta.status_code == 302
    assert _pedido(a) == [(D("3.4"), D("0.4"), MOTIVO)]


def test_se_piden_exactamente_4_sin_excedente_y_sin_motivo(client, g, cemex, robledo):
    a, b = _caso(g, cemex)

    respuesta = _pedir(client, g, cemex, robledo, total="4")

    assert respuesta.status_code == 302
    assert _pedido(a, b) == [(D("3"), D("0"), ""), (D("1"), D("0"), "")]


def test_sin_excedente_el_motivo_escrito_no_se_guarda(client, g, cemex, robledo):
    a, b = _caso(g, cemex)

    respuesta = _pedir(client, g, cemex, robledo, total="4", motivo=MOTIVO)

    assert respuesta.status_code == 302
    assert _pedido(a, b) == [(D("3"), D("0"), ""), (D("1"), D("0"), "")]


def test_un_renglon_que_las_partidas_dejan_fuera_no_recibe_excedente(client, g, cemex, robledo):
    """B en cero en su partida y el total en 3.4: el pedido lleva solo a A, que se completa; el
    excedente es todo suyo. En orden, sobre los dos, saldría A 3 y B 0.4."""
    a, b = _caso(g, cemex)

    respuesta = _pedir(
        client,
        g,
        cemex,
        robledo,
        total="3.4",
        motivo=MOTIVO,
        **{cantidad_en_el_pedido_nuevo(a): "3", cantidad_en_el_pedido_nuevo(b): "0"},
    )

    assert respuesta.status_code == 302
    assert _pedido(a, b) == [(D("3.4"), D("0.4"), MOTIVO)]
    b.refresh_from_db()
    assert b.por_pedir == D("1")


def test_con_las_dos_partidas_el_mismo_total_de_menos_se_reparte_en_orden(
    client, g, cemex, robledo
):
    """El control del de arriba: con B en su partida, 3.4 no completa a los dos y no hay
    excedente."""
    a, b = _caso(g, cemex)

    respuesta = _pedir(client, g, cemex, robledo, total="3.4")

    assert respuesta.status_code == 302
    assert _pedido(a, b) == [(D("3"), D("0"), ""), (D("0.4"), D("0"), "")]


def test_un_total_bajo_el_maximo_de_una_partida_en_dos_requisiciones_no_es_excedente(
    client, g, cemex, robledo
):
    """R-1 con 3 y R-2 con 1 en la misma partida y lote: un solo campo, con «Máx» 4. Sin
    JavaScript, el campo en 3 y el total en 3.4: R-1 3 y R-2 0.4, sin excedente ni motivo. Lo que
    va en el pedido lo dice el campo, no la parte de cada requisición: si R-2 quedara fuera porque
    de los 3 del campo no le toca nada, los 3.4 serían excedente de R-1 y pedirían motivo."""
    _caso(g, cemex, "3", None)
    requisitar(g, (g.muros(1), "MAT-CEM", "1"))  # R-2, en la misma partida y lote que R-1
    r1, r2 = RenglonDeRequisicion.objects.filter(insumo=g.insumo("MAT-CEM")).order_by("pk")
    assert cantidad_en_el_pedido_nuevo(r1) == cantidad_en_el_pedido_nuevo(r2)

    respuesta = _pedir(
        client, g, cemex, robledo, total="3.4", **{cantidad_en_el_pedido_nuevo(r1): "3"}
    )

    assert respuesta.status_code == 302
    assert _pedido(r1, r2) == [(D("3"), D("0"), ""), (D("0.4"), D("0"), "")]


def test_con_todas_las_partidas_en_cero_el_total_va_sobre_todos(client, g, cemex, robledo):
    a, b = _caso(g, cemex)

    respuesta = _pedir(
        client,
        g,
        cemex,
        robledo,
        total="5",
        motivo=MOTIVO,
        **{cantidad_en_el_pedido_nuevo(a): "0", cantidad_en_el_pedido_nuevo(b): "0"},
    )

    assert respuesta.status_code == 302
    assert _pedido(a, b) == [(D("3.75"), D("0.75"), MOTIVO), (D("1.25"), D("0.25"), MOTIVO)]


def _motivo_en_la_pantalla(html: str) -> str:
    """La etiqueta de apertura del lugar del motivo del excedente del cemento."""
    return elemento(html, "[data-motivo-del-excedente]").split(">", 1)[0]


def test_el_motivo_abre_oculto(client, g, cemex):
    _caso(g, cemex)
    client.force_login(g.compras)

    html = client.get(nuevo._url(g, cemex)).text

    assert "hidden" in _motivo_en_la_pantalla(html)


def test_sin_motivo_el_motivo_sale_con_su_error(client, g, cemex, robledo):
    """El control del de arriba: sin JavaScript, el envío sin motivo lo enseña con su error."""
    _caso(g, cemex)

    respuesta = _pedir(client, g, cemex, robledo, total="5")

    assert "hidden" not in _motivo_en_la_pantalla(respuesta.text)
    assert "Pides más de lo por pedir: escribe por qué." in texto(
        elemento(respuesta.text, "[data-motivo-del-excedente]")
    )


def test_con_otro_error_el_motivo_ya_escrito_sigue_a_la_vista(client, g, cemex, robledo):
    """Sin JavaScript, el pedido regresa por otro error (un uso del CFDI que no existe): el motivo
    del excedente no tiene error, pero lo escrito no se esconde."""
    _caso(g, cemex)

    respuesta = _pedir(client, g, cemex, robledo, total="5", motivo=MOTIVO, uso_del_cfdi="X99")

    assert respuesta.status_code == 200
    assert list(_errores(respuesta)) == ["uso_del_cfdi"]
    assert "hidden" not in _motivo_en_la_pantalla(respuesta.text)
    assert MOTIVO in texto(elemento(respuesta.text, "[data-motivo-del-excedente]"))


# Pedir con excedente exige motivo.


def test_5_sin_motivo_se_rechaza(client, g, cemex, robledo):
    _caso(g, cemex)

    respuesta = _pedir(client, g, cemex, robledo, total="5")

    assert respuesta.status_code == 200
    assert not Pedido.objects.exists()
    assert list(_errores(respuesta)) == [_motivo_del_cemento(g)]


def test_5_con_un_motivo_de_solo_espacios_se_rechaza(client, g, cemex, robledo):
    _caso(g, cemex)

    respuesta = _pedir(client, g, cemex, robledo, total="5", motivo="   ")

    assert respuesta.status_code == 200
    assert not Pedido.objects.exists()
    assert list(_errores(respuesta)) == [_motivo_del_cemento(g)]


def test_5_con_motivo_se_crea(client, g, cemex, robledo):
    """El control de los dos de arriba."""
    _caso(g, cemex)

    respuesta = _pedir(client, g, cemex, robledo, total="5", motivo=MOTIVO)

    assert respuesta.status_code == 302
    assert Pedido.objects.count() == 1


def test_4_sin_motivo_se_crea(client, g, cemex, robledo):
    _caso(g, cemex)

    respuesta = _pedir(client, g, cemex, robledo, total="4")

    assert respuesta.status_code == 302
    assert Pedido.objects.count() == 1


# Los orígenes quedan «Pedido» con lo requisitado, no con lo pedido.


def test_se_piden_5_y_los_origenes_quedan_pedidos_con_lo_requisitado(client, g, cemex, robledo):
    a, b = _caso(g, cemex)

    _pedir(client, g, cemex, robledo, total="5", motivo=MOTIVO)

    a.refresh_from_db()
    b.refresh_from_db()
    assert (a.por_pedir, b.por_pedir) == (D("0"), D("0"))
    assert (a.cantidad_pedida, b.cantidad_pedida) == (D("3"), D("1"))  # no 3.75 ni 1.25
    assert (a.estado, b.estado) == (EstadoDeRenglon.PEDIDO, EstadoDeRenglon.PEDIDO)


def test_la_requisicion_dice_pedido_con_lo_requisitado_sin_el_excedente(client, g, cemex, robledo):
    """Historia 24: el renglón de A en R-1 dice «Pedido» con sus 3 TON, como sin excedente."""
    a, _ = _caso(g, cemex)
    _pedir(client, g, cemex, robledo, total="5", motivo=MOTIVO)
    client.force_login(g.residente)

    html = requisicion._pantalla(client, a.requisicion, insumo=a.insumo_id, lote=a.lote_id)

    assert requisicion._renglones(html) == [("Muros", "3 TON", "Pedido")]
    assert "3.75" not in html
    assert "xcedente" not in html
    assert MOTIVO not in html


def test_el_excedente_no_cambia_el_saldo_por_requisitar(client, g, cemex, robledo):
    """Historia 26: Muros E1 explota 4 y A requisitó 3; pedir 3.75 lo deja en 1, no en 0.25."""
    _caso(g, cemex)
    assert saldo.de(g.muros(1), g.insumo("MAT-CEM")).por_requisitar == D("1")

    _pedir(client, g, cemex, robledo, total="5", motivo=MOTIVO)

    assert Pedido.objects.count() == 1
    assert saldo.de(g.muros(1), g.insumo("MAT-CEM")).por_requisitar == D("1")


def test_el_mismo_envio_con_excedente_dos_veces_crea_un_solo_pedido(client, g, cemex, robledo):
    """Historia 34: el segundo envío del mismo formulario (spec #61) lleva al pedido del primero."""
    a, b = _caso(g, cemex)
    client.force_login(g.compras)
    url = nuevo._url(g, cemex)
    envio = nuevo._envio(
        client,
        url,
        robledo,
        **{
            f"total-{clave_en_el_pedido_nuevo(g.insumo('MAT-CEM'))}": "5",
            _motivo_del_cemento(g): MOTIVO,
            "motivo_de_autorizacion": MOTIVO_DE_AUTORIZACION,
        },
    )

    primero = client.post(url, envio)
    segundo = client.post(url, envio)

    assert (primero.status_code, segundo.status_code) == (302, 302)
    assert segundo.url == primero.url
    assert Pedido.objects.count() == 1
    assert _pedido(a, b) == [(D("3.75"), D("0.75"), MOTIVO), (D("1.25"), D("0.25"), MOTIVO)]


# Un renglón no puede llevar más de lo suyo si otro se queda corto.


def test_a_3_5_y_b_0_5_se_rechaza(client, g, cemex, robledo):
    a, b = _caso(g, cemex)

    respuesta = _pedir(
        client,
        g,
        cemex,
        robledo,
        **{cantidad_en_el_pedido_nuevo(a): "3.5", cantidad_en_el_pedido_nuevo(b): "0.5"},
    )

    assert respuesta.status_code == 200
    assert not Pedido.objects.exists()
    [error] = _errores(respuesta)[cantidad_en_el_pedido_nuevo(a)]
    assert error.startswith("Rebasa lo por pedir")


def test_a_3_5_y_b_0_5_con_el_total_en_4_tambien_se_rechaza(client, g, cemex, robledo):
    """El total dice lo mismo que las partidas: mandan las partidas, y A rebasa lo suyo."""
    a, b = _caso(g, cemex)

    respuesta = _pedir(
        client,
        g,
        cemex,
        robledo,
        total="4",
        motivo=MOTIVO,
        **{cantidad_en_el_pedido_nuevo(a): "3.5", cantidad_en_el_pedido_nuevo(b): "0.5"},
    )

    assert respuesta.status_code == 200
    assert not Pedido.objects.exists()
    assert "Rebasa lo por pedir" in _errores(respuesta)[cantidad_en_el_pedido_nuevo(a)][0]


def test_a_3_y_b_1_en_las_partidas_se_crea(client, g, cemex, robledo):
    """El control de los de arriba: cada partida con lo suyo."""
    a, b = _caso(g, cemex)

    respuesta = _pedir(
        client,
        g,
        cemex,
        robledo,
        **{cantidad_en_el_pedido_nuevo(a): "3", cantidad_en_el_pedido_nuevo(b): "1"},
    )

    assert respuesta.status_code == 302
    assert _pedido(a, b) == [(D("3"), D("0"), ""), (D("1"), D("0"), "")]


# La revisión en la base (`pedidos.crear`, `comprometido.apartar`): lo de más solo pasa si es
# exactamente el excedente declarado del renglón, con su motivo.


def _propuesta(g, cemex) -> tuple[pedidos.Renglon, pedidos.Renglon]:
    a, b = sorted(pedidos.propuesta(g.obra, cemex), key=lambda r: r.fila.partida == g.muros(2))
    return a, b


def _crear(g, cemex, robledo, renglones):
    return pedidos.crear(
        g.compras,
        g.obra,
        cemex,
        robledo,
        renglones,
        motivo_de_autorizacion=MOTIVO_DE_AUTORIZACION,
    )


def test_crear_con_el_excedente_declarado_aparta_solo_lo_requisitado(g, cemex, robledo):
    a, b = _caso(g, cemex)
    en_a, en_b = _propuesta(g, cemex)

    _crear(
        g,
        cemex,
        robledo,
        [
            dataclasses.replace(
                en_a, cantidad=D("3.75"), excedente=D("0.75"), motivo_del_excedente=MOTIVO
            ),
            dataclasses.replace(
                en_b, cantidad=D("1.25"), excedente=D("0.25"), motivo_del_excedente=MOTIVO
            ),
        ],
    )

    a.refresh_from_db()
    b.refresh_from_db()
    assert (a.cantidad_pedida, a.estado) == (D("3"), EstadoDeRenglon.PEDIDO)
    assert (b.cantidad_pedida, b.estado) == (D("1"), EstadoDeRenglon.PEDIDO)


def test_crear_un_renglon_de_mas_sin_excedente_declarado_se_rechaza(g, cemex, robledo):
    a, _ = _caso(g, cemex)
    en_a, en_b = _propuesta(g, cemex)

    with pytest.raises(pedidos.PedidoRechazado, match="solo faltan por pedir 3"):
        _crear(
            g,
            cemex,
            robledo,
            [
                dataclasses.replace(en_a, cantidad=D("3.5")),
                dataclasses.replace(en_b, cantidad=D("0.5")),
            ],
        )

    assert not Pedido.objects.exists()
    a.refresh_from_db()
    assert a.por_pedir == D("3")


def test_crear_con_un_excedente_mayor_que_lo_de_mas_se_rechaza(g, cemex, robledo):
    """A lleva 3.5 y declara 0.75 de excedente: aparta 2.75 y se queda corto."""
    _caso(g, cemex)
    en_a, _ = _propuesta(g, cemex)

    with pytest.raises(pedidos.PedidoRechazado, match="excedente"):
        _crear(
            g,
            cemex,
            robledo,
            [
                dataclasses.replace(
                    en_a, cantidad=D("3.5"), excedente=D("0.75"), motivo_del_excedente=MOTIVO
                )
            ],
        )

    assert not Pedido.objects.exists()


def test_crear_con_un_excedente_menor_que_lo_de_mas_se_rechaza(g, cemex, robledo):
    """A lleva 3.75 y declara 0.5 de excedente: aparta 3.25 de 3."""
    _caso(g, cemex)
    en_a, _ = _propuesta(g, cemex)

    with pytest.raises(pedidos.PedidoRechazado, match="solo faltan por pedir 3"):
        _crear(
            g,
            cemex,
            robledo,
            [
                dataclasses.replace(
                    en_a, cantidad=D("3.75"), excedente=D("0.5"), motivo_del_excedente=MOTIVO
                )
            ],
        )

    assert not Pedido.objects.exists()


def test_crear_con_excedente_sin_motivo_se_rechaza(g, cemex, robledo):
    _caso(g, cemex)
    en_a, _ = _propuesta(g, cemex)

    with pytest.raises(pedidos.PedidoRechazado, match="por qué"):
        _crear(
            g,
            cemex,
            robledo,
            [dataclasses.replace(en_a, cantidad=D("3.75"), excedente=D("0.75"))],
        )

    assert not Pedido.objects.exists()


def test_crear_con_excedente_y_un_motivo_de_solo_espacios_se_rechaza(g, cemex, robledo):
    """Sin pasar por el formulario, que ya recorta el motivo."""
    _caso(g, cemex)
    en_a, _ = _propuesta(g, cemex)

    with pytest.raises(pedidos.PedidoRechazado, match="por qué"):
        _crear(
            g,
            cemex,
            robledo,
            [
                dataclasses.replace(
                    en_a, cantidad=D("3.75"), excedente=D("0.75"), motivo_del_excedente="   "
                )
            ],
        )

    assert not Pedido.objects.exists()


def test_crear_guarda_el_motivo_del_excedente_sin_los_espacios_de_las_orillas(g, cemex, robledo):
    """El control del de arriba: con algo escrito entre los espacios, se crea y se guarda eso."""
    a, _ = _caso(g, cemex)
    en_a, _ = _propuesta(g, cemex)

    _crear(
        g,
        cemex,
        robledo,
        [
            dataclasses.replace(
                en_a,
                cantidad=D("3.75"),
                excedente=D("0.75"),
                motivo_del_excedente=f"  {MOTIVO}\n",
            )
        ],
    )

    assert _pedido(a) == [(D("3.75"), D("0.75"), MOTIVO)]


@pytest.mark.parametrize("excedente", ["-0.1", "3.75"])
def test_crear_con_un_excedente_negativo_o_de_toda_la_cantidad_se_rechaza(
    g, cemex, robledo, excedente
):
    _caso(g, cemex)
    en_a, _ = _propuesta(g, cemex)

    with pytest.raises(pedidos.PedidoRechazado, match="excedente"):
        _crear(
            g,
            cemex,
            robledo,
            [
                dataclasses.replace(
                    en_a, cantidad=D("3.75"), excedente=D(excedente), motivo_del_excedente=MOTIVO
                )
            ],
        )

    assert not Pedido.objects.exists()


def test_crear_guarda_el_motivo_solo_en_el_renglon_con_excedente(g, cemex, robledo):
    """«Vacío sin excedente» (`RenglonDePedido.motivo_del_excedente`): A va justo con lo suyo y,
    aunque traiga el motivo, no lo guarda; B, con excedente, sí."""
    a, b = _caso(g, cemex)
    en_a, en_b = _propuesta(g, cemex)

    _crear(
        g,
        cemex,
        robledo,
        [
            dataclasses.replace(en_a, motivo_del_excedente=MOTIVO),
            dataclasses.replace(
                en_b, cantidad=D("1.25"), excedente=D("0.25"), motivo_del_excedente=MOTIVO
            ),
        ],
    )

    assert _pedido(a, b) == [(D("3"), D("0"), ""), (D("1.25"), D("0.25"), MOTIVO)]


def test_crear_con_dos_motivos_en_el_mismo_insumo_se_rechaza(g, cemex, robledo):
    """El motivo es del insumo: el mismo en todos sus renglones con excedente, porque el detalle
    del pedido y la sección de autorización leen uno (`InsumoDelPedido.motivo_del_excedente`).
    El control, con el mismo motivo, se crea:
    `test_crear_con_el_excedente_declarado_aparta_solo_lo_requisitado`."""
    _caso(g, cemex)
    en_a, en_b = _propuesta(g, cemex)

    with pytest.raises(pedidos.PedidoRechazado, match="un solo motivo"):
        _crear(
            g,
            cemex,
            robledo,
            [
                dataclasses.replace(
                    en_a, cantidad=D("3.75"), excedente=D("0.75"), motivo_del_excedente=MOTIVO
                ),
                dataclasses.replace(
                    en_b, cantidad=D("1.25"), excedente=D("0.25"), motivo_del_excedente="Por tarima"
                ),
            ],
        )

    assert not Pedido.objects.exists()
