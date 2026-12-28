"""El catálogo de maistros mayores (#233, ADR 0015): alta con sus obras, baja lógica y obras
sin historial. Dado de baja o fuera de una obra, ya no se elige ahí; lo capturado se queda."""

import pytest
from django.urls import reverse

from avance import capturas
from compras.tests.utiles import arboleda
from obras import maistros
from obras.models import Maistro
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

    maistros.cambiar(rh, chuy, nombre="Chuy Ibarra", activo=False, obras=[g.obra], entre=[g.obra])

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

    maistros.cambiar(
        rh, chuy, nombre="Chuy Ibarra", activo=True, obras=[valle], entre=[g.obra, valle]
    )

    assert list(maistros.de_la_obra(g.obra)) == []
    assert list(maistros.de_la_obra(valle)) == [chuy]
    with pytest.raises(capturas.CapturaRechazada, match="no está en esta obra"):
        capturar_con_foto(archivos_en_memoria, g.residente, g.obra, [g.muros(1)], 50, maistro=chuy)


def test_quien_cambia_las_obras_solo_toca_las_suyas(g, rh):
    valle = crear_obra("Real del Valle")
    chuy = maistros.dar_de_alta(rh, "Chuy Ibarra", obras=[g.obra, valle])

    maistros.cambiar(rh, chuy, nombre="Chuy Ibarra", activo=True, obras=[], entre=[g.obra])

    assert list(maistros.de_la_obra(g.obra)) == []
    assert list(maistros.de_la_obra(valle)) == [chuy]  # no la ve: se queda como estaba


# Renombrarlo, cambiarle la categoría o darlo de baja es para todas sus obras: lo cambia quien
# mantiene los maistros en todas ellas. Con permiso en parte, solo se le pone o se le quita en las
# de quien guarda.

TAMBIEN_EN_EL_VALLE = (
    "También está en Real del Valle: su nombre, su categoría y su baja los cambia quien mantiene "
    "los maistros en todas sus obras."
)


@pytest.mark.parametrize(
    "cambio",
    [{"nombre": "Jesús Ibarra"}, {"categoria": "Yesero"}, {"activo": False}],
    ids=["nombre", "categoria", "baja"],
)
def test_con_permiso_en_parte_de_sus_obras_sus_datos_no_cambian(g, rh, cambio):
    valle = crear_obra("Real del Valle")
    lomas = crear_obra("Lomas del Sur")
    chuy = maistros.dar_de_alta(rh, "Chuy Ibarra", categoria="Albañil", obras=[g.obra, valle])

    with pytest.raises(maistros.MaistroRechazado) as rechazo:
        maistros.cambiar(rh, chuy, **cambio, obras=[lomas], entre=[g.obra, lomas])

    assert (str(rechazo.value), rechazo.value.campo) == (TAMBIEN_EN_EL_VALLE, None)
    chuy = Maistro.objects.get(pk=chuy.pk)
    assert (chuy.nombre, chuy.categoria, chuy.activo) == ("Chuy Ibarra", "Albañil", True)
    assert sorted(o.nombre for o in chuy.obras.all()) == ["Bosques Arboleda", "Real del Valle"]
    assert (chuy.cambiado_por, chuy.cambiado_en) == (None, None)


def test_con_permiso_en_parte_sin_tocar_sus_datos_solo_cambian_las_obras_de_quien_guarda(g, rh):
    valle = crear_obra("Real del Valle")
    lomas = crear_obra("Lomas del Sur")
    chuy = maistros.dar_de_alta(rh, "Chuy Ibarra", categoria="Albañil", obras=[g.obra, valle])
    control = crear_usuario("control-2")

    # Lo que manda sin cambiar lo que ya decía no es un cambio de sus datos.
    maistros.cambiar(
        control,
        chuy,
        nombre=" Chuy  Ibarra ",
        categoria="Albañil ",
        activo=True,
        obras=[lomas],
        entre=[g.obra, lomas],
    )

    chuy = Maistro.objects.get(pk=chuy.pk)
    assert sorted(o.nombre for o in chuy.obras.all()) == ["Lomas del Sur", "Real del Valle"]
    assert (chuy.nombre, chuy.categoria, chuy.activo) == ("Chuy Ibarra", "Albañil", True)
    assert chuy.cambiado_por == control and chuy.cambiado_en is not None


def test_sin_los_datos_no_los_toca(g, rh):
    chuy = maistros.dar_de_alta(rh, "Chuy Ibarra", categoria="Albañil", obras=[g.obra])

    maistros.cambiar(rh, chuy, obras=[], entre=[g.obra])

    chuy = Maistro.objects.get(pk=chuy.pk)
    assert (chuy.nombre, chuy.categoria, chuy.activo) == ("Chuy Ibarra", "Albañil", True)
    assert list(chuy.obras.all()) == []


def test_con_permiso_en_todas_sus_obras_lo_renombra_y_lo_da_de_baja(g, rh):
    valle = crear_obra("Real del Valle")
    chuy = maistros.dar_de_alta(rh, "Chuy Ibarra", categoria="Albañil", obras=[g.obra, valle])
    entre = [g.obra, valle]

    maistros.cambiar(
        rh, chuy, nombre="Jesús Ibarra", categoria="Yesero", activo=False, obras=entre, entre=entre
    )

    chuy = Maistro.objects.get(pk=chuy.pk)
    assert (chuy.nombre, chuy.categoria, chuy.activo, chuy.cambiado_por) == (
        "Jesús Ibarra",
        "Yesero",
        False,
        rh,
    )


def test_el_sello_es_solo_del_ultimo_cambio_de_verdad(g, rh):
    valle = crear_obra("Real del Valle")
    chuy = maistros.dar_de_alta(rh, "Chuy Ibarra", obras=[g.obra])
    otra = crear_usuario("otra")

    maistros.cambiar(rh, chuy, nombre="Chuy Ibarra", activo=True, obras=[g.obra], entre=[g.obra])
    chuy.refresh_from_db()
    assert (chuy.cambiado_por, chuy.cambiado_en) == (None, None)  # nada cambió

    maistros.cambiar(otra, chuy, obras=[valle], entre=[valle])  # ponerlo en una obra cuenta
    chuy.refresh_from_db()
    assert chuy.cambiado_por == otra and chuy.cambiado_en is not None

    maistros.cambiar(rh, chuy, nombre="Chuy Ibarra", obras=[g.obra], entre=[g.obra, valle])
    chuy.refresh_from_db()
    assert chuy.cambiado_por == rh  # el último: el de antes ya no se guarda
