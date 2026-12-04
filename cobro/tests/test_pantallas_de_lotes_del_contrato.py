"""Los lotes del contrato con el cliente y la pantalla de agregar lotes, agrupados como la lista de
lotes de la obra (#348): por etapa o por manzana según «Agrupar por», o planos con «ninguno»."""

import re

import pytest
from django.urls import reverse

from cobro import contratos
from cobro.tests.utiles import contrato
from obras.tests.utiles import asignar, crear_obra, crear_usuario
from presupuesto import ficha_del_lote, vigente
from presupuesto.tests.utiles import publicar_sintetico
from tests.elementos import elemento, elementos

pytestmark = pytest.mark.django_db


@pytest.fixture
def obra():
    obra = crear_obra()
    publicar_sintetico(obra, nivel_de_lotificacion=2)
    return obra


@pytest.fixture
def lotes(obra):
    """Uno y tres en la Manzana 10 (no consecutivos), dos en la 2 y, si hay más, sin manzana.
    Por etapa: uno y dos en la Etapa 11, tres en la 3 y el resto sin etapa."""
    (presupuesto,) = vigente.presupuestos(obra)
    todos = vigente.lotes(presupuesto)
    diez = ficha_del_lote.nueva_manzana(obra, "Manzana 10")
    dos_m = ficha_del_lote.nueva_manzana(obra, "Manzana 2")
    once = ficha_del_lote.nueva_etapa(obra, "Etapa 11")
    tres_e = ficha_del_lote.nueva_etapa(obra, "Etapa 3")
    uno, dos, tres = todos[:3]
    for lote, manzana, etapa in ((uno, diez, once), (dos, dos_m, once), (tres, diez, tres_e)):
        ficha_del_lote.cambiar(lote, manzana=manzana, etapa=etapa)
    return todos


@pytest.fixture
def control(obra):
    usuario = crear_usuario("control")
    asignar(usuario, "control-de-obra", obra)
    return usuario


@pytest.fixture
def del_valle(obra, control):
    return contrato(obra, quien=control)


def _grupos(html, marca):
    """Cada grupo: su etiqueta, su cuenta y los pk de sus lotes, en orden."""
    return [
        (
            re.search(r'data-grupo="([^"]*)"', grupo)[1],
            re.sub(r"<[^>]+>", "", elemento(grupo, "[data-cuenta]")).strip(),
            [int(pk) for pk in re.findall(rf'{marca}="(\d+)"', grupo)],
        )
        for grupo in elementos(html, "[data-grupo]")
    ]


def _vista(client, contrato, **datos):
    return client.get(reverse("cobro:contrato", args=[contrato.pk]), datos).text


def _agregar(client, contrato, **datos):
    return client.get(reverse("cobro:lotes", args=[contrato.pk]), datos).text


def test_la_vista_del_contrato_agrupa_sus_lotes_por_manzana_en_orden_natural(
    client, control, lotes, del_valle
):
    uno, dos, tres, *resto = lotes
    contratos.agregar_lotes(del_valle, lotes)
    client.force_login(control)

    vista = _vista(client, del_valle, agrupar="manzana")

    seccion = elemento(vista, "[data-lotes-del-contrato]")
    assert _grupos(seccion, "data-lote") == [
        ("Manzana 2", "1", [dos.pk]),
        ("Manzana 10", "2", [uno.pk, tres.pk]),
        *([("Sin manzana", str(len(resto)), [lote.pk for lote in resto])] if resto else []),
    ]


def test_la_vista_del_contrato_agrupa_por_etapa_por_omision_y_dice_manzana_y_etapa(
    client, control, lotes, del_valle
):
    uno, dos, tres, *_resto = lotes
    contratos.agregar_lotes(del_valle, [tres, dos, uno])
    client.force_login(control)

    vista = _vista(client, del_valle)

    seccion = elemento(vista, "[data-lotes-del-contrato]")
    assert _grupos(seccion, "data-lote") == [
        ("Etapa 3", "1", [tres.pk]),
        ("Etapa 11", "2", [uno.pk, dos.pk]),
    ]
    de_dos = elemento(elemento(seccion, f"[data-lote={dos.pk}]"), "[data-clasificacion]")
    de_tres = elemento(elemento(seccion, f"[data-lote={tres.pk}]"), "[data-clasificacion]")
    assert "Manzana 2 · Etapa 11" in de_dos
    assert "Manzana 10 · Etapa 3" in de_tres


