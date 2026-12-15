"""Doble del bucket para las pruebas: guarda los archivos en un dict.

`subir(url, datos, cabeceras)` hace lo que haría el navegador con la URL firmada, y falla como
fallaría R2 si el tipo o el tamaño no son los firmados. Con `caido = True`, todo lo que la app le
pide falla como cuando R2 no responde. Borrar lo que no está no falla, como en R2.
"""

from urllib.parse import urlsplit

ORIGEN = "https://bucket.prueba"


class SubidaRechazada(Exception):
    pass


class EnMemoria:
    def __init__(self):
        self.objetos: dict[str, bytes] = {}
        self.caido = False
        self._firmadas: dict[str, tuple[str, str, int]] = {}

    def url_de_subida(self, clave: str, tipo: str, tamano: int, vigencia: int) -> str:
        self._responder()
        url = f"{ORIGEN}/{clave}?firma=subida"
        self._firmadas[url] = (clave, tipo, tamano)
        return url

    def url_de_descarga(self, clave: str, vigencia: int) -> str:
        self._responder()
        return f"{ORIGEN}/{clave}?firma=descarga"

    def existe(self, clave: str) -> bool:
        self._responder()
        return clave in self.objetos

    def leer(self, clave: str) -> bytes:
        self._responder()
        if clave not in self.objetos:
            raise FileNotFoundError(clave)
        return self.objetos[clave]

    def tamano(self, clave: str) -> int:
        return len(self.leer(clave))

    def guardar(self, clave: str, datos: bytes, tipo: str) -> None:
        self._responder()
        self.objetos[clave] = datos

    def borrar(self, clave: str) -> None:
        self._responder()
        self.objetos.pop(clave, None)

    def subir(self, url: str, datos: bytes, cabeceras: dict[str, str]) -> str:
        """El PUT del navegador. Devuelve la clave guardada."""
        if url not in self._firmadas:
            raise SubidaRechazada(f"{urlsplit(url).path}: firma inválida")
        clave, tipo, tamano = self._firmadas[url]
        if cabeceras.get("Content-Type") != tipo or len(datos) != tamano:
            raise SubidaRechazada("el tipo o el tamaño no son los firmados")
        self.objetos[clave] = datos
        return clave

    def _responder(self) -> None:
        if self.caido:
            raise ConnectionError("R2 no responde")
