"""La explosión de insumos con opciones (spec #515): el único lugar que filtra, divide y suma la
explosión de un alcance. La pantalla, el Excel y la impresión leen de aquí y no vuelven a
calcular nada.

- `Opciones.de_la_consulta(request.GET)`: los tipos de recurso que se leen (`?tipos=1&tipos=2`),
  la mano de obra a salario base, real o ambos (`?salario=base|real|ambos`) y la división
  (`?division=partida-de-opus|concepto|partida-de-control`). Se validan aquí: una opción
  desconocida vale lo que vale al entrar (todos los tipos, ambos salarios, sin dividir).
- `explotar(alcance, opciones, quien) -> Explosion`: el alcance es `DeUnRenglon` (un concepto,
  un agrupador, un lote o la raíz, en una versión) o `DeLaObra` (las versiones vigentes de los
  presupuestos marcados, `?presupuestos=`). `quien` es lo que ve quien consulta
  (`QuienConsulta.en(usuario, obra)`, el único lugar donde se pregunta): sin costos no sale ningún
  importe ni salario; sin la bolsa, lo que va en porcentaje (`(%)mo`) sale sin importe y fuera de
  los totales (restándolo se sabría).

El orden de las reglas: ocultar el importe de lo que va en porcentaje a quien no ve la bolsa,
filtrar por tipo de recurso y luego sumar; en cada sección de una división, igual.

La división (`Division`):

- Por partida de Opus: el agrupador que cuelga del lote. Sin lotes, el que cuelga del catálogo
  (la regla de `Arbol.ruta_en_el_lote` sin lote): el hijo de la raíz es el catálogo, que daría una
  sola sección. Los conceptos que cuelgan directo del lote (o del catálogo) van juntos en
  `SIN_PARTIDA_DE_OPUS` y lo de fuera de los lotes en `partidas.FUERA_DE_LOS_LOTES`, al final.
- Por concepto: una sección por concepto, con su cantidad y su unidad; con solo mano de obra,
  también su precio de mano de obra por unidad: la mano de obra con jornales
  (`InsumoExplotado.es_mano_de_obra`, la que cuenta el valor ganado de mano de obra) entre la
  cantidad. Lo que va en porcentaje queda fuera del precio aunque Opus lo traiga de tipo 2 y vea
  quien vea la bolsa; sigue en el subtotal de quien la ve, así que precio y subtotal ya no son la
  misma cuenta. Lo de fuera de los lotes, al final.
- Entre lotes, una partida o un concepto es el mismo si tiene la misma posición dentro de su
  lote (`Arbol.posicion_en_el_lote`, la regla con que se replica la rama modelo): va en una sola
  sección con la suma. Lo que no está en todos los lotes queda en la suya. Un concepto en la
  misma posición con otra unidad es otra sección: no se suman cantidades de unidades distintas, y
  las dos llevan la unidad en la etiqueta para no confundirse.
- Por partida de control: la de #335, por lote y solo en la versión vigente; en otra versión no
  se ofrece y, si llega en la consulta, vale sin dividir.

Las secciones de una división solo salen de `explotar`: la pantalla, el Excel y la impresión
leen las mismas.

La explosión de la obra (`DeLaObra`), solo de versiones vigentes y sin regla propia de vivienda
contra urbanización (se desmarca la que no se quiere):

- Sin dividir, suma por insumo, que ya es de la obra (`versiones.sumar_explosiones`). Las casillas
  de tipo son las de lo que traen los presupuestos marcados. Si dos traen una categoría con otro
  salario base u otro FSR, la fila sale sin salario ni FSR (`Fila.salario_distinto`) y con sus
  importes sumados. Si a alguno le falta el salario de su mano de obra, el total a salario base
  no está disponible y `sin_salarios_en` nombra a ese presupuesto, con lo que le falta.
- Dividida (con cualquier división), `por_presupuesto`: una `DelPresupuesto` por presupuesto
  marcado, con su explosión (la de su raíz, con los tipos de la obra y sus propios salarios) y
  sus divisiones dentro. No se casa ni se suma entre presupuestos: la suma de sus secciones da
  el total sin dividir. Un presupuesto que el filtro deja vacío no sale."""

from collections import Counter
from dataclasses import astuple, dataclass, field, replace
from decimal import Decimal

from django.db import models
from django.http import QueryDict

