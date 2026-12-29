"""La vista de una obra que comparte almacén, en pantalla y en Excel (#220, ADR 0004 y 0016): el
cuadre del almacén solo a quien ve costos en todas las obras que surte, y Material entre obras, solo
de las obras donde los ve. Lo que no se enseña no se insinúa: ni la otra obra, ni sus cifras, ni el
almacén, ni cuántas son."""

import io
import re
from decimal import Decimal as D
from html import unescape

import pytest
from django.db import connection
from django.test.utils import CaptureQueriesContext
from django.urls import reverse
from openpyxl import load_workbook

from almacen import almacenes
from compras.tests.cumbres import ARENA, CEMENTO, conectar, etapa
from cuentas.acciones import Accion
from cuentas.tests.montos import muestra_monto
from obras.tests.utiles import con_rol, crear_administrador, crear_usuario
from reportes.tests.cumbres_en_uso import cumbres_de_siempre, paga, usa
from reportes.tests.test_excel import _bloque, _filas
from tests.elementos import elemento, elementos, texto

pytestmark = pytest.mark.django_db

VE = (Accion.VER_REPORTES, Accion.VER_COSTOS)
CUADRE, ENTRE_OBRAS = "[data-cuadre]", "[data-material-entre-obras]"
ENTRO_ES = "Entró es lo recibido en el almacén de los pedidos de la obra"  # la nota al pie


@pytest.fixture(autouse=True)
def _hoy(time_machine):
    time_machine.move_to("2026-10-20 15:00", tick=False)


@pytest.fixture
def etapas(archivos_en_memoria):
    """Las dos de siempre; Etapa 1 lleva además arena, que Etapa 2 no ha movido."""
    una, otra = cumbres_de_siempre(archivos_en_memoria)
    una.recibe("3", "301.17", ARENA, bucket=archivos_en_memoria)
    return una, otra


@pytest.fixture
def admin():
    return crear_administrador()


def quien_ve(admin, *obras, nombre: str = "quien-ve"):
    """Ve reportes y costos en esas obras, y en ninguna otra."""
    usuario = crear_usuario(nombre)
    for e in obras:
        con_rol(admin, usuario, e.obra, *VE)
    return usuario


def pantalla(client, usuario, e) -> str:
    client.force_login(usuario)
    return client.get(reverse("reportes:obra", args=[e.obra.pk])).text


def excel(client, usuario, e):
    """La hoja y sus filas."""
    client.force_login(usuario)
    respuesta = client.get(reverse("reportes:obra_excel", args=[e.obra.pk]))
    (hoja,) = load_workbook(io.BytesIO(respuesta.content)).worksheets
    return hoja, _filas(hoja)


def renglones(html: str, clave: str = CEMENTO) -> dict[str, list[str]]:
    """{obra: [entró, usó, tomó]} como se leen en la pantalla."""
    return {
        texto(elemento(fila, "[data-de-la-obra]")): [
            texto(elemento(fila, f"[data-{cual}]")) for cual in ("entro", "uso", "tomo")
        ]
        for fila in elementos(elemento(html, f"[data-insumo={clave}]"), "[data-obra]")
    }


def test_quien_ve_costos_en_las_dos_lo_ve_todo(client, etapas, admin):
    una, otra = etapas
    html = pantalla(client, quien_ve(admin, una, otra), otra)

    cuadre = elemento(html, CUADRE)
    for monto in ("25503.51", "2953.51", "22550.00"):  # con los $903.51 de la arena
        assert muestra_monto(cuadre, D(monto))
    assert texto(elemento(html, "[data-almacen-del-cuadre]")) == (
        "Almacén Cumbres: surte a Cumbres Etapa 1 y Cumbres Etapa 2"
    )
    assert renglones(html) == {
        "Cumbres Etapa 1": ["100 bulto $20,000.00", "60 bulto $12,300.00", "No tomó"],
        "Cumbres Etapa 2": ["20 bulto $4,600.00", "50 bulto $10,250.00", "30 bulto $6,150.00"],
    }
    assert list(renglones(html, ARENA)) == ["Cumbres Etapa 1"]


