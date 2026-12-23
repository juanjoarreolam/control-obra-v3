"""Dobles para las pruebas: el del servicio de consulta del SAT (fixture `sat_en_memoria`) y el de
la verificación del sello (`SelloEnMemoria`, fixture `sello_en_memoria`).

Responde lo que la prueba le pide de cada UUID (`responder`) y, si no le pidió nada, «Vigente».
Guarda las expresiones que le preguntaron, en orden (`consultados` da sus UUID). No responde
(`SinRespuesta`) por los UUID de `sin_respuesta`, ni a nadie con `caido = True`, ni si `tarda` más
que el tiempo límite: entonces gasta el tiempo límite entero, como una consulta que se agota. Su
reloj avanza lo que tarda cada consulta; no espera de verdad.

Para las pruebas de varias consultas a la vez, `detener` lo vuelve un SAT lento de verdad: cada
pregunta que llega espera, ya anotada, hasta `soltar`; `esperar_en_curso(n)` espera a que haya `n`
esperando. Con `falla`, cada pregunta lanza ese error a media consulta, como un servicio que se
rompe.
"""

import threading

from cfdi.estatus import Estatus, SinRespuesta
from cfdi.lector import CfdiRechazado, leer
from cfdi.sello import NO_COINCIDE, SelloInvalido

# Lo más que espera una pregunta detenida, o la prueba a que lleguen: que nada se quede atorado.
ESPERA = 30  # segundos

VIGENTE = Estatus(
    codigo_estatus="S - Comprobante obtenido satisfactoriamente.",
    estado="Vigente",
    es_cancelable="Cancelable con aceptación",
    estatus_cancelacion="",
    validacion_efos="200",
)
CANCELADO = Estatus(
    codigo_estatus="S - Comprobante obtenido satisfactoriamente.",
    estado="Cancelado",
    es_cancelable="Cancelable con aceptación",
    estatus_cancelacion="Cancelado con aceptación",
    validacion_efos="200",
)
NO_ENCONTRADO = Estatus(
    codigo_estatus="N - 602: Comprobante no encontrado.",
    estado="No Encontrado",
    es_cancelable="",
    estatus_cancelacion="",
    validacion_efos="",
)


class SatEnMemoria:
    def __init__(self):
        self.respuestas: dict[str, Estatus] = {}  # por UUID, en mayúsculas
        self.sin_respuesta: set[str] = set()  # UUID por los que no responde
        self.caido = False
        self.tarda = 0.0  # segundos por consulta
        self.expresiones: list[str] = []  # las que le preguntaron, en orden
        self.falla: Exception | None = None  # lo que lanza a media consulta
        self._ahora = 0.0
        self._abierto = threading.Event()
        self._abierto.set()
        self._en_curso = 0
        self._cambio = threading.Condition()

    def detener(self) -> None:
        """Las preguntas que lleguen esperan, ya anotadas, hasta `soltar`."""
        self._abierto.clear()

    def soltar(self) -> None:
        self._abierto.set()

    def esperar_en_curso(self, cuantas: int, espera: float = ESPERA) -> bool:
        """¿Llegan a haber `cuantas` preguntas esperando respuesta en a lo más `espera` s?"""
        with self._cambio:
            return self._cambio.wait_for(lambda: self._en_curso >= cuantas, timeout=espera)

    @property
    def en_curso(self) -> int:
        """Cuántas preguntas esperan respuesta ahora mismo."""
        return self._en_curso

    def responder(self, uuid: str, estatus: Estatus) -> None:
        self.respuestas[uuid.upper()] = estatus

    @property
    def consultados(self) -> list[str]:
        """Los UUID por los que le preguntaron (`expresiones`), tal como llegaron y en orden."""
        return [_partes(expresion)["id"] for expresion in self.expresiones]

    def consultar(self, expresion: str, tiempo_limite: float) -> Estatus:
        self.expresiones.append(expresion)
        with self._cambio:
            self._en_curso += 1
            self._cambio.notify_all()
        try:
            self._abierto.wait(timeout=ESPERA)
            if self.falla is not None:
                raise self.falla
        finally:
            with self._cambio:
                self._en_curso -= 1
                self._cambio.notify_all()
        uuid = _partes(expresion)["id"].upper()
        if self.caido or uuid in self.sin_respuesta or self.tarda > tiempo_limite:
            self._ahora += tiempo_limite
            raise SinRespuesta("El SAT no respondió.")
        self._ahora += self.tarda
        return self.respuestas.get(uuid, VIGENTE)

    def reloj(self) -> float:
        return self._ahora


class SelloEnMemoria:
    """Doble de la verificación del sello (`cfdi.sello.usar`): los XML inventados de las pruebas y
    de la guía no traen un sello de verdad. Acepta todo, salvo los UUID que la prueba le pide
    rechazar (`rechazar`), con su motivo y, si se pide, para reintentar. Lee el UUID del timbre
    con el lector; lo que el lector no lee, lo acepta: la subida ya lo rechazó. Guarda los UUID
    que verificó, en orden."""

    def __init__(self):
        self.rechazos: dict[str, tuple[str, bool]] = {}  # por UUID, en mayúsculas
        self.verificados: list[str] = []

    def rechazar(self, uuid: str, motivo: str = NO_COINCIDE, *, reintentar: bool = False) -> None:
        self.rechazos[uuid.upper()] = (motivo, reintentar)

    def verificar(self, contenido: bytes) -> None:
        try:
            uuid = leer(contenido).uuid
        except CfdiRechazado:
            return
        self.verificados.append(uuid)
        if uuid in self.rechazos:
            motivo, reintentar = self.rechazos[uuid]
            raise SelloInvalido(motivo, reintentar=reintentar)


def _partes(expresion: str) -> dict[str, str]:
    """`?id=…&re=…` como dict; el sello en base64 puede traer «=», «+» y «/» tal cual."""
    return dict(parte.split("=", 1) for parte in expresion.removeprefix("?").split("&"))
