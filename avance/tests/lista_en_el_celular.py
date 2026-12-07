"""La hoja de avance en el celular (#27 de la spec #20): la lista de una línea por partida y el
panel inferior que la captura, en Chromium a 390 × 844 px (static/js/hoja-de-avance-en-el-celular.js
sobre la rejilla de static/js/rejilla-de-avance.js).

    edificio_3(obra, control, con_el_largo=False) -> datos
    abrir(navegador, quien, datos, ancho=CELULAR, alto=None, javascript=True, teclado=False)
                                             -> la hoja, con el panel ya encendido si se captura
    renglon(pagina, partida) -> localizador  -> el renglón de la lista
    en_la_lista(pagina, partida) -> (nombre, llevaba o None, %)
    tocar(pagina, partida)                   -> toca el renglón (abre el panel, o marca)
    panel(pagina) -> localizador              -> el panel inferior
    escribir(pagina, texto)                  -> escribe en el campo del panel
    campo(pagina) -> localizador / en_vivo(pagina) / aviso(pagina) -> str
    atajo(pagina, paso) / modo(pagina, "cantidad" | "porcentaje") -> localizador
    siguiente(pagina) / anterior(pagina) / cerrar(pagina) -> localizador
    registrar(pagina) / resumen(pagina) / error(pagina)
    teclado(pagina, alto)                    -> el teclado deja `alto` px de área visible

**El Edificio 3** (`edificio_3`), como en los casos del ticket; cada partida en el atributo de su
letra, 200 pesos por unidad:

- PB, en este orden: A «Cimbra en losa» (concepto de «LOSA PB», 40 M2, 18 de 40 M2 al 45 %); B
  «Concreto F'C=250 KG/CM2 TMA 3/4"», con el acento agudo de Opus (`NOMBRE_DE_B`; de «LOSA
  PB», 51.80 M3, 17.10 de 51.80 al 33 %); H, el
  agrupador «MURO PB», pendiente para control de obra al 50 %; C «Limpieza final» (1 LOTE, sin
  capturas); y D, el agrupador «INSTALACIÓN ELÉCTRICA», sin medida, al 75 %.
- N1: E «Firme de concreto» (375 de 500 M2 al 75 %; la versión vigente le bajó el total a 498.80),
  F «Muro de block» (120 de 120 M2, 100 %) y G «Aplanado» (1,250.50 M2, sin capturas).
- N2: `metida`, el concepto «CASTILLO K-1» que la versión vigente metió en el agrupador de H: por
  eso H y ella quedan pendientes (una partida dentro de otra). Su banda sale entre PB y N1, donde
  queda en el presupuesto; no tiene nada que se capture.
- Con `con_el_largo`, en N3 al final, `largo`: un concepto con nombre de Opus de más de 120 letras.
"""

from decimal import Decimal as D

from playwright.sync_api import expect

from avance import capturas
from avance.tests.rejilla import url
from avance.tests.utiles import (
    de_la_rejilla,
    opus_de_la_rejilla,
    renglon_de_la_rejilla,
    ya_en,
)
from presupuesto.tests.utiles import publicar_sintetico
from tests.bucket_en_el_navegador import con_el_bucket_en_memoria, fotos
from tests.navegador import CELULAR
from tests.navegador import abrir as abrir_la_pagina

# Opus escribe el F'C con el acento agudo (U+00B4), no con el apóstrofo.
CONCRETO = f'CONCRETO F{chr(0xB4)}C=250 KG/CM2 TMA 3/4"'
NOMBRE_DE_B = f'Concreto F{chr(0xB4)}C=250 KG/CM2 TMA 3/4"'
LARGO = (
    "SUMINISTRO Y COLOCACION DE IMPERMEABILIZANTE PREFABRICADO APP DE 4 MM CON ACABADO GRAVILLA "
    "SOBRE LOSA DE AZOTEA, INCLUYE PRIMARIO, TRASLAPES, CHAFLANES, LIMPIEZA Y ACARREOS"
)


def _concepto(nombre, unidad, cantidad):
    return (nombre, unidad, cantidad, str(D(cantidad) * 200), "0")


def _agrupadores(firme: str, con_el_largo: bool):
    losa = [_concepto("CIMBRA EN LOSA", "M2", "40"), _concepto(CONCRETO, "M3", "51.80")]
    agrupadores = [
        ("", "LOSA PB", losa),
        ("", "MURO PB", [_concepto("MURO DE TABIQUE", "M2", "10")]),
        ("", "LIMPIEZA", [_concepto("LIMPIEZA FINAL", "LOTE", "1")]),
        ("", "INSTALACIÓN ELÉCTRICA", [_concepto("SALIDA DE CENTRO", "SAL", "12")]),
        ("", "FIRMES N1", [_concepto("FIRME DE CONCRETO", "M2", firme)]),
        ("", "MUROS N1", [_concepto("MURO DE BLOCK", "M2", "120")]),
        ("", "APLANADOS N1", [_concepto("APLANADO", "M2", "1250.50")]),
        ("", "CASTILLOS", [_concepto("CASTILLO K-1", "M2", "40")]),
    ]
    if con_el_largo:
        agrupadores.append(("", "AZOTEA", [_concepto(LARGO, "M2", "80")]))
    return agrupadores


