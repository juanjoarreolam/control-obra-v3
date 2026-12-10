"""Con el interruptor «Cobro al cliente» apagado (#487), la lista de roles y el historial de
cambios dicen lo mismo que el editor (#564): sin el grupo «Cobro al cliente» ni sus permisos, con
«Programa» por nombre y la cuenta de lo que el editor ofrece. Encendido, quedan como siempre.

Los datos: «Cobro y más» trae dos permisos del cobro («ver estimaciones» y «editar entregas») y
tres de otros grupos. Si la lista solo cambiara el nombre del grupo del programa, seguiría diciendo
«ver, editar» por «editar entregas»; si contara todo, diría 5 y no 3. «Editar entregas» es el
único del cobro que vive en un grupo que no desaparece: el historial tampoco lo lista apagado.
"""

import ast
import re
from pathlib import Path

import pytest
from django.urls import reverse

from cuentas.acciones import ACCIONES_DE_ROL, SIN_EL_COBRO_NO_SE_OFRECEN, Accion
from cuentas.models import Cambio, Rol
from cuentas.tests.test_editor_de_roles import _encabezado, _lo_que_manda_el_navegador, _marcados
from cuentas.tests.test_editor_de_roles_con_el_cobro_apagado import _ofrecidos
from tests.elementos import elemento, elementos, texto

pytestmark = pytest.mark.django_db

COBRO_Y_MAS = ["estimaciones.ver", "entregas.editar", "programa.ver", "pagos.ver", "costos.ver"]


@pytest.fixture
def cobro_y_mas():
    return Rol.objects.create(nombre="Cobro y más", permisos=sorted(COBRO_Y_MAS))


def _clave(grupo: str) -> str:
    return re.search(r'data-grupo-de-permisos="([\w-]+)"', grupo).group(1)


def _nombre(grupo: str) -> str:
    return texto(elemento(grupo, "[data-nombre-de-grupo]"))


def _renglon(como_admin, rol) -> str:
    return elemento(como_admin.get(reverse("cuentas:roles")).text, f"[data-rol={rol.pk}]")


def _en_la_lista(renglon: str) -> list[tuple[str, str, str]]:
    """Cada grupo del renglón de la lista de roles: su clave, su nombre y sus niveles."""
    return [
        (_clave(grupo), _nombre(grupo), texto(elemento(grupo, "[data-niveles]")))
        for grupo in elementos(renglon, "[data-grupo-de-permisos]")
    ]


def _cuenta(renglon: str) -> str:
    return texto(elemento(renglon, "[data-cuenta-de-permisos]"))


def _cambio(como_admin, cambio) -> str:
    """El renglón de un cambio en el historial."""
    historial = como_admin.get(reverse("cuentas:historial")).text
    return elemento(historial, f"[data-cambio={cambio.pk}]")


def _en_el_historial(lista: str) -> list[tuple[str, str]]:
    """Cada grupo de una lista de permisos del historial: su clave y su nombre."""
    return [
        (_clave(grupo), _nombre(grupo)) for grupo in elementos(lista, "[data-grupo-de-permisos]")
    ]


def test_apagado_la_lista_resume_y_cuenta_solo_lo_que_el_editor_ofrece(
    como_admin, settings, cobro_y_mas
):
    settings.COBRO_AL_CLIENTE = False

    renglon = _renglon(como_admin, cobro_y_mas)

    grupos = {clave: (nombre, niveles) for clave, nombre, niveles in _en_la_lista(renglon)}
    assert "cobro" not in grupos
    assert grupos["programa"] == ("Programa", "ver")
    assert _cuenta(renglon) == "3 permisos"
    # El control: el mismo renglón trae los grupos de los otros permisos.
    assert grupos["obra-y-montos"] == ("Obra y montos", "ver")
    assert grupos["pagos"] == ("Pagos", "ver")


