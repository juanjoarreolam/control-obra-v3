"""Qué categorías de mano de obra no traen salario base en cada versión vigente, sin explotar
(spec #566, ticket #567): `vigente.sin_salario_base`, sobre `versiones.sin_salario_base`.

El sintético trae dos categorías (MO-ALB Albañil y MO-PEON Peón, 201 y 202), la cuadrilla
(CU-ALB, que no llega a la explosión) y la herramienta menor en `(%)mo` (HE-MEN). Aquí la
herramienta va de tipo 2 de Opus, como mano de obra: aun así no es una categoría."""

import pytest
from django.db import connection
from django.test.utils import CaptureQueriesContext

from obras.tests.utiles import crear_obra
from presupuesto import vigente
from presupuesto.tests import opus_sintetico
from presupuesto.tests.utiles import (
    archivo_sintetico,
    de_otro_archivo,
    publicar_sin_el_peon,
    publicar_sin_el_peon_ni_el_fierrero,
    publicar_sin_salarios,
    publicar_sintetico,
    recursos_con,
)

pytestmark = pytest.mark.django_db


def _recursos():
    return recursos_con("HE-MEN", TipoRecurso=2)


def _completo(obra):
    return publicar_sintetico(obra, archivo_sintetico(recursos=_recursos())).presupuesto


def _los_otros_dos(obra):
    """El publicado sin ningún salario y el publicado sin el del peón."""
    sin_ninguno = publicar_sin_salarios(obra, recursos=_recursos()).presupuesto
    sin_el_peon = publicar_sin_el_peon(obra, recursos=_recursos()).presupuesto
    return sin_ninguno, sin_el_peon


def _claves(faltan):
    return [(i.descripcion, i.clave) for i in faltan.categorias]


def test_cada_presupuesto_vigente_dice_que_categorias_no_traen_salario_base():
    obra = crear_obra()
    completo = _completo(obra)
    sin_ninguno, sin_el_peon = _los_otros_dos(obra)

    respuesta = vigente.sin_salario_base(obra)

    assert set(respuesta) == {completo, sin_ninguno, sin_el_peon}
    assert _claves(respuesta[completo]) == []
    assert _claves(respuesta[sin_ninguno]) == [("Albañil", "MO-ALB"), ("Peón", "MO-PEON")]
    assert respuesta[sin_ninguno].ningun_salario
    assert respuesta[sin_ninguno].anterior_al_importador
    # Al tercero solo le falta el peón, y sí guardó alguno: le falta en Opus.
    assert _claves(respuesta[sin_el_peon]) == [("Peón", "MO-PEON")]
    assert not respuesta[sin_el_peon].ningun_salario
    assert not respuesta[sin_el_peon].anterior_al_importador


def test_la_respuesta_es_de_los_presupuestos_vigentes_de_esa_obra_y_no_de_otra():
    obra, otra = crear_obra(), crear_obra(nombre="Otra obra")
    completo = _completo(obra)
    ajeno = publicar_sin_el_peon(otra, recursos=_recursos()).presupuesto

    de_la_obra = vigente.sin_salario_base(obra)
    de_la_otra = vigente.sin_salario_base(otra)

    assert set(de_la_obra) == {completo}
    assert not de_la_obra[completo].categorias
    assert set(de_la_otra) == {ajeno}
    assert _claves(de_la_otra[ajeno]) == [("Peón", "MO-PEON")]


def test_con_dos_categorias_sin_salario_y_una_con_el_van_las_dos_por_clave():
    obra = crear_obra()
    presupuesto = publicar_sin_el_peon_ni_el_fierrero(obra).presupuesto

    falta = vigente.sin_salario_base(obra)[presupuesto]

    assert _claves(falta) == [("Fierrero", "MO-FIE"), ("Peón", "MO-PEON")]
    assert not falta.ningun_salario
    assert not falta.anterior_al_importador


def test_un_presupuesto_sin_mano_de_obra_no_tiene_nada_que_le_falte():
    # El albañil y el peón como materiales (otras claves) y sin salarios.
    obra = crear_obra()
    sin_mano_de_obra = [
        {**r, "Clave": f"MAT-{r['RecursoId']}", "TipoRecurso": 1}
        if r["RecursoId"] in (201, 202)
        else r
        for r in opus_sintetico.recursos()
    ]
    presupuesto = publicar_sintetico(
        obra, archivo_sintetico(recursos=sin_mano_de_obra, mano_de_obra=[])
    ).presupuesto
    # Control: el mismo archivo con mano de obra y sin salarios sí la lista.
    con_mano_de_obra = publicar_sintetico(obra, de_otro_archivo(mano_de_obra=[])).presupuesto

    respuesta = vigente.sin_salario_base(obra)

    assert _claves(respuesta[presupuesto]) == []
    assert _claves(respuesta[con_mano_de_obra]) == [("Albañil", "MO-ALB"), ("Peón", "MO-PEON")]


def test_cuesta_las_mismas_consultas_con_un_presupuesto_que_con_tres():
    obra = crear_obra()
    _completo(obra)
    with CaptureQueriesContext(connection) as con_uno:
        vigente.sin_salario_base(obra)
    sin_ninguno, sin_el_peon = _los_otros_dos(obra)

    with CaptureQueriesContext(connection) as con_tres:
        respuesta = vigente.sin_salario_base(obra)

    assert len(con_tres) == len(con_uno)
    # Control: con tres sí responde por los tres.
    assert len(respuesta) == 3
    assert _claves(respuesta[sin_ninguno]) == [("Albañil", "MO-ALB"), ("Peón", "MO-PEON")]
    assert _claves(respuesta[sin_el_peon]) == [("Peón", "MO-PEON")]
