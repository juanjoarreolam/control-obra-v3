"""Lo que la persona no tocó en una pantalla nunca se reescribe (`cuentas.lo_mostrado`, spec #186):
la regla, campo por campo, y las dos pantallas de `cuentas` que la usan (la ficha de un usuario y la
de un rol). Cada caso de pantalla la abre, guarda como otra persona y envía el formulario tal como
se pintó al abrir."""

from decimal import Decimal as D

import pytest
from django import forms
from django.contrib.auth import get_user_model
from django.http import QueryDict
from django.urls import reverse

from cuentas import roles, usuarios
from cuentas.lo_mostrado import (
    NO_SE_SABE,
    Cambiaron,
    ConLoMostrado,
    Juicio,
    aviso_de_cambios,
    juzgar,
    lo_que_queda,
    los_que_otro_cambio,
)
from cuentas.models import Cambio, Rol
from tests.elementos import elemento, texto
from tests.envio import como_datos, envio_al_abrir, lo_que_manda

DATOS_DEL_USUARIO = "[data-datos-del-usuario]"
DATOS_DEL_ROL = "#formulario-del-rol"

ABRIO = {"nombre": "Renta", "monto": D("10000.00")}


# La regla.


def test_queda_lo_que_cambio_la_persona_y_en_lo_demas_lo_de_ahora():
    enviado = {"nombre": "Renta, etapa 2", "monto": D("10000")}
    ahora = {"nombre": "Renta", "monto": D("100000.00")}

    assert lo_que_queda(ABRIO, enviado, ahora) == {
        "nombre": "Renta, etapa 2",
        "monto": D("100000.00"),
    }


def test_si_los_dos_cambiaron_lo_mismo_a_cosas_distintas_no_queda_nada():
    enviado = {"nombre": "Renta, etapa 2", "monto": D("20000")}
    ahora = {"nombre": "Renta", "monto": D("100000.00")}

    with pytest.raises(Cambiaron) as cambiaron:
        lo_que_queda(ABRIO, enviado, ahora)

    assert cambiaron.value.chocan == ["monto"]
    assert cambiaron.value.ahora == ahora
    # Control: los dos escribieron lo mismo, y no es un conflicto.
    assert lo_que_queda(ABRIO, enviado, {**ahora, "monto": D("20000.00")}) == enviado


def test_lo_que_se_abrio_vacio_tambien_se_compara():
    abrio = {"rfc": ""}

    with pytest.raises(Cambiaron):
        lo_que_queda(abrio, {"rfc": "AAA010101AAA"}, {"rfc": "BBB010101BBB"})

    # Control: si ella lo dejó vacío, queda el que puso el otro.
    assert lo_que_queda(abrio, {"rfc": ""}, {"rfc": "BBB010101BBB"}) == {"rfc": "BBB010101BBB"}


def test_de_una_lista_cuentan_las_casillas_que_ella_movio():
    queda = lo_que_queda(
        {"permisos": ["a", "b", "c"]},  # abrió
        {"permisos": ["b", "c", "d"]},  # quitó la a y marcó la d
        {"permisos": ["a", "c", "e"]},  # el otro había quitado la b y marcado la e
    )

    assert queda == {"permisos": ["c", "d", "e"]}


def test_los_que_van_juntos_chocan_aunque_cada_quien_haya_tocado_uno_distinto():
    abrio = {"cargo": "Director", "nombre": "Pérez"}
    ahora = {"cargo": "Director", "nombre": "López"}
    enviado = {"cargo": "Director general", "nombre": "Pérez"}

    with pytest.raises(Cambiaron) as cambiaron:
        lo_que_queda(abrio, enviado, ahora, juntos=True)
    assert cambiaron.value.chocan == ["nombre"]

    # Controles: sin `juntos` cada campo va por su lado, y sin tocar nada no hay qué guardar.
    assert lo_que_queda(abrio, enviado, ahora) == {"cargo": "Director general", "nombre": "López"}
    assert lo_que_queda(abrio, abrio, ahora, juntos=True) == ahora


def test_un_salto_de_linea_escrito_de_otro_modo_no_es_un_cambio():
    """El navegador manda «\\r\\n» aunque la base guarde «\\n»."""
    ahora = {"domicilio": "Av. Juárez 5\nCentro"}
    abrio = {"domicilio": "Av. Juárez 5\r\nCentro"}

    assert lo_que_queda(abrio, abrio, ahora) == ahora
    assert lo_que_queda(abrio, {"domicilio": "Reforma 1"}, ahora) == {"domicilio": "Reforma 1"}