def test_encendido_la_lista_resume_y_cuenta_todos_los_permisos_del_rol(
    como_admin, settings, cobro_y_mas
):
    settings.COBRO_AL_CLIENTE = True

    renglon = _renglon(como_admin, cobro_y_mas)

    grupos = {clave: (nombre, niveles) for clave, nombre, niveles in _en_la_lista(renglon)}
    assert grupos["cobro"] == ("Cobro al cliente", "ver")
    assert grupos["programa"] == ("Programa y entregas", "ver, editar")
    assert _cuenta(renglon) == "5 permisos"


def test_el_historial_nombra_el_grupo_del_programa_como_el_editor(como_admin, settings):
    rol = Rol.objects.create(nombre="Programador", permisos=["programa.ver"])
    como_admin.post(
        reverse("cuentas:rol", args=[rol.pk]),
        {"nombre": "Programador", "permisos": ["programa.ver", "programa.capturar"]},
    )
    cambio = Cambio.objects.get()

    def agrego() -> list[tuple[str, str]]:
        lista = elemento(_cambio(como_admin, cambio), "[data-permisos-agrego]")
        assert Accion.CAPTURAR_PROGRAMA.label in lista
        return _en_el_historial(lista)

    settings.COBRO_AL_CLIENTE = False
    assert agrego() == [("programa", "Programa")]
    settings.COBRO_AL_CLIENTE = True
    assert agrego() == [("programa", "Programa y entregas")]


def test_apagado_el_historial_no_lista_los_permisos_del_cobro_aunque_se_hayan_registrado(
    como_admin, settings
):
    rol = Rol.objects.create(nombre="Cuentas del cobro", permisos=["costos.ver"])
    settings.COBRO_AL_CLIENTE = True
    como_admin.post(
        reverse("cuentas:rol", args=[rol.pk]),
        {
            "nombre": "Cuentas del cobro",
            "permisos": ["costos.ver", "estimaciones.ver", "pagos.ver"],
        },
    )
    cambio = Cambio.objects.get()
    assert cambio.detalle["agrego"] == ["estimaciones.ver", "pagos.ver"]

    def agrego() -> str:
        return elemento(_cambio(como_admin, cambio), "[data-permisos-agrego]")

    settings.COBRO_AL_CLIENTE = False
    apagado = agrego()
    assert [clave for clave, _ in _en_el_historial(apagado)] == ["pagos"]
    assert Accion.VER_PAGOS.label in apagado
    settings.COBRO_AL_CLIENTE = True
    encendido = agrego()
    assert [clave for clave, _ in _en_el_historial(encendido)] == ["pagos", "cobro"]
    # El registro guardado no cambió.
    assert Cambio.objects.get().detalle["agrego"] == ["estimaciones.ver", "pagos.ver"]


def test_apagado_el_historial_no_lista_editar_entregas_en_el_grupo_del_programa(
    como_admin, settings
):
    """«Editar entregas» es del cobro y su grupo no desaparece: apagado, el grupo del programa
    se queda en el historial, sin él."""
    rol = Rol.objects.create(nombre="Entregas", permisos=["costos.ver"])
    settings.COBRO_AL_CLIENTE = True
    como_admin.post(
        reverse("cuentas:rol", args=[rol.pk]),
        {"nombre": "Entregas", "permisos": ["costos.ver", "entregas.editar", "programa.capturar"]},
    )
    cambio = Cambio.objects.get()
    assert cambio.detalle["agrego"] == ["entregas.editar", "programa.capturar"]

    def del_programa() -> str:
        lista = elemento(_cambio(como_admin, cambio), "[data-permisos-agrego]")
        return elemento(lista, "[data-grupo-de-permisos=programa]")

    settings.COBRO_AL_CLIENTE = False
    apagado = del_programa()
    assert Accion.EDITAR_ENTREGAS.label not in apagado
    assert Accion.CAPTURAR_PROGRAMA.label in apagado
    settings.COBRO_AL_CLIENTE = True
    encendido = del_programa()
    assert Accion.EDITAR_ENTREGAS.label in encendido
    assert Accion.CAPTURAR_PROGRAMA.label in encendido


