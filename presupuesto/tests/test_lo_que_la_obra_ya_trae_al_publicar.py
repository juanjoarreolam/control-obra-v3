"""Publicar muestra lo que la obra ya trae y avisa sin bloquear (spec #525, puntos 7 y 8): antes
del botón, los presupuestos de la obra por tipo; «Publicar como» los agrupa igual; y dos avisos de
la versión base, el del primero del otro tipo y el de urbanización con lotes idénticos. El servidor
pinta el aviso que puede aplicar con la opción que lo dispara (`data-se-ve-con`); lo que el CSS
muestra según la opción marcada se prueba en `test_lo_que_la_obra_ya_trae_en_navegador.py`."""

import re

import pytest
from django.urls import reverse

from obras.tests.utiles import crear_administrador, crear_obra
from presupuesto.models import Presupuesto
from presupuesto.publicacion import subir
from presupuesto.tests import opus_sintetico
from presupuesto.tests.utiles import (
    archivo_sintetico,
    con_partidas_de_urbanizacion,
    de_otro_archivo,
    publicar_sintetico,
)
from tests.elementos import elemento, elementos, mensajes, opciones, texto

pytestmark = pytest.mark.django_db

DOS_TIPOS = (
    "Con este presupuesto la obra tendrá vivienda y urbanización. Comparten almacén, bolsa, "
    "nómina y reporte de costo; el avance y el programa se leen aparte."
)


@pytest.fixture
def obra():
    return crear_obra()


@pytest.fixture
def admin(client):
    admin = crear_administrador()
    client.force_login(admin)
    return admin


def de_un_tercer_archivo(nombre: str, fork: str = "7E2A9C4B-0000-4000-8000-0000000000BB") -> bytes:
    """El sintético como de otro archivo de Opus (`fork`): ni el del sintético ni el de
    `de_otro_archivo`. Sus tres edificios son idénticos: la app propone el nivel 2."""
    respaldo = {**opus_sintetico.tablas().respaldo, "RecoveryForkID": fork}
    return de_otro_archivo(nombre, respaldo=respaldo)


def _url(admin, obra, contenido):
    archivo = subir(admin, obra, "arboleda.presupuesto.json.gz", contenido)
    return reverse("presupuesto:revisar", args=[archivo.pk])


def _se_ve_con(aviso: str) -> str:
    """El valor de la opción del tipo con la que el CSS muestra el aviso."""
    return re.search(r'data-se-ve-con="([^"]*)"', aviso).group(1)


def _con_vivienda(obra, contenido=None):
    contenido = contenido or archivo_sintetico()
    return publicar_sintetico(obra, contenido, nivel_de_lotificacion=2).presupuesto


def _con_urbanizacion(obra, contenido=None):
    return publicar_sintetico(obra, contenido or de_otro_archivo()).presupuesto


# ── Lo que la obra ya trae ──────────────────────────────────────────────────────────────────────


def test_antes_de_publicar_lista_los_presupuestos_de_la_obra_por_tipo_y_dice_ninguno(
    client, obra, admin
):
    _con_vivienda(obra, de_otro_archivo("Prototipo B"))
    _con_vivienda(obra)  # Arboleda sintético: va antes que Prototipo B, por nombre.

    pagina = client.get(_url(admin, obra, de_un_tercer_archivo("Tercero"))).text

    publicar = elemento(pagina, "[data-publicar]")
    assert texto(elemento(publicar, "[data-la-obra-ya-tiene]")) == (
        "Esta obra ya tiene, de vivienda: Arboleda sintético, Prototipo B. "
        "De urbanización: ninguno."
    )


def test_un_presupuesto_sin_version_vigente_no_cuenta_entre_lo_que_la_obra_trae(
    client, obra, admin
):
    _con_vivienda(obra)
    Presupuesto.objects.create(
        obra=obra, nombre="Accesos sin publicar", archivo_de_opus="x", familia_de_opus="y"
    )

    pagina = client.get(_url(admin, obra, de_otro_archivo())).text

    assert texto(elemento(pagina, "[data-la-obra-ya-tiene]")) == (
        "Esta obra ya tiene, de vivienda: Arboleda sintético. De urbanización: ninguno."
    )
    # La obra sigue siendo de un solo tipo: con «Urbanización» pasaría a traer los dos.
    assert _se_ve_con(elemento(pagina, "[data-aviso-de-los-dos-tipos]")) == "urbanizacion"
    assert "Accesos sin publicar" not in pagina


