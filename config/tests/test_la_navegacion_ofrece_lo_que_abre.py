"""La prueba genérica (spec #270): la vista, el menú, la casa de la obra, los atajos,
Pendientes y los avisos dicen lo mismo.

Vigila la coherencia entre lo que cada pantalla deja abrir y lo que la navegación y los avisos
ofrecen, no las configuraciones de roles: ADR 0002 sigue igual («las pruebas cubren la matriz
por defecto… no todas las configuraciones posibles»). Para que se note una divergencia usa roles
hechos a la medida de un solo permiso de rol, cada uno también con «ver costos», y al
administrador que publica con un rol sin permisos: en la matriz de serie quien edita o autoriza
también ve.

- **El menú:** cada liga del universo (las del menú de quien tiene todos los permisos de rol en
  todas las obras y las del administrador que publica, sin Pendientes, Avisos, Administración ni
  «Todas mis obras») está en `#menu` si y solo si su pantalla responde 200. Otra respuesta que
  no sea 200 ni 403 es un fallo de los datos de la prueba. La casa de la obra muestra las mismas
  ligas de la obra que el menú.
- **General, en alguna obra:** con los permisos de cada caso (salvo el administrador) solo en
  otra obra, desde la casa de esta, cada liga de General está en `#menu` si y solo si su
  pantalla responde 200.
- **Pendientes:** con un pendiente de cada clase (`config.tests.utiles.de_todo`, más el borrador
  sin enviar de quien edita requisiciones) y el rol en todas las obras, cada pendiente abre su
  pantalla.
- **Los avisos (#277):** ya con los usuarios de los casos, se dispara cada emisor de avisos que
  va a quienes pueden una acción (`EMISORES`); el aviso de obra sin programa sale en más de una
  obra. Cada aviso con liga en la bandeja de cada caso, y de los casos de dos permisos que abren
  la pantalla de los avisos que llegan sin liga a quien no la abre (`LLEGAN_SIN_LIGA`; los
  casos, `ABREN_LO_QUE_LIGAN`), abre su pantalla. Otra respuesta que no sea 200 ni 403 es un
  fallo de los datos de la prueba.
- **Los atajos:** cada ruta de su tabla es una liga del menú, y cada permiso de la tabla le da a
  su rol los atajos esperados en la navegación inferior.
- **El control positivo:** juntos, los casos ven todo el universo del menú y todas las clases de
  pendientes que arma `de_todo` (las que le esperan a quien sea); y reciben con liga el aviso de
  cada emisor. Los casos de dos permisos reciben con liga los cuatro avisos de `LLEGAN_SIN_LIGA`,
  en más de una obra, y los de un solo permiso, sin ella.

Los datos se arman una vez por estado del interruptor «Cobro al cliente» (#487), dentro de una
transacción que se deshace al final, y cada caso corre en su propio punto de guardado. Apagado,
como corre producción, va la matriz completa; sus ligas salen del universo y su grupo queda vacío.
Encendido (#496), solo lo que el interruptor cambia: los casos de `CON_EL_COBRO` (sus permisos,
«ver el programa», el administrador y el de todos los permisos) y los controles. Los controles
son las tres pruebas de `_CONTROLES`, que no llevan `caso` y corren completas en los dos estados:
las dos de «juntos, los casos…» (el control positivo) y la de General en alguna obra.
"""

import re
from collections.abc import Callable
from dataclasses import dataclass, field
from decimal import Decimal as D

import pytest
from django.contrib.auth import get_user_model
from django.db import transaction
from django.test import Client, override_settings
from django.urls import reverse