def test_quien_los_ve_solo_en_la_suya_ve_lo_que_tomo_y_nada_de_la_otra(client, etapas, admin):
    _, otra = etapas
    html = pantalla(client, quien_ve(admin, otra), otra)

    assert renglones(html) == {
        "Cumbres Etapa 2": ["20 bulto $4,600.00", "50 bulto $10,250.00", "30 bulto $6,150.00"]
    }
    assert elementos(html, CUADRE) == []
    assert elemento(html, "[data-pagado-aparte]")
    _no_dice_nada_de_la_otra(html)


def test_en_el_excel_tampoco(client, etapas, admin):
    _, otra = etapas
    hoja, filas = excel(client, quien_ve(admin, otra), otra)

    cemento = otra.insumo(CEMENTO).descripcion
    assert _bloque(filas, "Clave", "Insumo") == [
        (CEMENTO, cemento, "bulto", "Cumbres Etapa 2", 20, 4600, 50, 10250, 30, 6150),
    ]
    todo = " ".join(str(celda) for fila in filas for celda in fila if celda is not None)
    _no_dice_nada_de_la_otra(f"{hoja.title} {todo}")


def _no_dice_nada_de_la_otra(todo: str) -> None:
    """Ni la otra obra ni sus cifras ni su insumo, ni el cuadre, ni que el almacén surte a otras."""
    todo = unescape(todo)
    delatan = ["Etapa 1", "Almacén Cumbres", "surte a", "Cuadre", "cuadre", ARENA, "comparte"]
    delatan += ["otra obra", "otras obras", "todas las obras", "todas sus obras"]
    assert [dicho for dicho in delatan if dicho in todo] == []
    montos = ["20000", "12300", "24600", "25503.51", "2050", "2953.51", "22550", "903.51"]
    assert [monto for monto in montos if muestra_monto(todo, D(monto))] == []


def test_quien_los_ve_en_las_dos_lee_lo_mismo_en_el_excel(client, etapas, admin):
    una, otra = etapas
    _, filas = excel(client, quien_ve(admin, una, otra), una)

    surte = "Almacén Cumbres: surte a Cumbres Etapa 1 y Cumbres Etapa 2"
    cuadre = _bloque(filas, "Cuadre del almacén", "Importe", surte)
    assert [fila[:2] for fila in cuadre][:6] == [
        ("Comprado, sin IVA", 25503.51),
        ("Más compras previas", 0),
        ("Más traspasos netos (recibidos menos enviados)", 0),
        ("Más ajustes netos", 0),
        ("Menos lo que queda en almacén", 2953.51),
        ("Consumido", 22550),
    ]
    assert [(fila[0], *fila[3:]) for fila in _bloque(filas, "Clave", "Insumo")] == [
        (ARENA, "Cumbres Etapa 1", 3, 903.51, 0, 0, 0, 0),
        (CEMENTO, "Cumbres Etapa 1", 100, 20000, 60, 12300, 0, 0),
        (CEMENTO, "Cumbres Etapa 2", 20, 4600, 50, 10250, 30, 6150),
    ]


def test_el_excel_lleva_las_cantidades_con_sus_cuatro_decimales(
    client, etapas, admin, archivos_en_memoria
):
    una, otra = etapas
    una.recibe("2.3456", "301.17", ARENA, bucket=archivos_en_memoria)
    usa(otra, "5.4321")

    _, filas = excel(client, quien_ve(admin, una, otra), una)

    cantidades = [(f[0], f[3], f[4], f[6], f[8]) for f in _bloque(filas, "Clave", "Insumo")]
    assert cantidades == [
        (ARENA, "Cumbres Etapa 1", 5.3456, 0, 0),
        (CEMENTO, "Cumbres Etapa 1", 100, 60, 0),
        (CEMENTO, "Cumbres Etapa 2", 20, 55.4321, 35.4321),
    ]


