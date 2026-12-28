"""La pantalla de las cuotas de mano de obra (spec #36, #51): por obra y mes (`?mes=`, por
omisión el en curso; nunca uno que no ha empezado), con los tres tipos juntos y guardada en masa.
La captura quien tiene «capturar la nómina» (recursos humanos de serie), que ve los montos sin
«ver costos»; la ve, sin campos, quien tiene «ver la nómina». ADR 0004: sin ninguno de los dos no
se entra.

Hoy es el martes 20 de octubre de 2026 a las 9 h (`conftest._martes`)."""

import datetime
from decimal import Decimal as D

import pytest
from django.urls import reverse

from cuentas.acciones import Accion
from cuentas.permisos import puede
from cuentas.tests.montos import muestra_monto
from nomina import cuotas
from nomina.models import CuotaDeManoDeObra
from obras.tests.utiles import asignar, crear_obra, crear_usuario
from tests.a_la_hora import a_las
from tests.elementos import elemento

pytestmark = pytest.mark.django_db

IMSS = CuotaDeManoDeObra.Tipo.IMSS
INFONAVIT = CuotaDeManoDeObra.Tipo.INFONAVIT
ISN = CuotaDeManoDeObra.Tipo.IMPUESTO_SOBRE_NOMINA
OCTUBRE = datetime.date(2026, 10, 1)
DE_OCTUBRE = {IMSS: D("12345.67"), INFONAVIT: D("4321.09"), ISN: D("1500.00")}
ENVIO_DE_OCTUBRE = {"monto-imss": "12345.67", "monto-infonavit": "4321.09", "monto-isn": "1500.00"}


@pytest.fixture
def arboleda():
    return crear_obra("Bosques Arboleda", fecha_de_corte=datetime.date(2026, 10, 1))


@pytest.fixture
def cumbres():
    return crear_obra("Las Cumbres")


def _de_recursos_humanos(nombre, *obras):
    usuario = crear_usuario(nombre)
    for obra in obras:
        asignar(usuario, "recursos-humanos", obra)
    return usuario


@pytest.fixture
def rh(arboleda, cumbres):
    return _de_recursos_humanos("rh", arboleda, cumbres)


@pytest.fixture
def rh2(arboleda, cumbres):
    return _de_recursos_humanos("rh2", arboleda, cumbres)


@pytest.fixture
def rh3(cumbres):
    return _de_recursos_humanos("rh3", cumbres)


def _con_rol(clave, obra):
    usuario = crear_usuario(clave)
    asignar(usuario, clave, obra)
    return usuario


def _cuotas(obra, mes: str | None = None) -> str:
    url = reverse("nomina:cuotas", args=[obra.pk])
    return f"{url}?mes={mes}" if mes else url


def _mensajes(respuesta) -> list[str]:
    return [str(m) for m in respuesta.context["messages"]]


def _montos(obra, mes=OCTUBRE) -> dict:
    return {r.tipo: r.monto for r in cuotas.del_mes(obra, mes) if r.monto is not None}


# La captura.


def test_por_omision_es_el_mes_en_curso_con_un_campo_por_tipo(client, arboleda, rh):
    client.force_login(rh)

    html = client.get(_cuotas(arboleda)).text

    assert "Octubre de 2026 (en curso)" in elemento(html, "#mes")
    for tipo, nombre in [("imss", "IMSS"), ("infonavit", "Infonavit"), ("isn", "Impuesto")]:
        renglon = elemento(html, f"[data-cuota={tipo}]")
        assert nombre in renglon and f'name="monto-{tipo}"' in renglon
    assert "<script>" not in html  # CSP: nada en línea


def test_rh_ve_octubre_en_sus_campos_sin_ver_costos_y_guarda(client, arboleda, rh):
    cuotas.guardar(rh, arboleda, OCTUBRE, DE_OCTUBRE)
    client.force_login(rh)

    html = client.get(_cuotas(arboleda, "2026-10")).text
    respuesta = client.post(
        _cuotas(arboleda, "2026-10"), {**ENVIO_DE_OCTUBRE, "monto-imss": "13000"}, follow=True
    )

    assert not puede(rh, Accion.VER_COSTOS, arboleda)
    assert 'name="monto-imss" value="12345.67"' in elemento(html, "[data-cuota=imss]")
    assert 'name="monto-infonavit" value="4321.09"' in elemento(html, "[data-cuota=infonavit]")
    assert 'name="monto-isn" value="1500.00"' in elemento(html, "[data-cuota=isn]")
    assert "Capturó rh el 20/10/2026 09:00" in elemento(html, "[data-cuota=imss]")
    assert respuesta.redirect_chain[-1][0] == _cuotas(arboleda, "2026-10")
    assert _mensajes(respuesta) == ["Cuotas de octubre de 2026 guardadas: 1 monto."]
    assert _montos(arboleda) == {**DE_OCTUBRE, IMSS: D("13000")}


