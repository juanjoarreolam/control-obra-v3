"""La prueba genérica de la spec #300 (9A): el menú y la barra dicen la obra de la pantalla.

Quien tiene todos los permisos de rol en Arboleda (B) y en Real de Minas (A), y en ninguna otra,
sigue desde la casa de B las ligas internas del contenido (`#contenido`) de cada pantalla: solo
GET, sin query string y cada URL una vez. Primero abre la casa de A, como control de que abre;
antes de cada pantalla escribe A en la sesión, como si la hubiera abierto. Lo que no es HTML (PDF,
Excel) no se revisa, ni una hoja de impresión (`SIN_MENU`), que no se pinta con `base.html`.

- En cada pantalla cuya vista pone `obra` en su contexto, `#menu` y la barra dicen esa obra.
- Cada ruta de `_REGISTROS` que se visita dice B.
- **El control positivo:** cada ruta de `_REGISTROS` aparece en el recorrido, como pantalla
  visitada o como `action` de un formulario de una pantalla visitada (así entran las que son
  solo POST); y se visitan las dos rutas del comparativo, que dicen B. Si una ruta no se
  alcanza, se agrega al mundo el dato que falta, no la URL a mano.

Fuera del control quedan las rutas que solo abre el administrador (`SOLO_DEL_ADMINISTRADOR`). La
prueba lee `_REGISTROS` solo para el control: el 9B solo tiene que quitarlo.

**La liga de cada pantalla (spec #819).** Con las ligas de los módulos del menú de B, tomadas una
vez de su casa por su dirección (que lleva la obra): en cada pantalla cuyas migas (`[data-migas]`)
ligan a una de ellas, la marcada en `#menu` es la de su propia dirección si la pantalla es una
liga; si no, la última de esas ligas que nombran sus migas. Es la única marcada, y su módulo (y su
submenú) sale abierto. Una pantalla que pinta el menú de otra obra no trae esa liga y sale roja:
se arregla poniendo su obra (receta, paso 6), no en las excepciones (`SIN_LIGA_PROPIA`). Las
pantallas con menú y sin migas son las de `SIN_MIGAS`: una que pierde su marca no se salta en
silencio. Aparte, cada ruta que una liga lista como suya (`tambien`) existe, no es la de otra liga
y está en una sola.

Los datos se arman una sola vez para todo el archivo, el martes 20/10/2026 (como en
`programa/tests/conftest.py`: la semana pasada es la del 12/10), dentro de una transacción que se
deshace al final.
"""

import datetime
import re
from collections import deque
from dataclasses import dataclass, field
from decimal import Decimal as D
from html import unescape
from urllib.parse import urlsplit

import pytest
import time_machine
from django.db import transaction
from django.test import Client, override_settings
from django.test.utils import ContextList
from django.urls import Resolver404, URLResolver, get_resolver, resolve, reverse

import archivos
from almacen import conteos, salidas, traspasos
from almacen.models import Salida, Traspaso
from archivos.memoria import EnMemoria
from avance import saldo_inicial
from cobro import borradores
from cobro import contratos as contratos_con_el_cliente
from cobro.tests.utiles import a_mano, emitir, ligado
from cobro.tests.utiles import contrato as contrato_con_el_cliente
from compras import bolsa, empresas, requisiciones
from compras.models import EstadoDePedido, Pedido
from compras.tests.utiles import arboleda
from config import navegacion
from config.tests.menu import abierto, destinos_marcados
from config.tests.utiles import (
    HOY,
    compra_previa_de_cemento,
    contrato_por_autorizar,
    control_de_obra,
    de_todo,
    recepcion_con_foto,
)
from cuentas.acciones import ACCIONES_DE_ROL
from cuentas.models import Rol
from obras.asignaciones import asignar_rol
from obras.models import Obra
from obras.tests.utiles import asignar, crear_administrador, crear_obra, crear_usuario
from presupuesto import partidas, vigente
from presupuesto.models import Insumo
from presupuesto.tests.utiles import de_otro_archivo, publicar_sintetico, renglon_de_opus
from programa import actividades
from programa.reglas import Cambio
from subcontratos import contratos as subcontratos
from subcontratos import estimaciones as estimaciones_de_subcontrato
from subcontratos.tests.utiles import contratista, empresa, en_lotes
from tests.elementos import elemento, elementos
from tests.fotos_de_avance import capturar_con_foto