from cuentas.acciones import Accion
from cuentas.permisos import puede
from obras.models import Obra
from presupuesto import partidas, versiones, vigente
from presupuesto.agrupar import Grupo, agrupar
from presupuesto.models import Presupuesto, Renglon, SalarioDeVersion, TipoRecurso, Version
from presupuesto.versiones import InsumoExplotado, SinSalarioBase

SIN_PARTIDA_DE_OPUS = "Sin partida de Opus"


class Division(models.TextChoices):
    """Cómo se divide la explosión debajo del total."""

    SIN = "sin", "Sin dividir"
    PARTIDA_DE_OPUS = "partida-de-opus", "Por partida de Opus"
    CONCEPTO = "concepto", "Por concepto"
    PARTIDA_DE_CONTROL = "partida-de-control", "Por partida de control"


class Salario(models.TextChoices):
    """A qué salario se lee la mano de obra: el total usa ese importe (con ambos, los dos)."""

    BASE = "base", "Salario base"
    REAL = "real", "Salario real"
    AMBOS = "ambos", "Ambos"


@dataclass(frozen=True)
class Opciones:
    """Lo que se elige al leer la explosión. `tipos` vacío: todos los que trae el alcance."""

    tipos: frozenset[int] = frozenset()
    salario: Salario = Salario.AMBOS
    division: Division = Division.SIN

    @classmethod
    def de_la_consulta(cls, consulta: QueryDict) -> "Opciones":
        """Las opciones de la cadena de consulta. Lo que no es un número de tipo se ignora; un
        salario desconocido es ambos y una división desconocida, sin dividir."""
        tipos = frozenset(int(t) for t in consulta.getlist("tipos") if t.isdecimal())
        salario = consulta.get("salario")
        division = consulta.get("division")
        return cls(
            tipos,
            Salario(salario) if salario in Salario.values else Salario.AMBOS,
            Division(division) if division in Division.values else Division.SIN,
        )

    @property
    def solo_mano_de_obra(self) -> bool:
        return self.tipos == {TipoRecurso.MANO_DE_OBRA}

    @property
    def a_salario_base(self) -> bool:
        return self.salario != Salario.REAL

    @property
    def a_salario_real(self) -> bool:
        return self.salario != Salario.BASE


@dataclass(frozen=True)
class QuienConsulta:
    """Lo que ve quien consulta la explosión en la obra: los costos (`Accion.VER_COSTOS`) y los
    montos de la bolsa (`Accion.VER_BOLSA`)."""

    costos: bool
    bolsa: bool

    @classmethod
    def en(cls, usuario, obra: Obra) -> "QuienConsulta":
        return cls(
            costos=puede(usuario, Accion.VER_COSTOS, obra),
            bolsa=puede(usuario, Accion.VER_BOLSA, obra),
        )


@dataclass(frozen=True)
class DeUnRenglon:
    """El alcance de un renglón (concepto, agrupador, lote o la raíz; el `Renglon` o su id) en
    una versión."""

    presupuesto: Presupuesto
    version: Version
    renglon: Renglon | int


@dataclass(frozen=True)
class DeLaObra:
    """El alcance de la obra: la versión vigente de cada presupuesto marcado, de su raíz.
    `presupuestos` son los pk marcados (`?presupuestos=`); los que no son de la obra o no tienen
    vigente se ignoran y, si no queda ninguno, valen todos, como al entrar."""

    obra: Obra
    presupuestos: frozenset[int] = frozenset()

    @classmethod
    def de_la_consulta(cls, obra: Obra, consulta: QueryDict) -> "DeLaObra":
        marcados = frozenset(int(p) for p in consulta.getlist("presupuestos") if p.isdecimal())
        return cls(obra, marcados)


@dataclass(frozen=True)
class Casilla:
    """Una opción de la pantalla: su valor en la cadena de consulta, su texto y si va marcada."""

    valor: str
    texto: str
    marcada: bool


