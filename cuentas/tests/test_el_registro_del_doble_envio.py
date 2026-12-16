"""El registro común de formularios ya enviados (`cuentas.doble_envio`, ADR 0032), probado por su
interface: la pregunta «¿este formulario ya se envió?», apartar el token dentro de la transacción
de la operación y anotar lo que registró.

«El formulario» es una clase de formulario más el documento o la obra de su pantalla, como datos
sueltos: los casos nombran «los pagos del pedido 7», «los pagos del pedido 8», «Recibir del pedido
7», «la salida a una partida de la obra 3» y «la salida a varios conceptos de la obra 3». Las
clases las dan las pantallas; el registro no lleva una lista de ellas.

Lo de dos envíos a la vez, y apartar fuera de una transacción, va en
`test_el_registro_del_doble_envio_a_la_vez.py`: piden pruebas transaccionales."""

import datetime
import uuid
from zoneinfo import ZoneInfo

import pytest
from django.contrib.auth import get_user_model
from django.db import IntegrityError, transaction

from cuentas import doble_envio
from cuentas.doble_envio import Formulario
from cuentas.models import FormularioEnviado
from tests.arquitectura import violaciones_en_modelos

pytestmark = pytest.mark.django_db

CADUCO = "El formulario caducó: vuelve a abrirlo."
MEXICO = ZoneInfo("America/Mexico_City")

LOS_PAGOS_DEL_PEDIDO_7 = Formulario("pagos de un pedido", 7)
LOS_PAGOS_DEL_PEDIDO_8 = Formulario("pagos de un pedido", 8)
RECIBIR_DEL_PEDIDO_7 = Formulario("recibir", 7)
LA_SALIDA_A_UNA_PARTIDA_DE_LA_OBRA_3 = Formulario("salida a una partida", 3)
LA_SALIDA_A_VARIOS_CONCEPTOS_DE_LA_OBRA_3 = Formulario("salida a varios conceptos", 3)
LA_SALIDA_A_UNA_PARTIDA_DE_LA_OBRA_4 = Formulario("salida a una partida", 4)


class _Rechazada(Exception):
    """El rechazo de una operación de prueba: lo que aparta se deshace con ella."""


@pytest.fixture
def almacenista():
    return get_user_model().objects.create_user("almacenista")


def _enviado(token, formulario, quien, registrado: int | None = None) -> None:
    """Lo que hace una operación con el token de su formulario: lo aparta al empezar, dentro de
    su transacción, y antes de cerrar anota lo que registró, si su segundo envío lleva ahí."""
    with transaction.atomic():
        doble_envio.apartar(token, formulario, quien)
        if registrado is not None:
            doble_envio.anotar(token, registrado)


# La pregunta.


def test_un_token_que_nadie_aparto_no_se_ha_enviado(almacenista):
    token = uuid.uuid4()

    assert doble_envio.preguntar(token, LOS_PAGOS_DEL_PEDIDO_7) is None
    # Control: apartado por ese formulario, ya se envió.
    _enviado(token, LOS_PAGOS_DEL_PEDIDO_7, almacenista)
    assert isinstance(doble_envio.preguntar(token, LOS_PAGOS_DEL_PEDIDO_7), doble_envio.YaSeEnvio)


def test_apartado_por_su_formulario_sin_anotar_ya_se_envio(almacenista):
    token = uuid.uuid4()
    _enviado(token, LOS_PAGOS_DEL_PEDIDO_7, almacenista)

    respuesta = doble_envio.preguntar(token, LOS_PAGOS_DEL_PEDIDO_7)

    assert isinstance(respuesta, doble_envio.YaSeEnvio)
    assert respuesta.formulario == LOS_PAGOS_DEL_PEDIDO_7
    assert respuesta.registrado is None


def test_contesta_lo_que_anoto_su_token_y_no_lo_ultimo_del_formulario(almacenista):
    primero, segundo = uuid.uuid4(), uuid.uuid4()
    _enviado(primero, LA_SALIDA_A_UNA_PARTIDA_DE_LA_OBRA_3, almacenista, registrado=41)
    _enviado(segundo, LA_SALIDA_A_UNA_PARTIDA_DE_LA_OBRA_3, almacenista, registrado=42)

    respuesta = doble_envio.preguntar(primero, LA_SALIDA_A_UNA_PARTIDA_DE_LA_OBRA_3)

    assert respuesta.registrado == 41
    # Control: el otro token del mismo formulario contesta lo suyo.
    assert doble_envio.preguntar(segundo, LA_SALIDA_A_UNA_PARTIDA_DE_LA_OBRA_3).registrado == 42


