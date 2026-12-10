"""La compra previa capturada en pantalla se captura una sola vez (spec #61, ticket #71; ADR 0032),
por la pantalla: el formulario es la compra previa nueva de esa obra y lleva el token del registro
común; corregir una compra previa no lo lleva. La carga por plantilla sigue como hoy.

Datos: Arboleda tiene fecha de corte del 1 de octubre de 2026 y 195.60612 bultos de «Cemento gris»
por requisitar. La compra previa del caso es de 3 bultos a $215.00, del 1 de agosto de 2026.
Cumbres tiene su propia captura."""

import datetime
import uuid
from decimal import Decimal as D

import pytest
from django.core.files.uploadedfile import SimpleUploadedFile
from django.urls import reverse

from compras import previas, saldo
from compras.tests.libros import llenar
from compras.tests.utiles import arboleda
from cuentas.models import FormularioEnviado
from obras.tests.utiles import con_rol, crear_administrador, crear_usuario
from tests.elementos import elemento, mensajes_con_su_nivel, texto
from tests.envio import PROTEGIDO, como_datos, envio_al_abrir, lo_que_manda

pytestmark = pytest.mark.django_db

CAPTURADA = ("Compra previa de Cemento gris capturada.", "success")
CORREGIDA = ("Compra previa de Cemento gris corregida.", "success")
YA_SE_HABIA_ENVIADO = (
    "Ese formulario ya se había enviado: no se capturó otra compra previa. Para capturar otra, "
    "abre el formulario de nuevo.",
    "info",
)
CADUCO = "El formulario caducó: vuelve a abrirlo."
FUERA_DEL_CORTE = "La fecha 2026-10-05 no es anterior a la fecha de corte de la obra (2026-10-01)."
SIN_CANTIDAD = "Este campo es obligatorio."
# La compra previa del caso: 3 bultos (en la de Opus) a $215.00, del 1 de agosto de 2026.
DEL_CASO = {
    "cantidad": "3",
    "unidad": "",
    "precio": "215",
    "fecha": "2026-08-01",
    "partida": "",
}


@pytest.fixture
def g():
    return arboleda()


@pytest.fixture
def cemento(g):
    return g.insumo("MAT-CEM")


def _nueva(obra) -> str:
    return f"{reverse('compras:nueva_compra_previa', args=[obra.pk])}?clave=MAT-CEM"


def _lista(obra) -> str:
    return reverse("compras:previas", args=[obra.pk])


def _abierta(client, obra, **cambios) -> dict:
    """Lo que manda la captura nueva de cemento de `obra`, abierta por `client`, con la compra
    del caso y `cambios` escritos encima: su token, el de esa apertura."""
    envio = envio_al_abrir(client, _nueva(obra))
    return {**envio, **{campo: [valor] for campo, valor in {**DEL_CASO, **cambios}.items()}}


def _enviada(client, obra, envio):
    """Manda `envio` a la captura nueva de `obra` y sigue a donde lleve."""
    return client.post(_nueva(obra), envio, follow=True)


def _por_requisitar(g, cemento) -> D:
    return saldo.de_la_obra(g.obra)[cemento.pk].por_requisitar


def _capturadas(g) -> list[D]:
    return sorted(c.cantidad for c in previas.de(g.obra))


def _en_la_lista(respuesta, obra) -> list[tuple[str, str]]:
    """Los mensajes de la lista de compras previas de `obra`, a la que llevó `respuesta`."""
    assert respuesta.redirect_chain[-1][0] == _lista(obra)
    return mensajes_con_su_nivel(respuesta.content.decode())


def _errores_del_formulario(respuesta) -> str:
    assert respuesta.status_code == 200
    return elemento(respuesta.content.decode(), "[data-errores-de-la-compra]")


# La compra previa nueva enviada dos veces se captura una sola vez.


def test_la_cantidad_del_caso_deja_195_60612_por_requisitar(g, cemento):
    assert _por_requisitar(g, cemento) == D("195.60612")