def test_la_vista_del_contrato_dice_el_presupuesto_una_vez_y_no_en_cada_renglon(
    client, control, lotes, del_valle
):
    contratos.agregar_lotes(del_valle, lotes[:3])
    client.force_login(control)
    presupuesto = lotes[0].renglon.presupuesto.nombre

    seccion = elemento(_vista(client, del_valle), "[data-lotes-del-contrato]")

    assert presupuesto in elemento(seccion, "[data-presupuestos]")
    assert seccion.count(presupuesto) == 1
    for lote in lotes[:3]:
        assert lote.nombre in elemento(seccion, f"[data-lote={lote.pk}]")  # el control


def test_con_ninguno_la_vista_del_contrato_lista_sus_lotes_planos(
    client, control, lotes, del_valle
):
    contratos.agregar_lotes(del_valle, lotes)
    client.force_login(control)

    plana = elemento(_vista(client, del_valle, agrupar="ninguno"), "[data-lotes-del-contrato]")
    agrupada = elemento(_vista(client, del_valle, agrupar="manzana"), "[data-lotes-del-contrato]")

    assert "data-grupo" not in plana
    assert "data-grupo" in agrupada  # el control: la misma vista sí agrupa
    en_orden = [int(pk) for pk in re.findall(r'data-lote="(\d+)"', plana)]
    assert en_orden == [lote.pk for lote in lotes]


def test_agregar_lotes_agrupa_sus_casillas_con_el_prototipo_en_cada_una(
    client, control, obra, lotes, del_valle
):
    uno, dos, tres, *resto = lotes
    otro = contrato(obra, "INF-0002", quien=control)
    contratos.agregar_lotes(otro, resto)  # solo quedan uno, dos y tres por agregar
    client.force_login(control)
    presupuesto = uno.renglon.presupuesto.nombre

    pantalla = _agregar(client, del_valle, agrupar="manzana")

    assert _grupos(pantalla, "data-lote") == [
        ("Manzana 2", "1", [dos.pk]),
        ("Manzana 10", "2", [uno.pk, tres.pk]),
    ]
    for lote in (uno, dos, tres):
        casilla = elemento(pantalla, f"[data-lote={lote.pk}]")
        assert presupuesto in casilla
        assert f'name="lote" value="{lote.pk}"' in casilla


def test_con_ninguno_agregar_lotes_pinta_las_casillas_planas(client, control, lotes, del_valle):
    client.force_login(control)

    plana = _agregar(client, del_valle, agrupar="ninguno")
    agrupada = _agregar(client, del_valle, agrupar="etapa")

    assert "data-grupo" not in plana
    assert "data-grupo" in agrupada  # el control
    casillas = re.findall(r'name="lote" value="(\d+)"', elemento(plana, "[data-por-agregar]"))
    assert [int(pk) for pk in casillas] == [lote.pk for lote in lotes]


def test_agregar_lotes_solo_agrupa_sin_filtrar_y_lo_agrupado_se_agrega_igual(
    client, control, lotes, del_valle
):
    uno, dos, tres, *_resto = lotes
    client.force_login(control)

    # Ni la pantalla ofrece el filtro de etapa y manzana ni lo aplica si llega en la URL.
    pantalla = elemento(
        _agregar(client, del_valle, manzana=uno.manzana.pk, agrupar="etapa"), "[data-por-agregar]"
    )
    agregar = client.post(
        reverse("cobro:lotes", args=[del_valle.pk]) + "?agrupar=manzana",
        {"lote": [uno.pk, tres.pk]},
    )

    assert 'name="agrupar"' in pantalla
    assert 'name="manzana"' not in pantalla
    assert 'name="etapa"' not in pantalla
    assert _grupos(pantalla, "data-lote")[:2] == [
        ("Etapa 3", "1", [tres.pk]),
        ("Etapa 11", "2", [uno.pk, dos.pk]),
    ]
    assert agregar.status_code == 302
    assert [f.lote for f in contratos.lotes(del_valle)] == [uno, tres]


def test_la_vista_del_contrato_no_filtra_y_su_cuenta_es_la_de_la_lista(
    client, control, lotes, del_valle
):
    uno, dos, tres, *_resto = lotes
    contratos.agregar_lotes(del_valle, [uno, dos, tres])
    client.force_login(control)

    vista = _vista(client, del_valle, manzana=uno.manzana.pk, agrupar="manzana")

    seccion = elemento(vista, "[data-lotes-del-contrato]")
    assert 'name="agrupar"' in seccion
    assert 'name="manzana"' not in seccion
    assert re.search(r'<h2 id="lotes">Lotes <span class="seccion__cuenta">3</span>', seccion)
    assert _grupos(seccion, "data-lote") == [
        ("Manzana 2", "1", [dos.pk]),
        ("Manzana 10", "2", [uno.pk, tres.pk]),
    ]
