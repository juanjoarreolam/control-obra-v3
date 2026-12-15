"""Sube a la app, por su entrada del script, las facturas del archivo que aún no le ha contestado.

Van en envíos de a lo más `POR_ENVIO` (20), los comprobantes que la entrada acepta en uno. Una
factura queda entregada cuando la app contesta su resultado (nueva, guardada sin mostrar, repetida
o rechazada), y no se vuelve a enviar; salvo «por reintentar» (`SE_REINTENTAN`): la app no guardó
nada de ella porque su receptor no es una empresa suya, casi siempre un alta que falta. Esa no
queda entregada, se reenvía en la corrida siguiente y cuenta como falla de la noche; la entrega la
cuenta por la clave de la empresa (`Entrega.por_reintentar`), aparte de las fallas. Si la app no
responde, lo que falta se reintenta en la corrida siguiente; si rechaza el token, no se reintenta
y se reporta.

En la carpeta de la configuración deja `entregadas.json`: cada archivo que la app ya contestó, por
su nombre en el archivo de XML, con lo que contestó.
"""

import json
from collections import Counter
from dataclasses import dataclass, field
from pathlib import Path
from typing import Protocol

from cfdi.lector import CfdiRechazado, leer
from sat import en_disco
from sat.configuracion import Configuracion
from sat.descarga import Registro

POR_ENVIO = 20  # los comprobantes que la entrada del script acepta en un envío


class FallaDeLaApp(Exception):
    """La app no contestó el resultado de un envío; el mensaje dice qué pasó."""


class AppSinRespuesta(FallaDeLaApp):
    """No hubo conexión, la app tardó de más o contestó otra cosa que los resultados."""


class TokenRechazado(FallaDeLaApp):
    """La app no aceptó el token del script, o no hay token que mandarle."""


@dataclass(frozen=True)
class Contestada:
    """Lo que la app contestó de un archivo del envío."""

    archivo: str  # su nombre, como se envió
    que_paso: str  # nueva, sin_mostrar, repetida, rechazada o por_reintentar
    motivo: str = ""


class App(Protocol):
    def subir(self, archivos: list[tuple[str, bytes]]) -> list[Contestada]:
        """Envía los XML (nombre y contenido) en un solo envío; lo que la app contestó de cada
        uno. `AppSinRespuesta` o `TokenRechazado` si no contestó."""


@dataclass
class Entrega:
    """Lo que una corrida reporta de la subida. Las cuentas van por la clave de la empresa que
    recibió cada factura; con None, las que no son de ninguna de la configuración o que el lector
    no lee."""

    entregadas: Counter[str | None] = field(default_factory=Counter)  # en la corrida
    por_subir: Counter[str | None] = field(default_factory=Counter)  # sin contestar o reintentar
    # Las que la app dejó por reintentar en la corrida: también cuentan como falla de la noche.
    por_reintentar: Counter[str | None] = field(default_factory=Counter)
    fallas: list[str] = field(default_factory=list)  # de la app: no respondió, rechazó el token
    token_rechazado: bool = False


def subir(configuracion: Configuracion, *, app: App, registro: Registro) -> Entrega:
    """Envía a la app los XML del archivo que aún no le ha contestado, de 20 en 20. Al primer
    envío que la app no contesta deja de enviar: lo que falta, lo reintenta la corrida siguiente.
    Lo que envía y lo que la app contesta con un motivo queda en `registro`."""
    entregadas = _Entregadas(configuracion.carpeta / "entregadas.json")
    claves = {empresa.rfc: empresa.clave for empresa in configuracion.empresas}
    archivo = configuracion.carpeta / "archivo"
    pendientes = {
        xml: _de_quien(xml.read_bytes(), claves)
        for xml in sorted(archivo.glob("*.xml"))
        if xml.name not in entregadas
    }
    entrega = Entrega()
    falla: FallaDeLaApp | None = None
    motivos: list[str] = []  # los de las que la app dejó por reintentar
    for envio in _envios(list(pendientes)):
        por_nombre = {xml.name: xml for xml in envio}
        try:
            contestadas = app.subir([(xml.name, xml.read_bytes()) for xml in envio])
        except FallaDeLaApp as cual:
            falla = cual  # lo que falta, la corrida siguiente
            break
        contestadas = [c for c in contestadas if c.archivo in por_nombre]
        for contestada in contestadas:
            clave = pendientes[por_nombre[contestada.archivo]]
            if contestada.que_paso in SE_REINTENTAN:  # la corrida siguiente
                entrega.por_reintentar[clave] += 1
                if contestada.motivo:
                    motivos.append(contestada.motivo)
            elif contestada.archivo not in entregadas:
                entregadas.anotar(contestada)
                entrega.entregadas[clave] += 1
        entregadas.guardar()
        _anotar_el_envio(registro, len(envio), contestadas)
    entrega.por_subir.update(
        clave for xml, clave in pendientes.items() if xml.name not in entregadas
    )
    quedan = _quedan(sum(entrega.por_subir.values()))
    if isinstance(falla, TokenRechazado):
        entrega.token_rechazado = True
        entrega.fallas.append(
            f"la app rechazó el token ({falla}); no se reintenta y {quedan} por subir."
        )
    elif falla is not None:
        entrega.fallas.append(
            f"la app no respondió ({falla}); {quedan} por subir para la corrida siguiente."
        )
    for texto in entrega.fallas:
        registro.anotar_de("app", texto)
    n = sum(entrega.por_reintentar.values())
    if n:
        # Cada motivo una vez: el de varias facturas de la misma empresa es el mismo. Solo en el
        # registro: el estado para el aviso lleva la cuenta por empresa, sin el RFC del motivo.
        por_que = " ".join(dict.fromkeys(motivos))
        registro.anotar_de(
            "app",
            f"la app dejó {_cuantos(n, 'factura', 'facturas')} por reintentar; la corrida "
            f"siguiente {'la' if n == 1 else 'las'} reenvía" + (f": {por_que}" if por_que else "."),
        )
    return entrega