def test_un_cambio_guardado_con_el_cobro_apagado_no_dice_que_quito_los_del_cobro(
    como_admin, settings, cobro_y_mas
):
    """El cambio se hace desde el editor con el cobro apagado: el rol conserva los del cobro, así
    que el historial no los da por quitados, ni apagado ni al encender."""
    url = reverse("cuentas:rol", args=[cobro_y_mas.pk])
    settings.COBRO_AL_CLIENTE = False
    datos = _lo_que_manda_el_navegador(como_admin.get(url).text)
    datos["permisos"].remove("pagos.ver")
    datos["permisos"].append("almacen.ver")
    como_admin.post(url, datos)
    cambio = Cambio.objects.get()

    for con_cobro in (False, True):
        settings.COBRO_AL_CLIENTE = con_cobro
        renglon = _cambio(como_admin, cambio)
        agrego = _en_el_historial(elemento(renglon, "[data-permisos-agrego]"))
        quito = elemento(renglon, "[data-permisos-quito]")
        assert agrego == [("almacen", "Almacén")]
        assert _en_el_historial(quito) == [("pagos", "Pagos")]
        assert Accion.VER_PAGOS.label in quito


def test_apagado_un_cambio_solo_de_permisos_del_cobro_queda_con_su_titulo(como_admin, settings):
    rol = Rol.objects.create(nombre="Solo cobro", permisos=["costos.ver"])
    settings.COBRO_AL_CLIENTE = True
    como_admin.post(
        reverse("cuentas:rol", args=[rol.pk]),
        {"nombre": "Solo cobro", "permisos": ["costos.ver", "estimaciones.ver", "entregas.editar"]},
    )
    cambio = Cambio.objects.get()

    settings.COBRO_AL_CLIENTE = False
    apagado = _cambio(como_admin, cambio)
    assert "Cambió el rol Solo cobro." in texto(apagado)
    assert "data-permisos-" not in apagado
    assert "data-grupo-de-permisos" not in apagado
    # El control: encendido, el mismo renglón lista lo agregado bajo su título.
    settings.COBRO_AL_CLIENTE = True
    encendido = _cambio(como_admin, cambio)
    assert "Cambió el rol Solo cobro:" in texto(encendido)
    assert _en_el_historial(elemento(encendido, "[data-permisos-agrego]")) == [
        ("programa", "Programa y entregas"),
        ("cobro", "Cobro al cliente"),
    ]


@pytest.mark.parametrize("con_cobro, cuantos", [(False, 10), (True, 11)])
def test_el_editor_la_lista_y_el_historial_muestran_los_mismos_grupos(
    como_admin, settings, con_cobro, cuantos
):
    todos = [a.value for a in ACCIONES_DE_ROL]
    settings.COBRO_AL_CLIENTE = True
    como_admin.post(reverse("cuentas:rol_nuevo"), {"nombre": "Con todo", "permisos": todos})
    alta = Cambio.objects.get()
    assert sorted(alta.detalle["permisos"]) == sorted(todos)
    rol = Rol.objects.get(nombre="Con todo")
    settings.COBRO_AL_CLIENTE = con_cobro

    editor = como_admin.get(reverse("cuentas:rol_nuevo")).text
    en_el_editor = [
        (_clave(g), _encabezado(g)) for g in elementos(editor, "[data-grupo-de-permisos]")
    ]
    en_la_lista = [(clave, nombre) for clave, nombre, _ in _en_la_lista(_renglon(como_admin, rol))]
    en_el_historial = _en_el_historial(elemento(_cambio(como_admin, alta), "[data-permisos-con]"))

    assert len(en_el_editor) == cuantos
    assert en_la_lista == en_el_editor
    assert en_el_historial == en_el_editor
    assert (("cobro", "Cobro al cliente") in en_el_editor) == con_cobro
    nombre_del_programa = "Programa y entregas" if con_cobro else "Programa"
    assert ("programa", nombre_del_programa) in en_el_editor
    # Las cuentas fijas (34 y 30) las llevan las pruebas del editor, que nombra la receta.
    escondidos = 0 if con_cobro else len(SIN_EL_COBRO_NO_SE_OFRECEN)
    assert len(_ofrecidos(editor)) == len(todos) - escondidos


