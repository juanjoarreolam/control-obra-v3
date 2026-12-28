"""El navegador conocido (ADR 0004): un navegador donde ese usuario ya entró lleva su propia
cuenta de intentos en «Entrar», 5 por usuario y navegador, sin mirar la IP ni los fallos de los
navegadores desconocidos, y los suyos no suman a ninguno de los dos. Un navegador desconocido
cuenta como siempre. «Cambiar contraseña» no distingue navegadores."""

from datetime import UTC, datetime, timedelta

import pytest
from django.contrib.auth import get_user_model
from django.core import signing
from django.db import connection
from django.test import Client, RequestFactory
from django.urls import reverse

from cuentas import acceso
from cuentas.models import IntentoFallido
from tests.elementos import elemento

pytestmark = pytest.mark.django_db

CONTRASENA = "andamio-de-obra-27"
MALA = "equivocada-1"
INCORRECTA = "Usuario o contraseña incorrectos."
OFICINA = "10.0.0.9"
COOKIE = acceso.COOKIE_DEL_NAVEGADOR

Usuario = get_user_model()


@pytest.fixture
def reloj(time_machine):
    time_machine.move_to(datetime(2026, 10, 15, 12, 0, tzinfo=UTC), tick=False)
    return time_machine


@pytest.fixture
def marta():
    return Usuario.objects.create_user("marta", password=CONTRASENA)


@pytest.fixture
def luis():
    return Usuario.objects.create_user("luis", password=CONTRASENA)


def entrar(cliente, usuario: str, contrasena: str, ip: str = OFICINA):
    datos = {"username": usuario, "password": contrasena}
    return cliente.post(reverse("cuentas:entrar"), datos, REMOTE_ADDR=ip)


def navegador_de(usuario: str, ip: str = OFICINA) -> Client:
    """Un navegador donde `usuario` ya entró, con la sesión ya cerrada."""
    cliente = Client()
    assert entrar(cliente, usuario, CONTRASENA, ip).status_code == 302
    cliente.post(reverse("cuentas:salir"))
    assert COOKIE in cliente.cookies
    return cliente


def fallar(cliente, usuario: str, veces: int, ip: str = OFICINA) -> None:
    for _ in range(veces):
        assert INCORRECTA in en_la_pantalla(entrar(cliente, usuario, MALA, ip))


def en_la_pantalla(respuesta) -> str:
    assert respuesta.status_code == 200
    return elemento(respuesta.text, "#contenido")


def bloqueada(respuesta) -> bool:
    return acceso.MENSAJE_DE_BLOQUEO in en_la_pantalla(respuesta)


def id_de(cliente) -> str:
    return signing.loads(cliente.cookies[COOKIE].value, salt="cuentas.acceso.navegador")["id"]


def conocido(valor: str, usuario: str) -> str:
    peticion = RequestFactory().get("/")
    peticion.COOKIES[COOKIE] = valor
    return acceso.navegador_conocido(peticion, usuario)


# --- Cada cuenta con lo suyo --------------------------------------------------------------------


def test_los_fallos_sin_cookie_no_bloquean_el_navegador_donde_ya_entro(marta):
    a = navegador_de("marta")
    fallar(Client(), "marta", 5)

    assert bloqueada(entrar(Client(), "marta", CONTRASENA))
    assert entrar(a, "marta", CONTRASENA).status_code == 302


def test_los_fallos_en_su_navegador_lo_bloquean_y_no_a_los_desconocidos(marta):
    a = navegador_de("marta")
    fallar(a, "marta", 5)

    assert bloqueada(entrar(a, "marta", CONTRASENA))
    assert entrar(Client(), "marta", CONTRASENA).status_code == 302