def test_dos_envios_del_mismo_formulario_capturan_una_sola(client, g, cemento):
    client.force_login(g.compras)
    envio = _abierta(client, g.obra)

    primera = _enviada(client, g.obra, envio)
    segunda = _enviada(client, g.obra, envio)

    assert _capturadas(g) == [D("3")]
    assert _por_requisitar(g, cemento) == D("192.60612")
    assert _en_la_lista(primera, g.obra) == [CAPTURADA]
    assert _en_la_lista(segunda, g.obra) == [YA_SE_HABIA_ENVIADO]


def test_atras_con_otra_cantidad_no_cambia_nada(client, g, cemento):
    client.force_login(g.compras)
    envio = _abierta(client, g.obra)
    _enviada(client, g.obra, envio)

    segunda = _enviada(client, g.obra, {**envio, "cantidad": ["5"]})

    assert _capturadas(g) == [D("3")]
    assert _en_la_lista(segunda, g.obra) == [YA_SE_HABIA_ENVIADO]


@pytest.mark.parametrize(
    ("cambio", "rechazo"),
    [({"fecha": ["2026-10-05"]}, FUERA_DEL_CORTE), ({"cantidad": [""]}, SIN_CANTIDAD)],
    ids=["fuera-del-corte", "sin-cantidad"],
)
def test_un_rechazo_no_le_gana_al_mensaje(client, g, cemento, cambio, rechazo):
    client.force_login(g.compras)
    envio = _abierta(client, g.obra)
    _enviada(client, g.obra, envio)

    segunda = _enviada(client, g.obra, {**envio, **cambio})

    assert _en_la_lista(segunda, g.obra) == [YA_SE_HABIA_ENVIADO]
    assert rechazo not in segunda.content.decode()
    assert _capturadas(g) == [D("3")]
    # Control: un formulario nuevo con el mismo cambio sí ve el rechazo, sin capturar.
    otra = client.post(_nueva(g.obra), {**_abierta(client, g.obra), **cambio})
    assert rechazo in texto(elemento(otra.content.decode(), "[data-captura]"))
    assert _capturadas(g) == [D("3")]


def test_abierto_de_nuevo_con_los_mismos_datos_captura_otra(client, g, cemento):
    client.force_login(g.compras)
    _enviada(client, g.obra, _abierta(client, g.obra))

    otra = _enviada(client, g.obra, _abierta(client, g.obra))

    assert _capturadas(g) == [D("3"), D("3")]
    assert _por_requisitar(g, cemento) == D("189.60612")
    assert _en_la_lista(otra, g.obra) == [CAPTURADA]


def test_dos_pestanas_abiertas_a_la_vez_capturan_las_dos(client, g, cemento):
    client.force_login(g.compras)
    de_3, de_2 = _abierta(client, g.obra), _abierta(client, g.obra, cantidad="2")

    _enviada(client, g.obra, de_3)
    _enviada(client, g.obra, de_2)

    assert _capturadas(g) == [D("2"), D("3")]
    assert _por_requisitar(g, cemento) == D("190.60612")


# El permiso va antes que la pregunta por el token.


@pytest.mark.parametrize(
    "permisos",
    [("pedidos.ver",), ("pedidos.ver", "pedidos.editar")],
    ids=["solo-ver-pedidos", "editar-pedidos-sin-ver-costos"],
)
def test_el_permiso_va_antes_que_el_token(client, g, cemento, permisos):
    client.force_login(g.compras)
    envio = _abierta(client, g.obra)
    _enviada(client, g.obra, envio)
    sin_permiso = con_rol(crear_administrador(), crear_usuario("sin-permiso"), g.obra, *permisos)

    client.force_login(sin_permiso)
    respuesta = client.post(_nueva(g.obra), envio)

    assert respuesta.status_code == 403
    # La lista sí la abre, con la compra de 3 (control), y sin el mensaje de ya enviado.
    lista = client.get(_lista(g.obra)).content.decode()
    assert "Cemento gris" in elemento(lista, "[data-cargadas]")
    assert "Ese formulario ya se había enviado" not in lista
    # Control: compras, con ese token, va a la lista con el mensaje.
    client.force_login(g.compras)
    assert _en_la_lista(_enviada(client, g.obra, envio), g.obra) == [YA_SE_HABIA_ENVIADO]
    assert _capturadas(g) == [D("3")]