def test_quien_no_ve_costos_en_la_obra_no_abre_su_reporte(client, etapas, admin):
    una, otra = etapas
    usuario = quien_ve(admin, una)
    con_rol(admin, usuario, otra.obra, Accion.VER_REPORTES)
    client.force_login(usuario)

    for vista in ("reportes:obra", "reportes:obra_excel"):
        assert client.get(reverse(vista, args=[otra.obra.pk])).status_code == 403
        assert client.get(reverse(vista, args=[una.obra.pk])).status_code == 200


def test_ver_los_reportes_de_la_otra_sin_sus_costos_no_ensena_sus_importes(client, etapas, admin):
    una, otra = etapas
    usuario = quien_ve(admin, otra)
    con_rol(admin, usuario, una.obra, Accion.VER_REPORTES)

    html = pantalla(client, usuario, otra)
    hoja, filas = excel(client, usuario, otra)

    assert list(renglones(html)) == ["Cumbres Etapa 2"]
    assert elementos(html, CUADRE) == []
    # El menú sí nombra a Etapa 1: ahí ve reportes.
    _no_dice_nada_de_la_otra(elemento(html, "#contenido"))
    assert [fila[3] for fila in _bloque(filas, "Clave", "Insumo")] == ["Cumbres Etapa 2"]
    todo = " ".join(str(celda) for fila in filas for celda in fila if celda is not None)
    _no_dice_nada_de_la_otra(f"{hoja.title} {todo}")


def test_ver_los_costos_de_la_otra_basta_aunque_no_vea_sus_reportes(client, etapas, admin):
    una, otra = etapas
    usuario = quien_ve(admin, otra)
    con_rol(admin, usuario, una.obra, Accion.VER_COSTOS)

    html = pantalla(client, usuario, otra)
    _, filas = excel(client, usuario, otra)

    assert muestra_monto(elemento(html, CUADRE), D("25503.51"))
    assert list(renglones(html)) == ["Cumbres Etapa 1", "Cumbres Etapa 2"]
    assert "Cuadre del almacén" in [fila[0] for fila in filas]


def test_los_fresnos_no_lleva_tabla_y_su_cuadre_es_el_de_siempre(
    client, etapas, admin, archivos_en_memoria
):
    una, otra = etapas
    fresnos = etapa("Los Fresnos")
    fresnos.recibe("10", "190", CEMENTO, bucket=archivos_en_memoria)
    usa(fresnos, "4")
    usuario = quien_ve(admin, una, otra, fresnos)

    html = pantalla(client, usuario, fresnos)
    _, filas = excel(client, usuario, fresnos)

    assert muestra_monto(elemento(html, CUADRE), D("1140.00"))
    assert [fila[:2] for fila in _bloque(filas, "Cuadre del almacén", "Importe")][:6] == [
        ("Comprado, sin IVA", 1900),
        ("Más compras previas", 0),
        ("Más traspasos netos (recibidos menos enviados)", 0),
        ("Más ajustes netos", 0),
        ("Menos lo que queda en almacén", 1140),
        ("Consumido", 760),
    ]
    assert elementos(html, "[data-almacen-del-cuadre]") == []
    assert "Material entre obras" not in html
    assert "Material entre obras" not in [fila[0] for fila in filas]
    assert ENTRO_ES not in html
    assert not any(ENTRO_ES in nota for nota in _notas(filas))
    # La misma pantalla y el mismo Excel sí la llevan en una que comparte.
    assert "Material entre obras" in elemento(pantalla(client, usuario, una), ENTRE_OBRAS)
    de_una = excel(client, usuario, una)[1]
    assert "Material entre obras" in [fila[0] for fila in de_una]
    assert ENTRO_ES in texto(elemento(pantalla(client, usuario, una), ENTRE_OBRAS))
    assert any(ENTRO_ES in nota for nota in _notas(de_una))


def _notas(filas) -> list[str]:
    return [fila[1] for fila in filas if fila[0] == "Nota"]