pytestmark = pytest.mark.django_db

_HREF = re.compile(r'href="([^"]+)"')
_ACTION = re.compile(r'action="([^"]+)"')
_HASHER_RAPIDO = ["django.contrib.auth.hashers.MD5PasswordHasher"]
# Las rutas de `_REGISTROS` que solo abre el administrador (editar la obra, cambiar el nivel de
# lotificación, cambiar los firmantes): no se alcanzan con permisos de rol, y un administrador ve
# los presupuestos y los firmantes de todas las obras, así que su recorrido saldría de las dos.
SOLO_DEL_ADMINISTRADOR = {"obras:editar", "presupuesto:lotificacion", "cobro:firmantes"}
_MARTES = datetime.date(2026, 10, 20)
_DEL_12 = datetime.date(2026, 10, 12)  # el lunes de la semana pasada
COMPARATIVOS = {"compras:comparativo_de_insumo", "compras:comparativo_de_articulo"}
# Las hojas de impresión: páginas propias, sin `base.html`, así que sin menú ni barra que revisar.
SIN_MENU = {"presupuesto:explosion_impresa", "presupuesto:explosion_de_la_obra_impresa"}
# Las pantallas cuyas migas nombran una liga del menú y que no la marcan, a propósito: su liga
# depende del registro. El conteo físico vuelve a «Ajustes y conteos» y el inventario inicial a
# «Existencias»; el lote del presupuesto, a su presupuesto dentro del submenú «Ver presupuesto».
# «Agregar al conteo» tampoco marca la suya, pero no va aquí: sus migas solo llevan a su conteo,
# no a una liga del menú, así que la guarda no la revisa (la vigila su prueba por pantalla en
# `test_la_liga_de_cada_registro.py`), y el recorrido no la alcanza: su conteo ya se envió.
SIN_LIGA_PROPIA = {"almacen:conteo", "presupuesto:lote"}
# Las pantallas con menú y sin migas: los pasos de «Agregar por partida» y «Agregar por insumo»,
# que llevan su encabezado de pasos con la vuelta a la requisición. Marcan «Requisiciones» por su
# `tambien`, y lo vigila su prueba por pantalla.
SIN_MIGAS = {"compras:agregar", "compras:agregar_por_insumo"}


@dataclass
class Pantalla:
    url: str
    ruta: str
    html: str | None  # None si no es HTML o no respondió 200
    de_la_vista: Obra | None  # la `obra` que la vista puso en su contexto
    con_menu: bool = True  # se pintó con `base.html`; una hoja de impresión, no


@dataclass
class Recorrido:
    b: Obra
    a: Obra
    pantallas: dict[str, Pantalla] = field(default_factory=dict)  # por URL
    acciones: set[str] = field(default_factory=set)  # rutas de los `action` de los formularios


@pytest.fixture(scope="module")
def recorrido(django_db_setup, django_db_blocker):
    memoria = EnMemoria()
    with django_db_blocker.unblock():
        anterior = archivos.usar(memoria)
        try:
            with (
                override_settings(PASSWORD_HASHERS=_HASHER_RAPIDO),
                _el_dia(_MARTES),
                transaction.atomic(),
            ):
                yield _recorrer(*_armar(memoria))
                transaction.set_rollback(True)
        finally:
            archivos.usar(anterior)


def _el_dia(dia: datetime.date):
    """Hoy es `dia` a las 9 h en México."""
    instante = datetime.datetime.combine(dia, datetime.time(15), tzinfo=datetime.UTC)
    return time_machine.travel(instante, tick=False)


