"""La ficha del proveedor dice si está validado y el administrador lo valida desde ahí (ADR 0033,
spec #110, ticket #116). La ficha la abre quien edita pedidos en alguna obra y el administrador,
como hoy; el estado de la validación lo ve todo el que la abre; «Validar» es solo del
administrador (la facultad de subir facturas), y a cualquier otro la acción le contesta 403.
"""

from datetime import UTC, datetime

import pytest
from django.urls import reverse

from compras import proveedores
from compras.models import EstadoDePedido
from compras.tests.validacion import CENTRO, EL_15, escenario, pedido, validado
from cuentas.models import Cambio
from obras.tests.utiles import crear_administrador, nombrar
from tests.elementos import elemento, mensajes, texto

pytestmark = pytest.mark.django_db

VALIDAR = "Validar"


@pytest.fixture
def g():
    return escenario()


def _ficha(client, usuario, proveedor):
    client.force_login(usuario)
    return client.get(reverse("compras:proveedor", args=[proveedor.pk]))


def _validacion(client, usuario, proveedor) -> str:
    """Lo que dice la ficha de `proveedor` de su validación, a `usuario`."""
    return texto(elemento(_ficha(client, usuario, proveedor).text, "[data-validacion]"))


def _con_validar(client, usuario, proveedor) -> bool:
    """¿La ficha de `proveedor` le muestra a `usuario` el botón «Validar»?"""
    html = _ficha(client, usuario, proveedor).text
    return "data-validar" in html and VALIDAR in texto(elemento(html, "[data-validar]"))


def _validar(client, usuario, proveedor, **datos):
    client.force_login(usuario)
    return client.post(reverse("compras:validar_proveedor", args=[proveedor.pk]), datos)


def _renglones_de_validacion(proveedor) -> list[tuple]:
    return list(
        Cambio.objects.filter(descripcion__startswith=f"Validó al proveedor «{proveedor}»")
        .order_by("pk")
        .values_list("quien__username", "descripcion")
    )


# La ficha dice a todo el que la abre si está validado, por quién y cuándo.


def test_compras_ve_en_la_ficha_quien_valido_al_proveedor_y_cuando(client, g):
    validado(g.cementos, g.ana, EL_15)

    assert _validacion(client, g.luis, g.cementos) == "Validado por Ana Ruiz el 15/12/2026"


def test_la_fecha_de_la_validacion_va_en_la_hora_de_la_app_cerca_de_medianoche(client, g):
    validado(g.cementos, g.ana, datetime(2026, 12, 16, 5, 30, tzinfo=UTC))

    assert _validacion(client, g.luis, g.cementos) == "Validado por Ana Ruiz el 15/12/2026"


def test_el_validado_por_la_migracion_dice_que_fue_al_desplegar_el_adr_0033(client, g):
    validado(g.cementos, None, EL_15)

    dice = _validacion(client, g.luis, g.cementos)

    assert dice == "Validado al desplegar el ADR 0033"
    assert "Validado por" not in dice


def test_el_proveedor_sin_validar_dice_que_sus_comprobantes_no_llegan(client, g):
    assert _validacion(client, g.luis, g.aceros) == (
        "Sin validar: sus comprobantes no llegan a la app."
    )


def test_el_proveedor_sin_rfc_dice_que_sin_rfc_no_se_puede_validar(client, g):
    html = _ficha(client, g.luis, g.papeleria).text

    assert texto(elemento(html, "[data-validacion]")) == "Sin validar: sin RFC no se puede validar."
    assert texto(elemento(html, "[data-rfc]")) == "Sin RFC: no factura."


def test_quien_valido_sin_nombre_completo_sale_con_su_usuario(client, g):
    validado(g.cementos, crear_administrador("arios"), EL_15)

    assert _validacion(client, g.luis, g.cementos) == "Validado por arios el 15/12/2026"


def test_la_ficha_sigue_contestando_403_a_quien_solo_ve_pedidos(client, g):
    validado(g.cementos, g.ana, EL_15)

    assert _ficha(client, g.marta, g.cementos).status_code == 403
    # Control: compras sí la abre y ve la validación.
    respuesta = _ficha(client, g.luis, g.cementos)
    assert respuesta.status_code == 200
    assert "Validado por Ana Ruiz" in texto(elemento(respuesta.text, "[data-validacion]"))