def test_sin_lo_que_mostraba_se_guarda_como_llega():
    assert lo_que_queda(None, {"nombre": "Otro"}, {"nombre": "Renta"}) == {"nombre": "Otro"}


# El renglón entero (el conteo, el programa, el saldo inicial, la nómina).

CUARENTA_BULTOS = (D("40"), 7)


@pytest.mark.parametrize(
    ("mostrado", "enviado", "ahora", "juicio"),
    [
        (CUARENTA_BULTOS, (D("40.00"), 7), (D("45"), 7), Juicio.SIN_TOCAR),
        (None, None, CUARENTA_BULTOS, Juicio.SIN_TOCAR),
        (CUARENTA_BULTOS, CUARENTA_BULTOS, CUARENTA_BULTOS, Juicio.SIN_TOCAR),
        (None, (D("40.00"), 7), CUARENTA_BULTOS, Juicio.YA_LO_DICE),
        (CUARENTA_BULTOS, None, None, Juicio.YA_LO_DICE),
        (None, (D("38"), 7), CUARENTA_BULTOS, Juicio.OTRO_LO_CAMBIO),
        # La misma cifra en otra unidad es otro valor: el renglón va entero.
        (None, (D("40"), 8), CUARENTA_BULTOS, Juicio.OTRO_LO_CAMBIO),
        (CUARENTA_BULTOS, (D("38"), 7), None, Juicio.OTRO_LO_CAMBIO),
        (CUARENTA_BULTOS, (D("38"), 7), CUARENTA_BULTOS, Juicio.SE_GUARDA),
        (CUARENTA_BULTOS, None, CUARENTA_BULTOS, Juicio.SE_GUARDA),
    ],
)
def test_un_renglon_se_juzga_contra_lo_mostrado_y_lo_de_ahora(mostrado, enviado, ahora, juicio):
    assert juzgar(mostrado, enviado, ahora) == juicio


def test_sin_saber_lo_mostrado_el_renglon_se_guarda_salvo_que_ya_lo_diga():
    assert juzgar(NO_SE_SABE, (D("38"), 7), CUARENTA_BULTOS) == Juicio.SE_GUARDA
    assert juzgar(NO_SE_SABE, None, CUARENTA_BULTOS) == Juicio.SE_GUARDA
    assert juzgar(NO_SE_SABE, CUARENTA_BULTOS, CUARENTA_BULTOS) == Juicio.YA_LO_DICE


def test_lo_que_pidio_un_atajo_no_cuenta_como_sin_tocar():
    """«Copiar del lote anterior» pone lo mismo que se mostraba, y otro lo había cambiado."""
    assert juzgar(0, 0, 75, por_un_atajo=True) == Juicio.OTRO_LO_CAMBIO
    assert juzgar(0, 0, 0, por_un_atajo=True) == Juicio.YA_LO_DICE
    assert juzgar(0, 75, 75, por_un_atajo=True) == Juicio.YA_LO_DICE
    assert juzgar(0, 50, 0, por_un_atajo=True) == Juicio.SE_GUARDA
    assert juzgar(0, 0, 75) == Juicio.SIN_TOCAR  # Control: sin atajo, no lo tocó.


def test_de_una_captura_los_que_otro_cambio_van_en_su_orden():
    juicios = {
        7: Juicio.OTRO_LO_CAMBIO,
        1: Juicio.SIN_TOCAR,
        3: Juicio.OTRO_LO_CAMBIO,
        4: Juicio.YA_LO_DICE,
        5: Juicio.SE_GUARDA,
    }

    assert los_que_otro_cambio(juicios) == [7, 3]
    assert los_que_otro_cambio({1: Juicio.SE_GUARDA}) == []


@pytest.mark.parametrize(
    ("cuantos", "que", "aviso"),
    [
        (
            1,
            "renglón",
            "1 renglón cambió mientras capturabas: no se guardó. Vuelve a revisarlo.",
        ),
        (
            2,
            "renglón",
            "2 renglones cambiaron mientras capturabas: no se guardaron. Vuelve a revisarlos.",
        ),
        (1, "partida", "1 partida cambió mientras capturabas: no se guardó. Vuelve a revisarla."),
        (
            3,
            "partida",
            "3 partidas cambiaron mientras capturabas: no se guardaron. Vuelve a revisarlas.",
        ),
    ],
)
def test_el_aviso_dice_cuantos_cambiaron(cuantos, que, aviso):
    assert aviso_de_cambios(cuantos, que) == aviso