@dataclass(frozen=True)
class Fila:
    """Un insumo de la explosión como se pinta; `cantidad` es None si va en porcentaje.

    Sin costos, sin importes ni salarios. Con costos:
    - `importe_a_salario_real`: el de Opus. `importe_a_salario_base`: el de la mano de obra a
      salario base y, en lo demás, el mismo importe (así entra al total a salario base).
    - `salario_base` y `fsr`: los de la categoría en la versión; vacíos en lo que no es mano de
      obra.
    - `sin_salario`: es mano de obra y la versión no trae su salario: su salario y su importe a
      salario base no están disponibles.
    - `en_la_bolsa`: va en porcentaje y quien consulta no ve la bolsa: sin importes.
    - `salario_distinto`: en la obra sin dividir, dos presupuestos traen la categoría con otro
      salario base u otro FSR: sin salario ni FSR (ninguno es el de la obra), con sus importes."""

    clave: str
    descripcion: str
    unidad: str
    naturaleza: str
    tipo: int
    cantidad: Decimal | None
    salario_base: Decimal | None = None
    fsr: Decimal | None = None
    importe_a_salario_base: Decimal | None = None
    importe_a_salario_real: Decimal | None = None
    sin_salario: bool = False
    en_la_bolsa: bool = False
    salario_distinto: bool = False


@dataclass(frozen=True)
class Importes:
    """Un total o un subtotal. Cada cifra es None si no se eligió ese salario (`Opciones`) o, la
    de salario base, si a alguna mano de obra le falta su salario (no es un parcial)."""

    a_salario_base: Decimal | None
    a_salario_real: Decimal | None


@dataclass(frozen=True)
class Seccion:
    """Una sección de la explosión dividida por partida de Opus o por concepto, ya filtrada y
    sumada: sus `filas` y su `subtotal` (None sin costos).

    - Por concepto: `cantidad` y `unidad` del concepto (la suma de sus lotes) y, con solo mano de
      obra marcada y costos, `precio_por_unidad`: la mano de obra con jornales de la sección
      (`InsumoExplotado.es_mano_de_obra`) entre la cantidad, a cada salario elegido (sin precio
      con cantidad cero; «no disponible» a salario base si a una categoría le falta su salario).
      No es el subtotal entre la cantidad: lo que va en porcentaje entra al subtotal de quien ve
      la bolsa y nunca al precio.
    - `en_lotes`: de cuántos lotes del alcance viene; None fuera de los lotes o sin lotes.
      `de_los_lotes`: de cuántos viene el alcance (0 sin lotes)."""

    etiqueta: str
    filas: list[Fila]
    subtotal: Importes | None
    cantidad: Decimal | None = None
    unidad: str = ""
    precio_por_unidad: Importes | None = None
    en_lotes: int | None = None
    de_los_lotes: int = 0

    @property
    def cuenta(self) -> int:
        return len(self.filas)

    @property
    def solo_en_algunos_lotes(self) -> bool:
        """Viene de algunos de los lotes del alcance, no de todos: la pantalla, la hoja y el
        Excel dicen «en N de M lotes»."""
        return bool(self.en_lotes) and self.en_lotes < self.de_los_lotes


