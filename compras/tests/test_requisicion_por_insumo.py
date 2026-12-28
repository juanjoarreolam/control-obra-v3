"""La requisición sin enviar se lee por insumo (#631): a la izquierda sus insumos; a la derecha,
arriba los lotes del insumo elegido y abajo sus partidas.

En el sintético, el árbol pone en cada lote «Cimentación» antes que «Muros», y los lotes en el
orden Edificio 1, 2, 3 (el Edificio 2 tiene el ID de Opus más chico). El borrador se captura en
otro orden, para que el de captura o el de pk no den el mismo resultado: cemento gris (MAT-CEM)
1 bulto en «Muros» del Edificio 2, 2 bulto en «Muros» del Edificio 1 y 3 bulto en «Cimentación»
del Edificio 1; arena (MAT-ARE) 0.1 m3 en «Muros» del Edificio 1."""

import datetime
import re
from decimal import Decimal as D

import pytest
from django.db import connection
from django.test.utils import CaptureQueriesContext
from django.urls import reverse

from almacen import unidades
from compras import propuestas, requisiciones
from compras.propuestas import Propuesto
from compras.tests.utiles import arboleda, lecturas_de_la_explosion, renglon_repetido
from obras.tests.utiles import asignar, crear_usuario
from presupuesto import partidas, vigente
from presupuesto.tests.utiles import (
    de_otro_archivo,
    modificado_en_opus,
    muros_del_3_en_el_edificio_4,
    publicar_sintetico,
    renglon_de_opus,
)
from tests.elementos import elemento, elementos, texto

pytestmark = pytest.mark.django_db


@pytest.fixture
def g():
    return arboleda()


def _borrador(g):
    cemento, arena = g.insumo("MAT-CEM"), g.insumo("MAT-ARE")
    borrador = requisiciones.crear(g.residente, g.obra)
    requisiciones.agregar(borrador, [g.muros(2)], cemento, D("1"))
    requisiciones.agregar(borrador, [g.muros(1)], cemento, D("2"))
    requisiciones.agregar(borrador, [g.cimentacion(1)], cemento, D("3"))
    requisiciones.agregar(borrador, [g.muros(1)], arena, D("0.1"))
    return borrador


def _pantalla(client, requisicion, **en_la_direccion) -> str:
    url = reverse("compras:requisicion", args=[requisicion.pk])
    respuesta = client.get(url, en_la_direccion)
    assert respuesta.status_code == 200
    return respuesta.text


def _insumos(html: str) -> list[str]:
    """Cada insumo de la lista, como se lee."""
    return [
        texto(insumo) for insumo in elementos(elemento(html, "[data-insumos]"), "[data-insumo]")
    ]


def _filas(html: str, tabla: str, fila: str) -> list[tuple[str, str]]:
    """(nombre, cantidad) de cada `fila` de la `tabla`, como se leen."""
    return [
        (texto(elemento(una, "[data-nombre]")), texto(elemento(una, "[data-cantidad]")))
        for una in elementos(elemento(html, f"[{tabla}]"), f"[{fila}]")
    ]


def _lotes(html: str) -> list[tuple[str, str]]:
    return _filas(html, "data-lotes", "data-lote")


def _partidas(html: str) -> list[tuple[str, str]]:
    return _filas(html, "data-partidas", "data-partida")


def _elegido(html: str) -> str:
    """El insumo que pinta la derecha y su lote marcado en la tabla de lotes."""
    lotes = elementos(elemento(html, "[data-lotes]"), "[data-lote]")
    (marcado,) = [lote for lote in lotes if 'aria-current="true"' in lote.split(">", 1)[0]]
    return (
        f"{texto(elemento(html, '#insumo-elegido'))} · {texto(elemento(marcado, '[data-nombre]'))}"
    )


def test_la_lista_de_insumos_va_por_clave_con_su_total_sus_lotes_y_sus_partidas(client, g):
    borrador = _borrador(g)
    client.force_login(g.residente)

    html = _pantalla(client, borrador)

    # El cemento se capturó primero; «Muros» en los Edificios 1 y 2 es una partida.
    assert _insumos(html) == [
        "Arena MAT-ARE 0.1 m3 1 lote · 1 partida",
        "Cemento gris MAT-CEM 6 bulto 2 lotes · 2 partidas",
    ]


