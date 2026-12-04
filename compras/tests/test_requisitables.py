"""`compras` conserva sus nombres `es_requisitable` y `requisitables`, pero la regla la responde
`presupuesto` (spec #558, punto 4): con los 18 insumos de `presupuesto/tests`, los dos dan los
mismos cinco, y `compras/models.py` ya no enumera tipos de recurso."""

import inspect

import pytest

from compras import models as modelos_de_compras
from compras.models import es_requisitable, requisitables
from obras.tests.utiles import crear_obra
from presupuesto.models import Insumo, TipoRecurso
from presupuesto.tests.test_insumos_que_se_compran import SE_COMPRAN, dieciocho_insumos


@pytest.mark.django_db
def test_es_requisitable_y_requisitables_responden_los_mismos_cinco():
    obra = crear_obra()
    insumos = dieciocho_insumos(obra)

    por_la_pregunta = {i.clave for i in insumos if es_requisitable(i)}
    por_el_filtro = set(
        requisitables(Insumo.objects.filter(obra=obra)).values_list("clave", flat=True)
    )

    assert por_la_pregunta == SE_COMPRAN
    assert por_el_filtro == SE_COMPRAN


def test_compras_responde_lo_que_presupuesto_le_responde(monkeypatch):
    """Una copia de la regla en `compras`, aunque hoy dé lo mismo, no pasa por `presupuesto`:
    con otra respuesta de `presupuesto`, la de `compras` es esa, tal cual."""
    preguntados = []
    la_pregunta, el_filtro, insumo, consulta = object(), object(), object(), object()
    monkeypatch.setattr(
        modelos_de_compras, "se_compra", lambda i: preguntados.append(i) or la_pregunta
    )
    monkeypatch.setattr(
        modelos_de_compras, "que_se_compran", lambda c: preguntados.append(c) or el_filtro
    )

    assert es_requisitable(insumo) is la_pregunta
    assert requisitables(consulta) is el_filtro
    assert preguntados == [insumo, consulta]


def test_compras_no_escribe_la_regla():
    fuente = inspect.getsource(modelos_de_compras)

    assert "unidad__contains" not in fuente
    for tipo in (
        TipoRecurso.MATERIAL,
        TipoRecurso.HERRAMIENTA,
        TipoRecurso.EQUIPO,
        TipoRecurso.EQUIPO_CON_COSTO_HORARIO,
        TipoRecurso.FLETE,
    ):
        assert f"TipoRecurso.{tipo.name}" not in fuente
    # Control: la fuente sí es la de compras.
    assert "def es_requisitable" in fuente