import archivos
from almacen import ajustes, conteos
from almacen.models import MotivoDeAjuste
from archivos.memoria import EnMemoria
from compras import bolsa, empresas, pedidos, proveedores, recepciones, requisiciones
from compras.tests.utiles import arboleda
from config import navegacion, pendientes
from config.tests.utiles import MOTIVO_DE_AUTORIZACION, de_todo, por_autorizar, requisitar
from cuentas.acciones import ACCIONES_DE_ROL, DEL_COBRO_AL_CLIENTE, Accion
from cuentas.models import Rol
from obras import avisos
from obras.asignaciones import asignar_rol
from obras.models import Aviso
from obras.tests.utiles import asignar, crear_administrador, crear_obra, crear_usuario
from presupuesto import avisos as avisos_al_publicar
from presupuesto import versiones
from programa.avisos import avisar_sin_programa
from tests.elementos import elemento, elementos

pytestmark = pytest.mark.django_db

_HREF = re.compile(r'href="([^"]+)"')
_HASHER_RAPIDO = ["django.contrib.auth.hashers.MD5PasswordHasher"]

ADMINISTRADOR = "administrador-que-publica"
CASOS = [
    *[(str(accion),) for accion in ACCIONES_DE_ROL],
    *[
        (str(accion), str(Accion.VER_COSTOS))
        for accion in ACCIONES_DE_ROL
        if accion != Accion.VER_COSTOS
    ],
    (ADMINISTRADOR,),
]
# Con un solo permiso nadie abre la pantalla de los avisos de `LLEGAN_SIN_LIGA` (piden ver lo que
# ligan): estos casos de dos permisos sí, uno por aviso, en todas las obras.
ABREN_LO_QUE_LIGAN = [
    (str(Accion.EDITAR_PEDIDOS), str(Accion.VER_REQUISICIONES)),  # la requisición que rebasa
    (str(Accion.AUTORIZAR_PEDIDOS), str(Accion.VER_BOLSA)),  # la bolsa rebasada
    (str(Accion.AUTORIZAR_PEDIDOS), str(Accion.VER_PROGRAMA)),  # la obra sin programa
    (str(Accion.EDITAR_PRESUPUESTOS), str(Accion.VER_PRESUPUESTOS)),  # la versión publicada
]
# Con todos los permisos de rol en todas las obras: solo corre con el cobro al cliente encendido.
CON_TODO = tuple(str(accion) for accion in ACCIONES_DE_ROL)
AVISADOS = [*CASOS, *ABREN_LO_QUE_LIGAN]

# Producción corre con el cobro al cliente apagado: ahí corre la matriz completa. Encendido, solo
# lo que el interruptor cambia: los casos de los permisos de `_PERMISOS_CON_EL_COBRO`, el
# administrador y el de todos. Esos permisos son los de `DEL_COBRO_AL_CLIENTE` y «ver el
# programa», que no es de ese conjunto (apagado abre el programa semanal) y encendido abre además
# «Programa de entregas» (`programa.pantallas.ENTREGAS`).
_PERMISOS_CON_EL_COBRO = {str(p) for p in DEL_COBRO_AL_CLIENTE} | {str(Accion.VER_PROGRAMA)}
CON_EL_COBRO = [
    *[caso for caso in CASOS if set(caso) & _PERMISOS_CON_EL_COBRO or caso == (ADMINISTRADOR,)],
    CON_TODO,
]
# La prueba de los atajos, por su nombre: `corre` la quita con el cobro encendido.
_DE_LOS_ATAJOS = "test_cada_permiso_de_los_atajos_le_da_a_su_rol_sus_atajos"


def corre(prueba: str, params: dict) -> bool:
    """¿Corre la combinación de `prueba` con estos `params` (los de su `callspec`)? Las pruebas
    se parametrizan con los casos de los dos estados y `mundo` con el interruptor; aquí se queda,
    encendido, solo lo de `CON_EL_COBRO` (y sin los atajos, que no cambian con él) y, apagado,
    todo menos `CON_TODO`. Las quita `config/tests/conftest.py`: así `mundo` sigue siendo un
    fixture de módulo con dos valores y se arma una vez por estado."""
    caso = params.get("caso")
    if params.get("mundo") is True:
        if prueba == _DE_LOS_ATAJOS:
            return False
        return caso is None or caso in CON_EL_COBRO
    return caso != CON_TODO