def test_con_renglones_en_unidades_distintas_el_total_va_en_la_de_opus(client, g):
    cemento = g.insumo("MAT-CEM")
    kilo = unidades.definir(g.compras, cemento, "kilo", D("0.02"))
    borrador = requisiciones.crear(g.residente, g.obra)
    requisiciones.agregar(borrador, [g.muros(1)], cemento, D("2"))
    requisiciones.agregar(borrador, [g.cimentacion(1)], cemento, D("150"), unidad=kilo)
    client.force_login(g.residente)

    html = _pantalla(client, borrador)
    assert _insumos(html) == ["Cemento gris MAT-CEM 5 bulto 1 lote · 2 partidas"]
    assert _lotes(html) == [("Todos los lotes 1", "5 bulto"), ("Entrega de Edificio 1", "5 bulto")]

    # Cada renglón, en su unidad; el de compra, con su equivalente en la de Opus.
    html = _pantalla(client, borrador, insumo=cemento.pk, lote=g.muros(1).lote_id)
    assert _partidas(html) == [("Cimentación", "150 kilo = 3 bulto"), ("Muros", "2 bulto")]


def test_con_todos_sus_renglones_en_la_misma_unidad_de_compra_el_total_va_en_ella(client, g):
    cemento = g.insumo("MAT-CEM")
    kilo = unidades.definir(g.compras, cemento, "kilo", D("0.02"))
    borrador = requisiciones.crear(g.residente, g.obra)
    requisiciones.agregar(borrador, [g.muros(1)], cemento, D("100"), unidad=kilo)
    requisiciones.agregar(borrador, [g.cimentacion(1)], cemento, D("150"), unidad=kilo)
    client.force_login(g.residente)

    html = _pantalla(client, borrador)

    assert _insumos(html) == ["Cemento gris MAT-CEM 250 kilo 1 lote · 2 partidas"]
    assert _partidas(html) == [("Cimentación · 1 lote", "150 kilo"), ("Muros · 1 lote", "100 kilo")]


def test_sin_renglones_pide_el_primer_insumo_y_no_pinta_ninguna_lista(client, g):
    vacio = requisiciones.crear(g.residente, g.obra)
    client.force_login(g.residente)

    html = _pantalla(client, vacio)

    assert texto(elemento(html, "[data-vacio]")) == "Agrega el primer insumo."
    assert "data-insumos" not in html and "data-lotes" not in html
    assert "data-partidas" not in html and "data-renglones" not in html


def test_los_lotes_del_insumo_van_en_el_orden_del_arbol_con_todos_los_lotes_primero(client, g):
    borrador = _borrador(g)
    cemento, arena = g.insumo("MAT-CEM"), g.insumo("MAT-ARE")
    client.force_login(g.residente)

    # El Edificio 1 antes que el 2, aunque se capturó después.
    assert _lotes(_pantalla(client, borrador, insumo=cemento.pk)) == [
        ("Todos los lotes 2", "6 bulto"),
        ("Entrega de Edificio 1", "5 bulto"),
        ("Entrega de Edificio 2", "1 bulto"),
    ]
    # La arena no está en el Edificio 2: no sale.
    assert _lotes(_pantalla(client, borrador, insumo=arena.pk)) == [
        ("Todos los lotes 1", "0.1 m3"),
        ("Entrega de Edificio 1", "0.1 m3"),
    ]


def test_lo_cargado_a_un_presupuesto_sin_lotes_va_en_un_renglon_con_su_nombre(client, g):
    urbanizacion = publicar_sintetico(g.obra, de_otro_archivo()).presupuesto
    control = crear_usuario("control-de-la-urbanizacion")
    asignar(control, "control-de-obra", g.obra)
    partidas.elegir(control, urbanizacion, [renglon_de_opus(urbanizacion, 20)], {})
    (calle,) = vigente.partidas(urbanizacion)
    cemento = g.insumo("MAT-CEM")
    borrador = requisiciones.crear(g.residente, g.obra)
    requisiciones.agregar(borrador, [calle], cemento, D("2"))
    requisiciones.agregar(borrador, [g.muros(1)], cemento, D("1"))
    client.force_login(g.residente)

    html = _pantalla(client, borrador)

    assert _lotes(html) == [
        ("Todos los lotes 2", "3 bulto"),
        ("Entrega de Edificio 1", "1 bulto"),
        ("Urbanización sintética", "2 bulto"),
    ]
    # Se elige como cualquier lote: sus renglones, los de la calle.
    (sin_lote,) = [
        lote
        for lote in elementos(elemento(html, "[data-lotes]"), "[data-lote]")
        if "Urbanización sintética" in lote
    ]
    clave = re.search(r'data-lote="([^"]+)"', sin_lote).group(1)
    con_el_suyo = _pantalla(client, borrador, insumo=cemento.pk, lote=clave)
    assert _elegido(con_el_suyo) == "Cemento gris MAT-CEM · Urbanización sintética"
    assert _partidas(con_el_suyo) == [(calle.nombre, "2 bulto")]


