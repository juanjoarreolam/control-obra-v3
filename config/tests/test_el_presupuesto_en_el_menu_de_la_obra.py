"""El presupuesto vive en el menú de la obra (#542): el grupo «Presupuesto» va primero, con «Ver
presupuesto», «Explosión de insumos» y «Publicar versión».

Vive en `config/tests`: publica presupuestos y mira el menú, que arma `config/navegacion.py`. Que
cada liga salga si y solo si su pantalla abre lo vigila la prueba genérica
(`test_la_navegacion_ofrece_lo_que_abre.py`); aquí queda la forma del grupo.

Los nombres se eligen para que un orden equivocado dé otro resultado: «Accesos y vialidades»
(urbanización) va antes en el alfabeto que «Arboleda sintético» (vivienda), y se publica después.
"""

import re

import pytest
from django.urls import reverse

from config.tests.menu import abierto, apertura, marcadas
from cuentas.acciones import Accion
from obras.tests.utiles import con_rol, crear_administrador, crear_obra, crear_usuario
from presupuesto import publicacion
from presupuesto.tests.utiles import archivo_sintetico, de_otro_archivo, publicar_sintetico
from tests.elementos import elemento, elementos, texto

pytestmark = pytest.mark.django_db

PRESUPUESTO = '[data-modulo="Presupuesto"]'
_LIGA = re.compile(r'<a\b[^>]*\bhref="([^"]*)"[^>]*>(.*?)</a>', re.DOTALL)


@pytest.fixture
def admin():
    return crear_administrador()


@pytest.fixture
def obra():
    return crear_obra()


@pytest.fixture
def vivienda(obra):
    return publicar_sintetico(obra, nivel_de_lotificacion=2).presupuesto


@pytest.fixture
def urbanizacion(obra, vivienda):
    """Publicada después de la vivienda, y antes que ella por nombre."""
    return publicar_sintetico(obra, de_otro_archivo("Accesos y vialidades")).presupuesto


@pytest.fixture
def lector(admin, obra):
    """Ve los presupuestos y las requisiciones de la obra: no tiene un atajo propio."""
    usuario = crear_usuario("lector")
    con_rol(admin, usuario, obra, Accion.VER_PRESUPUESTOS, Accion.VER_REQUISICIONES)
    return usuario


@pytest.fixture
def publica(admin, obra):
    """El administrador que publica, con un rol sin permisos: ve la obra y su menú."""
    usuario = crear_administrador("publica")
    con_rol(admin, usuario, obra)
    return usuario


def _casa(obra) -> str:
    return reverse("obras:obra", args=[obra.pk])


def _visor(presupuesto) -> str:
    return reverse("presupuesto:presupuesto", args=[presupuesto.pk])


def _explosion(obra) -> str:
    return reverse("presupuesto:explosion_de_la_obra", args=[obra.pk])


def _pagina(client, usuario, url: str) -> str:
    client.force_login(usuario)
    respuesta = client.get(url)
    assert respuesta.status_code == 200
    return respuesta.text


def _menu(client, usuario, url: str) -> str:
    return elemento(_pagina(client, usuario, url), "#menu")


def _modulos(menu: str) -> list[str]:
    """Los módulos del menú, en su orden."""
    return re.findall(r'data-modulo="([^"]*)"', menu)


def _ligas(html: str) -> list[tuple[str, str]]:
    """Cada liga de `html`, en su orden: cómo se lee y a dónde va."""
    return [(texto(dentro), url) for url, dentro in _LIGA.findall(html)]


def test_el_menu_de_la_obra_abre_con_presupuesto_y_la_explosion_sale_de_compras(
    client, lector, obra, vivienda
):
    menu = _menu(client, lector, _casa(obra))

    assert _modulos(menu)[:2] == ["Presupuesto", "Compras"]
    assert _ligas(elemento(menu, PRESUPUESTO)) == [
        ("Ver presupuesto", _visor(vivienda)),
        ("Explosión de insumos", _explosion(obra)),
    ]
    compras = elemento(menu, '[data-modulo="Compras"]')
    assert _explosion(obra) not in compras
    # El control: «Compras» sí trae lo suyo.
    assert reverse("compras:requisiciones", args=[obra.pk]) in compras
    assert elementos(menu, "[data-submenu]") == []