def _armar(memoria):
    admin = crear_administrador()
    g = arboleda()
    _antes_del_avance(g)
    robledo = empresas.dar_de_alta(admin, "Constructora Robledo", clave="CA", rfc="CAA010101AB1")
    almacenista = crear_usuario("almacenista")
    asignar(almacenista, "almacenista", g.obra)
    contabilidad = crear_usuario("contabilidad")
    asignar(contabilidad, "contabilidad", g.obra)
    alameda = de_todo(g, robledo, almacenista, contabilidad, memoria)
    real_de_minas = crear_obra("Real de Minas")

    # En las dos obras, y solo en ellas: las otras de `de_todo` no se ven.
    con_todo = crear_usuario("todo-en-las-dos")
    rol = Rol.objects.create(nombre="Todo", permisos=[str(p) for p in ACCIONES_DE_ROL])
    for obra in (g.obra, real_de_minas):
        asignar_rol(admin, con_todo, rol, obra)
    _compras_y_almacen(g, con_todo, almacenista, alameda, memoria)
    del_cliente = _cobro(g)
    _subcontratos(g, con_todo, memoria)
    # Ya con avance de la Cimentación: el borrador la propone, con sus fotos.
    borradores.crear(control_de_obra(g), del_cliente)
    return con_todo, g.obra, real_de_minas


def _antes_del_avance(g):
    """Un presupuesto sin lotes junto al de Arboleda; lo no cumplido la semana pasada en los
    dos, que el programa sugiere reprogramar; y el saldo inicial de avance, que solo se abre en
    una obra sin avance."""
    control = control_de_obra(g)
    urbanizacion = publicar_sintetico(
        g.obra, de_otro_archivo(), nivel_de_lotificacion=None
    ).presupuesto
    partidas.elegir(control, urbanizacion, [renglon_de_opus(urbanizacion, i) for i in (10, 20)])
    edificio = vigente.partidas(urbanizacion)[0]
    actividades.guardar(
        g.residente,
        g.obra,
        [Cambio(g.muros(3), g.muros(3).lote, _DEL_12, 50), Cambio(edificio, None, _DEL_12, 25)],
        hoy=_DEL_12 - datetime.timedelta(days=6),
    )
    saldo_inicial.abrir(control, g.obra)
    saldo_inicial.guardar(g.presupuesto, g.muros(1).lote, {g.muros(1).pk: 25})
    saldo_inicial.cerrar(control, g.obra)


def _compras_y_almacen(g, con_todo, almacenista, alameda, memoria):
    """Lo que `de_todo` no deja en Arboleda: un artículo de la bolsa, un borrador de requisición
    de quien recorre, una compra previa, una recepción, una salida, un conteo enviado y un
    traspaso por recibir."""
    bolsa.pedir(g.residente, g.obra, "Guantes de carnaza", "par", D("12"))
    requisiciones.crear(con_todo, g.obra)
    compra_previa_de_cemento(g)

    emitido = Pedido.objects.filter(obra=g.obra, estado=EstadoDePedido.EMITIDO).first()
    recepcion_con_foto(memoria, almacenista, emitido)
    salidas.registrar(almacenista, g.insumo("MAT-CEM"), g.muros(1), D("1"), recibe="Juan Pérez")

    conteo = conteos.crear(almacenista, g.obra)
    conteos.contar(
        conteo.creado_por, conteos.agregar(conteo.creado_por, conteo, g.insumo("MAT-ARE")), D("1")
    )
    conteos.terminar(almacenista, conteo)

    # El traspaso de `de_todo` llega a Alameda y Alameda le regresa a Arboleda una parte.
    ida = Traspaso.objects.get(origen=g.obra, destino=alameda)
    traspasos.recibir(almacenista, ida, {r: r.enviada for r in ida.renglones.all()})
    arena = Insumo.objects.get(obra=alameda, clave="MAT-ARE")
    traspasos.enviar(almacenista, alameda, g.obra, [traspasos.PorEnviar(arena, D("0.5"))])


