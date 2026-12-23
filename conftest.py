"""Configuración común de pytest para todo el repo."""

import pytest
from pytest_django import DjangoDbBlocker
from pytest_django.fixtures import validate_django_db

# `--parte K/N`: la parte de la suite que corre cada job del CI.
pytest_plugins = ["tests.partes"]

# Las que corren como `TransactionTestCase` (las mismas reglas que `pytest_django`).
_TRANSACCIONALES = {"transactional_db", "live_server", "django_db_reset_sequences"}
_BLOQUEO = pytest.StashKey[DjangoDbBlocker]()
_POR_RECARGAR = pytest.StashKey[bool]()


@pytest.fixture(autouse=True, scope="session")
def _cobro_al_cliente_encendido():
    """La suite corre con el cobro al cliente encendido (#487), para que su código no se pudra
    mientras está apagado en producción. De sesión: también lo ven los fixtures de módulo."""
    from django.test import override_settings

    with override_settings(COBRO_AL_CLIENTE=True):
        yield


@pytest.fixture(autouse=True)
def _hasher_rapido(settings):
    # PBKDF2 tarda ~1 s por contraseña a propósito; en pruebas basta un hash barato.
    settings.PASSWORD_HASHERS = ["django.contrib.auth.hashers.MD5PasswordHasher"]


@pytest.fixture(autouse=True)
def _sin_estadisticas_al_publicar(monkeypatch):
    """Publicar no corre su `ANALYZE` (spec #544) en las pruebas: escribe las páginas y las filas
    de la tabla en `pg_class` fuera de la transacción, así que el rollback no lo deshace, y en una
    prueba transaccional deja además `pg_stats`. La base de `--reuse-db` se quedaría con
    estadísticas tomadas a media prueba, como con el autovacuum de #495 (`_sin_autovacuum`). Solo
    lo enciende `presupuesto/tests/test_estadisticas_al_publicar.py`, que redefine esta fixture y
    deja las cifras como las encontró."""
    monkeypatch.setattr("presupuesto.publicacion._actualizar_las_estadisticas", lambda: None)


@pytest.fixture
def archivos_en_memoria():
    """El bucket de fotos como un dict (`archivos.memoria.EnMemoria`), en lugar de R2."""
    import archivos
    from archivos.memoria import EnMemoria

    doble = EnMemoria()
    anterior = archivos.usar(doble)
    yield doble
    archivos.usar(anterior)


@pytest.fixture
def subidas(navegador):
    """Las subidas al bucket retenidas hasta que la prueba las suelte: las de la página a la que
    se le pasan (`tests.bucket_en_el_navegador.con_el_bucket_en_memoria`). Las que queden se
    sueltan al terminar, antes de que se cierre el navegador."""
    from tests.bucket_en_el_navegador import Retenidas

    retenidas = Retenidas()
    yield retenidas
    retenidas.soltar()


@pytest.fixture(autouse=True)
def sat_en_memoria():
    """La consulta de estatus del SAT como un doble (`cfdi.memoria.SatEnMemoria`), en todas las
    pruebas: ninguna toca el SAT. Responde «Vigente» a todo, salvo lo que la prueba le pida. Cada
    prueba empieza con todos los lugares del SAT libres (`estatus.LUGARES`): una que se cortó con
    una consulta detenida no se los quita a la siguiente (`estatus.liberar_los_lugares`)."""
    from cfdi import estatus
    from cfdi.memoria import SatEnMemoria

    doble = SatEnMemoria()
    anterior = estatus.usar(doble)
    estatus.liberar_los_lugares()
    yield doble
    doble.soltar()
    estatus.usar(anterior)


@pytest.fixture(autouse=True)
def sello_en_memoria():
    """La verificación del sello (`cfdi.sello`) como un doble (`cfdi.memoria.SelloEnMemoria`), en
    todas las pruebas: los XML inventados no traen un sello de verdad. Acepta todo, salvo los UUID
    que la prueba le pida rechazar. Las pruebas del sello de verdad piden `sello_de_verdad`."""
    from cfdi import sello
    from cfdi.memoria import SelloEnMemoria

    doble = SelloEnMemoria()
    anterior = sello.usar(doble)
    yield doble
    sello.usar(anterior)


@pytest.fixture
def sello_de_verdad(sello_en_memoria):
    """El sello se verifica de verdad (`cfdi.sello`), contra la autoridad de prueba
    (`cfdi.tests.firmados.AUTORIDAD`) en lugar de las del SAT. Pide `sello_en_memoria` para
    ponerse encima del doble y quitarse antes que él."""
    from cfdi import sello
    from cfdi.tests.firmados import AUTORIDAD

    anterior = sello.usar(None)
    anteriores = sello.usar_autoridades([AUTORIDAD.certificado])
    yield
    sello.usar_autoridades(anteriores)
    sello.usar(anterior)


