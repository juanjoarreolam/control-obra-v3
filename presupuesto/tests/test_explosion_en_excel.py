"""El Excel de la explosión de insumos: una hoja con lo que la pantalla muestra con las mismas
opciones, armada desde `presupuesto.explosion.explotar` (spec #515, historias 5, 24 y 28).

Arriba, los datos (obra, alcance, versión, fecha y opciones); tras una fila vacía, el encabezado
de la tabla y una fila por insumo y sección, con el presupuesto y la división en columnas
propias; tras otra fila vacía, los subtotales y el total. Las cifras, las del docstring de
`test_explosion_con_opciones.py` (el muro del Edificio 1) y de `test_explosion_de_la_obra.py`
(la obra de dos presupuestos)."""

import datetime
import io
from dataclasses import dataclass
from decimal import ROUND_HALF_UP, Decimal
from html import unescape

import pytest
import time_machine
from django.http import QueryDict
from django.urls import reverse
from openpyxl import load_workbook

from obras.tests.utiles import asignar, crear_obra, crear_usuario
from presupuesto import partidas
from presupuesto.explosion import DeLaObra, DeUnRenglon, Opciones, QuienConsulta, explotar
from presupuesto.tests.utiles import (
    EN_EL_ORDEN_COMUN,
    MUROS_DEL_1,
    archivo_sintetico,
    de_los_cuatro_presupuestos,
    de_otro_archivo,
    edificio,
    modificado_en_opus,
    obra_de_dos_presupuestos,
    prototipo_de_partidas_de_opus,
    publicar_sin_el_peon,
    publicar_sin_el_peon_ni_el_fierrero,
    publicar_sin_salarios,
    publicar_sintetico,
    recursos_con,
    renglon_de_opus,
)
from tests.elementos import elemento, elementos, texto

pytestmark = pytest.mark.django_db

XLSX = "application/vnd.openxmlformats-officedocument.spreadsheetml.sheet"
MURO = 22  # Muro × 40 del Edificio 1
VERTICAL = 3  # «Vivienda vertical», con los tres edificios de `prototipo_de_partidas_de_opus`
MUROS_DEL_3 = 31  # «Muros» del Edificio 3: la versión 2 (`modificado_en_opus`) ya no lo trae
SIN_COSTOS = (
    "Presupuesto",
    "División",
    "En lotes",
    "Clave",
    "Insumo",
    "Tipo",
    "Unidad",
    "Cantidad",
)
CON_COSTOS = (*SIN_COSTOS, "Salario base", "FSR", "A salario base", "A salario real")


@pytest.fixture
def obra():
    return crear_obra()


def _quien(client, rol, obra):
    usuario = crear_usuario(f"{rol}-excel")
    asignar(usuario, rol, obra)
    client.force_login(usuario)
    return client


@dataclass(frozen=True)
class Archivo:
    """Lo que trae el Excel: `datos` (lo de arriba, por su rótulo), `columnas` (el encabezado de
    la tabla), `filas` (un dict por insumo y sección) y `totales` (los del pie, con las mismas
    columnas)."""

    datos: dict
    columnas: tuple
    filas: list[dict]
    totales: list[dict]

    def claves(self) -> list[str]:
        return [f["Clave"] for f in self.filas]

    def fila(self, clave, **seccion) -> dict:
        (fila,) = [
            f
            for f in self.filas
            if f["Clave"] == clave and all(f[c] == v for c, v in seccion.items())
        ]
        return fila

    def total(self, rotulo, **seccion) -> dict:
        (total,) = [
            t
            for t in self.totales
            if t["Insumo"].startswith(rotulo) and all(t[c] == v for c, v in seccion.items())
        ]
        return total

    def celdas(self) -> list:
        return [
            *self.datos.values(),
            *(celda for fila in [*self.filas, *self.totales] for celda in fila.values()),
        ]


def _archivo(respuesta) -> Archivo:
    assert respuesta.status_code == 200
    assert respuesta["Content-Type"] == XLSX
    (hoja,) = load_workbook(io.BytesIO(respuesta.content)).worksheets
    renglones = [tuple(_numero(c) for c in fila) for fila in hoja.iter_rows(values_only=True)]
    bloques = [[]]
    for renglon in renglones:
        if all(celda is None for celda in renglon):
            bloques.append([])
        else:
            bloques[-1].append(renglon)
    datos, (columnas, *filas), *pie = bloques
    columnas = tuple(c for c in columnas if c is not None)
    totales = pie[0] if pie else []
    return Archivo(
        datos={r[0]: r[1] for r in datos},
        columnas=columnas,
        filas=[dict(zip(columnas, f, strict=False)) for f in filas],
        totales=[dict(zip(columnas, t, strict=False)) for t in totales],
    )


def _numero(celda):
    """Una celda numérica, como Decimal (como la escribe Excel, sin redondear de más)."""
    return Decimal(str(celda)) if isinstance(celda, int | float) else celda


def _excel_de_la_pantalla(client, url) -> str:
    """La liga «Exportar a Excel» de la pantalla en `url`."""
    respuesta = client.get(url)
    assert respuesta.status_code == 200
    liga = elemento(respuesta.text, "[data-exportar-a-excel]")
    assert "Exportar a Excel" in texto(liga)
    return unescape(liga.split('href="', 1)[1].split('"', 1)[0])