def test_lo_pagado_dice_de_quien_es(client, etapas, admin):
    """Con el cuadre, lo de todas las obras del almacén; sin él, solo lo de la obra."""
    una, otra = etapas
    paga(una, "1234.56")
    paga(otra, "777.11")
    de_las_dos = quien_ve(admin, una, otra)
    solo_otra = quien_ve(admin, otra, nombre="solo-otra")
    nota = "Es información: no se resta del costo."

    lado = elemento(pantalla(client, de_las_dos, otra), "[data-cuadre-comun]")
    assert muestra_monto(lado, D("2011.67"))
    assert "De los pedidos de todas las obras del almacén." in lado
    assert _pagado(excel(client, de_las_dos, otra)[1]) == (
        2011.67,
        f"De los pedidos de todas las obras del almacén. {nota}",
    )

    html = pantalla(client, solo_otra, otra)
    aparte = elemento(html, "[data-pagado-aparte]")
    assert muestra_monto(aparte, D("777.11"))
    assert "De los pedidos de Cumbres Etapa 2." in aparte
    assert not muestra_monto(html, D("1234.56"))
    assert not muestra_monto(html, D("2011.67"))
    assert _pagado(excel(client, solo_otra, otra)[1]) == (
        777.11,
        f"De los pedidos de Cumbres Etapa 2. {nota}",
    )


def _pagado(filas) -> tuple:
    (fila,) = [fila for fila in filas if fila[0] == "Pagado de pedidos, con IVA"]
    return fila[1:3]


def test_el_lado_se_anuncia_por_lo_que_trae(client, etapas, admin):
    una, otra = etapas
    solo_otra = quien_ve(admin, otra, nombre="solo-otra")

    completo = pantalla(client, quien_ve(admin, una, otra), otra)
    parcial = pantalla(client, solo_otra, otra)

    lado = r'<aside class="hoja__lado" aria-label="([^",]*)'
    assert re.findall(lado, completo) == ["Cuadre del almacén y nómina"]
    assert re.findall(lado, parcial) == ["Pagado de pedidos y nómina"]


def test_sin_material_movido_lo_dice(client, admin):
    una, otra = etapa("Cumbres Etapa 1"), etapa("Cumbres Etapa 2")
    conectar(una, otra)
    usuario = quien_ve(admin, una, otra)

    tabla = elemento(pantalla(client, usuario, una), ENTRE_OBRAS)
    assert "No hay material que mostrar al 20/10/2026" in tabla
    assert "<table" not in tabla
    (vacio,) = _bloque(excel(client, usuario, una)[1], "Material entre obras")
    assert vacio[0].startswith("No hay material que mostrar al 20/10/2026")


def test_la_pantalla_cuesta_lo_mismo_con_dos_obras_que_con_cuatro(
    client, admin, archivos_en_memoria
):
    una, otra = cumbres_de_siempre(archivos_en_memoria)
    usuario = quien_ve(admin, una, otra)

    def cuesta() -> int:
        pantalla(client, usuario, una)  # llena los cachés
        with CaptureQueriesContext(connection) as hechas:
            pantalla(client, usuario, una)
        return len(hechas)

    con_dos = cuesta()
    for n in (3, 4):
        nueva = etapa(f"Cumbres Etapa {n}")
        conectar(una, nueva)
        con_rol(admin, usuario, nueva.obra, *VE)
        usa(nueva, "1")

    assert len(almacenes.obras(almacenes.de(una.obra))) == 4
    assert cuesta() == con_dos


def test_la_descripcion_distinta_de_una_obra_se_lee_en_su_renglon(client, etapas, admin):
    una, otra = etapas
    otra.obra.insumos.filter(clave=CEMENTO).update(descripcion="Cemento saco")

    del_cemento = elemento(
        pantalla(client, quien_ve(admin, una, otra), una), f"[data-insumo={CEMENTO}]"
    )

    de_una, de_otra = elementos(del_cemento, "[data-obra]")
    assert "Cemento saco" in de_otra
    assert del_cemento.count(una.insumo(CEMENTO).descripcion) == 1  # en la banda
    assert una.insumo(CEMENTO).descripcion not in de_una
