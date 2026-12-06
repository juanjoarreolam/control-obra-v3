"""La rejilla de captura de la hoja de avance en Chromium (#26, spec #20): los datos de las pruebas
en navegador y lo que la prueba hace y lee en la página (static/js/rejilla-de-avance.js).

    treinta(obra, control) -> datos          -> una hoja de 30 partidas en el lote «Edificio A»
    pb_y_n1(obra, control) -> datos          -> PB con 3 capturables y 1 pendiente, y N1 con 2
    abrir(navegador, quien, datos, ancho=LAPTOP, alto=None, dedo=False) -> pagina
    renglon(pagina, partida) -> localizador
    hoy(pagina, partida) -> localizador      -> el campo «Hoy» que se ve en el renglón
    escribir(pagina, partida, texto)
    nuevo(pagina, partida) / delta(...) / aviso(...) -> str
    en_modo(pagina, "cantidad" | "porcentaje")
    registrar(pagina) -> localizador         -> el botón «Registrar avance (N)»
    resumen(pagina) -> str                   -> el resumen del panel
    con_foto_y_maistro(pagina, datos, archivos_en_memoria)
                                             -> sube una foto (el bucket en memoria, que la CSP
                                                admite con `admitir_el_bucket`) y elige el maistro
    mandar(pagina)                           -> oprime «Registrar avance» y espera la respuesta
    paso(partida) -> int                     -> el % de hoy de la partida en su lote

**La hoja de treinta** (`treinta`), en el orden del presupuesto:

- PB, conceptos de «CIMENTACION EDIFICIO»: `a`, `c`, `d` y `e` de 40 M2; `f` de 51.80 M3;
  `g` de 1 M3; `i` de 5 PZA; `j` de 100 M2; `k` de 498.80 M2 y `l` de 2,494.00 M2.
- N1: `b`, el agrupador «MURO N2», sin medida, y `m`, de 2,494.50 M2 («LOSA N1»).
- N1 y N2: 18 de relleno (`relleno`), con nombres largos de Opus, en M2, M3 y PZA.
"""

from decimal import Decimal as D
from types import SimpleNamespace

from playwright.sync_api import expect

from avance import capturas
from avance.tests.rejilla import url
from avance.tests.utiles import de_la_rejilla, opus_de_la_rejilla, renglon_de_la_rejilla
from presupuesto.tests.utiles import publicar_sintetico
from tests.bucket_en_el_navegador import con_el_bucket_en_memoria, fotos
from tests.navegador import LAPTOP
from tests.navegador import abrir as abrir_la_pagina

_LARGOS = [
    "CIMBRA APARENTE EN LOSA DE ENTREPISO CON TRIPLAY DE PINO DE 16 MM, INCLUYE DESCIMBRADO",
    'CONCRETO PREMEZCLADO F\u00b4C=250 KG/CM2 TMA 3/4" BOMBEADO EN LOSA, INCLUYE VIBRADO Y CURADO',
    "ACERO DE REFUERZO FY=4200 KG/CM2 DEL NO. 3 AL NO. 6, INCLUYE HABILITADO Y AMARRES",
    "MURO DE BLOCK HUECO DE CONCRETO DE 15X20X40 CM ASENTADO CON MORTERO CEMENTO ARENA 1:4",
    "IMPERMEABILIZACION PREFABRICADA APP DE 4 MM CON ACABADO GRAVILLA, INCLUYE PRIMARIO",
    "REGISTRO SANITARIO DE 40X60 CM CON MURO DE TABIQUE Y TAPA DE CONCRETO, INCLUYE MARCO",
]
_UNIDADES = [("M2", "36.50"), ("M3", "51.80"), ("PZA", "12"), ("M2", "2494.50"), ("M3", "7.25")]


def _concepto(nombre, unidad, cantidad):
    return (nombre, unidad, cantidad, str(D(cantidad) * 200), "0")


def _relleno(desde: int, cuantos: int):
    return [
        _concepto(f"{_LARGOS[i % len(_LARGOS)]} ({i + 1})", *_UNIDADES[i % len(_UNIDADES)])
        for i in range(desde, desde + cuantos)
    ]


PB = [
    ("a", "CONCRETO EN ZAPATAS AISLADAS", "M2", "40"),
    ("c", "PLANTILLA DE CONCRETO POBRE", "M2", "40"),
    ("d", "FIRME DE CONCRETO EN BANQUETA", "M2", "40"),
    ("e", "CIMBRA COMUN EN CONTRATRABES", "M2", "40"),
    ("f", "CONCRETO EN CONTRATRABES", "M3", "51.80"),
    ("g", "CONCRETO EN DADOS", "M3", "1"),
    ("i", "ANCLAS DE ACERO", "PZA", "5"),
    ("j", "RELLENO COMPACTADO", "M2", "100"),
    ("k", "LOSA DE CIMENTACION", "M2", "498.80"),
    ("l", "MEJORAMIENTO DE TERRENO", "M2", "2494.00"),
]