def _del_renglon(presupuesto, opus_id=MURO) -> str:
    return reverse(
        "presupuesto:explosion", args=[presupuesto.pk, renglon_de_opus(presupuesto, opus_id).pk]
    )


def _de_la_obra(obra) -> str:
    return reverse("presupuesto:explosion_de_la_obra", args=[obra.pk])


def _claves_de_la_pantalla(html) -> list[str]:
    return [
        texto(elemento(fila, "[data-clave]"))
        for fila in elementos(elemento(html, "[data-total]"), "[data-insumo]")
    ]


def test_la_explosion_de_un_renglon_liga_a_su_excel_con_las_opciones_de_la_url(client, obra):
    presupuesto = publicar_sintetico(obra).presupuesto
    publicar_sintetico(obra, modificado_en_opus())
    _quien(client, "compras", obra)
    pantalla = _del_renglon(presupuesto, MUROS_DEL_3) + "?version=1&tipos=2&salario=base"

    liga = _excel_de_la_pantalla(client, pantalla)
    archivo = _archivo(client.get(liga))

    assert liga.split("?")[1] == "version=1&tipos=2&salario=base"
    # La versión 1, no la vigente: en la 2 el renglón ya no está.
    assert archivo.datos["Versión"] == "1, no vigente"
    assert archivo.datos["Tipos de recurso"] == "Mano de obra"
    assert archivo.datos["Mano de obra a"] == "Salario base"
    assert archivo.datos["División"] == "Sin dividir"
    assert archivo.claves() == ["MO-ALB", "MO-PEON"]
    assert archivo.claves() == _claves_de_la_pantalla(client.get(pantalla).text)
    # El control: en la vigente, el mismo renglón no tiene explosión ni Excel.
    en_la_vigente = client.get(liga.replace("version=1&", ""))
    assert en_la_vigente.status_code == 302
    assert en_la_vigente["Location"] == pantalla.replace("version=1&", "")


def _sin_explosion(client, respuesta) -> str:
    """El aviso de la pantalla a la que redirige el Excel de un renglón que no está en la
    versión."""
    assert respuesta.status_code == 302
    pantalla = client.get(respuesta["Location"])
    assert pantalla.status_code == 200
    return texto(elemento(pantalla.text, "[data-sin-explosion]"))


@pytest.mark.parametrize("rol", ["compras", "almacenista"])
def test_el_excel_de_un_renglon_que_no_esta_en_la_version_redirige_a_la_pantalla(client, obra, rol):
    presupuesto = publicar_sintetico(obra).presupuesto
    publicar_sintetico(obra, modificado_en_opus())
    _quien(client, rol, obra)
    excel = _excel_del_renglon(presupuesto, MUROS_DEL_3)

    en_la_vigente = client.get(excel)

    assert en_la_vigente["Location"] == _del_renglon(presupuesto, MUROS_DEL_3)
    assert _sin_explosion(client, en_la_vigente) == (
        "Este renglón no está en la versión 2, así que no tiene explosión."
    )
    # El control: en la versión 1 sí está, con sus filas (y, a quien ve costos, su total).
    en_la_1 = _archivo(client.get(excel + "?version=1"))
    assert {"MO-ALB", "MO-PEON"} <= set(en_la_1.claves())
    if rol == "compras":
        assert all(_importes(en_la_1.total("Total del renglón")))


def test_el_excel_del_renglon_nuevo_en_una_version_anterior_redirige_con_su_consulta(client, obra):
    presupuesto = publicar_sintetico(obra).presupuesto
    publicar_sintetico(obra, modificado_en_opus())
    _quien(client, "compras", obra)
    excel = _excel_del_renglon(presupuesto, 40)

    en_la_1 = client.get(excel + "?version=1&tipos=2")

    assert en_la_1["Location"] == _del_renglon(presupuesto, 40) + "?version=1&tipos=2"
    assert _sin_explosion(client, en_la_1) == (
        "Este renglón no está en la versión 1, así que no tiene explosión."
    )
    # El control: en la vigente sí está, con sus filas y su total.
    en_la_vigente = _archivo(client.get(excel))
    assert {"MO-ALB", "MO-PEON"} <= set(en_la_vigente.claves())
    assert all(_importes(en_la_vigente.total("Total del renglón")))


def test_quien_no_ve_presupuestos_recibe_403_y_no_la_redireccion(client, obra):
    presupuesto = publicar_sintetico(obra).presupuesto
    publicar_sintetico(obra, modificado_en_opus())
    excel = _excel_del_renglon(presupuesto, MUROS_DEL_3)

    assert _quien(client, "recursos-humanos", obra).get(excel).status_code == 403
    assert _quien(client, "compras", obra).get(excel).status_code == 302


