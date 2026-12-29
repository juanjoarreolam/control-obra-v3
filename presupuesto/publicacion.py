"""Publicar versiones de presupuesto a partir del archivo del importador de Opus.

    subir(quien, obra, nombre, contenido)  -> ArchivoSubido (o ArchivoInvalido)
    revisar(archivo, presupuesto=None, nombre="", con_avisos=True)
                                           -> Revision: a dónde va y qué cambia, sin escribir nada
    volver_a_comparar(archivo, revision)   -> None: los conflictos de clave como están ahora, sin
                                              leer otra vez el archivo
    completar_los_avisos(revision)         -> None: qué renglones cambian y los avisos de las
                                              partidas de una revisión hecha sin ellos, sin leer
                                              otra vez el archivo
    publicar(quien, archivo, ..., revision=None)
                                           -> Publicacion: la versión, vigente desde ya, y lo que
                                              la réplica en los lotes nuevos no pudo hacer

Ya guardada la publicación, en sus `on_commit`, se ponen al día las estadísticas de Postgres y
después se avisa a control de obra lo que la versión le deja (`presupuesto.avisos`); si una de
las dos falla, la publicación ya quedó: se anota en la bitácora.

Una versión es inmutable y queda vigente al publicarse; la primera es la versión base. Hereda de
la anterior por (archivo de Opus, ID de renglón): lo nuevo queda pendiente para control de obra y
lo que desaparece, retirado. Nada de eso bloquea la publicación (ADR 0005).

Cada versión guarda el salario base y el FSR de sus categorías de mano de obra
(`SalarioDeVersion`): son de la versión, no del insumo de la obra.

Un insumo es el mismo en toda la obra si tiene la misma clave. Es un conflicto que el
administrador resuelve (`resoluciones`) que el archivo traiga una clave con otra unidad o
descripción que otro presupuesto vigente de la obra, o con otra unidad que un insumo con
historia: lo registrado en el almacén o en compras está en la unidad de la obra, y cambiarla en
silencio cambiaría cómo se lee (5 ton pasarían a ser 5 kg). La de un insumo con historia se
compara como en el catálogo de unidades (`presupuesto.unidad_de_opus`): «jor» y «Jor.» son la
misma. Esas apps están arriba de
`presupuesto`, así que cada una registra en su `AppConfig.ready` qué insumos tienen historia
(`registrar_usos_de_insumos`). Y el almacén, qué unidades de compra dejarían de aplicar en la obra
a un insumo que toma la unidad del archivo (`registrar_unidades_de_compra`): una unidad aplica con
su clave y su unidad de Opus.

La app no convierte cantidades en la unidad de Opus: publicar solo reescribe la unidad y el costo
del insumo, y lo capturado en la unidad anterior, sin unidad de compra, se lee en la nueva.
Conservar y tomar solo son correctos si es la misma medida con otro nombre (bulto y saco). Por eso
la revisión avisa con costos (`ConflictoDeInsumo`, «$4,000.00 / TON» y «$4.00 / KG») y un cambio
de medida se corrige en Opus (ADR 0019).

Varias obras pueden compartir almacén, y ahí la clave es un solo material: también es un conflicto
que el archivo traiga una clave que se almacena (en esta obra o en otra de ellas) en otra unidad que
las demás obras del almacén, aunque esta obra todavía no la tenga. Ese solo se resuelve conservando
la del almacén, también si además choca dentro de la obra; otra descripción solo se avisa
(`Revision.otras_descripciones`). Qué obras son y cuál es la unidad del almacén lo dice él
(`registrar_choques_entre_obras`, ADR 0038).

`publicar` vuelve a comparar todas las claves con el almacén ya tomado, comparta o no: nadie más
publica en él, le conecta una obra ni da de alta una clave hasta que termine, y los insumos de la
obra que cambiarían de unidad ya no se mueven (ADR 0010). La revisión de la pantalla se hizo sin
esos candados.
"""

import hashlib
import logging
from collections.abc import Callable, Iterator
from contextlib import contextmanager
from dataclasses import asdict, dataclass, field, replace
from decimal import Decimal
from functools import partial

from django.db import connection, transaction

from obras.models import Obra
from presupuesto import (
    avisos,
    lotificacion,
    partidas,
    unidad_de_opus,
    versiones,
    vigente,
    viviendas,
)
from presupuesto.models import (
    ArchivoSubido,
    ExplosionPorUnidad,
    Insumo,
    InsumoPorUnidad,
    Lote,
    PartidaDeControl,
    Presupuesto,
    Renglon,
    RenglonDeVersion,
    SalarioDeVersion,
    Version,
)
from presupuesto.opus.archivo import PresupuestoOpus, Recurso, VariosSalariosBase, leer
from presupuesto.usos import FuenteDeUsos, FuentesDeUsos
from presupuesto.versiones import NivelDelArbol, vigente_de

# Cómo resuelve el administrador una clave que no coincide con la de otro presupuesto de la obra.
CONSERVAR_LA_DE_LA_OBRA = "obra"
TOMAR_LA_DEL_ARCHIVO = "archivo"
# La única de una clave en otra unidad que en el almacén que comparten varias obras. Lleva la unidad
# que se vio («almacen:bulto»): si mientras tanto el almacén pasó a otra, se vuelve a preguntar.
CONSERVAR_LA_DEL_ALMACEN = "almacen:"
RESOLUCIONES = {
    CONSERVAR_LA_DE_LA_OBRA: "Conservar la de la obra",
    TOMAR_LA_DEL_ARCHIVO: "Tomar la de este archivo",
}


class PublicacionRechazada(Exception):
    """No se puede publicar así; el mensaje es para el administrador."""


_usos_de_insumos = FuentesDeUsos()


def registrar_usos_de_insumos(nombre: str, fuente: FuenteDeUsos | None) -> None:
    """Declara qué insumos tienen historia en otra app (`fuente(insumos) -> pks`), p. ej.
    `"almacén"`: su unidad de Opus ya no cambia sin que el administrador lo decida."""
    _usos_de_insumos.registrar(nombre, fuente)


# {insumo de la obra: la unidad de Opus del archivo} -> {pk del insumo: «1 SACO = 0.05 TON», …}
FuenteDeUnidadesDeCompra = Callable[[dict[Insumo, str]], dict[int, list[str]]]
_unidades_de_compra: FuenteDeUnidadesDeCompra | None = None


def registrar_unidades_de_compra(
    fuente: FuenteDeUnidadesDeCompra | None,
) -> FuenteDeUnidadesDeCompra | None:
    """Declara qué unidades de compra dejarían de aplicar a cada insumo si tomara la unidad de
    Opus del archivo (lo hace el almacén al arrancar) y devuelve la fuente anterior."""
    global _unidades_de_compra
    anterior, _unidades_de_compra = _unidades_de_compra, fuente
    return anterior


@dataclass(frozen=True)
class ChoqueEntreObras:
    """Una clave que no dice lo mismo en la obra que en las demás de su almacén."""

    clave: str
    # La unidad de Opus del almacén, si la clave llegaría en otra; None si solo cambia la
    # descripción. Vacía es una unidad: el insumo no la trae en Opus.
    unidad: str | None = None
    # Los insumos de las demás obras, por el nombre de la obra. En otra unidad puede no haber
    # ninguno: lo que ya se movió fija la unidad aunque solo esta obra tenga la clave.
    en_otra_unidad: list[Insumo] = field(default_factory=list)
    con_otra_descripcion: list[Insumo] = field(default_factory=list)