def test_el_token_de_otro_formulario_caduco(almacenista):
    token = uuid.uuid4()
    _enviado(token, LOS_PAGOS_DEL_PEDIDO_7, almacenista)

    de_otro_pedido = doble_envio.preguntar(token, LOS_PAGOS_DEL_PEDIDO_8)
    de_otra_clase = doble_envio.preguntar(token, RECIBIR_DEL_PEDIDO_7)

    assert isinstance(de_otro_pedido, doble_envio.Caduco)
    assert isinstance(de_otra_clase, doble_envio.Caduco)
    assert str(de_otro_pedido) == CADUCO
    # Control: preguntado por el suyo, ya se envió.
    assert isinstance(doble_envio.preguntar(token, LOS_PAGOS_DEL_PEDIDO_7), doble_envio.YaSeEnvio)


def test_una_pantalla_pregunta_por_dos_clases_a_la_vez(almacenista):
    de_varios_conceptos, de_la_obra_4 = uuid.uuid4(), uuid.uuid4()
    _enviado(de_varios_conceptos, LA_SALIDA_A_VARIOS_CONCEPTOS_DE_LA_OBRA_3, almacenista, 51)
    _enviado(de_la_obra_4, LA_SALIDA_A_UNA_PARTIDA_DE_LA_OBRA_4, almacenista, 52)
    las_dos_de_la_obra_3 = (
        LA_SALIDA_A_UNA_PARTIDA_DE_LA_OBRA_3,
        LA_SALIDA_A_VARIOS_CONCEPTOS_DE_LA_OBRA_3,
    )

    ya = doble_envio.preguntar(de_varios_conceptos, *las_dos_de_la_obra_3)
    ajeno = doble_envio.preguntar(de_la_obra_4, *las_dos_de_la_obra_3)

    assert isinstance(ya, doble_envio.YaSeEnvio)
    assert ya.formulario.clase == "salida a varios conceptos"
    assert ya.registrado == 51
    assert isinstance(ajeno, doble_envio.Caduco)


@pytest.mark.parametrize("token", [None, "", "no-es-un-token"], ids=["sin", "vacio", "ilegible"])
def test_sin_token_o_con_uno_ilegible_no_se_ha_enviado(almacenista, token):
    _enviado(uuid.uuid4(), LOS_PAGOS_DEL_PEDIDO_7, almacenista)

    assert doble_envio.preguntar(token, LOS_PAGOS_DEL_PEDIDO_7) is None


# El token se lee como lo lee el campo del formulario (`ConToken`): la pregunta contesta «ya se
# envió» exactamente cuando el campo valida la cadena. Con el token sin apartar, la pregunta
# contestaría None tanto a una ilegible como a una libre: por eso cada caso lo aparta primero.

_T = uuid.UUID("3f2b8c1e-9a47-4d6b-b0c5-7e1d2a9f6c38")
_LEGIBLES = {
    "espacio-a-los-lados": f" {_T} ",
    "dos-espacios-detras": f"{_T}  ",
    "dos-espacios-delante": f"  {_T}",
    "tabulador-y-salto": f"\t{_T}\n",
    "retorno-y-salto": f"\r{_T}\n",
    "sin-guiones": _T.hex,
    "sin-guiones-con-espacios": f"  {_T.hex}  ",
    "mayusculas": str(_T).upper(),
    "mayusculas-con-espacios": f"  {str(_T).upper()}  ",
    "llaves": f"{{{_T}}}",
    "llaves-con-espacios": f"  {{{_T}}}  ",
    "urn": f"urn:uuid:{_T}",
    "urn-con-espacios": f"  urn:uuid:{_T}  ",
}
_ILEGIBLES = {
    "vacio": "",
    "solo-espacios": "   ",
    "no-es-un-token": "no-es-un-token",
    "sin-su-ultimo-caracter": str(_T)[:-1],
    "espacio-en-medio": f"{str(_T)[:8]} {str(_T)[8:]}",
    "seguido-de-x": f"{_T}x",
}


def _el_campo(cadena: str) -> doble_envio.ConToken:
    formulario = doble_envio.ConToken({"token": cadena})
    formulario.is_valid()
    return formulario


@pytest.mark.parametrize("cadena", _LEGIBLES.values(), ids=_LEGIBLES.keys())
def test_lo_que_el_campo_lee_la_pregunta_lo_lee_igual(almacenista, cadena):
    _enviado(_T, LOS_PAGOS_DEL_PEDIDO_7, almacenista)

    respuesta = doble_envio.preguntar(cadena, LOS_PAGOS_DEL_PEDIDO_7)

    assert isinstance(respuesta, doble_envio.YaSeEnvio)
    campo = _el_campo(cadena)
    assert campo.is_valid()
    assert campo.cleaned_data["token"] == _T