def test_rh_guarda_los_tres_y_un_campo_vacio_borra_lo_que_tenia(client, arboleda, rh):
    client.force_login(rh)

    primera = client.post(_cuotas(arboleda), ENVIO_DE_OCTUBRE, follow=True)
    segunda = client.post(
        _cuotas(arboleda), {**ENVIO_DE_OCTUBRE, "monto-infonavit": ""}, follow=True
    )
    tercera = client.post(
        _cuotas(arboleda), {**ENVIO_DE_OCTUBRE, "monto-infonavit": ""}, follow=True
    )

    assert _mensajes(primera) == ["Cuotas de octubre de 2026 guardadas: 3 montos."]
    assert _mensajes(segunda) == ["Cuotas de octubre de 2026 guardadas: 1 borrado."]
    assert _mensajes(tercera) == ["Cuotas de octubre de 2026: sin cambios."]
    assert _montos(arboleda) == {IMSS: D("12345.67"), ISN: D("1500.00")}


def test_rh2_guarda_iguales_el_imss_y_el_impuesto_y_solo_el_infonavit_queda_con_rh2(
    client, arboleda, rh, rh2
):
    cuotas.guardar(rh, arboleda, OCTUBRE, DE_OCTUBRE)
    client.force_login(rh2)

    respuesta = client.post(
        _cuotas(arboleda), {**ENVIO_DE_OCTUBRE, "monto-infonavit": "4400.00"}, follow=True
    )

    assert _mensajes(respuesta) == ["Cuotas de octubre de 2026 guardadas: 1 monto."]
    quien = {r.tipo: r.capturada_por.username for r in cuotas.del_mes(arboleda, OCTUBRE)}
    assert quien == {IMSS: "rh", INFONAVIT: "rh2", ISN: "rh"}


@pytest.mark.parametrize(
    "envio",
    [
        {"monto-imss": "100.00", "monto-infonavit": "-0.01"},
        {"monto-imss": "1.005"},
        {"monto-imss": "mil"},
    ],
    ids=["negativo", "tres-decimales", "no-es-numero"],
)
def test_un_monto_invalido_rechaza_todo(client, arboleda, rh, envio):
    cuotas.guardar(rh, arboleda, OCTUBRE, DE_OCTUBRE)
    client.force_login(rh)

    respuesta = client.post(_cuotas(arboleda), {**ENVIO_DE_OCTUBRE, **envio})

    assert respuesta.status_code == 200
    assert "no se guardó nada" in elemento(respuesta.text, "[data-rechazo]")
    # Lo capturado se queda en su campo, para corregirlo.
    en_su_campo = f'name="monto-imss" value="{envio["monto-imss"]}"'
    assert en_su_campo in elemento(respuesta.text, "[data-cuota=imss]")
    assert _montos(arboleda) == DE_OCTUBRE


# Los meses.


def test_un_mes_pasado_se_elige_y_se_captura_y_no_hay_siguiente_del_en_curso(client, arboleda, rh):
    client.force_login(rh)

    en_curso = client.get(_cuotas(arboleda)).text
    agosto = client.get(_cuotas(arboleda, "2026-08")).text
    client.post(_cuotas(arboleda, "2026-08"), {"monto-imss": "777.77"})

    ir = elemento(en_curso, "[data-meses]")
    assert f'href="{_cuotas(arboleda, "2026-09")}">Mes anterior</a>' in ir
    assert "Mes siguiente" not in ir
    assert "Agosto de 2026" in elemento(agosto, "#mes") and "(en curso)" not in agosto
    assert f'href="{_cuotas(arboleda, "2026-09")}">Mes siguiente</a>' in elemento(
        agosto, "[data-meses]"
    )
    assert _montos(arboleda, datetime.date(2026, 8, 1)) == {IMSS: D("777.77")}


def test_un_mes_pasado_liga_al_mes_en_curso_y_el_en_curso_no(client, arboleda, rh):
    client.force_login(rh)

    de_agosto = elemento(client.get(_cuotas(arboleda, "2026-08")).text, "[data-meses]")
    del_en_curso = elemento(client.get(_cuotas(arboleda)).text, "[data-meses]")

    assert f'href="{_cuotas(arboleda, "2026-10")}">Ir al mes en curso</a>' in de_agosto
    assert "Ir al mes en curso" not in del_en_curso
    assert "Mes anterior" in del_en_curso  # control: sus otras ligas sí salen