@dataclass(frozen=True)
class Explosion:
    """Lo que pinta la explosión de un alcance, ya filtrado y sumado.

    - `en_la_version`: el renglón está en la versión (si no, no hay explosión).
    - `sin_insumos`: el alcance no trae insumos (un concepto cuyo recurso de Opus no trae
      análisis, o un agrupador que solo tiene conceptos así): su explosión está vacía, sin
      opciones, totales, división ni archivo. `con_insumos` dice que hay qué explotar.
    - `opciones`: las que valen (lo desconocido ya con lo de entrar); `tipos`, una casilla por
      tipo de recurso que trae el alcance (antes de filtrar); `salarios`, una por `Salario`, y
      `divisiones`, una por `Division` que vale en la versión.
    - `filas` y `total`: lo de los tipos marcados; `total` es None sin costos.
    - `sin_bolsa`: el total deja fuera lo que va en porcentaje.
    - `sin_salarios`: se pidió el salario base y alguna mano de obra de las filas no lo trae en
      la versión: un `SinSalarioBase` con esas categorías (las del alcance, no todas las de la
      versión) y la causa (`anterior_al_importador`). Sin `categorias` sin costos, con «salario
      real» o si no falta ninguno; también en la de la obra, que no tiene una versión: ahí lo
      dice `sin_salarios_en`, y dividida, el `sin_salarios` de cada `por_presupuesto`.
    - Por partida de Opus o por concepto: `secciones` (`Seccion`, en el orden del árbol y lo
      de fuera de los lotes al final).
    - `duena`: en la versión vigente, la partida de control que es el renglón o de la que es,
      con cualquier división.
    - La división por partida de control (solo en la versión vigente): si hay `duena`, nada más;
      si no, `partidas` (un `Grupo` por partida, con sus filas y sus `Importes` de subtotal),
      `lotes` (las mismas, agrupadas por lote si son de más de uno; entonces `partidas` va
      vacía), `sin_partida` (el `Grupo` de lo que ninguna cubre) y `todo_sin_partida`. Una
      sección que el filtro deja vacía no sale.
    - De la obra: `de_la_obra` (el alcance es la obra, tenga o no presupuestos), `presupuestos`,
      una casilla por presupuesto con vigente (vacía si no hay ninguno); `marcados`, los
      presupuestos que suma (con su vigente); `sin_salarios_en`, con el salario base pedido, los
      marcados a los que les falta el de su mano de obra, cada uno con su `SinSalarioBase` (en el
      orden de los marcados), y, dividida, `por_presupuesto` (`DelPresupuesto`)."""

    en_la_version: bool
    opciones: Opciones
    tipos: list[Casilla]
    salarios: list[Casilla]
    divisiones: list[Casilla]
    filas: list[Fila]
    total: Importes | None
    sin_bolsa: bool
    sin_salarios: SinSalarioBase
    duena: partidas.Marca | None = None
    partidas: list[Grupo] = field(default_factory=list)
    lotes: list[Grupo] = field(default_factory=list)
    sin_partida: Grupo | None = None
    todo_sin_partida: bool = False
    secciones: list[Seccion] = field(default_factory=list)
    de_la_obra: bool = False
    presupuestos: list[Casilla] = field(default_factory=list)
    marcados: list[Presupuesto] = field(default_factory=list)
    sin_salarios_en: dict[Presupuesto, SinSalarioBase] = field(default_factory=dict)
    por_presupuesto: list["DelPresupuesto"] = field(default_factory=list)
    sin_insumos: bool = False

    @property
    def con_insumos(self) -> bool:
        return self.en_la_version and not self.sin_insumos


@dataclass(frozen=True)
class DelPresupuesto:
    """Un presupuesto marcado en la explosión de la obra dividida: su `explosion` (la de la raíz de
    su versión vigente, con las opciones de la obra), con sus filas, su `total` y su división."""

    presupuesto: Presupuesto
    explosion: Explosion


def explotar(
    alcance: DeUnRenglon | DeLaObra, opciones: Opciones, quien: QuienConsulta
) -> Explosion:
    if isinstance(alcance, DeLaObra):
        return _de_la_obra(alcance, opciones, quien)
    insumos = versiones.explosion_en(alcance.version, alcance.renglon)
    presentes = _presentes(insumos)
    es_vigente = alcance.version.pk == alcance.presupuesto.vigente_id
    divisiones = [d for d in Division if es_vigente or d != Division.PARTIDA_DE_CONTROL]
    opciones = _las_que_valen(opciones, presentes, divisiones)
    leer = _Lectura(opciones, quien, versiones.salarios_en(alcance.version))
    explosion = _sin_dividir(insumos, presentes, divisiones, leer)
    if not insumos and not versiones.esta_en(alcance.version, alcance.renglon):
        explosion = replace(explosion, en_la_version=False)
    return _dividida(explosion, alcance, leer, con_la_marca=True)


def _presentes(insumos: list[InsumoExplotado]) -> list[int]:
    return sorted({i.insumo.tipo for i in insumos})


def _las_que_valen(opciones: Opciones, presentes: list[int], divisiones: list[Division]):
    """Las opciones con lo desconocido como al entrar: sin tipos del alcance marcados, todos; una
    división que no vale, sin dividir."""
    return replace(
        opciones,
        tipos=frozenset(opciones.tipos & set(presentes) or presentes),
        division=opciones.division if opciones.division in divisiones else Division.SIN,
    )


def _sin_dividir(
    insumos: list[InsumoExplotado], presentes: list[int], divisiones: list[Division], leer
) -> Explosion:
    opciones = leer.opciones
    elegidos = leer.elegidos(insumos)
    filas = leer.filas(elegidos)
    return Explosion(
        en_la_version=True,
        sin_insumos=not insumos,
        opciones=opciones,
        tipos=[Casilla(str(t), _etiqueta(t), t in opciones.tipos) for t in presentes],
        salarios=[Casilla(s.value, s.label, s == opciones.salario) for s in Salario],
        divisiones=[Casilla(d.value, d.label, d == opciones.division) for d in divisiones],
        filas=filas,
        total=leer.importes(elegidos),
        sin_bolsa=leer.quien.costos
        and not leer.quien.bolsa
        and any(i.insumo.es_porcentaje for i in elegidos),
        sin_salarios=leer.sin_salario_base(elegidos),
    )