def test_con_todos_los_lotes_cada_partida_lleva_su_suma_y_en_cuantos_lotes_esta(client, g):
    borrador = _borrador(g)
    client.force_login(g.residente)

    html = _pantalla(client, borrador, insumo=g.insumo("MAT-CEM").pk)

    assert _partidas(html) == [("Cimentación · 1 lote", "3 bulto"), ("Muros · 2 lotes", "3 bulto")]


def test_con_un_lote_elegido_salen_los_renglones_de_ese_lote(client, g):
    borrador = _borrador(g)
    cemento = g.insumo("MAT-CEM")
    client.force_login(g.residente)

    uno = _pantalla(client, borrador, insumo=cemento.pk, lote=g.muros(1).lote_id)
    dos = _pantalla(client, borrador, insumo=cemento.pk, lote=g.muros(2).lote_id)

    assert _partidas(uno) == [("Cimentación", "3 bulto"), ("Muros", "2 bulto")]
    assert _partidas(dos) == [("Muros", "1 bulto")]
    # Los renglones se leen: sin «Cambiar» ni «Quitar» (se corrigen con «Editar cantidades»).
    (en_el_2,) = borrador.renglones.filter(partida=g.muros(2))
    renglon = elemento(dos, f"#renglon-{en_el_2.pk}")
    assert "Cambiar" not in renglon and "Quitar" not in renglon and "<form" not in renglon
    assert "Editar cantidades" in elemento(dos, "[data-editar-insumo]")


def test_dos_renglones_en_la_misma_partida_y_lote_salen_los_dos(client, g):
    """Capturados antes del ADR 0026, que agregar ya no deja: se conservan y salen los dos."""
    borrador = _borrador(g)
    cemento = g.insumo("MAT-CEM")
    renglon_repetido(borrador, g.muros(1), cemento, D("0.5"))
    client.force_login(g.residente)

    html = _pantalla(client, borrador, insumo=cemento.pk, lote=g.muros(1).lote_id)

    assert _partidas(html) == [
        ("Cimentación", "3 bulto"),
        ("Muros", "2 bulto"),
        ("Muros", "0.5 bulto"),
    ]
    assert ("Entrega de Edificio 1", "5.5 bulto") in _lotes(html)
    # Con todos los lotes, «Muros» está en dos lotes aunque trae tres renglones.
    todos = _pantalla(client, borrador, insumo=cemento.pk)
    assert _partidas(todos) == [
        ("Cimentación · 1 lote", "3 bulto"),
        ("Muros · 2 lotes", "3.5 bulto"),
    ]


def test_la_partida_retirada_va_al_final_y_rotulada(client, g):
    cemento = g.insumo("MAT-CEM")
    borrador = requisiciones.crear(g.residente, g.obra)
    requisiciones.agregar(borrador, [g.muros(3)], cemento, D("2"))
    requisiciones.agregar(borrador, [g.cimentacion(3)], cemento, D("3"))
    requisiciones.agregar(borrador, [g.muros(1)], cemento, D("1"))
    tercero = g.muros(3).lote_id
    publicar_sintetico(g.obra, modificado_en_opus())  # el Edificio 3 pierde «Muros»
    client.force_login(g.residente)

    todos = _pantalla(client, borrador)
    en_el_3 = _pantalla(client, borrador, insumo=cemento.pk, lote=tercero)

    assert _partidas(todos) == [
        ("Cimentación · 1 lote", "3 bulto"),
        ("Muros · 1 lote", "1 bulto"),
        ("Muros · retirada · 1 lote", "2 bulto"),
    ]
    assert _partidas(en_el_3) == [("Cimentación", "3 bulto"), ("Muros · retirada", "2 bulto")]