# «Ver precio de venta» (#720): con el cobro apagado, la lista y el historial tampoco la muestran
# ni la cuentan, y guardar desde el editor no se la quita al rol. «Montos y pagos» trae «Ver costos
# e importes», «Ver precio de venta» y «Ver pagos»; «Solo costos», «Ver costos e importes».

PRECIO = "precio_de_venta.ver"


@pytest.fixture
def montos_y_pagos():
    return Rol.objects.create(
        nombre="Montos y pagos", permisos=sorted(["costos.ver", PRECIO, "pagos.ver"])
    )


def test_apagado_guardar_sin_ver_pagos_conserva_el_precio_de_venta(
    como_admin, settings, montos_y_pagos
):
    url = reverse("cuentas:rol", args=[montos_y_pagos.pk])
    settings.COBRO_AL_CLIENTE = False
    datos = _lo_que_manda_el_navegador(como_admin.get(url).text)
    assert sorted(datos["permisos"]) == ["costos.ver", "pagos.ver"]
    datos["permisos"].remove("pagos.ver")

    respuesta = como_admin.post(url, datos)

    assert respuesta.status_code == 302
    assert Rol.objects.get(pk=montos_y_pagos.pk).permisos == ["costos.ver", PRECIO]
    cambio = Cambio.objects.get()
    assert (cambio.detalle["agrego"], cambio.detalle["quito"]) == ([], ["pagos.ver"])
    renglon = _cambio(como_admin, cambio)
    assert "data-permisos-agrego" not in renglon
    quito = elemento(renglon, "[data-permisos-quito]")
    assert _en_el_historial(quito) == [("pagos", "Pagos")]
    assert Accion.VER_PAGOS.label in quito

    settings.COBRO_AL_CLIENTE = True
    marcados = _marcados(elemento(como_admin.get(url).text, "#permisos-del-rol"))
    assert marcados == {"costos.ver", PRECIO}


def test_la_lista_no_cuenta_el_precio_de_venta_apagado(como_admin, settings, montos_y_pagos):
    settings.COBRO_AL_CLIENTE = False
    renglon = _renglon(como_admin, montos_y_pagos)
    assert _cuenta(renglon) == "2 permisos"
    assert _en_la_lista(renglon) == [
        ("obra-y-montos", "Obra y montos", "ver"),
        ("pagos", "Pagos", "ver"),
    ]

    settings.COBRO_AL_CLIENTE = True
    assert _cuenta(_renglon(como_admin, montos_y_pagos)) == "3 permisos"


def _agregar_a_solo_costos(como_admin, settings, agregados) -> Cambio:
    """El cambio, hecho con el cobro encendido, que le agrega `agregados` a «Solo costos»."""
    rol = Rol.objects.create(nombre="Solo costos", permisos=["costos.ver"])
    settings.COBRO_AL_CLIENTE = True
    como_admin.post(
        reverse("cuentas:rol", args=[rol.pk]),
        {"nombre": "Solo costos", "permisos": ["costos.ver", *agregados]},
    )
    cambio = Cambio.objects.get()
    assert cambio.detalle["agrego"] == sorted(agregados)
    return cambio


def test_el_historial_no_lista_el_precio_de_venta_apagado(como_admin, settings):
    cambio = _agregar_a_solo_costos(como_admin, settings, [PRECIO, "pagos.ver"])

    def agrego() -> str:
        return elemento(_cambio(como_admin, cambio), "[data-permisos-agrego]")

    settings.COBRO_AL_CLIENTE = False
    apagado = agrego()
    assert _en_el_historial(apagado) == [("pagos", "Pagos")]
    assert Accion.VER_PAGOS.label in apagado
    assert Accion.VER_PRECIO_DE_VENTA.label not in apagado

    settings.COBRO_AL_CLIENTE = True
    encendido = agrego()
    assert _en_el_historial(encendido) == [("obra-y-montos", "Obra y montos"), ("pagos", "Pagos")]
    assert Accion.VER_PRECIO_DE_VENTA.label in encendido