@dataclass(frozen=True)
class FuenteDeChoques:
    """Lo que sabe quien conoce qué obras comparten almacén. `choques(obra, insumos)`: cuáles de
    `insumos` (sin guardar, como quedarían en la obra) chocan con los de las demás; solo lee, y
    nada si la obra no comparte. `bloquear(obra, unidades)`: hasta el fin de la transacción ninguna
    otra obra del almacén publica, entra o da de alta una clave, ni se mueve un insumo de la obra
    que pasaría a otra unidad (`unidades`, {clave: la del archivo})."""

    bloquear: Callable[[Obra, dict[str, str]], None]
    choques: Callable[[Obra, list[Insumo]], list[ChoqueEntreObras]]


_entre_obras: FuenteDeChoques | None = None


def registrar_choques_entre_obras(fuente: FuenteDeChoques | None) -> FuenteDeChoques | None:
    """Declara cómo se comparan los insumos de una obra con los de las que comparten su almacén (lo
    hace el almacén al arrancar) y devuelve la fuente anterior. Sin fuente, ninguna comparte."""
    global _entre_obras
    anterior, _entre_obras = _entre_obras, fuente
    return anterior


# ¿La obra tiene abierto su saldo inicial de avance? `presupuesto` no conoce el avance (capas).
FuenteDelSaldoInicial = Callable[[Obra], bool]
_saldo_inicial_abierto: FuenteDelSaldoInicial | None = None


def registrar_saldo_inicial_abierto(
    fuente: FuenteDelSaldoInicial | None,
) -> FuenteDelSaldoInicial | None:
    """Declara si una obra tiene abierto su saldo inicial de avance (lo hace el avance al
    arrancar) y devuelve la fuente anterior. Sin fuente, la revisión no dice nada del saldo."""
    global _saldo_inicial_abierto
    anterior, _saldo_inicial_abierto = _saldo_inicial_abierto, fuente
    return anterior


def subir(quien, obra, nombre: str, contenido: bytes) -> ArchivoSubido:
    """Guarda el archivo del importador para revisarlo y publicarlo. Lo valida antes."""
    leer(contenido)
    return ArchivoSubido.objects.create(
        obra=obra,
        nombre=nombre,
        contenido=contenido,
        sha256=hashlib.sha256(contenido).hexdigest(),
        subido_por=quien,
    )


@dataclass(frozen=True)
class ConflictoDeInsumo:
    """Una clave del archivo con otra unidad o descripción que en otro presupuesto de la obra,
    con otra unidad que un insumo con historia o con otra que en el almacén que la obra comparte
    (`con_el_almacen`)."""

    clave: str
    # Como está hoy en la obra. None solo con el almacén: la obra todavía no la tiene.
    insumo: Insumo | None
    unidad: str  # Como viene en el archivo.
    descripcion: str
    costo: Decimal  # Como viene en el archivo: por su unidad, no por la de la obra.
    presupuestos: list[str]  # Los otros presupuestos vigentes de la obra que lo usan.
    usos: list[str] = field(default_factory=list)  # Dónde tiene historia («almacén», …).
    # Las que dejarían de aplicarle en la obra si toma la unidad del archivo («1 SACO = 0.05 TON»).
    unidades_de_compra: list[str] = field(default_factory=list)
    # Si choca con el almacén, su unidad (vacía si no la trae en Opus) y los insumos de las demás
    # obras que la tienen distinta.
    unidad_del_almacen: str | None = None
    de_otras_obras: list[Insumo] = field(default_factory=list)

    @property
    def con_el_almacen(self) -> bool:
        return self.unidad_del_almacen is not None

    @property
    def cambia_la_unidad(self) -> bool:
        """De un conflicto en la obra, que ya tiene la clave: si el archivo trae otra unidad; «jor»
        y «Jor.» son la misma."""
        return not unidad_de_opus.misma(self.insumo.unidad, self.unidad)

    @property
    def unidad_al_conservar(self) -> str:
        """Con la que se queda la clave en la obra si no toma la del archivo: la suya, salvo que
        no la tenga o que tampoco sea la del almacén."""
        if self.insumo is not None and (
            not self.con_el_almacen
            or unidad_de_opus.misma(self.insumo.unidad, self.unidad_del_almacen)
        ):
            return self.insumo.unidad
        return self.unidad_del_almacen

    @property
    def descripcion_al_conservar(self) -> str:
        """Con la que se queda la clave en la obra si no toma la del archivo: la suya, o la del
        archivo si no la tiene. Nunca la de otra obra."""
        return self.descripcion if self.insumo is None else self.insumo.descripcion

    @property
    def que_se_decide(self) -> str:
        """Lo que resuelve, para rotularlo y decir que falta: con el almacén solo la unidad."""
        return "unidad" if self.con_el_almacen else "unidad y descripción"

    @property
    def opciones(self) -> dict[str, str]:
        """Con qué se resuelve: {valor: rótulo}."""
        if not self.con_el_almacen:
            return RESOLUCIONES
        unidad = self.unidad_al_conservar
        rotulo = f"Conservar la del almacén ({unidad or 'sin unidad'})"
        return {f"{CONSERVAR_LA_DEL_ALMACEN}{unidad}": rotulo}


@dataclass(frozen=True)
class OtraDescripcion:
    """Una clave del archivo que quedaría con otra descripción que en otras obras del mismo almacén:
    se avisa y no impide publicar."""

    clave: str
    # Como viene en el archivo; si la clave choca con la unidad del almacén y la obra ya la tiene,
    # la de la obra, que es la que conserva.
    descripcion: str
    de_otras_obras: list[Insumo]


