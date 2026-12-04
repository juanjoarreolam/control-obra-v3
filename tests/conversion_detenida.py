"""La conversión de una cantidad detenida en Chromium (fixture `navegador`), para las pruebas de la
espera de las capturas de una cantidad (static/js/capturas.js): la ruta de una cantidad,
`almacen:convertir_unidad` (`…/unidades/convertir/?…`), no la de varias (`…/convertir/varias/`).

`detener(pagina)` detiene cada conversión que se pide hasta que la prueba la suelte
(`soltar(pagina, una)`, que espera a que llegue su respuesta) o la haga fallar
(`una.fulfill(status=500, body="")`); `esperar(pagina, detenidas, cuantas)` espera a que se hayan
pedido `cuantas`. `escuchar(pagina)` lleva la cuenta de las que se piden, sin detenerlas."""

UNA_CANTIDAD = "/unidades/convertir/?"


def _es_de_una_cantidad(url: str) -> bool:
    return UNA_CANTIDAD in url


def detener(pagina) -> list:
    """Las conversiones que se le piden al almacén, detenidas hasta que la prueba las suelte."""
    detenidas = []

    def detener_una(ruta):
        detenidas.append(ruta)

    pagina.route(_es_de_una_cantidad, detener_una)
    return detenidas


def esperar(pagina, detenidas: list, cuantas: int) -> None:
    for _ in range(100):
        if len(detenidas) >= cuantas:
            return
        pagina.wait_for_timeout(50)
    raise AssertionError(f"Se esperaban {cuantas} conversiones; llegaron {len(detenidas)}.")


def soltar(pagina, una) -> None:
    """Suelta una conversión detenida y espera a que llegue su respuesta."""
    with pagina.expect_response(lambda respuesta: _es_de_una_cantidad(respuesta.url)):
        una.continue_()


def escuchar(pagina) -> list:
    """Las conversiones que la pantalla le pide al almacén, sin detenerlas."""
    pedidas = []
    pagina.on("request", lambda p: pedidas.append(p) if _es_de_una_cantidad(p.url) else None)
    return pedidas


def no_se_recargo(pagina) -> bool:
    """Con `marcar(pagina)` antes: la página sigue siendo la misma (no se envió nada)."""
    return pagina.evaluate("window.sinRecargar === true")


def marcar(pagina) -> None:
    pagina.evaluate("window.sinRecargar = true")