def _nombre(caso: tuple[str, ...]) -> str:
    return "todos-los-permisos" if caso == CON_TODO else "+".join(caso)


@dataclass(frozen=True)
class Liga:
    grupo: str
    texto: str
    url: str

    def __str__(self) -> str:
        return f"«{self.texto}» ({self.url})"


@dataclass
class Mundo:
    admin: object
    obra: object
    casa: str  # la casa de la obra: su menú es el de esta obra
    universo: list[Liga]
    usuarios: dict[tuple[str, ...], object]  # uno por caso de `AVISADOS` y `CON_TODO`
    clases: set[str]  # las clases de pendiente que arma `de_todo`, de quien sea
    en_otra: dict[tuple[str, ...], object]  # por caso sin el administrador: solo en otra obra
    emitidos: dict[str, set[int]]  # por emisor de `EMISORES` que emitió algo: sus avisos
    cobro_al_cliente: bool  # el interruptor (#487) con que corre el archivo
    casas: dict[tuple[str, ...], str] = field(default_factory=dict)  # su casa de la obra, ya vista

    def html_de_la_casa(self, client, caso) -> str:
        """La casa de la obra como la ve el usuario del caso (una sola vez por caso)."""
        if caso not in self.casas:
            client.force_login(self.usuarios[caso])
            respuesta = client.get(self.casa)
            assert respuesta.status_code == 200
            self.casas[caso] = respuesta.text
        return self.casas[caso]

    def en_el_menu(self, client, caso) -> set[str]:
        """Las ligas del universo que ofrece el `#menu` de la casa de la obra."""
        ofrecidas = set(_ligas(elemento(self.html_de_la_casa(client, caso), "#menu")))
        return {liga.url for liga in self.universo if liga.url in ofrecidas}


@pytest.fixture(scope="module", params=[True, False], ids=["cobro-encendido", "cobro-apagado"])
def mundo(request, django_db_setup, django_db_blocker):
    memoria = EnMemoria()
    with django_db_blocker.unblock():
        anterior = archivos.usar(memoria)
        try:
            # El hasher barato de `conftest._hasher_rapido`, que aún no corre a esta altura.
            with (
                override_settings(PASSWORD_HASHERS=_HASHER_RAPIDO, COBRO_AL_CLIENTE=request.param),
                transaction.atomic(),
            ):
                yield _armar(memoria, cobro_al_cliente=request.param)
                transaction.set_rollback(True)
        finally:
            archivos.usar(anterior)


def _armar(memoria, *, cobro_al_cliente: bool) -> Mundo:
    admin = crear_administrador()
    g = arboleda()
    robledo = empresas.dar_de_alta(admin, "Constructora Robledo", clave="CA", rfc="CAA010101AB1")
    almacenista = crear_usuario("almacenista")
    asignar(almacenista, "almacenista", g.obra)
    contabilidad = crear_usuario("contabilidad")
    asignar(contabilidad, "contabilidad", g.obra)
    de_todo(g, robledo, almacenista, contabilidad, memoria)
    clases = {p.que for u in get_user_model().objects.all() for p in pendientes.de(u)}

    con_todo = _con_rol(admin, "todo-en-todas", *ACCIONES_DE_ROL)
    casa = reverse("obras:obra", args=[g.obra.pk])
    usuarios = {caso: _usuario(admin, g.obra, caso) for caso in [*AVISADOS, CON_TODO]}
    # Lo que ofrece el menú a quien tiene todos los permisos de rol y, además, lo que solo se le
    # ofrece al administrador que publica («Publicar versión»).
    universo = list(
        dict.fromkeys(
            liga
            for usuario in (con_todo, usuarios[(ADMINISTRADOR,)])
            for liga in _ligas_del_menu(usuario, casa)
        )
    )
    # El borrador sin enviar solo le espera a quien lo captura: que lo capture uno de los casos.
    requisiciones.crear(usuarios[(str(Accion.EDITAR_REQUISICIONES),)], g.obra)

    # Con los permisos de cada caso solo en otra obra, y en esta un rol sin permisos para ver su
    # casa. Con «ver costos» también: hay ligas de General que piden los dos en la misma obra.
    otra = crear_obra("Real de Minas")
    sin_permisos = Rol.objects.create(nombre="Solo la obra", permisos=[])
    en_otra = {}
    for caso in CASOS:
        if caso == (ADMINISTRADOR,):
            continue
        usuario = _con_rol(admin, f"en-otra-{_nombre(caso)}", *caso, obra=otra)
        asignar_rol(admin, usuario, sin_permisos, g.obra)
        en_otra[caso] = usuario
    # Ya con los usuarios de los casos: un aviso a quienes pueden se manda al emitirlo.
    emitidos = _disparar_los_emisores(Emision(g, robledo, almacenista, memoria))
    return Mundo(
        admin, g.obra, casa, universo, usuarios, clases, en_otra, emitidos, cobro_al_cliente
    )