@dataclass
class Revision:
    """Lo que pasaría al publicar un archivo, para que el administrador lo confirme."""

    opus: PresupuestoOpus
    presupuesto: Presupuesto | None  # None: será un presupuesto nuevo de la obra.
    nombre: str  # El del presupuesto nuevo, o el del existente.
    numero: int
    nuevos: int = 0  # Renglones que no están en la vigente: pendientes si no caen en una partida.
    retirados: int = 0  # Renglones de la vigente que el archivo ya no trae.
    # Cuáles son, con su lote, y cuántos conceptos de los que siguen cambian de cantidad o de
    # precio; None en la versión base y, como los avisos de las partidas, en la revisión sin ellos.
    cambios: versiones.Cambios | None = None
    igual_a_la_vigente: bool = False  # Es, byte por byte, el archivo de la vigente.
    mismo_archivo: bool = False  # El archivo de Opus ya es el origen de `presupuesto`.
    cambio_de_archivo: bool = False  # Otro archivo de Opus que conserva la mayoría de los IDs.
    conflictos: list[ConflictoDeInsumo] = field(default_factory=list)
    # Solo si la obra comparte almacén; no bloquean la publicación.
    otras_descripciones: list[OtraDescripcion] = field(default_factory=list)
    errores: list[str] = field(default_factory=list)
    # Partidas de la rama modelo que el archivo pasa a otro lote, con o sin réplicas (no bloquean
    # la publicación); las que deja sin lote las nombra `fuera_de_los_lotes`. De ellas, las que
    # quedarán pendientes (`quedaran_pendientes`); las demás quedan como elegidas en su lote nuevo
    # (`sin_pendiente`) o, si su posición tendrá otra partida vigente, sin partida en la rama
    # modelo (`sin_partida_en_la_rama`).
    fuera_de_la_rama_modelo: list[PartidaDeControl] = field(default_factory=list)
    # De `fuera_de_la_rama_modelo`, los pk de las que tendrán otra partida vigente de su posición
    # al publicar (`partidas.PendientesAlPublicar.con_otra_de_su_posicion`).
    con_otra_de_su_posicion: set[int] = field(default_factory=set)
    # Todas las que quedarán pendientes para control de obra al publicar, con la regla de
    # «Por revisar», cada una con su lote de después, el de hoy y su causa
    # (`partidas.pendientes_al_publicar`), también las réplicas que nacerán en los lotes nuevos,
    # que todavía no tienen número (su pk es negativo). Las secciones las reparten por su causa; no
    # bloquean la publicación.
    pendientes: list[partidas.PendienteAlPublicar] = field(default_factory=list)
    # Los pk de las que quedarán pendientes y ya lo están con la versión vigente
    # (`vigente.pendientes`): «Por revisar» ya las lista, y la revisión no las vuelve a anunciar
    # (`_nuevas_pendientes`; en `fuera_de_los_lotes`, la que hoy ya no tiene lote).
    ya_pendientes: set[int] = field(default_factory=set)
    # Si la obra tiene abierto su saldo inicial de avance (`registrar_saldo_inicial_abierto`): se
    # pregunta solo si alguna de la rama modelo quedará fuera de los lotes (`de_la_rama_sin_lote`),
    # que no lo dejará cerrar hasta otra versión. Sin fuente, False.
    saldo_inicial_abierto: bool = False
    # Si el archivo retira el lote de la rama modelo, qué lote la sucede (no bloquea la
    # publicación).
    sucesion: partidas.Sucesion | None = None
    # El lote de la rama modelo tras la sucesión, con el que la regla decide las pendientes
    # (`partidas.PendientesAlPublicar.lote_de_la_rama`): lo nombra la parte de las que vuelven
    # fuera de él (`vuelven_fuera_de_la_rama`).
    lote_de_la_rama: Lote | None = None
    # Partidas que el archivo deja dentro de otra: quedarán pendientes para control de obra (no
    # bloquean la publicación; mientras sigan así, su explosión cuenta una sola vez). Todas cuentan
    # entre lo que nombra una sección (`sin_otra_seccion`); la sección anuncia solo las nuevas
    # (`anidadas_nuevas`).
    anidadas: list[partidas.Anidada] = field(default_factory=list)
    # Las parejas (pk de la de adentro, pk de la que la contiene) que la vigente ya tiene
    # (`vigente.anidadas`): «Por revisar» ya las lista, y la revisión no las vuelve a anunciar.
    ya_anidadas: set[tuple[int, int]] = field(default_factory=set)
    # Partidas de varios conceptos a las que el archivo les saca conceptos (se desligan y quedan
    # donde caigan) o que deja sin ninguno (quedarán retiradas): no bloquean la publicación.
    conceptos_que_salen: list[partidas.ConceptosQueSalen] = field(default_factory=list)
    # Solo en la versión base: los niveles del árbol para elegir el de lotificación y, de ellos,
    # el que la app propone (`lotificacion.nivel_que_propone`), con sus agrupadores idénticos;
    # None si no encontró hermanos idénticos o no es la versión base.
    niveles: list[NivelDelArbol] = field(default_factory=list)
    nivel_con_identicos: NivelDelArbol | None = None
    # Las categorías de mano de obra que el archivo trae sin salario base en Opus
    # (`PresupuestoOpus.sin_salario_base`, leído una vez: la plantilla lo recorre): no bloquean
    # la publicación.
    sin_salario_base: list[Recurso] = field(default_factory=list)
    # Las categorías de mano de obra con copias de otro salario base para la misma clave
    # (`PresupuestoOpus.con_varios_salarios_base`): no bloquean la publicación, que guarda el de la
    # primera copia.
    varios_salarios_base: list[VariosSalariosBase] = field(default_factory=list)
    # El árbol del archivo, guardado para calcular después los avisos de las partidas: solo en la
    # revisión sin ellos (`con_avisos=False`) de una versión siguiente, hasta que
    # `completar_los_avisos` los calcula sobre él, sin leer otra vez el archivo, y lo suelta. La
    # versión base no tiene avisos y no lo guarda.
    arbol_para_los_avisos: versiones.Arbol | None = field(default=None, repr=False, compare=False)

    @property
    def es_base(self) -> bool:
        return self.numero == 1

    @property
    def nivel_propuesto(self) -> int | None:
        """El nivel de lotificación que se propone: el de `nivel_con_identicos`, o None."""
        return None if self.nivel_con_identicos is None else self.nivel_con_identicos.nivel

    @property
    def quedaran_pendientes(self) -> list[PartidaDeControl]:
        """Las que salen de la rama modelo y quedarán pendientes, con su lote de hoy."""
        pendientes = {p.partida for p in self.pendientes}
        return [p for p in self.fuera_de_la_rama_modelo if p in pendientes]

    @property
    def sin_pendiente(self) -> list[PartidaDeControl]:
        """Las que salen de la rama modelo, no quedarán pendientes y no tendrán otra partida vigente
        de su posición: «No tiene réplicas en los demás lotes»."""
        return [p for p in self._salen_sin_pendiente if p.pk not in self.con_otra_de_su_posicion]

    @property
    def sin_partida_en_la_rama(self) -> list[PartidaDeControl]:
        """Las que salen de la rama modelo, no quedarán pendientes y tendrán otra partida vigente
        de su posición (la del lote que sucedió a la rama modelo): su posición queda sin partida en
        la rama modelo y se edita en el primer lote del árbol que la tenga."""
        return [p for p in self._salen_sin_pendiente if p.pk in self.con_otra_de_su_posicion]

    @property
    def _salen_sin_pendiente(self) -> list[PartidaDeControl]:
        pendientes = {p.partida for p in self.pendientes}
        return [p for p in self.fuera_de_la_rama_modelo if p not in pendientes]

    @property
    def fuera_de_los_lotes(self) -> list[partidas.PendienteAlPublicar]:
        """Las que quedarán pendientes fuera de los lotes, como las cuenta «Por revisar»
        (`PartidaDeControl.fuera_de_los_lotes`: sin lote, arriba del nivel de lotificación de un
        presupuesto que sí lo tiene), y hoy tienen lote (la retirada que el archivo trae de vuelta,
        el último que tuvo) o, sin él, no están ya pendientes (`ya_pendientes`): la retirada sin
        lote que vuelve sin lote, que se nombra «Fuera de los lotes» (`como_hoy`). La vigente que
        ya quedó fuera de los lotes y sigue así, «Por revisar» ya la lista. También las de la rama
        modelo que el archivo deja sin lote: la sección de las que salen de ella no las nombra. En
        un presupuesto sin lotes ninguna tiene lote y ninguna queda fuera de ellos: la que queda
        dentro de otra la nombra solo `anidadas`. Se parten por su causa: `de_la_rama_sin_lote` y
        `demas_sin_lote`."""
        return [
            p
            for p in self.pendientes
            if p.partida.fuera_de_los_lotes
            and (p.lote_de_hoy is not None or p.partida.pk not in self.ya_pendientes)
        ]

    @property
    def de_la_rama_sin_lote(self) -> list[partidas.PendienteAlPublicar]:
        """De `fuera_de_los_lotes`, las de la rama modelo que mandarán en su posición
        (`vigente.Causa.SALIO_DE_LA_RAMA_MODELO_SIN_LOTE`): control de obra no las podrá quitar, y
        se resuelven con otra versión. También la clave retirada que el archivo trae de vuelta."""
        return [
            p
            for p in self.fuera_de_los_lotes
            if p.causa is vigente.Causa.SALIO_DE_LA_RAMA_MODELO_SIN_LOTE
        ]

    @property
    def demas_sin_lote(self) -> list[partidas.PendienteAlPublicar]:
        """De `fuera_de_los_lotes`, las demás: réplicas, la de la rama modelo sin réplicas, la que
        llega con su lote y la clave en cuyo lugar mandará otra. Se quitan solas."""
        return [
            p
            for p in self.fuera_de_los_lotes
            if p.causa is not vigente.Causa.SALIO_DE_LA_RAMA_MODELO_SIN_LOTE
        ]

    @property
    def cuantas_salen_de_la_rama_modelo(self) -> int:
        """Cuántas nombra la sección de las que salen de la rama modelo, que las cuenta: las que el
        archivo pasa a otro lote (`fuera_de_la_rama_modelo`) y las que vuelven fuera del lote de
        la rama modelo (`vuelven_fuera_de_la_rama`)."""
        return len(self.fuera_de_la_rama_modelo) + len(self.vuelven_fuera_de_la_rama)

    @property
    def vuelven_fuera_de_la_rama(self) -> list[partidas.PendienteAlPublicar]:
        """Las nuevas pendientes (`_nuevas_pendientes`) que salieron de la rama modelo
        (`vigente.Causa.SALIO_DE_LA_RAMA_MODELO`) y que `fuera_de_la_rama_modelo` no nombra: la
        clave retirada que el archivo trae de vuelta fuera del lote de la rama modelo
        (`lote_de_la_rama`), al suyo o a otro, cada una con sus dos lotes. La sección de las que
        salen de la rama modelo las nombra en su propia parte, con la causa que les dará «Por
        revisar»."""
        return [
            p for p in self._nuevas_pendientes if p.causa is vigente.Causa.SALIO_DE_LA_RAMA_MODELO
        ]

    @property
    def pendientes_al_llegar_con_su_lote(self) -> list[partidas.PendienteAlPublicar]:
        """Las nuevas pendientes (`_nuevas_pendientes`) que llegan con su lote a un lote donde no
        hay otra de su posición (`vigente.Causa.LLEGO_CON_SU_LOTE`), cada una con sus dos
        lotes."""
        return [p for p in self._nuevas_pendientes if p.causa is vigente.Causa.LLEGO_CON_SU_LOTE]

    @property
    def pendientes_sin_moverlas(self) -> list[PartidaDeControl]:
        """Las nuevas pendientes que comparten lote con otra de su posición (`_comparten_lote`) y
        que el archivo no mueve, con su lote: el de hoy es el de después, y el archivo deja en él
        otra de su misma posición. También la réplica que nacerá en un lote nuevo donde el archivo
        deja otra de su posición."""
        return [p.partida for p in self._comparten_lote if not p.cambia_de_lote]

    @property
    def pendientes_al_pasar_de_lote(self) -> list[partidas.PendienteAlPublicar]:
        """Las nuevas pendientes que comparten lote con otra de su posición (`_comparten_lote`) y
        que el archivo pasa a ese lote, que ya la tiene, cada una con sus dos lotes."""
        return [p for p in self._comparten_lote if p.cambia_de_lote]

    @property
    def _comparten_lote(self) -> list[partidas.PendienteAlPublicar]:
        """Las nuevas pendientes (`_nuevas_pendientes`) que compartirán su lote con otra de su
        posición (`vigente.Causa.COMPARTE_LOTE`): «sin moverlas» y «al pasar» las parten según el
        archivo las mueva o no."""
        return [p for p in self._nuevas_pendientes if p.causa is vigente.Causa.COMPARTE_LOTE]

    @property
    def _nuevas_pendientes(self) -> list[partidas.PendienteAlPublicar]:
        """Las que quedarán pendientes, no lo están ya (`ya_pendientes`) y no nombra ninguna de las
        secciones que van primero (`sin_otra_seccion`). Las reparte su causa: la de la rama modelo
        (`vuelven_fuera_de_la_rama`), la de las que comparten lote (`_comparten_lote`) y la de las
        que llegan con su lote (`pendientes_al_llegar_con_su_lote`). Las de fuera de los lotes ya
        las nombra su sección, y las de una dentro de otra no tienen causa. Una causa sin sección
        dejaría su pendiente sin anunciar: lo vigila la prueba del reparto
        (`test_revision_por_causa`)."""
        return [p for p in self.sin_otra_seccion if p.partida.pk not in self.ya_pendientes]

    @property
    def sin_otra_seccion(self) -> list[partidas.PendienteAlPublicar]:
        """Las que quedarán pendientes y no nombran las secciones que van primero: la parte de las
        que el archivo pasa a otro lote, de las que salen de la rama modelo, la de las que quedan
        fuera de los lotes y la de una dentro de otra."""
        nombradas = {
            *self.fuera_de_la_rama_modelo,
            *(p.partida for p in self.fuera_de_los_lotes),
            *(p for anidada in self.anidadas for p in (anidada.partida, anidada.contenedora)),
        }
        return [p for p in self.pendientes if p.partida not in nombradas]

    @property
    def anidadas_nuevas(self) -> list[partidas.Anidada]:
        """Las de `anidadas` cuya pareja exacta (la de adentro y la que la contiene) no tiene la
        vigente (`ya_anidadas`): la misma de adentro con otra contenedora, o la misma contenedora
        con otra de adentro, es una pareja nueva."""
        return [
            a for a in self.anidadas if (a.partida.pk, a.contenedora.pk) not in self.ya_anidadas
        ]

    @property
    def conflictos_en_la_obra(self) -> list[ConflictoDeInsumo]:
        return [c for c in self.conflictos if not c.con_el_almacen]

    @property
    def conflictos_con_el_almacen(self) -> list[ConflictoDeInsumo]:
        return [c for c in self.conflictos if c.con_el_almacen]

    @property
    def cambia_alguna_unidad(self) -> bool:
        """De los conflictos en la obra: los del almacén siempre la cambian."""
        return any(c.cambia_la_unidad for c in self.conflictos_en_la_obra)


