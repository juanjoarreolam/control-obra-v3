"""Valor ganado de mano de obra (ADR 0015 y su enmienda del 12 nov): lo que valía, en mano de
obra de Opus a salario base, lo que avanzó cada maistro mayor en una semana de la obra; al lado,
lo mismo a salario real. Solo lo lee `nomina.comparacion`.

    de_la_obra(obra) -> ValorGanado                  # todas sus semanas, en una sola pasada
    de_la_semana(obra, semana) -> {Maistro | None: Ganado}

    ganado.de(semana) -> {Maistro | None: Ganado}    # None: «sin maistro»; vacío sin avance
    ganado.semanas -> [Semana]                       # las que tienen avance, en orden
    ganado.con_maistro -> [Semana]                   # de ellas, las que tienen avance con maistro
    ganado.del_saldo_inicial -> Ganado
    ganado.sin_salario_base -> {Presupuesto: SinSalarioBase}  # los vigentes a los que les falta,
                                                     # con qué categorías y por qué

    Ganado(a_salario_base, a_salario_real)           # en centavos; se suman con `+`

La historia sale de `avance.capturas.cambios_de_paso` sobre las partidas vigentes de la obra: un
cambio por captura, con su fecha, su incremento contra el cambio
anterior de la partida × lote (bajar el paso resta), quién lo hizo y su origen. Lo capturado en un
lote que ya no es el de la partida no aparece (como en `avance.porcentajes`). Cada cambio gana
importe × incremento / 100, y el importe es el de mano de obra de la partida en su lote:
Σ `importe_a_salario_base` (y, al lado, Σ `importe`, a salario real) de los insumos de tipo 2 de
Opus de su explosión, sin los que van en `(%)mo` (`presupuesto.vigente.mano_de_obra`, la misma
regla con que se lee el importe de Opus del alcance de un destajo); la urbanización entra sin
lote. Una partida que ya no está en la versión vigente no gana nada.

Si a alguna mano de obra de la versión vigente de algún presupuesto de la obra le falta el
salario base (se publicó antes de que el importador lo leyera, o a la categoría le falta en
Opus), ese presupuesto va en `sin_salario_base`, con lo que le falta (`SinSalarioBase`: las
categorías y la causa, que el aviso de la comparación escribe), y ninguna cifra de la obra lleva
salario base, aunque sus partidas no tengan avance: la obra entera se compara a salario real y
nunca se mezclan las dos bases. Un presupuesto sin mano de obra no lo necesita. Lo pregunta a
`presupuesto.vigente.sin_salario_base`, que no explota los presupuestos: las mismas consultas con
uno que con varios; cuáles mandan la obra a salario real lo dice
`presupuesto.vigente.les_falta_el_salario_base`, la regla que también lee el importe de Opus del
alcance de un destajo.

Las reglas del ADR 0015 que se quedan en nómina, junto con `avance.alcance`:

- Cuentan las capturas (`Origen.CAPTURA`), en la semana de la obra de su fecha.
- Quién hizo cada una lo dice la captura, como quedó al capturar; no se vuelve a preguntar a la
  fuente de alcance. Lo de un maistro es suyo, aunque después la partida × lote pase a un
  contratista: su cuadrilla hizo ese trabajo y se le pagó (decisión deliberada). Lo marcado
  como de un contratista no cuenta en ningún lado, aunque un cambio al contrato le quite la
  partida × lote después. Lo que no tiene ni maistro ni marca (antes del corte 7) cuenta «sin
  maistro».
- El saldo inicial (`Origen.SALDO_INICIAL`, sin maistro ni marca) no va a ninguna semana: se
  suma en `del_saldo_inicial`, Σ importe × incremento / 100, sin lo que hoy es de un contratista
  (la fuente de alcance de `avance.alcance`).
- El memo de mano de obra ganada del reporte por partida (`reportes.costo`) cuenta, con su
  «Acumulado al» de hoy y sin filtros, los mismos cambios de paso; difiere en centavos porque
  aquí se redondea por semana y maistro. A una fecha pasada, el memo pregunta el alcance de ese
  día: el saldo inicial de lo que después tomó un contratista cuenta allá y no aquí, por
  decisión (#792): cada pantalla con su fecha.
- El ganado se redondea a centavos, la mitad hacia arriba (`cobro.contratos.centavos`, el
  redondeo de la app), una sola vez: el de cada semana y maistro (y lo «sin maistro») y el del
  saldo inicial; no por captura. Cada cifra, la de salario base y la de salario real, por su
  lado. Quien suma o resta (`nomina.comparacion`) lo hace sobre esas cifras, las que se ven.

Todo se calcula al consultar, con la versión vigente de hoy: una versión nueva con otro importe
cambia el ganado de semanas pasadas. Nada se guarda. Quién ve el valor ganado lo decide la vista
(`costos.ver`).
"""

