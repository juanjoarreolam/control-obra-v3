"""Dos movimientos a la vez de la misma clave en un almacén se forman en fila, también desde dos
obras y con la clave que aún no tiene existencia (spec #210, ticket #211; ADR 0010, enmienda del
2026-12-29). La primera operación se detiene al entrar a la unidad de trabajo, con todo tomado."""

from decimal import Decimal as D

import pytest
from django.db import connection, transaction

from almacen import almacenes, libro, salidas, traspasos
from almacen.models import Almacen, Existencia, ObraDelAlmacen
from almacen.tests.test_libro import _insumo
from almacen.tests.test_salidas import obra_con_almacen
from almacen.unidades import Cantidad
from obras.models import Obra
from obras.tests.utiles import crear_obra, crear_usuario
from presupuesto.models import Insumo
from tests import hilos
from tests.almacen_compartido import comparten

pytestmark = pytest.mark.django_db(transaction=True, serialized_rollback=True)


@pytest.fixture
def detenida(monkeypatch):
    return hilos.detener_al_entrar(monkeypatch, libro, "unidad_de_trabajo")


@pytest.fixture
def cumbres():
    etapas = obra_con_almacen("Cumbres Etapa 1"), obra_con_almacen("Cumbres Etapa 2")
    comparten(etapas[1].obra, con=etapas[0].obra)
    return etapas


def _entran(quien, cuanto, *insumos):
    """Una operación que da entrada a `cuanto` de cada insumo, a 100, en ese orden."""

    def operacion():
        with libro.unidad_de_trabajo(insumos) as trabajo:
            for insumo in insumos:
                trabajo.entrada(
                    insumo,
                    Cantidad(D(cuanto)),
                    costo_unitario=D("100"),
                    origen=insumo.obra,
                    quien=quien,
                )

    return operacion


def test_dos_salidas_a_la_vez_desde_dos_obras_del_almacen_no_rebasan_la_existencia(
    cumbres, detenida
):
    uno, dos = cumbres
    cabo = crear_usuario("cabo")
    uno.entra("MAT-CEM", "10")

    def sale_6(etapa):
        cemento, muros = etapa.insumo("MAT-CEM"), etapa.muros(1)
        return lambda: salidas.registrar(etapa.almacenista, cemento, muros, D("6"), recibe=cabo)

    primera, segunda = hilos.la_segunda_espera(detenida, sale_6(uno), sale_6(dos))

    primera.resultado()
    with pytest.raises(libro.MovimientoRechazado, match="hay 4 bulto"):
        segunda.resultado()
    assert libro.existencia(uno.insumo("MAT-CEM")) == 4


@pytest.mark.parametrize("ya_habia", [True, False], ids=["con-existencia", "sin-existencia"])
def test_cemento_y_arena_en_distinto_orden_desde_dos_obras_terminan_las_dos(
    cumbres, detenida, ya_habia
):
    uno, dos = cumbres
    if ya_habia:
        uno.entra("MAT-ARE", "1")  # la arena primero: su existencia tiene el pk menor
        uno.entra("MAT-CEM", "1")
    (cem_1, are_1), (cem_2, are_2) = (
        (etapa.insumo("MAT-CEM"), etapa.insumo("MAT-ARE")) for etapa in cumbres
    )
    assert Existencia.objects.count() == (2 if ya_habia else 0)

    primera, segunda = hilos.la_segunda_espera(
        detenida,
        _entran(uno.almacenista, "3", cem_1, are_1),
        _entran(dos.almacenista, "4", are_2, cem_2),
    )

    primera.resultado()
    segunda.resultado()
    hay = 8 if ya_habia else 7
    assert libro.existencias(uno.obra) == {cem_1.pk: hay, are_1.pk: hay}
    assert Existencia.objects.count() == 2


