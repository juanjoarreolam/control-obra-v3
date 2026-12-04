"""El foco del teclado no queda debajo de las barras que se pegan a las orillas de la ventana, en
Chromium (fixture `navegador`): en una captura larga, el campo al que se llega con Tab o con
Mayús+Tab queda dentro de la ventana y ninguna barra le encima la caja (WCAG 2.2, 2.4.11). Lo da
el `scroll-padding` de `html` en `app.css`: sin él, el navegador da por visible el campo que cae
dentro de la ventana, aunque lo tape una barra, y no lo mueve.

Las barras: arriba, la del celular (`.barra`) o la cabecera pegajosa del escritorio
(`.cabecera`); abajo, la navegación inferior (`.navinf`) y la barra de envío (`.envio`) o el
botón fijo (`.boton--fijo`).

Arboleda requisitó cemento, arena y revolvedora para los muros y la cimentación de sus tres
edificios, y Cemex los cotizó: 18 renglones por pedir; recibir ese pedido ya hecho los captura
con su botón fijo. El pedido nuevo va por insumo (#669) y se ve uno a la vez, con un campo por
partida de control en un lote (spec #745): para que su captura sea igual de larga, ahí la obra
trae nueve edificios (`con_partidas_de_opus`) y requisitó solo cemento en la cimentación y los
muros de cada uno (18 partidas de un insumo), y el pedido nuevo los captura con su barra de
envío."""

from decimal import Decimal as D

import pytest
from django.urls import reverse

from compras import cotizaciones, empresas, pedidos, proveedores, requisiciones
from compras.cotizaciones import Precio
from compras.tests.utiles import arboleda, requisitar
from obras.tests.utiles import asignar, crear_administrador, crear_usuario
from presupuesto import partidas, vigente
from presupuesto.tests.utiles import con_partidas_de_opus, edificio, renglon_de_opus
from tests.navegador import CELULAR, ESCRITORIO, abrir

pytestmark = pytest.mark.django_db(transaction=True, serialized_rollback=True)

BARRAS = [".barra", ".cabecera", ".navinf", ".envio", ".boton--fijo"]
RENGLONES = 18
INSUMOS = 3

# Las barras que en esta ventana están pegadas a una orilla (`sticky` o `fixed`) y se ven.
_PEGADAS = """barras => barras.filter(selector =>
  [...document.querySelectorAll(selector)].some(barra => {
    const caja = barra.getBoundingClientRect();
    return ['sticky', 'fixed'].includes(getComputedStyle(barra).position)
      && caja.width > 0 && caja.height > 0;
  }))"""

# Lo que tiene el foco: si es un campo fuera de las barras (`cuenta`), si su caja queda dentro
# de la ventana y qué barras pegadas se la enciman, aunque sea en parte. Con holgura de un píxel
# y de medio: las cajas se miden con decimales.
_PARADA = """barras => {
  const campo = document.activeElement;
  const suya = campo.getBoundingClientRect();
  const pegadas = barras.flatMap(selector =>
    [...document.querySelectorAll(selector)]
      .filter(barra => ['sticky', 'fixed'].includes(getComputedStyle(barra).position))
      .map(barra => ({selector, barra, caja: barra.getBoundingClientRect()})));
  const encima = ({caja}) =>
    Math.min(suya.bottom, caja.bottom) - Math.max(suya.top, caja.top) > 0.5
    && Math.min(suya.right, caja.right) - Math.max(suya.left, caja.left) > 0.5;
  return {
    campo: campo.id || campo.name || campo.textContent.trim(),
    cuenta: campo.matches('input, select, textarea, button, a[href]')
      && !pegadas.some(({barra}) => barra.contains(campo)),
    en_la_ventana: campo.contains(document.elementFromPoint(
      suya.left + suya.width / 2, suya.top + suya.height / 2)),
    tapan: [...new Set(pegadas.filter(encima).map(({selector}) => selector))],
  };
}"""

# Los campos cuyo centro no se ve: fuera de la ventana, recortados o bajo una barra.
_FUERA_DE_LA_VISTA = """campos => campos.filter(campo => {
  const caja = campo.getBoundingClientRect();
  const al_centro = document.elementFromPoint(
    caja.left + caja.width / 2, caja.top + caja.height / 2);
  return !campo.contains(al_centro);
}).map(campo => campo.id)"""

# Quita el margen por el CSSOM, que la política de contenido sí deja (no es un estilo en línea
# del HTML): la hoja de estilos no se toca.
_SIN_EL_MARGEN = """() => {
  const estilo = document.documentElement.style;
  estilo.setProperty('scroll-padding-top', '0px', 'important');
  estilo.setProperty('scroll-padding-bottom', '0px', 'important');
}"""

