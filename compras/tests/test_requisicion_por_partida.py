"""La pantalla de motivos al enviar, agrupada por partida › lote (#338). La requisición se lee
por insumo: sin enviar (test_requisicion_por_insumo.py) y enviada
(test_requisicion_enviada_por_insumo.py).

En el sintético, el árbol pone en cada lote «Cimentación» antes que «Muros», y los lotes en el
orden Edificio 1, 2, 3 (el Edificio 2 tiene el ID de Opus más chico). Las pruebas capturan en
otro orden para que el de captura, el de pk o el de ID no den el mismo resultado."""

import datetime
import re
from decimal import Decimal as D

import pytest
from django.urls import reverse

from almacen import unidades
from compras import previas, requisiciones
from compras.models import RenglonDeRequisicion
from compras.tests.utiles import arboleda, otro_residente
from presupuesto import ficha_del_lote
from tests.elementos import elemento, elementos, texto_corrido

pytestmark = pytest.mark.django_db

EDIFICIO_1 = "Entrega de Edificio 1 · Manzana 2 · Etapa 1"


@pytest.fixture
def g():
    g = arboleda()
    lote = g.muros(1).lote
    ficha_del_lote.cambiar(
        lote,
        manzana=ficha_del_lote.nueva_manzana(g.obra, "Manzana 2"),
        etapa=ficha_del_lote.nueva_etapa(g.obra, "Etapa 1"),
    )
    return g


def _url(nombre, *args):
    return reverse(f"compras:{nombre}", args=args)


def _atributo(html: str, nombre: str) -> str:
    return re.search(rf'{nombre}="([^"]*)"', html.split(">", 1)[0]).group(1)


def _grupos(html: str) -> list[tuple[str, str, list[str]]]:
    """(partida, lote, claves de sus insumos) de cada grupo de la tabla, en orden."""
    return [
        (
            _atributo(grupo, "data-partida"),
            _atributo(grupo, "data-grupo"),
            [_atributo(fila, "data-clave") for fila in elementos(grupo, "[data-clave]")],
        )
        for grupo in elementos(html, "[data-grupo]")
    ]


def test_los_motivos_al_enviar_salen_con_la_misma_agrupacion(client, g):
    cemento = g.insumo("MAT-CEM")
    otro = otro_residente(g)
    suya = requisiciones.crear(otro, g.obra)
    requisiciones.agregar(suya, [g.muros(1)], cemento, D("3"))
    requisiciones.agregar(suya, [g.muros(2)], cemento, D("3"))
    mia = requisiciones.crear(g.residente, g.obra)
    (en_el_2,) = requisiciones.agregar(mia, [g.muros(2)], cemento, D("2"))
    (cimentacion,) = requisiciones.agregar(mia, [g.cimentacion(1)], cemento, D("1"))
    (en_el_1,) = requisiciones.agregar(mia, [g.muros(1)], cemento, D("2"))
    requisiciones.enviar(otro, suya)
    client.force_login(g.residente)

    respuesta = client.post(_url("enviar", mia.pk))

    assert respuesta.status_code == 200
    tabla = elemento(respuesta.text, "[data-renglones]")
    assert _grupos(tabla) == [
        ("Muros", EDIFICIO_1, ["MAT-CEM"]),
        ("Muros", "Entrega de Edificio 2", ["MAT-CEM"]),
    ]
    grupos = elementos(tabla, "[data-grupo]")
    assert f'name="motivo-{en_el_1.pk}"' in grupos[0]
    assert f'name="motivo-{en_el_2.pk}"' in grupos[1]
    # La cimentación no rebasa: no pide motivo.
    assert f'name="motivo-{cimentacion.pk}"' not in respuesta.text


# «Antes de enviar» dice por cuánto rebasa cada renglón (#758). Caso base: el borrador del
# residente lleva cemento, 4 bulto en Muros del Edificio 1, 4 en Muros del Edificio 2 y 2 en la
# Cimentación del Edificio 1, sin motivo; después otro residente envía R-1 con 1 bulto en Muros
# del Edificio 1 y 2 en Muros del Edificio 2.

AVISO = (
    "Estos renglones rebasan el saldo por requisitar: escribe el motivo. El saldo por requisitar "
    "de esas partidas bajó desde que los agregaste."
)