def test_con_varios_presupuestos_ver_presupuesto_es_un_submenu_con_la_vivienda_primero(
    client, lector, obra, vivienda, urbanizacion
):
    menu = _menu(client, lector, _casa(obra))

    grupo = elemento(menu, PRESUPUESTO)
    submenu = elemento(grupo, "[data-submenu]")
    assert texto(elemento(submenu, "[data-titulo-del-submenu]")) == "Ver presupuesto"
    assert _ligas(submenu) == [
        ("Arboleda sintético", _visor(vivienda)),
        ("Accesos y vialidades", _visor(urbanizacion)),
    ]
    # Lo demás del grupo va fuera del submenú, después de él.
    assert _ligas(grupo)[2:] == [("Explosión de insumos", _explosion(obra))]
    # En la casa de la obra nada del grupo es la pantalla actual: todo sale plegado.
    assert not abierto(submenu)
    assert not abierto(grupo)
    # Los módulos se cierran entre sí por su `name`; el submenú no lo lleva, o abrirlo cerraría
    # el módulo que lo contiene.
    assert " name=" in apertura(grupo)
    assert " name=" not in apertura(submenu)


def test_en_las_pantallas_de_un_presupuesto_el_submenu_sale_desplegado_y_lo_marca(
    client, lector, obra, vivienda, urbanizacion
):
    for presupuesto in (vivienda, urbanizacion):
        for pantalla in (
            _visor(presupuesto),
            reverse("presupuesto:partidas", args=[presupuesto.pk]),
        ):
            grupo = elemento(_menu(client, lector, pantalla), PRESUPUESTO)

            assert abierto(grupo)
            assert abierto(elemento(grupo, "[data-submenu]"))
            assert marcadas(grupo) == [presupuesto.nombre]

    # El control: en la explosión de la obra el grupo se despliega y el submenú no.
    grupo = elemento(_menu(client, lector, _explosion(obra)), PRESUPUESTO)
    assert abierto(grupo)
    assert not abierto(elemento(grupo, "[data-submenu]"))
    assert marcadas(grupo) == ["Explosión de insumos"]


def test_con_un_solo_presupuesto_la_liga_directa_lo_marca_en_sus_pantallas(
    client, lector, obra, vivienda
):
    grupo = elemento(
        _menu(client, lector, reverse("presupuesto:partidas", args=[vivienda.pk])), PRESUPUESTO
    )

    assert abierto(grupo)
    assert marcadas(grupo) == ["Ver presupuesto"]


def test_sin_presupuestos_vigentes_no_sale_ver_presupuesto(client, admin, obra, vivienda):
    sin_presupuestos = crear_obra("Los Fresnos")
    lector = crear_usuario("lector-de-todas")
    con_rol(admin, lector, None, Accion.VER_PRESUPUESTOS, Accion.VER_REQUISICIONES)

    menu = _menu(client, lector, _casa(sin_presupuestos))

    assert "Ver presupuesto" not in menu
    # Con una sola liga el módulo es esa liga: la explosión de la obra.
    assert _ligas(elemento(menu, PRESUPUESTO)) == [("Presupuesto", _explosion(sin_presupuestos))]
    # El control: en la obra que sí tiene uno, la liga sale.
    assert "Ver presupuesto" in elemento(_menu(client, lector, _casa(obra)), PRESUPUESTO)


def test_publicar_version_sale_solo_a_quien_publica(client, publica, lector, obra, vivienda):
    subir = reverse("presupuesto:subir", args=[obra.pk])

    grupo = elemento(_menu(client, publica, _casa(obra)), PRESUPUESTO)

    assert _ligas(grupo) == [("Ver presupuesto", _visor(vivienda)), ("Publicar versión", subir)]
    assert client.get(subir).status_code == 200

    # Quien solo ve los presupuestos: ni la liga ni la pantalla; lo suyo sí.
    menu = _menu(client, lector, _casa(obra))
    assert subir not in menu
    assert "Publicar versión" not in menu
    assert _explosion(obra) in menu
    assert client.get(subir).status_code == 403


def _atajos(pagina: str) -> list[str]:
    """A dónde van los atajos de la navegación inferior, sin Pendientes ni la casa de la obra."""
    barra = elemento(pagina, "[data-navegacion-inferior]")
    return [url for _, url in _ligas(barra)][2:]