def _subcontratos(g, con_todo, memoria):
    """Un contrato con contratista en cada estado: el borrador de quien recorre (con anticipo),
    uno por autorizar, uno con un cambio por autorizar, uno con su estimación por autorizar y
    uno con su estimación autorizada y el borrador de la siguiente, con avance, una deducción y
    una devolución de lo que retuvo la autorizada. Los dos estimados llevan retención: sin ella,
    el borrador no ofrece sobrescribirla ni devolverla."""
    control = control_de_obra(g)
    borrador = subcontratos.dar_de_alta(
        con_todo,
        g.obra,
        tipo="destajo",
        contratista=contratista(),
        empresa=empresa(),
        dias_de_credito=0,
        iva=D("16"),
        retenciones=[subcontratos.RetencionDelAlta(subcontratos.RETENCION, D("5"))],
    )
    muros = next(p for p in vigente.posiciones(g.presupuesto) if p.nombre == "Muros")
    subcontratos.editar(
        borrador.creado_por,
        borrador,
        subcontratos.Entra(muros.clave, en_lotes(muros, 3), D("1500")),
        subcontratos.Anticipo(D("500"), HOY),
    )
    contrato_por_autorizar(g, control, edificios=(1,))
    con_cambio = contrato_por_autorizar(g, control, edificios=(2,))
    subcontratos.autorizar(g.direccion, con_cambio)
    subcontratos.proponer_cambio(
        control,
        con_cambio,
        "Sube la retención",
        subcontratos.RetencionNueva("Fondo de garantía", D("5")),
    )
    # Un destajo se estima por semana terminada: lo estimado se autorizó y capturó antes, y el
    # borrador siguiente es el de la semana del 12/10, con lo capturado el 14.
    martes_13, martes_6, miercoles_14 = (_DEL_12 + datetime.timedelta(days=d) for d in (1, -6, 2))
    for edificios, dia in (((1,), martes_13), ((2, 3), martes_6)):
        with _el_dia(dia):
            elegido = contrato_por_autorizar(
                g, control, posicion="Cimentación", edificios=edificios, retencion=D("5")
            )
            subcontratos.autorizar(g.direccion, elegido)
            capturar_con_foto(memoria, g.residente, g.obra, [g.cimentacion(edificios[0])], 100)
        estimaciones_de_subcontrato.cambiar_periodo(
            elegido.creado_por, elegido, inicio=dia, fin=dia
        )
        enviada = estimaciones_de_subcontrato.enviar(control, elegido)
        if len(edificios) > 1:
            estimaciones_de_subcontrato.autorizar(g.direccion, enviada)
            with _el_dia(miercoles_14):
                capturar_con_foto(memoria, g.residente, g.obra, [g.cimentacion(edificios[1])], 100)
            estimaciones_de_subcontrato.agregar_deduccion(
                elegido.creado_por, elegido, texto="Limpieza", monto=D("100")
            )
            estimaciones_de_subcontrato.agregar_devolucion(
                elegido.creado_por, elegido, elegido.retenciones.get(), monto=D("10")
            )


def _cobro(g):
    """Un contrato con el cliente, con todos los lotes, un concepto a mano y otro que cuenta por
    edificio (la Cimentación), y una estimación emitida, de lo a mano."""
    control = control_de_obra(g)
    elegido = contrato_con_el_cliente(g.obra, quien=control)
    contratos_con_el_cliente.agregar_lotes(elegido, vigente.lotes(g.presupuesto))
    cimentacion = next(p for p in vigente.posiciones(g.presupuesto) if p.nombre == "Cimentación")
    ligado(elegido, control, "edificio", [cimentacion])
    banqueta = a_mano(elegido, control)
    emitida = borradores.crear(control, elegido)
    borradores.a_mano(emitida, banqueta, volumen=D("1"), renglones=[("Calle Pino", D("1"))])
    emitir(emitida, control)
    return elegido