def test_por_agrupador_la_partida_retirada_que_es_su_agrupador_suma_con_la_de_su_nombre(client, g):
    """El agrupador es lo que va antes de «›» en el nombre; la partida que es agrupador es su
    propio agrupador: «Muros», retirada del Edificio 3, suma con «Muros» del Edificio 1."""
    cemento = g.insumo("MAT-CEM")
    borrador = requisiciones.crear(g.residente, g.obra)
    requisiciones.agregar(borrador, [g.muros(3)], cemento, D("2"))
    requisiciones.agregar(borrador, [g.cimentacion(3)], cemento, D("3"))
    requisiciones.agregar(borrador, [g.muros(1)], cemento, D("1.5"))
    publicar_sintetico(g.obra, modificado_en_opus())  # el Edificio 3 pierde «Muros»
    client.force_login(g.residente)

    html = _pantalla(client, borrador, insumo=cemento.pk, vista="agrupador")

    assert [
        (texto(elemento(uno, "[data-nombre]")), texto(elemento(uno, "[data-cantidad]")))
        for uno in elementos(elemento(html, "[data-partidas]"), "[data-agrupador]")
    ] == [("Cimentación · 1 partida", "3 bulto"), ("Muros · 2 partidas", "3.5 bulto")]
    # Control: cada partida, las dos «Muros» van aparte.
    assert _partidas(_pantalla(client, borrador, insumo=cemento.pk)) == [
        ("Cimentación · 1 lote", "3 bulto"),
        ("Muros · 1 lote", "1.5 bulto"),
        ("Muros · retirada · 1 lote", "2 bulto"),
    ]


def test_el_lote_retirado_va_al_final_y_rotulado(client, g):
    cemento = g.insumo("MAT-CEM")
    borrador = requisiciones.crear(g.residente, g.obra)
    requisiciones.agregar(borrador, [g.muros(3)], cemento, D("2"))
    requisiciones.agregar(borrador, [g.muros(1)], cemento, D("1"))
    publicar_sintetico(g.obra, muros_del_3_en_el_edificio_4())  # el lote del 3 se retira
    client.force_login(g.residente)

    assert _lotes(_pantalla(client, borrador)) == [
        ("Todos los lotes 2", "3 bulto"),
        ("Entrega de Edificio 1", "1 bulto"),
        ("Entrega de Edificio 3 · retirado", "2 bulto"),
    ]


def test_sin_nada_en_la_direccion_abre_el_primer_insumo_por_clave_con_todos_los_lotes(client, g):
    borrador = _borrador(g)
    client.force_login(g.residente)

    html = _pantalla(client, borrador)

    assert _elegido(html) == "Arena MAT-ARE · Todos los lotes 1"
    assert _partidas(html) == [("Muros · 1 lote", "0.1 m3")]


def test_el_insumo_y_el_lote_de_la_direccion_se_abren(client, g):
    borrador = _borrador(g)
    client.force_login(g.residente)

    html = _pantalla(client, borrador, insumo=g.insumo("MAT-CEM").pk, lote=g.muros(2).lote_id)

    assert _elegido(html) == "Cemento gris MAT-CEM · Entrega de Edificio 2"
    assert _partidas(html) == [("Muros", "1 bulto")]


def test_un_lote_donde_el_insumo_no_tiene_renglones_cae_en_todos_los_lotes(client, g):
    borrador = _borrador(g)
    client.force_login(g.residente)

    html = _pantalla(client, borrador, insumo=g.insumo("MAT-ARE").pk, lote=g.muros(2).lote_id)

    assert _elegido(html) == "Arena MAT-ARE · Todos los lotes 1"
    assert _partidas(html) == [("Muros · 1 lote", "0.1 m3")]


@pytest.mark.parametrize("insumo", ["revolvedora", "otra-obra", "abc", ""])
def test_un_insumo_que_no_esta_en_la_requisicion_cae_en_el_primero_sin_error(client, g, insumo):
    borrador = _borrador(g)
    pks = {
        "revolvedora": g.insumo("EQ-REV").pk,
        "otra-obra": arboleda(obra="Los Fresnos", sufijo="-f").insumo("MAT-CEM").pk,
    }
    client.force_login(g.residente)

    html = _pantalla(client, borrador, insumo=pks.get(insumo, insumo), lote="abc")

    assert _elegido(html) == "Arena MAT-ARE · Todos los lotes 1"


