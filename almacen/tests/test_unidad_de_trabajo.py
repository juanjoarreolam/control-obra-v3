"""La unidad de trabajo del almacén (`libro.unidad_de_trabajo`): se abre con los insumos que va
a tocar, bloquea sus existencias de entrada y por pk, y dentro se mueven con el saldo leído ya
bloqueado.
Es reentrante: dentro de otra que ya los cubre, se une sin volver a bloquear."""

import re
from decimal import Decimal as D

import pytest
from django.db import connection
from django.test.utils import CaptureQueriesContext

from almacen import almacenes, libro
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

    # Una sola consulta: las existencias por pk y, ya con ellas, los insumos por pk y compartidos
    # (solo detienen a quien les cambia un dato: publicar).
    (candado,) = _candados(consultas)
    de_existencias, de_insumos = (parte.strip() for parte in candado.split("FOR NO KEY UPDATE"))
    assert re.search(
        r'FROM "almacen_existencia"\s+WHERE id IN .* ORDER BY id$', de_existencias, re.S
    )
    assert de_insumos.endswith("ORDER BY i.id FOR SHARE OF i")
    assert "almacen_almacen" not in candado  # sin arrastrar el almacén


@pytest.mark.django_db
def test_las_existencias_que_faltan_se_crean_por_almacen_y_clave(almacenista):
    """Sin un orden fijo, dos obras que abren a la vez con las mismas claves nuevas se traban."""
    arboleda, alameda = crear_obra(), crear_obra("Alameda")
    claves = [f"MAT-{n:02}" for n in range(12)]
    insumos = [_insumo(obra, clave=clave) for obra in (alameda, arboleda) for clave in claves]

    with (
        CaptureQueriesContext(connection) as consultas,
        libro.unidad_de_trabajo(insumos[::-1] + insumos[::5]),
    ):
        pass

    creadas = list(Existencia.objects.order_by("pk").values_list("almacen__ligas__obra", "clave"))
    assert creadas == [(obra.pk, clave) for obra in (arboleda, alameda) for clave in claves]
    # Antes de tener bloqueada ninguna: la primera consulta no toma nada si falta una.
    sql = [c["sql"] for c in consultas.captured_queries]
    (crea,) = [i for i, texto in enumerate(sql) if 'INSERT INTO "almacen_existencia"' in texto]
    assert len([texto for texto in sql[crea:] if "FOR NO KEY UPDATE" in texto]) == 1


@pytest.mark.django_db(transaction=True, serialized_rollback=True)
def test_si_falta_una_existencia_no_bloquea_ninguna_mientras_la_crea(monkeypatch, almacenista):
    arboleda = crear_obra()
    (cemento,) = _con_existencia(arboleda, almacenista, "MAT-CEM")
    arena = _insumo(arboleda, clave="MAT-ARE")
    detenida = hilos.detener(monkeypatch, almacenes, "asegurar")  # justo antes de crearla

    def abre():
        with libro.unidad_de_trabajo([cemento, arena]) as trabajo:
            return trabajo.existencia(cemento)

    espera = hilos.en_otro_hilo(abre)
    detenida.esperar()
    try:
        sale = hilos.en_otro_hilo(
            lambda: libro.registrar_salida(
                cemento, Cantidad(D("4")), origen=arboleda, quien=almacenista
            )
        )
        assert sale.termina_en(5), "la salida espera a quien todavía no tiene todo"
    finally:
        detenida.soltar()
    sale.resultado()
    assert espera.resultado() == D("6")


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
