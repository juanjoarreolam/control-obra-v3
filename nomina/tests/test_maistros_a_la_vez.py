"""El maistro a la vez (ADR 0010, enmienda del 2026-12-21; ADR 0015): a la fila del maistro la
bloquea solo `obras.maistros.cambiar`, que lee ya tomada la fila y sus obras. Quien lo renombra
mientras otra persona lo pone en una obra que no es suya espera, ya lo lee en esa obra y se rechaza;
dos personas que cambian sus obras a la vez se forman y quedan los dos cambios.

La primera operación se detiene ya con el candado tomado, en el sello del último cambio
(`timezone.now`); la segunda corre en otro hilo con su propia conexión y espera.
"""

import pytest
from django.utils import timezone

from obras import maistros
from obras.models import Maistro
from obras.tests.utiles import crear_maistro, crear_obra, crear_usuario
from tests import hilos

pytestmark = pytest.mark.django_db(transaction=True, serialized_rollback=True)


@pytest.fixture
def g():
    class G:
        pass

    g = G()
    g.arboleda = crear_obra("Bosques Arboleda")
    g.valle = crear_obra("Real del Valle")
    g.lomas = crear_obra("Lomas del Sur")
    g.cumbres = crear_obra("Cumbres del Sur")
    g.chuy = crear_maistro(g.arboleda, g.valle, nombre="Chuy Ibarra", categoria="Albañil")
    g.de_lomas = crear_usuario("rh-de-lomas")
    g.de_cumbres = crear_usuario("rh-de-cumbres")
    g.de_las_dos = crear_usuario("rh-de-las-dos")
    return g


def _obras(maistro) -> list[str]:
    return sorted(o.nombre for o in Maistro.objects.get(pk=maistro.pk).obras.all())


def test_renombrarlo_mientras_lo_ponen_en_una_obra_ajena_espera_y_se_rechaza(monkeypatch, g):
    detenida = hilos.detener(monkeypatch, timezone, "now")
    pone, renombra = hilos.la_segunda_espera(
        detenida,
        lambda: maistros.cambiar(g.de_lomas, g.chuy, obras=[g.lomas], entre=[g.lomas]),
        lambda: maistros.cambiar(
            g.de_las_dos,
            g.chuy,
            nombre="Jesús Ibarra",
            categoria="Albañil",
            activo=True,
            obras=[g.arboleda, g.valle],
            entre=[g.arboleda, g.valle],
        ),
    )

    pone.resultado()
    with pytest.raises(maistros.MaistroRechazado, match="También está en Lomas del Sur"):
        renombra.resultado()
    chuy = Maistro.objects.get(pk=g.chuy.pk)
    assert (chuy.nombre, chuy.cambiado_por) == ("Chuy Ibarra", g.de_lomas)
    assert _obras(chuy) == ["Bosques Arboleda", "Lomas del Sur", "Real del Valle"]


def test_dos_personas_cambian_sus_obras_a_la_vez_y_quedan_los_dos_cambios(monkeypatch, g):
    detenida = hilos.detener(monkeypatch, timezone, "now")
    una, otra = hilos.la_segunda_espera(
        detenida,
        lambda: maistros.cambiar(g.de_lomas, g.chuy, obras=[g.lomas], entre=[g.lomas]),
        lambda: maistros.cambiar(g.de_cumbres, g.chuy, obras=[g.cumbres], entre=[g.cumbres]),
    )

    una.resultado()
    otra.resultado()
    assert _obras(g.chuy) == [
        "Bosques Arboleda",
        "Cumbres del Sur",
        "Lomas del Sur",
        "Real del Valle",
    ]
    assert Maistro.objects.get(pk=g.chuy.pk).cambiado_por == g.de_cumbres
