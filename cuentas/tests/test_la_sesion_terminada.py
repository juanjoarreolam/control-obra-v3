"""La sesión terminada (`cuentas.middleware.SesionObligatoria` y «Entrar»): la entrada dice que lo
que se enviaba no se guardó, y al entrar se regresa a la página donde se estaba, nunca a la ruta de
un botón ni a otro sitio."""

from urllib.parse import parse_qs, urlsplit

import pytest
from django.contrib.auth import get_user_model
from django.urls import reverse

from tests.elementos import elemento, texto

pytestmark = pytest.mark.django_db

CONTRASENA = "andamio-de-obra-27"
TERMINO = "Tu sesión terminó. Entra otra vez; si estabas enviando algo, no se guardó."
ENTRA = "Entra con tu usuario y tu contraseña."

# La página de una requisición y el botón que la envía, que solo contesta a POST.
PAGINA = "/compras/requisiciones/4/"
BOTON = "/compras/requisiciones/4/enviar/"


def _siguiente(direccion: str) -> str:
    """A dónde lleva entrar, de la dirección de la entrada."""
    partes = urlsplit(direccion)
    assert partes.path == reverse("cuentas:entrar")
    (siguiente,) = parse_qs(partes.query)["next"]
    return siguiente


def _lo_que_dice(client, siguiente: str | None) -> str:
    datos = {} if siguiente is None else {"next": siguiente}
    return texto(elemento(client.get(reverse("cuentas:entrar"), datos).text, "[data-como-entrar]"))


def test_un_envio_sin_sesion_regresa_a_la_pagina_donde_se_estaba(client):
    get_user_model().objects.create_user(username="residente", password=CONTRASENA)

    respuesta = client.post(BOTON, headers={"Referer": f"http://testserver{PAGINA}?p=2"})

    assert respuesta.status_code == 302
    assert _siguiente(respuesta.url) == f"{PAGINA}?p=2"
    datos = {"username": "residente", "password": CONTRASENA, "next": _siguiente(respuesta.url)}
    assert client.post(respuesta.url, datos).url == f"{PAGINA}?p=2"


@pytest.mark.parametrize(
    "referer",
    [
        None,
        "",
        f"https://otro.sitio{PAGINA}",
        f"http://testserver.otro.sitio{PAGINA}",
        "http://testserver//otro.sitio/",
        "javascript:alert(1)",
    ],
)
def test_un_envio_que_no_dice_de_que_pagina_de_la_app_salio_regresa_al_inicio(client, referer):
    respuesta = client.post(BOTON, headers={} if referer is None else {"Referer": referer})

    assert respuesta.status_code == 302
    assert _siguiente(respuesta.url) == reverse("inicio")


def test_abrir_una_pagina_sin_sesion_regresa_a_ella_y_no_a_la_anterior(client):
    respuesta = client.get(
        PAGINA, {"p": "2"}, headers={"Referer": f"http://testserver{reverse('inicio')}"}
    )

    assert _siguiente(respuesta.url) == f"{PAGINA}?p=2"


def test_lo_que_pide_htmx_sin_sesion_lleva_a_entrar_a_toda_la_pagina(client):
    """Con una redirección, htmx metería la entrada en el pedazo que iba a cambiar."""
    marcadas = "/compras/pedidos/7/facturas/marcadas/"
    de_htmx = {"HX-Request": "true"}

    respuesta = client.get(
        marcadas, headers={**de_htmx, "HX-Current-URL": f"http://testserver{PAGINA}?p=2"}
    )
    ajena = client.get(
        marcadas, headers={**de_htmx, "HX-Current-URL": f"https://otro.sitio{PAGINA}"}
    )

    assert (respuesta.status_code, respuesta.content) == (200, b"")
    assert _siguiente(respuesta["HX-Redirect"]) == f"{PAGINA}?p=2"
    assert _siguiente(ajena["HX-Redirect"]) == reverse("inicio")


def test_la_entrada_dice_que_la_sesion_termino_a_quien_venia_de_una_pantalla(client):
    assert _lo_que_dice(client, PAGINA) == TERMINO


@pytest.mark.parametrize("siguiente", [None, "/", "https://otro.sitio/"])
def test_a_quien_apenas_abre_la_app_no_le_dice_que_su_sesion_termino(client, siguiente):
    assert _lo_que_dice(client, siguiente) == ENTRA
