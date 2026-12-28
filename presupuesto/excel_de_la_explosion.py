"""El Excel de la explosión de insumos (spec #515): una hoja con lo que la pantalla muestra con las
mismas opciones, armada desde lo que devuelve `presupuesto.explosion.explotar` (nunca desde la
plantilla). No vuelve a filtrar, dividir ni sumar.

    libro(explosion: Explosion, encabezado: Encabezado) -> bytes

- Arriba, los datos: la obra, el alcance, la versión, la fecha y las opciones elegidas (y, en la
  de la obra, los presupuestos marcados), con las notas de la pantalla (sin la bolsa y, con el
  texto de `presupuesto.notas`, los insumos de hoy en una versión no vigente y sin salario base).
- Tras una fila vacía, el encabezado de la tabla y una fila por insumo y sección. La sección va
  en columnas propias, para filtrar y sumar en Excel: el presupuesto (solo en la de la obra
  dividida), la división (la partida de Opus, el concepto o la partida de control; por partida
  de control en varios lotes, «lote › partida») y, si no viene de todos los lotes del alcance, de
  cuántos viene («2 de 3», `Seccion.solo_en_algunos_lotes`). Sin dividir, van vacías.
- Tras otra fila vacía, al pie y fuera de los datos, los subtotales (de cada sección y, en la de
  la obra dividida, de cada presupuesto) y el total, a los salarios elegidos. Por concepto, el
  subtotal lleva la cantidad y la unidad del concepto y, con solo mano de obra, el precio de mano
  de obra por unidad.
- Sin costos, las columnas de salario, FSR e importe no existen y al pie solo quedan las
  cantidades de los conceptos. Sin la bolsa, lo que va en porcentaje sale sin importe, como en la
  pantalla (`Fila.en_la_bolsa`).

Las cantidades (jornales, cantidades de Opus) van completas, sin redondear; los importes y los
salarios, a centavos; el FSR, completo. Se arma en memoria; nada se guarda. La hoja es la común
de los Excel (`presupuesto.hoja_de_excel`)."""

import datetime
from dataclasses import dataclass
from decimal import Decimal

from presupuesto import notas, partidas
from presupuesto.explosion import Division, Explosion, Fila, Importes, Opciones, Seccion
from presupuesto.hoja_de_excel import Cantidad, Factor, Hoja

_NO_DISPONIBLE = "no disponible"
_EN_LA_BOLSA = "bolsa de la obra"


@dataclass(frozen=True)
class Encabezado:
    """Lo que dice el archivo de dónde sale: la obra, el alcance (el presupuesto y el renglón, o
    la obra), la versión y la fecha en que se descarga. `numero`, el de la versión, en la de un
    renglón: lo nombra la nota de la mano de obra sin salario base. `insumos_de_hoy`, la nota de
    una versión que no es la vigente (`notas.insumos_de_hoy`); vacía en la vigente."""

    obra: str
    alcance: str
    version: str
    fecha: datetime.date
    numero: int | None = None
    insumos_de_hoy: str = ""


def libro(explosion: Explosion, encabezado: Encabezado) -> bytes:
    # La explosión no trae totales a quien no ve costos.
    costos = explosion.total is not None
    hoja = Hoja("Explosión de insumos")
    _datos(hoja, explosion, encabezado)
    hoja.vacia()
    hoja.fila(*_COLUMNAS, *(_DE_COSTOS if costos else ()))
    partes = _partes(explosion)
    for parte in partes:
        for fila in parte.filas:
            hoja.fila(*parte.donde, *_insumo(fila, costos))
    pie = _pie(explosion, partes, costos)
    if pie:
        hoja.vacia()
        for celdas in pie:
            hoja.fila(*celdas)
    return hoja.bytes()


_COLUMNAS = (
    "Presupuesto",
    "División",
    "En lotes",
    "Clave",
    "Insumo",
    "Tipo",
    "Unidad",
    "Cantidad",
)
_DE_COSTOS = ("Salario base", "FSR", "A salario base", "A salario real")


def _datos(hoja: Hoja, explosion: Explosion, encabezado: Encabezado) -> None:
    hoja.fila("Explosión de insumos")
    hoja.fila("Obra", encabezado.obra)
    hoja.fila("Alcance", encabezado.alcance)
    if explosion.de_la_obra:
        hoja.fila("Presupuestos", _marcadas(explosion.presupuestos) or "ninguno publicado")
    hoja.fila("Versión", encabezado.version)
    hoja.fila("Fecha", encabezado.fecha)
    hoja.fila("Tipos de recurso", _marcadas(explosion.tipos))
    hoja.fila("Mano de obra a", _marcadas(explosion.salarios))
    hoja.fila("División", _marcadas(explosion.divisiones))
    hoja.fila("Cantidades", "en unidad de Opus")
    if encabezado.insumos_de_hoy:
        hoja.fila("Nota", encabezado.insumos_de_hoy)
    if explosion.sin_bolsa:
        hoja.fila("Nota", "Los importes no incluyen lo que va en porcentaje (bolsa de la obra).")
    # El aviso de la pantalla, palabra por palabra (`_sin_salarios_de_la_explosion.html`).
    if explosion.sin_salarios_en:
        hoja.fila("Nota", notas.de_la_obra(explosion.sin_salarios_en))
    elif explosion.sin_salarios.categorias:
        hoja.fila("Nota", notas.de_la_version(explosion.sin_salarios, encabezado.numero))


def _marcadas(casillas) -> str:
    return ", ".join(c.texto for c in casillas if c.marcada)