def _recorrer(usuario, b, a) -> Recorrido:
    cliente = Client()
    cliente.force_login(usuario)
    # Control: la casa de A abre y deja la sesión en A, en la llave que luego se escribe a mano.
    # Antes de cada pantalla la sesión se deja en A sin pedirla.
    assert cliente.get(reverse("obras:obra", args=[a.pk])).status_code == 200
    assert cliente.session.get(navegacion._EN_SESION) == a.pk
    hecho = Recorrido(b, a)
    por_ver = deque([reverse("obras:obra", args=[b.pk])])
    while por_ver:
        url = por_ver.popleft()
        if url in hecho.pantallas:
            continue
        sesion = cliente.session
        sesion[navegacion._EN_SESION] = a.pk
        sesion.save()
        respuesta = cliente.get(url)
        es_html = respuesta.get("Content-Type", "").startswith("text/html")
        html = respuesta.text if respuesta.status_code == 200 and es_html else None
        con_menu = any(t.name == "base.html" for t in respuesta.templates)
        hecho.pantallas[url] = Pantalla(url, _ruta(url), html, _de_la_vista(respuesta), con_menu)
        contenido = elementos(html or "", "#contenido")
        if len(contenido) != 1:
            continue
        for liga in _HREF.findall(contenido[0]):
            if (siguiente := _interna(liga)) and siguiente not in hecho.pantallas:
                por_ver.append(siguiente)
        for accion in _ACTION.findall(contenido[0]):
            if siguiente := _interna(accion):
                hecho.acciones.add(_ruta(siguiente))
    return hecho


def _interna(liga: str) -> str | None:
    partes = urlsplit(unescape(liga))
    if partes.scheme or partes.netloc or not partes.path.startswith("/"):
        return None
    return partes.path if _ruta(partes.path) else None


def _ruta(url: str) -> str | None:
    try:
        return resolve(url).view_name
    except Resolver404:
        return None


def _de_la_vista(respuesta) -> Obra | None:
    """La `obra` del contexto de la vista: el de la primera plantilla que se pintó (las que
    incluye pueden tener otra `obra`, de un `for`)."""
    contexto = respuesta.context
    if isinstance(contexto, ContextList):
        contexto = contexto[0] if contexto else None
    obra = contexto.get("obra") if contexto is not None else None
    return obra if isinstance(obra, Obra) else None


def _dice(pantalla: Pantalla, obra: Obra) -> list[str]:
    """Las fallas: el menú o la barra no dicen `obra`, o dicen otra."""
    otras = Obra.objects.exclude(pk=obra.pk)
    lugares = {
        "el menú": elemento(elemento(pantalla.html, "#menu"), "[data-obra-del-menu]"),
        "la barra": elemento(pantalla.html, "[data-obra-de-la-barra]"),
    }
    return [
        f"{pantalla.url} ({pantalla.ruta}): {lugar} no dice «{obra.nombre}»"
        for lugar, html in lugares.items()
        if obra.nombre not in html or any(o.nombre in html for o in otras)
    ]


def test_cada_pantalla_con_su_obra_la_dice_en_el_menu_y_la_barra(recorrido):
    revisadas = [p for p in recorrido.pantallas.values() if p.html and p.de_la_vista and p.con_menu]
    fallas = [falla for p in revisadas for falla in _dice(p, p.de_la_vista)]

    assert not fallas, "\n".join(fallas)
    assert len(revisadas) > 20  # control: el recorrido sí abrió pantallas con su obra
    # Control de lo que se deja fuera: solo las hojas de impresión, que no tienen menú ni barra.
    sin_menu = {p.ruta for p in recorrido.pantallas.values() if p.html and not p.con_menu}
    assert sin_menu == SIN_MENU, sorted(sin_menu ^ SIN_MENU)