def _dividida(
    explosion: Explosion, alcance: DeUnRenglon, leer: "_Lectura", *, con_la_marca: bool = False
) -> Explosion:
    """La explosión con la división que piden las opciones (si el renglón trae insumos) y,
    con `con_la_marca`, en la vigente, la partida de control del renglón (`duena`) con cualquier
    división: leerla no calcula la división por partida."""
    division = leer.opciones.division
    marca = con_la_marca and alcance.version.pk == alcance.presupuesto.vigente_id
    if not explosion.con_insumos or (division == Division.SIN and not marca):
        return explosion
    arbol = versiones.arbol_de(alcance.version)
    if alcance.renglon not in arbol:
        return explosion
    if division == Division.PARTIDA_DE_CONTROL:
        # De qué partida viene cada insumo: un hecho de la vigente, como la marca del renglón.
        return _por_partida(explosion, alcance, arbol, leer)
    if marca:
        explosion = replace(explosion, duena=_duena(alcance, arbol))
    if division == Division.SIN:
        return explosion
    return replace(explosion, secciones=_secciones(alcance, arbol, leer))


def _de_la_obra(alcance: DeLaObra, opciones: Opciones, quien: QuienConsulta) -> Explosion:
    """La explosión de la obra (la regla, en el docstring del módulo). Las consultas crecen con
    los presupuestos marcados, no con sus lotes ni con sus partidas. Los presupuestos salen en el
    orden de `vigente.lista_de_presupuestos`, y con ellos las casillas, los marcados y las
    secciones por presupuesto."""
    todos = vigente.lista_de_presupuestos(alcance.obra).en_orden
    marcados = [p for p in todos if p.pk in alcance.presupuestos] or todos
    raices = versiones.raices(p.vigente for p in marcados)
    de_cada = [
        _DeUnPresupuesto(
            DeUnRenglon(p, p.vigente, raices[p.vigente_id]),
            versiones.explosion_en(p.vigente, raices[p.vigente_id]),
            versiones.salarios_en(p.vigente),
        )
        for p in marcados
    ]
    insumos = versiones.sumar_explosiones(suyo.insumos for suyo in de_cada)
    presentes = _presentes(insumos)
    divisiones = list(Division)
    opciones = _las_que_valen(opciones, presentes, divisiones)
    leer = _Lectura(opciones, quien, *_salarios_de_la_obra(de_cada))
    # La lectura de cada presupuesto, con los salarios de su versión y no los juntos de la obra:
    # con ella se dice qué le falta a cada uno y se pinta su parte de la obra dividida.
    suyas = [replace(leer, salarios=suyo.salarios, distintos=frozenset()) for suyo in de_cada]
    faltan = {
        suyo.alcance.presupuesto: suya.sin_salario_base(suya.elegidos(suyo.insumos))
        for suyo, suya in zip(de_cada, suyas, strict=True)
    }
    explosion = replace(
        _sin_dividir(insumos, presentes, divisiones, leer),
        de_la_obra=True,
        presupuestos=[Casilla(str(p.pk), p.nombre, p in marcados) for p in todos],
        marcados=marcados,
        # La obra no tiene una versión ni una causa: lo que falta va por presupuesto.
        sin_salarios=_NO_FALTA,
        sin_salarios_en=vigente.les_falta_el_salario_base(faltan),
    )
    if opciones.division == Division.SIN:
        return explosion
    por_presupuesto = []
    for suyo, suya in zip(de_cada, suyas, strict=True):
        dividida = _dividida(
            _sin_dividir(suyo.insumos, presentes, divisiones, suya), suyo.alcance, suya
        )
        if dividida.filas:
            por_presupuesto.append(DelPresupuesto(suyo.alcance.presupuesto, dividida))
    return replace(explosion, por_presupuesto=por_presupuesto)


@dataclass(frozen=True)
class _DeUnPresupuesto:
    """Lo de un presupuesto marcado en la explosión de la obra: el alcance de la raíz de su
    vigente, su explosión y sus salarios (`versiones.salarios_en`)."""

    alcance: DeUnRenglon
    insumos: list[InsumoExplotado]
    salarios: dict[int, SalarioDeVersion]


