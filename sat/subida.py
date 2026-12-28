"""Sube a la app, por su entrada del script, lo que la regla le deja subir y aún no le ha
contestado; lo demás se queda en resguardo en el equipo del script (ADR 0033).

Cada subida empieza con la pregunta (`App.probar`, un envío sin archivos): la app contesta los RFC
de sus empresas, los pares (RFC de la empresa, RFC del proveedor) que el script puede subir y los
UUID de los comprobantes que guarda. Si no contesta o rechaza el token, no se envía nada: es la
falla de la noche, y nada cuenta como por subir, porque sin los pares no se sabe qué está en
resguardo.

Antes, de lo entregado sale lo que la app ya no guarda (salió al quitar la validación, al cambiar
un RFC o con la purga), salvo lo que contestó «rechazada», que nunca guardó: se vuelve a evaluar.
Luego, de cada XML del archivo que no está entregado se leen su receptor y su emisor, con los RFC
en mayúsculas y sin espacios, como la app:
- el que el lector no lee no se envía ni cuenta como por subir ni como falla; el registro lo anota
  con su motivo en cada corrida;
- el de un receptor que no es empresa de la app no se envía, para que su emisor no pase por el
  servidor: cuenta por reintentar en la clave de su empresa (`Entrega.por_reintentar`) y como falla
  de la noche, y el aviso pide darla de alta;
- el de un par que la app no permite queda **en resguardo**: no se envía, no se anota como
  entregado, no cuenta como falla ni como por subir y el estado para el aviso no lo menciona; el
  registro dice cuántos quedaron. Sube en la primera corrida después de que su emisor cumpla la
  regla, sin volver a bajarlo del SAT;
- lo demás se envía, en envíos de a lo más `POR_ENVIO` (20), los comprobantes que la entrada
  acepta en uno.

Una factura queda entregada cuando la app contesta su resultado (nueva, repetida o rechazada). Si
contesta «por reintentar» (`SE_REINTENTAN`) a algo de una empresa suya y de un par permitido, la
lista cambió entre la pregunta y el envío: queda en resguardo, sin falla ni aviso. Si lo contesta
porque la firmó una autoridad del SAT que esa versión de la app no conoce (ADR 0037), no es la
regla: no queda entregada ni en resguardo, cuenta por subir y como falla de la noche, para que el
aviso lo diga, y se reenvía cada noche hasta que la app la acepte. Esa causa se reconoce por el
código que la app contesta junto al motivo (`cfdi.sello.CODIGO_DE_AUTORIDAD_DESCONOCIDA`), no por
el texto del motivo, que la app puede redactar de otra forma. Si la app no
responde a un envío, lo que falta se reintenta en la corrida siguiente; si rechaza el token, no se
reintenta y se reporta.

En la carpeta de la configuración deja `entregadas.json`: cada archivo que la app ya contestó, por
su nombre en el archivo de XML, con lo que contestó.
"""

import json
from collections import Counter
from dataclasses import dataclass, field
from pathlib import Path
from typing import Protocol

from cfdi.lector import CfdiRechazado, leer
from cfdi.sello import CODIGO_DE_AUTORIDAD_DESCONOCIDA
from sat import en_disco
from sat.configuracion import Configuracion, limpio
from sat.descarga import Registro

POR_ENVIO = 20  # los comprobantes que la entrada del script acepta en un envío


class FallaDeLaApp(Exception):
    """La app no contestó la pregunta o el resultado de un envío; el mensaje dice qué pasó."""


class AppSinRespuesta(FallaDeLaApp):
    """No hubo conexión, la app tardó de más o contestó otra cosa que los resultados."""


class TokenRechazado(FallaDeLaApp):
    """La app no aceptó el token del script, o no hay token que mandarle."""


@dataclass(frozen=True)
class Contestada:
    """Lo que la app contestó de un archivo del envío."""

    archivo: str  # su nombre, como se envió
    que_paso: str  # nueva, repetida, rechazada o por_reintentar
    motivo: str = ""  # para personas: va al registro tal cual, no se compara
    codigo: str = ""  # el del motivo, si la app le da uno: lo que sí se compara


@dataclass(frozen=True)
class LoQueContesta:
    """Lo que la app contesta a la pregunta del script: lo único que el token lee de ella."""

    empresas: frozenset[str]  # los RFC de sus empresas
    pares: frozenset[tuple[str, str]]  # (RFC de la empresa, RFC del proveedor) que puede subir
    uuids: frozenset[str]  # los de los comprobantes que guarda, en mayúsculas, como el lector


class App(Protocol):
    def probar(self) -> LoQueContesta:
        """La pregunta: un envío sin archivos. `AppSinRespuesta` o `TokenRechazado` si la app
        no la contestó."""

    def subir(self, archivos: list[tuple[str, bytes]]) -> list[Contestada]:
        """Envía los XML (nombre y contenido) en un solo envío; lo que la app contestó de cada
        uno. `AppSinRespuesta` o `TokenRechazado` si no contestó."""


