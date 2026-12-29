"""Las migraciones que pasan los movimientos a su almacén (0022 y 0023, spec #210, ticket #211):
cada obra queda con el suyo y con las mismas cifras, y se revierten mientras nadie comparta."""

import datetime
from decimal import Decimal as D

import pytest
from django.db import connection
from django.db.migrations.executor import MigrationExecutor
from django.db.migrations.recorder import MigrationRecorder

from almacen import ajustes, almacenes, conteos, libro, salidas, traspasos
from almacen.models import MotivoDeAjuste, Movimiento, ObraDelAlmacen
from almacen.tests.inventario_inicial import direccion_de, hacer_inventario_inicial
from almacen.tests.test_salidas import obra_con_almacen
from almacen.unidades import Cantidad
from obras.models import Obra
from obras.tests.utiles import crear_obra, crear_usuario
from tests.almacen_compartido import comparten
from tests.migraciones import como_antes

pytestmark = pytest.mark.django_db(transaction=True, serialized_rollback=True)

ANTES = ("almacen", "0021_quien_conto_el_conteo")
SIN_LOS_MOVIMIENTOS = ("almacen", "0022_almacenes")
EN_UN_ANO = datetime.date(2100, 1, 1)
GUARDADO = ("pk", "insumo", "saldo", "valor", "promedio", "cantidad", "costo_unitario")


@pytest.fixture
def cabo():
    return crear_usuario("cabo")


@pytest.fixture
def con_historia(cabo):
    """Torre Arce y Los Fresnos, con lo del ticket; Villas, con un movimiento de cada clase, y una
    obra sin ninguno."""
    torre_arce, los_fresnos = obra_con_almacen("Torre Arce"), obra_con_almacen("Los Fresnos")
    cemento = torre_arce.entra("MAT-CEM", "100", costo="200")
    torre_arce.entra("MAT-CEM", "20", costo="230")
    salidas.registrar(torre_arce.almacenista, cemento, torre_arce.muros(1), D("50"), recibe=cabo)
    los_fresnos.entra("MAT-CEM", "15", costo="190")

    villas = obra_con_almacen("Villas")
    arena = villas.entra("MAT-ARE", "9", costo="310")
    conteo = conteos.crear_inventario_inicial(villas.almacenista, villas.obra)
    conteos.contar(villas.almacenista, conteo.renglones.get(), D("7"))  # faltan 2
    hacer_inventario_inicial(villas.almacenista, conteo)
    merma = ajustes.solicitar(
        villas.almacenista, arena, D("1"), en_mas=False, motivo=MotivoDeAjuste.MERMA
    )
    ajustes.autorizar(direccion_de(villas.obra), merma)
    muros = villas.muros(2)
    libro.registrar_entrega_directa(
        arena,
        Cantidad(D("3")),
        costo_unitario=D("333"),
        partida=muros,
        lote=muros.lote,
        origen=villas.obra,
        quien=villas.almacenista,
    )
    traspaso = traspasos.enviar(
        villas.almacenista, villas.obra, los_fresnos.obra, [traspasos.PorEnviar(arena, D("4"))]
    )
    (renglon,) = traspaso.renglones.all()
    traspasos.recibir(los_fresnos.almacenista, traspaso, {renglon: D("4")})
    # El cemento de Villas: solo un residuo de redondeo.
    residuo = villas.entra("MAT-CEM", "3000", costo="250")
    libro.registrar_salida(
        residuo, Cantidad(D("2999.9999999999")), origen=villas.obra, quien=villas.almacenista
    )
    return torre_arce, los_fresnos, villas, crear_obra("Lomas")


def _cifras(obras) -> list:
    return [
        (
            libro.existencias(obra),
            libro.costos_promedio(obra),
            libro.consumo(obra),
            libro.cuadre(obra, EN_UN_ANO),
        )
        for obra in obras
    ]


def test_cada_obra_queda_con_su_almacen_y_con_las_mismas_cifras(con_historia):
    torre_arce, los_fresnos, villas, lomas = con_historia
    obras = [torre_arce.obra, los_fresnos.obra, villas.obra, lomas]
    antes = _cifras(obras)
    guardado = list(Movimiento.objects.order_by("pk").values(*GUARDADO, "obra"))

    with como_antes(ANTES) as entonces:
        # Sin existencias ni almacenes: solo lo que cada movimiento guardó, intacto.
        de_entonces = entonces.get_model("almacen", "Movimiento")
        assert not hasattr(de_entonces, "existencia")
        assert list(de_entonces.objects.order_by("pk").values(*GUARDADO)) == [
            {campo: fila[campo] for campo in GUARDADO} for fila in guardado
        ]

    assert [almacenes.de(obra).nombre for obra in obras] == [
        "Torre Arce",
        "Los Fresnos",
        "Villas",
        "Lomas",
    ]
    assert not any(almacenes.comparte(obra) for obra in obras)
    cemento = torre_arce.insumo("MAT-CEM")
    assert libro.existencias(torre_arce.obra) == {cemento.pk: 70}
    assert libro.costo_promedio(cemento) == 205
    cuadre = libro.cuadre(torre_arce.obra, EN_UN_ANO)
    assert (cuadre.comprado, cuadre.en_almacen) == (D("24600.00"), D("14350.00"))
    assert sum(libro.consumo(torre_arce.obra).values()) == D("10250.00")
    alla = los_fresnos.insumo("MAT-CEM")
    assert (libro.existencia(alla), libro.costo_promedio(alla)) == (15, 190)
    assert libro.existencias(lomas) == {}
    assert not almacenes.de(lomas).existencias.exists()
    # El residuo sigue guardado, se lee 0 y queda fuera de Existencias.
    residuo = villas.insumo("MAT-CEM")
    assert Movimiento.objects.filter(insumo=residuo).latest("pk").saldo == D("0.0000000001")
    assert libro.existencia(residuo) == 0
    assert set(libro.existencias(villas.obra)) == {villas.insumo("MAT-ARE").pk}
    # Todo lo demás, igual: las lecturas y lo que cada movimiento dice, también de qué obra es.
    assert _cifras(obras) == antes
    assert list(Movimiento.objects.order_by("pk").values(*GUARDADO, "obra")) == guardado
    assert {fila["obra"] for fila in guardado} == {
        None,
        torre_arce.obra.pk,
        los_fresnos.obra.pk,
        villas.obra.pk,
    }