def _renglones(html: str) -> dict[tuple[str, str], list[str]]:
    """{(partida, lote): lo que dice cada renglón} de la tabla de «Antes de enviar»."""
    tabla = elemento(html, "[data-renglones]")
    return {
        (_atributo(grupo, "data-partida"), _atributo(grupo, "data-grupo")): [
            texto_corrido(fila) for fila in elementos(grupo, "[data-clave]")
        ]
        for grupo in elementos(tabla, "[data-grupo]")
    }


def _caso_base(g, *, en_el_2=("4", None), r1=None):
    """El borrador del caso base y, sin enviar aún, R-1 de otro residente. `en_el_2`: la cantidad
    y la unidad del renglón de Muros del Edificio 2; `r1`: lo que R-1 lleva en Muros, {edificio:
    cantidad en bulto} (por omisión, el caso base). Devuelve el borrador, sus renglones por nombre,
    R-1 y su autor."""
    cemento = g.insumo("MAT-CEM")
    otro = otro_residente(g)
    suya = requisiciones.crear(otro, g.obra)
    for edificio, cantidad in ({1: "1", 2: "2"} if r1 is None else r1).items():
        requisiciones.agregar(suya, [g.muros(edificio)], cemento, D(cantidad))
    mia = requisiciones.crear(g.residente, g.obra)
    (muros_1,) = requisiciones.agregar(mia, [g.muros(1)], cemento, D("4"))
    cantidad, unidad = en_el_2
    (muros_2,) = requisiciones.agregar(mia, [g.muros(2)], cemento, D(cantidad), unidad=unidad)
    (cimentacion,) = requisiciones.agregar(mia, [g.cimentacion(1)], cemento, D("2"))
    renglones = {"muros_1": muros_1, "muros_2": muros_2, "cimentacion": cimentacion}
    return mia, renglones, suya, otro


def test_antes_de_enviar_dice_por_cuanto_rebasa_cada_renglon(client, g):
    mia, renglones, suya, otro = _caso_base(g)
    requisiciones.enviar(otro, suya)
    client.force_login(g.residente)

    respuesta = client.post(_url("enviar", mia.pk))

    assert respuesta.status_code == 200
    assert _renglones(respuesta.text) == {
        ("Muros", EDIFICIO_1): ["Cemento gris: 4 bulto · rebasa por 1 bulto"],
        ("Muros", "Entrega de Edificio 2"): ["Cemento gris: 4 bulto · rebasa por 2 bulto"],
    }
    # La cimentación no rebasa: no sale.
    assert f'name="motivo-{renglones["cimentacion"].pk}"' not in respuesta.text


def test_antes_de_enviar_dice_la_cantidad_en_su_unidad_y_el_exceso_en_la_de_opus(client, g):
    caja = unidades.definir(g.compras, g.insumo("MAT-CEM"), "caja", D("7"))
    mia, _, suya, otro = _caso_base(g, en_el_2=("0.5", caja))
    requisiciones.enviar(otro, suya)
    client.force_login(g.residente)

    respuesta = client.post(_url("enviar", mia.pk))

    renglones = _renglones(respuesta.text)
    assert renglones[("Muros", "Entrega de Edificio 2")] == [
        "Cemento gris: 0.5 caja · rebasa por 1.5 bulto"
    ]
    assert renglones[("Muros", EDIFICIO_1)] == ["Cemento gris: 4 bulto · rebasa por 1 bulto"]


def test_antes_de_enviar_con_un_exceso_de_0_0001(client, g):
    mia, _, suya, otro = _caso_base(g, r1={1: "0.0001"})
    requisiciones.enviar(otro, suya)
    client.force_login(g.residente)

    respuesta = client.post(_url("enviar", mia.pk))

    assert _renglones(respuesta.text) == {
        ("Muros", EDIFICIO_1): ["Cemento gris: 4 bulto · rebasa por 0.0001 bulto"],
    }