# Una captura rechazada se corrige y se manda otra vez desde la misma pantalla.


def test_la_captura_rechazada_se_corrige_y_se_manda_otra_vez(client, g, cemento):
    client.force_login(g.compras)
    envio = _abierta(client, g.obra, fecha="2026-10-05")

    rechazada = client.post(_nueva(g.obra), envio)

    assert FUERA_DEL_CORTE in _errores_del_formulario(rechazada)
    assert _capturadas(g) == []
    # La pantalla vuelve a pintarse con el mismo token y lo capturado.
    otra_vez = como_datos(lo_que_manda(rechazada.content.decode(), PROTEGIDO))
    assert otra_vez["token"] == envio["token"]
    assert (otra_vez["cantidad"], otra_vez["precio"]) == (["3"], ["215"])

    corregida = _enviada(client, g.obra, {**otra_vez, "fecha": ["2026-08-01"]})

    assert _en_la_lista(corregida, g.obra) == [CAPTURADA]
    assert _capturadas(g) == [D("3")]


# Corregir una compra previa no lleva token ni marca, y se repite las veces que haga falta.


def _de_3(g):
    datos = {
        "clave": "MAT-CEM",
        "cantidad": D("3"),
        "unidad": "bulto",
        "precio": D("215"),
        "fecha": datetime.date(2026, 8, 1),
    }
    return previas.guardar(g.compras, g.obra, datos)


def _corregir(client, compra, cantidad: str):
    url = reverse("compras:compra_previa", args=[compra.pk])
    envio = como_datos(lo_que_manda(client.get(url).content.decode(), "[data-captura]"))
    return client.post(url, {**envio, "cantidad": [cantidad]}, follow=True)


def test_corregir_dos_veces_corrige_las_dos_sin_el_mensaje(client, g, cemento):
    compra = _de_3(g)
    client.force_login(g.compras)

    a_4 = _corregir(client, compra, "4")
    a_5 = _corregir(client, compra, "5")

    assert _en_la_lista(a_4, g.obra) == [CORREGIDA]
    assert _en_la_lista(a_5, g.obra) == [CORREGIDA]
    assert _capturadas(g) == [D("5")]
    assert _por_requisitar(g, cemento) == D("190.60612")


def test_la_misma_correccion_dos_veces_queda_en_4_sin_otra(client, g, cemento):
    compra = _de_3(g)
    client.force_login(g.compras)
    url = reverse("compras:compra_previa", args=[compra.pk])
    envio = como_datos(lo_que_manda(client.get(url).content.decode(), "[data-captura]"))
    envio["cantidad"] = ["4"]

    primera = client.post(url, envio, follow=True)
    segunda = client.post(url, envio, follow=True)

    assert _en_la_lista(primera, g.obra) == [CORREGIDA]
    assert _en_la_lista(segunda, g.obra) == [CORREGIDA]
    assert _capturadas(g) == [D("4")]


def test_la_pantalla_de_corregir_no_trae_la_marca_ni_el_campo(client, g):
    compra = _de_3(g)
    client.force_login(g.compras)

    corregir = client.get(reverse("compras:compra_previa", args=[compra.pk])).content.decode()
    nueva = client.get(_nueva(g.obra)).content.decode()

    assert "data-enviar-una-vez" not in corregir
    assert "data-token-del-registro" not in corregir
    assert 'name="token"' not in corregir
    assert "enviar-una-vez" not in corregir  # ni el script del botón
    # Control: la de la captura nueva sí trae los dos, en el mismo formulario.
    captura = elemento(nueva, "[data-captura]")
    assert "data-enviar-una-vez" in captura
    assert "data-token-del-registro" in captura


# Sin token, con uno ilegible o con el de otro formulario, «caducó» y no se captura nada.