# Solo el administrador ve «Validar» y valida.


def test_solo_el_administrador_ve_validar_y_a_compras_la_accion_le_contesta_403(client, g):
    assert _con_validar(client, g.ana, g.aceros)
    assert not _con_validar(client, g.luis, g.aceros)

    assert _validar(client, g.luis, g.aceros).status_code == 403

    g.aceros.refresh_from_db()
    assert not g.aceros.validado
    assert _renglones_de_validacion(g.aceros) == []


def test_autorizar_pedidos_no_da_la_facultad_de_validar(client, g):
    assert _ficha(client, g.elena, g.aceros).status_code == 403
    assert _validar(client, g.elena, g.aceros).status_code == 403

    g.aceros.refresh_from_db()
    assert not g.aceros.validado


def test_al_ya_validado_no_se_le_ofrece_validar(client, g):
    validado(g.cementos, g.ana, EL_15)

    assert not _con_validar(client, g.ana, g.cementos)
    # Control: al de RFC sin validar, sí.
    assert _con_validar(client, g.ana, g.aceros)


def test_al_que_no_tiene_rfc_no_se_le_ofrece_validar_y_la_ficha_dice_por_que(client, g):
    html = _ficha(client, g.ana, g.papeleria).text

    assert "data-validar" not in html
    assert "sin RFC no se puede validar" in texto(elemento(html, "[data-validacion]"))
    # Control: Aceros del Norte, con RFC, sí lo muestra.
    assert _con_validar(client, g.ana, g.aceros)


def test_abrir_la_direccion_de_validar_sin_enviar_no_valida(client, g):
    client.force_login(g.ana)

    respuesta = client.get(reverse("compras:validar_proveedor", args=[g.aceros.pk]))

    assert respuesta.status_code == 405
    g.aceros.refresh_from_db()
    assert not g.aceros.validado


# Validar lo deja validado para todas las empresas, con quién y cuándo, en el historial.


def test_el_administrador_valida_desde_la_ficha(client, g, time_machine):
    time_machine.move_to(EL_15, tick=False)

    respuesta = _validar(client, g.ana, g.aceros)

    ficha = reverse("compras:proveedor", args=[g.aceros.pk])
    assert respuesta.status_code == 302
    assert respuesta.url == ficha
    html = client.get(ficha).text
    assert texto(elemento(html, "[data-validacion]")) == "Validado por Ana Ruiz el 15/12/2026"
    assert mensajes(html) == [
        "Validaste a «Aceros del Norte»: desde la próxima corrida del script llegan sus "
        "comprobantes de las empresas que le emitieron pedidos."
    ]
    assert _renglones_de_validacion(g.aceros) == [
        ("ana", "Validó al proveedor «Aceros del Norte» (RFC ANO200610CD2).")
    ]
    assert "data-validar" not in html


def test_validar_dos_veces_deja_la_primera_validacion(client, g, time_machine):
    bruno = nombrar(crear_administrador("bruno"), "Bruno", "Díaz")
    time_machine.move_to(EL_15, tick=False)
    client.get(_validar(client, g.ana, g.aceros).url)  # Ana lee su mensaje
    time_machine.move_to(datetime(2026, 12, 16, 10, 0, tzinfo=CENTRO), tick=False)

    respuesta = _validar(client, bruno, g.aceros)

    assert respuesta.status_code == 302
    html = client.get(respuesta.url).text
    assert texto(elemento(html, "[data-validacion]")) == "Validado por Ana Ruiz el 15/12/2026"
    assert mensajes(html) == ["«Aceros del Norte» ya estaba validado."]
    assert _renglones_de_validacion(g.aceros) == [
        ("ana", "Validó al proveedor «Aceros del Norte» (RFC ANO200610CD2).")
    ]


def test_dos_envios_seguidos_de_validar_no_dan_error_y_dejan_una_sola_validacion(
    client, g, time_machine
):
    time_machine.move_to(EL_15, tick=False)

    primero = _validar(client, g.ana, g.aceros)
    segundo = _validar(client, g.ana, g.aceros)

    assert (primero.status_code, segundo.status_code) == (302, 302)
    html = client.get(segundo.url).text
    assert texto(elemento(html, "[data-validacion]")) == "Validado por Ana Ruiz el 15/12/2026"
    assert len(_renglones_de_validacion(g.aceros)) == 1