def _envios(pendientes: list[Path]) -> list[list[Path]]:
    return [pendientes[i : i + POR_ENVIO] for i in range(0, len(pendientes), POR_ENVIO)]


# Lo que la app contesta de un archivo (los valores de `compras.facturas.QuePaso`, que el script no
# importa: lo compara `tests/test_contrato_del_script.py`), en singular y en plural, en el orden en
# que se cuenta.
QUE_PASO = {
    "nueva": ("nueva", "nuevas"),
    "sin_mostrar": ("guardada sin mostrar", "guardadas sin mostrar"),
    "repetida": ("repetida", "repetidas"),
    "rechazada": ("rechazada", "rechazadas"),
    "por_reintentar": ("por reintentar", "por reintentar"),
}
# Lo que la app no guardó y pide reenviar: no queda entregado.
SE_REINTENTAN = frozenset({"por_reintentar"})


def _anotar_el_envio(registro: Registro, enviadas: int, contestadas: list[Contestada]) -> None:
    """Cuántas envió y qué contestó la app de ellas; de cada una con un motivo, el motivo."""
    cuantas = Counter(contestada.que_paso for contestada in contestadas)
    orden = [*QUE_PASO, *(que for que in cuantas if que not in QUE_PASO)]
    partes = [
        _cuantos(cuantas[que], *QUE_PASO.get(que, (que, que))) for que in orden if cuantas[que]
    ]
    if len(contestadas) < enviadas:
        partes.append(f"{enviadas - len(contestadas)} sin resultado")
    lista = partes[0] if len(partes) == 1 else f"{', '.join(partes[:-1])} y {partes[-1]}"
    registro.anotar_de("app", f"envió {_cuantos(enviadas, 'factura', 'facturas')}: {lista}.")
    for contestada in contestadas:
        if contestada.motivo:
            que = QUE_PASO.get(contestada.que_paso, (contestada.que_paso,))[0]
            registro.anotar_de("app", f"{contestada.archivo}, {que}: {contestada.motivo}")


def _de_quien(xml: bytes, claves: dict[str, str]) -> str | None:
    """La clave de la empresa que recibió la factura, por el RFC del receptor."""
    try:
        return claves.get(leer(xml).rfc_receptor)
    except CfdiRechazado:
        return None


def _quedan(n: int) -> str:
    return f"{'queda' if n == 1 else 'quedan'} {_cuantos(n, 'factura', 'facturas')}"


def _cuantos(n: int, uno: str, varios: str) -> str:
    return f"{n} {uno if n == 1 else varios}"


class _Entregadas:
    """Los archivos que la app ya contestó, por nombre, con lo que contestó."""

    def __init__(self, ruta: Path):
        self._ruta = ruta
        self._datos: dict[str, str] = en_disco.leer_json(ruta)

    def __contains__(self, nombre: str) -> bool:
        return nombre in self._datos

    def anotar(self, contestada: Contestada) -> None:
        self._datos[contestada.archivo] = contestada.que_paso

    def guardar(self) -> None:
        en_disco.escribir(self._ruta, json.dumps(self._datos, indent=2).encode())
