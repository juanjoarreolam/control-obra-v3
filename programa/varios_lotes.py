"""«Programar en varios lotes» (spec #620): varias partidas de control, cada una a su paso, en la
misma semana y en los lotes que se marquen, con un solo guardado. Lo que la pantalla
(`views.en_masa`) pinta y lo que lee del envío.

    grupos(presupuesto, posiciones, pasos) -> [GrupoDePartidas]
                                                     # la lista «Partidas y el paso de cada una»
    leer(obra, posiciones, lotes, datos) -> Pedido   # el envío, revisado una vez
    cambios(posiciones, pedido) -> [Cambio]          # lo que se manda a `actividades.guardar`
    resumen(posiciones, pedido, guardado) -> Resumen # lo que se dice al guardar
    vuelta(pedido) -> [(nombre, valor)]              # los lotes y la semana, al volver
    al_volver(lotes, datos) -> Pedido                # lo que la dirección trae marcado

Cada renglón de la lista es una posición (`vigente.posiciones`) con alguna partida en un lote: se
nombra por la que manda en ella y cuenta en cuántos lotes está. Van agrupadas por etiqueta de
ubicación (`agrupar.por_etiqueta`, lo sin etiqueta al final) y, dentro, juntas las seguidas que
comparten agrupador de la partida (`partes_del_nombre`); la que no tiene agrupador va sola.

El envío trae `paso-<clave de la posición>` (vacío o ausente: «—», no la toques), `lote` (uno por
lote marcado) y `semana`. Lo que no es de este presupuesto se ignora. Ningún cambio sale con paso
vacío: esta pantalla nunca borra; quitar una actividad es de la hoja de su lote."""

import datetime
from collections import defaultdict
from dataclasses import dataclass, field

from cuentas.fechas import fecha
from presupuesto.agrupar import por_etiqueta
from presupuesto.models import Lote, Presupuesto
from presupuesto.vigente import Posicion
from programa import reglas, semanas
from programa.reglas import POR_PASOS, Cambio

FALTA = "Marca al menos un lote, elige la semana y ponle paso a una partida."
SEMANA_NO_EDITABLE = "Elige una de las 4 semanas siguientes a la en curso."


def campo(posicion: Posicion) -> str:
    """El campo del formulario con el paso de la posición."""
    return f"paso-{posicion.clave}"


@dataclass
class Renglon:
    """Una posición en la lista, con el paso que trae (`""`: «—»)."""

    posicion: Posicion
    paso: str = ""

    @property
    def clave(self) -> int:
        return self.posicion.clave

    @property
    def campo(self) -> str:
        return campo(self.posicion)

    @property
    def nombre(self) -> str:
        return self.posicion.nombre

    @property
    def agrupador(self) -> str:
        return self.posicion.partes_del_nombre[0]

    @property
    def propio(self) -> str:
        return self.posicion.partes_del_nombre[1]

    @property
    def lotes(self) -> int:
        """En cuántos lotes está: dos partidas de la posición en el mismo lote cuentan uno."""
        return len({p.lote_id for p in self.posicion.en_sus_lotes})

    @property
    def fuera(self) -> list[str]:
        """Por qué no se programa cada una de la posición que una versión dejó fuera de los
        lotes."""
        return [reglas.porque_fuera_de_los_lotes(p) for p in self.posicion.fuera_de_los_lotes]


@dataclass
class Bloque:
    """Las seguidas que comparten agrupador de la partida; con `agrupador` vacío, una sola."""

    agrupador: str
    filas: list[Renglon]


@dataclass
class GrupoDePartidas:
    etiqueta: str
    cuenta: int
    bloques: list[Bloque]
    abierto: bool


def grupos(
    presupuesto: Presupuesto, posiciones: list[Posicion], pasos: dict[int, str]
) -> list[GrupoDePartidas]:
    """La lista de las posiciones del presupuesto por etiqueta de ubicación y, dentro, por
    agrupador. `pasos`: {clave: paso} de lo mandado, para volver con un error. Llega abierto el
    primer grupo y los que traen algún paso."""
    resultado = []
    for i, grupo in enumerate(por_etiqueta(posiciones, presupuesto)):
        bloques: list[Bloque] = []
        for posicion in grupo.filas:
            renglon = Renglon(posicion, pasos.get(posicion.clave, ""))
            if renglon.agrupador and bloques and bloques[-1].agrupador == renglon.agrupador:
                bloques[-1].filas.append(renglon)
            else:
                bloques.append(Bloque(renglon.agrupador, [renglon]))
        con_paso = any(r.paso for b in bloques for r in b.filas)
        resultado.append(GrupoDePartidas(grupo.etiqueta, grupo.cuenta, bloques, i == 0 or con_paso))
    return resultado


