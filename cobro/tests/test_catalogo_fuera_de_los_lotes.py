"""Lo sin nivel de un prototipo con lotes, en el catálogo del contrato con el cliente, va bajo
«Todo el edificio» aunque su primera posición haya quedado fuera de los lotes (spec #844): el
rótulo lo decide la agrupación con el presupuesto, no la primera fila. «Sin área» es de
urbanización."""

import pytest
from django.contrib.auth import get_user_model
from django.urls import reverse

from cobro import catalogo, contratos
from cobro.tests.utiles import arbol_de_ligadas, contrato, ligado
from compras.tests.utiles import arboleda
from presupuesto import partidas, vigente
from presupuesto.agrupar import SIN_AREA, TODO_EL_EDIFICIO
from presupuesto.tests.utiles import unica_cimentacion_fuera_de_los_lotes
from tests.elementos import elemento

pytestmark = pytest.mark.django_db


def _control():
    return get_user_model().objects.get(username="control")


@pytest.fixture
def con_la_primera_fuera():
    """Arboleda, con «Cimentación» (la primera posición) fuera de los lotes y «Muros» en sus
    tres, las dos sin etiqueta; y un contrato con el cliente que cubre sus lotes."""
    g = arboleda()
    unica_cimentacion_fuera_de_los_lotes(g.obra, _control())
    elegido = contrato(g.obra, quien=_control())
    contratos.agregar_lotes(elegido, vigente.lotes(g.presupuesto))
    cimentacion, muros = vigente.posiciones(g.presupuesto)
    assert (cimentacion.nombre, muros.nombre) == ("Cimentación", "Muros")
    assert not cimentacion.con_lotes and muros.con_lotes
    assert cimentacion.etiqueta == muros.etiqueta == ""
    return g, elegido


def test_lo_sin_nivel_va_bajo_todo_el_edificio_aunque_la_primera_posicion_quedo_fuera(
    client, con_la_primera_fuera
):
    g, elegido = con_la_primera_fuera
    concepto = ligado(elegido, _control(), "nivel", vigente.posiciones(g.presupuesto))
    client.force_login(_control())

    html = client.get(reverse("cobro:catalogo", args=[elegido.pk])).text

    del_concepto = elemento(
        elemento(elemento(html, "[data-catalogo]"), f"[data-concepto='{concepto.pk}']"),
        "[data-partidas-ligadas]",
    )
    assert arbol_de_ligadas(del_concepto) == [
        (g.presupuesto.nombre, [(TODO_EL_EDIFICIO, ["Cimentación", "Muros"])])
    ]
    assert SIN_AREA not in del_concepto


def test_en_el_mismo_catalogo_lo_sin_etiqueta_de_urbanizacion_es_sin_area(con_la_primera_fuera):
    """Un contrato con el cliente solo cubre lotes: la urbanización entra a la agrupación del
    catálogo (`por_prototipo_y_nivel`) junto al prototipo, no por la pantalla."""
    g, _ = con_la_primera_fuera
    u = arboleda(
        obra="Urbanización", sufijo="-u", nombre="Urbanización", nivel_de_lotificacion=None
    )
    de_urbanizacion = vigente.posiciones(u.presupuesto)
    partidas.etiquetar(
        get_user_model().objects.get(username="control-u"),
        u.presupuesto,
        {p.manda: "" for p in de_urbanizacion},
    )
    filas = [
        catalogo.Candidata(p, None)
        for p in vigente.posiciones(g.presupuesto) + vigente.posiciones(u.presupuesto)
    ]

    grupos = catalogo.por_prototipo_y_nivel(filas)

    assert [
        (p.etiqueta, [(n.etiqueta, [f.nombre for f in n.filas]) for n in p.subgrupos])
        for p in grupos
    ] == [
        (g.presupuesto.nombre, [(TODO_EL_EDIFICIO, ["Cimentación", "Muros"])]),
        ("Urbanización", [(SIN_AREA, [p.nombre for p in de_urbanizacion])]),
    ]
