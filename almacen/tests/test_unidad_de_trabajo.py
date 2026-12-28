"""La unidad de trabajo del almacén (`libro.unidad_de_trabajo`): se abre con los insumos que va
a tocar, bloquea sus existencias de entrada y por pk, y dentro se mueven con el saldo leído ya
bloqueado.
Es reentrante: dentro de otra que ya los cubre, se une sin volver a bloquear."""

import re
from decimal import Decimal as D

import pytest
from django.db import connection
from django.test.utils import CaptureQueriesContext

from almacen import libro
from almacen.models import Existencia
from almacen.tests.test_libro import _insumo
from almacen.unidades import Cantidad
from obras.tests.utiles import crear_obra, crear_usuario
from tests import hilos


@pytest.fixture
def almacenista():
    return crear_usuario("almacenista")


def _con_existencia(obra, quien, *claves, cantidad="10"):
    insumos = []
    for clave in claves:
        insumo = _insumo(obra, clave=clave)
        libro.registrar_entrada(
            insumo, Cantidad(D(cantidad)), costo_unitario=D("100"), origen=obra, quien=quien
        )
        insumos.append(insumo)
    return insumos


def _candados(consultas) -> list[str]:
    return [c["sql"] for c in consultas.captured_queries if "FOR NO KEY UPDATE" in c["sql"]]


@pytest.mark.django_db
def test_dentro_de_la_unidad_varios_movimientos_parten_cada_uno_del_anterior(almacenista):
    arboleda = crear_obra()
    (cemento,) = _con_existencia(arboleda, almacenista, "MAT-CEM")

    with libro.unidad_de_trabajo([cemento]) as trabajo:
        trabajo.salida(cemento, Cantidad(D("3")), origen=arboleda, quien=almacenista)
        assert trabajo.existencia(cemento) == D("7")
        trabajo.entrada(
            cemento, Cantidad(D("7")), costo_unitario=D("200"), origen=arboleda, quien=almacenista
        )
        assert trabajo.existencia(cemento) == D("14")
        assert trabajo.costo_promedio(cemento) == D("150")

    assert libro.existencia(cemento) == D("14")


@pytest.mark.django_db
def test_la_unidad_bloquea_sus_existencias_en_una_sola_consulta_por_pk(almacenista):
    arboleda = crear_obra()
    cemento, arena = _con_existencia(arboleda, almacenista, "MAT-CEM", "MAT-ARE")

    with CaptureQueriesContext(connection) as consultas, libro.unidad_de_trabajo([arena, cemento]):
        pass

    (candado,) = _candados(consultas)
    # Por pk: trae solo el id y ordena por él, por nombre o por posición («ORDER BY 1»).
    assert candado.startswith('SELECT "almacen_existencia"."id" ')
    assert re.search(r'ORDER BY (?:1|"almacen_existencia"\."id") ASC FOR NO KEY UPDATE', candado)
    pks = re.search(r'"almacen_existencia"\."id" IN \(([\d, ]+)\)', candado)[1]
    assert {int(pk) for pk in pks.split(",")} == set(
        Existencia.objects.filter(clave__in=[cemento.clave, arena.clave]).values_list(
            "pk", flat=True
        )
    )
    assert "almacen_almacen" not in candado  # sin arrastrar el almacén
    # Los insumos, después y compartidos: solo detienen a quien les cambia un dato (publicar).
    sql = [c["sql"] for c in consultas.captured_queries]
    (compartidos,) = [i for i, texto in enumerate(sql) if "FOR SHARE" in texto]
    assert 'FROM "presupuesto_insumo"' in sql[compartidos]
    assert sql.index(candado) < compartidos