@dataclass
class Pedido:
    """Lo mandado: la semana (`semana` tal cual llegó; `inicio`, la fecha si se acepta), el paso
    de cada posición que trae uno ({clave: paso} como llegó) y los lotes marcados de este
    presupuesto. `error`: por qué no se guarda nada; vacío si se guarda."""

    semana: str = ""
    pasos: dict[int, str] = field(default_factory=dict)
    lotes: list[Lote] = field(default_factory=list)
    error: str = ""
    inicio: datetime.date | None = None

    @property
    def marcados(self) -> set[int]:
        return {lote.pk for lote in self.lotes}


def leer(obra, posiciones: list[Posicion], lotes: list[Lote], datos) -> Pedido:
    """El envío, revisado una vez antes de las reglas: al menos un lote, una semana y una partida
    con paso; la semana, una de las editables; cada paso, uno de `reglas.PASOS`."""
    marcados = set(datos.getlist("lote"))
    pedido = Pedido(
        semana=datos.get("semana", ""),
        pasos={p.clave: paso for p in posiciones if (paso := datos.get(campo(p), ""))},
        lotes=[lote for lote in lotes if str(lote.pk) in marcados],
    )
    editables = {s.inicio.isoformat(): s.inicio for s in semanas.editables(obra)}
    if not (pedido.lotes and pedido.semana and pedido.pasos):
        pedido.error = FALTA
    elif pedido.semana not in editables:
        pedido.error = SEMANA_NO_EDITABLE
    elif any(paso not in {str(p) for p in reglas.PASOS} for paso in pedido.pasos.values()):
        pedido.error = POR_PASOS
    else:
        pedido.inicio = editables[pedido.semana]
    return pedido


def al_volver(lotes: list[Lote], datos) -> Pedido:
    """Los lotes y la semana que trae la dirección al volver de guardar (`vuelta`): la pantalla
    llega con ellos marcados. Sin ellos, como al entrar desde la lista de lotes: nada marcado."""
    marcados = set(datos.getlist("lote"))
    return Pedido(
        semana=datos.get("semana", ""), lotes=[lote for lote in lotes if str(lote.pk) in marcados]
    )


def vuelta(pedido: Pedido) -> list[tuple[str, str]]:
    """Lo que viaja en la dirección al volver de guardar: un parámetro por lote marcado y la
    semana. Es también lo que conserva el «Agrupar por»."""
    pares = [("lote", str(lote.pk)) for lote in pedido.lotes]
    return pares + ([("semana", pedido.semana)] if pedido.semana else [])


@dataclass
class Resumen:
    """Lo que la pantalla dice al guardar: `guardado`, el único mensaje de lo guardado (vacío si
    no se guardó nada) y `avisos`, uno por partida con algo que no se pudo, en el orden de la
    lista."""

    guardado: str
    avisos: list[str]


NO_ESTA = None  # la clave de «No está en ese lote», que no es un porqué de las reglas

# Cómo se dice cada porqué en el aviso de su partida, en el orden en que se nombran. Los que van
# después del «no baja» no llegan aquí: la semana y el paso se revisan antes (`leer`), la que
# quedó fuera de los lotes no se ofrece y las partidas y los lotes son los vigentes.
_DICE = {
    NO_ESTA: "No está en ese lote",
    reglas.Porque.PENDIENTE: "Pendiente para control de obra",
    reglas.Porque.AL_100: "Ya está al 100 %",
    reglas.Porque.NO_SUPERA_SU_AVANCE: "El paso no supera su avance",
    reglas.Porque.NO_BAJA: "El programa no baja de una semana a otra",
    reglas.Porque.RETIRADA: "Ya no se programa ahí",
    reglas.Porque.FUERA_DE_LOS_LOTES: "Está fuera de los lotes",
    reglas.Porque.SEMANA: "La semana no se programa",
    reglas.Porque.PASO: "El programa va por pasos",
}
_HASTA = 5  # los lotes que se nombran de cada porqué; los demás se cuentan