def test_cada_pantalla_del_respaldo_dice_arboleda(recorrido):
    revisadas = [
        p for p in recorrido.pantallas.values() if p.html and p.ruta in navegacion._REGISTROS
    ]
    fallas = [falla for p in revisadas for falla in _dice(p, recorrido.b)]

    assert not fallas, "\n".join(fallas)
    assert revisadas  # control: el recorrido sí abrió pantallas de `_REGISTROS`


def test_el_recorrido_alcanza_cada_ruta_del_respaldo_y_los_comparativos(recorrido):
    alcanzadas = {p.ruta for p in recorrido.pantallas.values() if p.html} | recorrido.acciones
    faltan = sorted(set(navegacion._REGISTROS) - SOLO_DEL_ADMINISTRADOR - alcanzadas)
    assert not faltan, f"El recorrido no alcanza: {faltan}"

    comparativos = [p for p in recorrido.pantallas.values() if p.ruta in COMPARATIVOS and p.html]
    assert {p.ruta for p in comparativos} == COMPARATIVOS
    fallas = [falla for p in comparativos for falla in _dice(p, recorrido.b)]
    assert not fallas, "\n".join(fallas)


# La liga de cada pantalla (spec #819).


def _ligas_del_menu(html: str) -> dict[str, str]:
    """Las ligas de los módulos de la obra en el `#menu` de `html`: por su dirección, el título
    de su módulo."""
    menu = elemento(html, "#menu")
    return {
        unescape(url): titulo
        for titulo in navegacion.GRUPOS_DE_LA_OBRA
        for modulo in elementos(menu, f'[data-modulo="{titulo}"]')
        for url in _HREF.findall(modulo)
    }


def _migas(pantalla: Pantalla) -> list[str]:
    """Las migas de la pantalla, por su marca (`[data-migas]`): ninguna si no las trae."""
    return elementos(elemento(pantalla.html, "#contenido"), "[data-migas]")


def _la_que_toca(pantalla: Pantalla, migas: list[str], ligas: dict[str, str]) -> str | None:
    """La dirección de la liga que la pantalla debe marcar: la suya, si es una liga; si no, la
    última liga que nombran sus `migas`. None si sus migas no ligan a ninguna. Una miga nombra la
    liga de su ruta, lleve o no consulta (`?semana=…` en las del cumplimiento)."""
    nombradas = [
        ruta
        for de_la_pantalla in migas
        for url in _HREF.findall(de_la_pantalla)
        if (ruta := urlsplit(unescape(url)).path) in ligas
    ]
    if not nombradas:
        return None
    return pantalla.url if pantalla.url in ligas else nombradas[-1]


def _fallas_de_la_marca(pantalla: Pantalla, la_que_toca: str, ligas: dict[str, str]) -> list[str]:
    """Las fallas: el menú no marca solo esa liga, o no abre su módulo o su submenú."""
    menu = elemento(pantalla.html, "#menu")
    donde = f"{pantalla.url} ({pantalla.ruta})"
    marcadas = destinos_marcados(menu)
    if marcadas != [la_que_toca]:
        return [f"{donde}: marca {marcadas}, no {la_que_toca} (de «{ligas[la_que_toca]}»)"]
    modulo = elemento(menu, f'[data-modulo="{ligas[la_que_toca]}"]')
    plegables = [modulo] + [
        submenu
        for submenu in elementos(modulo, "[data-submenu]")
        if f'href="{la_que_toca}"' in submenu
    ]
    return [
        f"{donde}: «{ligas[la_que_toca]}» sale plegado"
        for plegable in plegables
        if plegable.startswith("<details") and not abierto(plegable)
    ]