def _salarios_de_la_obra(
    de_cada: list[_DeUnPresupuesto],
) -> tuple[dict[int, SalarioDeVersion], frozenset[int]]:
    """El salario de cada categoría en los presupuestos marcados que la traen, para la explosión
    sin dividir, y las categorías que dos traen con otro salario base o con otro FSR: ninguno es
    el de la obra, así que quedan sin salario (su importe a salario base sí se suma)."""
    juntos: dict[int, SalarioDeVersion] = {}
    distintos = set()
    for suyo in de_cada:
        for insumo in suyo.insumos:
            salario = suyo.salarios.get(insumo.insumo.pk)
            if salario is None:
                continue
            otro = juntos.setdefault(insumo.insumo.pk, salario)
            if (otro.salario_base, otro.fsr) != (salario.salario_base, salario.fsr):
                distintos.add(insumo.insumo.pk)
    unicos = {pk: salario for pk, salario in juntos.items() if pk not in distintos}
    return unicos, frozenset(distintos)


def _etiqueta(tipo: int) -> str:
    """El texto de un tipo de recurso; uno que Opus traiga y la app no conozca, con su número."""
    try:
        return TipoRecurso(tipo).label
    except ValueError:
        return f"Tipo {tipo} de Opus"


@dataclass(frozen=True)
class _Lectura:
    """Las reglas con que se leen unos insumos explotados: las opciones (con los tipos que
    valen), lo que ve quien consulta y los salarios de la versión (`versiones.salarios_en`). En
    la obra sin dividir, `distintos`: las categorías que los presupuestos traen con salarios
    distintos (`_salarios_de_la_obra`)."""

    opciones: Opciones
    quien: QuienConsulta
    salarios: dict[int, SalarioDeVersion]
    distintos: frozenset[int] = frozenset()

    def elegidos(self, insumos: list[InsumoExplotado]) -> list[InsumoExplotado]:
        return [i for i in insumos if i.insumo.tipo in self.opciones.tipos]

    def _oculto(self, insumo: InsumoExplotado) -> bool:
        return not self.quien.bolsa and insumo.insumo.es_porcentaje

    def filas(self, insumos: list[InsumoExplotado]) -> list[Fila]:
        return [self._fila(i) for i in insumos]

    def _fila(self, i: InsumoExplotado) -> Fila:
        datos = {
            "clave": i.insumo.clave,
            "descripcion": i.insumo.descripcion,
            "unidad": i.insumo.unidad,
            "naturaleza": i.insumo.naturaleza,
            "tipo": i.insumo.tipo,
            "cantidad": i.cantidad,
        }
        if not self.quien.costos:
            return Fila(**datos)
        if self._oculto(i):
            return Fila(**datos, en_la_bolsa=True)
        salario = self.salarios.get(i.insumo.pk) if i.es_mano_de_obra else None
        return Fila(
            **datos,
            salario_base=salario.salario_base if salario else None,
            fsr=salario.fsr.normalize() if salario else None,
            importe_a_salario_base=_a_salario_base(i),
            importe_a_salario_real=i.importe,
            sin_salario=_sin_salario(i),
            salario_distinto=i.insumo.pk in self.distintos,
        )

    def sin_salario_base(self, elegidos: list[InsumoExplotado]) -> SinSalarioBase:
        """Las categorías de mano de obra de lo elegido sin salario base en la versión (las de
        las filas `sin_salario`), y si la versión no guardó ninguno (`self.salarios` son los de
        una versión): la causa la dice `SinSalarioBase`. Sin categorías a quien no ve costos o
        si no se pidió el salario base."""
        if not (self.quien.costos and self.opciones.a_salario_base):
            return _NO_FALTA
        faltan = [i.insumo for i in elegidos if _sin_salario(i)]
        return SinSalarioBase(sorted(faltan, key=lambda i: i.clave), not self.salarios)

    def importes(self, insumos: list[InsumoExplotado]) -> Importes | None:
        """La suma de lo que se ve, al salario elegido; None sin costos."""
        if not self.quien.costos:
            return None
        visibles = [i for i in insumos if not self._oculto(i)]
        a_base = [_a_salario_base(i) for i in visibles]
        con_base = self.opciones.a_salario_base and None not in a_base
        return Importes(
            a_salario_base=sum(a_base, Decimal(0)) if con_base else None,
            a_salario_real=(
                sum((i.importe for i in visibles), Decimal(0))
                if self.opciones.a_salario_real
                else None
            ),
        )

    def seccion(
        self, juntos: "_Juntos", insumos: list[InsumoExplotado], de_los_lotes: int
    ) -> Seccion | None:
        """La sección de unos conceptos (`juntos`) con sus insumos ya sumados, de un alcance que
        viene de `de_los_lotes` lotes; None si el filtro la vacía. Por concepto, con la cantidad y
        la unidad del concepto."""
        elegidos = self.elegidos(insumos)
        if not elegidos:
            return None
        subtotal = self.importes(elegidos)
        lotes = {"en_lotes": len(juntos.lotes) or None, "de_los_lotes": de_los_lotes}
        if self.opciones.division != Division.CONCEPTO:
            return Seccion(juntos.etiqueta, self.filas(elegidos), subtotal, **lotes)
        cantidad = sum((c.cantidad for c in juntos.conceptos), Decimal(0))
        precio = None
        if subtotal is not None and self.opciones.solo_mano_de_obra and cantidad:
            # Solo la mano de obra con jornales (la que cuenta el valor ganado de mano de obra): lo
            # que va en porcentaje queda fuera del precio aunque venga de tipo 2 y vea quien vea la
            # bolsa.
            con_jornales = self.importes([i for i in elegidos if i.es_mano_de_obra])
            precio = Importes(*(_entre(cifra, cantidad) for cifra in astuple(con_jornales)))
        return Seccion(
            juntos.etiqueta,
            self.filas(elegidos),
            subtotal,
            cantidad=cantidad,
            unidad=juntos.conceptos[0].unidad,
            precio_por_unidad=precio,
            **lotes,
        )

    def grupo(self, clave, etiqueta: str, insumos: list[InsumoExplotado]) -> Grupo | None:
        """La sección de unos insumos con sus filas y su subtotal; None si el filtro la vacía."""
        elegidos = self.elegidos(insumos)
        if not elegidos:
            return None
        return Grupo(clave, etiqueta, self.filas(elegidos), self.importes(elegidos))