from collections import defaultdict
from dataclasses import dataclass, field
from decimal import Decimal

from avance import alcance, capturas
from cobro.contratos import centavos
from obras.models import Maistro, Obra
from presupuesto import vigente
from presupuesto.models import Presupuesto
from programa import semanas
from programa.semanas import Semana

_CERO = Decimal(0)


@dataclass(frozen=True)
class Ganado:
    """Un valor ganado de mano de obra, en centavos: a salario base (None si la obra no lo trae)
    y a salario real."""

    a_salario_base: Decimal | None
    a_salario_real: Decimal

    def __add__(self, otro: "Ganado") -> "Ganado":
        """La suma de cada cifra; sin salario base si a alguno le falta."""
        sin_base = self.a_salario_base is None or otro.a_salario_base is None
        return Ganado(
            None if sin_base else self.a_salario_base + otro.a_salario_base,
            self.a_salario_real + otro.a_salario_real,
        )


_NADA = Ganado(_CERO, _CERO)
_SIN_MANO_DE_OBRA = vigente.ManoDeObra(_CERO, _CERO)


@dataclass
class ValorGanado:
    """El valor ganado de mano de obra de una obra: por semana y maistro, y el del saldo
    inicial."""

    _por_semana: dict[Semana, dict[Maistro | None, Ganado]] = field(default_factory=dict)
    con_maistro: list[Semana] = field(default_factory=list)
    del_saldo_inicial: Ganado = _NADA
    sin_salario_base: dict[Presupuesto, vigente.SinSalarioBase] = field(default_factory=dict)

    @property
    def semanas(self) -> list[Semana]:
        return sorted(self._por_semana)

    def de(self, semana: Semana) -> dict[Maistro | None, Ganado]:
        return dict(self._por_semana.get(semana, {}))


def de_la_semana(obra: Obra, semana: Semana) -> dict[Maistro | None, Ganado]:
    return de_la_obra(obra).de(semana)


def de_la_obra(obra: Obra) -> ValorGanado:
    # Los presupuestos vigentes de la obra, cada uno con lo que le falta: una sola lectura.
    faltan = vigente.sin_salario_base(obra)
    vigentes = [p for presupuesto in faltan for p in vigente.partidas(presupuesto)]
    cuentan = []  # (partida, CambioDePaso)
    del_saldo = []  # (partida, lote, incremento)
    for (partida, lote), cambios in capturas.cambios_de_paso(vigentes).items():
        for cambio in cambios:
            if cambio.origen is capturas.Origen.SALDO_INICIAL:
                del_saldo.append((partida, lote, cambio.incremento))
            elif cambio.origen is capturas.Origen.CAPTURA and not cambio.de_contratista:
                cuentan.append((partida, cambio))
    de_contratista = set(alcance.contratistas({(p, lt) for p, lt, _ in del_saldo}))
    importes = vigente.mano_de_obra({p for p, _ in cuentan} | {p for p, *_ in del_saldo})

    ganado = ValorGanado(sin_salario_base=vigente.les_falta_el_salario_base(faltan))
    con_base = not ganado.sin_salario_base  # sin él, toda la obra a salario real: no se mezclan
    por_semana: dict[Semana, dict] = defaultdict(lambda: defaultdict(list))
    con_maistro = set()
    for partida, cambio in cuentan:
        semana = semanas.de(obra, cambio.fecha)
        por_semana[semana][cambio.maistro].append((partida, cambio.incremento))
        if cambio.maistro is not None:
            con_maistro.add(semana)
    ganado._por_semana = {
        s: {m: _ganado(importes, avances, con_base) for m, avances in de.items()}
        for s, de in por_semana.items()
    }
    ganado.con_maistro = sorted(con_maistro)
    ganado.del_saldo_inicial = _ganado(
        importes,
        [
            (partida, incremento)
            for partida, lote, incremento in del_saldo
            if (partida, lote) not in de_contratista
        ],
        con_base,
    )
    return ganado


def _ganado(importes: dict[int, vigente.ManoDeObra], avances, con_base: bool) -> Ganado:
    """Σ importe × incremento / 100 de los `avances` (pk de la partida, incremento), con el
    importe de mano de obra de cada partida (`vigente.mano_de_obra`; la que no está en su
    versión vigente no gana nada), cada cifra redondeada a centavos una sola vez; sin `con_base`,
    solo a salario real."""
    de_cada = [
        (importes.get(partida, _SIN_MANO_DE_OBRA), incremento) for partida, incremento in avances
    ]
    real = centavos(sum((i.a_salario_real * paso / 100 for i, paso in de_cada), _CERO))
    if not con_base:
        return Ganado(None, real)
    base = sum((i.a_salario_base * paso / 100 for i, paso in de_cada), _CERO)
    return Ganado(centavos(base), real)