def test_con_los_dos_tipos_los_lista_a_los_dos(client, obra, admin):
    _con_vivienda(obra)
    _con_urbanizacion(obra)

    pagina = client.get(_url(admin, obra, de_un_tercer_archivo("Tercero"))).text

    assert texto(elemento(pagina, "[data-la-obra-ya-tiene]")) == (
        "Esta obra ya tiene, de vivienda: Arboleda sintético. "
        "De urbanización: Urbanización sintética."
    )


def test_al_subir_de_nuevo_el_archivo_de_un_presupuesto_tambien_lista_lo_que_trae(
    client, obra, admin
):
    _con_vivienda(obra)
    _con_urbanizacion(obra)

    # El archivo ya es el origen de «Arboleda sintético»: «Publicar como» no se pinta.
    pagina = client.get(_url(admin, obra, archivo_sintetico())).text

    assert 'id="destino"' not in pagina
    assert "Publicar como" not in pagina
    assert texto(elemento(pagina, "[data-la-obra-ya-tiene]")) == (
        "Esta obra ya tiene, de vivienda: Arboleda sintético. "
        "De urbanización: Urbanización sintética."
    )


def test_en_una_obra_sin_presupuestos_dice_ninguno_en_los_dos(client, obra, admin):
    pagina = client.get(_url(admin, obra, archivo_sintetico())).text

    assert texto(elemento(pagina, "[data-la-obra-ya-tiene]")) == (
        "Esta obra ya tiene, de vivienda: ninguno. De urbanización: ninguno."
    )


def test_publicar_como_agrupa_los_presupuestos_bajo_vivienda_y_urbanizacion(client, obra, admin):
    prototipo = _con_vivienda(obra, de_otro_archivo("Prototipo B"))
    urbanizacion = _con_urbanizacion(
        obra, de_un_tercer_archivo("Calles", fork="7E2A9C4B-0000-4000-8000-0000000000CC")
    )
    arboleda = _con_vivienda(obra)

    pagina = client.get(_url(admin, obra, de_un_tercer_archivo("Tercero"))).text

    select = elemento(pagina, "#destino")
    grupos = elementos(select, "[data-grupo]")
    assert [re.search(r'label="([^"]*)"', grupo).group(1) for grupo in grupos] == [
        "Vivienda",
        "Urbanización",
    ]
    vivienda, urbanizacion_ = grupos
    assert opciones(vivienda) == [
        (str(arboleda.pk), "Versión nueva de «Arboleda sintético»"),
        (str(prototipo.pk), "Versión nueva de «Prototipo B»"),
    ]
    assert opciones(urbanizacion_) == [(str(urbanizacion.pk), "Versión nueva de «Calles»")]
    # El presupuesto nuevo va primero, fuera de los grupos.
    assert opciones(select)[0] == ("", "Presupuesto nuevo de la obra")
    assert len(opciones(select)) == 4


# ── El aviso de que la obra tendrá los dos tipos ────────────────────────────────────────────────


@pytest.mark.parametrize(
    ("ya_trae", "contenido", "dispara"),
    [
        (_con_vivienda, de_otro_archivo, "urbanizacion"),
        (_con_urbanizacion, archivo_sintetico, "vivienda"),
    ],
    ids=["trae vivienda", "trae urbanización"],
)
def test_en_una_obra_de_un_solo_tipo_avisa_con_el_otro_que_tendra_los_dos(
    client, obra, admin, ya_trae, contenido, dispara
):
    ya_trae(obra)

    pagina = client.get(_url(admin, obra, contenido())).text

    publicar = elemento(pagina, "[data-publicar]")
    aviso = elemento(publicar, "[data-aviso-de-los-dos-tipos]")
    assert _se_ve_con(aviso) == dispara
    assert "mensaje--warning" in aviso
    assert texto(aviso) == f"{DOS_TIPOS} No impide publicar."