_TOPE = 200


@pytest.fixture
def cotizado():
    """Arboleda con 18 renglones por pedir a Cemex, y la empresa a cuyo nombre se piden."""
    g = arboleda()
    robledo = empresas.dar_de_alta(
        crear_administrador(), "Constructora Robledo SA", clave="CA", rfc="CAA010101AB1"
    )
    cemex = proveedores.obtener_o_dar_de_alta(g.compras, "Cemex")
    cemento, arena, revolvedora = (g.insumo(clave) for clave in ("MAT-CEM", "MAT-ARE", "EQ-REV"))
    requisicion = requisiciones.crear(g.residente, g.obra)
    # Lo de los muros, lo que da su explosión; lo de la cimentación, que no los lleva, con motivo.
    requisiciones.agregar_varios(
        requisicion,
        [g.muros(n) for n in (1, 2, 3)],
        [
            requisiciones.PorAgregar(cemento, D("12")),
            requisiciones.PorAgregar(arena, D("2.4")),
            requisiciones.PorAgregar(revolvedora, D("6")),
        ],
    )
    requisiciones.agregar_varios(
        requisicion,
        [g.cimentacion(n) for n in (1, 2, 3)],
        [
            requisiciones.PorAgregar(insumo, D("3"), motivo="Para la plantilla")
            for insumo in (cemento, arena, revolvedora)
        ],
    )
    requisiciones.enviar(g.residente, requisicion)
    cotizaciones.capturar(
        g.compras,
        g.obra,
        cemex,
        [Precio(cemento, D("200")), Precio(arena, D("380")), Precio(revolvedora, D("150"))],
    )
    return g, cemex, robledo


@pytest.fixture
def cemento_en_18_renglones():
    """Una obra de nueve edificios (`con_partidas_de_opus`) con la cimentación y los muros de cada
    uno elegidos como partidas de control, y 18 renglones de cemento por pedir a Cemex, uno en
    cada partida: el pedido nuevo no separa por requisición (spec #745), así que 18 renglones
    del mismo lugar serían un solo campo."""
    g = arboleda(contenido=con_partidas_de_opus(9), con_partidas=False)
    control = crear_usuario("control-de-los-nueve")
    asignar(control, "control-de-obra", g.obra)
    cada_una = [edificio(n) + agrupador for n in range(1, 10) for agrupador in (100, 200)]
    partidas.elegir(control, g.presupuesto, [renglon_de_opus(g.presupuesto, i) for i in cada_una])
    requisitar(g, *((partida, "MAT-CEM", "4") for partida in vigente.partidas(g.presupuesto)))
    cemex = proveedores.obtener_o_dar_de_alta(g.compras, "Cemex")
    cotizaciones.capturar(g.compras, g.obra, cemex, [Precio(g.insumo("MAT-CEM"), D("200"))])
    return g, cemex


@pytest.fixture
def pedido_nuevo(cemento_en_18_renglones):
    """Quien compra y la ruta del pedido nuevo a Cemex."""
    g, cemex = cemento_en_18_renglones
    return g.compras, f"{reverse('compras:nuevo_pedido', args=[g.obra.pk])}?proveedor={cemex.pk}"


@pytest.fixture
def recibir(cotizado):
    """El almacenista y la ruta de recibir el pedido a Cemex, ya emitido."""
    g, cemex, robledo = cotizado
    pedido = pedidos.crear(g.compras, g.obra, cemex, robledo, pedidos.propuesta(g.obra, cemex))
    almacenista = crear_usuario("almacenista")
    asignar(almacenista, "almacenista", g.obra)
    return almacenista, reverse("compras:recibir", args=[pedido.pk])


def _recorrer(pagina, tecla: str, hasta: str) -> list[dict]:
    """Pulsa `tecla` hasta que el foco llega a `hasta` y devuelve cada parada del camino: los
    campos que tomaron el foco, sin los que van dentro de una barra."""
    paradas = []
    for _ in range(_TOPE):
        pagina.keyboard.press(tecla)
        parada = pagina.evaluate(_PARADA, BARRAS)
        if parada["cuenta"]:
            paradas.append(parada)
        if pagina.evaluate("hasta => document.activeElement.matches(hasta)", hasta):
            return paradas
    raise AssertionError(f"El foco no llegó a {hasta} en {_TOPE} pulsaciones de {tecla}.")


def _ida_y_vuelta(pagina, primero: str, ultimo: str) -> tuple[list[dict], list[dict]]:
    """Desde arriba y con el foco en `primero`: con Tab hasta `ultimo`, que descubre los campos
    por abajo, y de regreso con Mayús+Tab, que los descubre por arriba."""
    pagina.evaluate("() => scrollTo(0, 0)")
    pagina.locator(primero).focus()
    return _recorrer(pagina, "Tab", ultimo), _recorrer(pagina, "Shift+Tab", primero)


