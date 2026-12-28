"""Los inventarios iniciales que ya había quedan con la obra que los abrió y, los hechos, con toda
su diferencia como parte de ella: cada cifra de un almacén de una sola obra sale igual, hasta el
último decimal, que antes de la migración (0027 y 0028 de `almacen`, spec #210)."""

import datetime
from decimal import Decimal as D

import pytest
from django.db import IntegrityError, transaction

from almacen import conteos, libro
from almacen.models import (
    Ajuste,
    Conteo,
    EstadoDeAjuste,
    EstadoDeConteo,
    ObraDelInventarioInicial,
    ParteDeAjuste,
)
from almacen.tests.almacen_comun import compartir
from almacen.tests.inventario_inicial import direccion_de, hacer_inventario_inicial
from almacen.tests.test_salidas import obra_con_almacen
from tests.migraciones import como_antes

pytestmark = pytest.mark.django_db(transaction=True, serialized_rollback=True)

ANTES = ("almacen", "0026_cada_conteo_con_su_almacen")
SIEMPRE = datetime.date(2099, 12, 31)
CEMENTO, ARENA = "MAT-CEM", "MAT-ARE"


def _conteo(g, contado: dict[str, str]) -> Conteo:
    conteo = conteos.crear_inventario_inicial(g.almacenista, g.obra)
    for clave, cantidad in contado.items():
        renglon = conteos.agregar(g.almacenista, conteo, g.insumo(clave))
        conteos.contar(g.almacenista, renglon, D(cantidad))
    return conteo


def _con_diferencias(nombre: str):
    """10 bulto a 200 y 3 a 211: contados 9.1234567891, y 4.5 m3 de arena que nadie registró."""
    g = obra_con_almacen(nombre)
    g.entra(CEMENTO, "10", costo="200")
    g.entra(CEMENTO, "3", costo="211")  # promedio periódico
    return g, _conteo(g, {CEMENTO: "9.1234567891", ARENA: "4.5"})


def _cifras(obra) -> tuple:
    sobrante = {
        clave: (s.importe, s.registrado)
        for clave, s in conteos.sobrante_del_inventario_inicial(obra).items()
    }
    return (
        libro.consumo(obra),
        libro.consumo_por_dia(obra, al=SIEMPRE),
        libro.cuadre(obra, SIEMPRE),
        sobrante,
    )


@pytest.fixture
def obras():
    """Una obra por cada forma en que pudo quedar un inventario inicial."""
    hechas = {}
    hechas["autorizado"], conteo = _con_diferencias("Autorizado")
    hacer_inventario_inicial(hechas["autorizado"].almacenista, conteo)

    # Como se cerraban antes de que se autorizaran: «cerrado», con sus ajustes «aplicado».
    g, conteo = _con_diferencias("Aplicado")
    hacer_inventario_inicial(g.almacenista, conteo)
    Conteo.objects.filter(pk=conteo.pk).update(estado=EstadoDeConteo.CERRADO)
    Ajuste.objects.filter(conteo=conteo).update(estado=EstadoDeAjuste.APLICADO)
    hechas["aplicado"] = g

    g = hechas["sin diferencias"] = obra_con_almacen("Sin diferencias")
    g.entra(CEMENTO, "10", costo="200")
    hacer_inventario_inicial(g.almacenista, _conteo(g, {CEMENTO: "10"}))

    g, conteo = _con_diferencias("Rechazado")
    conteos.terminar(g.almacenista, conteo)
    conteos.rechazar(direccion_de(g.obra), conteo, "Mal contado")
    hechas["rechazado"] = g

    g, conteo = _con_diferencias("Descartado")
    conteos.descartar(conteo)
    hechas["descartado"] = g

    hechas["en captura"], _ = _con_diferencias("En captura")

    g, conteo = _con_diferencias("Por autorizar")
    conteos.terminar(g.almacenista, conteo)
    hechas["por autorizar"] = g

    # Un conteo físico con diferencias no es de nadie.
    g = hechas["conteo físico"] = obra_con_almacen("Conteo físico")
    g.entra(CEMENTO, "10", costo="200")
    conteo = conteos.crear(g.almacenista, g.obra, todos=True)
    conteos.contar(g.almacenista, conteo.renglones.get(), D(8))
    hacer_inventario_inicial(g.almacenista, conteo)
    return hechas