_FOTO = b"\xff\xd8\xff remision 282"


@dataclass
class Emision:
    """Con qué disparan los emisores sus avisos en Arboleda."""

    g: object
    robledo: object
    almacenista: object
    memoria: EnMemoria

    def pedir(self, requisicion):
        """Pide a Cemex solo lo de `requisicion`: lo por pedir de `de_todo` sigue por pedir."""
        suyos = set(requisicion.renglones.values_list("pk", flat=True))
        renglones = [r for r in pedidos.propuesta(self.g.obra, self.cemex) if r.fila.pk in suyos]
        assert renglones
        return self.pedir_renglones(renglones)

    def pedir_renglones(self, renglones):
        return pedidos.crear(
            self.g.compras,
            self.g.obra,
            self.cemex,
            self.robledo,
            renglones,
            motivo_de_autorizacion=MOTIVO_DE_AUTORIZACION,
        )

    @property
    def cemex(self):
        return proveedores.obtener_o_dar_de_alta(self.g.compras, "Cemex")


# Cada emisor prepara lo suyo y devuelve con qué emitir su aviso: solo eso se cuenta.
Emisor = Callable[[Emision], Callable[[], object]]


def _requisicion_que_rebasa(d: Emision):
    return lambda: requisitar(d.g)


def _pedido_por_autorizar(d: Emision):
    requisicion = requisitar(d.g)

    def emitir():
        umbral = d.g.obra.umbral_de_autorizacion
        por_autorizar(d.g)
        try:
            d.pedir(requisicion)
        finally:
            d.g.obra.umbral_de_autorizacion = umbral
            d.g.obra.save()

    return emitir


def _bolsa_rebasada(d: Emision):
    guantes = bolsa.pedir(d.g.residente, d.g.obra, "Guantes de carnaza", "par", D("12"))
    renglon = pedidos.Renglon(guantes, D("12"), D("50"))  # 600 contra una bolsa de 374
    return lambda: d.pedir_renglones([renglon])


def _obra_sin_programa(d: Emision):
    return avisar_sin_programa


def _version_publicada(d: Emision):
    """El aviso de la versión vigente de Arboleda, como al publicarla: el que corre la publicación
    ya guardada (`presupuesto.avisos`), sin publicar otra que cambie lo que ven los casos."""
    return lambda: avisos_al_publicar.al_publicar(versiones.vigente_de(d.g.presupuesto), None)


def _recepcion_distinta(d: Emision):
    pedido = d.pedir(requisitar(d.g))  # bajo el umbral de `de_todo`: se emite de una vez
    subida = archivos.subida(recepciones.prefijo_de_fotos(pedido), "image/jpeg", len(_FOTO))
    d.memoria.subir(subida.url, _FOTO, subida.cabeceras)
    renglones = {renglon: D("3") for renglon in pedido.renglones.all()}
    return lambda: recepciones.recibir(
        d.almacenista, pedido, renglones, ficha_de_la_foto=subida.ficha, nota="Bultos rotos"
    )


