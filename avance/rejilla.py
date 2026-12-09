"""La rejilla de captura de la hoja de avance (#24 de la spec #20; ADR 0031): lo que pinta cada
renglón y cómo se lee lo que manda el formulario. La hoja (`avance.hoja`) dice qué partidas van y
en qué % están; la rejilla les pone su medida, lo que llevaban y el campo «Hoy».

    de(la_hoja, de_la_hoja, envio=None, cambiaron=()) -> Rejilla
                                    -> los grupos de la hoja con sus renglones (`Renglon`) y los
                                       que ya no son de aquí; con `envio`, lo que se escribió, para
                                       volver a pintarlo; con `cambiaron`, los pk de las partidas
                                       que cambiaron mientras se capturaba
    leer(post) -> Envio             -> lo escrito en cada «Hoy» y el % que tenía cada renglón
    Envio.para_capturar(la_hoja) -> ({cargo: valor}, {cargo: %})
                                    -> lo que se registra (`capturas.registrar`); EnvioRechazado
                                       con la partida en su porqué si un valor no se lee

**Los campos**, por renglón (pk de la partida): `cantidad-<pk>` o `porcentaje-<pk>`, lo escrito en
«Hoy» (vacío o con solo espacios: sin cambio), y `tenia-<pk>`, el % que tenía al abrir la hoja.
Una partida con medida del avance se captura en la cantidad acumulada hecha contra ella; sin
medida, en %. La medida la pone el servidor (`vigente.medidas`): una cantidad para una partida sin
medida la rechaza la captura.

**Llevaba** (`reglas.llevaba`): la cantidad de la última captura si se hizo contra el total de
hoy; si no, la derivada del % por el total, marcada; sin medida, solo el %. Lo que ya no es de
aquí (retirada, movida a otro lote) no se mide en este lote: se pinta con la medida de su última
captura, si la tuvo.
"""

import re
from dataclasses import dataclass, field

from avance import hoja, reglas
from avance.porcentajes import Avance, DeLaHoja
from cuentas import enviados
from presupuesto import vigente
from presupuesto.agrupar import Grupo

CANTIDAD, PORCENTAJE = "cantidad", "porcentaje"
_HOY = re.compile(rf"({CANTIDAD}|{PORCENTAJE})-(\d+)")
_TENIA = re.compile(r"tenia-(\d+)")


class EnvioRechazado(ValueError):
    """Lo que mandó el formulario no se registra; el mensaje dice por qué y de qué partida."""


_NO_ES_DE_LA_HOJA = "Una de las partidas que mandaste no está en esta hoja: vuelve a abrirla."


@dataclass(frozen=True)
class Renglon:
    """Un renglón de la rejilla: la partida de la hoja (`fila`), su medida del avance en el lote
    (None sin medida), lo que llevaba y su campo «Hoy»: en qué se captura (`en`, `CANTIDAD` o
    `PORCENTAJE`), lo escrito al volver y el % que manda como visto al abrir (`tenia`).
    `cambio`: cambió mientras se capturaba y no se registró."""

    fila: hoja.PartidaEnLaHoja
    medida: vigente.Medida | None
    llevaba: reglas.Llevaba
    en: str
    tenia: int
    escrito: str = ""
    cambio: bool = False

    @property
    def campo(self) -> str:
        return f"{self.en}-{self.fila.partida.pk}"

    @property
    def en_cantidad(self) -> bool:
        return self.en == CANTIDAD


@dataclass(frozen=True)
class DelGrupo:
    grupo: Grupo
    avance: Avance  # el % del grupo y, a quien ve costos, su importe
    renglones: list[Renglon]


@dataclass(frozen=True)
class Rejilla:
    grupos: list[DelGrupo]
    otras: list[Renglon]  # las que ya no son de aquí, en solo lectura