def test_el_excel_del_renglon_trae_sus_datos_sus_filas_y_su_total(client, obra):
    presupuesto = publicar_sintetico(obra).presupuesto
    _quien(client, "compras", obra)

    archivo = _archivo(client.get(_excel_de_la_pantalla(client, _del_renglon(presupuesto))))

    assert archivo.datos["Obra"] == obra.nombre
    assert (
        archivo.datos["Alcance"] == f"{presupuesto.nombre} › {renglon_de_opus(presupuesto, MURO)}"
    )
    assert archivo.datos["Versión"] == "vigente (1)"
    assert archivo.datos["Tipos de recurso"] == (
        "Material, Mano de obra, Herramienta, Equipo con costo horario"
    )
    assert archivo.datos["Mano de obra a"] == "Ambos"
    assert archivo.columnas == CON_COSTOS
    assert archivo.claves() == ["EQ-REV", "HE-MEN", "MAT-ARE", "MAT-CEM", "MO-ALB", "MO-PEON"]
    albanil = archivo.fila("MO-ALB")
    assert (albanil["Presupuesto"], albanil["División"]) == (None, None)
    assert [albanil[c] for c in CON_COSTOS[5:]] == [
        "Mano de Obra",
        "jor",
        Decimal("4"),
        Decimal("369.14"),
        Decimal("1.3545"),
        Decimal("1476.56"),
        Decimal("2000"),
    ]
    herramienta = archivo.fila("HE-MEN")
    assert herramienta["Cantidad"] == "en porcentaje"
    assert herramienta["A salario real"] == Decimal("96")
    # Lo que no es mano de obra, sin salario.
    assert archivo.fila("MAT-CEM")["Salario base"] is None
    total = archivo.total("Total del renglón")
    assert (total["A salario base"], total["A salario real"]) == (
        Decimal("3686.36"),
        Decimal("4536"),
    )


def _con_partidas(obra, presupuestos):
    """Hace partida de control «Muros» del Edificio 1 de la vivienda (que se replica en sus otros
    lotes) y «Muros» del Edificio 1 de la urbanización (renglón 21)."""
    vivienda, urbanizacion = presupuestos
    control = crear_usuario(f"control-{obra.pk}")
    asignar(control, "control-de-obra", obra)
    partidas.elegir(control, vivienda, [renglon_de_opus(vivienda, edificio(1) + 200)])
    partidas.elegir(control, urbanizacion, [renglon_de_opus(urbanizacion, 21)])
    return vivienda, urbanizacion


def _explotar(alcance, consulta, *, costos=True, bolsa=True):
    consulta = QueryDict(consulta)
    if not isinstance(alcance, DeUnRenglon):
        alcance = DeLaObra.de_la_consulta(alcance, consulta)
    return explotar(alcance, Opciones.de_la_consulta(consulta), QuienConsulta(costos, bolsa))


def _importes(fila) -> tuple:
    return (fila["A salario base"], fila["A salario real"])


def _a_centavos(importes) -> tuple:
    return tuple(
        None if cifra is None else cifra.quantize(Decimal("0.01"), ROUND_HALF_UP)
        for cifra in (importes.a_salario_base, importes.a_salario_real)
    )


def _subtotales(del_presupuesto) -> list:
    """Los subtotales de las secciones de un presupuesto de la obra dividida, en su orden."""
    explosion = del_presupuesto.explosion
    if explosion.secciones:
        return [s.subtotal for s in explosion.secciones]
    grupos = [
        *explosion.partidas,
        *(g for lote in explosion.lotes for g in lote.filas),
        *([explosion.sin_partida] if explosion.sin_partida else []),
    ]
    return [g.subtotal for g in grupos]


@pytest.mark.parametrize("division", ["partida-de-opus", "concepto", "partida-de-control"])
def test_la_obra_dividida_tiene_las_filas_y_los_totales_de_la_pantalla(client, obra, division):
    vivienda, urbanizacion = _con_partidas(obra, obra_de_dos_presupuestos(obra))
    _quien(client, "compras", obra)
    consulta = f"division={division}&tipos=1&tipos=2"

    archivo = _archivo(
        client.get(_excel_de_la_pantalla(client, _de_la_obra(obra) + "?" + consulta))
    )

    explosion = _explotar(obra, consulta)
    assert archivo.datos["División"] == dict(
        [("partida-de-opus", "Por partida de Opus"), ("concepto", "Por concepto")]
    ).get(division, "Por partida de control")
    assert archivo.datos["Presupuestos"] == f"{vivienda.nombre}, {urbanizacion.nombre}"
    # Cada presupuesto con varias secciones; un insumo sale una vez por presupuesto y sección.
    for presupuesto in (vivienda, urbanizacion):
        suyas = [f for f in archivo.filas if f["Presupuesto"] == presupuesto.nombre]
        secciones = [(f["División"], f["Clave"]) for f in suyas]
        assert len(set(secciones)) == len(secciones)
        assert len({f["División"] for f in suyas}) >= 2 or presupuesto == urbanizacion
    # Sumando sus filas, cada insumo da la cantidad completa de la pantalla sin dividir (los
    # jornales de albañil: 38.53012, que la pantalla muestra como 38.5301).
    assert sorted({f["Clave"] for f in archivo.filas}) == [f.clave for f in explosion.filas]
    for fila in explosion.filas:
        suyas = [f["Cantidad"] for f in archivo.filas if f["Clave"] == fila.clave]
        assert sum(suyas) == fila.cantidad
    assert sum(f["Cantidad"] for f in archivo.filas if f["Clave"] == "MO-ALB") == Decimal(
        "38.53012"
    )
    # Los subtotales de las secciones, los de los presupuestos y el total, los de la pantalla.
    subtotales = [_importes(t) for t in archivo.totales if t["Insumo"] == "Subtotal"]
    assert subtotales == [
        _a_centavos(subtotal) for p in explosion.por_presupuesto for subtotal in _subtotales(p)
    ]
    assert len(subtotales) >= 4
    assert _importes(archivo.total("Total de la obra")) == _a_centavos(explosion.total)
    for suyo in explosion.por_presupuesto:
        subtotal = archivo.total("Subtotal del presupuesto", Presupuesto=suyo.presupuesto.nombre)
        assert _importes(subtotal) == _a_centavos(suyo.explosion.total)