def test_las_claves_nuevas_en_distinto_orden_se_dan_de_alta_sin_trabarse(cumbres):
    """Las dos se cruzan en el alta: la prueba tiene sin confirmar la existencia de la arena, la
    clave de en medio, y ninguna pasa de ahí. Dadas de alta en el orden en que llegan, cada una
    tendría la clave que le falta a la otra."""
    uno, dos = cumbres
    claves = ("EQ-REV", "MAT-ARE", "MAT-CEM")
    del_uno, del_dos = ([etapa.insumo(clave) for clave in claves] for etapa in cumbres)

    with transaction.atomic():
        Existencia.objects.create(almacen=almacenes.de(uno.obra), clave="MAT-ARE")
        primera = hilos.en_otro_hilo(_entran(uno.almacenista, "3", *del_uno))
        hilos.esperan_un_candado(1)
        segunda = hilos.en_otro_hilo(_entran(dos.almacenista, "4", *reversed(del_dos)))
        hilos.esperan_un_candado(2)
        transaction.set_rollback(True)  # las dos la dan de alta ellas

    primera.resultado()
    segunda.resultado()
    assert libro.existencias(uno.obra) == {insumo.pk: 7 for insumo in del_uno}


def test_sin_detener_a_nadie_muchas_operaciones_cruzadas_terminan_todas(cumbres):
    """Sin la ventana abierta a mano: ocho a la vez, en los dos órdenes y desde las dos obras."""
    uno, dos = cumbres
    por_etapa = [
        [etapa.insumo(clave) for clave in ("MAT-CEM", "MAT-ARE", "EQ-REV")] for etapa in cumbres
    ]
    operaciones = [
        _entran(uno.almacenista, "1", *(insumos if vuelta % 2 else reversed(insumos)))
        for vuelta in range(4)
        for insumos in por_etapa
    ]

    for hilo in hilos.a_la_vez(*operaciones):
        hilo.resultado()

    assert set(libro.existencias(dos.obra).values()) == {D(8)}
    assert len(libro.existencias(dos.obra)) == 3


def test_dos_almacenes_no_se_esperan_por_la_misma_clave(detenida):
    torre_arce, los_fresnos = obra_con_almacen("Torre Arce"), obra_con_almacen("Los Fresnos")
    primera = hilos.en_otro_hilo(_entran(torre_arce.almacenista, "3", torre_arce.insumo("MAT-CEM")))
    detenida.esperar()
    try:
        segunda = hilos.en_otro_hilo(
            _entran(los_fresnos.almacenista, "4", los_fresnos.insumo("MAT-CEM"))
        )
        assert segunda.termina_en(5)  # con la primera detenida
    finally:
        detenida.soltar()

    primera.resultado()
    segunda.resultado()


def test_el_traspaso_compara_la_unidad_que_dejo_la_publicacion_que_esperaba():
    torre_arce, los_fresnos = crear_obra("Torre Arce"), crear_obra("Los Fresnos")
    quien = crear_usuario("almacenista")
    tabique = _insumo(torre_arce, "MAT-TAB", "pza")
    alla = _insumo(los_fresnos, "MAT-TAB", "pza")
    _entran(quien, "500", tabique)()

    def envia():
        return traspasos.enviar(
            quien, torre_arce, los_fresnos, [traspasos.PorEnviar(tabique, D("40"))]
        )

    with transaction.atomic():
        alla.unidad = "MILLAR"  # como la publicación (`bulk_update`), aún sin confirmar
        Insumo.objects.bulk_update([alla], ["unidad"])
        envio = hilos.en_otro_hilo(envia)
        hilos.esperan_un_candado(1)

    with pytest.raises(traspasos.TraspasoRechazado, match="MILLAR"):
        envio.resultado()
    assert libro.existencia(tabique) == 500