def test_la_ip_llena_de_desconocidos_no_frena_al_navegador_conocido(marta, luis):
    a = navegador_de("marta")
    for usuario in ("luis", "marta", "ana", "beto", "carla"):
        fallar(Client(), usuario, 4)

    assert bloqueada(entrar(Client(), "luis", CONTRASENA))
    assert entrar(a, "marta", CONTRASENA).status_code == 302


def test_veinte_fallos_de_otros_en_su_navegador_no_le_ponen_el_limite_de_la_ip(marta):
    """El equipo de la oficina, donde ya entraron Marta y cinco más: los cinco fallan 4 veces
    cada uno, 20 fallos del mismo navegador y la misma IP. La cuenta de Marta en ese navegador
    es solo la suya: el límite de la IP no la mira."""
    del_equipo = Client()
    otros = [f"persona-{n}" for n in range(5)]
    for usuario in otros:
        Usuario.objects.create_user(usuario, password=CONTRASENA)
    for usuario in [*otros, "marta"]:
        assert entrar(del_equipo, usuario, CONTRASENA).status_code == 302
        del_equipo.post(reverse("cuentas:salir"))
    for usuario in otros:
        fallar(del_equipo, usuario, 4)
    del_navegador = IntentoFallido.objects.filter(ip=OFICINA, navegador=id_de(del_equipo))
    assert del_navegador.count() == 20

    assert entrar(del_equipo, "marta", CONTRASENA).status_code == 302

    # Control: la cuenta de cada uno en ese navegador sí cuenta, con su quinto fallo.
    del_equipo.post(reverse("cuentas:salir"))
    fallar(del_equipo, "persona-0", 1)
    assert bloqueada(entrar(del_equipo, "persona-0", CONTRASENA))


def test_los_fallos_de_navegadores_conocidos_no_suman_a_la_ip(marta):
    usuarios = [f"persona-{n}" for n in range(6)]
    for usuario in usuarios:
        Usuario.objects.create_user(usuario, password=CONTRASENA)
    for usuario in usuarios:
        fallar(navegador_de(usuario), usuario, 4)
    de_la_ip = IntentoFallido.objects.filter(ip=OFICINA)
    assert de_la_ip.count() == 24
    assert not de_la_ip.filter(navegador="").exists()

    assert entrar(Client(), "marta", CONTRASENA).status_code == 302


def test_la_cookie_de_otro_usuario_es_de_un_navegador_desconocido(marta, luis):
    de_luis = navegador_de("luis")
    fallar(Client(), "marta", 5)

    assert bloqueada(entrar(de_luis, "marta", CONTRASENA))
    assert entrar(de_luis, "luis", CONTRASENA).status_code == 302  # control: luis sí la tiene


def _alterada(valor: str) -> str:
    return ("A" if valor[0] != "A" else "B") + valor[1:]


@pytest.mark.parametrize("cookie", ["alterada", "vencida", "basura"])
def test_una_cookie_que_no_vale_cuenta_como_navegador_desconocido(marta, reloj, cookie):
    a = navegador_de("marta")
    valor = a.cookies[COOKIE].value
    if cookie == "alterada":
        a.cookies[COOKIE] = _alterada(valor)
    elif cookie == "vencida":
        reloj.shift(timedelta(days=401))
    else:
        a.cookies[COOKIE] = "basura"

    assert INCORRECTA in en_la_pantalla(entrar(a, "marta", MALA))

    assert IntentoFallido.objects.get().navegador == ""


def test_la_cookie_vale_400_dias(marta, reloj):
    a = navegador_de("marta")
    reloj.shift(timedelta(days=399))

    entrar(a, "marta", MALA)

    assert IntentoFallido.objects.get().navegador == id_de(a)


def test_el_usuario_tecleado_con_mayusculas_conoce_su_navegador(marta):
    a = navegador_de("marta")

    assert INCORRECTA in en_la_pantalla(entrar(a, "MARTA", MALA))

    assert IntentoFallido.objects.get().navegador == id_de(a)