@dataclass(frozen=True)
class Publicacion:
    """Lo que dejó `publicar`: la versión, ya vigente, y la réplica de la rama modelo en los lotes
    nuevos (`partidas.al_publicar`), con lo que no se replicó (`partidas.LoQueNoSeReplico`) y, si
    la versión retiró la rama modelo, qué lote la sucede (`partidas.Sucesion`). Y los lotes que
    la versión trajo de vuelta con excepciones en sus viviendas, que no recibieron las del
    prototipo (`viviendas.al_publicar`), en el orden del árbol."""

    version: Version
    replica: partidas.ReplicaAlPublicar
    vuelven_con_excepcion: list[Lote] = field(default_factory=list)


# Herencia por ID de otro archivo de Opus (copia o restauración): solo si casa al menos la mitad
# de los renglones de la vigente. Por debajo, hace falta emparejar por ruta de claves (#8).
COINCIDENCIA_MINIMA = 0.5


def revisar(
    archivo: ArchivoSubido,
    presupuesto: Presupuesto | None = None,
    nombre: str = "",
    *,
    con_avisos: bool = True,
) -> Revision:
    """A dónde iría el archivo y qué cambiaría, sin escribir nada.

    Un archivo de Opus que ya es el origen de un presupuesto de la obra va siempre a ese
    presupuesto. Si no, va a `presupuesto` (otro archivo de Opus para el mismo presupuesto) o, sin
    él, a un presupuesto nuevo llamado `nombre` (por omisión, el del proyecto de Opus).

    Sin `con_avisos` (`publicar` y el POST que publica), solo lo que decide si se puede publicar:
    lo que les pasará a las partidas de control (la sucesión de la rama modelo y las secciones de
    partidas) no lo impide, y no se calcula; `completar_los_avisos` lo calcula después, si hace
    falta.
    """
    opus = leer(bytes(archivo.contenido))
    obra = archivo.obra
    mismo_archivo = Presupuesto.objects.filter(
        obra=obra, archivo_de_opus=opus.origen.recovery_fork_id
    ).first()
    if mismo_archivo is not None:
        presupuesto = mismo_archivo
    anterior = None if presupuesto is None else vigente_de(presupuesto)
    revision = Revision(
        opus=opus,
        presupuesto=presupuesto,
        nombre=presupuesto.nombre if presupuesto else (nombre.strip() or _recortado(opus)),
        numero=1 if anterior is None else anterior.numero + 1,
        mismo_archivo=mismo_archivo is not None,
        sin_salario_base=opus.sin_salario_base(),
        varios_salarios_base=opus.con_varios_salarios_base(),
    )
    volver_a_comparar(archivo, revision)
    # Las reglas del árbol (niveles, partidas), sobre el archivo convertido al árbol de una
    # versión: los renglones que el presupuesto ya publicó con su `Renglon`.
    publicados = (
        None
        if presupuesto is None
        else dict(Renglon.objects.filter(presupuesto=presupuesto).values_list("opus_id", "pk"))
    )
    arbol = versiones.arbol_del_archivo(opus, publicados)
    if revision.es_base:
        revision.niveles = arbol.niveles()
        revision.nivel_con_identicos = lotificacion.nivel_que_propone(revision.niveles)
    revision.errores += _errores_del_archivo(revision)
    repetido = Presupuesto.objects.filter(obra=obra, nombre=revision.nombre)
    if presupuesto is None and repetido.exists():
        revision.errores.append(
            f"Ya hay un presupuesto «{revision.nombre}» en la obra: elige otro nombre o "
            "publícalo como versión de ese presupuesto."
        )
    if anterior is not None:
        en_vigente = set(
            RenglonDeVersion.objects.filter(version=anterior).values_list(
                "renglon__opus_id", flat=True
            )
        )
        en_archivo = {r.id for r in opus.renglones}
        revision.nuevos = len(en_archivo - en_vigente)
        revision.retirados = len(en_vigente - en_archivo)
        revision.cambio_de_archivo = mismo_archivo is None
        revision.igual_a_la_vigente = ArchivoSubido.objects.filter(
            pk=anterior.archivo_id, sha256=archivo.sha256
        ).exists()
        if con_avisos:
            _lo_que_cambia(revision, arbol)
            _avisos_de_las_partidas(revision, arbol)
        else:
            revision.arbol_para_los_avisos = arbol
        coincidencia = len(en_archivo & en_vigente) / len(en_vigente)
        if revision.cambio_de_archivo and coincidencia < COINCIDENCIA_MINIMA:
            revision.errores.append(
                "El archivo viene de otro archivo de Opus y solo casa el "
                f"{coincidencia * 100:.0f} % de los renglones de «{presupuesto.nombre}» por su "
                "ID. Para heredar hace falta al menos la mitad; emparejar por ruta de claves "
                "todavía no está disponible."
            )
    return revision


