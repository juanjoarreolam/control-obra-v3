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
    fotos(cuantas, nombre)             -> lo que se elige de la galería: `cuantas` fotos distintas
"""

from archivos.memoria import ORIGEN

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
            _subir(*self.rutas.pop(0))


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