def test_cada_pantalla_cuyas_migas_ligan_al_menu_marca_su_liga(recorrido):
    casa = reverse("obras:obra", args=[recorrido.b.pk])
    ligas = _ligas_del_menu(recorrido.pantallas[casa].html)
    revisadas, fallas, exceptuadas, sin_migas = [], [], set(), set()
    for pantalla in recorrido.pantallas.values():
        if not (pantalla.html and pantalla.con_menu):
            continue
        if not (migas := _migas(pantalla)):
            sin_migas.add(pantalla.ruta)
            continue
        if (la_que_toca := _la_que_toca(pantalla, migas, ligas)) is None:
            continue
        if pantalla.ruta in SIN_LIGA_PROPIA:
            exceptuadas.add(pantalla.ruta)
            continue
        revisadas.append(pantalla.url)
        fallas += _fallas_de_la_marca(pantalla, la_que_toca, ligas)

    assert not fallas, "\n".join(fallas)
    # Control: se revisaron las pantallas de los registros, y no la casa ni Pendientes, cuyas
    # migas no ligan a ninguna liga del menú.
    assert len(revisadas) > 20
    a_alameda = Traspaso.objects.get(origen=recorrido.b, destino__nombre="Alameda")
    pedido = Pedido.objects.filter(obra=recorrido.b, estado=EstadoDePedido.EMITIDO).first()
    # Y las ligas cuyas migas nombran otra: marcan la suya.
    for registro in (
        reverse("compras:previas", args=[recorrido.b.pk]),
        reverse("almacen:ajustes", args=[recorrido.b.pk]),
        reverse("programa:suministros", args=[recorrido.b.pk]),
        reverse("programa:cumplimiento", args=[recorrido.b.pk]),
        reverse("compras:pedido", args=[pedido.pk]),
        reverse("compras:recepcion", args=[pedido.recepciones.get().pk]),
        reverse("almacen:salida", args=[Salida.objects.get(insumo__obra=recorrido.b).pk]),
        reverse("almacen:traspaso", args=[a_alameda.pk]),
    ):
        assert registro in revisadas, registro
    # Y las que nombran su liga con consulta (`?semana=…`): se revisan igual.
    con_consulta = {"programa:cumplimiento_del_presupuesto", "programa:cumplimiento_del_lote"}
    assert con_consulta <= {recorrido.pantallas[url].ruta for url in revisadas}
    assert casa in recorrido.pantallas and casa not in revisadas
    assert reverse("inicio") not in revisadas
    # Control de las excepciones: cada una se visitó y sus migas sí nombran una liga.
    assert exceptuadas == SIN_LIGA_PROPIA, sorted(exceptuadas ^ SIN_LIGA_PROPIA)
    # Control de lo que se salta por no traer migas: una pantalla cuyas migas pierden su marca
    # (`data-migas`) sale aquí, en vez de dejar de revisarse.
    assert sin_migas == SIN_MIGAS, sorted(sin_migas ^ SIN_MIGAS)


@pytest.fixture
def listas(client, settings) -> list[tuple[str, str, tuple[str, ...]]]:
    """Cada liga con su ruta y las rutas que lista como suyas (`tambien`): las del menú de la obra
    y las de «General», de sus tablas; las que `contexto` arma a mano (Pendientes, Avisos y las de
    Administración, como «Firmantes»), del menú del administrador con el cobro encendido."""
    settings.COBRO_AL_CLIENTE = True
    client.force_login(crear_administrador("admin-de-las-listas"))
    respuesta = client.get(reverse("compras:empresas"))
    de_las_tablas = [
        (fila.texto, fila.ruta, fila.tambien) for fila in navegacion.MENU_DE_LA_OBRA
    ] + [(liga.texto, liga.ruta, liga.tambien) for liga in navegacion.MENU_GENERAL]
    a_mano = [
        (ir.texto, resolve(ir.url).view_name, ir.tambien)
        for grupo in respuesta.context["nav_grupos"]
        if grupo.titulo not in navegacion.GRUPOS_DE_LA_OBRA
        for ir in grupo.destinos
    ]
    return list(dict.fromkeys(de_las_tablas + a_mano))