def test_por_partida_de_opus_cada_fila_dice_su_presupuesto_y_su_seccion(client, obra):
    vivienda, urbanizacion = obra_de_dos_presupuestos(obra)
    _quien(client, "compras", obra)
    pantalla = _de_la_obra(obra) + "?division=partida-de-opus"

    archivo = _archivo(client.get(_excel_de_la_pantalla(client, pantalla)))

    def jornales(presupuesto):
        return [
            (f["División"], f["Cantidad"])
            for f in archivo.filas
            if f["Presupuesto"] == presupuesto.nombre and f["Clave"] == "MO-ALB"
        ]

    # Las secciones y los jornales de `test_explosion_de_la_obra`, completos.
    assert jornales(vivienda) == [
        ("Cimentación", Decimal("3.6")),
        ("Muros", Decimal("18.1")),
        ("Azotea", Decimal("0.7")),
        ("Sin partida de Opus", Decimal("0.5")),
        ("Fuera de los lotes", Decimal("0.03")),
    ]
    assert jornales(urbanizacion) == [("Vivienda vertical", Decimal("15.60012"))]
    muros = archivo.total("Subtotal", Presupuesto=vivienda.nombre, División="Muros")
    assert muros["A salario real"] > 0


def test_por_partida_de_control_en_varios_lotes_la_seccion_dice_el_lote(client, obra):
    vivienda, urbanizacion = _con_partidas(obra, obra_de_dos_presupuestos(obra))
    _quien(client, "compras", obra)
    pantalla = _de_la_obra(obra) + "?division=partida-de-control&tipos=2"

    archivo = _archivo(client.get(_excel_de_la_pantalla(client, pantalla)))

    secciones = {(f["Presupuesto"], f["División"]) for f in archivo.filas}
    assert secciones == {
        (vivienda.nombre, f"Entrega de Edificio {n} › Muros") for n in (1, 2, 3)
    } | {
        (vivienda.nombre, "Sin partida de control"),
        (urbanizacion.nombre, "Muros"),
        (urbanizacion.nombre, "Sin partida de control"),
    }


def test_con_un_tipo_desmarcado_sus_insumos_no_estan_en_el_archivo(client, obra):
    obra_de_dos_presupuestos(obra)
    _quien(client, "compras", obra)

    solo_material = _archivo(
        client.get(_excel_de_la_pantalla(client, _de_la_obra(obra) + "?tipos=1"))
    )
    dividido = _archivo(
        client.get(_excel_de_la_pantalla(client, _de_la_obra(obra) + "?tipos=1&division=concepto"))
    )
    todo = _archivo(client.get(_excel_de_la_pantalla(client, _de_la_obra(obra))))

    assert solo_material.datos["Tipos de recurso"] == "Material"
    assert solo_material.claves() == ["MAT-ARE", "MAT-CEM", "MAT-GRA"]
    # El total, solo del material (`test_explosion_de_la_obra`).
    assert solo_material.total("Total de la obra")["A salario real"] == Decimal("83319.03")
    assert {f["Clave"] for f in dividido.filas} == {"MAT-ARE", "MAT-CEM", "MAT-GRA"}
    # El control: sin filtro, la mano de obra sí sale.
    assert "MO-ALB" in todo.claves()
    assert "MAT-CEM" in todo.claves()


def test_quien_no_ve_costos_descarga_las_cantidades_sin_importes_ni_salarios(client, obra):
    presupuesto = publicar_sintetico(obra).presupuesto
    pantalla = _del_renglon(presupuesto) + "?division=concepto"

    con_costos = _archivo(
        client.get(_excel_de_la_pantalla(_quien(client, "compras", obra), pantalla))
    )
    sin_costos = _archivo(
        client.get(_excel_de_la_pantalla(_quien(client, "almacenista", obra), pantalla))
    )

    assert con_costos.columnas == CON_COSTOS
    assert sin_costos.columnas == SIN_COSTOS
    # Las cantidades sí: los jornales y, al pie, la del concepto (Muro × 40 m2).
    assert sin_costos.fila("MO-ALB")["Cantidad"] == Decimal("4")
    concepto = sin_costos.total("Subtotal")
    assert (concepto["Unidad"], concepto["Cantidad"]) == ("m2", Decimal("40"))
    # Ni salarios, ni FSR, ni importes, ni totales; con costos, los mismos sí.
    montos = {Decimal("369.14"), Decimal("1.3545"), Decimal("1476.56"), Decimal("2000")}
    montos |= {Decimal("4536"), Decimal("3686.36")}
    assert montos <= set(con_costos.celdas())
    assert not montos & set(sin_costos.celdas())
    assert [t["Insumo"] for t in sin_costos.totales] == ["Subtotal"]