@pytest.mark.django_db
def test_una_unidad_anidada_que_ya_esta_cubierta_no_emite_candados(almacenista):
    arboleda = crear_obra()
    cemento, arena = _con_existencia(arboleda, almacenista, "MAT-CEM", "MAT-ARE")

    with (
        libro.unidad_de_trabajo([cemento, arena]),
        CaptureQueriesContext(connection) as consultas,
    ):
        with libro.unidad_de_trabajo([arena]) as trabajo:
            trabajo.salida(arena, Cantidad(D("1")), origen=arboleda, quien=almacenista)
        libro.registrar_salida(cemento, Cantidad(D("1")), origen=arboleda, quien=almacenista)

    assert _candados(consultas) == []
    assert libro.existencia(cemento) == libro.existencia(arena) == D("9")


@pytest.mark.django_db
def test_pedir_un_insumo_que_la_unidad_no_cubre_truena_y_dice_cual(almacenista):
    arboleda = crear_obra()
    cemento, arena = _con_existencia(arboleda, almacenista, "MAT-CEM", "MAT-ARE")

    with libro.unidad_de_trabajo([cemento]) as trabajo:
        with (
            pytest.raises(RuntimeError, match="MAT-ARE"),
            libro.unidad_de_trabajo([cemento, arena]),
        ):
            pass
        with pytest.raises(RuntimeError, match="MAT-ARE"):
            trabajo.salida(arena, Cantidad(D("1")), origen=arboleda, quien=almacenista)
        with pytest.raises(RuntimeError, match="MAT-ARE"):
            trabajo.existencia(arena)

    assert libro.existencia(arena) == D("10")


@pytest.mark.django_db
def test_al_salir_de_la_unidad_ya_no_cubre_sus_insumos(almacenista):
    """No está atada a la transacción: lo que sigue en ella abre su propia unidad."""
    arboleda = crear_obra()
    cemento, arena = _con_existencia(arboleda, almacenista, "MAT-CEM", "MAT-ARE")

    with libro.unidad_de_trabajo([cemento]):
        pass
    with libro.unidad_de_trabajo([arena]) as trabajo:
        trabajo.salida(arena, Cantidad(D("1")), origen=arboleda, quien=almacenista)

    assert libro.existencia(arena) == D("9")


@pytest.mark.django_db
def test_el_rechazo_nombra_el_insumo_y_la_causa(almacenista):
    arboleda = crear_obra()
    (cemento,) = _con_existencia(arboleda, almacenista, "MAT-CEM", cantidad="2")

    with (
        libro.unidad_de_trabajo([cemento]) as trabajo,
        pytest.raises(libro.MovimientoRechazado) as rechazo,
    ):
        trabajo.salida(cemento, Cantidad(D("3")), origen=arboleda, quien=almacenista)

    assert rechazo.value.insumo == cemento
    assert rechazo.value.causa == "Sale más de la existencia: hay 2 ton."
    assert str(rechazo.value) == "Insumo MAT-CEM: Sale más de la existencia: hay 2 ton."


@pytest.mark.django_db(transaction=True, serialized_rollback=True)
def test_dos_unidades_con_los_mismos_insumos_en_distinto_orden_se_forman_en_fila(
    monkeypatch, almacenista
):
    arboleda = crear_obra()
    cemento, arena = _con_existencia(arboleda, almacenista, "MAT-CEM", "MAT-ARE")

    def saca(*insumos):
        with libro.unidad_de_trabajo(insumos) as trabajo:
            for insumo in insumos:
                trabajo.salida(insumo, Cantidad(D("1")), origen=arboleda, quien=almacenista)
            return [trabajo.existencia(insumo) for insumo in insumos]

    detenida = hilos.detener_al_entrar(monkeypatch, libro, "unidad_de_trabajo")
    # La segunda espera los candados que la primera tomó de entrada.
    primera, segunda = hilos.la_segunda_espera(
        detenida, lambda: saca(cemento, arena), lambda: saca(arena, cemento)
    )

    assert primera.resultado() == [D("9"), D("9")]
    assert segunda.resultado() == [D("8"), D("8")]