@dataclass
class Entrega:
    """Lo que una corrida reporta de la subida. Las cuentas van por la clave de la empresa que
    recibió cada factura; con None, las que no son de ninguna de la configuración. Lo que queda en
    resguardo y lo que el lector no lee no cuentan en ninguna."""

    entregadas: Counter[str | None] = field(default_factory=Counter)  # en la corrida
    por_subir: Counter[str | None] = field(default_factory=Counter)  # sin contestar o reintentar
    # Las que no se enviaron porque su receptor no es empresa de la app: también cuentan como
    # falla de la noche.
    por_reintentar: Counter[str | None] = field(default_factory=Counter)
    fallas: list[str] = field(default_factory=list)  # de la app: no respondió, rechazó el token
    token_rechazado: bool = False


def subir(configuracion: Configuracion, *, app: App, registro: Registro) -> Entrega:
    """Pregunta a la app qué puede subir y le envía, de 20 en 20, lo del archivo que lo cumple y aún
    no le ha contestado; lo demás queda en resguardo. Al primer envío que la app no contesta deja
    de enviar: lo que falta, lo reintenta la corrida siguiente. Lo que envía, lo que la app contesta
    con un motivo y cuántas quedaron en resguardo queda en `registro`."""
    entregadas = _Entregadas(configuracion.carpeta / "entregadas.json")
    archivo = configuracion.carpeta / "archivo"
    entrega = Entrega()
    try:
        contesta = app.probar()
    except FallaDeLaApp as falla:  # sin los pares no se sabe qué está en resguardo
        _falla_de_la_noche(entrega, registro, falla)
        return entrega
    if entregadas.sin_las_que_la_app_ya_no_guarda(archivo, contesta.uuids):
        entregadas.guardar()
    claves = {empresa.rfc: empresa.clave for empresa in configuracion.empresas}
    por_enviar: dict[Path, str | None] = {}  # cada XML, con la clave de su empresa
    en_resguardo = 0
    for xml in sorted(archivo.glob("*.xml")):
        if xml.name in entregadas:
            continue
        try:
            leido = leer(xml.read_bytes())
        except CfdiRechazado as rechazo:
            registro.anotar_de("app", f"{xml.name}, no se envió: {rechazo}")
            continue
        receptor, emisor = limpio(leido.rfc_receptor), limpio(leido.rfc_emisor)
        clave = claves.get(receptor)
        if receptor not in contesta.empresas:  # así su emisor no pasa por el servidor
            entrega.por_reintentar[clave] += 1
        elif (receptor, emisor) in contesta.pares:
            por_enviar[xml] = clave
        else:
            en_resguardo += 1
    falla: FallaDeLaApp | None = None
    resguardadas: set[Path] = set()  # las que la app dejó por reintentar: la regla cambió
    sin_autoridad = 0  # las que la app dejó por reintentar: no conoce a su autoridad
    for envio in _envios(list(por_enviar)):
        por_nombre = {xml.name: xml for xml in envio}
        try:
            contestadas = app.subir([(xml.name, xml.read_bytes()) for xml in envio])
        except FallaDeLaApp as cual:
            falla = cual  # lo que falta, la corrida siguiente
            break
        contestadas = [c for c in contestadas if c.archivo in por_nombre]
        for contestada in contestadas:
            xml = por_nombre[contestada.archivo]
            if contestada.que_paso in SE_REINTENTAN and _sin_autoridad(contestada):
                sin_autoridad += 1  # sigue por subir: la noche siguiente se reenvía
            elif contestada.que_paso in SE_REINTENTAN:  # la regla cambió desde la pregunta
                resguardadas.add(xml)
            elif contestada.archivo not in entregadas:
                entregadas.anotar(contestada)
                entrega.entregadas[por_enviar[xml]] += 1
        entregadas.guardar()
        _anotar_el_envio(registro, len(envio), contestadas)
    entrega.por_subir.update(
        clave
        for xml, clave in por_enviar.items()
        if xml.name not in entregadas and xml not in resguardadas
    )
    entrega.por_subir.update(entrega.por_reintentar)
    en_resguardo += len(resguardadas)
    _anotar_lo_que_no_se_envio(registro, sum(entrega.por_reintentar.values()), en_resguardo)
    if falla is not None:
        _falla_de_la_noche(entrega, registro, falla, quedan=sum(entrega.por_subir.values()))
    if sin_autoridad:
        entrega.fallas.append(
            f"la app dejó por reintentar {_cuantos(sin_autoridad, 'factura', 'facturas')}: "
            f"{'la' if sin_autoridad == 1 else 'las'} firmó una autoridad del SAT que esta versión "
            "de la app no conoce. "
            f"{'Se reenvía' if sin_autoridad == 1 else 'Se reenvían'} cada noche; "
            f"{'entra' if sin_autoridad == 1 else 'entran'} cuando la app se actualice."
        )
        registro.anotar_de("app", entrega.fallas[-1])
    return entrega