def _a_salario_base(insumo: InsumoExplotado) -> Decimal | None:
    """Lo que el insumo suma al total a salario base: la mano de obra, a salario base (None si
    la versión no trae su salario); lo demás, su importe."""
    return insumo.importe_a_salario_base if insumo.es_mano_de_obra else insumo.importe


def _sin_salario(insumo: InsumoExplotado) -> bool:
    """Es mano de obra y la versión no trae su salario base: su fila dice «no disponible»."""
    return _a_salario_base(insumo) is None


# A la lectura no le falta ningún salario (o no se dice: sin costos, sin pedir el salario base).
_NO_FALTA = SinSalarioBase([], ningun_salario=False)


def _por_partida(explosion: Explosion, alcance: DeUnRenglon, arbol, leer: _Lectura) -> Explosion:
    """La explosión con su división por partida de control: la partida dueña del renglón o una
    sección por partida contenida (agrupadas por lote si son de más de un lote) y la de lo que
    ninguna cubre. Sin ninguna partida, solo `todo_sin_partida` (la pantalla lo dice en una nota
    en lugar de repetir la tabla del total). Una sección que el filtro deja vacía no sale."""
    division = partidas.explosion_por_partida(alcance.presupuesto, arbol, alcance.renglon)
    if division.duena is not None:
        return replace(explosion, duena=division.duena)
    if not division.partidas:
        return replace(explosion, todo_sin_partida=True)
    secciones = [
        seccion
        for p, insumos in division.partidas
        if (seccion := leer.grupo(p, p.nombre, insumos)) is not None
    ]
    sin_partida = leer.grupo(None, partidas.SIN_PARTIDA_DE_CONTROL, division.sin_partida)
    if len({s.clave.lote_id for s in secciones}) <= 1:
        return replace(explosion, partidas=secciones, sin_partida=sin_partida)
    nombres = {lote.pk: lote.nombre for lote in vigente.lotes(alcance.presupuesto)}
    lotes = agrupar(
        secciones,
        lambda s: s.clave.lote_id,
        etiqueta=lambda pk: nombres.get(pk, partidas.FUERA_DE_LOS_LOTES),
        orden=list(nombres),
    )
    return replace(explosion, lotes=lotes, sin_partida=sin_partida)