def _rutas(patrones=None, espacio: str = "") -> set[str]:
    """El nombre de cada ruta de la app, con su espacio (`compras:pedido`)."""
    patrones = get_resolver().url_patterns if patrones is None else patrones
    nombres = set()
    for patron in patrones:
        if isinstance(patron, URLResolver):
            nombres |= _rutas(
                patron.url_patterns,
                f"{espacio}{patron.namespace}:" if patron.namespace else espacio,
            )
        elif patron.name:
            nombres.add(f"{espacio}{patron.name}")
    return nombres


def _mal_listadas(listas: list[tuple[str, str, tuple[str, ...]]]) -> list[str]:
    """Las fallas: una ruta que no existe, que es la de una liga (`tambien` gana a la dirección:
    le quitaría la marca a esa lista) o que está en más de una liga."""
    existen = _rutas()
    es_la_liga = {de_la_liga: liga for liga, de_la_liga, _ in listas}
    de_quien: dict[str, list[str]] = {}
    fallas = []
    for liga, _, rutas in listas:
        for ruta in rutas:
            if ruta not in existen:
                fallas.append(f"«{liga}» lista {ruta}, que no existe")
            if ruta in es_la_liga:
                fallas.append(f"«{liga}» lista {ruta}, que es la liga «{es_la_liga[ruta]}»")
            de_quien.setdefault(ruta, []).append(liga)
    return fallas + [
        f"{ruta} está en {' y '.join(sorted(ligas))}"
        for ruta, ligas in de_quien.items()
        if len(ligas) > 1
    ]


def test_cada_ruta_que_una_liga_lista_existe_y_esta_en_una_sola(listas):
    assert not _mal_listadas(listas)
    # Control: se leyó Administración, con el `tambien` de «Firmantes».
    firmantes = ("Firmantes", "cobro:todos_los_firmantes", navegacion.TAMBIEN_DE_FIRMANTES)
    assert firmantes in listas
    # Control: las 59 rutas de la tabla de la spec, la firma de autorización de una obra (spec
    # #28) y la empresa y los días de crédito de un contrato con contratista (spec #35); «Ligar
    # facturas al pedido» (spec #129) salió de «Pedidos» con el ticket #161 y es de «Facturas», de
    # General: su dirección lleva a la pestaña «Pedidos por facturar» y en ella se pinta el
    # rechazo de ligar (`compras/tests/test_ligar_desde_la_barra.py`). Una ruta que entra o sale
    # cambia la cuenta; la que entra lleva su prueba por pantalla
    # (`test_la_liga_de_cada_registro.py`) si sus migas no nombran la liga y la guarda del
    # recorrido no la alcanza.
    assert sum(len(rutas) for _, _, rutas in listas) == 62


def test_una_ruta_mal_escrita_de_otra_liga_o_en_dos_ligas_sale_en_las_fallas(listas):
    def con(liga: str, ruta: str):
        return [
            (texto, de_la_liga, (*rutas, ruta) if texto == liga else rutas)
            for texto, de_la_liga, rutas in listas
        ]

    assert _mal_listadas(con("Salidas", "almacen:salidaz")) == [
        "«Salidas» lista almacen:salidaz, que no existe"
    ]
    assert _mal_listadas(con("Cotizaciones", "compras:pedido")) == [
        "compras:pedido está en Cotizaciones y Pedidos"
    ]
    # La ruta de la liga de otra lista: «Salidas» dejaría de marcarse en su propia lista.
    assert _mal_listadas(con("Traspasos", "almacen:salidas")) == [
        "«Traspasos» lista almacen:salidas, que es la liga «Salidas»"
    ]
    # «Pedidos», del menú de la obra, con la de una liga de General.
    assert _mal_listadas(con("Pedidos", "compras:proveedores")) == [
        "«Pedidos» lista compras:proveedores, que es la liga «Proveedores»"
    ]
    # También la de una liga que `contexto` arma a mano, en Administración.
    assert _mal_listadas(con("Firmantes", "cuentas:usuarios")) == [
        "«Firmantes» lista cuentas:usuarios, que es la liga «Usuarios»"
    ]
