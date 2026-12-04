"""Cada concepto del contrato dice de qué partidas de control viene (#347, spec #329): en el
catálogo, plegadas y agrupadas por prototipo › nivel; en unidades terminadas, en el encabezado de
la sección de su concepto. Lo que no tiene nivel lleva el rótulo único; las ligadas que ya
salieron de los prototipos del contrato se rotulan «fuera». La consulta de las partidas ligadas
no va en `catalogo.de`, la que usa cada borrador, vista previa, PDF y emisión."""

import re
from decimal import Decimal as D

import pytest
from django.db import connection
from django.test.utils import CaptureQueriesContext
from django.urls import reverse

from cobro import catalogo
from cobro.tests.utiles import arbol_de_ligadas
from presupuesto import partidas
from presupuesto.agrupar import TODO_EL_EDIFICIO
from presupuesto.tests.utiles import con_edificios, publicar_sintetico
from tests.elementos import elemento, elementos

pytestmark = pytest.mark.django_db


def _concepto(elegido, quien, clave, descripcion, unidad_de_conteo="nivel"):
    return catalogo.agregar(
        quien,
        elegido,
        clave=clave,
        grupo="4.2 Obra civil",
        descripcion=descripcion,
        unidad="NIVEL",
        cantidad=D("12"),
        precio_alzado=D("4321.09"),
        unidad_de_conteo=unidad_de_conteo,
    )


def _texto(html) -> str:
    return " ".join(re.sub(r"<[^>]+>", " ", html).split())


def _ligadas(html, concepto) -> str:
    return elemento(elemento(html, f"[data-concepto='{concepto.pk}']"), "[data-partidas-ligadas]")


def _del_encabezado(html, concepto) -> str:
    seccion = elemento(html, f"[data-seccion-del-concepto='{concepto.pk}']")
    return elemento(seccion, "[data-partidas-del-concepto]")


def _rama_modelo(posicion):
    return next(p for p in posicion.partidas if p.pk == posicion.clave)


@pytest.fixture
def ligados(control, presupuesto, del_valle, muros):
    """Muros: PB, N1 y N3 (sin nivel) ligados en desorden; Pisos: N2; Limpieza: a mano."""
    partidas.etiquetar(control, presupuesto, {_rama_modelo(muros["Muro N3"]): ""})
    muros_ = _concepto(del_valle, control, "4.2.1", "Muros por nivel")
    pisos = _concepto(del_valle, control, "4.2.2", "Pisos por nivel")
    limpieza = _concepto(del_valle, control, "4.2.3", "Limpieza final", unidad_de_conteo="")
    catalogo.ligar(muros_, [muros["Muro N3"].clave, muros["Muro N1"].clave, muros["Muro PB"].clave])
    catalogo.ligar(pisos, [muros["Muro N2"].clave])
    return muros_, pisos, limpieza


def _catalogo(client, quien, elegido) -> str:
    client.force_login(quien)
    return client.get(reverse("cobro:catalogo", args=[elegido.pk])).text


def test_cada_concepto_del_catalogo_lista_sus_partidas_plegadas_por_prototipo_y_nivel(
    client, control, presupuesto, del_valle, ligados
):
    muros_, pisos, limpieza = ligados

    html = elemento(_catalogo(client, control, del_valle), "[data-catalogo]")

    de_muros = _ligadas(html, muros_)
    # Plegadas: un <details> cerrado.
    assert de_muros.startswith("<details") and " open" not in de_muros.split(">", 1)[0]
    # En el orden del árbol (no en el que se ligaron) y lo sin nivel al final, con el rótulo único.
    assert arbol_de_ligadas(de_muros) == [
        (
            presupuesto.nombre,
            [("PB", ["Muro PB"]), ("N1", ["Muro N1"]), (TODO_EL_EDIFICIO, ["Muro N3"])],
        )
    ]
    de_pisos = _ligadas(html, pisos)
    assert arbol_de_ligadas(de_pisos) == [(presupuesto.nombre, [("N2", ["Muro N2"])])]
    # El concepto a mano no lista partidas y conserva su etiqueta; los ligados no la llevan.
    a_mano = elemento(html, f"[data-concepto='{limpieza.pk}']")
    assert elementos(a_mano, "[data-partidas-ligadas]") == []
    assert ">a mano<" in a_mano
    assert ">a mano<" not in elemento(html, f"[data-concepto='{muros_.pk}']")
    assert "Sin nivel" not in html