def _ajuste(d: Emision):
    revolvedora = d.g.insumo("EQ-REV")
    return lambda: ajustes.solicitar(
        d.almacenista, revolvedora, D("2"), en_mas=True, motivo=MotivoDeAjuste.MERMA
    )


def _conteo(d: Emision):
    conteo = conteos.crear(d.almacenista, d.g.obra)
    conteos.contar(
        conteo.creado_por, conteos.agregar(conteo.creado_por, conteo, d.g.insumo("MAT-ARE")), D("8")
    )
    return lambda: conteos.terminar(d.almacenista, conteo)


# Los emisores de avisos a quienes pueden una acción en la obra, en el orden en que se disparan.
# Todos pasan la pregunta de su pantalla (#823). Los de `LLEGAN_SIN_LIGA` también van a quien no
# la abre, y a él le llegan sin liga; en los demás, la acción que hace destinatario la abre.
LLEGAN_SIN_LIGA = [
    "requisición que rebasa",
    "bolsa rebasada",
    "obra sin programa",
    "versión publicada",
]
EMISORES: dict[str, Emisor] = {
    "requisición que rebasa": _requisicion_que_rebasa,
    "pedido por autorizar": _pedido_por_autorizar,
    "bolsa rebasada": _bolsa_rebasada,
    "obra sin programa": _obra_sin_programa,
    "versión publicada": _version_publicada,
    "recepción distinta": _recepcion_distinta,
    "ajuste": _ajuste,
    "conteo": _conteo,
}


def _disparar_los_emisores(d: Emision) -> dict[str, set[int]]:
    """Dispara cada emisor de `EMISORES` y devuelve, por emisor que emitió algo, sus avisos."""
    emitidos = {}
    for nombre, preparar in EMISORES.items():
        emitir = preparar(d)
        if suyos := _emitidos(emitir):
            emitidos[nombre] = suyos
    return emitidos


def _emitidos(emitir) -> set[int]:
    """Los avisos que emitió `emitir()`."""
    antes = set(Aviso.objects.values_list("pk", flat=True))
    emitir()
    return set(Aviso.objects.values_list("pk", flat=True)) - antes


def _ligas_del_menu(usuario, casa: str) -> list[Liga]:
    """Las ligas del menú de `usuario` en la casa de la obra, sin Pendientes, Avisos,
    Administración ni «Todas mis obras»; de una liga con submenú, las de él."""
    cliente = Client()
    cliente.force_login(usuario)
    grupos = cliente.get(casa).context["nav_grupos"]
    return [
        Liga(grupo.titulo, ir.texto, ir.url)
        for grupo in grupos[1:]  # el primero son Pendientes y Avisos
        if grupo.titulo != "Administración"
        for ir in grupo.destinos
        if ir.texto != "Todas mis obras"
    ]


def _con_rol(admin, nombre, *permisos, obra=None):
    """Un usuario con un rol hecho a la medida (sin clave: no es dirección) con solo esos
    permisos, en todas las obras (o en `obra`)."""
    usuario = crear_usuario(nombre)
    rol = Rol.objects.create(
        nombre=f"Rol {Rol.objects.count()}", permisos=[str(p) for p in permisos]
    )
    asignar_rol(admin, usuario, rol, obra)
    return usuario


def _usuario(admin, obra, caso: tuple[str, ...]):
    if caso == (ADMINISTRADOR,):
        publica = crear_administrador("publica")
        sin_permisos = Rol.objects.create(nombre="Sin permisos", permisos=[])
        asignar_rol(admin, publica, sin_permisos, obra)
        return publica
    return _con_rol(admin, f"solo-{_nombre(caso)}", *caso)


def _ligas(html: str) -> list[str]:
    return _HREF.findall(html)