def volver_a_comparar(archivo: ArchivoSubido, revision: Revision) -> None:
    """Pone en `revision`, que es de `archivo`, los conflictos de clave y las otras descripciones
    como están ahora, sin leer otra vez el archivo: otra obra del almacén pudo publicar, o entrar en
    él, desde que se revisó."""
    revision.conflictos, revision.otras_descripciones = _comparar_los_insumos(
        archivo.obra, revision.presupuesto, revision.opus
    )


def completar_los_avisos(revision: Revision) -> None:
    """Qué renglones cambian (`_lo_que_cambia`) y los avisos de las partidas
    (`_avisos_de_las_partidas`) de una revisión hecha sin ellos (`con_avisos=False`), sobre el
    árbol del archivo que ella guardó: no lo vuelve a leer. Sin versión anterior no hay avisos, y
    una revisión que ya los tiene no cambia."""
    if revision.arbol_para_los_avisos is None:
        return
    arbol, revision.arbol_para_los_avisos = revision.arbol_para_los_avisos, None
    _lo_que_cambia(revision, arbol)
    _avisos_de_las_partidas(revision, arbol)


def _lo_que_cambia(revision: Revision, arbol: versiones.Arbol) -> None:
    """Los renglones nuevos y los retirados respecto de la vigente, por su nombre, y cuántos
    conceptos de los que siguen cambian de cantidad o de precio."""
    presupuesto = revision.presupuesto
    revision.cambios = versiones.cambios_entre(
        versiones.arbol_de(vigente_de(presupuesto)), arbol, presupuesto.nivel_de_lotificacion
    )


def _avisos_de_las_partidas(revision: Revision, arbol: versiones.Arbol) -> None:
    """Lo que la revisión avisa de las partidas de control del presupuesto al publicar el árbol
    del archivo (`versiones.arbol_del_archivo`): la sucesión de la rama modelo y las secciones de
    partidas. Nada de eso impide publicar."""
    presupuesto = revision.presupuesto
    revision.sucesion = partidas.sucesion(presupuesto, arbol)
    que_vuelven = lotificacion.que_vuelven(presupuesto, arbol)
    al_publicar = partidas.pendientes_al_publicar(
        presupuesto, arbol, revision.sucesion, que_vuelven
    )
    revision.pendientes = al_publicar.lista
    revision.lote_de_la_rama = al_publicar.lote_de_la_rama
    # La sección de las que salen de la rama modelo nombra solo las que el archivo pasa a otro
    # lote: las que deja sin lote quedan pendientes (enmienda del 2026-11-11 al ADR 0011) y las
    # nombra `fuera_de_los_lotes`. El lote de después lo trae la de `pendientes`; la de
    # `fuera_de_la_rama_modelo`, el de hoy.
    sin_lote = {p.partida.pk for p in revision.pendientes if p.partida.lote_id is None}
    revision.fuera_de_la_rama_modelo = [
        p for p in partidas.fuera_de_la_rama_modelo(presupuesto, arbol) if p.pk not in sin_lote
    ]
    revision.con_otra_de_su_posicion = {
        p.pk for p in revision.fuera_de_la_rama_modelo if al_publicar.con_otra_de_su_posicion(p)
    }
    revision.conceptos_que_salen = partidas.conceptos_que_salen(presupuesto, arbol)
    revision.anidadas = partidas.anidadas(presupuesto, arbol)
    if revision.anidadas:
        revision.ya_anidadas = {(a.pk, c.pk) for a, c in vigente.anidadas(presupuesto)}
    # Antes que las secciones, que lo preguntan: cuáles no vuelven a anunciar.
    if revision.pendientes:
        revision.ya_pendientes = vigente.pendientes([p.partida for p in revision.pendientes])
    if revision.de_la_rama_sin_lote and _saldo_inicial_abierto is not None:
        revision.saldo_inicial_abierto = _saldo_inicial_abierto(presupuesto.obra)


