"""Cada obra que ya existía recibe su almacén y sus movimientos pasan a él, con las mismas
existencias, costos y cuadre (migraciones 0022 a 0024 de `almacen`, ADR 0038)."""

import datetime
from decimal import Decimal as D

import pytest

from almacen import ajustes, almacenes, libro, salidas, traspasos
from almacen.models import Almacen, Existencia, MotivoDeAjuste, Movimiento
from almacen.tests.almacen_comun import compartir
from almacen.tests.inventario_inicial import direccion_de
from almacen.tests.obras_sin_almacen import nacen_sin_almacen
from almacen.tests.test_libro import _insumo
from almacen.tests.test_salidas import obra_con_almacen
from almacen.unidades import Cantidad
from obras.models import Obra
from obras.tests.utiles import crear_obra, crear_usuario
from tests.migraciones import como_antes

pytestmark = pytest.mark.django_db(transaction=True, serialized_rollback=True)

ANTES = ("almacen", "0021_quien_conto_el_conteo")
A_MEDIAS = ("almacen", "0023_cada_obra_con_su_almacen")
CON_REPETIDOS = ("almacen", "0030_cada_traspaso_entre_dos_almacenes")
AL = datetime.date(2100, 1, 1)
ESCRITOS = ("pk", "insumo", "saldo", "valor", "promedio")


@pytest.fixture
def arce():
    """Torre Arce: recibió 100 bulto a $200.00 y 20 a $230.00 y sacó 50 a una partida."""
    arce = obra_con_almacen("Torre Arce")
    arce.entra("MAT-CEM", "100", costo="200")
    cemento = arce.entra("MAT-CEM", "20", costo="230")
    cabo = crear_usuario("cabo")
    salidas.registrar(arce.almacenista, cemento, arce.muros(1), D("50"), recibe=cabo)
    return arce


@pytest.fixture
def fresnos():
    """Los Fresnos: recibió 15 a $190.00."""
    fresnos = obra_con_almacen("Los Fresnos")
    fresnos.entra("MAT-CEM", "15", costo="190")
    return fresnos


def test_cada_obra_queda_con_su_almacen_y_las_mismas_cifras(arce, fresnos):
    # Un insumo que se quedó en residuo de redondeo.
    varilla = _insumo(fresnos.obra, "MAT-VAR", "kg")
    libro.registrar_entrada(
        varilla,
        Cantidad(D("10")),
        costo_unitario=D("20"),
        origen=fresnos.obra,
        quien=fresnos.almacenista,
    )
    libro.registrar_salida(
        varilla, Cantidad(D("9.9999999999")), origen=fresnos.obra, quien=fresnos.almacenista
    )
    cuadre = libro.cuadre(arce.obra, AL)
    consumo = libro.consumo(arce.obra)
    escritos = list(Movimiento.objects.order_by("pk").values_list(*ESCRITOS))

    with como_antes(ANTES) as entonces:
        nacen_sin_almacen("Sin movimientos")
        antes = entonces.get_model("almacen", "Movimiento").objects.order_by("pk")
        assert list(antes.values_list(*ESCRITOS)) == escritos

    cemento_de_arce, cemento_de_fresnos = arce.insumo("MAT-CEM"), fresnos.insumo("MAT-CEM")
    assert libro.existencias(arce.obra) == {cemento_de_arce.pk: D("70")}
    assert libro.costo_promedio(cemento_de_arce) == D("205")
    assert libro.existencia(cemento_de_fresnos) == D("15")
    assert libro.costo_promedio(cemento_de_fresnos) == D("190")
    assert libro.cuadre(arce.obra, AL) == cuadre
    assert (cuadre.comprado, cuadre.en_almacen) == (D("24600"), D("14350"))
    assert libro.consumo(arce.obra) == consumo
    assert sum(consumo.values()) == D("10250")
    assert list(Movimiento.objects.order_by("pk").values_list(*ESCRITOS)) == escritos
    # El residuo sigue leyéndose 0 y fuera de Existencias; el libro lo conserva.
    assert libro.existencia(varilla) == 0
    assert libro.existencias(fresnos.obra) == {cemento_de_fresnos.pk: D("15")}
    assert Movimiento.objects.filter(insumo=varilla).latest("pk").saldo == D("0.0000000001")

    assert {obra.nombre: almacenes.de(obra).nombre for obra in Obra.objects.all()} == {
        "Torre Arce": "Torre Arce",
        "Los Fresnos": "Los Fresnos",
        "Sin movimientos": "Sin movimientos",
    }
    vacia = Obra.objects.get(nombre="Sin movimientos")
    assert libro.existencias(vacia) == {}
    assert not Existencia.objects.filter(almacen=almacenes.de(vacia)).exists()
    # Y se sigue moviendo desde donde estaba.
    arce.entra("MAT-CEM", "10", costo="285")
    assert (libro.existencia(cemento_de_arce), libro.costo_promedio(cemento_de_arce)) == (
        D("80"),
        D("215"),
    )


