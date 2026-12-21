"""El estatus de un CFDI en el SAT: el servicio público de consulta, sin credenciales.

    Pregunta(rfc_emisor, rfc_receptor, total, uuid, sello)  # lo que se pregunta de un CFDI
    consultar(preguntas, *, por_consulta, en_total) -> [Estatus | None]  # SatOcupado
    usar(sat) -> anterior                                   # en pruebas, el doble
    liberar_los_lugares()                                   # en pruebas, todos libres otra vez

Se le pregunta con la expresión del QR de la representación impresa (Anexo 20, rubro I.D) y
responde cinco textos (`Estatus`), que se guardan tal como llegan: el SAT no documenta todos sus
valores. De ellos solo se deriva si está cancelado, si el SAT no lo encuentra (`No Encontrado`,
con el código que traiga: 601, 602…) y si el emisor está en la lista del 69-B. Cualquier otro
estado («Expirado», por ejemplo) se muestra tal cual y cuenta como vigente.

Si el SAT no responde a tiempo, o responde algo que no se entiende, esa pregunta queda sin
respuesta (None) y las demás siguen. Cada consulta espera a lo más `por_consulta` segundos, y
todas juntas, `en_total`: las que ya no alcanzan ni se preguntan.

A lo más `LUGARES` consultas esperan al SAT a la vez: cada llamada a `consultar` ocupa un lugar
mientras pregunta, haga las preguntas que haga, y lo suelta al terminar, también si algo falla a
media consulta. La que llega sin lugar no espera ni pregunta nada: `SatOcupado`, con el mensaje
para quien la pidió. Una llamada sin preguntas no ocupa lugar. Cada espera al SAT ocupa un hilo del
web (`gunicorn.conf.py`), y con todos ocupados nadie más recibe respuesta, ni la revisión de salud
de Render: el tope deja hilos libres para lo demás (ADR 0035). Es por proceso, como el turno de los
trabajos pesados (`archivos.turno`); con un solo proceso en Render (`WEB_CONCURRENCY=1`), es el de
toda la app.

El servicio es el de verdad (`cfdi.soap.PorSoap`) o, en pruebas, el doble
`cfdi.memoria.SatEnMemoria` (fixture `sat_en_memoria`, en todas): ninguna prueba toca el SAT.
"""

import functools
import threading
from dataclasses import dataclass
from decimal import Decimal
from typing import Protocol


@dataclass(frozen=True)
class Estatus:
    """La respuesta del SAT, con sus textos tal como llegan ("" si no trae alguno)."""

    codigo_estatus: str  # «S - Comprobante obtenido satisfactoriamente.», «N - 602…»
    estado: str  # Vigente, Cancelado, No Encontrado
    es_cancelable: str
    estatus_cancelacion: str  # vacío si nadie pidió cancelarlo; «En proceso»…
    validacion_efos: str  # 200 o 201: el emisor no está en la lista del 69-B; 100 a 104, sí

    @property
    def cancelado(self) -> bool:
        return self.estado == CANCELADO

    @property
    def vigente(self) -> bool:
        return self.estado == VIGENTE

    @property
    def no_encontrado(self) -> bool:
        """El SAT no tiene un CFDI con esos datos, con cualquier código («N - 601…», «N - 602…»)."""
        return self.estado == NO_ENCONTRADO

    @property
    def emisor_en_el_69b(self) -> bool:
        """El emisor está en la lista del artículo 69-B del CFF (empresas que facturan
        operaciones simuladas)."""
        return self.validacion_efos in EFOS_EN_LA_LISTA


# Los textos de la respuesta de los que se deriva algo. Los de `Estado` no los documenta el SAT
# (son los de la librería phpcfdi/sat-estado-cfdi y los de las llamadas reales); los de
# `ValidacionEFOS`, sí.
VIGENTE = "Vigente"
CANCELADO = "Cancelado"
NO_ENCONTRADO = "No Encontrado"
EFOS_EN_LA_LISTA = frozenset({"100", "101", "102", "103", "104"})


