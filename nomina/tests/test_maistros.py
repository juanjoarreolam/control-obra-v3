"""El catálogo de maistros mayores (#233, ADR 0015): alta con sus obras, baja lógica y obras
sin historial. Dado de baja o fuera de una obra, ya no se elige ahí; lo capturado se queda."""

import pytest
from django.urls import reverse

from avance import capturas
from compras.tests.utiles import arboleda
from obras import maistros
from obras.tests.utiles import crear_obra, crear_usuario
from tests.fotos_de_avance import capturar_con_foto

pytestmark = pytest.mark.django_db


@pytest.fixture
def g():
    return arboleda()


@pytest.fixture
def rh():
    return crear_usuario("recursos-humanos")


def test_el_alta_lleva_nombre_categoria_obras_y_quien_la_hizo(g, rh):
    valle = crear_obra("Real del Valle")

    chuy = maistros.dar_de_alta(rh, "  Chuy Ibarra ", categoria=" Albañil ", obras=[g.obra, valle])

    assert (chuy.nombre, chuy.categoria, chuy.activo, chuy.creado_por) == (
        "Chuy Ibarra",
        "Albañil",
        True,
        rh,
    )
    assert list(maistros.de_la_obra(g.obra)) == [chuy]
    assert list(maistros.de_la_obra(valle)) == [chuy]


def test_sin_nombre_no_se_da_de_alta(rh):
    with pytest.raises(maistros.MaistroRechazado, match="nombre"):
        maistros.dar_de_alta(rh, "   ")


def test_darlo_de_baja_lo_quita_de_los_selectores_y_conserva_sus_capturas(
    client, g, rh, archivos_en_memoria
):
    chuy = maistros.dar_de_alta(rh, "Chuy Ibarra", obras=[g.obra])
    muros = g.muros(1)
    capturar_con_foto(archivos_en_memoria, g.residente, g.obra, [muros], 50, maistro=chuy)

    maistros.cambiar(chuy, nombre="Chuy Ibarra", activo=False, obras=[g.obra], entre=[g.obra])

    assert list(maistros.de_la_obra(g.obra)) == []
    with pytest.raises(capturas.CapturaRechazada, match="dado de baja"):
        capturar_con_foto(archivos_en_memoria, g.residente, g.obra, [muros], 75, maistro=chuy)
    assert capturas.historial(muros, muros.lote)[0].maistro == chuy
    client.force_login(g.residente)
    hoja = client.get(reverse("avance:lote", args=[g.presupuesto.pk, muros.lote_id])).text
    partida = client.get(reverse("avance:partida", args=[muros.pk])).text
    assert "Chuy Ibarra" not in hoja
    formulario, _, historial = partida.partition("<h2>Historial</h2>")
    assert "Chuy Ibarra" not in formulario and "Chuy Ibarra" in historial


def test_quitarlo_de_una_obra_lo_quita_solo_de_esa(g, rh, archivos_en_memoria):
    valle = crear_obra("Real del Valle")
    chuy = maistros.dar_de_alta(rh, "Chuy Ibarra", obras=[g.obra, valle])

    maistros.cambiar(chuy, nombre="Chuy Ibarra", activo=True, obras=[valle], entre=[g.obra, valle])

    assert list(maistros.de_la_obra(g.obra)) == []
    assert list(maistros.de_la_obra(valle)) == [chuy]
    with pytest.raises(capturas.CapturaRechazada, match="no está en esta obra"):
        capturar_con_foto(archivos_en_memoria, g.residente, g.obra, [g.muros(1)], 50, maistro=chuy)


def test_quien_cambia_las_obras_solo_toca_las_suyas(g, rh):
    valle = crear_obra("Real del Valle")
    chuy = maistros.dar_de_alta(rh, "Chuy Ibarra", obras=[g.obra, valle])

    maistros.cambiar(chuy, nombre="Chuy Ibarra", activo=True, obras=[], entre=[g.obra])

    assert list(maistros.de_la_obra(g.obra)) == []
    assert list(maistros.de_la_obra(valle)) == [chuy]  # no la ve: se queda como estaba
