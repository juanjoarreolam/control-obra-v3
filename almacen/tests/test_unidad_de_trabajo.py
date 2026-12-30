"""La unidad de trabajo del almacén (`libro.unidad_de_trabajo`): se abre con los insumos que va
a tocar, bloquea sus existencias de entrada y por pk, y dentro se mueven con el saldo leído ya
bloqueado. Es reentrante: dentro de otra que ya los cubre, se une sin volver a bloquear."""

import re
from decimal import Decimal as D

import pytest
from django.db import connection
from django.test.utils import CaptureQueriesContext

from almacen import libro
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
@pytest.mark.parametrize("al_reves", [False, True], ids=["cemento-arena", "arena-cemento"])
def test_la_unidad_bloquea_sus_existencias_en_una_sola_consulta_por_pk(almacenista, al_reves):
    arboleda = crear_obra()
    insumos = _con_existencia(arboleda, almacenista, "MAT-CEM", "MAT-ARE")
    if al_reves:
        insumos.reverse()

    with CaptureQueriesContext(connection) as consultas, libro.unidad_de_trabajo(insumos):
        pass

    (candado,) = _candados(consultas)
    # Por pk: ordena por él, por nombre o por posición («ORDER BY 1»), y solo sus filas.
    assert candado.startswith('SELECT "almacen_existencia"."id" ')
    assert re.search(
        r'ORDER BY (?:1|"almacen_existencia"\."id") ASC'
        r' FOR NO KEY UPDATE OF "almacen_existencia"$',
        candado,
    )
    claves = re.search(r'"clave" IN \(([^)]+)\)', candado)[1]
    assert claves == "'MAT-ARE', 'MAT-CEM'"
    assert "JOIN" not in candado  # sin arrastrar el almacén ni la obra
    # Antes, y una sola vez cada una: la liga de su obra y su ficha, compartidas y por obra y pk; y
    # el alta de las que falten, por clave, lleguen como lleguen los insumos.
    sql = [" ".join(c["sql"].split()) for c in consultas.captured_queries]
    (compartido,) = [i for i, texto in enumerate(sql) if "FOR SHARE" in texto]
    (alta,) = [i for i, texto in enumerate(sql) if 'INSERT INTO "almacen_existencia"' in texto]
    assert compartido < alta < sql.index(candado)
    assert sql[compartido].endswith("ORDER BY s.obra_id, i.id FOR SHARE OF s, i")
    assert re.findall(r"MAT-\w+", sql[alta]) == ["MAT-ARE", "MAT-CEM"]


@pytest.mark.django_db
def test_abrir_la_unidad_no_consulta_mas_con_mas_insumos(almacenista):
    arboleda = crear_obra()
    insumos = _con_existencia(arboleda, almacenista, *(f"MAT-{n}" for n in range(5)))

    def al_abrir(*suyos) -> int:
        with CaptureQueriesContext(connection) as consultas, libro.unidad_de_trabajo(suyos):
            pass
        return len([c for c in consultas.captured_queries if "SAVEPOINT" not in c["sql"]])

    assert al_abrir(insumos[0]) == al_abrir(*insumos) == 3  # fijar, dar de alta y bloquear


@pytest.mark.django_db
def test_una_unidad_sin_insumos_no_toma_nada(almacenista):
    with CaptureQueriesContext(connection) as consultas, libro.unidad_de_trabajo([None]):
        pass

    assert [c for c in consultas.captured_queries if "SAVEPOINT" not in c["sql"]] == []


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