@pytest.mark.parametrize("cadena", _ILEGIBLES.values(), ids=_ILEGIBLES.keys())
def test_lo_que_el_campo_no_lee_la_pregunta_tampoco(almacenista, cadena):
    _enviado(_T, LOS_PAGOS_DEL_PEDIDO_7, almacenista)

    assert doble_envio.preguntar(cadena, LOS_PAGOS_DEL_PEDIDO_7) is None
    campo = _el_campo(cadena)
    assert not campo.is_valid()
    assert campo.non_field_errors() == [CADUCO]


def test_el_token_de_otro_formulario_con_espacios_caduco(almacenista):
    _enviado(_T, RECIBIR_DEL_PEDIDO_7, almacenista)

    respuesta = doble_envio.preguntar(f" {_T} ", LOS_PAGOS_DEL_PEDIDO_7)

    assert isinstance(respuesta, doble_envio.Caduco)


def test_un_token_que_nadie_aparto_con_espacios_no_se_ha_enviado(almacenista):
    _enviado(_T, LOS_PAGOS_DEL_PEDIDO_7, almacenista)
    libre = uuid.UUID("a1c4e7f0-2b3d-4e5f-8a9b-0c1d2e3f4a5b")

    assert doble_envio.preguntar(f"  {libre}  ", LOS_PAGOS_DEL_PEDIDO_7) is None
    # Control: el apartado, con los mismos espacios, ya se envió.
    assert isinstance(
        doble_envio.preguntar(f"  {_T}  ", LOS_PAGOS_DEL_PEDIDO_7), doble_envio.YaSeEnvio
    )


def test_el_token_como_lo_manda_el_navegador_se_lee_igual(almacenista):
    token = uuid.uuid4()
    _enviado(token, LOS_PAGOS_DEL_PEDIDO_7, almacenista)

    assert isinstance(
        doble_envio.preguntar(str(token), LOS_PAGOS_DEL_PEDIDO_7), doble_envio.YaSeEnvio
    )


# Un formulario nuevo no cambia el registro.


def test_una_clase_que_el_registro_nunca_vio_aparta_anota_y_pregunta(almacenista):
    la_prueba_de_la_obra_3 = Formulario("la prueba", 3)
    token = uuid.uuid4()

    _enviado(token, la_prueba_de_la_obra_3, almacenista, registrado=7)

    respuesta = doble_envio.preguntar(token, la_prueba_de_la_obra_3)
    assert isinstance(respuesta, doble_envio.YaSeEnvio)
    assert respuesta.registrado == 7
    # Sin lista de clases: el campo no tiene opciones, así que una clase nueva no pide migración.
    assert FormularioEnviado._meta.get_field("clase").choices is None


# Apartar.


def test_sin_token_no_aparta_nada_y_la_operacion_registra(almacenista):
    with transaction.atomic():
        doble_envio.apartar(None, LOS_PAGOS_DEL_PEDIDO_7, almacenista)
        doble_envio.anotar(None, 41)
        registrado = get_user_model().objects.create_user("registrado")

    assert get_user_model().objects.filter(pk=registrado.pk).exists()
    assert not FormularioEnviado.objects.exists()


def test_lo_apartado_se_deshace_con_la_operacion_rechazada(almacenista):
    token = uuid.uuid4()

    with pytest.raises(_Rechazada), transaction.atomic():
        doble_envio.apartar(token, LOS_PAGOS_DEL_PEDIDO_7, almacenista)
        raise _Rechazada

    assert doble_envio.preguntar(token, LOS_PAGOS_DEL_PEDIDO_7) is None
    assert not FormularioEnviado.objects.exists()
    # El mismo token se aparta otra vez sin tropiezo: apartar, anotar y cerrar, ya se envió.
    _enviado(token, LOS_PAGOS_DEL_PEDIDO_7, almacenista, registrado=9)
    assert doble_envio.preguntar(token, LOS_PAGOS_DEL_PEDIDO_7).registrado == 9


def test_apartar_un_token_que_su_formulario_ya_cerro_contesta_lo_que_anoto(almacenista):
    token = uuid.uuid4()
    _enviado(token, LA_SALIDA_A_UNA_PARTIDA_DE_LA_OBRA_3, almacenista, registrado=41)

    with transaction.atomic():
        with pytest.raises(doble_envio.YaSeEnvio) as ya:
            doble_envio.apartar(token, LA_SALIDA_A_UNA_PARTIDA_DE_LA_OBRA_3, almacenista)
        # La transacción sigue utilizable: consulta y escribe.
        assert FormularioEnviado.objects.count() == 1
        get_user_model().objects.create_user("despues")

    assert ya.value.formulario == LA_SALIDA_A_UNA_PARTIDA_DE_LA_OBRA_3
    assert ya.value.registrado == 41
    assert FormularioEnviado.objects.get().registrado == 41