def test_leerla_por_insumo_no_hace_una_consulta_por_renglon(client, g):
    borrador = _borrador(g)
    client.force_login(g.residente)

    def consultas() -> int:
        with CaptureQueriesContext(connection) as hechas:
            _pantalla(client, borrador)
        return len(hechas)

    con_cuatro = consultas()
    arena, revolvedora = g.insumo("MAT-ARE"), g.insumo("EQ-REV")
    requisiciones.agregar(borrador, [g.muros(2)], arena, D("0.2"))
    requisiciones.agregar(borrador, [g.muros(3)], arena, D("0.3"))
    requisiciones.agregar(borrador, [g.cimentacion(3)], revolvedora, D("0.4"))

    assert consultas() == con_cuatro
    # Control: los siete renglones sí se leyeron.
    assert (
        _insumos(_pantalla(client, borrador))[0] == "Revolvedora EQ-REV 0.4 hora 1 lote · 1 partida"
    )


def _al_pintarla(client, requisicion) -> tuple[str, int, int]:
    """Lo que pinta, cuántas consultas hace y cuántas de ellas leen la explosión (el saldo por
    requisitar de sus partidas)."""
    with CaptureQueriesContext(connection) as consultas:
        html = _pantalla(client, requisicion)
    return html, len(consultas), lecturas_de_la_explosion(consultas)


def _rebasa(html: str, insumo) -> bool:
    """Si el insumo lleva «rebasa el saldo» en la lista."""
    lista = elemento(html, "[data-insumos]")
    return "data-rebasa" in elemento(lista, f'[data-insumo="{insumo.pk}"]')


def test_sin_enviar_lee_el_saldo_una_vez_con_cualquier_numero_de_renglones(client, g):
    """Las marcas salen de lo que rebasa hoy (#759): una lectura de la explosión, con cuatro
    renglones y con siete, y las mismas consultas."""
    borrador = _borrador(g)
    client.force_login(g.residente)
    _, con_cuatro, lecturas_con_cuatro = _al_pintarla(client, borrador)
    cemento, arena, revolvedora = g.insumo("MAT-CEM"), g.insumo("MAT-ARE"), g.insumo("EQ-REV")
    requisiciones.agregar(borrador, [g.muros(2)], arena, D("0.2"))
    requisiciones.agregar(borrador, [g.muros(3)], arena, D("0.9"), motivo="Merma")
    requisiciones.agregar(borrador, [g.cimentacion(3)], revolvedora, D("0.4"))

    html, con_siete, lecturas_con_siete = _al_pintarla(client, borrador)

    assert (lecturas_con_cuatro, lecturas_con_siete) == (1, 1)
    assert con_siete == con_cuatro
    # Control: ya con la marca; la arena de Muros del Edificio 3 rebasa por 0.1 m3.
    assert _rebasa(html, arena) and not _rebasa(html, cemento)


def test_la_enviada_no_lee_el_saldo(client, g):
    """Sus marcas salen del exceso que registró al enviarse: no lee la explosión y hace las mismas
    consultas que antes de #759 (21, contadas en main, 3624b96, con estos renglones), más la de la
    liga «Por pagar a contratistas» de General (#909), que cuenta toda página con menú, y la de
    «Pagos» de General (#41), que dejó de preguntar a la base cuando el residente perdió «Ver
    pagos» (#46): 22."""
    requisicion = _borrador(g)
    cemento, arena = g.insumo("MAT-CEM"), g.insumo("MAT-ARE")
    requisiciones.agregar(requisicion, [g.muros(3)], arena, D("0.9"), motivo="Merma")
    requisiciones.enviar(g.residente, requisicion)
    client.force_login(g.residente)

    html, consultas, lecturas = _al_pintarla(client, requisicion)

    assert (lecturas, consultas) == (0, 22)
    assert _rebasa(html, arena) and not _rebasa(html, cemento)  # control: con su marca


def test_el_borrador_conserva_su_cabecera_sus_acciones_y_su_seguimiento(client, g):
    borrador = _borrador(g)
    client.force_login(g.residente)

    html = _pantalla(client, borrador)

    assert texto(elemento(html, "[data-agregar-por-partida]")) == "Agregar por partida"
    assert texto(elemento(html, "[data-agregar-por-insumo]")) == "Agregar por insumo"
    assert "Descartar borrador" in elemento(html, "[data-descartar]")
    assert "Enviar a compras" in elemento(html, "[data-enviar]")
    seguimiento = texto(elemento(html, "[data-seguimiento]"))
    assert str(g.residente) in seguimiento and "Sin enviar" in seguimiento


