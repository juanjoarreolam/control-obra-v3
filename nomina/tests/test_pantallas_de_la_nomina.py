"""Pantallas de la nómina semanal y la nómina previa (#234, ADR 0015): por obra; la semanal con
la semana elegida (por omisión la en curso, nunca una futura) y un renglón por maistro, guardada
en masa. Recursos humanos ve los montos que captura sin «ver costos». ADR 0004: sin «ver la
nómina» ni «capturar la nómina» no se entra; quien la ve sin capturarla, sin formulario."""

import datetime
from decimal import Decimal as D

import pytest
from django.urls import reverse

from avance import saldo_inicial
from cuentas.acciones import Accion
from cuentas.permisos import puede
from cuentas.tests.montos import muestra_monto
from nomina import previa, semanal
from obras import maistros
from obras.tests.utiles import asignar, crear_maistro, crear_obra, crear_usuario
from programa import semanas
from tests.elementos import elemento

pytestmark = pytest.mark.django_db

SEMANA_PASADA = datetime.date(2026, 10, 12)  # hoy es el martes 20/10: la en curso es la del 19


@pytest.fixture
def obra():
    return crear_obra()


@pytest.fixture
def rh(obra):
    usuario = crear_usuario("recursos-humanos")
    asignar(usuario, "recursos-humanos", obra)
    return usuario


@pytest.fixture
def chuy(obra):
    return crear_maistro(obra, nombre="Chuy Ibarra", categoria="Albañilería")


@pytest.fixture
def pedro(obra):
    return crear_maistro(obra, nombre="Pedro Soto", categoria="Yesería")


def _semanal(obra, semana=None) -> str:
    url = reverse("nomina:semanal", args=[obra.pk])
    return f"{url}?semana={semana.isoformat()}" if semana else url


def _previa(obra) -> str:
    return reverse("nomina:previa", args=[obra.pk])


def _mensajes(respuesta) -> list[str]:
    return [str(m) for m in respuesta.context["messages"]]


def _montos(obra, semana):
    return {
        r.maistro.nombre: r.monto
        for r in semanal.de_la_semana(obra, semanas.de(obra, semana))
        if r.monto is not None
    }


# La nómina semanal.


def test_por_omision_es_la_semana_en_curso_con_un_renglon_por_maistro_activo(
    client, obra, rh, chuy, pedro
):
    crear_maistro(crear_obra("Real del Valle"), nombre="Rafa Luna")
    client.force_login(rh)

    html = client.get(_semanal(obra)).text

    assert "19/10/2026" in html and "(en curso)" in html
    assert "Chuy Ibarra" in html and "Albañilería" in html and "Pedro Soto" in html
    assert "Rafa Luna" not in html
    assert f'name="monto-{chuy.pk}"' in html and f'name="monto-{pedro.pk}"' in html
    assert "<script>" not in html  # CSP: nada en línea


def test_recursos_humanos_guarda_la_semana_en_masa_y_un_monto_vacio_lo_borra(
    client, obra, rh, chuy, pedro
):
    client.force_login(rh)

    respuesta = client.post(
        _semanal(obra), {f"monto-{chuy.pk}": "4500", f"monto-{pedro.pk}": "3800.50"}, follow=True
    )

    assert respuesta.redirect_chain[-1][0] == _semanal(obra, datetime.date(2026, 10, 19))
    assert _mensajes(respuesta) == ["Nómina de la semana del 19/10/2026 guardada: 2 montos."]
    assert _montos(obra, datetime.date(2026, 10, 19)) == {
        "Chuy Ibarra": D("4500"),
        "Pedro Soto": D("3800.50"),
    }

    respuesta = client.post(
        _semanal(obra), {f"monto-{chuy.pk}": "4500", f"monto-{pedro.pk}": ""}, follow=True
    )

    assert _mensajes(respuesta) == ["Nómina de la semana del 19/10/2026 guardada: 1 borrado."]
    assert _montos(obra, datetime.date(2026, 10, 19)) == {"Chuy Ibarra": D("4500")}


