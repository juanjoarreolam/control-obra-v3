"""La página en Chromium con la ventana de un tamaño fijo, para las pruebas de CSS:
`abrir(navegador, usuario, ruta, ancho=CELULAR, alto=None)` la abre con la sesión de `usuario` (el
fixture `navegador` del `conftest.py` de la raíz) a 390 px, o a otro de los anchos y altos de
aquí, uno a cada lado de cada corte del diseño que una prueba vigila; si se pide, con las barras
de desplazamiento a la vista, con el dedo por puntero o sin JavaScript.

Y lo que esas pruebas miden en ella: el ancho de la página (`ancho_de_la_pagina`), si un elemento
recorta lo que lleva (`se_desborda`), si un campo deja leer entero lo que lleva (`se_lee_entero`),
si los elementos visibles de un localizador caen en un mismo renglón (`en_un_renglon`), si un
elemento queda dentro de otro (`dentro_de`), dónde queda en la ventana (`en_la_ventana`), si una
caja se desplaza por dentro (`se_desplaza_por_dentro`), qué mueve la rueda del ratón sobre ella
(`girar_la_rueda`), si su cabecera sigue a la vista (`cabecera_a_la_vista`) y si un control se
alcanza con el dedo (`se_alcanza_con_el_dedo`: 44 px de alto y de ancho). Las prueba
`tests/test_navegador.py`."""

from typing import NamedTuple

CELULAR = 390
# El último ancho sin riel y el primero con él (64rem).
BAJO_EL_ESCRITORIO = 1023
ESCRITORIO_CHICO = 1024
# Una laptop común, donde la tabla de recibir ya cabe junto al lado de la hoja.
LAPTOP = 1280
ESCRITORIO = 1440

# El piso de escritorio (`DESIGN.md`, «Layout») es una ventana de LAPTOP × ALTO_DEL_PISO.
ALTO_DEL_PISO = 600
# Por debajo de este alto (43.75rem) una ventana de escritorio es baja: 699 lo es, 700 no.
UMBRAL_DE_LA_VENTANA_BAJA = 700

# El objetivo táctil mínimo (`DESIGN.md`): en el celular y donde el puntero es el dedo.
TACTIL = 44

_ALTO_DE_CELULAR = 844
_ALTO_DE_ESCRITORIO = 900


def abrir(
    navegador,
    usuario,
    ruta: str,
    ancho: int = CELULAR,
    alto: int | None = None,
    *,
    barras: bool = False,
    dedo: bool = False,
    javascript: bool = True,
):
    """La página de `ruta` abierta por `usuario` con la ventana de `ancho` × `alto` px. Sin
    `alto`, el de un celular o el de una laptop, del lado de arriba de la ventana baja. Con
    `barras`, las barras de desplazamiento a la vista; con `dedo`, el puntero grueso; sin
    `javascript`, sin correr los scripts de la página (el fixture `navegador`)."""
    pagina = navegador(usuario, barras=barras, dedo=dedo, javascript=javascript)
    if alto is None:
        alto = _ALTO_DE_CELULAR if ancho <= CELULAR else _ALTO_DE_ESCRITORIO
    pagina.set_viewport_size({"width": ancho, "height": alto})
    pagina.goto(ruta)
    return pagina


def ancho_de_la_pagina(pagina) -> int:
    """Lo que mide de ancho todo el documento: más que la ventana, si algo lo ensancha."""
    return pagina.evaluate("document.documentElement.scrollWidth")


def se_desborda(localizador) -> bool:
    """¿El elemento lleva más de lo que cabe en su caja (recortado o con puntos suspensivos)?"""
    return localizador.evaluate("e => e.scrollWidth > e.clientWidth")


def en_un_renglon(localizador) -> bool:
    """¿Los elementos visibles del localizador (al menos uno) caen en el mismo renglón? Lo están
    si sus cajas se enciman de alto: el más bajo empieza antes de que acabe el más alto, aunque
    sus altos sean distintos."""
    cajas = [
        caja
        for caja in (e.bounding_box() for e in localizador.all())
        if caja is not None and caja["width"] > 0 and caja["height"] > 0
    ]
    return bool(cajas) and max(c["y"] for c in cajas) < min(c["y"] + c["height"] for c in cajas)