class SinRespuesta(Exception):
    """El SAT no respondió a tiempo, o respondió algo que no se entiende."""


# Cuántas consultas esperan al SAT a la vez, en este proceso.
LUGARES = 2

_lugares = threading.BoundedSemaphore(LUGARES)


def liberar_los_lugares() -> None:
    """Deja libres los `LUGARES`, como al arrancar el proceso. Es para las pruebas (fixture
    `sat_en_memoria`): una que se cortó con una consulta detenida no se los quita a la siguiente."""
    global _lugares
    _lugares = threading.BoundedSemaphore(LUGARES)


class SatOcupado(Exception):
    """Ya hay `LUGARES` consultas esperando al SAT: esta no se hizo."""

    MENSAJE = "El SAT está ocupado, intenta en un momento."

    def __init__(self):
        super().__init__(self.MENSAJE)


@dataclass(frozen=True)
class Pregunta:
    """Lo que se le pregunta al SAT de un CFDI."""

    rfc_emisor: str
    rfc_receptor: str
    total: Decimal  # el del CFDI
    uuid: str
    sello: str  # sus 8 últimos caracteres

    @property
    def expresion(self) -> str:
        """La del QR, en el orden del Anexo 20."""
        return (
            f"?id={self.uuid}&re={self.rfc_emisor}&rr={self.rfc_receptor}"
            f"&tt={_total(self.total)}&fe={self.sello}"
        )


def _total(total: Decimal) -> str:
    """El total sin ceros de más, pero con dos decimales al menos: «9847.18», «14300.00»,
    «0.1234». Así viene en el XML de casi todos los CFDI en pesos. Sin confirmar con un CFDI
    real: el Anexo 20 pide omitir los ceros no significativos, pero su ejemplo rellena con ceros
    (`0000014300.000000`)."""
    entero, _, decimales = f"{total.normalize():f}".partition(".")
    return f"{entero}.{decimales.ljust(2, '0')}"


class Sat(Protocol):
    """El servicio de consulta: el del SAT y, en pruebas, el doble."""

    def consultar(self, expresion: str, tiempo_limite: float) -> Estatus: ...  # SinRespuesta

    def reloj(self) -> float: ...  # segundos, de un reloj que solo avanza


_actual: Sat | None = None


def usar(sat: Sat | None) -> Sat | None:
    """Fija el servicio (None: el del SAT). Devuelve el anterior."""
    global _actual
    anterior, _actual = _actual, sat
    return anterior


def consultar(
    preguntas: list[Pregunta], *, por_consulta: float, en_total: float
) -> list[Estatus | None]:
    """La respuesta a cada pregunta, en su orden; None a las que el SAT no respondió o ya no
    alcanzaron el tiempo. `SatOcupado`, sin preguntar nada, si no hay lugar; sin preguntas, []
    sin ocupar ninguno."""
    if not preguntas:
        return []
    lugares = _lugares  # suelta el lugar donde lo tomó, aunque entretanto se liberen todos
    if not lugares.acquire(blocking=False):
        raise SatOcupado
    try:
        return _consultar(preguntas, por_consulta, en_total)
    finally:
        lugares.release()


def _consultar(
    preguntas: list[Pregunta], por_consulta: float, en_total: float
) -> list[Estatus | None]:
    sat = _sat()
    vence = sat.reloj() + en_total
    respuestas: list[Estatus | None] = []
    for pregunta in preguntas:
        queda = vence - sat.reloj()
        try:
            if queda <= 0:
                raise SinRespuesta("Ya no alcanzó el tiempo.")
            respuestas.append(sat.consultar(pregunta.expresion, min(por_consulta, queda)))
        except SinRespuesta:
            respuestas.append(None)
    return respuestas


def _sat() -> Sat:
    return _actual if _actual is not None else _del_sat()


@functools.cache
def _del_sat() -> Sat:
    from cfdi.soap import PorSoap

    return PorSoap()