@transaction.atomic
def publicar(
    quien,
    archivo: ArchivoSubido,
    *,
    presupuesto: Presupuesto | None = None,
    nombre: str = "",
    resoluciones: dict[str, str] | None = None,
    nivel_de_lotificacion: int | None = None,
    revision: Revision | None = None,
) -> Publicacion:
    """Publica el archivo como versión vigente; `PublicacionRechazada` si la revisión no lo
    permite. `resoluciones` da, por clave en conflicto, una de sus `opciones`: `"obra"` o
    `"archivo"` o, si choca con el almacén, solo la de conservar la suya (`"almacen:bulto"`).
    Devuelve la versión con lo que la réplica en los lotes nuevos no pudo hacer.

    `revision`: la de este archivo, `presupuesto` y `nombre` que el llamador ya hizo (la vista,
    con `con_avisos=False`), para no leer otra vez el archivo. Se usa si, con el presupuesto ya
    bloqueado, el número de versión sigue siendo el suyo; si otra publicación ganó mientras
    tanto, se revisa otra vez contra la nueva vigente. Los conflictos de clave se comparan
    siempre otra vez, con el almacén de la obra ya tomado: otra publicación pudo cambiar o dar de
    alta el insumo. Si aparece uno sin resolver, se rechaza. No se modifica.

    `nivel_de_lotificacion` se elige solo en la versión base (None: sin lotes); las siguientes
    heredan el del presupuesto y crean lotes para los agrupadores nuevos de ese nivel. Para
    cambiarlo después está `lotificacion.cambiar_nivel`.
    """
    if revision is None:
        revision = revisar(archivo, presupuesto, nombre, con_avisos=False)
    if revision.presupuesto is not None:
        # Dos publicaciones del mismo presupuesto se forman en fila: el número de versión (y lo
        # que se hereda de la vigente) se toma con el presupuesto bloqueado. Si otra publicó
        # mientras tanto, se vuelve a revisar contra la nueva vigente.
        bloqueado = Presupuesto.objects.select_for_update(of=("self",)).get(
            pk=revision.presupuesto.pk
        )
        anterior = vigente_de(bloqueado)
        if revision.numero != (1 if anterior is None else anterior.numero + 1):
            revision = revisar(archivo, bloqueado, nombre, con_avisos=False)
        # Desde aquí, el presupuesto como quedó al bloquearlo (su rama modelo y su nivel de
        # lotificación), no como estaba al revisar: control de obra pudo elegir mientras tanto. En
        # una copia: la revisión del llamador se queda con el suyo.
        revision = replace(revision, presupuesto=bloqueado)
    # Después del presupuesto y antes de escribir los insumos (ADR 0010), comparta o no: así tampoco
    # la conectan a otro almacén mientras se publica. Y siempre se vuelve a comparar: otro
    # presupuesto de la obra también pudo publicarse desde que se revisó.
    if _entre_obras is not None:
        unidades = {recurso.clave: recurso.unidad for recurso in revision.opus.hojas_por_clave()}
        _entre_obras.bloquear(archivo.obra, unidades)
        revision = replace(revision)
        volver_a_comparar(archivo, revision)
    resoluciones = resoluciones or {}
    errores = list(revision.errores)
    sin_resolver: dict[str, list[str]] = {}
    for c in revision.conflictos:
        if resoluciones.get(c.clave) not in c.opciones:
            sin_resolver.setdefault(c.que_se_decide, []).append(c.clave)
    errores += [
        f"Falta decidir la {que} de: {', '.join(claves)}." for que, claves in sin_resolver.items()
    ]
    errores += _errores_de_nivel(revision, nivel_de_lotificacion)
    if errores:
        raise PublicacionRechazada(" ".join(errores))
    resoluciones = {c.clave: resoluciones[c.clave] for c in revision.conflictos}
    opus = revision.opus
    presupuesto = revision.presupuesto
    if presupuesto is None:
        presupuesto = Presupuesto.objects.create(
            obra=archivo.obra,
            nombre=revision.nombre,
            archivo_de_opus=opus.origen.recovery_fork_id,
            familia_de_opus=opus.origen.family_guid,
            nivel_de_lotificacion=nivel_de_lotificacion,
        )
    elif revision.cambio_de_archivo:
        presupuesto.archivo_de_opus = opus.origen.recovery_fork_id
        presupuesto.familia_de_opus = opus.origen.family_guid
        presupuesto.save(update_fields=["archivo_de_opus", "familia_de_opus"])
    version = Version.objects.create(
        presupuesto=presupuesto,
        numero=revision.numero,
        archivo=archivo,
        origen=asdict(opus.origen),
        cambio_de_archivo=revision.cambio_de_archivo,
        resoluciones=resoluciones,
        publicada_por=quien,
    )
    # Con el almacén, la unidad puede no ser la de la obra; en los demás conflictos, conservar deja
    # el insumo como está.
    conservadas = {
        c.clave: c.unidad_al_conservar if c.con_el_almacen else None
        for c in revision.conflictos
        if resoluciones[c.clave] != TOMAR_LA_DEL_ARCHIVO
    }
    explosiones = _escribir_explosion(version, opus, conservadas)
    _escribir_renglones(version, opus, explosiones)
    # El árbol de la versión nueva, una sola vez: para sus lotes y para las partidas.
    arbol = versiones.arbol_de(version)
    # Con la versión que se va, como en la revisión, y antes de crear los lotes nuevos, que en ella
    # contarían como retirados: decide quién sucede a la rama.
    de_la_que_se_va = partidas.posiciones_de_la_rama(presupuesto)
    # Los lotes retirados que la versión trae de vuelta, también con la que se va y antes de crear
    # los nuevos: después, los nuevos contarían como retirados y los que vuelven ya no.
    que_vuelven = lotificacion.que_vuelven(presupuesto, arbol)
    lotes_nuevos = lotificacion.lotificar(arbol, presupuesto.nivel_de_lotificacion)
    presupuesto.vigente = version
    presupuesto.save(update_fields=["vigente"])
    replica = partidas.al_publicar(
        quien, presupuesto, arbol, lotes_nuevos, de_la_que_se_va, que_vuelven
    )
    con_excepcion = viviendas.al_publicar(presupuesto, lotes_nuevos, que_vuelven)
    transaction.on_commit(_actualizar_las_estadisticas)
    # Después de las estadísticas: sus cuentas leen todas las partidas de la versión nueva.
    transaction.on_commit(partial(_avisar_a_control_de_obra, version, quien))
    return Publicacion(version, replica, con_excepcion)


_bitacora = logging.getLogger(__name__)
_TABLA_DE_RENGLONES = RenglonDeVersion._meta.db_table


def _actualizar_las_estadisticas() -> None:
    """Pone al día las estadísticas de Postgres de los renglones de versión (`ANALYZE`), ya
    guardada la publicación. Sin ellas, Postgres estima ~1 renglón para la versión nueva y la
    consulta de las partidas vigentes recorre todos sus renglones por cada partida hasta que el
    autovacuum analiza la tabla (spec #544).

    La publicación ya quedó: de aquí no sale ninguna excepción, sea o no de la base; solo se avisa
    en la bitácora. También si Postgres no falla y solo avisa: sin permiso sobre la tabla responde
    con un WARNING («permission denied to analyze…, skipping it») y se la salta."""
    try:
        # En producción esto corre en autocommit y el `atomic` solo envuelve una sentencia. Va por
        # quien publique dentro de una transacción que sigue abierta al correr el `on_commit` (las
        # pruebas, que lo corren dentro de la suya): sin el punto de guardado, un `ANALYZE` que
        # falla la dejaría abortada.
        with transaction.atomic(), connection.cursor() as cursor, _avisos_de_postgres():
            cursor.execute(f"ANALYZE {connection.ops.quote_name(_TABLA_DE_RENGLONES)}")
    except Exception:
        _bitacora.warning(
            "No se actualizaron las estadísticas de %s al publicar",
            _TABLA_DE_RENGLONES,
            exc_info=True,
        )


def _avisar_a_control_de_obra(version: Version, quien) -> None:
    """Avisa a quienes eligen las partidas de control lo que la versión, ya guardada y vigente,
    les deja (`presupuesto.avisos`). Como las estadísticas: la publicación ya quedó, así que de
    aquí no sale ninguna excepción; se anota en la bitácora y nadie recibe el aviso a medias."""
    try:
        with transaction.atomic():
            avisos.al_publicar(version, quien)
    except Exception:
        _bitacora.warning(
            "No se avisó a control de obra de la versión %s de %s al publicar",
            version.numero,
            version.presupuesto,
            exc_info=True,
        )


@contextmanager
def _avisos_de_postgres() -> Iterator[None]:
    """Mientras dura, lo que Postgres avise por la conexión (sus NOTICE y WARNING, que no son
    errores y, sin quien los escuche, se pierden) queda en la bitácora como WARNING. Con la
    conexión ya abierta: dentro de un `connection.cursor()`."""

    def avisar(aviso) -> None:
        _bitacora.warning(
            "Postgres avisó al actualizar las estadísticas de %s: %s: %s",
            _TABLA_DE_RENGLONES,
            aviso.severity_nonlocalized,
            aviso.message_primary,
        )

    conexion = connection.connection
    conexion.add_notice_handler(avisar)
    try:
        yield
    finally:
        conexion.remove_notice_handler(avisar)


_LARGO_DEL_NOMBRE = Presupuesto._meta.get_field("nombre").max_length


def _recortado(opus: PresupuestoOpus) -> str:
    """El nombre del proyecto de Opus como nombre del presupuesto, recortado si no cabe. El
    original se conserva completo en el origen de la versión."""
    nombre = opus.origen.proyecto
    if len(nombre) <= _LARGO_DEL_NOMBRE:
        return nombre
    return nombre[: _LARGO_DEL_NOMBRE - 1].rstrip() + "…"


