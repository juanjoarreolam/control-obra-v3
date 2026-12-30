"""La migración que le da a su obra lo de cada inventario inicial de antes (0025, spec #210, ticket
#216): su consumo previo y lo que se le descuenta de sus compras previas quedan como estaban."""

from decimal import Decimal as D

import pytest
from django.db import connection
from django.db.migrations.executor import MigrationExecutor
from django.db.migrations.recorder import MigrationRecorder

from almacen import conteos, libro, reparto
from almacen.models import ObraEnInventarioInicial, ParteDelInventarioInicial
from almacen.tests.inventario_inicial import direccion_de, hacer_inventario_inicial
from almacen.tests.test_salidas import obra_con_almacen
from tests.almacen_compartido import comparten
from tests.migraciones import como_antes

pytestmark = pytest.mark.django_db(transaction=True, serialized_rollback=True)

ANTES = ("almacen", "0024_el_conteo_es_del_almacen")


def _contado(g, crear=conteos.crear_inventario_inicial, **contado):
    """10 bulto de cemento a $205.00 y ninguna arena registrada; contado y sin enviar."""
    g.entra("MAT-CEM", "10", costo="205")
    conteo = crear(g.almacenista, g.obra)
    for clave, cantidad in contado.items():
        renglon = conteos.agregar(g.almacenista, conteo, g.insumo(clave.replace("_", "-")))
        conteos.contar(g.almacenista, renglon, D(cantidad))
    return conteo


def test_lo_de_cada_inventario_inicial_hecho_es_entero_de_su_obra():
    arce, encinos, sauces, robles, lomas = (
        obra_con_almacen(n) for n in ("Torre Arce", "Los Encinos", "Sauces", "Robles", "Lomas")
    )
    hacer_inventario_inicial(arce.almacenista, _contado(arce, MAT_CEM="7", MAT_ARE="4"))
    hacer_inventario_inicial(encinos.almacenista, _contado(encinos, MAT_CEM="10"))  # se cierra
    rechazado = _contado(sauces, MAT_CEM="6")
    conteos.terminar(sauces.almacenista, rechazado)
    conteos.rechazar(direccion_de(sauces.obra), rechazado, "Mal contado")
    fisico = _contado(robles, conteos.crear, MAT_CEM="8")
    conteos.terminar(robles.almacenista, fisico)
    conteos.autorizar(direccion_de(robles.obra), fisico)
    _contado(lomas, MAT_CEM="9")  # en captura

    def lo_de_cada_una():
        return [
            (libro.consumo(g.obra), reparto.sobrantes(g.obra))
            for g in (arce, encinos, sauces, robles, lomas)
        ]

    def entraron():
        return set(ObraEnInventarioInicial.objects.values_list("obra", flat=True))

    antes = lo_de_cada_una()
    assert antes[0][0] == {(None, None): D(615)} and set(antes[0][1]) == {"MAT-ARE"}
    assert antes[3] == ({}, {})  # el conteo físico no es consumo

    with como_antes(ANTES) as entonces, pytest.raises(LookupError):
        entonces.get_model("almacen", "ParteDelInventarioInicial")

    assert lo_de_cada_una() == antes
    assert entraron() == {arce.obra.pk, encinos.obra.pk}
    partes = ParteDelInventarioInicial.objects.values_list(
        "movimiento__insumo__clave", "obra", "cantidad"
    )
    assert set(partes) == {("MAT-CEM", arce.obra.pk, D(3)), ("MAT-ARE", arce.obra.pk, D(4))}
    # Control: las que no lo hicieron aún pueden; la que ya, no.
    assert conteos.crear_inventario_inicial(sauces.almacenista, sauces.obra).inicial
    with pytest.raises(conteos.ConteoRechazado, match="ya tiene su inventario inicial"):
        conteos.crear_inventario_inicial(arce.almacenista, arce.obra)


def test_no_se_revierte_con_un_almacen_que_surte_a_varias_obras():
    uno, dos = obra_con_almacen("Cumbres Etapa 1"), obra_con_almacen("Cumbres Etapa 2")
    comparten(dos.obra, con=uno.obra)
    hacer_inventario_inicial(uno.almacenista, _contado(uno, MAT_CEM="7"))
    aplicadas = set(MigrationRecorder(connection).applied_migrations())

    with pytest.raises(RuntimeError, match="surte a varias obras"):
        MigrationExecutor(connection).migrate([ANTES])

    assert set(MigrationRecorder(connection).applied_migrations()) == aplicadas
    assert ParteDelInventarioInicial.objects.get().obra == uno.obra