def test_mientras_se_mueve_un_insumo_nadie_cambia_su_unidad_ni_su_almacen(cumbres, detenida):
    uno, dos = cumbres
    cemento = uno.insumo("MAT-CEM")
    otro = almacenes.de(crear_obra("Torre Arce"))

    def publica():
        Insumo.objects.filter(pk=cemento.pk).update(unidad="saco")

    def conecta():
        ObraDelAlmacen.objects.filter(obra=dos.obra).update(almacen=otro)

    primera = hilos.en_otro_hilo(_entran(uno.almacenista, "3", cemento, dos.insumo("MAT-ARE")))
    detenida.esperar()
    try:
        cambios = hilos.a_la_vez(publica, conecta)
        hilos.esperan_un_candado(2)
    finally:
        detenida.soltar()

    primera.resultado()
    for cambio in cambios:
        cambio.resultado()
    cemento.refresh_from_db()
    assert (cemento.unidad, almacenes.de(dos.obra)) == ("saco", otro)


def test_quien_espera_a_que_su_obra_cambie_de_almacen_mueve_el_nuevo():
    torre_arce, los_fresnos = obra_con_almacen("Torre Arce"), obra_con_almacen("Los Fresnos")
    los_fresnos.entra("MAT-CEM", "15", costo="190")
    cemento = torre_arce.insumo("MAT-CEM")

    with transaction.atomic():
        ObraDelAlmacen.objects.filter(obra=torre_arce.obra).update(
            almacen=almacenes.de(los_fresnos.obra)
        )
        entrada = hilos.en_otro_hilo(_entran(torre_arce.almacenista, "5", cemento))
        hilos.esperan_un_candado(1)

    entrada.resultado()
    assert libro.existencias(los_fresnos.obra) == {los_fresnos.insumo("MAT-CEM").pk: 20}


def test_renombrar_un_almacen_no_espera_a_quien_da_de_alta_algo_con_llave_a_el():
    """Por eso su nombre es único con un índice parcial: con `unique=True`, el UPDATE tomaría la
    fila con `FOR UPDATE` y esperaría a la llave (`almacen.models.Almacen`)."""
    cumbres = almacenes.de(crear_obra("Cumbres"))

    def renombra():
        Almacen.objects.filter(pk=cumbres.pk).update(nombre="Bodega Cumbres")

    def lo_toma_en_exclusiva():
        with transaction.atomic():
            Almacen.objects.select_for_update(of=("self",)).get(pk=cumbres.pk)

    with transaction.atomic():
        Existencia.objects.create(almacen=cumbres, clave="MAT-CEM")
        with connection.cursor() as cursor:  # la llave se revisa ya, y no al confirmar
            cursor.execute("SET CONSTRAINTS ALL IMMEDIATE")
        renombrado = hilos.en_otro_hilo(renombra)
        assert renombrado.termina_en(5)
        renombrado.resultado()
        # Control: la llave sí tiene tomada la fila.
        exclusiva = hilos.en_otro_hilo(lo_toma_en_exclusiva)
        hilos.esperan_un_candado(1)

    exclusiva.resultado()
    cumbres.refresh_from_db()
    assert cumbres.nombre == "Bodega Cumbres"


def test_los_que_esperan_a_quien_le_da_su_almacen_a_la_obra_usan_ese():
    """Otro se lo está dando y no ha confirmado: los tres que llegan van a darle uno con el mismo
    nombre, esperan, y al confirmarse el primero mueven ese, sin dejar otro suelto."""
    (torre_arce,) = Obra.objects.bulk_create(  # sin la señal
        [Obra(nombre="Torre Arce", fecha_de_corte="2026-10-01", umbral_de_autorizacion=D("1"))]
    )
    cemento = _insumo(torre_arce)
    quien = crear_usuario("almacenista")

    with transaction.atomic():
        almacenes.dar_a([torre_arce])
        entradas = hilos.a_la_vez(*[_entran(quien, "2", cemento)] * 3)
        hilos.esperan_un_candado(3)

    for entrada in entradas:
        entrada.resultado()
    assert libro.existencia(cemento) == 6
    assert almacenes.obras(almacenes.de(torre_arce)) == [torre_arce]
    assert Almacen.objects.count() == 1
