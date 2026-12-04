"""Pantalla de maistros mayores (#233): la lista de la constructora con sus obras, alta, edición,
baja lógica y obras, con «mantener los maistros» (`nomina.maistros`) en alguna obra. Quien la
abre solo pone y quita maistros en sus obras (ADR 0004)."""

import pytest
from django.urls import reverse

from obras import maistros
from obras.tests.utiles import asignar, crear_maistro, crear_obra, crear_usuario
from tests.elementos import elementos

pytestmark = pytest.mark.django_db


@pytest.fixture
def obra():
    return crear_obra()


@pytest.fixture
def valle():
    return crear_obra("Real del Valle")


@pytest.fixture
def rh(obra):
    usuario = crear_usuario("recursos-humanos")
    asignar(usuario, "recursos-humanos", obra)
    return usuario


def _mensajes(respuesta) -> list[str]:
    return [str(m) for m in respuesta.context["messages"]]


def test_la_lista_muestra_los_maistros_con_su_categoria_sus_obras_y_los_dados_de_baja(
    client, obra, valle, rh
):
    crear_maistro(obra, valle, nombre="Chuy Ibarra", categoria="Albañil")
    baja = crear_maistro(obra, nombre="Abel Ruiz")  # por nombre iría antes que Chuy
    maistros.cambiar(baja, nombre="Abel Ruiz", activo=False, obras=[obra], entre=[obra])
    client.force_login(rh)

    html = client.get(reverse("nomina:maistros")).text

    chuy, abel = elementos(html, "[data-maistro]")  # los activos primero
    assert "Chuy Ibarra" in chuy and "Albañil" in chuy
    assert "Bosques Arboleda, Real del Valle" in chuy
    assert "Abel Ruiz" in abel and "Dado de baja" in abel
    assert "<script>" not in html  # CSP: nada en línea


def test_recursos_humanos_da_de_alta_un_maistro_en_sus_obras(client, obra, valle, rh):
    client.force_login(rh)

    formulario = client.get(reverse("nomina:maistro_nuevo")).text
    respuesta = client.post(
        reverse("nomina:maistro_nuevo"),
        {"nombre": "Chuy Ibarra", "categoria": "Albañil", "obras": [obra.pk]},
        follow=True,
    )

    assert f'name="obras" value="{obra.pk}"' in formulario
    assert f'name="obras" value="{valle.pk}"' not in formulario  # no es suya: no la ofrece
    assert "Chuy Ibarra dado de alta." in _mensajes(respuesta)
    (chuy,) = maistros.de_la_obra(obra)
    assert (chuy.nombre, chuy.categoria, chuy.creado_por) == ("Chuy Ibarra", "Albañil", rh)


def test_sin_nombre_vuelve_al_formulario(client, rh):
    client.force_login(rh)

    respuesta = client.post(reverse("nomina:maistro_nuevo"), {"nombre": "  ", "categoria": ""})

    assert respuesta.status_code == 200
    assert "errorlist" in respuesta.text


def test_control_de_obra_lo_da_de_baja_y_lo_quita_de_una_obra_sin_tocar_las_otras(
    client, obra, valle
):
    control = crear_usuario("control")
    asignar(control, "control-de-obra", obra)
    otra = crear_obra("Lomas del Sur")
    asignar(control, "control-de-obra", otra)
    chuy = crear_maistro(obra, otra, valle, nombre="Chuy Ibarra")
    client.force_login(control)
    url = reverse("nomina:maistro", args=[chuy.pk])

    formulario = client.get(url).text
    client.post(url, {"nombre": "Chuy Ibarra", "categoria": "", "activo": "on", "obras": [otra.pk]})

    # Ofrece sus obras; de la que no es suya solo dice que ahí también está.
    assert f'name="obras" value="{otra.pk}"' in formulario
    assert f'name="obras" value="{valle.pk}"' not in formulario
    assert "También está en Real del Valle" in formulario
    assert list(maistros.de_la_obra(obra)) == []
    assert list(maistros.de_la_obra(otra)) == [chuy]
    assert list(maistros.de_la_obra(valle)) == [chuy]
    respuesta = client.post(url, {"nombre": "Chuy Ibarra", "obras": [otra.pk]}, follow=True)
    assert "Chuy Ibarra guardado." in _mensajes(respuesta)
    assert list(maistros.de_la_obra(otra)) == []
    chuy.refresh_from_db()
    assert not chuy.activo


def test_solo_edita_un_maistro_que_este_en_alguna_de_sus_obras_o_en_ninguna(
    client, obra, valle, rh
):
    ajeno = crear_maistro(valle, nombre="Chuy Ibarra")
    sin_obra = crear_maistro(nombre="Pedro Soto")
    de_las_dos = crear_maistro(obra, valle, nombre="Juan Pérez")
    client.force_login(rh)

    def url(maistro):
        return reverse("nomina:maistro", args=[maistro.pk])

    lista = client.get(reverse("nomina:maistros")).text
    assert "Chuy Ibarra" in lista and f'href="{url(ajeno)}"' not in lista  # lo ve, sin corregir
    assert f'href="{url(sin_obra)}"' in lista and f'href="{url(de_las_dos)}"' in lista
    assert client.get(url(ajeno)).status_code == 403
    baja = {"nombre": "Chuy Ibarra", "obras": []}
    assert client.post(url(ajeno), baja).status_code == 403
    ajeno.refresh_from_db()
    assert ajeno.activo
    assert client.get(url(sin_obra)).status_code == 200
    assert client.get(url(de_las_dos)).status_code == 200


def _pantallas(chuy) -> list[str]:
    return [
        reverse("nomina:maistros"),
        reverse("nomina:maistro_nuevo"),
        reverse("nomina:maistro", args=[chuy.pk]),
    ]


@pytest.mark.parametrize("clave", ["residente", "direccion", "contabilidad", None])
def test_sin_mantener_los_maistros_no_se_entra(client, obra, clave):
    usuario = crear_usuario("sin-maistros")
    if clave:
        asignar(usuario, clave, obra)
    chuy = crear_maistro(obra)
    client.force_login(usuario)

    for url in _pantallas(chuy):
        assert client.get(url).status_code == 403, url
    assert client.post(reverse("nomina:maistro_nuevo"), {"nombre": "X"}).status_code == 403