def test_apartar_un_token_de_otro_formulario_caduca(almacenista):
    token = uuid.uuid4()
    _enviado(token, LOS_PAGOS_DEL_PEDIDO_7, almacenista)

    with transaction.atomic():
        with pytest.raises(doble_envio.Caduco) as caduco:
            doble_envio.apartar(token, RECIBIR_DEL_PEDIDO_7, almacenista)
        assert FormularioEnviado.objects.count() == 1
        get_user_model().objects.create_user("despues")

    assert str(caduco.value) == CADUCO
    (enviado,) = FormularioEnviado.objects.all()
    assert (enviado.clase, enviado.de) == ("pagos de un pedido", 7)


def test_un_choque_que_no_es_del_token_llega_tal_cual_y_no_aparta_nada(almacenista):
    # Al formulario le falta su documento: el choque es de ese dato, no del token, y nadie lo
    # tiene apartado. Callarlo dejaría seguir a la operación sin token apartado.
    token = uuid.uuid4()
    sin_documento = Formulario("pagos de un pedido", None)

    with pytest.raises(IntegrityError), transaction.atomic():
        doble_envio.apartar(token, sin_documento, almacenista)

    assert not FormularioEnviado.objects.exists()
    # Control: con su documento, el mismo token se aparta.
    _enviado(token, LOS_PAGOS_DEL_PEDIDO_7, almacenista)
    assert isinstance(doble_envio.preguntar(token, LOS_PAGOS_DEL_PEDIDO_7), doble_envio.YaSeEnvio)


# Anotar.


def test_anotar_un_token_que_nadie_aparto_es_un_error_de_programacion(almacenista):
    apartado, sin_apartar = uuid.uuid4(), uuid.uuid4()

    with transaction.atomic():
        doble_envio.apartar(apartado, LA_SALIDA_A_UNA_PARTIDA_DE_LA_OBRA_3, almacenista)
        with pytest.raises(LookupError, match=f"El token {sin_apartar} no está apartado"):
            doble_envio.anotar(sin_apartar, 41)
        # Control: el que sí se apartó se anota.
        doble_envio.anotar(apartado, 42)

    (enviado,) = FormularioEnviado.objects.all()
    assert (enviado.token, enviado.registrado) == (apartado, 42)


def test_el_token_no_caduca_por_tiempo(almacenista, time_machine):
    token = uuid.uuid4()
    time_machine.move_to(datetime.datetime(2026, 12, 3, 23, 59, tzinfo=MEXICO), tick=False)

    _enviado(token, LOS_PAGOS_DEL_PEDIDO_7, almacenista)

    assert isinstance(doble_envio.preguntar(token, LOS_PAGOS_DEL_PEDIDO_7), doble_envio.YaSeEnvio)


# Quién y cuándo, sin ligar con otras apps.


def test_guarda_quien_lo_mando_y_cuando(almacenista, time_machine):
    a_las_10_15 = datetime.datetime(2026, 12, 9, 10, 15, tzinfo=MEXICO)
    time_machine.move_to(a_las_10_15, tick=False)
    token = uuid.uuid4()

    _enviado(token, RECIBIR_DEL_PEDIDO_7, almacenista, registrado=12)

    enviado = FormularioEnviado.objects.get(token=token)
    assert enviado.enviado_por == almacenista
    assert enviado.enviado_en == a_las_10_15
    assert (enviado.clase, enviado.de, enviado.registrado) == ("recibir", 7, 12)


def test_el_modelo_no_liga_con_otras_apps():
    assert violaciones_en_modelos([FormularioEnviado]) == []
    ligas = {
        campo.related_model._meta.app_label
        for campo in FormularioEnviado._meta.get_fields()
        if campo.is_relation and not campo.auto_created
    }
    assert ligas == {"cuentas"}


# El mensaje del segundo envío.


def test_el_mensaje_empieza_igual_y_es_informativo(rf):
    from django.contrib.messages import INFO
    from django.contrib.messages.storage.fallback import FallbackStorage

    request = rf.post("/")
    request.session = {}
    request._messages = FallbackStorage(request)

    doble_envio.informar(
        request, "no se registró otro pago. Para registrar otro, abre el formulario de nuevo."
    )

    (mensaje,) = list(request._messages)
    assert mensaje.level == INFO
    assert str(mensaje) == (
        "Ese formulario ya se había enviado: no se registró otro pago. Para registrar otro, abre "
        "el formulario de nuevo."
    )