def test_a_quien_no_ve_la_bolsa_lo_que_va_en_porcentaje_le_sale_sin_importe(client, obra):
    presupuesto = publicar_sintetico(obra).presupuesto
    pantalla = _del_renglon(presupuesto)

    con_bolsa = _archivo(
        client.get(_excel_de_la_pantalla(_quien(client, "compras", obra), pantalla))
    )
    sin_bolsa = _archivo(
        client.get(_excel_de_la_pantalla(_quien(client, "residente", obra), pantalla))
    )

    herramienta = sin_bolsa.fila("HE-MEN")
    assert _importes(herramienta) == ("bolsa de la obra", "bolsa de la obra")
    assert Decimal("96") not in sin_bolsa.celdas()
    # El total, sin la herramienta, y lo dice.
    total = sin_bolsa.total("Total del renglón sin lo que va en porcentaje")
    assert _importes(total) == (Decimal("3590.36"), Decimal("4440"))
    # El control: a quien ve la bolsa, la herramienta con su importe y en el total; y la misma
    # persona sin la bolsa ve los importes de lo demás.
    assert con_bolsa.fila("HE-MEN")["A salario real"] == Decimal("96")
    assert _importes(con_bolsa.total("Total del renglón")) == (Decimal("3686.36"), Decimal("4536"))
    assert sin_bolsa.fila("MO-ALB")["A salario real"] == Decimal("2000")


def _excel_del_renglon(presupuesto, opus_id) -> str:
    renglon = renglon_de_opus(presupuesto, opus_id)
    return reverse("presupuesto:explosion_excel", args=[presupuesto.pk, renglon.pk])


def _excel_de_la_obra(obra) -> str:
    return reverse("presupuesto:explosion_de_la_obra_excel", args=[obra.pk])


@pytest.mark.parametrize("de", ["renglon", "obra"])
def test_quien_no_ve_presupuestos_no_descarga_el_excel_y_quien_si_lo_descarga(client, obra, de):
    vivienda, _ = obra_de_dos_presupuestos(obra)
    url = _excel_del_renglon(vivienda, edificio(1)) if de == "renglon" else _excel_de_la_obra(obra)

    sin_presupuestos = _quien(client, "recursos-humanos", obra).get(url)
    con_presupuestos = _quien(client, "compras", obra).get(url)

    assert sin_presupuestos.status_code == 403
    assert con_presupuestos.status_code == 200
    assert "MO-ALB" in _archivo(con_presupuestos).claves()


def test_el_excel_de_la_obra_a_quien_no_ve_costos_trae_las_cantidades_sin_importes(client, obra):
    obra_de_dos_presupuestos(obra)

    con_costos = _archivo(_quien(client, "compras", obra).get(_excel_de_la_obra(obra)))
    sin_costos = _archivo(_quien(client, "almacenista", obra).get(_excel_de_la_obra(obra)))
    dividido = _archivo(client.get(_excel_de_la_obra(obra) + "?division=partida-de-opus"))

    assert sin_costos.columnas == SIN_COSTOS
    assert con_costos.columnas == CON_COSTOS
    # Las cantidades de la obra sí (la tabla de `test_explosion_de_la_obra`).
    assert sin_costos.fila("MO-ALB")["Cantidad"] == Decimal("38.53012")
    assert sin_costos.fila("MAT-GRA")["Cantidad"] == Decimal("180.006")
    # Ni salarios, ni FSR, ni importes, ni totales; con costos, los mismos sí.
    montos = {Decimal("369.14"), Decimal("1.3545"), Decimal("19265.06"), Decimal("14223.01")}
    assert montos <= set(con_costos.celdas())
    assert not montos & set(sin_costos.celdas())
    assert not montos & set(dividido.celdas())
    assert sin_costos.totales == []
    assert dividido.totales == []
    assert dividido.fila("MO-ALB", División="Muros")["Cantidad"] == Decimal("18.1")


def test_el_excel_de_la_obra_a_quien_no_ve_la_bolsa_deja_lo_de_porcentaje_fuera(client, obra):
    obra_de_dos_presupuestos(obra)
    url = _excel_de_la_obra(obra) + "?tipos=3&tipos=2"

    con_bolsa = _archivo(_quien(client, "compras", obra).get(url))
    sin_bolsa = _archivo(_quien(client, "residente", obra).get(url))

    herramienta = sin_bolsa.fila("HE-MEN")
    assert _importes(herramienta) == ("bolsa de la obra", "bolsa de la obra")
    # La herramienta: $2.40 por m2 de muro y $0.24 por m2 de firme, de 312 y 733.012 m2.
    assert Decimal("924.72") not in sin_bolsa.celdas()
    # Solo la mano de obra: 38.53012 jornales de cada categoría por $800, y lo dice.
    total = sin_bolsa.total("Total de la obra sin lo que va en porcentaje")
    assert total["A salario real"] == Decimal("30824.10")
    assert "bolsa de la obra" in sin_bolsa.datos["Nota"]
    # El control: a quien ve la bolsa, la herramienta con su importe y dentro del total.
    assert con_bolsa.fila("HE-MEN")["A salario real"] == Decimal("924.72")
    (total,) = [t for t in con_bolsa.totales if t["Insumo"] == "Total de la obra"]
    assert total["A salario real"] == Decimal("31748.82")
    assert "Nota" not in con_bolsa.datos