def _errores_del_archivo(revision: Revision) -> list[str]:
    """Lo que el archivo trae y la app no puede guardar: un nombre de presupuesto que no cabe y
    dos insumos hoja con la misma clave y distinta descripción o unidad (un insumo es uno solo
    por clave en la obra). Si son idénticos, se publican como un solo insumo."""
    errores = []
    if revision.presupuesto is None and len(revision.nombre) > _LARGO_DEL_NOMBRE:
        errores.append(
            f"El nombre del presupuesto tiene {len(revision.nombre)} caracteres y admite hasta "
            f"{_LARGO_DEL_NOMBRE} caracteres: elige uno más corto."
        )
    por_clave: dict[str, list[Recurso]] = {}
    for recurso in revision.opus.hojas():
        por_clave.setdefault(recurso.clave, []).append(recurso)
    for clave, recursos in por_clave.items():
        if len({(r.descripcion, r.unidad) for r in recursos}) > 1:
            descripciones = " y ".join(f"«{r.descripcion}» ({r.unidad})" for r in recursos)
            errores.append(
                f"El archivo trae {len(recursos)} insumos distintos con la clave «{clave}» "
                f"({descripciones}). En la obra un insumo es uno solo por clave: corrige la "
                "clave en Opus y vuelve a generar el archivo."
            )
    return errores


def _errores_de_nivel(revision: Revision, nivel: int | None) -> list[str]:
    if nivel is None:
        return []
    if not revision.es_base:
        if nivel == revision.presupuesto.nivel_de_lotificacion:
            return []
        return [
            "El nivel de lotificación solo se elige al publicar la versión base; para "
            "cambiarlo, usa «Cambiar nivel de lotificación» del presupuesto."
        ]
    if nivel not in {n.nivel for n in revision.niveles}:
        return [f"El árbol no tiene agrupadores en el nivel {nivel}."]
    return []


def _comparar_los_insumos(
    obra, presupuesto, opus: PresupuestoOpus
) -> tuple[list[ConflictoDeInsumo], list[OtraDescripcion]]:
    """Las claves del archivo que chocan: dentro de la obra (`_conflictos_en_la_obra`) o con las
    demás obras de su almacén. Si chocan con las dos, manda el almacén y sale un solo conflicto. Y
    las que en esas obras tienen otra descripción."""
    en_la_obra, insumos = _conflictos_en_la_obra(obra, presupuesto, opus)
    if _entre_obras is None:
        return list(en_la_obra.values()), []
    recursos = opus.hojas_por_clave()
    candidatos = [_como_quedaria(obra, recurso) for recurso in recursos]
    # Y como quedarían las que chocan en la obra si se conserva la suya: tampoco puede ser otra que
    # la del almacén (una clave que no se almacenaba y que el archivo pasa a material).
    candidatos += [
        _como_quedaria(obra, recurso, unidad=insumos[recurso.clave].unidad)
        for recurso in recursos
        if recurso.clave in en_la_obra
    ]
    choques = {choque.clave: choque for choque in _entre_obras.choques(obra, candidatos)}
    conflictos = _con_los_del_almacen(recursos, en_la_obra, insumos, choques)
    return conflictos, _otras_descripciones(obra, recursos, conflictos, choques)


def _con_los_del_almacen(
    recursos: list[Recurso],
    en_la_obra: dict[str, ConflictoDeInsumo],
    insumos: dict[str, Insumo],
    choques: dict[str, ChoqueEntreObras],
) -> list[ConflictoDeInsumo]:
    """Los conflictos `en_la_obra` y los de las claves que llegarían en otra unidad que la del
    almacén (`choques`), en el orden del archivo; de una que está en los dos, solo el del
    almacén."""
    conflictos = []
    for recurso in recursos:
        conflicto, choque = en_la_obra.get(recurso.clave), choques.get(recurso.clave)
        if choque is not None and choque.unidad is not None:
            conflicto = replace(
                conflicto
                or ConflictoDeInsumo(
                    clave=recurso.clave,
                    insumo=insumos.get(recurso.clave),
                    unidad=recurso.unidad,
                    descripcion=recurso.descripcion,
                    costo=recurso.costo,
                    presupuestos=[],
                ),
                unidad_del_almacen=choque.unidad,
                de_otras_obras=choque.en_otra_unidad,
            )
        if conflicto is not None:
            conflictos.append(conflicto)
    return conflictos


def _otras_descripciones(
    obra,
    recursos: list[Recurso],
    conflictos: list[ConflictoDeInsumo],
    choques: dict[str, ChoqueEntreObras],
) -> list[OtraDescripcion]:
    """Las claves que quedarían con otra descripción que en las demás obras del almacén, en el orden
    del archivo. La que conserva la descripción de la obra, que no es la del archivo, se vuelve a
    comparar con esa y se avisa con ella; las demás, como vienen (`choques`)."""
    conservan = {
        c.clave: c
        for c in conflictos
        if c.con_el_almacen and c.descripcion_al_conservar != c.descripcion
    }
    if conservan:
        quedarian = [
            _como_quedaria(
                obra,
                recurso,
                unidad=conservan[recurso.clave].unidad_al_conservar,
                descripcion=conservan[recurso.clave].descripcion_al_conservar,
            )
            for recurso in recursos
            if recurso.clave in conservan
        ]
        al_conservar = {choque.clave: choque for choque in _entre_obras.choques(obra, quedarian)}
        choques = {c: choque for c, choque in choques.items() if c not in conservan} | al_conservar
    quedan = {clave: c.descripcion_al_conservar for clave, c in conservan.items()}
    return [
        OtraDescripcion(r.clave, quedan.get(r.clave, r.descripcion), choque.con_otra_descripcion)
        for r in recursos
        if (choque := choques.get(r.clave)) and choque.con_otra_descripcion
    ]


def _conflictos_en_la_obra(
    obra, presupuesto, opus: PresupuestoOpus
) -> tuple[dict[str, ConflictoDeInsumo], dict[str, Insumo]]:
    """Claves del archivo con otra unidad o descripción en otro presupuesto vigente de la obra,
    o con otra unidad que un insumo de la obra con historia, en el orden del archivo; y los insumos
    de la obra con las claves del archivo. Los dos, por clave.

    Dentro del mismo presupuesto, un cambio de unidad o descripción es una modificación en Opus,
    salvo el de unidad de un insumo con historia.
    """
    otros = Presupuesto.objects.filter(obra=obra, vigente__isnull=False)
    if presupuesto is not None:
        otros = otros.exclude(pk=presupuesto.pk)
    usos: dict[int, set[str]] = {}
    for insumo_id, nombre in InsumoPorUnidad.objects.filter(
        explosion__version__in=otros.values("vigente")
    ).values_list("insumo_id", "explosion__version__presupuesto__nombre"):
        usos.setdefault(insumo_id, set()).add(nombre)
    hojas = opus.hojas()
    en_la_obra = {
        i.clave: i for i in Insumo.objects.filter(obra=obra, clave__in={r.clave for r in hojas})
    }
    otra_unidad = {
        i: r.unidad
        for r in hojas
        if (i := en_la_obra.get(r.clave)) and not unidad_de_opus.misma(i.unidad, r.unidad)
    }
    historia = _usos_de_insumos.de(Insumo.objects.filter(pk__in=[i.pk for i in otra_unidad]))
    dejan_de_aplicar = (
        _unidades_de_compra(otra_unidad) if _unidades_de_compra is not None and otra_unidad else {}
    )
    conflictos = {}
    for recurso in opus.hojas_por_clave():
        insumo = en_la_obra.get(recurso.clave)
        if insumo is None:
            continue
        en_otros = insumo.pk in usos and (insumo.unidad, insumo.descripcion) != (
            recurso.unidad,
            recurso.descripcion,
        )
        if en_otros or insumo in historia:
            conflictos[recurso.clave] = ConflictoDeInsumo(
                clave=recurso.clave,
                insumo=insumo,
                unidad=recurso.unidad,
                descripcion=recurso.descripcion,
                costo=recurso.costo,
                presupuestos=sorted(usos.get(insumo.pk, ())),
                usos=historia.get(insumo, []),
                unidades_de_compra=dejan_de_aplicar.get(insumo.pk, []),
            )
    return conflictos, en_la_obra