def test_descartar_el_borrador_pregunta_antes_y_dice_cuantos_renglones_se_borran(client, g):
    borrador = _borrador(g)
    client.force_login(g.residente)

    descartar = elemento(_pantalla(client, borrador), "[data-descartar]")

    assert 'popovertarget="descartar-requisicion">Descartar borrador<' in descartar
    ventana = elemento(descartar, "#descartar-requisicion")
    assert texto(elemento(ventana, "#descartar-requisicion-titulo")) == "¿Descartar el borrador?"
    assert texto(elemento(ventana, "[data-cuanto-se-borra]")) == (
        "Se borran sus 4 renglones y no se pueden recuperar."
    )
    assert reverse("compras:descartar", args=[borrador.pk]) in ventana
    # Fuera de la ventana no hay otro formulario que lo borre de un toque.
    assert descartar.count("<form") == 1

    # Con uno solo, en singular; y sin ninguno no hay nada que perder: se descarta directo.
    requisiciones.descartar(g.residente, borrador)
    con_uno = requisiciones.crear(g.residente, g.obra)
    vacio = _pantalla(client, con_uno)
    requisiciones.agregar(con_uno, [g.muros(1)], g.insumo("MAT-CEM"), D("2"))
    assert texto(elemento(_pantalla(client, con_uno), "[data-cuanto-se-borra]")) == (
        "Se borra su renglón y no se puede recuperar."
    )
    assert "descartar-requisicion" not in vacio
    assert reverse("compras:descartar", args=[con_uno.pk]) in elemento(vacio, "[data-descartar]")


def test_mientras_se_editan_cantidades_no_se_ofrece_descartar(client, g):
    borrador = _borrador(g)
    client.force_login(g.residente)
    cemento = g.insumo("MAT-CEM").pk

    editando = _pantalla(client, borrador, insumo=cemento, editar=1)

    assert "Descartar borrador" not in editando and "data-descartar" not in editando
    # Control: es la edición, y al leer el mismo insumo sí se ofrece.
    assert "Guardar este insumo" in editando
    assert "Descartar borrador" in _pantalla(client, borrador, insumo=cemento)


def test_la_propuesta_conserva_su_titulo_su_origen_y_su_seguimiento(client, g, time_machine):
    # Hoy es el martes 20/10/2026, como en las pruebas del programa: la del 26/10 es la siguiente.
    time_machine.move_to(datetime.datetime(2026, 10, 20, 15, tzinfo=datetime.UTC), tick=False)
    muros = g.muros(1)
    propuesta = propuestas.crear(
        g.obra,
        datetime.date(2026, 10, 26),
        [
            Propuesto(g.insumo("MAT-CEM"), muros, D("4")),
            Propuesto(g.insumo("MAT-ARE"), muros, D("0.8")),
            Propuesto(g.insumo("EQ-REV"), muros, D("2")),
        ],
        necesidades={},
    )
    client.force_login(g.residente)

    html = _pantalla(client, propuesta)

    assert "Requisición propuesta" in elemento(html, "[data-titulo]")
    assert "Origen: programa, semana del 26/10/2026" in elemento(html, "[data-meta]")
    assert "La propuso el programa" in elemento(html, "[data-seguimiento]")
    descartar = elemento(html, "[data-descartar]")
    assert "Descartar propuesta" in descartar
    assert texto(elemento(descartar, "#descartar-requisicion-titulo")) == "¿Descartar la propuesta?"
    assert texto(elemento(descartar, "[data-cuanto-se-borra]")).startswith(
        "Se borran sus 3 renglones"
    )
    assert "Descartar borrador" not in html
    # Y se lee por insumo, por clave: los tres requisitables de «Muros» del Edificio 1, con lo
    # que propuso el programa (#632).
    assert _insumos(html) == [
        "Revolvedora EQ-REV 2 hora 1 lote · 1 partida Propuesto: 2",
        "Arena MAT-ARE 0.8 m3 1 lote · 1 partida Propuesto: 0.8",
        "Cemento gris MAT-CEM 4 bulto 1 lote · 1 partida Propuesto: 4",
    ]


def test_el_borrador_de_otro_residente_no_se_abre(client, g):
    borrador = _borrador(g)
    otro = crear_usuario("otro-residente")
    asignar(otro, "residente", g.obra)
    client.force_login(otro)

    assert client.get(reverse("compras:requisicion", args=[borrador.pk])).status_code == 404
    client.force_login(g.residente)
    assert "data-insumos" in _pantalla(client, borrador)