def resumen(posiciones: list[Posicion], pedido: Pedido, guardado) -> Resumen:
    """El mensaje de lo guardado (`actividades.Guardado`): cuántas actividades se crearon o
    cambiaron y de cuántas partidas (posiciones). Y por cada posición con paso, si en algún lote
    marcado no se programó: en cuántos, de los marcados, y cada porqué con sus lotes en el orden
    del árbol. Resume con la clase de cada rechazo, no con su frase. El lote donde ya estaba a
    ese paso no sale; el de dos partidas de la posición, si una se rechaza, sí."""
    de_cual = {p.pk: posicion.clave for posicion in posiciones for p in posicion.partidas}
    actividades = _contar(len(guardado.guardadas), "actividad", "actividades")
    partidas = _contar(
        len({de_cual.get(a.partida_id) for a in guardado.guardadas}), "partida", "partidas"
    )
    dicho = ""
    if guardado.guardadas:
        dicho = (
            f"Programa guardado para la semana del {fecha(pedido.inicio)}: {actividades} de "
            f"{partidas}."
        )
    rechazos = {(r.partida.pk, r.lote.pk if r.lote else None): r for r in guardado.rechazos}
    avisos = [
        aviso
        for posicion in posiciones
        if pedido.pasos.get(posicion.clave) and (aviso := _aviso(posicion, pedido.lotes, rechazos))
    ]
    return Resumen(dicho, avisos)


def _aviso(posicion: Posicion, lotes: list[Lote], rechazos: dict) -> str:
    """En cuántos de los `lotes` marcados no se programó la posición y por qué; vacío si se
    programó en todos (o ya estaba así). `rechazos`: {(pk de la partida, pk del lote): Rechazo}."""
    por_porque: dict = defaultdict(list)  # {clase: [cómo se nombra cada lote]}
    no_se_programo = 0
    for lote in lotes:
        suyas = [p for p in posicion.en_sus_lotes if p.lote_id == lote.pk]
        nombrados: dict = {} if suyas else {NO_ESTA: lote.nombre}
        for p in suyas:
            if (r := rechazos.get((p.pk, lote.pk))) and r.clase not in nombrados:
                con_avance = r.clase is reglas.Porque.NO_SUPERA_SU_AVANCE
                nombrados[r.clase] = f"{lote.nombre} ({r.avance} %)" if con_avance else lote.nombre
        no_se_programo += bool(nombrados)
        for clase, nombre in nombrados.items():
            por_porque[clase].append(nombre)
    if not no_se_programo:
        return ""
    porques = " ".join(
        f"{dice}: {_nombrar(por_porque[clase])}."
        for clase, dice in _DICE.items()
        if clase in por_porque
    )
    return (
        f"«{posicion.nombre}»: no se programó en {no_se_programo} de "
        f"{_contar(len(lotes), 'lote', 'lotes')}. {porques}"
    )


def _contar(n: int, uno: str, varios: str) -> str:
    return f"{n} {uno if n == 1 else varios}"


def _nombrar(nombres: list[str]) -> str:
    """«A», «A y B», «A, B y C»; con más de cinco, los cinco primeros y «y N más»."""
    if len(nombres) > _HASTA:
        return f"{', '.join(nombres[:_HASTA])} y {len(nombres) - _HASTA} más"
    if len(nombres) == 1:
        return nombres[0]
    return f"{', '.join(nombres[:-1])} y {nombres[-1]}"


def cambios(posiciones: list[Posicion], pedido: Pedido) -> list[Cambio]:
    """Por cada posición con paso y cada lote marcado, un cambio por cada partida de la posición
    en ese lote: las dos, si una versión dejó dos (las reglas deciden). En el lote donde la
    posición no tiene partida, ninguno."""
    resultado = []
    for posicion in posiciones:
        paso = pedido.pasos.get(posicion.clave)
        if not paso:
            continue
        for lote in pedido.lotes:
            resultado += [
                Cambio(p, p.lote, pedido.inicio, int(paso))
                for p in posicion.en_sus_lotes
                if p.lote_id == lote.pk
            ]
    return resultado