def test_en_una_version_sin_salarios_el_pie_dice_no_disponible_y_la_nota_que_publicar(client, obra):
    """El muro (Muro × 40) por concepto y solo mano de obra: $3,200.00 a salario real ($80.00 por
    m2) y, con salarios, $2,350.36 a salario base ($58.76 por m2)."""
    con = publicar_sintetico(obra).presupuesto
    sin = publicar_sintetico(obra, de_otro_archivo(mano_de_obra=[])).presupuesto
    _quien(client, "compras", obra)
    consulta = "?division=concepto&tipos=2"

    sin_salarios = _archivo(client.get(_excel_de_la_pantalla(client, _del_renglon(sin) + consulta)))
    con_salarios = _archivo(client.get(_excel_de_la_pantalla(client, _del_renglon(con) + consulta)))

    assert _importes(sin_salarios.total("Subtotal")) == ("no disponible", Decimal("3200"))
    assert _importes(sin_salarios.total("Mano de obra por m2")) == ("no disponible", Decimal("80"))
    assert _importes(sin_salarios.total("Total del renglón")) == ("no disponible", Decimal("3200"))
    assert "publicar otra versión" in sin_salarios.datos["Nota"]
    # El control: con salarios, las cifras a salario base y sin la nota.
    assert _importes(con_salarios.total("Subtotal")) == (Decimal("2350.36"), Decimal("3200"))
    assert _importes(con_salarios.total("Mano de obra por m2")) == (Decimal("58.76"), Decimal("80"))
    assert "Nota" not in con_salarios.datos


def test_la_nota_dice_la_causa_de_cada_version_como_la_pantalla(client, obra):
    """Spec #566: la versión sin la fila del peón lo nombra y habla de Opus; la publicada sin
    ningún salario, del importador. En la obra, cada presupuesto con la suya."""
    completo = publicar_sintetico(obra).presupuesto
    ninguno = publicar_sin_salarios(obra, "Urbanización Norte").presupuesto
    sin_peon = publicar_sin_el_peon(obra, "Cumbres").presupuesto
    _quien(client, "compras", obra)

    def nota(url):
        return _archivo(client.get(_excel_de_la_pantalla(client, url))).datos.get("Nota")

    en_opus = nota(_del_renglon(sin_peon))
    anterior = nota(_del_renglon(ninguno))
    de_la_obra = nota(_de_la_obra(obra))

    assert "«Peón» (MO-PEON)" in en_opus
    assert "en Opus" in en_opus
    assert "Albañil" not in en_opus
    assert "importador" not in en_opus
    assert "antes de que el importador leyera salarios" in anterior
    assert "importador de hoy" in anterior
    assert "Opus" not in anterior
    assert "Peón" not in anterior
    assert (
        f"«{ninguno.nombre}» (versión 1) se publicó antes de que el importador leyera salarios"
        in de_la_obra
    )
    assert (
        f"a «{sin_peon.nombre}» (versión 1) le falta en Opus el salario base de «Peón»"
        in de_la_obra
    )
    assert completo.nombre not in de_la_obra
    # El control: la versión completa no lleva nota.
    assert nota(_del_renglon(completo)) is None


def test_la_nota_del_excel_es_el_aviso_de_la_pantalla_palabra_por_palabra(client, obra):
    """El texto vive en un solo lugar (`presupuesto.notas`): la «Nota» del Excel y el aviso de la
    pantalla dicen lo mismo, en la explosión de un renglón (cada causa) y en la de la obra."""
    ninguno = publicar_sin_salarios(obra, "Urbanización Norte").presupuesto
    los_dos = publicar_sin_el_peon_ni_el_fierrero(obra, "Cumbres").presupuesto
    _quien(client, "compras", obra)
    pantallas = [_del_renglon(ninguno), _del_renglon(los_dos, MUROS_DEL_1), _de_la_obra(obra)]

    avisos = [texto(elemento(client.get(url).text, "[data-sin-salarios]")) for url in pantallas]
    notas = [
        _archivo(client.get(_excel_de_la_pantalla(client, url))).datos["Nota"] for url in pantallas
    ]

    assert notas == avisos
    # El control: son tres avisos distintos, cada uno con lo suyo.
    assert avisos[0].startswith("La versión 1 se publicó antes de que el importador leyera")
    assert avisos[1].startswith("A «Fierrero» (MO-FIE) y «Peón» (MO-PEON) les falta el salario")
    assert avisos[2].startswith("La cifra de la obra a salario base no está disponible: a «Cum")


# 23:30 del 13/11/2026 en la obra (America/Mexico_City): en UTC ya es el 14.
_DE_NOCHE = datetime.datetime(2026, 11, 14, 5, 30, tzinfo=datetime.UTC)


@pytest.mark.parametrize("de", ["renglon", "obra"])
def test_la_fecha_del_archivo_es_la_del_dia_en_la_obra(client, obra, de):
    vivienda, _ = obra_de_dos_presupuestos(obra)
    _quien(client, "compras", obra)
    url = _excel_del_renglon(vivienda, edificio(1)) if de == "renglon" else _excel_de_la_obra(obra)

    with time_machine.travel(_DE_NOCHE, tick=False):
        archivo = _archivo(client.get(url))

    assert archivo.datos["Fecha"].date() == datetime.date(2026, 11, 13)
    # El control: la fecha sigue al reloj; por la tarde del 14 en la obra, el 14.
    with time_machine.travel(_DE_NOCHE + datetime.timedelta(hours=18), tick=False):
        assert _archivo(client.get(url)).datos["Fecha"].date() == datetime.date(2026, 11, 14)