def test_recursos_humanos_ve_los_montos_que_captura_sin_ver_costos(client, obra, rh, chuy):
    semanal.guardar(rh, obra, semanas.en_curso(obra), {chuy: D("987654.32")})
    client.force_login(rh)

    respuesta = client.get(_semanal(obra))

    assert not puede(rh, Accion.VER_COSTOS, obra)
    assert muestra_monto(respuesta, D("987654.32"))
    de_chuy = elemento(respuesta.text, f"[data-maistro={chuy.pk}]")
    assert "Capturó recursos-humanos el 20/10/2026" in de_chuy  # quién lo capturó y cuándo


def test_una_semana_pasada_se_elige_y_se_captura_y_no_hay_siguiente_de_la_en_curso(
    client, obra, rh, chuy
):
    client.force_login(rh)

    en_curso = client.get(_semanal(obra)).text
    pasada = client.get(_semanal(obra, SEMANA_PASADA)).text
    client.post(_semanal(obra, SEMANA_PASADA), {f"monto-{chuy.pk}": "4100"})

    ir = elemento(en_curso, "[data-semanas]")
    assert f'href="{_semanal(obra, SEMANA_PASADA)}">Semana anterior</a>' in ir
    assert f'href="{_semanal(obra, datetime.date(2026, 10, 26))}"' not in en_curso
    assert "Semana siguiente" not in en_curso
    assert "12/10/2026" in pasada and "(en curso)" not in pasada
    # «Ir a la semana en curso» lleva a la misma: se busca el botón con su texto.
    siguiente = f'href="{_semanal(obra, datetime.date(2026, 10, 19))}">Semana siguiente</a>'
    assert siguiente in elemento(pasada, "[data-semanas]")
    assert _montos(obra, SEMANA_PASADA) == {"Chuy Ibarra": D("4100")}


@pytest.mark.parametrize(
    "pedida", ["2026-10-26", "2026-10-13", "no-es-fecha"], ids=["futura", "no-es-inicio", "basura"]
)
def test_una_semana_futura_o_que_no_es_de_la_obra_no_existe(client, obra, rh, chuy, pedida):
    client.force_login(rh)
    url = f"{reverse('nomina:semanal', args=[obra.pk])}?semana={pedida}"

    assert client.get(url).status_code == 404
    assert client.post(url, {f"monto-{chuy.pk}": "4500"}).status_code == 404


def test_quien_ya_salio_de_la_obra_aparece_solo_en_las_semanas_con_monto(client, obra, rh, chuy):
    semanal.guardar(rh, obra, semanas.de(obra, SEMANA_PASADA), {chuy: D("4500")})
    maistros.cambiar(rh, chuy, nombre=chuy.nombre, activo=False, obras=[obra], entre=[obra])
    client.force_login(rh)

    pasada = client.get(_semanal(obra, SEMANA_PASADA)).text
    en_curso = client.get(_semanal(obra)).text

    assert "Chuy Ibarra" in pasada and "Ya no está en la obra" in pasada
    assert "Chuy Ibarra" not in en_curso


@pytest.mark.parametrize("invalido", ["cuatro mil", "-5"])
def test_un_monto_que_no_es_numero_o_negativo_no_guarda_nada(
    client, obra, rh, chuy, pedro, invalido
):
    client.force_login(rh)

    # El de Chuy es válido: tampoco se guarda.
    respuesta = client.post(
        _semanal(obra), {f"monto-{chuy.pk}": "4500", f"monto-{pedro.pk}": invalido}
    )

    assert respuesta.status_code == 200
    html = respuesta.text
    # Lo capturado se queda, cada monto en su renglón, para corregirlo.
    en_el_de_pedro = f'name="monto-{pedro.pk}" value="{invalido}"'
    assert en_el_de_pedro in elemento(html, f"[data-maistro={pedro.pk}]")
    en_el_de_chuy = f'name="monto-{chuy.pk}" value="4500"'
    assert en_el_de_chuy in elemento(html, f"[data-maistro={chuy.pk}]")
    assert "no se guardó nada" in elemento(html, "[data-rechazo]")
    assert _montos(obra, datetime.date(2026, 10, 19)) == {}