def test_al_que_no_tiene_rfc_no_se_le_valida_y_se_dice_el_motivo(client, g):
    respuesta = _validar(client, g.ana, g.papeleria)

    html = client.get(respuesta.url).text
    assert mensajes(html) == [
        "Para validar al proveedor «Papelería Centro» primero captura su RFC: sin RFC no hay con "
        "qué reconocer sus comprobantes."
    ]
    g.papeleria.refresh_from_db()
    assert not g.papeleria.validado
    assert _renglones_de_validacion(g.papeleria) == []
    # Control: Aceros del Norte, con RFC, sí se valida.
    _validar(client, g.ana, g.aceros)
    g.aceros.refresh_from_db()
    assert g.aceros.validado


def test_con_un_destino_que_no_es_una_ruta_de_la_app_vuelve_a_la_ficha(client, g):
    ficha = reverse("compras:proveedor", args=[g.aceros.pk])

    respuesta = _validar(client, g.ana, g.aceros, siguiente="x")

    assert (respuesta.status_code, respuesta.url) == (302, ficha)
    g.aceros.refresh_from_db()
    assert g.aceros.validado
    # Control: a una ruta de la app sí vuelve.
    bandeja = reverse("compras:facturas")
    assert _validar(client, g.ana, g.aceros, siguiente=bandeja).url == bandeja


def test_validar_a_un_proveedor_que_no_existe_da_404(client, g):
    client.force_login(g.ana)

    respuesta = client.post(reverse("compras:validar_proveedor", args=[g.aceros.pk + 1000]))

    assert respuesta.status_code == 404


# Compras sigue dando de alta proveedores y capturando su RFC sin que eso los valide.


def test_compras_da_de_alta_un_proveedor_con_rfc_y_queda_sin_validar(client, g):
    client.force_login(g.luis)
    client.post(reverse("compras:proveedores"), {"nombre": "Pinturas Sur", "rfc": "PSU180505JK5"})

    pinturas = proveedores.buscar("Pinturas Sur")
    assert pinturas.rfc == "PSU180505JK5"
    assert not pinturas.validado
    assert _validacion(client, g.luis, pinturas) == (
        "Sin validar: sus comprobantes no llegan a la app."
    )


def test_el_administrador_da_de_alta_un_proveedor_con_rfc_y_tambien_queda_sin_validar(client, g):
    client.force_login(g.ana)
    client.post(reverse("compras:proveedores"), {"nombre": "Pinturas Sur", "rfc": "PSU180505JK5"})

    pinturas = proveedores.buscar("Pinturas Sur")
    assert pinturas.rfc == "PSU180505JK5"
    assert not pinturas.validado


def test_cambiar_el_correo_de_un_validado_lo_deja_validado_como_estaba(client, g):
    maderas = validado(
        proveedores.dar_de_alta(g.luis, "Maderas Roble", rfc="MRO160404LM6"), g.ana, EL_15
    )
    pedido(g, maderas, g.alfa, EstadoDePedido.EMITIDO, emitido=True)
    client.force_login(g.luis)

    respuesta = client.post(
        reverse("compras:proveedor", args=[maderas.pk]),
        {"nombre": "Maderas Roble", "correo": "ventas@roble.mx", "rfc": "MRO160404LM6"},
    )

    assert respuesta.status_code == 302
    maderas.refresh_from_db()
    assert maderas.correo == "ventas@roble.mx"
    assert (maderas.validado_en, maderas.validado_por) == (EL_15, g.ana)
    assert _validacion(client, g.luis, maderas) == "Validado por Ana Ruiz el 15/12/2026"


def test_capturar_el_rfc_de_un_proveedor_sin_rfc_no_lo_valida(client, g):
    client.force_login(g.luis)

    client.post(
        reverse("compras:proveedor", args=[g.papeleria.pk]),
        {"nombre": "Papelería Centro", "rfc": "PCE170707QR8"},
    )

    g.papeleria.refresh_from_db()
    assert g.papeleria.rfc == "PCE170707QR8"
    assert not g.papeleria.validado
    assert _validacion(client, g.luis, g.papeleria) == (
        "Sin validar: sus comprobantes no llegan a la app."
    )