@dataclass(frozen=True)
class _Parte:
    """Unas filas de la tabla con su sección (el presupuesto y la división) y lo que dice su pie:
    el subtotal y, por concepto, la sección con su cantidad, su unidad y su precio por unidad."""

    presupuesto: str | None
    division: str | None
    filas: list[Fila]
    subtotal: Importes | None = None
    seccion: Seccion | None = None

    @property
    def donde(self) -> list:
        """Las columnas de la sección: el presupuesto, la división y, si no viene de todos los
        lotes del alcance, de cuántos viene."""
        en_lotes = None
        if self.seccion is not None and self.seccion.solo_en_algunos_lotes:
            en_lotes = f"{self.seccion.en_lotes} de {self.seccion.de_los_lotes}"
        return [self.presupuesto, self.division, en_lotes]


def _partes(explosion: Explosion) -> list[_Parte]:
    # La de la obra dividida: las secciones de cada presupuesto.
    if explosion.de_la_obra and explosion.opciones.division != Division.SIN:
        return [
            parte
            for suyo in explosion.por_presupuesto
            for parte in _de_la_division(suyo.explosion, suyo.presupuesto.nombre)
        ]
    return _de_la_division(explosion, None)


def _de_la_division(explosion: Explosion, presupuesto: str | None) -> list[_Parte]:
    if explosion.secciones:
        return [
            _Parte(presupuesto, s.etiqueta, s.filas, s.subtotal, s) for s in explosion.secciones
        ]
    if explosion.opciones.division != Division.PARTIDA_DE_CONTROL:
        return [_Parte(presupuesto, None, explosion.filas)]
    # El renglón es (o cuelga de) una partida o ninguna lo cubre: una sola sección, cuyo
    # subtotal es el total.
    if explosion.duena is not None:
        return [_Parte(presupuesto, explosion.duena.partida.nombre, explosion.filas)]
    if explosion.todo_sin_partida:
        return [_Parte(presupuesto, partidas.SIN_PARTIDA_DE_CONTROL, explosion.filas)]
    grupos = [
        *((g.etiqueta, g) for g in explosion.partidas),
        *((f"{lote.etiqueta} › {g.etiqueta}", g) for lote in explosion.lotes for g in lote.filas),
        *(
            [(explosion.sin_partida.etiqueta, explosion.sin_partida)]
            if explosion.sin_partida
            else []
        ),
    ]
    if grupos:
        return [_Parte(presupuesto, etiqueta, g.filas, g.subtotal) for etiqueta, g in grupos]
    return [_Parte(presupuesto, None, explosion.filas)]


def _insumo(fila: Fila, costos: bool) -> list:
    cantidad = "en porcentaje" if fila.cantidad is None else Cantidad(fila.cantidad)
    celdas = [fila.clave, fila.descripcion, fila.naturaleza, fila.unidad, cantidad]
    if not costos:
        return celdas
    if fila.en_la_bolsa:
        return [*celdas, None, None, _EN_LA_BOLSA, _EN_LA_BOLSA]
    if fila.sin_salario:
        salario = fsr = a_base = _NO_DISPONIBLE
    elif fila.salario_distinto:
        salario = fsr = "distinto por presupuesto"
        a_base = fila.importe_a_salario_base
    else:
        salario = fila.salario_base
        fsr = None if fila.fsr is None else Factor(fila.fsr)
        a_base = fila.importe_a_salario_base
    return [*celdas, salario, fsr, a_base, fila.importe_a_salario_real]


def _pie(explosion: Explosion, partes: list[_Parte], costos: bool) -> list[list]:
    """Los subtotales de cada sección (y de cada presupuesto, en la de la obra dividida) y el
    total, con sus importes bajo las columnas a salario base y a salario real. Sin costos, solo
    la cantidad de cada concepto."""
    al_pie = _AlPie(explosion.opciones, costos)
    pie = []
    for parte in partes:
        seccion = parte.seccion if parte.seccion and parte.seccion.unidad else None
        if seccion is None and (parte.subtotal is None or not costos):
            continue
        pie.append(al_pie.fila(parte.donde, "Subtotal", parte.subtotal, seccion))
        if seccion and seccion.precio_por_unidad:
            rotulo = f"Mano de obra por {seccion.unidad}"
            pie.append(al_pie.fila(parte.donde, rotulo, seccion.precio_por_unidad))
    if not costos:
        return pie
    for suyo in explosion.por_presupuesto:
        nombre = suyo.presupuesto.nombre
        pie.append(
            al_pie.fila([nombre, None, None], "Subtotal del presupuesto", suyo.explosion.total)
        )
    rotulo = "Total de la obra" if explosion.de_la_obra else "Total del renglón"
    if explosion.sin_bolsa:
        rotulo += " sin lo que va en porcentaje (bolsa de la obra)"
    pie.append(al_pie.fila([None, None, None], rotulo, explosion.total))
    return pie


@dataclass(frozen=True)
class _AlPie:
    """Una fila del pie con las columnas de la tabla: la sección (`donde`), el rótulo (bajo
    «Insumo»), la cantidad y la unidad del concepto y, con costos, la cifra de cada salario elegido
    («no disponible» si falta)."""

    opciones: Opciones
    costos: bool

    def fila(self, donde: list, rotulo, importes: Importes | None, seccion=None):
        concepto = [seccion.unidad, Cantidad(seccion.cantidad)] if seccion else [None, None]
        celdas = [*donde, None, rotulo, None, *concepto]
        if not self.costos:
            return celdas
        return [
            *celdas,
            None,
            None,
            _monto(importes.a_salario_base) if self.opciones.a_salario_base else None,
            _monto(importes.a_salario_real) if self.opciones.a_salario_real else None,
        ]


def _monto(valor: Decimal | None):
    return _NO_DISPONIBLE if valor is None else valor