# El menú, dividido por grupo para que cada prueba sea corta: la casa de la obra de cada caso se
# pide una sola vez.
GRUPOS = [*navegacion.GRUPOS_DE_LA_OBRA, "General"]


@pytest.mark.parametrize("caso", [*CASOS, CON_TODO], ids=_nombre)
@pytest.mark.parametrize("grupo", GRUPOS)
def test_el_menu_ofrece_una_liga_si_y_solo_si_su_pantalla_abre(client, mundo, grupo, caso):
    en_el_menu = mundo.en_el_menu(client, caso)
    client.force_login(mundo.usuarios[caso])

    fallas = []
    for liga in [liga for liga in mundo.universo if liga.grupo == grupo]:
        codigo = client.get(liga.url).status_code
        if codigo not in (200, 403):
            fallas.append(f"{liga} con {_nombre(caso)}: respondió {codigo} (revisa los datos)")
        elif (liga.url in en_el_menu) != (codigo == 200):
            ofrece = "la ofrece" if liga.url in en_el_menu else "no la ofrece"
            fallas.append(f"{liga} con {_nombre(caso)}: el menú {ofrece} y responde {codigo}")

    assert fallas == []


@pytest.mark.parametrize("caso", [*CASOS, CON_TODO], ids=_nombre)
def test_la_casa_de_la_obra_muestra_los_modulos_del_menu(client, mundo, caso):
    html = mundo.html_de_la_casa(client, caso)
    modulos = {u for seccion in elementos(html, "[data-modulos]") for u in _ligas(seccion)}
    de_la_obra = {liga.url for liga in mundo.universo if liga.grupo != "General"}

    assert modulos == mundo.en_el_menu(client, caso) & de_la_obra


@pytest.mark.parametrize("caso", [*CASOS, CON_TODO], ids=_nombre)
def test_cada_pendiente_abre_su_pantalla(client, mundo, caso):
    usuario = mundo.usuarios[caso]
    client.force_login(usuario)

    fallas = [
        f"{p.que} ({p.url}) con {_nombre(caso)}: responde {codigo}"
        for p in pendientes.de(usuario)
        if (codigo := client.get(p.url.partition("#")[0]).status_code) != 200
    ]

    assert fallas == []


@pytest.mark.parametrize("caso", [*AVISADOS, CON_TODO], ids=_nombre)
def test_cada_aviso_con_liga_abre_su_pantalla(client, mundo, caso):
    usuario = mundo.usuarios[caso]
    client.force_login(usuario)

    fallas = []
    for recibido in avisos.bandeja(usuario):
        if not (liga := recibido.aviso.enlace):
            continue
        codigo = client.get(liga).status_code
        if codigo != 200:
            datos = " (revisa los datos)" if codigo != 403 else ""
            fallas.append(
                f"«{recibido.aviso.texto}» ({liga}) con {_nombre(caso)}: responde {codigo}{datos}"
            )

    assert fallas == []


def test_juntos_los_casos_reciben_con_liga_el_aviso_de_cada_emisor(mundo):
    """El control positivo de la de arriba: que no pase porque nadie recibe avisos con liga."""

    def recibidos(casos) -> list[Aviso]:
        return [r.aviso for caso in casos for r in avisos.bandeja(mundo.usuarios[caso])]

    def sin_aviso(emisores, de: list[Aviso]) -> list[str]:
        return [e for e in emisores if not mundo.emitidos[e] & {a.pk for a in de}]

    assert set(mundo.emitidos) == set(EMISORES)
    assert sin_aviso(EMISORES, [a for a in recibidos(AVISADOS) if a.enlace]) == []
    # Los que llegan sin liga a quien no abre su pantalla: con ella a los casos de dos permisos, en
    # más de una obra, y sin ella a los de un solo permiso, que no la abren.
    con_liga = [a for a in recibidos(ABREN_LO_QUE_LIGAN) if a.enlace]
    assert sin_aviso(LLEGAN_SIN_LIGA, con_liga) == []
    assert len({a.obra_id for a in con_liga}) > 1
    assert sin_aviso(LLEGAN_SIN_LIGA, [a for a in recibidos(CASOS) if not a.enlace]) == []