def test_acertar_en_su_navegador_borra_solo_los_fallos_de_ese_navegador(marta):
    a = navegador_de("marta")
    fallar(a, "marta", 3)
    fallar(Client(), "marta", 4)

    assert entrar(a, "marta", CONTRASENA).status_code == 302

    assert list(IntentoFallido.objects.values_list("navegador", flat=True)) == [""] * 4


def test_acertar_desde_un_desconocido_borra_solo_los_de_los_desconocidos(marta):
    a = navegador_de("marta")
    fallar(a, "marta", 3)
    fallar(Client(), "marta", 4)

    assert entrar(Client(), "marta", CONTRASENA).status_code == 302

    assert list(IntentoFallido.objects.values_list("navegador", flat=True)) == [id_de(a)] * 3


def test_las_filas_de_la_version_anterior_siguen_bloqueando_a_los_desconocidos(marta):
    """Mientras se despliega, la versión anterior anota sin la columna: la base les pone vacío."""
    a = navegador_de("marta")
    with connection.cursor() as cursor:
        for _ in range(5):
            cursor.execute(
                "INSERT INTO cuentas_intentofallido (usuario, pantalla, ip, creado) "
                "VALUES ('marta', 'entrada', %s, now())",
                [OFICINA],
            )

    assert bloqueada(entrar(Client(), "marta", CONTRASENA))
    assert entrar(a, "marta", CONTRASENA).status_code == 302  # control


# --- La cookie ---------------------------------------------------------------------------------


def test_la_cookie_dura_400_dias_solo_para_el_servidor_y_sin_nombres(marta):
    respuesta = entrar(Client(), "marta", CONTRASENA)

    cookie = respuesta.cookies[COOKIE]
    assert cookie["httponly"] is True
    assert cookie["samesite"] == "Lax"
    assert cookie["max-age"] == 34560000
    assert cookie["path"] == "/"
    assert not cookie["secure"]
    assert "marta" not in cookie.value.lower()
    datos = signing.loads(cookie.value, salt="cuentas.acceso.navegador")
    assert "marta" not in str(datos).lower()
    assert len(datos["id"]) == 32


def test_en_produccion_la_cookie_solo_viaja_por_https(marta, settings):
    settings.SESSION_COOKIE_SECURE = True

    assert entrar(Client(), "marta", CONTRASENA).cookies[COOKIE]["secure"] is True


def test_salir_no_borra_la_cookie(marta):
    cliente = Client()
    entrar(cliente, "marta", CONTRASENA)
    valor = cliente.cookies[COOKIE].value

    salida = cliente.post(reverse("cuentas:salir"))

    assert COOKIE not in salida.cookies
    assert cliente.cookies[COOKIE].value == valor
    assert conocido(valor, "marta")


def test_una_sesion_ya_abierta_no_recibe_la_cookie(marta):
    cliente = Client()
    cliente.force_login(marta)

    a_entrar = cliente.get(reverse("cuentas:entrar"))
    inicio = cliente.get(reverse("inicio"))

    assert a_entrar.status_code == 302
    assert inicio.status_code == 200
    assert COOKIE not in a_entrar.cookies
    assert COOKIE not in inicio.cookies
    assert COOKIE not in cliente.cookies
    # Control: al acertar en «Entrar», sí.
    cliente.logout()
    assert COOKIE in entrar(cliente, "marta", CONTRASENA).cookies


def test_el_admin_de_emergencia_no_da_la_cookie():
    Usuario.objects.create_superuser("soporte", password=CONTRASENA)
    cliente = Client()
    datos = {"username": "soporte", "password": CONTRASENA, "next": "/"}

    respuesta = cliente.post(reverse("admin:login"), datos)

    assert "_auth_user_id" in cliente.session  # control: sí entró
    assert COOKIE not in respuesta.cookies
    assert COOKIE not in cliente.cookies