def dentro_de(elemento, contenedor) -> bool:
    """¿La caja del elemento (visible, con ancho) queda dentro de la del contenedor, de izquierda
    a derecha? Con medio píxel de holgura: las cajas se miden con decimales."""
    suya, la_otra = elemento.bounding_box(), contenedor.bounding_box()
    if suya is None or la_otra is None or suya["width"] <= 0:
        return False
    return (
        suya["x"] >= la_otra["x"] - 0.5
        and suya["x"] + suya["width"] <= la_otra["x"] + la_otra["width"] + 0.5
    )


class EnLaVentana(NamedTuple):
    """Dónde queda un elemento en la ventana: sus orillas de arriba y de abajo (px desde lo alto
    de la ventana), si algo de él cae dentro (`asoma`) y si cae entero."""

    arriba: float
    abajo: float
    asoma: bool
    entero: bool


def en_la_ventana(localizador) -> EnLaVentana:
    return EnLaVentana(
        **localizador.evaluate(
            """e => {
              const caja = e.getBoundingClientRect();
              return {arriba: caja.top, abajo: caja.bottom,
                      asoma: caja.top < innerHeight && caja.bottom > 0,
                      entero: caja.top >= 0 && caja.bottom <= innerHeight};
            }"""
        )
    )


def se_desplaza_por_dentro(localizador) -> bool:
    """¿La caja se desplaza de alto por dentro? Lo hace si lo que lleva mide más que ella."""
    return localizador.evaluate("e => e.scrollHeight > e.clientHeight")


class Movido(NamedTuple):
    """Cuántos px bajaron la página y la caja por dentro."""

    pagina: float
    caja: float


def girar_la_rueda(pagina, localizador, px: int = 300) -> Movido:
    """Gira la rueda del ratón `px` hacia abajo con el puntero sobre la caja (en su parte que se
    ve) y devuelve lo que movió desde donde estaban: la página, la caja por dentro o las dos."""
    antes = Movido(*localizador.evaluate("caja => [scrollY, caja.scrollTop]"))
    caja = localizador.bounding_box()
    abajo = min(caja["y"] + caja["height"], pagina.evaluate("innerHeight"))
    pagina.mouse.move(caja["x"] + caja["width"] / 2, (max(caja["y"], 0) + abajo) / 2)
    pagina.mouse.wheel(0, px)
    pagina.wait_for_function(
        "([caja, y, dentro]) => scrollY > y || caja.scrollTop > dentro",
        arg=[localizador.element_handle(), antes.pagina, antes.caja],
    )
    pagina.wait_for_timeout(200)  # lo que tarde en asentarse
    despues = Movido(*localizador.evaluate("caja => [scrollY, caja.scrollTop]"))
    return Movido(despues.pagina - antes.pagina, despues.caja - antes.caja)


def cabecera_a_la_vista(tabla) -> bool:
    """¿La cabecera de la tabla (su primer `thead th`) está arriba de su caja y es lo que se ve
    ahí? Con píxel y medio de holgura, por la orilla de la caja."""
    return tabla.evaluate(
        """tabla => {
          const caja = tabla.getBoundingClientRect();
          const th = tabla.querySelector('thead th');
          const suya = th.getBoundingClientRect();
          return Math.abs(suya.top - caja.top) <= 1.5
            && th.contains(document.elementFromPoint(suya.left + 4, suya.top + suya.height / 2));
        }"""
    )


def se_lee_entero(campo) -> bool:
    """¿El campo deja leer entero lo que lleva? Uno de texto, si su valor cabe en su caja; un
    selector, si el texto de la opción elegida, con su relleno y su flecha, cabe en la suya. Un
    campo dentro de la caja de la tabla pero aplastado a unos px no deja leer nada."""
    return campo.evaluate(
        """e => {
          if (e.tagName !== 'SELECT') return e.scrollWidth <= e.clientWidth;
          const estilo = getComputedStyle(e);
          const lienzo = document.createElement('canvas').getContext('2d');
          lienzo.font = `${estilo.fontWeight} ${estilo.fontSize} ${estilo.fontFamily}`;
          const texto = lienzo.measureText(e.options[e.selectedIndex].text).width;
          const relleno = parseFloat(estilo.paddingLeft) + parseFloat(estilo.paddingRight);
          return texto + relleno <= e.clientWidth + 0.5;
        }"""
    )


def se_alcanza_con_el_dedo(control) -> bool:
    """¿El control mide al menos `TACTIL` (44 px) de alto y de ancho? Uno oculto, sin caja, no."""
    caja = control.bounding_box()
    return caja is not None and caja["width"] >= TACTIL and caja["height"] >= TACTIL