# El dedo como único puntero de Chromium: grueso (2) y sin hover (1), el principal y todos.
_CON_EL_DEDO = (
    "--blink-settings=primaryPointerType=2,availablePointerTypes=2,"
    "primaryHoverType=1,availableHoverTypes=1"
)


@pytest.fixture
def navegador(live_server, monkeypatch):
    """Chromium sin ventana (Playwright) sobre el servidor de pruebas (`live_server`):
    `navegador(usuario)` abre una página con la sesión de `usuario`, y `pagina.goto("/ruta/")`
    va al servidor de pruebas. Se cierra al terminar la prueba. Como `live_server`, pide
    `django_db(transaction=True, serialized_rollback=True)`. La prueba que lo usa lleva sola la
    marca `navegador` (`pytest_collection_modifyitems`): CI las corre aparte, con Chromium
    instalado (`uv run playwright install chromium`). Para una ventana de un tamaño fijo (celular,
    escritorio o el piso de 1280 × 600), `tests.navegador.abrir`.

    Chromium abre como lo lanza Playwright: sin barras de desplazamiento y con ratón.
    `navegador(usuario, barras=True)` las enseña, como una ventana de Windows (la de la página se
    lleva 15 px de ancho); `navegador(usuario, dedo=True)` hace del dedo el puntero principal
    (`pointer: coarse`, sin `hover`), como una tablet; `navegador(usuario, javascript=False)`
    abre la página sin JavaScript, como un navegador que lo tiene apagado. Cada combinación abre
    su propio Chromium, la primera vez que se pide."""
    from django.conf import settings
    from django.db import connections
    from django.test import Client
    from playwright.sync_api import sync_playwright

    # Playwright síncrono deja un bucle de asyncio corriendo en el hilo de la prueba: sin esto,
    # el ORM de Django lo toma por código asíncrono y se niega a consultar la base.
    monkeypatch.setenv("DJANGO_ALLOW_ASYNC_UNSAFE", "true")
    with sync_playwright() as playwright:
        abiertos = {}  # (barras, dedo, javascript): (chromium, contexto)

        def contexto_para(barras: bool, dedo: bool, javascript: bool):
            if (barras, dedo, javascript) not in abiertos:
                chromium = playwright.chromium.launch(
                    ignore_default_args=["--hide-scrollbars"] if barras else None,
                    args=[_CON_EL_DEDO] if dedo else None,
                )
                contexto = chromium.new_context(
                    base_url=live_server.url, locale="es-MX", java_script_enabled=javascript
                )
                abiertos[barras, dedo, javascript] = chromium, contexto
            return abiertos[barras, dedo, javascript][1]

        def con_sesion(
            usuario, *, barras: bool = False, dedo: bool = False, javascript: bool = True
        ):
            contexto = contexto_para(barras, dedo, javascript)
            cliente = Client()
            cliente.force_login(usuario)
            sesion = cliente.cookies[settings.SESSION_COOKIE_NAME].value
            contexto.add_cookies(
                [{"name": settings.SESSION_COOKIE_NAME, "value": sesion, "url": live_server.url}]
            )
            return contexto.new_page()

        try:
            yield con_sesion
        finally:
            for chromium, contexto in abiertos.values():
                contexto.close()
                chromium.close()
            # Mientras corre el bucle de Playwright, las conexiones de Django del hilo de la
            # prueba viven en un contextvar (asgiref las guarda así si hay un bucle corriendo):
            # al salir de él, ni el `flush` ni el cierre de la base las ven, y la base de pruebas
            # no se pudo borrar («is being accessed by other users»). Se cierran aquí, aún dentro.
            connections.close_all()


@pytest.hookimpl(tryfirst=True)
def pytest_collection_modifyitems(items):
    """La marca `navegador` va sola en toda prueba que usa el fixture `navegador`, antes de que
    `-m` elija cuáles corren."""
    for item in items:
        if "navegador" in getattr(item, "fixturenames", ()):
            item.add_marker(pytest.mark.navegador)


@pytest.fixture(scope="session")
def django_db_setup(django_db_setup, django_db_blocker, request):
    """Los roles de serie solo los crean las migraciones (`cuentas/migrations/0003` en adelante).
    Una base reutilizada (`--reuse-db`) que llega sin ellos detiene la corrida, en lugar de
    reventar con `Rol.DoesNotExist` en cada prueba que asigna un rol.

    Apaga autovacuum en las tablas de la base de pruebas (`_sin_autovacuum`)."""
    from cuentas.acciones import DIRECCION
    from cuentas.models import Rol

    request.config.stash[_BLOQUEO] = django_db_blocker
    with django_db_blocker.unblock():
        con_roles = Rol.objects.filter(clave=DIRECCION).exists()
        _sin_autovacuum()
    if not con_roles:
        pytest.exit(
            "La base de pruebas reutilizada llegó sin los roles de serie (la vació una prueba "
            "transaccional que no terminó): vuelve a correr con --create-db."
        )
    yield
    # La última prueba fue transaccional: se recarga aquí, antes de que se cierre la base.
    if request.config.stash.get(_POR_RECARGAR, False):
        _recargar_la_instantanea(django_db_blocker)