def _escrito() -> tuple[set, set]:
    return (
        set(ObraDelInventarioInicial.objects.values_list("conteo", "obra")),
        set(ParteDeAjuste.objects.values_list("ajuste", "obra", "cantidad", "importe")),
    )


def test_cada_obra_dice_las_mismas_cifras_que_antes(obras):
    antes = {nombre: _cifras(g.obra) for nombre, g in obras.items()}
    escrito = _escrito()

    with como_antes(ANTES) as entonces:
        restricciones = entonces.get_model("almacen", "Conteo")._meta.constraints
        assert "un_inventario_inicial_por_obra" in {c.name for c in restricciones}

    assert _escrito() == escrito
    assert {nombre: _cifras(g.obra) for nombre, g in obras.items()} == antes


def test_lo_que_lleno_es_todo_el_movimiento_y_solo_de_los_hechos(obras):
    with como_antes(ANTES):
        pass

    # (10 × 200 + 3 × 211) ÷ 13 = 202.5384615385; faltan 3.8765432109 y sobran 4.5 a 300.
    faltante = D("3.8765432109") * D("202.5384615385")
    for como in ("autorizado", "aplicado"):
        consumo, por_dia, cuadre, sobrante = _cifras(obras[como].obra)
        assert consumo == {(None, None): faltante}
        assert por_dia.faltante_inicial == faltante
        assert cuadre.ajustes == D(1350)
        assert sobrante[ARENA][0] == D(1350)
    for como in ("sin diferencias", "rechazado", "en captura", "por autorizar", "conteo físico"):
        assert not ParteDeAjuste.objects.filter(obra=obras[como].obra).exists(), como
    assert libro.cuadre(obras["conteo físico"].obra, SIEMPRE).ajustes == D(-400)
    con_entrantes = set(ObraDelInventarioInicial.objects.values_list("obra", flat=True))
    sin = {obras["descartado"].obra.pk, obras["conteo físico"].obra.pk}
    assert con_entrantes == {g.obra.pk for g in obras.values()} - sin


def test_el_que_esperaba_autorizacion_se_reparte_al_autorizarlo(obras):
    with como_antes(ANTES):
        pass
    obra = obras["por autorizar"].obra

    conteos.autorizar(direccion_de(obra), conteos.inventario_inicial(obra))

    assert _cifras(obra)[0] == _cifras(obras["autorizado"].obra)[0]


def test_el_que_abrio_la_version_anterior_sin_decir_quien_entra_es_de_su_obra(obras):
    """Mientras se despliega, la anterior abre uno sin sus obras: se autoriza igual."""
    obra = obras["por autorizar"].obra
    conteo = conteos.inventario_inicial(obra)
    conteo.entrantes.all().delete()

    conteos.autorizar(direccion_de(obra), conteo)

    assert _cifras(obra)[0] == _cifras(obras["autorizado"].obra)[0]


def test_no_se_revierte_si_en_un_almacen_entraron_varias_obras():
    una, otra = obra_con_almacen("Cumbres Etapa 1"), obra_con_almacen("Cumbres Etapa 2")
    compartir(una.obra, otra.obra)
    una.entra(CEMENTO, "10", costo="200")
    hacer_inventario_inicial(una.almacenista, _conteo(una, {CEMENTO: "8"}))
    escrito = _escrito()

    with pytest.raises(RuntimeError, match="entró más de una obra"), como_antes(ANTES):
        pass

    assert _escrito() == escrito


def test_de_vuelta_la_base_solo_admite_uno_por_obra(obras):
    obra = obras["autorizado"].obra

    with como_antes(ANTES) as entonces:
        viejo = entonces.get_model("almacen", "Conteo")
        el_suyo = viejo.objects.get(obra_id=obra.pk)
        with (
            pytest.raises(IntegrityError, match="un_inventario_inicial_por_obra"),
            transaction.atomic(),
        ):
            viejo.objects.create(
                obra_id=obra.pk,
                almacen_id=el_suyo.almacen_id,
                creado_por_id=el_suyo.creado_por_id,
                inicial=True,
            )