def test_antes_de_enviar_escribe_un_exceso_menor_a_0_0001_con_todos_sus_decimales(client, g):
    cemento = g.insumo("MAT-CEM")
    kilo = unidades.definir(g.compras, cemento, "kilo", D("0.02"))
    mia, _, suya, otro = _caso_base(g)
    requisiciones.agregar(suya, [g.cimentacion(3)], cemento, D("0.004"), unidad=kilo)
    requisiciones.agregar(mia, [g.cimentacion(3)], cemento, D("3060.1"), unidad=kilo)
    requisiciones.enviar(otro, suya)
    client.force_login(g.residente)

    respuesta = client.post(_url("enviar", mia.pk))

    renglones = _renglones(respuesta.text)
    assert renglones[("Cimentación", "Entrega de Edificio 3")] == [
        "Cemento gris: 3,060.1 kilo · rebasa por 0.00004 bulto"
    ]
    assert renglones[("Muros", EDIFICIO_1)] == ["Cemento gris: 4 bulto · rebasa por 1 bulto"]


def test_con_un_motivo_en_cada_uno_se_envia_con_el_exceso_que_decia_la_pantalla(client, g):
    mia, renglones, suya, otro = _caso_base(g)
    requisiciones.enviar(otro, suya)
    client.force_login(g.residente)
    muros_1, muros_2 = renglones["muros_1"], renglones["muros_2"]

    respuesta = client.post(
        _url("enviar", mia.pk),
        {f"motivo-{muros_1.pk}": "Merma", f"motivo-{muros_2.pk}": "Desperdicio"},
    )

    assert respuesta.status_code == 302
    excesos = dict(RenglonDeRequisicion.objects.filter(requisicion=mia).values_list("pk", "exceso"))
    assert excesos == {
        muros_1.pk: D("1"),
        muros_2.pk: D("2"),
        renglones["cimentacion"].pk: None,
    }


def _motivos(html: str) -> dict[str, str]:
    """{nombre del campo: lo que trae escrito} de «Antes de enviar»."""
    tabla = elemento(html, "[data-renglones]")
    return dict(re.findall(r'<textarea name="([^"]+)"[^>]*>([^<]*)</textarea>', tabla))


def test_al_regresar_conserva_el_motivo_escrito_y_pide_el_que_falta(client, g):
    """El borrador trae cemento y arena. Otro envío se lleva el saldo del cemento y, mientras se
    escribe ese motivo, otro más se lleva el de la arena."""
    cemento, arena = g.insumo("MAT-CEM"), g.insumo("MAT-ARE")
    otro = otro_residente(g)
    mia = requisiciones.crear(g.residente, g.obra)
    (del_cemento,) = requisiciones.agregar(mia, [g.muros(1)], cemento, D("4"))
    (de_la_arena,) = requisiciones.agregar(mia, [g.muros(1)], arena, D("0.8"))

    def se_lleva(insumo, cantidad):
        suya = requisiciones.crear(otro, g.obra)
        requisiciones.agregar(suya, [g.muros(1)], insumo, D(cantidad))
        requisiciones.enviar(otro, suya)

    client.force_login(g.residente)
    se_lleva(cemento, "1")
    respuesta = client.post(_url("enviar", mia.pk))
    assert _motivos(respuesta.text) == {f"motivo-{del_cemento.pk}": ""}
    se_lleva(arena, "0.3")

    respuesta = client.post(_url("enviar", mia.pk), {f"motivo-{del_cemento.pk}": "Merma"})

    escritos = _motivos(respuesta.text)
    assert escritos == {f"motivo-{del_cemento.pk}": "Merma", f"motivo-{de_la_arena.pk}": ""}
    client.post(_url("enviar", mia.pk), escritos | {f"motivo-{de_la_arena.pk}": "Desperdicio"})
    mia.refresh_from_db()
    assert not mia.sin_enviar
    assert set(mia.renglones.values_list("exceso", "motivo_de_exceso")) == {
        (D("1"), "Merma"),
        (D("0.3"), "Desperdicio"),
    }