def test_el_admin_de_emergencia_respeta_la_cookie():
    """Con los desconocidos bloqueados, el navegador donde soporte ya entró lleva su cuenta
    también en el admin: su fallo se anota ahí, y entra."""
    Usuario.objects.create_superuser("soporte", password=CONTRASENA)
    a = navegador_de("soporte")
    cookie = a.cookies[COOKIE].value
    fallar(Client(), "soporte", 5)
    datos = {"username": "soporte", "password": CONTRASENA, "next": "/"}
    sin_cookie = Client()
    sin_cookie.post(reverse("admin:login"), datos, REMOTE_ADDR=OFICINA)
    assert "_auth_user_id" not in sin_cookie.session  # control: los desconocidos, bloqueados

    a.post(reverse("admin:login"), datos | {"password": MALA}, REMOTE_ADDR=OFICINA)
    assert "_auth_user_id" not in a.session
    assert IntentoFallido.objects.filter(navegador=id_de(a)).count() == 1
    respuesta = a.post(reverse("admin:login"), datos, REMOTE_ADDR=OFICINA)

    assert "_auth_user_id" in a.session
    assert not IntentoFallido.objects.filter(navegador=id_de(a)).exists()  # acertar los borra
    assert IntentoFallido.objects.filter(usuario="soporte", navegador="").count() == 5
    assert COOKIE not in respuesta.cookies  # ni la renueva
    assert a.cookies[COOKIE].value == cookie


def test_el_usuario_11_desplaza_al_primero():
    cliente = Client()
    usuarios = [f"persona-{n}" for n in range(11)]
    ids = set()
    for usuario in usuarios:
        Usuario.objects.create_user(usuario, password=CONTRASENA)
        assert entrar(cliente, usuario, CONTRASENA).status_code == 302
        cliente.post(reverse("cuentas:salir"))
        ids.add(id_de(cliente))
    valor = cliente.cookies[COOKIE].value

    assert len(ids) == 1  # el mismo navegador todo el tiempo
    assert not conocido(valor, "persona-0")
    assert all(conocido(valor, usuario) in ids for usuario in usuarios[1:])  # control


def test_volver_a_entrar_lo_pone_como_el_mas_reciente():
    cliente = Client()
    usuarios = [f"persona-{n}" for n in range(10)]
    for usuario in usuarios:
        Usuario.objects.create_user(usuario, password=CONTRASENA)
        entrar(cliente, usuario, CONTRASENA)
        cliente.post(reverse("cuentas:salir"))
    entrar(cliente, "persona-0", CONTRASENA)
    cliente.post(reverse("cuentas:salir"))
    Usuario.objects.create_user("persona-10", password=CONTRASENA)

    entrar(cliente, "persona-10", CONTRASENA)

    valor = cliente.cookies[COOKIE].value
    assert conocido(valor, "persona-0")
    assert not conocido(valor, "persona-1")


def test_sin_peticion_el_navegador_es_desconocido():
    assert acceso.navegador_conocido(None, "marta") == ""


# --- «Cambiar contraseña» no distingue navegadores -------------------------------------------


def test_cambiar_contrasena_suma_los_fallos_con_y_sin_la_cookie(marta):
    con_cookie = Client()
    entrar(con_cookie, "marta", CONTRASENA)
    sin_cookie = Client()
    sin_cookie.force_login(marta)
    assert COOKIE in con_cookie.cookies and COOKIE not in sin_cookie.cookies

    def cambiar(cliente, actual):
        nueva = "mi-propia-contrasena-31"
        datos = {"old_password": actual, "new_password1": nueva, "new_password2": nueva}
        return cliente.post(reverse("cuentas:cambiar_contrasena"), datos)

    for _ in range(3):
        assert not bloqueada(cambiar(con_cookie, MALA))
    for _ in range(2):
        assert not bloqueada(cambiar(sin_cookie, MALA))

    assert bloqueada(cambiar(con_cookie, CONTRASENA))