def test_el_sabado_31_oct_a_las_23_30_el_mes_en_curso_es_octubre_y_noviembre_no_existe(
    client, arboleda, rh, time_machine
):
    a_las(time_machine, datetime.date(2026, 10, 31), 23, 30)  # 05:30 del 1 nov en UTC
    client.force_login(rh)

    html = client.get(_cuotas(arboleda)).text

    assert "Octubre de 2026 (en curso)" in elemento(html, "#mes")
    assert "Mes siguiente" not in elemento(html, "[data-meses]")
    assert client.get(_cuotas(arboleda, "2026-11")).status_code == 404
    assert client.post(_cuotas(arboleda, "2026-11"), ENVIO_DE_OCTUBRE).status_code == 404
    assert not CuotaDeManoDeObra.objects.exists()
    # Control: a las 00:30 del 1 nov, hora de la app, noviembre ya es el mes en curso.
    a_las(time_machine, datetime.date(2026, 11, 1), 0, 30)
    de_noviembre = client.get(_cuotas(arboleda, "2026-11"))
    assert "Noviembre de 2026 (en curso)" in elemento(de_noviembre.text, "#mes")


@pytest.mark.parametrize(
    "pedido", ["2026-11", "2026-10-01", "no-es-mes"], ids=["noviembre", "con-dia", "basura"]
)
def test_un_mes_que_no_ha_empezado_o_que_no_es_mes_no_existe(client, arboleda, rh, pedido):
    client.force_login(rh)

    assert client.get(_cuotas(arboleda, pedido)).status_code == 404
    assert client.post(_cuotas(arboleda, pedido), ENVIO_DE_OCTUBRE).status_code == 404
    assert not CuotaDeManoDeObra.objects.exists()
    # Control: octubre, el mes en curso, pedido igual, sí existe y se guarda.
    assert client.get(_cuotas(arboleda, "2026-10")).status_code == 200
    assert client.post(_cuotas(arboleda, "2026-10"), ENVIO_DE_OCTUBRE).status_code == 302
    assert _montos(arboleda) == DE_OCTUBRE


# ADR 0004 y ADR 0002.


@pytest.mark.parametrize("clave", ["direccion", "control-de-obra", "contabilidad"])
def test_quien_ve_la_nomina_sin_capturarla_ve_los_montos_sin_campos_y_no_guarda(
    client, arboleda, rh, clave
):
    cuotas.guardar(rh, arboleda, OCTUBRE, DE_OCTUBRE)
    client.force_login(_con_rol(clave, arboleda))

    respuesta = client.get(_cuotas(arboleda))
    envio = client.post(_cuotas(arboleda), {**ENVIO_DE_OCTUBRE, "monto-imss": "1"})

    for tipo, monto in DE_OCTUBRE.items():
        assert muestra_monto(elemento(respuesta.text, f"[data-cuota={tipo}]"), monto)
    assert 'name="monto' not in respuesta.text
    assert envio.status_code == 403
    assert _montos(arboleda) == DE_OCTUBRE
    # Control: recursos humanos sí guarda.
    client.force_login(rh)
    client.post(_cuotas(arboleda), {**ENVIO_DE_OCTUBRE, "monto-imss": "1"})
    assert _montos(arboleda)[IMSS] == D("1")


@pytest.mark.parametrize("clave", ["residente", "almacenista"])
def test_sin_permisos_de_nomina_no_se_entra(client, arboleda, clave):
    client.force_login(_con_rol(clave, arboleda))

    assert client.get(_cuotas(arboleda)).status_code == 403
    assert client.post(_cuotas(arboleda), ENVIO_DE_OCTUBRE).status_code == 403
    assert not CuotaDeManoDeObra.objects.exists()
    # Control: control de obra la abre.
    client.force_login(_con_rol("control-de-obra", arboleda))
    assert client.get(_cuotas(arboleda)).status_code == 200


def test_rh3_no_captura_en_arboleda_y_si_en_cumbres(client, arboleda, cumbres, rh, rh3):
    cuotas.guardar(rh, arboleda, OCTUBRE, DE_OCTUBRE)
    client.force_login(rh3)

    en_arboleda = client.post(_cuotas(arboleda), {**ENVIO_DE_OCTUBRE, "monto-imss": "1"})
    en_cumbres = client.post(_cuotas(cumbres), {"monto-imss": "999.00"})

    assert en_arboleda.status_code == 403
    assert _montos(arboleda) == DE_OCTUBRE
    assert en_cumbres.status_code == 302
    assert _montos(cumbres) == {IMSS: D("999.00")}


def _de_mano_de_obra(client, usuario, obra) -> list[tuple[str, str]]:
    client.force_login(usuario)
    grupos = client.get(reverse("obras:obra", args=[obra.pk])).context["nav_grupos"]
    return [(ir.texto, ir.url) for g in grupos if g.titulo == "Mano de obra" for ir in g.destinos]


def test_el_menu_de_mano_de_obra_ofrece_las_cuotas_a_control_de_obra_y_no_al_residente(
    client, arboleda
):
    liga = ("Cuotas de mano de obra", _cuotas(arboleda))

    assert liga in _de_mano_de_obra(client, _con_rol("control-de-obra", arboleda), arboleda)
    assert liga not in _de_mano_de_obra(client, _con_rol("residente", arboleda), arboleda)