# El formulario.


class _DePrueba(ConLoMostrado, forms.Form):
    nombre = forms.CharField()
    monto = forms.DecimalField(required=False)


def _enviado(**campos) -> QueryDict:
    datos = QueryDict(mutable=True)
    datos.update(
        {nombre.replace("initial_", "initial-"): valor for nombre, valor in campos.items()}
    )
    return datos


@pytest.mark.parametrize("cifra", ["NaN", "sNaN", "Infinity", "mil"])
def test_una_cifra_que_no_se_lee_no_cuenta_como_mostrada(cifra):
    form = _DePrueba(
        _enviado(nombre="Renta", monto="5", initial_nombre="Renta", initial_monto=cifra),
        initial={"nombre": "Renta", "monto": D("5")},
    )

    assert form.is_valid()
    assert form.lo_mostrado() == {"nombre": "Renta"}


def test_un_alta_no_manda_lo_que_mostraba():
    assert "initial-" not in str(_DePrueba())
    assert "initial-nombre" in str(_DePrueba(initial={"nombre": "Renta"}))  # Control.


# La ficha de un usuario.


@pytest.fixture
def ana():
    return get_user_model().objects.create_user("ana", password="x", es_administrador=True)


@pytest.fixture
def beto():
    return get_user_model().objects.create_user("beto", password="x", es_administrador=True)


@pytest.fixture
def luis():
    return get_user_model().objects.create_user(
        "luis", password="x", es_administrador=True, telefono="55 1111 1111"
    )


@pytest.mark.django_db
def test_corregir_el_telefono_no_regresa_la_baja_ni_la_administracion(client, ana, beto, luis):
    client.force_login(ana)
    url = reverse("cuentas:usuario", args=[luis.pk])
    envio = envio_al_abrir(client, url, DATOS_DEL_USUARIO)
    usuarios.cambiar(beto, luis, is_active=False, es_administrador=False)

    respuesta = client.post(url, {**envio, "telefono": "55 2222 2222"})

    assert respuesta.status_code == 302
    luis.refresh_from_db()
    assert (luis.is_active, luis.es_administrador) == (False, False)
    assert luis.telefono == "55 2222 2222"
    ultimo = Cambio.objects.first()
    assert ultimo.quien == ana
    assert ultimo.descripcion == "Cambió a luis: Teléfono: 55 1111 1111 → 55 2222 2222."


@pytest.mark.django_db
def test_desde_una_pantalla_abierta_antes_si_se_reactiva_a_quien_se_marca(client, ana, luis):
    """El control de la de arriba: marcar «Activo» sí lo cambia."""
    usuarios.cambiar(ana, luis, is_active=False)
    client.force_login(ana)
    url = reverse("cuentas:usuario", args=[luis.pk])
    envio = envio_al_abrir(client, url, DATOS_DEL_USUARIO)
    assert "is_active" not in envio

    assert client.post(url, {**envio, "is_active": "on"}).status_code == 302

    luis.refresh_from_db()
    assert luis.is_active


@pytest.mark.django_db
def test_si_otro_cambio_el_mismo_dato_no_se_guarda_nada_y_dice_lo_de_ahora(client, ana, beto, luis):
    client.force_login(ana)
    url = reverse("cuentas:usuario", args=[luis.pk])
    envio = envio_al_abrir(client, url, DATOS_DEL_USUARIO)
    usuarios.cambiar(beto, luis, telefono="55 3333 3333", is_active=False)

    respuesta = client.post(url, {**envio, "telefono": "55 2222 2222", "last_name": "Mora"})

    assert respuesta.status_code == 200
    luis.refresh_from_db()
    assert (luis.telefono, luis.last_name) == ("55 3333 3333", "")
    formulario = elemento(respuesta.text, DATOS_DEL_USUARIO)
    assert (
        texto(elemento(formulario, "#id_telefono_error"))
        == "Cambió mientras capturabas: ahora dice «55 3333 3333». Vuelve a revisarlo."
    )
    # Conserva lo escrito, y lo que no tocó dice lo de ahora.
    de_nuevo = como_datos(lo_que_manda(respuesta.text, DATOS_DEL_USUARIO))
    assert (de_nuevo["telefono"], de_nuevo["last_name"]) == (["55 2222 2222"], ["Mora"])
    assert "is_active" not in de_nuevo

    # Si lo reenvía, gana lo suyo.
    assert client.post(url, de_nuevo).status_code == 302
    luis.refresh_from_db()
    assert (luis.telefono, luis.last_name, luis.is_active) == ("55 2222 2222", "Mora", False)


