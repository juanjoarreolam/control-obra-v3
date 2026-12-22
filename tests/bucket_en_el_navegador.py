"""El bucket de fotos en memoria (el fixture `archivos_en_memoria` del `conftest.py` de la raíz)
alcanzado por Chromium, para las pruebas en navegador que suben fotos (static/js/subir-foto.js y
fotos-de-avance.js): la CSP de la prueba admite su origen, como admite el de R2 en producción, y
cada PUT del navegador va al doble con su firma.

    admitir_el_bucket(settings)        -> la CSP admite el origen del doble, para subir
                                          (`connect-src`) y ver (`img-src`)
    con_el_bucket_en_memoria(pagina, archivos_en_memoria, retenidas=None)
                                       -> el PUT va al doble y ver una foto da un GIF de 1 × 1;
                                          con `retenidas` (`Retenidas()`), las subidas esperan
                                          en ella hasta que la prueba las suelte
    Retenidas().soltar()               -> termina las subidas retenidas y deja pasar las demás
    Retenidas().soltar_una()           -> termina la primera retenida; las demás siguen esperando
    Retenidas().esperar(pagina, n=1)   -> espera a que haya `n` subidas retenidas
    detener_el_permiso(pagina) -> list -> las peticiones del permiso para subir (`data-subida`),
                                          detenidas hasta que la prueba las suelte
    esperar(pagina, detenidas, n=1)    -> espera a que haya `n` peticiones detenidas
    con_el_reloj_en_la_mano(pagina)    -> el reloj de la página ya abierta, para adelantarlo
    adelantar(pagina, segundos)        -> pasan esos segundos sin esperarlos
    avanzar(pagina)                    -> la última subida retenida avisa que mandó otro tramo
    fotos(cuantas, nombre)             -> lo que se elige de la galería: `cuantas` fotos distintas
    Controles(selector, boton, estado) -> los de un formulario que sube archivos: `elegir`, si se
                                          espera a la subida (`se_espera`, `ya_se_puede`) y lo
                                          que dice (`dice`)
    LA_FOTO_SIN_CONEXION, LA_FOTO_PERDIDA -> lo que dice de la foto que no subió

El fixture `subidas` del `conftest.py` de la raíz da unas `Retenidas()` y suelta al terminar las
que queden."""

from dataclasses import dataclass

from playwright.sync_api import Locator, expect

from archivos.memoria import ORIGEN

LA_FOTO_SIN_CONEXION = "La foto no subió. Revisa tu conexión y vuelve a elegirla."
LA_FOTO_PERDIDA = "La foto no subió: pasó un minuto sin avanzar. Vuelve a elegirla."

# Lo que el doble del bucket devuelve al pedirle una foto para verla: un GIF de 1 × 1.
GIF = bytes.fromhex(
    "47494638396101000100800000ffffff00000021f90401000000002c00000000010001000002024401003b"
)
_CORS = {"Access-Control-Allow-Origin": "*"}


def admitir_el_bucket(settings) -> None:
    csp = dict(settings.SECURE_CSP)
    for directiva in ("connect-src", "img-src"):
        csp[directiva] = [*csp[directiva], ORIGEN]
    settings.SECURE_CSP = csp


def _subir(archivos_en_memoria, ruta) -> None:
    peticion = ruta.request
    cabeceras = {"Content-Type": peticion.headers.get("content-type", "")}
    archivos_en_memoria.subir(peticion.url, peticion.post_data_buffer or b"", cabeceras)
    ruta.fulfill(status=200, headers=_CORS)


class Retenidas:
    """Las subidas que esperan a que la prueba las suelte: así se ve la pantalla mientras suben."""

    def __init__(self):
        self.rutas = []
        self.sueltas = False

    def soltar(self) -> None:
        self.sueltas = True
        while self.rutas:
            self.soltar_una()

    def soltar_una(self) -> None:
        _subir(*self.rutas.pop(0))

    def esperar(self, pagina, cuantas: int = 1) -> None:
        esperar(pagina, self.rutas, cuantas)


def esperar(pagina, retenidas: list, cuantas: int = 1) -> None:
    for _ in range(100):
        if len(retenidas) >= cuantas:
            return
        pagina.wait_for_timeout(50)
    raise AssertionError(f"Se esperaban {cuantas} peticiones; llegaron {len(retenidas)}.")


def detener_el_permiso(pagina) -> list:
    detenidas = []
    direccion = pagina.locator("form[data-subida]").first.evaluate(
        "f => new URL(f.dataset.subida, location.href).href"
    )
    pagina.route(direccion, lambda ruta: detenidas.append(ruta))
    return detenidas


def con_el_reloj_en_la_mano(pagina) -> None:
    pagina.clock.install()
    pagina.evaluate(
        """() => {
          const mandar = XMLHttpRequest.prototype.send;
          XMLHttpRequest.prototype.send = function (...datos) {
            window.__ultimaSubida = this.upload;
            return mandar.apply(this, datos);
          };
        }"""
    )


def adelantar(pagina, segundos: int) -> None:
    pagina.clock.run_for(segundos * 1000)


def avanzar(pagina) -> None:
    """Chromium no manda nada de una subida retenida: el aviso de que avanzó lo da la prueba."""
    pagina.evaluate("window.__ultimaSubida.dispatchEvent(new ProgressEvent('progress'))")


def con_el_bucket_en_memoria(
    pagina, archivos_en_memoria, retenidas: Retenidas | None = None
) -> None:
    def bucket(ruta):
        if ruta.request.method == "PUT":
            if retenidas is not None and not retenidas.sueltas:
                retenidas.rutas.append((archivos_en_memoria, ruta))
            else:
                _subir(archivos_en_memoria, ruta)
        else:
            ruta.fulfill(status=200, headers=_CORS, content_type="image/gif", body=GIF)

    pagina.route(f"{ORIGEN}/**", bucket)


def fotos(cuantas: int, nombre: str = "foto") -> list[dict]:
    return [
        {"name": f"{nombre}-{i}.jpg", "mimeType": "image/jpeg", "buffer": f"{nombre} {i}".encode()}
        for i in range(cuantas)
    ]


@dataclass(frozen=True)
class Controles:
    """El selector de archivo, el botón de enviar y el mensaje de un formulario que sube."""

    selector: Locator
    boton: Locator
    estado: Locator

    def elegir(self, archivos: list[dict]) -> None:
        self.selector.set_input_files(files=archivos)

    def se_espera(self) -> None:
        expect(self.selector).to_be_disabled()
        expect(self.boton).to_be_disabled()

    def ya_se_puede(self) -> None:
        expect(self.selector).to_be_enabled()
        expect(self.boton).to_be_enabled()

    def dice(self, texto: str) -> None:
        expect(self.estado).to_have_text(texto)
