"""El responsable de cada actividad programada (#229, ADR 0008): el contratista que tiene esa
partida × lote en el alcance vigente de un contrato autorizado, o «propia». Se deriva del alcance
al pedirlo; no se guarda en la actividad. Hoy es el martes 20/10/2026 (`conftest`)."""

import datetime
import re

import pytest
from django.urls import reverse

from compras.tests.utiles import arboleda
from presupuesto import vigente
from programa import hoja
from programa.models import ActividadProgramada
from programa.tests.utiles import de_un_contratista, programar, quitar_del_contrato
from subcontratos import contratos
from subcontratos.tests.utiles import BLOCK, HERRERIA, contrato
from tests.elementos import elemento

pytestmark = pytest.mark.django_db


@pytest.fixture
def g():
    return arboleda()


def _clave(g, partida) -> int:
    """La posición de la partida (`vigente.Posicion.clave`)."""
    return next(p.clave for p in vigente.posiciones(g.presupuesto) if partida in p.partidas)


def _responsables(g, edificio: int) -> dict[str, str]:
    la_hoja = hoja.de(g.presupuesto, g.muros(edificio).lote)
    return {
        fila.partida.nombre: fila.responsable.nombre if fila.responsable else "propia"
        for fila in la_hoja.filas
    }


def _responsable_en(html: str, partida) -> str:
    """Lo que dice el responsable en el renglón de la partida en la hoja del lote."""
    marcado = elemento(elemento(html, f"#partida-{partida.pk}"), "[data-responsable]")
    return re.sub(r"<[^>]+>", "", marcado).strip()


def _cuenta_del_lote(html: str, lote) -> str:
    """Lo que dice el renglón del lote en la lista de lotes del presupuesto, sin etiquetas."""
    return " ".join(re.sub(r"<[^>]+>", " ", elemento(html, f"[data-lote={lote.pk}]")).split())


def test_cada_partida_del_lote_dice_de_que_contratista_es_o_si_es_propia(g):
    de_un_contratista(g, BLOCK, g.muros(1))
    de_un_contratista(g, HERRERIA, g.cimentacion(2))

    assert _responsables(g, 1) == {"Cimentación": "propia", "Muros": BLOCK}
    assert _responsables(g, 2) == {"Cimentación": HERRERIA, "Muros": "propia"}


def test_un_borrador_o_un_contrato_por_autorizar_no_hace_responsable_a_nadie(g):
    borrador = contrato(g.obra, g.residente)
    contratos.editar(
        borrador.creado_por, borrador, contratos.Entra(_clave(g, g.muros(1)), [g.muros(1)], 1000)
    )
    por_autorizar = contrato(g.obra, g.residente, HERRERIA)
    cimentacion = g.cimentacion(1)
    contratos.editar(
        por_autorizar.creado_por,
        por_autorizar,
        contratos.Entra(_clave(g, cimentacion), [cimentacion], 1),
    )
    contratos.enviar(g.residente, por_autorizar)

    assert _responsables(g, 1) == {"Cimentación": "propia", "Muros": "propia"}


def test_al_quitar_la_partida_del_alcance_pasa_a_propia_sin_tocar_la_actividad(time_machine, g):
    muros = g.muros(1)
    programar(g.residente, g.obra, muros, 1, 50)
    elegido = de_un_contratista(g, BLOCK, muros)
    antes = ActividadProgramada.objects.get(partida=muros)
    # Con el reloj fijo, volver a guardarla no cambiaría `capturada_en`.
    time_machine.shift(datetime.timedelta(hours=1))

    quitar_del_contrato(g, elegido, muros)

    assert _responsables(g, 1)["Muros"] == "propia"
    despues = ActividadProgramada.objects.get(partida=muros)
    assert (despues.pk, despues.paso, despues.capturada_en, despues.capturada_por) == (
        antes.pk,
        antes.paso,
        antes.capturada_en,
        antes.capturada_por,
    )


def test_la_hoja_del_lote_muestra_el_responsable_de_cada_partida(client, g):
    de_un_contratista(g, BLOCK, g.muros(1))
    client.force_login(g.residente)

    html = client.get(reverse("programa:lote", args=[g.presupuesto.pk, g.muros(1).lote_id])).text

    assert _responsable_en(html, g.muros(1)) == BLOCK
    assert _responsable_en(html, g.cimentacion(1)) == "Propia"


def test_el_contratista_ya_no_tiene_su_programa_y_la_hoja_interna_lo_nombra(client, g):
    """ADR 0017: las direcciones que fueron del externo ya no existen; el programa interno sigue
    diciendo de quién es cada partida."""
    muros = g.muros(1)
    de_un_contratista(g, BLOCK, muros)
    programar(g.residente, g.obra, muros, 1, 50)
    direcciones = [
        f"/programa/externo/obra/{g.obra.pk}/",
        f"/programa/externo/presupuesto/{g.presupuesto.pk}/",
        f"/programa/externo/presupuesto/{g.presupuesto.pk}/lote/{muros.lote_id}/",
    ]
    client.force_login(g.residente)
    for direccion in direcciones:
        assert client.get(direccion).status_code == 404, direccion

    html = client.get(reverse("programa:lote", args=[g.presupuesto.pk, muros.lote_id])).text
    assert _responsable_en(html, muros) == BLOCK
    assert _responsable_en(html, g.cimentacion(1)) == "Propia"


def test_la_lista_de_lotes_dice_cuantas_actividades_son_de_contratistas(client, g):
    for edificio in (1, 2):
        programar(g.residente, g.obra, g.muros(edificio), 1, 50)
        programar(g.residente, g.obra, g.cimentacion(edificio), 2, 25)
    de_un_contratista(g, BLOCK, g.muros(1), g.cimentacion(1))
    de_un_contratista(g, HERRERIA, g.muros(2))
    client.force_login(g.residente)

    html = client.get(reverse("programa:presupuesto", args=[g.presupuesto.pk])).text

    assert _cuenta_del_lote(html, g.muros(1).lote) == (
        "Entrega de Edificio 1 Sin manzana · Sin etapa 2 actividades · 2 de contratistas"
    )
    assert _cuenta_del_lote(html, g.muros(2).lote) == (
        "Entrega de Edificio 2 Sin manzana · Sin etapa 2 actividades · 1 de contratistas"
    )
    assert _cuenta_del_lote(html, g.muros(3).lote) == (
        "Entrega de Edificio 3 Sin manzana · Sin etapa sin actividades"
    )