def _tapados(paradas: list[dict]) -> list[dict]:
    return [parada for parada in paradas if parada["tapan"] or not parada["en_la_ventana"]]


def _las_que_tapan(paradas: list[dict]) -> set[str]:
    return {barra for parada in paradas for barra in parada["tapan"]}


def _el_foco_no_queda_tapado(
    pagina, primero, ultimo, pegadas, de_abajo, de_arriba, campos=RENGLONES
) -> None:
    """Recorre la captura de ida y vuelta con el teclado: ningún campo queda tapado. Y, de
    control, la recorre otra vez sin el margen: ahí sí quedan, bajo las barras `de_abajo` al
    bajar y bajo las `de_arriba` al subir. `campos`: cuántos de cantidad trae la captura."""
    # Control: estas barras están pegadas en esta ventana, y hay campos que no se ven al llegar.
    assert pegadas <= set(pagina.evaluate(_PEGADAS, BARRAS))
    cantidades = pagina.locator("input[type=number]")
    assert cantidades.count() == campos
    fuera_de_la_vista = set(cantidades.evaluate_all(_FUERA_DE_LA_VISTA))
    assert fuera_de_la_vista

    baja, sube = _ida_y_vuelta(pagina, primero, ultimo)

    # Control: el recorrido llegó, de ida y de vuelta, a los campos que no se veían.
    assert fuera_de_la_vista <= {parada["campo"] for parada in baja}
    assert fuera_de_la_vista <= {parada["campo"] for parada in sube}
    assert _tapados(baja) == []
    assert _tapados(sube) == []

    # Control: sin el margen, el mismo recorrido sí deja campos tapados. La sonda ve lo tapado,
    # y lo que lo evita es el `scroll-padding`.
    pagina.evaluate(_SIN_EL_MARGEN)
    baja, sube = _ida_y_vuelta(pagina, primero, ultimo)
    assert de_abajo <= _las_que_tapan(baja)
    assert de_arriba <= _las_que_tapan(sube)


@pytest.mark.parametrize(
    ("ancho", "alto", "pegadas", "de_abajo", "de_arriba"),
    [
        (CELULAR, None, {".barra", ".navinf", ".envio"}, {".envio", ".navinf"}, {".barra"}),
        # Más angosto que unos 380 px, el botón de la barra de envío baja a un renglón propio
        # (#681): la barra es más alta, y el margen tiene que alcanzarla.
        (360, None, {".barra", ".navinf", ".envio"}, {".envio", ".navinf"}, {".barra"}),
        # A 800 px de alto, y no a los 900 de siempre: con el total del insumo (#670) la página
        # creció y, a 900, al subir sin el margen ningún campo queda bajo la cabecera, así que el
        # control no tendría testigo. A 800 los del encabezado del insumo sí quedan.
        (ESCRITORIO, 800, {".cabecera", ".envio"}, {".envio"}, {".cabecera"}),
    ],
)
def test_en_el_pedido_nuevo_el_campo_con_el_foco_no_queda_bajo_las_barras(
    navegador, pedido_nuevo, ancho, alto, pegadas, de_abajo, de_arriba
):
    pagina = abrir(navegador, *pedido_nuevo, ancho, alto)
    if ancho <= CELULAR:
        # En el celular la lista y el detalle se apilan: el cemento se abre desde la lista.
        pagina.locator("[data-insumos] [data-insumo]").click()

    # Las 18 partidas del cemento, desde #670 su total y, desde #683, el ajuste de IVA de la barra
    # de envío (va en la barra: el recorrido no lo cuenta).
    _el_foco_no_queda_tapado(
        pagina,
        "select[name=empresa]",
        ".envio button[type=submit]",
        pegadas,
        de_abajo,
        de_arriba,
        campos=RENGLONES + 2,
    )


def test_al_recibir_en_el_celular_el_campo_con_el_foco_no_queda_bajo_el_boton_fijo(
    navegador, recibir
):
    pagina = abrir(navegador, *recibir, CELULAR)

    # De la barra de arriba responde el pedido nuevo: aquí el control pide solo el botón fijo.
    _el_foco_no_queda_tapado(
        pagina,
        "#foto-de-remision",
        "button.boton--fijo",
        {".barra", ".navinf", ".boton--fijo"},
        de_abajo={".boton--fijo"},
        de_arriba=set(),
        campos=INSUMOS,  # recibir lleva un campo por insumo del pedido
    )