def test_los_atajos_de_respaldo_se_saltan_el_presupuesto(client, lector, obra, vivienda):
    pagina = _pagina(client, lector, _casa(obra))

    assert _atajos(pagina) == [
        reverse("compras:requisiciones", args=[obra.pk]),
        reverse("compras:bolsa", args=[obra.pk]),
    ]
    # El control: el menú sí le ofrece el grupo, antes que lo demás.
    assert _modulos(elemento(pagina, "#menu"))[0] == "Presupuesto"


def test_la_lista_general_de_presupuestos_ya_no_existe(client, publica, lector, obra, vivienda):
    # Donde estaba la lista: la raíz de las rutas de presupuesto, de la que cuelga el visor.
    lista = _visor(vivienda).removesuffix(f"{vivienda.pk}/")
    assert lista != _visor(vivienda)

    for usuario in (lector, publica):
        menu = _menu(client, usuario, _casa(obra))

        assert "Presupuestos" not in [como_se_lee for como_se_lee, _ in _ligas(menu)]
        assert f'href="{lista}"' not in menu
        # El control: el presupuesto sí está en el menú, en su grupo, y su visor abre.
        assert f'href="{_visor(vivienda)}"' in elemento(menu, PRESUPUESTO)
        assert client.get(_visor(vivienda)).status_code == 200
        assert client.get(lista).status_code == 404


def _migas(pagina: str) -> list[str]:
    ruta = elemento(elemento(pagina, "#contenido"), "[data-migas]")
    return [texto(miga) for miga in re.findall(r"<li\b.*?</li>", ruta, re.DOTALL)]


def test_las_migas_van_de_la_obra_a_la_pantalla_sin_pasar_por_una_lista(
    client, publica, lector, obra, vivienda
):
    assert _migas(_pagina(client, lector, _visor(vivienda))) == [
        "Bosques Arboleda",
        "Arboleda sintético",
    ]
    # Los dos pasos de publicar: subir el archivo y revisarlo.
    archivo = publicacion.subir(publica, obra, "arboleda.presupuesto.json.gz", archivo_sintetico())
    for paso in (
        reverse("presupuesto:subir", args=[obra.pk]),
        reverse("presupuesto:revisar", args=[archivo.pk]),
    ):
        assert _migas(_pagina(client, publica, paso)) == ["Bosques Arboleda", "Publicar versión"]


def _indice(pagina: str) -> dict[str, list[tuple[str, str]]]:
    """El índice «Módulos» de la casa de la obra: las ligas de cada módulo, por su nombre."""
    modulos = elemento(elemento(pagina, "#contenido"), "[data-modulos]")
    return {
        texto(elemento(modulo, "[data-nombre-del-modulo]")): _ligas(modulo)
        for modulo in elementos(modulos, "[data-modulo-del-indice]")
    }


def test_la_casa_de_la_obra_lista_cada_presupuesto_del_submenu_con_su_liga(
    client, lector, obra, vivienda, urbanizacion
):
    indice = _indice(_pagina(client, lector, _casa(obra)))

    assert indice["Presupuesto"] == [
        ("Arboleda sintético", _visor(vivienda)),
        ("Accesos y vialidades", _visor(urbanizacion)),
        ("Explosión de insumos", _explosion(obra)),
    ]
    # El control: los demás módulos siguen con lo suyo.
    assert ("Requisiciones", reverse("compras:requisiciones", args=[obra.pk])) in indice["Compras"]


def test_el_segundo_paso_de_publicar_tambien_marca_publicar_version(
    client, publica, obra, vivienda
):
    archivo = publicacion.subir(publica, obra, "arboleda.presupuesto.json.gz", archivo_sintetico())

    for paso in (
        reverse("presupuesto:subir", args=[obra.pk]),
        reverse("presupuesto:revisar", args=[archivo.pk]),
    ):
        grupo = elemento(_menu(client, publica, paso), PRESUPUESTO)

        assert abierto(grupo)
        assert marcadas(grupo) == ["Publicar versión"]


def test_el_visor_ofrece_publicar_version_solo_a_quien_publica(
    client, publica, lector, obra, vivienda
):
    subir = reverse("presupuesto:subir", args=[obra.pk])

    de_quien_publica = elemento(_pagina(client, publica, _visor(vivienda)), "#contenido")
    de_quien_ve = elemento(_pagina(client, lector, _visor(vivienda)), "#contenido")

    assert ("Publicar versión", subir) in _ligas(de_quien_publica)
    assert subir not in de_quien_ve
    # El control: quien solo ve sí tiene el visor, con su árbol.
    assert elementos(de_quien_ve, "[data-arbol]") != []
