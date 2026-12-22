"""Doble del servicio de consulta del SAT para las pruebas (fixture `sat_en_memoria`).

Responde lo que la prueba le pide de cada UUID (`responder`) y, si no le pidió nada, «Vigente».
Guarda las expresiones que le preguntaron, en orden (`consultados` da sus UUID). No responde
(`SinRespuesta`) por los UUID de `sin_respuesta`, ni a nadie con `caido = True`, ni si `tarda` más
que el tiempo límite: entonces gasta el tiempo límite entero, como una consulta que se agota. Su
reloj avanza lo que tarda cada consulta; no espera de verdad.
"""

from cfdi.estatus import Estatus, SinRespuesta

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
        self._ahora = 0.0

    def responder(self, uuid: str, estatus: Estatus) -> None:
        self.respuestas[uuid.upper()] = estatus

    @property
    def consultados(self) -> list[str]:
        """Los UUID por los que le preguntaron (`expresiones`), tal como llegaron y en orden."""
        return [_partes(expresion)["id"] for expresion in self.expresiones]

    def consultar(self, expresion: str, tiempo_limite: float) -> Estatus:
        self.expresiones.append(expresion)
        uuid = _partes(expresion)["id"].upper()
        if self.caido or uuid in self.sin_respuesta or self.tarda > tiempo_limite:
            self._ahora += tiempo_limite
            raise SinRespuesta("El SAT no respondió.")
        self._ahora += self.tarda
        return self.respuestas.get(uuid, VIGENTE)

    def reloj(self) -> float:
        return self._ahora


def _partes(expresion: str) -> dict[str, str]:
    """`?id=…&re=…` como dict; el sello en base64 puede traer «=», «+» y «/» tal cual."""
    return dict(parte.split("=", 1) for parte in expresion.removeprefix("?").split("&"))