def test_juntos_los_casos_ven_todo_el_menu_y_todas_las_clases_de_pendientes(client, mundo):
    """El control positivo de las de arriba: que no pasen porque nadie ve nada."""
    vistas = set().union(*(mundo.en_el_menu(client, caso) for caso in CASOS))
    clases = {p.que for caso in CASOS for p in pendientes.de(mundo.usuarios[caso])}

    assert len(mundo.universo) > 20
    # Apagado el cobro al cliente, sus ligas no están en el universo: ni las de su grupo ni el
    # programa de entregas.
    de_cobro = {("Cobro al cliente", "Contratos"), ("Programa", "Programa de entregas")}
    apagado = set() if mundo.cobro_al_cliente else {"Cobro al cliente"}
    assert {liga.grupo for liga in mundo.universo} == set(GRUPOS) - apagado
    assert {(liga.grupo, liga.texto) for liga in mundo.universo} & de_cobro == (
        de_cobro if mundo.cobro_al_cliente else set()
    )
    assert vistas == {liga.url for liga in mundo.universo}
    assert "Borrador sin enviar" in mundo.clases
    # Los del administrador: los recibe el caso del administrador que publica.
    assert {
        "Unidad nueva por revisar",
        "Corrección de factor por autorizar",
        "Nombre nuevo por revisar",
        "Proveedor por validar",
    } <= mundo.clases
    assert clases == mundo.clases


def test_las_ligas_de_general_salen_si_se_abren_en_alguna_obra_aunque_no_en_esta(client, mundo):
    """Con los permisos del caso solo en otra obra, desde la casa de esta: cada liga de General
    está en el `#menu` si y solo si su pantalla responde 200; y, juntos, los casos las ven
    todas."""
    generales = [liga for liga in mundo.universo if liga.grupo == "General"]
    fallas, vistas = [], set()
    for caso, usuario in mundo.en_otra.items():
        client.force_login(usuario)
        casa = client.get(mundo.casa)
        assert casa.status_code == 200
        en_el_menu = set(_ligas(elemento(casa.text, "#menu")))
        for liga in generales:
            codigo = client.get(liga.url).status_code
            if (liga.url in en_el_menu) != (codigo == 200):
                ofrece = "la ofrece" if liga.url in en_el_menu else "no la ofrece"
                fallas.append(
                    f"{liga} con {_nombre(caso)} en otra obra: el menú {ofrece} y responde {codigo}"
                )
            if liga.url in en_el_menu:
                vistas.add(liga.url)

    assert fallas == []
    assert generales
    assert vistas == {liga.url for liga in generales}


# Los atajos de la navegación inferior: con cada permiso de su tabla y «ver requisiciones»
# (cuyas ligas van primero en el menú), los atajos esperados y no los primeros del menú.
ATAJOS_ESPERADOS = {
    Accion.EDITAR_ALMACEN: ["compras:recepciones", "almacen:salidas"],
    Accion.EDITAR_REQUISICIONES: ["compras:requisiciones", "compras:bolsa"],
    Accion.EDITAR_PEDIDOS: ["compras:cotizaciones", "compras:pedidos"],
    Accion.AUTORIZAR_PEDIDOS: ["compras:pedidos", "compras:requisiciones"],
    Accion.AUTORIZAR_AJUSTES: ["almacen:ajustes", "compras:requisiciones"],
    Accion.CAPTURAR_AVANCE: ["avance:obra", "compras:requisiciones"],
    Accion.CAPTURAR_NOMINA: ["nomina:semanal", "compras:requisiciones"],
}


def test_cada_ruta_de_los_atajos_es_una_liga_del_menu():
    del_menu = {fila.ruta for fila in navegacion.MENU_DE_LA_OBRA}
    de_los_atajos = {ruta for _, rutas in navegacion.ATAJOS for ruta in rutas}

    assert de_los_atajos
    assert de_los_atajos <= del_menu


