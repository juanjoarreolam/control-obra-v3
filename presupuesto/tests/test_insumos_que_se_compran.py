"""Qué insumo se compra con requisición, y por eso se almacena (spec #558, punto 4): la pregunta
sobre un insumo (`se_compra`) y el filtro sobre una consulta (`que_se_compran`) responden lo
mismo.

Una obra con 18 insumos: uno por cada `TipoRecurso` en «pza» y otro en «(%)mo». Se compran los
cinco en «pza» de material, herramienta, equipo, equipo con costo horario y flete."""

import pytest

from obras.tests.utiles import crear_obra
from presupuesto.models import Insumo, TipoRecurso, que_se_compran, se_compra

pytestmark = pytest.mark.django_db

SE_COMPRAN = {
    f"{TipoRecurso.MATERIAL.value}-pza",
    f"{TipoRecurso.HERRAMIENTA.value}-pza",
    f"{TipoRecurso.EQUIPO.value}-pza",
    f"{TipoRecurso.EQUIPO_CON_COSTO_HORARIO.value}-pza",
    f"{TipoRecurso.FLETE.value}-pza",
}


def dieciocho_insumos(obra) -> list[Insumo]:
    """Uno por cada tipo de recurso en «pza» y otro en «(%)mo»; la clave es `<tipo>-<unidad>`."""
    return [
        Insumo.objects.create(
            obra=obra,
            clave=f"{tipo.value}-{'pza' if unidad == 'pza' else 'pct'}",
            descripcion=f"{tipo.label} en {unidad}",
            unidad=unidad,
            tipo=tipo,
            costo=10,
        )
        for tipo in TipoRecurso
        for unidad in ("pza", "(%)mo")
    ]


def test_la_pregunta_y_el_filtro_responden_los_mismos_cinco():
    obra = crear_obra()
    insumos = dieciocho_insumos(obra)
    assert len(insumos) == 18

    por_la_pregunta = {i.clave for i in insumos if se_compra(i)}
    por_el_filtro = set(
        que_se_compran(Insumo.objects.filter(obra=obra)).values_list("clave", flat=True)
    )

    assert por_la_pregunta == SE_COMPRAN
    assert por_el_filtro == SE_COMPRAN
    # Controles de lo que queda fuera: mano de obra en «pza», herramienta en «(%)mo».
    assert f"{TipoRecurso.MANO_DE_OBRA.value}-pza" not in por_el_filtro
    assert f"{TipoRecurso.HERRAMIENTA.value}-pct" not in por_el_filtro


def test_el_filtro_respeta_la_consulta_que_recibe():
    """Filtra la consulta dada, no todos los insumos: los de otra obra no se cuelan."""
    obra = crear_obra()
    otra = crear_obra("Otra obra")
    dieciocho_insumos(obra)
    dieciocho_insumos(otra)

    obras = list(que_se_compran(Insumo.objects.filter(obra=obra)).values_list("obra", flat=True))

    assert obras == [obra.pk] * 5