# (letra, agrupador, concepto o 0 si la partida es el agrupador, etiqueta)
_PARTIDAS = [
    ("a", 1, 1, "PB"),
    ("b", 1, 2, "PB"),
    ("h", 2, 0, "PB"),
    ("c", 3, 1, "PB"),
    ("d", 4, 0, "PB"),
    ("e", 5, 1, "N1"),
    ("f", 6, 1, "N1"),
    ("g", 7, 1, "N1"),
    ("metida", 8, 1, "N2"),
]


def edificio_3(obra, control, *, con_el_largo=False):
    """El Edificio 3 de los casos (ver arriba), con un residente que captura y el maistro «Maistro
    A» (`avance.tests.utiles.de_la_rejilla`)."""
    partidas = list(_PARTIDAS)
    if con_el_largo:
        partidas.append(("largo", 9, 1, "N3"))
    elegidos = [renglon_de_la_rejilla(i, j) for _, i, j, _ in partidas]
    etiquetas = [etiqueta for *_, etiqueta in partidas]
    datos = de_la_rejilla(
        obra,
        control,
        _agrupadores("500", con_el_largo),
        elegidos,
        etiquetas,
        edificio="Edificio 3",
    )
    for (letra, *_), partida in zip(partidas, datos.partidas, strict=True):
        setattr(datos, letra, partida)
    ya_en(datos, datos.a, 45, ("18", "40", "M2"))
    ya_en(datos, datos.b, 33, ("17.10", "51.80", "M3"))
    ya_en(datos, datos.h, 50)
    ya_en(datos, datos.d, 75)
    ya_en(datos, datos.e, 75, ("375", "500", "M2"))
    ya_en(datos, datos.f, 100, ("120", "120", "M2"))
    # La versión nueva: el firme baja a 498.80 M2 y el castillo entra al agrupador de H.
    movidos = {renglon_de_la_rejilla(8, 1): renglon_de_la_rejilla(2)}
    publicar_sintetico(
        obra,
        opus_de_la_rejilla(
            _agrupadores("498.80", con_el_largo), edificio="Edificio 3", movidos=movidos
        ),
    )
    return datos


def abrir(navegador, quien, datos, ancho=CELULAR, alto=None, *, javascript=True, teclado=False):
    """La hoja de `datos` abierta por `quien`. Si captura, con su JavaScript ya encendido. Con
    `teclado`, el área visible de la ventana se puede achicar como la achica el teclado del
    celular (`teclado(pagina, alto)`)."""
    if not teclado:
        pagina = abrir_la_pagina(navegador, quien, url(datos), ancho, alto, javascript=javascript)
    else:
        pagina = navegador(quien)
        pagina.set_viewport_size({"width": ancho, "height": alto or 844})
        pagina.add_init_script(_TECLADO)
        pagina.goto(url(datos))
    pagina.set_default_timeout(5000)
    if javascript and pagina.locator("[data-hoja-inferior]").count():
        pagina.wait_for_selector("[data-rejilla-de-avance][data-con-panel]", state="attached")
    return pagina


# El área visible (`visualViewport`) que el teclado del celular achica sin mover la ventana: un
# doble que la prueba achica con `window.__teclado(alto)` y que avisa con `resize`, como el
# navegador del celular. Chromium de escritorio no tiene teclado en pantalla.
_TECLADO = """(() => {
  const area = new EventTarget();
  let alto = null;
  Object.defineProperties(area, {
    height: { get: () => (alto === null ? window.innerHeight : alto) },
    width: { get: () => window.innerWidth },
    offsetTop: { get: () => 0 },
    offsetLeft: { get: () => 0 },
    pageTop: { get: () => window.scrollY },
    pageLeft: { get: () => window.scrollX },
    scale: { get: () => 1 },
  });
  Object.defineProperty(window, "visualViewport", { get: () => area, configurable: true });
  window.__teclado = (nuevo) => {
    alto = nuevo;
    area.dispatchEvent(new Event("resize"));
  };
})();"""


def teclado(pagina, alto: int | None) -> None:
    """El teclado deja `alto` px de área visible arriba (None: se cierra)."""
    pagina.evaluate("alto => window.__teclado(alto)", alto)


def _texto(localizador) -> str:
    return " ".join((localizador.text_content() or "").split())


def renglon(pagina, partida):
    return pagina.locator(f"#partida-{partida.pk}")