def test_sin_maistros_en_la_obra_dice_donde_se_dan_de_alta(client, obra, rh):
    direccion = crear_usuario("direccion")  # ve la nómina, pero no mantiene los maistros
    asignar(direccion, "direccion", obra)
    alta = f'href="{reverse("nomina:maistros")}">Da de alta uno o ponlo en la obra</a>'
    client.force_login(rh)

    vacio = elemento(client.get(_semanal(obra)).text, "[data-sin-maistros]")

    assert "no tiene maistros mayores" in vacio
    assert alta in vacio
    client.force_login(direccion)
    vacio = elemento(client.get(_semanal(obra)).text, "[data-sin-maistros]")
    assert "Pídele a recursos humanos o a control de obra" in vacio
    assert reverse("nomina:maistros") not in vacio


# La nómina previa.


def test_la_nomina_previa_propone_la_fecha_del_saldo_inicial_y_se_edita(client, obra, rh):
    saldo_inicial.abrir(crear_usuario("control"), obra)
    client.force_login(rh)

    formulario = client.get(_previa(obra)).text
    respuesta = client.post(_previa(obra), {"fecha": "2026-10-01", "monto": "187500"}, follow=True)
    client.post(_previa(obra), {"fecha": "2026-09-30", "monto": "987654.32"})
    corregida = client.get(_previa(obra))

    assert 'value="2026-10-01"' in formulario
    assert _mensajes(respuesta) == ["Nómina previa guardada."]
    assert previa.de(obra).fecha == datetime.date(2026, 9, 30)
    assert 'value="2026-09-30"' in corregida.text
    assert muestra_monto(corregida, D("987654.32"))
    assert "<script>" not in corregida.text


def test_la_nomina_previa_rechaza_una_fecha_futura(client, obra, rh):
    client.force_login(rh)

    respuesta = client.post(_previa(obra), {"fecha": "2026-11-02", "monto": "187500"})

    assert respuesta.status_code == 200
    assert "aún no llega" in respuesta.text
    assert previa.de(obra) is None


# ADR 0004 y ADR 0002.


@pytest.mark.parametrize("clave", ["almacenista", "residente", "compras", None])
def test_quien_no_ve_ni_captura_la_nomina_no_entra(client, obra, chuy, clave):
    usuario = crear_usuario(clave or "sin-rol")
    if clave:
        asignar(usuario, clave, obra)
    client.force_login(usuario)

    for url in [_semanal(obra), _previa(obra)]:
        assert client.get(url).status_code == 403, url
        assert client.post(url, {f"monto-{chuy.pk}": "4500"}).status_code == 403, url


@pytest.mark.parametrize("clave", ["direccion", "control-de-obra", "contabilidad"])
def test_quien_ve_la_nomina_sin_capturarla_ve_los_montos_sin_formulario(
    client, obra, rh, chuy, clave
):
    semanal.guardar(rh, obra, semanas.en_curso(obra), {chuy: D("987654.32")})
    previa.guardar(rh, obra, datetime.date(2026, 10, 1), D("123456.78"))
    usuario = crear_usuario(clave)
    asignar(usuario, clave, obra)
    client.force_login(usuario)

    semana = client.get(_semanal(obra))
    anterior = client.get(_previa(obra))

    assert muestra_monto(semana, D("987654.32"))
    assert muestra_monto(anterior, D("123456.78"))
    assert 'name="monto' not in semana.text + anterior.text
    assert 'name="fecha"' not in anterior.text
    assert client.post(_semanal(obra), {f"monto-{chuy.pk}": "1"}).status_code == 403
    assert client.post(_previa(obra), {"fecha": "2026-10-01", "monto": "1"}).status_code == 403
    assert _montos(obra, datetime.date(2026, 10, 19)) == {"Chuy Ibarra": D("987654.32")}