@pytest.mark.django_db
def test_al_volver_por_otro_error_lo_que_no_se_toco_sigue_sin_tocar(client, ana, beto, luis):
    client.force_login(ana)
    url = reverse("cuentas:usuario", args=[luis.pk])
    envio = envio_al_abrir(client, url, DATOS_DEL_USUARIO)
    con_error = client.post(url, {**envio, "email": "no es un correo"})
    assert con_error.status_code == 200
    usuarios.cambiar(beto, luis, is_active=False)

    corregido = como_datos(lo_que_manda(con_error.text, DATOS_DEL_USUARIO))
    assert client.post(url, {**corregido, "email": "luis@obra.mx"}).status_code == 302

    luis.refresh_from_db()
    assert (luis.email, luis.is_active) == ("luis@obra.mx", False)


# La ficha de un rol.


@pytest.mark.django_db
def test_cambiarle_el_nombre_a_un_rol_no_regresa_sus_permisos(client, ana, beto):
    rol = roles.crear_rol(beto, nombre="Bodega", permisos=["costos.ver", "almacen.ver"])
    client.force_login(ana)
    url = reverse("cuentas:rol", args=[rol.pk])
    envio = envio_al_abrir(client, url, DATOS_DEL_ROL)
    roles.cambiar_rol(beto, rol, nombre="Bodega", permisos=["almacen.ver", "bolsa.ver"])

    respuesta = client.post(
        url,
        {**envio, "nombre": "Bodega central", "permisos": [*envio["permisos"], "pedidos.ver"]},
    )

    assert respuesta.status_code == 302
    rol.refresh_from_db()
    assert rol.nombre == "Bodega central"
    # Sin «Ver costos», que quitó Beto, y con lo que marcó cada quien.
    assert rol.permisos == ["almacen.ver", "bolsa.ver", "pedidos.ver"]
    assert Cambio.objects.first().detalle["agrego"] == ["pedidos.ver"]


@pytest.mark.django_db
def test_un_rol_que_se_abrio_sin_permisos_tampoco_pierde_los_que_otro_le_puso(client, ana, beto):
    rol = roles.crear_rol(beto, nombre="Bodega", permisos=[])
    client.force_login(ana)
    url = reverse("cuentas:rol", args=[rol.pk])
    envio = envio_al_abrir(client, url, DATOS_DEL_ROL)
    roles.cambiar_rol(beto, rol, nombre="Bodega", permisos=["almacen.ver"])

    assert client.post(url, {**envio, "nombre": "Bodega central"}).status_code == 302

    assert Rol.objects.get(pk=rol.pk).permisos == ["almacen.ver"]


@pytest.mark.django_db
def test_si_otro_le_cambio_el_nombre_al_rol_no_se_guardan_tampoco_los_permisos(client, ana, beto):
    rol = roles.crear_rol(beto, nombre="Bodega", permisos=["almacen.ver", "costos.ver"])
    client.force_login(ana)
    url = reverse("cuentas:rol", args=[rol.pk])
    envio = envio_al_abrir(client, url, DATOS_DEL_ROL)
    roles.cambiar_rol(beto, rol, nombre="Bodega norte", permisos=["almacen.ver"])

    respuesta = client.post(
        url, {**envio, "nombre": "Bodega sur", "permisos": [*envio["permisos"], "bolsa.ver"]}
    )

    assert respuesta.status_code == 200
    assert "ahora dice «Bodega norte»" in elemento(respuesta.text, "#id_nombre_error")
    rol.refresh_from_db()
    assert (rol.nombre, rol.permisos) == ("Bodega norte", ["almacen.ver"])
    # La pantalla vuelve con las casillas de ahora y la que ella marcó.
    de_nuevo = como_datos(lo_que_manda(respuesta.text, DATOS_DEL_ROL))
    assert sorted(de_nuevo["permisos"]) == ["almacen.ver", "bolsa.ver"]
    assert client.post(url, de_nuevo).status_code == 302
    rol.refresh_from_db()
    assert (rol.nombre, rol.permisos) == ("Bodega sur", ["almacen.ver", "bolsa.ver"])