def treinta(obra, control, **opciones) -> SimpleNamespace:
    """La hoja de treinta partidas (ver arriba) con un residente que captura y el maistro «Maistro
    A»; cada partida, en el atributo de su letra; las de relleno, en `relleno`. `opciones`: las
    de `de_la_rejilla` (`con_lotes`, `residente`)."""
    agrupadores = [
        ("", "CIMENTACION EDIFICIO", [_concepto(n, u, c) for _, n, u, c in PB]),
        ("M-02", "MURO N2", [_concepto("MURO DE BLOCK", "M2", "10")]),
        ("", "LOSA N1", [_concepto("FIRME DE LOSA", "M2", "2494.50"), *_relleno(0, 8)]),
        ("", "LOSA N2", _relleno(8, 10)),
    ]
    elegidos = [renglon_de_la_rejilla(1, j) for j in range(1, len(PB) + 1)]
    elegidos += [renglon_de_la_rejilla(2)]
    elegidos += [renglon_de_la_rejilla(3, j) for j in range(1, 10)]
    elegidos += [renglon_de_la_rejilla(4, j) for j in range(1, 11)]
    etiquetas = ["PB"] * len(PB) + ["N1"] * 10 + ["N2"] * 10
    datos = de_la_rejilla(obra, control, agrupadores, elegidos, etiquetas, **opciones)
    for (letra, *_), partida in zip(PB, datos.partidas, strict=False):
        setattr(datos, letra, partida)
    datos.b = datos.partidas[len(PB)]
    datos.m = datos.partidas[len(PB) + 1]
    datos.relleno = datos.partidas[len(PB) + 2 :]
    return datos


def pb_y_n1(obra, control) -> SimpleNamespace:
    """PB con 3 partidas capturables (`pb`) y una pendiente tras una versión nueva (`pendiente`,
    el agrupador «MURO N2», en el que la versión mete un concepto que también es partida), y N1
    con 2 capturables (`n1`) detrás de su propia pendiente (`metida`, el concepto metido)."""
    agrupadores = [
        (
            "",
            "CIMENTACION EDIFICIO",
            [_concepto(n, "M2", "40") for n in ("ZAPATA UNO", "ZAPATA DOS", "ZAPATA TRES")],
        ),
        ("M-02", "MURO N2", [_concepto("MURO DE BLOCK", "M2", "10")]),
        ("", "LOSA N1", [_concepto(n, "M2", "40") for n in ("LOSA UNO", "LOSA DOS")]),
        ("", "LOSA N2", [_concepto("CASTILLO", "M2", "40")]),
    ]
    elegidos = [renglon_de_la_rejilla(1, j) for j in (1, 2, 3)]
    elegidos += [renglon_de_la_rejilla(2), renglon_de_la_rejilla(4, 1)]
    elegidos += [renglon_de_la_rejilla(3, j) for j in (1, 2)]
    etiquetas = ["PB", "PB", "PB", "PB", "N1", "N1", "N1"]
    datos = de_la_rejilla(obra, control, agrupadores, elegidos, etiquetas)
    movidos = {renglon_de_la_rejilla(4, 1): renglon_de_la_rejilla(2)}
    publicar_sintetico(obra, opus_de_la_rejilla(agrupadores, movidos=movidos))
    datos.pb = datos.partidas[:3]
    datos.pendiente = datos.partidas[3]
    datos.metida = datos.partidas[4]
    datos.n1 = datos.partidas[5:]
    return datos


def abrir(navegador, quien, datos, ancho: int = LAPTOP, alto: int | None = None, *, dedo=False):
    """La hoja de `datos` abierta por `quien`, con la rejilla ya encendida por su JavaScript."""
    pagina = abrir_la_pagina(navegador, quien, url(datos), ancho, alto, dedo=dedo)
    pagina.wait_for_selector("[data-barra-de-captura]:not([hidden])")
    return pagina


def renglon(pagina, partida):
    return pagina.locator(f"#partida-{partida.pk}")


def hoy(pagina, partida):
    return renglon(pagina, partida).locator("[data-hoy] [data-en]:not([hidden]) input")


def escribir(pagina, partida, texto: str) -> None:
    hoy(pagina, partida).fill(texto)


def _texto(localizador) -> str:
    return " ".join(localizador.text_content().split())


def nuevo(pagina, partida) -> str:
    return _texto(renglon(pagina, partida).locator("[data-nuevo]"))


def delta(pagina, partida) -> str:
    return _texto(renglon(pagina, partida).locator("[data-delta]"))


def aviso(pagina, partida) -> str:
    return _texto(renglon(pagina, partida).locator("[data-aviso-renglon]"))


def en_modo(pagina, modo: str) -> None:
    pagina.locator(f"[data-modo={modo}]").click()


def registrar(pagina):
    return pagina.locator("[data-registrar]")


def resumen(pagina) -> str:
    return _texto(pagina.locator("[data-resumen]"))


def con_foto_y_maistro(pagina, datos, archivos_en_memoria) -> None:
    con_el_bucket_en_memoria(pagina, archivos_en_memoria)
    pagina.locator("[data-fotos]").set_input_files(files=fotos(1))
    expect(pagina.locator("[data-estado-fotos]")).to_have_text("1 de 5 fotos listas.")
    pagina.select_option("#maistro", str(datos.maistro.pk))


def mandar(pagina) -> None:
    with pagina.expect_navigation():
        registrar(pagina).click()


def paso(partida) -> int:
    return capturas.pasos([partida])[(partida.pk, partida.lote_id)]