def test_los_de_un_traspaso_y_un_ajuste_quedan_sin_obra_y_los_demas_con_la_suya(arce, fresnos):
    cemento = arce.insumo("MAT-CEM")
    traspaso = traspasos.enviar(
        arce.almacenista, arce.obra, fresnos.obra, [traspasos.PorEnviar(cemento, D("4"))]
    )
    (renglon,) = traspaso.renglones.all()
    traspasos.recibir(fresnos.almacenista, traspaso, {renglon: D("4")})
    merma = ajustes.solicitar(
        arce.almacenista, cemento, D("1"), en_mas=False, motivo=MotivoDeAjuste.MERMA
    )
    ajustes.autorizar(direccion_de(arce.obra), merma)
    suyos = ("pk", "obra", "existencia__almacen__nombre", "existencia__clave")
    escritos = list(Movimiento.objects.order_by("pk").values_list(*suyos))

    with como_antes(ANTES):
        pass

    assert list(Movimiento.objects.order_by("pk").values_list(*suyos)) == escritos
    a, f = arce.obra.pk, fresnos.obra.pk
    # Las dos entradas y la salida de Torre Arce, la entrada de Los Fresnos, el traspaso y la merma.
    assert [obra for _, obra, _, _ in escritos] == [a, a, a, f, None, None, None]


def test_no_se_revierte_con_movimientos_de_un_almacen_que_surte_a_varias_obras(arce):
    etapa_2 = crear_obra("Etapa 2")
    compartir(arce.obra, etapa_2)

    with pytest.raises(RuntimeError, match="No se revierte"), como_antes(ANTES):
        pass

    assert libro.existencia(arce.insumo("MAT-CEM")) == D("70")  # y no perdió nada
    assert almacenes.de(etapa_2) == almacenes.de(arce.obra)


def test_lo_que_registra_la_version_anterior_mientras_se_migra_tambien_queda_completo(
    arce, fresnos
):
    """Entre la 0023 y la 0024 la versión anterior sigue atendiendo: movimientos sin existencia (de
    una clave que ya la tenía y de una que no) y obras sin almacén, una con el nombre de otro."""
    traspasos.enviar(
        arce.almacenista,
        arce.obra,
        fresnos.obra,
        [traspasos.PorEnviar(arce.insumo("MAT-CEM"), D("4"))],
    )
    arce.entra("MAT-ARE", "6", costo="30")
    suyos = ("pk", "obra", "existencia__almacen__nombre", "existencia__clave")
    escritos = list(Movimiento.objects.order_by("pk").values_list(*suyos))

    with como_antes(A_MEDIAS) as entonces:
        Almacen.objects.filter(nombre="Los Fresnos").update(nombre="Torre Norte")
        nacen_sin_almacen("Torre Norte")
        # El último de cemento es el envío; el de arena, el único de su clave.
        movimientos = entonces.get_model("almacen", "Movimiento").objects
        ultimos = movimientos.order_by("-pk").values("pk")[:2]
        movimientos.filter(pk__in=list(ultimos.values_list("pk", flat=True))).update(
            existencia=None, obra=None
        )
        Existencia.objects.filter(clave="MAT-ARE").delete()

    Almacen.objects.filter(nombre="Torre Norte").update(nombre="Los Fresnos")
    assert list(Movimiento.objects.order_by("pk").values_list(*suyos)) == escritos
    assert libro.existencias(arce.obra) == {
        arce.insumo("MAT-CEM").pk: D("66"),
        arce.insumo("MAT-ARE").pk: D("6"),
    }
    assert almacenes.de(Obra.objects.get(nombre="Torre Norte")).nombre == "Torre Norte (2)"


def test_los_almacenes_que_solo_difieren_en_mayusculas_se_quedan_con_el_siguiente_libre():
    """La 0031: el nombre es único sin distinguir mayúsculas. El que se dio de alta primero conserva
    el suyo, aunque vaya después por nombre."""
    nombres = ["Cumbres", "CUMBRES", "CUMBRES (2)", "Torre Arce", "cumbres"]
    with como_antes(CON_REPETIDOS) as entonces:
        antes = entonces.get_model("almacen", "Almacen").objects
        pks = [antes.create(nombre=nombre).pk for nombre in nombres]

    quedan = Almacen.objects.in_bulk(pks)
    assert [quedan[pk].nombre for pk in pks] == [
        "Cumbres",
        "CUMBRES (3)",
        "CUMBRES (2)",
        "Torre Arce",
        "cumbres (4)",
    ]