def test_por_concepto_cada_seccion_tiene_su_division_y_dice_de_cuantos_lotes_viene(client, obra):
    """El prototipo de `test_explosion_dividida.py` con el muro de «Muros» del Edificio 2 en
    piezas: el mismo lugar con otra unidad es otra sección, y en el Excel otra «División»."""
    presupuesto = prototipo_de_partidas_de_opus(obra, muro_en_piezas_en=(2,))
    _quien(client, "compras", obra)
    pantalla = _del_renglon(presupuesto, VERTICAL) + "?division=concepto&tipos=2"

    archivo = _archivo(client.get(_excel_de_la_pantalla(client, pantalla)))

    def jornales(division):
        return [
            f["Cantidad"]
            for f in archivo.filas
            if f["División"] == division and f["Clave"] == "MO-ALB"
        ]

    # 120 m2 de muro (Edificios 1 y 3) y 60 piezas (Edificio 2), 0.1 jornales por unidad.
    assert jornales("Muros › Muro de block (m2)") == [Decimal("12")]
    assert jornales("Muros › Muro de block (pza)") == [Decimal("6")]
    # Lo que no viene de los tres lotes lo dice, en las filas y en su subtotal; lo que sí, no.
    lotes = {f["División"]: f["En lotes"] for f in archivo.filas}
    assert lotes["Muros › Muro de block (m2)"] == "2 de 3"
    assert lotes["Muros › Muro de block (pza)"] == "1 de 3"
    assert lotes["Azotea › Muro de block"] == "1 de 3"
    assert lotes["Cimentación › Firme de concreto"] is None
    subtotal = archivo.total("Subtotal", División="Muros › Muro de block (pza)")
    assert subtotal["En lotes"] == "1 de 3"


def test_el_excel_de_una_obra_sin_presupuestos_rotula_el_total_de_la_obra(client, obra):
    con_presupuestos = crear_obra("Con presupuestos")
    presupuesto = publicar_sintetico(con_presupuestos).presupuesto
    usuario = crear_usuario("compras-de-las-dos")
    asignar(usuario, "compras", obra)
    asignar(usuario, "compras", con_presupuestos)
    client.force_login(usuario)

    archivo = _archivo(client.get(_excel_de_la_obra(obra)))

    assert archivo.datos["Alcance"] == "La obra"
    assert archivo.datos["Presupuestos"] == "ninguno publicado"
    assert archivo.filas == []
    assert [t["Insumo"] for t in archivo.totales] == ["Total de la obra"]
    # El control: el de un renglón, de la misma persona, dice «Total del renglón».
    del_renglon = _archivo(client.get(_excel_del_renglon(presupuesto, MURO)))
    assert [t["Insumo"] for t in del_renglon.totales] == ["Total del renglón"]


def test_por_concepto_con_solo_mano_de_obra_el_pie_trae_el_precio_por_unidad(client, obra):
    presupuesto = publicar_sintetico(obra).presupuesto
    _quien(client, "compras", obra)
    pantalla = _del_renglon(presupuesto) + "?division=concepto&tipos=2&salario=base"

    archivo = _archivo(client.get(_excel_de_la_pantalla(client, pantalla)))

    # El muro: 4 jornales de cada categoría en 40 m2; a salario base, 2,350.36 / 40 = 58.759.
    precio = archivo.total("Mano de obra por m2")
    assert _importes(precio) == (Decimal("58.76"), None)
    assert _importes(archivo.total("Subtotal")) == (Decimal("2350.36"), None)
    # El control: con todos los tipos no hay precio de mano de obra por unidad.
    todos = _archivo(
        client.get(_excel_de_la_pantalla(client, _del_renglon(presupuesto) + "?division=concepto"))
    )
    assert [t["Insumo"] for t in todos.totales] == ["Subtotal", "Total del renglón"]


# La herramienta menor (HE-MEN, `(%)mo`) traída de tipo 2: va en porcentaje, sin jornales. El muro
# del Edificio 1: $2,350.36 y $3,200.00 de mano de obra con jornales, más $96.00 de la herramienta.
def _con_la_herramienta_de_mano_de_obra(**cambios) -> bytes:
    return archivo_sintetico(recursos=recursos_con("HE-MEN", TipoRecurso=2), **cambios)


def test_el_precio_por_unidad_del_excel_deja_fuera_la_herramienta_de_mano_de_obra(client, obra):
    presupuesto = publicar_sintetico(obra, _con_la_herramienta_de_mano_de_obra()).presupuesto
    _quien(client, "compras", obra)
    pantalla = _del_renglon(presupuesto) + "?division=concepto&tipos=2"

    archivo = _archivo(client.get(_excel_de_la_pantalla(client, pantalla)))

    assert _importes(archivo.total("Mano de obra por m2")) == (Decimal("58.76"), Decimal("80"))
    # Lo que va en porcentaje sigue en su fila y en el subtotal.
    assert _importes(archivo.fila("HE-MEN")) == (Decimal("96"), Decimal("96"))
    assert _importes(archivo.total("Subtotal")) == (Decimal("2446.36"), Decimal("3296"))