@pytest.mark.parametrize("token", [None, "no-es-un-token"], ids=["sin-token", "ilegible"])
def test_sin_token_o_ilegible_caduco_y_no_se_captura_nada(client, g, cemento, token):
    client.force_login(g.compras)
    envio = _abierta(client, g.obra)
    if token is None:
        del envio["token"]
    else:
        envio["token"] = [token]

    respuesta = client.post(_nueva(g.obra), envio)

    assert CADUCO in _errores_del_formulario(respuesta)
    assert _capturadas(g) == []
    assert _por_requisitar(g, cemento) == D("195.60612")
    # Control: abierta de nuevo, se captura.
    assert _en_la_lista(_enviada(client, g.obra, _abierta(client, g.obra)), g.obra) == [CAPTURADA]
    assert _capturadas(g) == [D("3")]


@pytest.mark.parametrize("cambio", [{}, {"cantidad": [""]}], ids=["del-caso", "sin-cantidad"])
def test_el_token_de_cumbres_en_arboleda_caduco(client, g, cemento, cambio):
    cumbres = arboleda(obra="Cumbres", sufijo="-c")
    client.force_login(cumbres.compras)
    de_cumbres = _abierta(client, cumbres.obra)
    _enviada(client, cumbres.obra, de_cumbres)
    con_rol(crear_administrador(), g.compras, cumbres.obra, "pedidos.editar", "costos.ver")
    client.force_login(g.compras)

    # También cuando además falta la cantidad: «caducó» va antes que cualquier otro rechazo.
    respuesta = client.post(_nueva(g.obra), {**de_cumbres, **cambio})

    assert CADUCO in _errores_del_formulario(respuesta)
    assert _capturadas(g) == []
    # Control: ese token en Cumbres lleva a su lista con el mensaje.
    en_cumbres = _enviada(client, cumbres.obra, de_cumbres)
    assert _en_la_lista(en_cumbres, cumbres.obra) == [YA_SE_HABIA_ENVIADO]
    assert previas.de(cumbres.obra).count() == 1


# La carga por plantilla sigue como hoy.


def test_la_carga_no_trae_la_marca_ni_el_campo_del_token(client, g):
    client.force_login(g.compras)

    lista = client.get(_lista(g.obra)).content.decode()

    assert 'name="archivo"' in lista  # control: la carga sí se pinta
    assert "data-enviar-una-vez" not in lista
    assert "data-token-del-registro" not in lista
    assert 'name="token"' not in lista


def test_un_segundo_envio_de_la_carga_da_403_sin_el_mensaje(client, g):
    client.force_login(g.compras)
    fila = {
        "clave": "MAT-CEM",
        "cantidad": 3,
        "unidad": "bulto",
        "precio": 215,
        "fecha": datetime.date(2026, 8, 1),
    }
    archivo = llenar(previas.plantilla(g.obra), fila)

    def subir():
        return client.post(_lista(g.obra), {"archivo": _subido(archivo)})

    assert subir().status_code == 302
    segunda = subir()

    assert segunda.status_code == 403
    assert mensajes_con_su_nivel(client.get(_lista(g.obra)).content.decode()) == [
        ("Se cargaron 1 compras previas.", "success")
    ]
    assert _capturadas(g) == [D("3")]


def _subido(contenido: bytes):
    xlsx = "application/vnd.openxmlformats-officedocument.spreadsheetml.sheet"
    return SimpleUploadedFile("compras-previas.xlsx", contenido, content_type=xlsx)


# La operación se sigue llamando sin token.


def test_guardar_dos_iguales_sin_token_guarda_dos_y_el_registro_queda_vacio(g):
    _de_3(g)
    _de_3(g)

    assert _capturadas(g) == [D("3"), D("3")]
    assert not FormularioEnviado.objects.exists()


def test_corregir_con_token_es_un_error_de_programacion(g):
    compra = _de_3(g)
    datos = {"clave": "MAT-CEM", "cantidad": D("4"), "unidad": "bulto", "precio": D("215")}
    datos["fecha"] = datetime.date(2026, 8, 1)

    with pytest.raises(ValueError):
        previas.guardar(g.compras, g.obra, datos, compra, token=uuid.uuid4())

    compra.refresh_from_db()
    assert compra.cantidad == D("3")
    # Control: sin token, se corrige.
    previas.guardar(g.compras, g.obra, datos, compra)
    compra.refresh_from_db()
    assert compra.cantidad == D("4")