def test_un_cambio_solo_del_precio_de_venta_queda_con_su_titulo_apagado(como_admin, settings):
    cambio = _agregar_a_solo_costos(como_admin, settings, [PRECIO])

    settings.COBRO_AL_CLIENTE = False
    apagado = _cambio(como_admin, cambio)
    assert "Cambió el rol Solo costos." in texto(apagado)
    assert "data-permisos-" not in apagado
    assert "data-grupo-de-permisos" not in apagado

    settings.COBRO_AL_CLIENTE = True
    encendido = _cambio(como_admin, cambio)
    assert "Cambió el rol Solo costos:" in texto(encendido)
    assert _en_el_historial(elemento(encendido, "[data-permisos-agrego]")) == [
        ("obra-y-montos", "Obra y montos")
    ]


def _nombra(arbol: ast.AST, nombre: str) -> bool:
    """¿El código nombra `nombre`: como variable, como atributo (`settings.X`), al importarlo o
    como texto (`getattr(settings, "X")`)? Un comentario o un docstring que lo cite no cuenta."""
    for nodo in ast.walk(arbol):
        if isinstance(nodo, ast.Name) and nodo.id == nombre:
            return True
        if isinstance(nodo, ast.Attribute) and nodo.attr == nombre:
            return True
        if isinstance(nodo, ast.alias) and nodo.name == nombre:
            return True
        if isinstance(nodo, ast.Constant) and nodo.value == nombre:
            return True
    return False


def _los_que_nombran(nombre: str) -> list[str]:
    """Los archivos de producción de `cuentas` (sin pruebas ni migraciones) que nombran `nombre`."""
    cuentas = Path(__file__).resolve().parent.parent
    return sorted(
        archivo.relative_to(cuentas).as_posix()
        for archivo in cuentas.rglob("*.py")
        if not {"tests", "migrations"} & set(archivo.relative_to(cuentas).parts)
        and _nombra(ast.parse(archivo.read_text(encoding="utf-8")), nombre)
    )


def test_en_cuentas_un_solo_archivo_lee_el_interruptor_del_cobro():
    assert _los_que_nombran("COBRO_AL_CLIENTE") == ["acciones.py"]


@pytest.mark.parametrize("conjunto", ["DEL_COBRO_AL_CLIENTE", "SIN_EL_COBRO_NO_SE_OFRECEN"])
def test_en_cuentas_un_solo_archivo_filtra_los_permisos_del_cobro(conjunto):
    """Los permisos del cobro y lo que el editor no ofrece con el cobro apagado (#720) se filtran
    solo en `acciones.py`, que los declara."""
    assert _los_que_nombran(conjunto) == ["acciones.py"]


def test_la_guarda_del_lector_unico_ve_la_lectura_y_no_el_comentario():
    lecturas = [
        "from django.conf import settings\nx = settings.COBRO_AL_CLIENTE\n",
        "from django.conf import settings\nx = getattr(settings, 'COBRO_AL_CLIENTE')\n",
        "from django.conf import settings as s\nx = s.COBRO_AL_CLIENTE\n",
        "from django.conf.settings import COBRO_AL_CLIENTE\n",
    ]
    for lectura in lecturas:
        assert _nombra(ast.parse(lectura), "COBRO_AL_CLIENTE"), lectura
    solo_lo_cita = '"""Lo lee `settings.COBRO_AL_CLIENTE`."""\n# settings.COBRO_AL_CLIENTE\nx = 1\n'
    assert not _nombra(ast.parse(solo_lo_cita), "COBRO_AL_CLIENTE")
    assert not _nombra(ast.parse("x = DEL_COBRO_AL_CLIENTE\n"), "COBRO_AL_CLIENTE")