@dataclass(frozen=True)
class Envio:
    """Lo que mandó el formulario, leído sin validar: lo escrito en cada «Hoy» (`{pk: {en:
    texto}}`, solo lo que no va vacío; con `CANTIDAD` y `PORCENTAJE` si el renglón trajo los
    dos) y el % que tenía cada renglón al abrir (`{pk: %}`). `pk_que_no_se_lee`: algún «Hoy»
    con algo escrito trae uno; `para_capturar` lo rechaza como el de una partida de otra hoja."""

    escritos: dict[int, dict[str, str]] = field(default_factory=dict)
    tenia: dict[int, int] = field(default_factory=dict)
    pk_que_no_se_lee: bool = False

    def solo(self, pks) -> "Envio":
        """Lo escrito en esos renglones, nada más."""
        return Envio({pk: e for pk, e in self.escritos.items() if pk in pks})

    def para_capturar(self, la_hoja: hoja.Hoja) -> tuple[dict, dict]:
        """Lo que se registra: `{(partida, pk del lote): valor}` de cada renglón con algo
        escrito (`reglas.valor_escrito`) y `{(partida, pk del lote): %}` de lo que se vio al
        abrir. `EnvioRechazado` si un valor no se lee o el renglón trae su cantidad y su % (lo
        dice `reglas.valor_escrito`), con la partida en su porqué, o si un renglón no es de la
        hoja."""
        if self.pk_que_no_se_lee:
            raise EnvioRechazado(_NO_ES_DE_LA_HOJA)
        lote = la_hoja.lote.pk if la_hoja.lote else None
        por_pk = {fila.partida.pk: fila.partida for fila in la_hoja.filas + la_hoja.otras}
        valores, vistos = {}, {}
        for pk, escrito in self.escritos.items():
            partida = por_pk.get(pk)
            if partida is None:
                raise EnvioRechazado(_NO_ES_DE_LA_HOJA)
            try:
                valor = reglas.valor_escrito(
                    porcentaje=escrito.get(PORCENTAJE, ""), cantidad=escrito.get(CANTIDAD, "")
                )
            except reglas.ValorInvalido as rechazo:
                raise EnvioRechazado(f"«{partida.nombre}»: {rechazo}") from None
            if valor is None:
                continue
            valores[(partida, lote)] = valor
            if pk in self.tenia:
                vistos[(partida, lote)] = self.tenia[pk]
        return valores, vistos


def leer(post) -> Envio:
    """Lo que manda el formulario de la hoja: lo escrito en «Hoy» de cada renglón, sin lo que va
    vacío o con solo espacios, y el % que tenía al abrir. Si un renglón trae su cantidad y su %,
    van los dos: `para_capturar` lo rechaza."""
    escritos: dict[int, dict[str, str]] = {}
    tenia: dict[int, int] = {}
    pk_que_no_se_lee = False
    for nombre, texto in post.items():
        if hoy := _HOY.fullmatch(nombre):
            if not texto.strip():
                continue
            if (pk := enviados.entero(hoy[2])) is None:
                pk_que_no_se_lee = True
            else:
                escritos.setdefault(pk, {})[hoy[1]] = texto
        elif visto := _TENIA.fullmatch(nombre):
            pk, paso = enviados.entero(visto[1]), enviados.entero(texto)
            if pk is not None and paso is not None:
                tenia[pk] = paso
    return Envio(escritos, tenia, pk_que_no_se_lee)


def de(
    la_hoja: hoja.Hoja, de_la_hoja: DeLaHoja, envio: Envio | None = None, cambiaron=()
) -> Rejilla:
    """Los grupos de la hoja (con el % y el importe de `de_la_hoja`) con sus renglones, y los
    que ya no son de aquí. La medida de cada partida vigente en el lote, en dos consultas
    (`vigente.medidas`), sin importar cuántas."""
    envio = envio or Envio()
    lote = la_hoja.lote.pk if la_hoja.lote else None
    medidas = vigente.medidas([(fila.partida, lote) for fila in la_hoja.filas])

    def renglon(fila: hoja.PartidaEnLaHoja, medida: vigente.Medida | None) -> Renglon:
        pk = fila.partida.pk
        # Lo escrito al volver, en el campo en que vino (el primero, si trajo los dos).
        vacio = (CANTIDAD if medida else PORCENTAJE, "")
        en, escrito = next(iter(envio.escritos.get(pk, {}).items()), vacio)
        if medida is None:
            en = PORCENTAJE  # sin medida, «Hoy» va en %, aunque se haya mandado una cantidad
        return Renglon(
            fila,
            medida,
            reglas.llevaba(fila.paso, medida, fila.instantanea),
            en,
            envio.tenia.get(pk, fila.paso),
            escrito,
            pk in cambiaron,
        )

    grupos = [
        DelGrupo(
            grupo,
            avance,
            [renglon(fila, medidas[(fila.partida.pk, lote)]) for fila in grupo.filas],
        )
        for grupo, avance in de_la_hoja.grupos
    ]
    otras = [renglon(fila, _de_su_ultima_captura(fila)) for fila in la_hoja.otras]
    return Rejilla(grupos, otras)


def _de_su_ultima_captura(fila: hoja.PartidaEnLaHoja) -> vigente.Medida | None:
    """La medida con que se capturó la última vez la que ya no es de aquí, si fue en cantidad."""
    if fila.instantanea is None:
        return None
    return vigente.Medida(fila.instantanea.total, fila.instantanea.unidad)
