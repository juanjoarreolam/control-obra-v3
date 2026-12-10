"""El envío de un formulario retenido en Chromium (fixture `navegador`), para las pruebas del botón
de enviar una vez (static/js/enviar-una-vez.js): el envío sale del navegador, pero su respuesta no
llega hasta que la prueba lo suelta, y mientras tanto la página que lo mandó sigue a la vista.

`retener(pagina)` detiene cada envío (POST) a la dirección de la página; `esperar(pagina,
retenidos)` espera a que salga uno; `retenido.continue_()` lo deja llegar al servidor y
`retenido.fulfill(status=204)` lo contesta sin contenido, con lo que la página se queda donde está.

Con un envío en vuelo, Playwright no lee la página: `evaluate` y los `locator` esperan a que
termine la navegación. La página sí avisa: `vigilar(pagina, selector)` lleva lo que dice
`disabled` del elemento cada vez que cambia, y `deshabilitado(pagina, vigilado)` espera a que el
último aviso diga lo que se pide. El ratón (`pagina.mouse`) sí toca la página en vuelo.

`correr_los_temporizadores(pagina)`, sin envío en vuelo, deja correr lo que la página dejó
pendiente con `setTimeout`, como el botón que se deshabilita después del envío."""


def retener(pagina) -> list:
    """Los envíos a la dirección de la página, detenidos hasta que la prueba los suelte."""
    direccion = pagina.url
    retenidos = []

    def retener_uno(ruta):
        if ruta.request.method == "POST":
            retenidos.append(ruta)
        else:
            ruta.continue_()

    pagina.route(lambda url: url == direccion, retener_uno)
    return retenidos


def esperar(pagina, retenidos: list, cuantos: int = 1) -> None:
    for _ in range(100):
        if len(retenidos) >= cuantos:
            return
        pagina.wait_for_timeout(50)
    raise AssertionError(f"Se esperaban {cuantos} envíos; salieron {len(retenidos)}.")


def vigilar(pagina, selector: str) -> list:
    """Lo que dice `disabled` del elemento de `selector`: el de ahora y uno más cada vez que
    cambia. Una vez por página."""
    avisos = []

    def avisar(si: bool) -> None:
        avisos.append(si)

    pagina.expose_function("avisarSiEstaDeshabilitado", avisar)
    pagina.evaluate(
        """(selector) => {
          const elemento = document.querySelector(selector);
          const avisar = () => window.avisarSiEstaDeshabilitado(elemento.disabled);
          new MutationObserver(avisar).observe(elemento, { attributeFilter: ["disabled"] });
          avisar();
        }""",
        selector,
    )
    return avisos


def deshabilitado(pagina, avisos: list, si: bool = True) -> bool:
    """Si el último aviso de `vigilar` dice `si`, esperándolo hasta 5 segundos: los avisos
    llegan de la página un poco después del cambio."""
    for _ in range(100):
        if avisos and avisos[-1] is si:
            return True
        pagina.wait_for_timeout(50)
    return False


def correr_los_temporizadores(pagina) -> None:
    """Espera a que corran los `setTimeout` que la página ya tenía pendientes: uno nuevo, con el
    mismo retraso, corre después de ellos."""
    pagina.evaluate("() => new Promise((listo) => setTimeout(() => setTimeout(listo, 0), 0))")
