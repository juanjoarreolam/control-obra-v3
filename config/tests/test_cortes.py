"""Lo que corta una petición (`config.cortes`): con hilos gunicorn ya no la corta, así que pasado un
minuto la app no guarda nada más, y quien la pidió se entera en vez de ver un error en inglés."""

import pytest
from django.contrib.auth.models import Group
from django.db import connections

from archivos import turno
from config import cortes
from tests.elementos import elemento

# Con transacciones de verdad: lo que se vigila es que no se confirmen.
pytestmark = [
    pytest.mark.django_db(transaction=True, serialized_rollback=True),
    pytest.mark.urls("config.tests.urls_de_cortes"),
]

NAVEGADOR = {"accept": "text/html,application/xhtml+xml"}
TARDE = "?tarda=1.5"


@pytest.fixture
def plazo_de_un_segundo(monkeypatch):
    monkeypatch.setattr(cortes, "PLAZO", 1)


def _guardados() -> list[str]:
    return list(Group.objects.order_by("pk").values_list("name", flat=True))


def test_el_plazo_es_el_minuto_que_antes_daba_gunicorn():
    assert cortes.PLAZO == 60


def test_pasado_el_plazo_no_se_confirma_la_transaccion(client, plazo_de_un_segundo, caplog):
    a_tiempo = client.get("/guarda-y-confirma/", headers=NAVEGADOR)
    assert a_tiempo.status_code == 200
    assert _guardados() == ["en la transacción"]
    Group.objects.all().delete()

    tarde = client.get("/guarda-y-confirma/" + TARDE, headers=NAVEGADOR)

    assert tarde.status_code == 503
    assert elemento(tarde.text, "#aviso").count(cortes.CORTADA) == 1
    assert _guardados() == []
    assert "Petición cortada: /guarda-y-confirma/" in caplog.messages


def test_pasado_el_plazo_no_se_escribe_mas_y_lo_ya_confirmado_se_queda(client, plazo_de_un_segundo):
    tarde = client.get("/guarda-dos-veces/" + TARDE)  # sin pedir HTML, como el script

    assert tarde.status_code == 503
    assert tarde.json() == {"error": cortes.CORTADA}
    assert _guardados() == ["antes"]


def test_pasado_el_plazo_todavia_se_lee(client, plazo_de_un_segundo):
    """Leer no guarda nada: lo que se guardó a tiempo todavía puede contestar con su resultado."""
    Group.objects.create(name="uno")

    respuesta = client.get("/lee-tarde/" + TARDE)

    assert (respuesta.status_code, respuesta.content) == (200, b"1")


@pytest.mark.parametrize(
    ("antes", "quedan"),
    [("confirma", ["confirmado"]), ("deshace", []), ("suelta", ["suelto"])],
)
def test_pasado_el_plazo_una_transaccion_que_solo_lee_tambien_termina(
    client, plazo_de_un_segundo, antes, quedan
):
    """Como el reenvío que espera el candado del pedido, ve que ya se envió y regresa sin escribir.
    Lo escrito antes, a tiempo, no cuenta para la transacción que sigue."""
    respuesta = client.get(f"/lee-tarde-con-candado/{TARDE}&antes={antes}")

    assert (respuesta.status_code, respuesta.content) == (200, str(len(quedan)).encode())
    assert _guardados() == quedan


def test_lo_que_sigue_a_un_commit_a_tiempo_corre_aunque_ya_haya_pasado_el_plazo(
    client, plazo_de_un_segundo
):
    """Como los `on_commit` de publicar, que ponen las estadísticas y avisan: cortarlos los
    perdería sin que nadie se enterara."""
    respuesta = client.get("/avisa-despues-de-confirmar/" + TARDE)

    assert respuesta.status_code == 200
    assert _guardados() == ["lo publicado", "el aviso"]


def test_guardar_la_sesion_no_cuenta_en_el_plazo(client, plazo_de_un_segundo):
    respuesta = client.get("/solo-la-sesion/" + TARDE)

    assert respuesta.status_code == 200
    assert client.session["visto"] is True


def test_lo_que_postgres_corta_por_tardado_se_avisa_igual(client):
    respuesta = client.get("/lo-corta-postgres/", headers=NAVEGADOR)

    assert respuesta.status_code == 503
    assert cortes.CORTADA in elemento(respuesta.text, "#aviso")


def test_el_plazo_de_una_peticion_no_se_le_queda_a_la_conexion(client, plazo_de_un_segundo):
    client.get("/guarda-dos-veces/" + TARDE)

    Group.objects.create(name="fuera de una petición")

    # El commit, el rollback y los ganchos de Django, sin vigilante.
    envueltos = {"_commit", "_rollback", "run_and_clear_commit_hooks"}
    assert not envueltos & set(vars(connections["default"]))
    assert not connections["default"].execute_wrappers


def test_si_hay_otro_trabajo_pesado_se_pide_intentar_de_nuevo(client, monkeypatch):
    monkeypatch.setattr(turno, "ESPERA", 0.05)

    with turno.de_uno_en_uno():
        ocupado = client.get("/pesada/", headers=NAVEGADOR)

    assert ocupado.status_code == 503
    assert turno.Ocupado.MENSAJE in elemento(ocupado.text, "#aviso")
    assert client.get("/pesada/").content == b"hecho"