def _escribir_explosion(
    version: Version, opus: PresupuestoOpus, conservadas: dict[str, str | None]
) -> dict[int, ExplosionPorUnidad]:
    """La explosión por unidad de cada concepto, apuntando a los insumos de la obra, y el salario
    base y el FSR de su mano de obra en esta versión."""
    insumos = _insumos_de_la_obra(version.presupuesto.obra, opus, conservadas)
    SalarioDeVersion.objects.bulk_create(
        SalarioDeVersion(
            version=version,
            insumo=insumos[recurso.clave],
            salario_base=recurso.salario_base,
            fsr=recurso.fsr,
        )
        for recurso in opus.hojas_por_clave()
        if recurso.tiene_salario
    )
    explosiones = ExplosionPorUnidad.objects.bulk_create(
        ExplosionPorUnidad(version=version, recurso_id=rid) for rid in opus.explosion_por_unidad
    )
    por_recurso = {e.recurso_id: e for e in explosiones}
    InsumoPorUnidad.objects.bulk_create(
        InsumoPorUnidad(
            explosion=por_recurso[rid],
            insumo=insumos[opus.recursos[linea.recurso_id].clave],
            cantidad=linea.cantidad,
            importe=linea.importe,
        )
        for rid, lineas in opus.explosion_por_unidad.items()
        for linea in lineas
    )
    return por_recurso


_CAMPOS_DE_INSUMO = ("descripcion", "unidad", "tipo", "naturaleza", "costo")


def _como_quedaria(obra, recurso: Recurso, **conserva: str) -> Insumo:
    """El insumo de la obra como lo trae el archivo, sin guardar; con lo que `conserva` (`unidad`,
    `descripcion`) en lugar de lo del archivo."""
    datos = {campo: getattr(recurso, campo) for campo in _CAMPOS_DE_INSUMO}
    return Insumo(obra=obra, clave=recurso.clave, **datos | conserva)


def _insumos_de_la_obra(
    obra, opus: PresupuestoOpus, conservadas: dict[str, str | None]
) -> dict[str, Insumo]:
    """Los insumos hoja del archivo como insumos de la obra (únicos por clave): crea los que
    faltan y pone en los demás lo que trae el archivo, salvo la descripción y la unidad de los que
    el administrador decidió conservar (`conservadas`, {clave: la unidad del almacén, o None si se
    queda la que tenga la obra}). Si uno de esos es nuevo en la obra (se conserva la unidad del
    almacén), lleva la descripción del archivo."""
    existentes = {i.clave: i for i in Insumo.objects.filter(obra=obra)}
    nuevos, cambiados = [], []
    for recurso in opus.hojas_por_clave():
        datos = {campo: getattr(recurso, campo) for campo in _CAMPOS_DE_INSUMO}
        insumo = existentes.get(recurso.clave)
        conservada = conservadas.get(recurso.clave)
        if conservada is not None:
            datos["unidad"] = conservada
        if insumo is None:
            nuevos.append(Insumo(obra=obra, clave=recurso.clave, **datos))
            continue
        if recurso.clave in conservadas:
            del datos["descripcion"]
            if conservada is None:
                del datos["unidad"]
        if any(getattr(insumo, campo) != valor for campo, valor in datos.items()):
            for campo, valor in datos.items():
                setattr(insumo, campo, valor)
            cambiados.append(insumo)
    Insumo.objects.bulk_update(cambiados, _CAMPOS_DE_INSUMO)
    for insumo in Insumo.objects.bulk_create(nuevos):
        existentes[insumo.clave] = insumo
    return existentes


def _escribir_renglones(
    version: Version, opus: PresupuestoOpus, explosiones: dict[int, ExplosionPorUnidad]
) -> None:
    presupuesto = version.presupuesto
    anteriores = set(
        RenglonDeVersion.objects.filter(
            version__presupuesto=presupuesto, version__numero=version.numero - 1
        ).values_list("renglon__opus_id", flat=True)
    )
    estables = {r.opus_id: r for r in Renglon.objects.filter(presupuesto=presupuesto)}
    # Los nuevos, por profundidad (el archivo viene en preorden): al crear cada uno, el renglón
    # del que cuelga ya tiene pk. Crearlos todos de una vez sin padre y ponérselo después
    # (`bulk_update`) son 2 consultas en vez de una por profundidad, pero con el tamaño de
    # Arboleda (8 500 renglones) tarda unas 20 veces más: el UPDATE lleva un CASE por renglón.
    profundidad: dict[int, int] = {}
    faltan: dict[int, list] = {}
    for r in opus.renglones:
        profundidad[r.id] = 0 if r.padre_id is None else profundidad[r.padre_id] + 1
        if r.id not in estables:
            faltan.setdefault(profundidad[r.id], []).append(r)
    for _, nuevos in sorted(faltan.items()):
        creados = Renglon.objects.bulk_create(
            Renglon(
                presupuesto=presupuesto,
                opus_id=r.id,
                tipo=r.tipo,
                nivel=r.nivel,
                clave=r.clave or "",
                descripcion=r.descripcion,
                padre=None if r.padre_id is None else estables[r.padre_id],
            )
            for r in nuevos
        )
        for creado in creados:
            estables[creado.opus_id] = creado
    # Cada renglón toma los datos de esta versión, también el agrupador del que cuelga: solo
    # cambian los que ya estaban (los nuevos se acaban de crear con ellos).
    cambiados = []
    for r in opus.renglones:
        estable = estables[r.id]
        datos = {
            "tipo": r.tipo,
            "nivel": r.nivel,
            "clave": r.clave or "",
            "descripcion": r.descripcion,
            "padre_id": None if r.padre_id is None else estables[r.padre_id].pk,
        }
        if any(getattr(estable, k) != v for k, v in datos.items()):
            for campo, valor in datos.items():
                setattr(estable, campo, valor)
            cambiados.append(estable)
    Renglon.objects.bulk_update(cambiados, ["tipo", "nivel", "clave", "descripcion", "padre"])
    fines = _fines(opus)
    RenglonDeVersion.objects.bulk_create(
        RenglonDeVersion(
            version=version,
            renglon=estables[r.id],
            padre=None if r.padre_id is None else estables[r.padre_id],
            orden=orden,
            fin=fines[r.id],
            indice=r.indice,
            nivel=r.nivel,
            tipo=r.tipo,
            clave=r.clave or "",
            descripcion=r.descripcion,
            unidad=r.unidad or "",
            explosion=explosiones.get(r.recurso_id) if r.tipo == "concepto" else None,
            cantidad=r.cantidad,
            precio_unitario=r.precio_unitario,
            total=r.total,
            nuevo=version.numero > 1 and r.id not in anteriores,
        )
        for orden, r in enumerate(opus.renglones)
    )


def _fines(opus: PresupuestoOpus) -> dict[int, int]:
    """Para cada renglón, el orden (preorden) de su último descendiente."""
    fines: dict[int, int] = {}
    abiertos: list[int] = []  # cadena de ancestros del renglón actual
    for orden, renglon in enumerate(opus.renglones):
        while abiertos and abiertos[-1] != renglon.padre_id:
            abiertos.pop()
        for ancestro in abiertos:
            fines[ancestro] = orden
        fines[renglon.id] = orden
        abiertos.append(renglon.id)
    return fines