def _duena(alcance: DeUnRenglon, arbol: versiones.Arbol) -> partidas.Marca | None:
    """La partida de control que es el renglón o de la que es (`partidas.marcas`, del árbol
    vigente); None si ninguna lo cubre."""
    nodo = arbol.nodo(alcance.renglon)
    marca = partidas.marcas(alcance.presupuesto, arbol, nodo).get(nodo.renglon_id)
    return marca if marca is not None and marca.partida is not None else None


def _entre(cifra: Decimal | None, cantidad: Decimal) -> Decimal | None:
    return None if cifra is None else cifra / cantidad


def _secciones(alcance: DeUnRenglon, arbol: versiones.Arbol, leer: _Lectura) -> list[Seccion]:
    """Las secciones de la explosión del renglón (con `arbol`, el de su versión) dividida por
    partida de Opus o por concepto (`leer.opciones.division`), con lo de todos sus lotes casado
    por su posición dentro del lote. La regla, en el docstring del módulo. Las consultas no crecen
    con los lotes ni con los conceptos (`versiones.explosiones_de_conceptos`)."""
    nivel = alcance.presupuesto.nivel_de_lotificacion
    nodo = arbol.nodo(alcance.renglon)
    conceptos = [n for n in [nodo, *arbol.descendientes(nodo)] if n.es_concepto]
    por_concepto = leer.opciones.division == Division.CONCEPTO
    en_el_arbol: dict[tuple, _Juntos] = {}
    sin_partida = _Juntos(SIN_PARTIDA_DE_OPUS)
    fuera_de_los_lotes: dict[tuple, _Juntos] = {}
    lotes = set()
    for concepto in conceptos:
        lote = arbol.lote_de(concepto, nivel)
        posicion = arbol.posicion_en_el_lote(concepto, lote)
        nombres = [descripcion for _, descripcion, _ in posicion]
        fuera = nivel is not None and lote is None
        if lote is not None:
            lotes.add(lote.renglon_id)
        if por_concepto:
            # La unidad es parte de la llave: no se suman cantidades de unidades distintas.
            llave = (posicion, concepto.unidad)
            destino = fuera_de_los_lotes if fuera else en_el_arbol
            etiqueta = " › ".join([partidas.FUERA_DE_LOS_LOTES, *nombres] if fuera else nombres)
            juntos = destino.setdefault(llave, _Juntos(etiqueta))
        elif fuera:
            juntos = fuera_de_los_lotes.setdefault((), _Juntos(partidas.FUERA_DE_LOS_LOTES))
        elif len(posicion) > 1:
            juntos = en_el_arbol.setdefault(posicion[:1], _Juntos(nombres[0]))
        else:
            juntos = sin_partida
        juntos.agregar(concepto, lote)
    if por_concepto:
        _con_la_unidad_si_chocan([*en_el_arbol.values(), *fuera_de_los_lotes.values()])
    explosiones = versiones.explosiones_de_conceptos(alcance.version, conceptos)
    resultado = []
    for juntos in [*en_el_arbol.values(), sin_partida, *fuera_de_los_lotes.values()]:
        insumos = versiones.sumar_explosiones(explosiones[c.renglon_id] for c in juntos.conceptos)
        if (seccion := leer.seccion(juntos, insumos, len(lotes))) is not None:
            resultado.append(seccion)
    return resultado


@dataclass
class _Juntos:
    """Los conceptos de una sección, de los lotes que vengan."""

    etiqueta: str
    conceptos: list[versiones.Nodo] = field(default_factory=list)
    lotes: set[int] = field(default_factory=set)

    def agregar(self, concepto: versiones.Nodo, lote: versiones.Nodo | None) -> None:
        self.conceptos.append(concepto)
        if lote is not None:
            self.lotes.add(lote.renglon_id)


def _con_la_unidad_si_chocan(secciones: list[_Juntos]) -> None:
    """Dos secciones por concepto del mismo lugar con otra unidad llevarían la misma etiqueta:
    las dos la llevan con su unidad. Las demás, sin ella."""
    cuantas = Counter(juntos.etiqueta for juntos in secciones)
    for juntos in secciones:
        if cuantas[juntos.etiqueta] > 1:
            juntos.etiqueta = f"{juntos.etiqueta} ({juntos.conceptos[0].unidad})"