def test_tras_migrar_el_siguiente_movimiento_parte_del_saldo_que_habia(con_historia, cabo):
    torre_arce, *_ = con_historia
    with como_antes(ANTES):
        pass

    cemento = torre_arce.entra("MAT-CEM", "30", costo="235")

    assert (libro.existencia(cemento), libro.costo_promedio(cemento)) == (100, 214)


def test_la_obra_dada_de_alta_entre_las_dos_migraciones_tambien_queda_con_su_almacen():
    """La versión anterior sigue atendiendo: renombra una obra y da de alta otra con el nombre que
    dejó, que ya lleva el almacén de la primera."""
    torre_arce = crear_obra("Torre Arce")
    with como_antes(SIN_LOS_MOVIMIENTOS) as entonces:
        Obra.objects.filter(pk=torre_arce.pk).update(nombre="Torre Arce Uno")
        nueva = Obra(
            nombre="Torre Arce",
            fecha_de_corte=datetime.date(2026, 10, 1),
            umbral_de_autorizacion=D("50000"),
        )
        Obra.objects.bulk_create([nueva])  # sin la señal, que es de la versión nueva
        ligas = entonces.get_model("almacen", "ObraDelAlmacen").objects
        assert ligas.count() == 1  # control: aún no tiene

    assert ObraDelAlmacen.objects.count() == 2  # se lo dio la migración, no la pregunta de abajo
    assert {obra.nombre: almacenes.de(obra).nombre for obra in Obra.objects.all()} == {
        "Torre Arce": "Torre Arce (2)",
        "Torre Arce Uno": "Torre Arce",
    }


def _migrar(*destinos) -> None:
    ejecutor = MigrationExecutor(connection)
    ejecutor.migrate(list(destinos) or ejecutor.loader.graph.leaf_nodes())


def test_si_los_movimientos_de_dos_insumos_caen_en_una_existencia_no_se_migra():
    """No debería pasar con un almacén por obra: si pasa, se detiene y no deja nada a medias."""
    torre_arce, los_fresnos = obra_con_almacen("Torre Arce"), obra_con_almacen("Los Fresnos")
    torre_arce.entra("MAT-CEM", "10")
    los_fresnos.entra("MAT-CEM", "15")

    with como_antes(SIN_LOS_MOVIMIENTOS) as entonces:
        ligas = entonces.get_model("almacen", "ObraDelAlmacen").objects
        recorder = MigrationRecorder(connection)
        suyo = ligas.get(obra=los_fresnos.obra.pk).almacen_id
        ligas.filter(obra=los_fresnos.obra.pk).update(
            almacen=ligas.get(obra=torre_arce.obra.pk).almacen_id
        )
        try:
            with pytest.raises(
                RuntimeError, match="existencias con movimientos de varios insumos: 1"
            ):
                _migrar()
            aplicadas = {n for app, n in recorder.applied_migrations() if app == "almacen"}
            assert max(aplicadas) == "0022_almacenes"
        finally:
            ligas.filter(obra=los_fresnos.obra.pk).update(almacen=suyo)

    assert libro.existencia(los_fresnos.insumo("MAT-CEM")) == 15  # control: ya se migra


def test_con_un_almacen_que_surte_a_dos_obras_no_se_revierte_ni_deshace_nada():
    uno, dos = obra_con_almacen("Cumbres Etapa 1"), obra_con_almacen("Cumbres Etapa 2")
    comparten(dos.obra, con=uno.obra)
    uno.entra("MAT-CEM", "10")
    del_dos = dos.entra("MAT-CEM", "5")
    aplicadas = set(MigrationRecorder(connection).applied_migrations())

    try:
        with pytest.raises(
            RuntimeError,
            match="«Cumbres Etapa 1» surte a varias obras: Cumbres Etapa 1, Cumbres Etapa 2",
        ):
            _migrar(ANTES)
        assert set(MigrationRecorder(connection).applied_migrations()) == aplicadas
    finally:
        _migrar()

    assert libro.existencias(dos.obra) == {del_dos.pk: 15}