def test_sin_salarios_el_precio_a_salario_real_del_excel_deja_fuera_la_herramienta(client, obra):
    con = publicar_sintetico(obra, _con_la_herramienta_de_mano_de_obra()).presupuesto
    sin = publicar_sintetico(
        obra, de_otro_archivo(recursos=recursos_con("HE-MEN", TipoRecurso=2), mano_de_obra=[])
    ).presupuesto
    _quien(client, "compras", obra)
    consulta = "?division=concepto&tipos=2"

    sin_salarios = _archivo(client.get(_excel_de_la_pantalla(client, _del_renglon(sin) + consulta)))
    con_salarios = _archivo(client.get(_excel_de_la_pantalla(client, _del_renglon(con) + consulta)))

    assert _importes(sin_salarios.total("Mano de obra por m2")) == ("no disponible", Decimal("80"))
    # El control: con salarios, el mismo precio a salario base.
    assert _importes(con_salarios.total("Mano de obra por m2"))[0] == Decimal("58.76")


def test_la_nota_nombra_en_plural_a_las_categorias_sin_salario(client, obra):
    """Spec #566: «Muros» del Edificio 1 con el acero usa al albañil (con salario), al peón y al
    fierrero (sin él). En la obra, junto a un presupuesto al que solo le falta el del peón."""
    los_dos = publicar_sin_el_peon_ni_el_fierrero(obra, "Cumbres").presupuesto
    sin_peon = publicar_sin_el_peon(obra, "Urbanización Norte").presupuesto
    _quien(client, "compras", obra)

    def nota(url):
        return _archivo(client.get(_excel_de_la_pantalla(client, url))).datos["Nota"]

    del_renglon = nota(_del_renglon(los_dos, MUROS_DEL_1))
    de_la_obra = nota(_de_la_obra(obra))

    los_que_faltan = "«Fierrero» (MO-FIE) y «Peón» (MO-PEON)"
    assert f"A {los_que_faltan} les falta el salario base en Opus" in del_renglon
    assert "hay que capturar sus salarios en Opus" in del_renglon
    assert "Albañil" not in del_renglon
    assert (
        f"le falta en Opus el salario base de {los_que_faltan} (hay que capturarlos en Opus,"
        in de_la_obra
    )
    # El control: con una sola categoría, en singular.
    assert "le falta en Opus el salario base de «Peón» (MO-PEON) (hay que capturarlo en" in (
        de_la_obra
    )
    assert "hay que capturar su salario en Opus" in nota(_del_renglon(sin_peon))


@pytest.mark.parametrize("de", ["renglon", "obra"])
def test_a_quien_no_ve_costos_el_excel_no_le_trae_la_nota_de_los_salarios(client, obra, de):
    ninguno = publicar_sin_salarios(obra).presupuesto
    url = _excel_del_renglon(ninguno, MURO) if de == "renglon" else _excel_de_la_obra(obra)

    sin_costos = _archivo(_quien(client, "almacenista", obra).get(url + "?salario=base"))
    con_costos = _archivo(_quien(client, "compras", obra).get(url + "?salario=base"))

    assert "Nota" not in sin_costos.datos
    # El control: el archivo sí trae sus jornales, y a compras sí le lleva la nota.
    assert "MO-PEON" in sin_costos.claves()
    assert "antes de que el importador leyera salarios" in con_costos.datos["Nota"]


# El orden común de los presupuestos de una obra (spec #572, `EN_EL_ORDEN_COMUN`), con los de
# `de_los_cuatro_presupuestos`.


def _sin_repetir(nombres) -> list[str]:
    return list(dict.fromkeys(nombres))


def test_el_excel_de_la_obra_nombra_y_divide_los_presupuestos_en_el_orden_comun(client, obra):
    publicados = de_los_cuatro_presupuestos(obra)
    _quien(client, "compras", obra)
    # Marcados en un orden que no es el común ni el de alta: seguir el de la URL daría otro.
    marcados_en_la_url = ("Accesos", "Prototipo 10", "Prototipo 2")
    sin_banquetas = "&".join(f"presupuestos={publicados[n].pk}" for n in marcados_en_la_url)

    sin_dividir = _archivo(client.get(_excel_de_la_obra(obra)))
    dividido = _archivo(client.get(_excel_de_la_obra(obra) + "?division=concepto"))
    tres = _archivo(client.get(f"{_excel_de_la_obra(obra)}?division=concepto&{sin_banquetas}"))

    assert sin_dividir.datos["Presupuestos"] == ", ".join(EN_EL_ORDEN_COMUN)
    assert _sin_repetir(f["Presupuesto"] for f in dividido.filas) == EN_EL_ORDEN_COMUN
    subtotales = [
        t["Presupuesto"] for t in dividido.totales if t["Insumo"] == "Subtotal del presupuesto"
    ]
    assert subtotales == EN_EL_ORDEN_COMUN
    assert tres.datos["Presupuestos"] == ", ".join(EN_EL_ORDEN_COMUN[:3])
    assert _sin_repetir(f["Presupuesto"] for f in tres.filas) == EN_EL_ORDEN_COMUN[:3]
    # Control: sin «Banquetas» marcado, ninguna celda la nombra.
    assert not any("Banquetas" in str(celda) for celda in tres.celdas())
