"""El nombre de la partida en cascada en las listas: el agrupador en su columna, una sola vez
sobre sus partidas seguidas, y cada partida con lo suyo.

    {% load cascada %}
    {% for fila in grupo.filas|en_cascada:"partida" %}
      <tr>{% include "_nombre_en_cascada.html" with cascada=fila enlace=... %}…fila.fila…</tr>
    {% endfor %}

`en_cascada` recibe las filas en el orden en que se pintan y, como argumento, el atributo de la
fila que es su partida o su posición (vacío: la fila misma). Lo que dibuja el par de celdas es
`templates/_nombre_en_cascada.html`. El nombre sigue siendo uno (`PartidaDeControl.nombre`): en
mensajes, selectores, el PDF y el Excel va en una línea."""

from dataclasses import dataclass
from urllib.parse import urlencode

from django import template

from presupuesto.models import con_su_agrupador

register = template.Library()


@dataclass(frozen=True)
class EnCascada:
    """Una fila de la lista con el nombre de su partida en dos partes.

    `abarca`: cuántas filas seguidas, desde esta, llevan el mismo agrupador (la celda del
    agrupador va solo en la primera, con ese `rowspan`); 0 en las demás. Sin agrupador
    (`agrupador` vacío) el nombre ocupa las dos columnas."""

    fila: object
    agrupador: str
    propio: str
    abarca: int

    @property
    def nombre(self) -> str:
        """El nombre entero, «agrupador › propio»: lo que lee el lector de pantalla."""
        return con_su_agrupador(self.agrupador, self.propio)


def _partida(fila, ruta: str):
    for atributo in filter(None, ruta.split(".")):
        fila = getattr(fila, atributo)
    return fila


@register.simple_tag
def consulta(**valores) -> str:
    """La liga de un renglón que solo cambia la cadena de consulta, para `enlace`:
    `{% consulta insumo=insumo.pk p=partida.pk as enlace %}` da «?insumo=3&p=8»."""
    return "?" + urlencode(valores)


@dataclass(frozen=True)
class Ofrecida:
    """Una fila de un selector de partida (`ofrecidas`): la `posicion` y, si se ofrece sin lote,
    la `partida` a la que liga (`Posicion.se_ofrecen_sin_lote`); None si se ofrece por sus
    lotes. Su nombre es el de esa partida o, sin ella, el de la posición."""

    posicion: object  # vigente.Posicion
    partida: object | None  # PartidaDeControl

    @property
    def partes_del_nombre(self) -> tuple[str, str]:
        return (self.partida or self.posicion).partes_del_nombre


@register.filter
def ofrecidas(posiciones) -> list[Ofrecida]:
    """Las filas de un selector de partida (la requisición, la salida del almacén), en el orden
    de las posiciones: una por posición con alguna partida en un lote y, de las demás, una por
    cada partida que se ofrece sin lote. Va antes de `en_cascada`, que cuenta filas:
    `{% for cascada in grupo.filas|ofrecidas|en_cascada %}`."""
    return [
        Ofrecida(posicion, partida)
        for posicion in posiciones
        for partida in posicion.se_ofrecen_sin_lote or [None]
    ]


@register.filter
def en_cascada(filas, ruta: str = "") -> list[EnCascada]:
    partes = [(fila, *_partida(fila, ruta).partes_del_nombre) for fila in filas]
    resultado = []
    for i, (fila, agrupador, propio) in enumerate(partes):
        sigue = i > 0 and agrupador and partes[i - 1][1] == agrupador
        abarca = 0
        if not sigue:
            abarca = 1
            while i + abarca < len(partes) and agrupador and partes[i + abarca][1] == agrupador:
                abarca += 1
        resultado.append(EnCascada(fila, agrupador, propio, abarca))
    return resultado