def test_en_una_obra_sin_presupuestos_no_avisa_de_los_dos_tipos(client, obra, admin):
    pagina = client.get(_url(admin, obra, archivo_sintetico())).text

    assert "data-aviso-de-los-dos-tipos" not in pagina
    assert "tendrá vivienda y urbanización" not in pagina
    # Control: la misma pantalla sí trae el otro aviso, el de los lotes idénticos.
    elemento(pagina, "[data-aviso-de-lotes-identicos]")


def test_en_una_obra_que_ya_trae_los_dos_no_avisa(client, obra, admin):
    _con_vivienda(obra)
    _con_urbanizacion(obra)

    pagina = client.get(_url(admin, obra, de_un_tercer_archivo("Tercero"))).text

    assert "data-aviso-de-los-dos-tipos" not in pagina
    assert "tendrá vivienda y urbanización" not in pagina
    # Control: la pantalla es la de una versión base, con la pregunta del tipo.
    elemento(pagina, "[data-tipo-de-presupuesto]")


def test_una_version_siguiente_no_avisa_de_los_dos_tipos(client, obra, admin):
    _con_urbanizacion(obra, archivo_sintetico())

    pagina = client.get(_url(admin, obra, archivo_sintetico())).text

    assert "data-aviso-de-los-dos-tipos" not in pagina
    # Control: la obra trae un solo tipo y la pantalla lo lista.
    assert texto(elemento(pagina, "[data-la-obra-ya-tiene]")) == (
        "Esta obra ya tiene, de vivienda: ninguno. De urbanización: Arboleda sintético."
    )


# ── El aviso de urbanización con lotes idénticos ────────────────────────────────────────────────


def test_con_hermanos_identicos_avisa_que_como_urbanizacion_no_tendra_lotes(client, obra, admin):
    pagina = client.get(_url(admin, obra, archivo_sintetico())).text

    publicar = elemento(pagina, "[data-publicar]")
    aviso = elemento(publicar, "[data-aviso-de-lotes-identicos]")
    assert _se_ve_con(aviso) == "urbanizacion"
    assert "mensaje--warning" in aviso
    assert texto(aviso) == (
        "En el nivel 2 la app encontró 3 agrupadores idénticos, que con «Vivienda» serían sus "
        "lotes. Como urbanización, este presupuesto no tendrá lotes. No impide publicar."
    )


def test_sin_hermanos_identicos_no_avisa_de_los_lotes(client, obra, admin):
    pagina = client.get(_url(admin, obra, con_partidas_de_urbanizacion())).text

    assert "data-aviso-de-lotes-identicos" not in pagina
    assert "agrupadores idénticos" not in pagina
    # Control: es una versión base, con la pregunta del tipo.
    elemento(pagina, "[data-tipo-de-presupuesto]")


# ── Publicar con los avisos a la vista ──────────────────────────────────────────────────────────


@pytest.mark.parametrize(
    ("ya_trae", "contenido", "tipo", "valor", "nivel", "avisos"),
    [
        (
            _con_vivienda,
            de_otro_archivo,
            "Urbanización",
            "urbanizacion",
            None,
            ["data-aviso-de-los-dos-tipos", "data-aviso-de-lotes-identicos"],
        ),
        (
            _con_urbanizacion,
            archivo_sintetico,
            "Vivienda",
            "vivienda",
            2,
            ["data-aviso-de-los-dos-tipos"],
        ),
    ],
    ids=["urbanización con los dos avisos", "vivienda con el de los dos tipos"],
)
def test_con_los_avisos_a_la_vista_publicar_funciona(
    client, obra, admin, ya_trae, contenido, tipo, valor, nivel, avisos
):
    ya_trae(obra)
    url = _url(admin, obra, contenido())
    pagina = client.get(url).text
    # Con la opción que se envía (su valor), se ven esos avisos.
    for marca in avisos:
        assert _se_ve_con(elemento(pagina, f"[{marca}]")) == valor

    publicada = client.post(url, {"tipo": valor, "nivel_de_lotificacion": "2"}, follow=True).text

    assert Presupuesto.objects.filter(obra=obra).count() == 2
    nuevo = Presupuesto.objects.filter(obra=obra).latest("pk")
    assert nuevo.nivel_de_lotificacion == nivel
    (exito,) = [m for m in mensajes(publicada) if "publicada" in m]
    assert exito.startswith(f"Versión 1 de {nuevo.nombre} publicada: ")
    assert exito.endswith(f" Publicado como presupuesto de {tipo.lower()}.")