def test_al_regresar_conserva_el_escrito_del_que_ya_tenia_motivo_guardado(client, g):
    """El cemento guarda «Merma» en los Edificios 1 y 2 y rebasa en los dos; al enviar se escribe
    otro solo en el del 1. Falta el de la arena: vuelve con lo escrito, sin el del 2, que vale."""
    cemento, arena = g.insumo("MAT-CEM"), g.insumo("MAT-ARE")
    otro = otro_residente(g)
    mia = requisiciones.crear(g.residente, g.obra)
    (del_1,) = requisiciones.agregar(mia, [g.muros(1)], cemento, D("4"), motivo="Merma")
    requisiciones.agregar(mia, [g.muros(2)], cemento, D("4"), motivo="Merma")
    (de_la_arena,) = requisiciones.agregar(mia, [g.muros(1)], arena, D("0.8"))
    suya = requisiciones.crear(otro, g.obra)
    for edificio in (1, 2):
        requisiciones.agregar(suya, [g.muros(edificio)], cemento, D("1"))
    requisiciones.agregar(suya, [g.muros(1)], arena, D("0.3"))
    requisiciones.enviar(otro, suya)
    client.force_login(g.residente)

    respuesta = client.post(_url("enviar", mia.pk), {f"motivo-{del_1.pk}": "Desperdicio"})

    escritos = _motivos(respuesta.text)
    assert escritos == {f"motivo-{del_1.pk}": "Desperdicio", f"motivo-{de_la_arena.pk}": ""}


def test_al_regresar_ya_no_pide_el_motivo_del_que_dejo_de_rebasar(client, g):
    """Mientras se escribe el motivo del cemento, quien se llevó su saldo cancela y otro envío se
    lleva el de la arena: vuelve pidiendo solo el de la arena."""
    cemento, arena = g.insumo("MAT-CEM"), g.insumo("MAT-ARE")
    otro = otro_residente(g)
    mia = requisiciones.crear(g.residente, g.obra)
    (del_cemento,) = requisiciones.agregar(mia, [g.muros(1)], cemento, D("4"))
    (de_la_arena,) = requisiciones.agregar(mia, [g.muros(1)], arena, D("0.8"))

    def se_lleva(insumo, cantidad):
        suya = requisiciones.crear(otro, g.obra)
        requisiciones.agregar(suya, [g.muros(1)], insumo, D(cantidad))
        requisiciones.enviar(otro, suya)
        return suya

    del_otro = se_lleva(cemento, "1")
    client.force_login(g.residente)
    respuesta = client.post(_url("enviar", mia.pk))
    assert _motivos(respuesta.text) == {f"motivo-{del_cemento.pk}": ""}
    requisiciones.cancelar(otro, del_otro, "Ya no se ocupa")
    se_lleva(arena, "0.3")

    respuesta = client.post(_url("enviar", mia.pk), {f"motivo-{del_cemento.pk}": "Merma"})

    assert _motivos(respuesta.text) == {f"motivo-{de_la_arena.pk}": ""}


def test_al_regresar_con_un_error_dice_la_misma_cifra(client, g):
    mia, renglones, suya, otro = _caso_base(g)
    requisiciones.enviar(otro, suya)
    client.force_login(g.residente)

    respuesta = client.post(_url("enviar", mia.pk), {f"motivo-{renglones['muros_1'].pk}": "Merma"})

    assert respuesta.status_code == 200
    assert _renglones(respuesta.text) == {
        ("Muros", EDIFICIO_1): ["Cemento gris: 4 bulto · rebasa por 1 bulto Merma"],
        ("Muros", "Entrega de Edificio 2"): ["Cemento gris: 4 bulto · rebasa por 2 bulto"],
    }


def test_el_aviso_de_antes_de_enviar_dice_que_el_saldo_bajo(client, g):
    mia, _, suya, otro = _caso_base(g)
    requisiciones.enviar(otro, suya)
    client.force_login(g.residente)

    respuesta = client.post(_url("enviar", mia.pk))

    assert texto_corrido(elemento(respuesta.text, "[data-aviso-de-motivos]")) == AVISO
    assert "Desde que los agregaste se requisitó más en esas partidas." not in respuesta.text


def test_con_una_compra_previa_el_aviso_dice_lo_mismo(client, g):
    mia, _, _, _ = _caso_base(g, r1={})
    previas.guardar(
        g.compras,
        g.obra,
        {
            "clave": "MAT-CEM",
            "cantidad": D("1"),
            "unidad": "bulto",
            "precio": 200,
            "fecha": datetime.date(2026, 8, 1),
            "partida": g.muros(1),
        },
    )
    client.force_login(g.residente)

    respuesta = client.post(_url("enviar", mia.pk))

    assert _renglones(respuesta.text) == {
        ("Muros", EDIFICIO_1): ["Cemento gris: 4 bulto · rebasa por 1 bulto"],
    }
    assert texto_corrido(elemento(respuesta.text, "[data-aviso-de-motivos]")) == AVISO