def _sin_autoridad(contestada: Contestada) -> bool:
    """¿La app la dejó por reintentar porque no conoce a la autoridad del SAT que la firmó?"""
    return contestada.codigo == CODIGO_DE_AUTORIDAD_DESCONOCIDA


def _falla_de_la_noche(
    entrega: Entrega, registro: Registro, falla: FallaDeLaApp, *, quedan: int | None = None
) -> None:
    """La falla de la noche cuando la app no contestó, también en `registro`: a la pregunta (sin
    `quedan`: no se envió nada) o a un envío, con las que `quedan` por subir."""
    por_subir = None if quedan is None else f"{_quedan(quedan)} por subir"
    if isinstance(falla, TokenRechazado):
        entrega.token_rechazado = True
        y_quedan = "" if por_subir is None else f" y {por_subir}"
        entrega.fallas.append(f"la app rechazó el token ({falla}); no se reintenta{y_quedan}.")
    else:
        despues = (
            "la corrida siguiente lo reintenta"
            if por_subir is None
            else f"{por_subir} para la corrida siguiente"
        )
        entrega.fallas.append(f"la app no respondió ({falla}); {despues}.")
    registro.anotar_de("app", entrega.fallas[0])


def _anotar_lo_que_no_se_envio(registro: Registro, sin_alta: int, en_resguardo: int) -> None:
    """Cuántas no se enviaron por ser de una empresa sin alta en la app, si alguna, y cuántas
    quedaron en resguardo, aunque sea ninguna: así se sabe que el filtro trabaja."""
    if sin_alta:
        registro.anotar_de(
            "app",
            f"no se {'envió' if sin_alta == 1 else 'enviaron'} "
            f"{_cuantos(sin_alta, 'factura', 'facturas')} de "
            f"{'una empresa' if sin_alta == 1 else 'empresas'} sin alta en la app.",
        )
    registro.anotar_de(
        "app",
        f"{'quedó' if en_resguardo == 1 else 'quedaron'} en resguardo "
        f"{_cuantos(en_resguardo, 'factura', 'facturas')}.",
    )


def _envios(pendientes: list[Path]) -> list[list[Path]]:
    return [pendientes[i : i + POR_ENVIO] for i in range(0, len(pendientes), POR_ENVIO)]


# Lo que la app contesta de un archivo (los valores de `compras.facturas.QuePaso`, que el script no
# importa: lo compara `tests/test_contrato_del_script.py`), en singular y en plural, en el orden en
# que se cuenta.
QUE_PASO = {
    "nueva": ("nueva", "nuevas"),
    "repetida": ("repetida", "repetidas"),
    "rechazada": ("rechazada", "rechazadas"),
    "por_reintentar": ("por reintentar", "por reintentar"),
}
# Lo que la app no guardó y pide reenviar: no queda entregado. Lo que se envía es de una empresa de
# la app y de un par permitido, así que es la regla, que cambió entre la pregunta y el envío: queda
# en resguardo; salvo que su código sea el de la autoridad que la app no conoce (`_sin_autoridad`).
SE_REINTENTAN = frozenset({"por_reintentar"})
# Lo que la app contestó sin guardarlo y no vale la pena reenviar: sigue entregado aunque la app no
# tenga su UUID.
NUNCA_GUARDADAS = frozenset({"rechazada"})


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

    def sin_las_que_la_app_ya_no_guarda(self, archivo: Path, guardados: frozenset[str]) -> bool:
        """Saca las que la app contestó y ya no guarda, por el UUID de su XML en `archivo`, para
        volver a evaluarlas: salieron de la app al quitar la validación, al cambiar un RFC o con la
        purga. No la rechazada, que la app nunca guardó, ni la que ya no está en `archivo` o el
        lector no lee. ¿Sacó alguna?"""
        sacadas = []
        for nombre, que_paso in self._datos.items():
            if que_paso in NUNCA_GUARDADAS:
                continue
            try:
                uuid = leer((archivo / nombre).read_bytes()).uuid
            except (OSError, CfdiRechazado):
                continue
            if uuid not in guardados:  # los dos, en mayúsculas
                sacadas.append(nombre)
        for nombre in sacadas:
            del self._datos[nombre]
        return bool(sacadas)

    def anotar(self, contestada: Contestada) -> None:
        self._datos[contestada.archivo] = contestada.que_paso

    def guardar(self) -> None:
        en_disco.escribir(self._ruta, json.dumps(self._datos, indent=2).encode())