def test_una_partida_ligada_que_salio_de_los_prototipos_del_contrato_se_rotula_fuera(
    client, obra, control, presupuesto, del_valle, ligados
):
    muros_, pisos, _ = ligados
    # «Muro N1» sale del presupuesto: su posición ya no está en los prototipos del contrato.
    publicar_sintetico(obra, con_edificios(3, niveles=("PB", "N2", "N3")), nivel_de_lotificacion=2)

    html = elemento(_catalogo(client, control, del_valle), "[data-catalogo]")

    de_muros = _ligadas(html, muros_)
    renglones = {
        _texto(elemento(p, "[data-nombre-de-la-partida]")): p
        for p in elementos(de_muros, "[data-partida-ligada]")
    }
    assert set(renglones) == {"Muro PB", "Muro N1", "Muro N3"}
    assert _texto(elemento(renglones["Muro N1"], "[data-fuera]")) == "fuera"
    assert elementos(renglones["Muro PB"], "[data-fuera]") == []
    assert elementos(renglones["Muro N3"], "[data-fuera]") == []
    de_pisos = _ligadas(html, pisos)
    assert elementos(de_pisos, "[data-fuera]") == []


def test_cada_seccion_de_unidades_terminadas_encabeza_con_las_partidas_de_su_concepto(
    client, control, presupuesto, del_valle, ligados
):
    muros_, pisos, _ = ligados
    client.force_login(control)

    html = client.get(reverse("cobro:unidades", args=[del_valle.pk])).text

    de_muros = _del_encabezado(html, muros_)
    assert arbol_de_ligadas(de_muros) == [
        (
            presupuesto.nombre,
            [("PB", ["Muro PB"]), ("N1", ["Muro N1"]), (TODO_EL_EDIFICIO, ["Muro N3"])],
        )
    ]
    de_pisos = _del_encabezado(html, pisos)
    assert arbol_de_ligadas(de_pisos) == [(presupuesto.nombre, [("N2", ["Muro N2"])])]
    assert "Sin nivel" not in html


def _consultas(client, url) -> int:
    with CaptureQueriesContext(connection) as consultas:
        assert client.get(url).status_code == 200
    return len(consultas)


def test_las_partidas_ligadas_no_agregan_una_consulta_por_concepto_ni_por_partida(
    client, control, del_valle, muros
):
    """Con más conceptos y más partidas ligadas, el catálogo y las unidades hacen las mismas
    consultas; y `catalogo.de` (borrador, vista previa, PDF, emisión) no carga partidas."""
    client.force_login(control)
    uno = _concepto(del_valle, control, "4.2.1", "Muros por nivel")
    catalogo.ligar(uno, [muros["Muro PB"].clave])
    urls = [reverse(n, args=[del_valle.pk]) for n in ("cobro:catalogo", "cobro:unidades")]
    antes = [_consultas(client, url) for url in urls]
    with CaptureQueriesContext(connection) as del_catalogo:
        catalogo.de(del_valle)

    catalogo.ligar(uno, [muros["Muro N1"].clave])
    otro = _concepto(del_valle, control, "4.2.2", "Pisos por nivel")
    catalogo.ligar(otro, [muros["Muro N2"].clave, muros["Muro N3"].clave])

    assert [_consultas(client, url) for url in urls] == antes
    with CaptureQueriesContext(connection) as despues:
        conceptos = catalogo.de(del_valle)
    assert len(despues) == len(del_catalogo) == 3  # conceptos, planos, cuántas ligadas
    assert [c.ligadas for c in conceptos] == [2, 2]