def _sin_autovacuum() -> None:
    """Si autovacuum pasa por una tabla mientras una prueba tiene filas sin confirmar, la deja en
    `pg_class` con páginas y 0 filas; el planificador estima 1 fila en todo y arma ciclos anidados
    sin índice que tardan minutos (#495). Las pruebas deshacen lo que escriben: no hay nada que
    limpiar. En cada corrida (`--create-db` o `--reuse-db`) y en cada base de xdist; la vigilan
    `tests/test_autovacuum_apagado.py` y, tras una prueba de migración, que vuelve a crear
    tablas, `tests/test_autovacuum_tras_migrar.py`."""
    from django.db import connections

    for alias in connections:
        conexion = connections[alias]
        if conexion.vendor != "postgresql":
            continue
        with conexion.cursor() as cursor:
            cursor.execute(
                "SELECT c.oid::regclass::text FROM pg_class c "
                "JOIN pg_namespace n ON n.oid = c.relnamespace "
                "WHERE c.relkind = 'r' AND n.nspname = current_schema() "
                "AND NOT coalesce(c.reloptions @> '{autovacuum_enabled=false}', false)"
            )
            for (tabla,) in cursor.fetchall():
                cursor.execute(f"ALTER TABLE {tabla} SET (autovacuum_enabled = false)")


@pytest.hookimpl(wrapper=True)
def pytest_runtest_teardown(item, nextitem):
    """Una prueba transaccional con `serialized_rollback` (todas las del repo) recarga la
    instantánea de la base al empezar y al terminar la vacía con un `flush`, roles de serie
    incluidos. Recargarla al terminar deja la base como salió de las migraciones para lo que
    corra después: otra prueba de la sesión (con `--ff` o `--nf` el orden cambia) o la corrida
    siguiente con `--reuse-db`. Si la siguiente también es de esas, ella misma la recarga.

    Sin `nextitem` (la última prueba, o `-x` que se detiene), este mismo teardown cierra la base
    de pruebas y Django vuelve a apuntar a la de desarrollo: ahí recarga `django_db_setup`.

    Una prueba transaccional confirma lo que hace, también las tablas que una prueba de migración
    borra y vuelve a crear (`tests.migraciones.como_antes`) sin la opción de `_sin_autovacuum`:
    se la vuelve a poner antes de su teardown, para las pruebas que siguen en el mismo proceso
    (con `--dist loadfile`, un archivo con pruebas de las dos clases corre entero, en su orden)."""
    vacia = _serializada(item)
    item.config.stash[_POR_RECARGAR] = vacia and nextitem is None
    # Sin bloqueo guardado, `django_db_setup` nunca llegó a preparar la base.
    bloqueo = item.config.stash.get(_BLOQUEO, None)
    try:
        if bloqueo is not None and _transaccional(item):
            # Antes del teardown de la prueba, que con la última cierra la base de pruebas.
            with bloqueo.unblock():
                _sin_autovacuum()
    finally:
        # Aunque lo de arriba falle: sin este `yield` no corre el teardown de las fixtures ni su
        # `flush`. La falla sale al terminar este bloque.
        try:
            resultado = yield
        finally:
            if (
                vacia
                and bloqueo is not None
                and nextitem is not None
                and not _serializada(nextitem)
            ):
                _recargar_la_instantanea(bloqueo)
    return resultado


def _transaccional(item) -> bool:
    """¿Corre como `TransactionTestCase`? (Las reglas de `pytest_django`.)"""
    marca = item.get_closest_marker("django_db")
    transaccion, secuencias, *_ = (
        validate_django_db(marca) if marca else (False, False, None, False, None)
    )
    fixturas = set(getattr(item, "fixturenames", ()))
    return transaccion or secuencias or bool(_TRANSACCIONALES & fixturas)


def _serializada(item) -> bool:
    """¿Corre como `TransactionTestCase` con `serialized_rollback`? (Las reglas de
    `pytest_django`.) Sin `serialized_rollback`, el `flush` recrea los tipos de contenido y los
    permisos con otros ids, y la instantánea ya no cabe encima."""
    marca = item.get_closest_marker("django_db")
    serializada = validate_django_db(marca)[3] if marca else False
    fixturas = set(getattr(item, "fixturenames", ()))
    return _transaccional(item) and (serializada or "django_db_serialized_rollback" in fixturas)


def _recargar_la_instantanea(bloqueo: DjangoDbBlocker) -> None:
    from django.db import connections

    with bloqueo.unblock():
        for alias in connections:
            conexion = connections[alias]
            if hasattr(conexion, "_test_serialized_contents"):
                conexion.creation.deserialize_db_from_string(conexion._test_serialized_contents)