def en_la_lista(pagina, partida) -> tuple[str, str | None, str]:
    """Lo que dice su renglón en la lista: el nombre, «Llevaba … de …» (None si no lo trae) y
    el %."""
    fila = renglon(pagina, partida)
    llevaba = fila.locator("[data-corto-llevaba]")
    return (
        _texto(fila.locator("[data-corto-nombre]")),
        _texto(llevaba) if llevaba.count() else None,
        _texto(fila.locator("[data-corto-paso]")),
    )


def hoy_en_la_lista(pagina, partida) -> str:
    """Lo que se le capturó en el panel, como lo dice su renglón («18.4 M2 · 46 %»; vacío si
    nada)."""
    nuevo = renglon(pagina, partida).locator("[data-corto-valor]")
    return _texto(nuevo) if nuevo.count() and nuevo.is_visible() else ""


def tocar(pagina, partida) -> None:
    renglon(pagina, partida).locator("th").click()


def panel(pagina):
    return pagina.locator("[data-hoja-panel]")


def abierto(pagina) -> bool:
    return panel(pagina).is_visible()


def campo(pagina):
    return pagina.locator("[data-hoja-valor]")


def escribir(pagina, texto: str) -> None:
    campo(pagina).fill(texto)


def nombre(pagina) -> str:
    return _texto(pagina.locator("[data-hoja-nombre]"))


def llevaba(pagina) -> str:
    return _texto(pagina.locator("[data-hoja-llevaba]"))


def en_vivo(pagina) -> str:
    return _texto(pagina.locator("[data-hoja-en-vivo]"))


def aviso(pagina) -> str:
    return _texto(pagina.locator("[data-hoja-aviso]"))


def sufijo(pagina) -> str:
    return _texto(pagina.locator("[data-hoja-sufijo]"))


def atajo(pagina, paso: int):
    return pagina.locator(f"[data-atajo='{paso}']")


def modo(pagina, cual: str):
    return pagina.locator(f"[data-hoja-en={cual}]")


def posicion(pagina) -> str:
    return _texto(pagina.locator("[data-hoja-posicion]"))


def siguiente(pagina):
    return pagina.locator("[data-hoja-siguiente]")


def anterior(pagina):
    return pagina.locator("[data-hoja-anterior]")


def cerrar(pagina):
    return pagina.locator("[data-hoja-panel] [data-cerrar-hoja]")


def registrar(pagina):
    return pagina.locator("[data-registrar]")


def resumen(pagina) -> str:
    return _texto(pagina.locator("[data-resumen]"))


def error(pagina) -> str:
    falla = pagina.locator("[data-error-envio]")
    return _texto(falla) if falla.is_visible() else ""


def foco(pagina) -> str:
    """Qué tiene el foco: su primera marca `data-`, o su etiqueta si no lleva."""
    return pagina.evaluate(
        """() => {
          const e = document.activeElement;
          const marca = [...e.attributes].find(a => a.name.startsWith('data-'));
          return marca ? marca.name : e.tagName.toLowerCase();
        }"""
    )


def seleccionar_varias(pagina):
    return pagina.locator("[data-seleccionar-varias]")


def marcar_grupo(pagina, grupo: str) -> None:
    pagina.locator(f"tbody[data-grupo='{grupo}'] [data-marca-grupo]").click()


def completas(pagina) -> None:
    pagina.locator("[data-completas]").click()


def en_bloque_a(pagina, porcentaje: str) -> None:
    pagina.locator("[data-a-porcentaje]").fill(porcentaje)
    pagina.locator("[data-aplicar]").click()


def aviso_en_bloque(pagina) -> str:
    caja = pagina.locator("[data-aviso-en-bloque]")
    return _texto(caja.locator("[data-pregunta]")) if caja.is_visible() else ""


def motivo_y_fotos(pagina):
    return pagina.locator("[data-motivo-y-fotos]")


def con_fotos(pagina, archivos_en_memoria, cuantas: int) -> None:
    """Elige `cuantas` fotos de la galería; suben al bucket en memoria (la CSP lo admite con
    `admitir_el_bucket`)."""
    con_el_bucket_en_memoria(pagina, archivos_en_memoria)
    pagina.locator("[data-fotos]").set_input_files(files=fotos(cuantas))


def con_maistro(pagina, datos) -> None:
    pagina.select_option("#maistro", str(datos.maistro.pk))


def mandar(pagina) -> None:
    with pagina.expect_navigation():
        registrar(pagina).click()


def esperar_las_fotos(pagina, cuantas: int) -> None:
    expect(pagina.locator("[data-estado-fotos]")).to_have_text(f"{cuantas} de 5 fotos listas.")


def paso(partida) -> int:
    return capturas.pasos([partida])[(partida.pk, partida.lote_id)]