# Los atajos no cambian con el interruptor: solo con el cobro apagado (`corre`).
@pytest.mark.parametrize("accion", [a for a, _ in navegacion.ATAJOS], ids=str)
def test_cada_permiso_de_los_atajos_le_da_a_su_rol_sus_atajos(client, mundo, accion):
    usuario = _con_rol(
        mundo.admin, f"atajos-{accion}", accion, Accion.VER_REQUISICIONES, obra=mundo.obra
    )
    client.force_login(usuario)
    casa = client.get(mundo.casa)
    universo = {liga.url for liga in mundo.universo}

    atajos = [u for u in _ligas(elemento(casa.text, "[data-navegacion-inferior]")) if u in universo]

    assert atajos == [reverse(r, args=[mundo.obra.pk]) for r in ATAJOS_ESPERADOS[accion]]


# Los casos que corren con el cobro encendido, escritos a mano: cada permiso de
# `_PERMISOS_CON_EL_COBRO` (los del cobro al cliente, también «preparar estimaciones», que solo
# no abre ninguna pantalla, y «ver el programa»), solo y con «ver costos», el administrador y el
# de todos los permisos.
_PERMISOS_CON_EL_COBRO_A_MANO = [
    "estimaciones.ver",
    "estimaciones.preparar",
    "entregas.editar",
    "programa.ver",
]
ENCENDIDO_CORREN = {
    *[(permiso,) for permiso in _PERMISOS_CON_EL_COBRO_A_MANO],
    *[(permiso, "costos.ver") for permiso in _PERMISOS_CON_EL_COBRO_A_MANO],
    (ADMINISTRADOR,),
    CON_TODO,
}
_POR_CASO = [
    "test_el_menu_ofrece_una_liga_si_y_solo_si_su_pantalla_abre",
    "test_la_casa_de_la_obra_muestra_los_modulos_del_menu",
    "test_cada_pendiente_abre_su_pantalla",
    "test_cada_aviso_con_liga_abre_su_pantalla",
]
_CONTROLES = [
    "test_juntos_los_casos_reciben_con_liga_el_aviso_de_cada_emisor",
    "test_juntos_los_casos_ven_todo_el_menu_y_todas_las_clases_de_pendientes",
    "test_las_ligas_de_general_salen_si_se_abren_en_alguna_obra_aunque_no_en_esta",
]


@pytest.mark.parametrize("prueba", _POR_CASO)
def test_con_el_cobro_encendido_corren_los_casos_que_el_interruptor_cambia(prueba):
    """Vigila `corre`, que decide qué quita `config/tests/conftest.py`: no pide `mundo`."""
    assert prueba in globals()
    encendido = {c for c in [*AVISADOS, CON_TODO] if corre(prueba, {"mundo": True, "caso": c})}

    assert encendido == ENCENDIDO_CORREN
    assert set(CON_EL_COBRO) == ENCENDIDO_CORREN


@pytest.mark.parametrize("prueba", _POR_CASO)
def test_con_el_cobro_apagado_corren_todos_los_casos_menos_el_de_todos_los_permisos(prueba):
    apagado = {c for c in [*AVISADOS, CON_TODO] if corre(prueba, {"mundo": False, "caso": c})}

    assert apagado == set(AVISADOS)


def test_los_controles_corren_en_los_dos_estados_y_los_atajos_solo_apagado():
    assert _DE_LOS_ATAJOS in globals()
    for control in _CONTROLES:
        assert control in globals()
        assert corre(control, {"mundo": True})
        assert corre(control, {"mundo": False})
    accion = navegacion.ATAJOS[0][0]
    assert corre(_DE_LOS_ATAJOS, {"mundo": False, "accion": accion})
    assert not corre(_DE_LOS_ATAJOS, {"mundo": True, "accion": accion})
