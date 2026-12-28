"""Partidas de control de un presupuesto: las elige control de obra sobre la versión vigente.

    elegir(quien, presupuesto, renglones, etiquetas=None, nombres=None, lectura=None) -> Eleccion:
                                          crea partidas (y sus réplicas) con su etiqueta de
                                          ubicación y su nombre corto
    juntar(quien, presupuesto, conceptos, nombre_corto, etiqueta=None) -> Eleccion:
                                          una partida de varios conceptos de un agrupador (y sus
                                          réplicas, con los conceptos que casan)
    cambiar_conceptos(quien, partida, conceptos) -> ConceptosCambiados: los de una partida de
                                          varios conceptos (y sus réplicas, con los que casan)
    elegir_los_conceptos_sin_partida(quien, presupuesto, lote=None) -> Eleccion: de una vez,
                                          los conceptos sin partida de la rama modelo (o de todo
                                          el árbol, sin lotes)
    etiquetar(quien, presupuesto, etiquetas, lectura=None) -> cambia la etiqueta en la rama
                                          modelo (y réplicas)
    nombrar(quien, presupuesto, nombres, lectura=None) -> cambia o borra el nombre corto en la
                                          rama modelo (y réplicas); el de una de varios
                                          conceptos no se borra
    lectura_para_guardar(presupuesto, con_el_arbol=False) -> Lectura: bloquea el presupuesto y
                                          lee sus partidas una vez, para que quién manda,
                                          `etiquetar`, `nombrar` y, con el árbol, `elegir` la
                                          compartan; la pantalla también la usa para leer, con el
                                          candado, los niveles de un prototipo antes de quitar,
                                          juntar, elegir de una vez o cambiar conceptos
    nivel_propuesto(nombre)               -> el nivel del edificio que dice un nombre de Opus
    Lectura(presupuesto, con_el_arbol=True) -> lo que la pantalla lee una vez por petición y
                                          comparte entre `pendientes`, `rama` y sus etiquetas
    pendientes(presupuesto, lectura=None) -> Pendientes: lo que control de obra tiene que revisar
    conceptos_sin_partida(presupuesto)    -> [ConceptoSinPartida]: lo primero de `pendientes`,
                                          cada uno con su lote y su agrupador
    sin_partida_por_lote(presupuesto, sin_porcentaje=False) -> [LoteSinPartida]:
                                          esos conceptos por lote y, dentro, por agrupador,
                                          cada agrupador con el enlace a su fila en la rama y
                                          su importe (sin `(%)mo` con `sin_porcentaje`)
    marcas(presupuesto, arbol, renglon)   -> {id del Renglon: Marca}: del renglón y sus hijos,
                                          si es partida, de cuál cuelga o si está sin partida
                                          (versión vigente)
    rama(presupuesto, lote=None, para_editar=False, lectura=None) -> Rama: los agrupadores de
                                          un lote, cada uno con sus conceptos y sus partidas
                                          de varios conceptos, y si se pueden elegir; con
                                          `para_editar`, por qué no se quita o no se cambia
                                          cada partida (`Impedimentos`)
    al_publicar(quien, presupuesto, arbol, lotes, de_la_que_se_va, que_vuelven)
                                          -> ReplicaAlPublicar: desliga los conceptos que salen
                                          de su agrupador, decide quién sucede a la rama modelo,
                                          el lote de cada partida en la versión nueva y la rama
                                          modelo en los lotes nuevos y en los que vuelven
    sucesion(presupuesto, arbol)          -> Sucesion | None: si el archivo retira la rama
                                          modelo, qué lote la sucede
    posiciones_de_la_rama(presupuesto)    -> {clave}: las que hoy se editan en la rama modelo
    fuera_de_la_rama_modelo(presupuesto, arbol) -> las que el archivo saca de la rama modelo
    pendientes_al_publicar(presupuesto, arbol, cambio, que_vuelven) -> PendientesAlPublicar:
                                          las que quedarán pendientes al publicarlo (con la sucesión
                                          `cambio`), con la regla de «Por revisar», cada una con su
                                          lote de hoy, el de después y su causa, y si la posición
                                          de una partida tendrá otra vigente
    anidadas(presupuesto, arbol)          -> [Anidada]: las que el archivo deja dentro de otra
    conceptos_que_salen(presupuesto, arbol) -> [ConceptosQueSalen]: los conceptos que el archivo
                                          saca de cada partida de varios conceptos, y las que
                                          deja sin ninguno, con los que ya no trae
    quitar(quien, partida)                -> la quita (con sus réplicas); rechazado si tiene usos
    usos(presupuesto)                     -> {PartidaDeControl: ["requisiciones", …]}
    registrar_usos_de_partidas(nombre, fuente) -> otra app declara qué partidas usa
    registrar_ligas_de_posicion(nombre, fuente) -> otra app declara qué posiciones liga

Las partidas se leen con `presupuesto.vigente.partidas(presupuesto)`.

Las reglas del árbol (qué partida queda dentro de otra, el lote de un renglón, qué partida de la
rama modelo cambia de lote) viven una sola vez en `versiones.Arbol`; aquí se aplican al árbol
de la versión vigente al elegir y al replicar y, en la revisión antes de publicar, al del archivo
(`versiones.arbol_del_archivo`). Lo vigila `tests/test_las_reglas_del_arbol_viven_en_arbol.py`.
Qué quedó pendiente en la vigente (`pendientes`) lo decide `vigente.estado_de_las_partidas` sin
armar el árbol: con el lote guardado en cada partida, que la publicación recalcula con el árbol,
y con `Arbol.anidadas_por_su_lugar`.

**Rama modelo.** En un presupuesto con lotes, control de obra elige una sola vez sobre la rama de
un lote (la rama modelo: la del primer lote en que elige) y la app replica cada partida en los
demás lotes por su **posición relativa**: el camino desde el lote hasta el agrupador (o el
concepto), cada paso como (tipo, descripción, cuántos hermanos anteriores son del mismo tipo y se
llaman igual), así que un concepto casa con un concepto y un agrupador con un agrupador. Lo
que no casa en un lote (no hay renglón en esa posición, o chocaría con otra partida) queda sin
partida solo en ese lote.

**Qué manda.** Qué lote es hoy la rama modelo y qué partida manda en cada posición (la que se
edita y se replica) se le pregunta a `vigente.rama_modelo`, no a `partida.modelo_id`, que solo
dice de qué posición es una partida. Una réplica lleva como modelo la clave de su posición
(`vigente.clave_de_posicion`), la partida con que nació aunque esté retirada, no la partida de la
que se replicó.

**Sucesión** (enmienda del 2026-11-03 al ADR 0011). La rama modelo nunca queda retirada: si una
versión retira su lote, al publicar la sucede el lote vigente con más réplicas (`_sucesion`), y en
cada posición la partida de ese lote pasa a ser la que manda. Sin réplicas en ningún lote vigente,
queda sin lote: es el próximo en que se elija. La revisión antes de publicar lo avisa con la
misma regla (`sucesion`), sin bloquear, y quien publica lo ve también después.

**Posición sin partida en la rama modelo.** Si la rama modelo no tiene partida en una posición (en
el sucesor no casó o se quitó, o la versión la retiró o sacó ahí sola), la posición se edita en su
réplica del primer lote del árbol que la tenga (`RamaModelo.en_otro_lote`). Esa no se replica: en
un lote nuevo, los renglones de esa posición quedan sin partida. `Pendientes.sin_partida_en_la_rama`
la señala con la liga a su fila; es solo un aviso, y su avance se sigue capturando. Sus etiquetas
cuentan en los niveles del prototipo (`vigente.etiquetas`).

**La rama modelo dentro de otro lote.** Si una versión mete el lote de la rama modelo en otro lote,
o lo deja fuera de los lotes, sus partidas siguen vigentes ahí y quedan pendientes: en otro lote,
entre las que salieron de la rama modelo (`Pendientes.fuera_de_la_rama_modelo`); sin lote, en la
lista de las de la rama modelo fuera de los lotes si siguen mandando en su posición
(`Pendientes.de_la_rama_sin_lote`) y, si manda otra, entre las que quedaron fuera de los lotes.
Si el lote que las recibe es el sucesor, ahí manda la réplica que ya tenía: comparten lote con ella
(`Pendientes.comparten_lote`) o, donde el sucesor no tiene otra de su posición, llegaron con su lote
a otro (`Pendientes.llegaron_con_su_lote`). Las de un lote de réplicas que una versión mete en otro
lote, igual; las que quedan sin lote, entre las que quedaron fuera de los lotes. Se reconocen
porque cuelgan de un lote retirado que sigue en la versión. No cuentan para elegir al sucesor.
Quitar una quita solo esa: si es la clave de su posición, la clave pasa a la que manda ahí
(`_borrar`).

**Fuera de los lotes** (enmienda del 2026-11-11 al ADR 0011). La partida que una versión deja
fuera de los lotes, arriba del nivel de lotificación (`PartidaDeControl.fuera_de_los_lotes`),
queda pendiente, sea de la rama modelo o réplica. La de la rama modelo que manda en su posición va
en su propia lista, sin «Quitar», porque quitarla se llevaría su posición de todos los lotes: se
resuelve con otra versión que la regrese a su lote (`Pendientes.de_la_rama_sin_lote`). Las demás,
también la clave que ya no manda, aparte, y quitar una quita solo esa
(`Pendientes.fuera_de_los_lotes`). La revisión antes de publicar las nombra igual, todas entre las
que quedan fuera de los lotes (de `pendientes_al_publicar`, las que quedarán fuera de los lotes,
cada una con su lote de hoy o, sin él, «Fuera de los lotes», como aquí), en dos partes por su
causa: la de la rama modelo que mandará, también la clave retirada que el archivo trae de vuelta
arriba de los lotes, y avisa si la obra tiene abierto su saldo inicial de avance, que no se cerrará
hasta otra versión; y las demás. Deja de estar pendiente cuando control de obra la quita o una
versión la regresa a un lote.

**Dos de una posición en un mismo lote.** Si una versión saca sola una partida del sucesor a un
lote que ya tiene la suya, las dos llevan la misma clave y ningún dato dice cuál llegó: quedan
pendientes las dos (`RamaModelo.de_mas`, `Pendientes.comparten_lote`), como las de una partida
dentro de otra, y quitar una quita solo esa. La clave que una versión saca sola de su lote sí se
reconoce: queda pendiente ella, entre las que salieron de la rama modelo; si otra de su posición
entra al lote de la rama modelo, o ella entra a él, comparte lote con esa.

**El lote que vuelve** (enmienda del 2026-11-04 al ADR 0011). Si otra versión trae de vuelta con
los mismos ID el lote que la rama modelo dejó, la rama se queda en el sucesor y sus partidas, claves
de su posición, quedan como réplicas (`RamaModelo.clave_como_replica`): sin pendientes, al publicar
toman la etiqueta y el nombre corto de la que manda y después reciben lo que se edite ahí. Una
posición sin partida en el sucesor es el límite: su clave manda, ningún dato la distingue de una
que se movió y sigue pendiente. Cualquier lote que vuelve recibe al publicar las partidas de la rama
modelo que no tiene, las que se eligieron mientras no estaba (`_replicas_en_lotes`); las que ya
tenía siguen siendo las suyas.

**Conceptos** (ADR 0018). Una partida puede ser un agrupador o un concepto: el de un muro con
cimbra, malla y concreto puede partirse en tres. Las reglas son las mismas; la etiqueta que se
propone para un concepto es la de su agrupador, y los mensajes lo nombran con él («MURO N1 ›
Malla»).
Elegir en otro lote crea la partida solo ahí. En un presupuesto sin lotes se elige sobre el árbol
completo y no hay réplica.

**Varios conceptos** (ADR 0020). Control de obra junta varios conceptos de un mismo agrupador en
una partida (`juntar`), con un nombre corto obligatorio («CIMENTACION EDIFICIO › Contraligas»):
lleva el lote del agrupador y su etiqueta propuesta. Se replica como las demás, por la posición
de cada concepto: la réplica lleva los que casan en su lote, y solo no casa donde no casa
ninguno. Uno que casa pero en ese lote ya es de otra partida no va en la réplica, y se avisa
(`ConceptoYaOcupado`), al juntar, al cambiar sus conceptos y en un lote nuevo. Juntar conceptos
que ya son partidas las sustituye, con sus réplicas, mientras ninguna tenga nada cargado. Sus
conceptos se cambian en la rama modelo con las mismas reglas, mientras ni ella ni sus réplicas
tengan nada cargado (`cambiar_conceptos`): cada réplica se recalcula por posición, la que se
queda sin ninguno se quita y el lote sin réplica donde ahora casa alguno recibe la suya. Una
versión nueva no le agrega conceptos: uno
nuevo debajo de su agrupador queda sin partida, pendiente. Uno que la versión retira sigue en
ella y no cuenta mientras no vuelva debajo de su agrupador; uno que mueve a otro agrupador, o que
deja de ser concepto, se desliga al publicar (`al_publicar`, la regla es
`Arbol.fuera_de_su_agrupador`) y queda donde caiga. Sin conceptos en la vigente es una partida
retirada. La revisión antes de publicar lo avisa (`conceptos_que_salen`). Un lote nuevo recibe
su réplica con los conceptos que casan. Su lote es el de su agrupador: cambia de lote con él,
como cualquier partida. Dentro de una partida que es agrupador queda anidada, y sus conceptos
cuentan solo en ella.

**Cambio de lote.** Una versión nueva puede mover un agrupador de un lote a otro sin cambiarle el
ID. Al publicarla se recalcula el lote de cada partida (`al_publicar`): lo que se cargue
desde entonces va al lote vigente, y lo ya cargado conserva el suyo (cada cargo guarda su lote).
Una partida de la rama modelo que sale de su lote deja de replicarse en los lotes nuevos. Queda
pendiente si tiene réplicas (`Pendientes.fuera_de_la_rama_modelo`) o si queda fuera de los lotes;
sin réplicas y en otro lote, queda como una elegida en su lote nuevo, y la del sucesor cuya
posición tiene partidas en otros lotes deja su posición sin partida en la rama modelo. La revisión
antes de publicar ya las avisa (`fuera_de_la_rama_modelo`, las que pasan a otro lote, partidas
por si su posición tendrá otra partida: `PendientesAlPublicar.con_otra_de_su_posicion`; las
que quedan sin lote, entre las que quedan fuera de los lotes) y dice cuáles quedarán pendientes,
también las que el archivo no mueve pero deja en su lote con otra de su posición y, aparte, las
que pasa a un lote que ya tiene otra de su posición, con sus dos lotes (`pendientes_al_publicar`,
la regla de «Por revisar» sobre el árbol del archivo). Ve también las réplicas que la publicación
creará en los lotes nuevos y en los que vuelven, calculadas como ella las crea
(`_replicas_en_lotes`): si el archivo le pasa a un lote nuevo una partida de otro lote, anuncia
también la réplica que nacerá ahí en su posición.
Control de obra decide si deja así la pendiente o la quita.

**Etiqueta de ubicación** (ADR 0011). El nivel del edificio o el área de urbanización de la
partida: agrupa y reporta, no es donde se captura; en un prototipo, además, sus niveles dicen qué
viviendas cuentan (`presupuesto.viviendas`). Al elegir, la app la propone
(`Opcion.propuesta`): en un prototipo, el nivel que dice el nombre de Opus (PB, N1…N9; sin
pista, ninguna: todo el edificio); sin lotes, el nombre de su lugar (el agrupador del que
cuelga), en texto libre. Control de obra la confirma o la corrige al elegir y la cambia después
en la rama modelo (`etiquetar`); las réplicas llevan la de su partida de la rama modelo y no se
cambian lote por lote. Una elegida a mano en otro lote lleva la suya.

**Nombre corto** (ADR 0018). Opcional («MURO N1 › Fierro», «Escaleras»): en un agrupador
reemplaza su texto de Opus; en un concepto, va después de su agrupador
(`PartidaDeControl.nombre`). Se pone al elegir y se cambia o se borra cuando sea (`nombrar`),
aunque la partida tenga avance o requisiciones, sin historial, porque solo nombra; el de una de
varios conceptos se cambia, pero no se borra: Opus no la nombra. Como la
etiqueta, se replica por posición, también en los lotes nuevos al publicar, y una réplica no lo
cambia lote por lote. Pide el mismo permiso que elegir y etiquetar.

**Quitar.** Solo se quitan las partidas sin requisiciones ni avance. Las apps que les cargan algo
registran su fuente de usos (`presupuesto.usos`) en su `AppConfig.ready`::

    def partidas_requisitadas(partidas):
        return RenglonDeRequisicion.objects.filter(partida__in=partidas).values_list(
            "partida", flat=True
        )

    registrar_usos_de_partidas("requisiciones", partidas_requisitadas)

Quitar la partida que manda en su posición quita también sus réplicas (o nada, si alguna tiene
usos). En un lote que sucedió a la rama modelo, las de su posición, no la clave retirada, que
conserva lo ya cargado, y lo que la clave tiene de antes no lo impide. Lo ligado a la posición sí,
porque guarda la clave: las apps que ligan algo a ella lo registran
(`registrar_ligas_de_posicion`).

**Sin anidar.** Ningún concepto cuelga de dos partidas: elegir un agrupador o un concepto que
está dentro de una partida, o un agrupador que la contiene, se rechaza (`EleccionRechazada`); un
concepto de una partida de varios conceptos está en ella, y el mensaje la nombra. En un
presupuesto con lotes, una partida no puede agrupar varios lotes.
Una versión nueva sí puede dejar una partida dentro de otra (Opus movió el agrupador). No impide
publicar: la revisión antes de publicar lo avisa (`anidadas`) y queda pendiente
(`Pendientes.anidadas`) hasta que control de obra quite una de las dos. Mientras siga así, cada
concepto cuenta solo en la partida más cercana de la que cuelga, y el saldo por requisitar no
ofrece dos veces su explosión (`vigente.explosion_por_partida`).
"""

import re
from collections import Counter
from collections.abc import Iterable, Mapping
from dataclasses import dataclass, field, replace
from decimal import Decimal

from django.db import transaction
from django.db.models import Q
from django.urls import reverse

from presupuesto import versiones, vigente
from presupuesto.agrupar import agrupar
from presupuesto.ficha_del_lote import FUERA_DE_LOS_LOTES
from presupuesto.models import (
    ConceptoDeLaPartida,
    Lote,
    PartidaDeControl,
    Presupuesto,
    Renglon,
    RenglonDeVersion,
    TipoDeRenglon,
    con_su_agrupador,
    nombre_de_la_partida,
)
from presupuesto.usos import FuentesDeUsos
from presupuesto.versiones import Arbol, Nodo, Ruta


class EleccionRechazada(Exception):
    """No se pueden elegir esas partidas; el mensaje es para control de obra."""


class QuitarRechazado(Exception):
    """No se puede quitar la partida; el mensaje es para control de obra."""


class NombreRechazado(Exception):
    """No se puede poner ese nombre corto; el mensaje es para control de obra."""


class EtiquetaRechazada(Exception):
    """No se puede poner esa etiqueta de ubicación; el mensaje es para control de obra."""


_usos_de_partidas = FuentesDeUsos()
# Declara qué partidas tienen algo cargado, p. ej. `"requisiciones"`. `None` la quita.
registrar_usos_de_partidas = _usos_de_partidas.registrar

_ligas_de_posiciones = FuentesDeUsos()
# Declara qué partidas son la clave (`vigente.Posicion.clave`) de una posición ligada a algo de
# otra app, que guarda esa clave. Su nombre sigue a «ligada»: `"a un concepto del contrato"`.
# `None` la quita.
registrar_ligas_de_posicion = _ligas_de_posiciones.registrar


def usos(presupuesto: Presupuesto) -> dict[PartidaDeControl, list[str]]:
    """Las partidas del presupuesto (vigentes o retiradas) con algo cargado, y qué tienen, por su
    renglón (`PartidasDeControl.por_su_renglon`)."""
    return _usos_de_partidas.de(
        PartidaDeControl.objects.filter(presupuesto=presupuesto)
        .select_related(*vigente.para_nombrar(partida=""))
        .por_su_renglon()
    )


@transaction.atomic
def quitar(quien, partida: PartidaDeControl) -> list[PartidaDeControl]:
    """Quita la partida y, si es la que manda en su posición (la de la rama modelo), las demás de
    su posición: la clave, no, porque la retirada conserva lo ya cargado y la vigente, que llegó
    con su lote, se queda como una elegida en ese lote. La del lote que vuelve sí, como cualquier
    réplica. Devuelve las quitadas.

    La clave vigente que no manda se quita sola, y la clave pasa a la que manda (`_borrar`). La que
    una versión dejó de más en su posición (`RamaModelo.de_mas`) también, aunque mande.

    Todo o nada: `QuitarRechazado` si alguna tiene requisiciones o avance, o si se va una posición
    ligada a otra app. También la de la rama modelo que manda en su posición y una versión dejó
    fuera de los lotes (`Causa.SALIO_DE_LA_RAMA_MODELO_SIN_LOTE`): se llevaría su posición de
    todos los lotes. «Por revisar» no le pinta «Quitar» (`Pendientes.de_la_rama_sin_lote`); esto
    rechaza el envío armado y el de una página de antes de la versión.
    """
    presupuesto = Presupuesto.objects.select_for_update(of=("self",)).get(pk=partida.presupuesto_id)
    la_rama = vigente.rama_modelo(presupuesto)
    if partida in vigente.estado_de_las_partidas(presupuesto, la_rama).con_causa(
        vigente.Causa.SALIO_DE_LA_RAMA_MODELO_SIN_LOTE
    ):
        raise QuitarRechazado(
            f"No se puede quitar «{partida}»: es de la rama modelo y quitarla se llevaría su "
            "posición de todos los lotes; se resuelve con otra versión de Opus que regrese su "
            "agrupador a su lote."
        )
    quitadas = _para_quitar(la_rama, [partida.pk], sola=la_rama.de_mas(partida))
    if detalle := _lo_que_impide_quitarlas(la_rama, quitadas):
        raise QuitarRechazado(f"No se puede quitar «{partida}»: {'; '.join(detalle)}.")
    resultado = list(quitadas)
    _borrar(la_rama, resultado)
    return resultado


def _para_quitar(la_rama: vigente.RamaModelo, pks: list[int], *, sola: bool = False):
    """Esas partidas y, si mandan en su posición o son su clave retirada, las demás de su posición
    (las que llevan su clave como modelo y la clave que quedó como una réplica más, la del lote que
    vuelve), que se quitan juntas (`quitar`, o al sustituirlas `juntar`) o cambian juntas
    (`cambiar_conceptos`), en el orden de su renglón (las de varios conceptos, en el orden en que
    se crearon: la de la rama modelo y sus réplicas por lote) y nombrables sin más consultas. Una
    réplica va sola, y también la clave vigente que no manda: la que llegó con su lote o la del
    lote que vuelve. Con `sola`, solo esas partidas. La regla es `_las_que_arrastran`."""
    claves, como_replicas = _las_que_arrastran(
        la_rama, () if sola else PartidaDeControl.objects.filter(pk__in=pks)
    )
    return (
        PartidaDeControl.objects.filter(Q(pk__in=[*pks, *como_replicas]) | Q(modelo__in=claves))
        .select_related(*vigente.para_nombrar(partida=""))
        .order_by("renglon__opus_id", "pk")
    )


def _las_que_arrastran(la_rama: vigente.RamaModelo, partidas) -> tuple[set[int], list[int]]:
    """Con qué otras se quitan o cambian esas partidas, la única copia de la regla (la consulta de
    `_para_quitar` y, en memoria, `Impedimentos`): las que llevan como modelo una de las claves
    que devuelve primero y las de los pk que devuelve después, las claves vigentes que quedaron
    como una réplica más."""
    claves = _claves_que_arrastran(la_rama, partidas)
    return claves, _claves_como_replicas(la_rama, claves)


def _claves_que_arrastran(la_rama: vigente.RamaModelo, partidas) -> set[int]:
    """De esas partidas, la clave de la posición de las que se llevan las demás de su posición
    (`_para_quitar`): las que mandan en ella y las claves retiradas."""
    return {
        vigente.clave_de_posicion(partida)
        for partida in partidas
        if la_rama.manda(partida) or (partida.modelo_id is None and partida not in la_rama.vigentes)
    }


class Impedimentos:
    """Por qué no se puede quitar cada partida de un presupuesto, o cambiarle los conceptos, para
    la pantalla, que así anticipa el rechazo de `quitar` y de `cambiar_conceptos` con su misma
    regla: lo que tienen cargado ella y las que van con ella (`_las_que_arrastran`) y lo ligado a
    la posición de las que mandan (`_claves_de_las_que_mandan`). Con `todas`, las partidas del
    presupuesto ya leídas (`_Contexto.todas`), pregunta cada fuente de usos y de ligas una sola
    vez, al armarse, por las partidas del presupuesto como subconsulta."""

    def __init__(self, la_rama: vigente.RamaModelo, todas: list[PartidaDeControl]) -> None:
        self._la_rama = la_rama
        # Las partidas del presupuesto, vigentes o retiradas: la clave retirada de una posición
        # también puede estar ligada.
        self._todas = todas
        del_presupuesto = PartidaDeControl.objects.filter(presupuesto=la_rama.presupuesto)
        self._usadas = _usos_de_partidas.de(self._todas, su_consulta=del_presupuesto)
        self._ligadas = _ligas_de_posiciones.de(self._todas, su_consulta=del_presupuesto)
        self._ya_dichos: dict[tuple[int, bool], str] = {}
        self._ya_juntas: dict[tuple[int, bool], list[PartidaDeControl]] = {}

    def quitar(self, partida: PartidaDeControl) -> str:
        """Por qué `quitar` la rechazaría, como se lee en la pantalla («Tiene avance»); vacío si
        se puede quitar."""
        return self._de(partida, sola=self._la_rama.de_mas(partida))

    def al_quitar(self, partida: PartidaDeControl) -> list[PartidaDeControl]:
        """Las que quitaría `quitar`: ella y, si las hay, las que van con ella."""
        return self._juntas(partida, sola=self._la_rama.de_mas(partida))

    def cambiar_conceptos(self, partida: PartidaDeControl) -> str:
        """Por qué `cambiar_conceptos` rechazaría cambiar los de esa partida de varios conceptos
        que manda en su posición; vacío si se pueden cambiar. Cambia con las demás de su posición
        aunque haya quedado de más, así que lo de ellas también lo impide."""
        return self._de(partida, sola=False)

    def _de(self, partida: PartidaDeControl, *, sola: bool) -> str:
        """Lo que impide quitar o cambiar la partida con las que van con ella (`sola`: sin
        ellas), una vez por partida: los conceptos de una de varios conceptos la preguntan cada
        uno."""
        if (partida.pk, sola) not in self._ya_dichos:
            juntas = self._juntas(partida, sola=sola)
            ligadas = _claves_de_las_que_mandan(self._la_rama, juntas)
            de_ellas = (clase for junta in juntas for clase in self._usadas.get(junta, ()))
            de_su_posicion = (
                liga
                for clave, ligas in self._ligadas.items()
                if clave.pk in ligadas
                for liga in ligas
            )
            motivos = [_tienen(de_ellas), _su_posicion_esta_ligada(de_su_posicion)]
            motivo = "; ".join(m for m in motivos if m)
            self._ya_dichos[partida.pk, sola] = motivo[:1].upper() + motivo[1:]
        return self._ya_dichos[partida.pk, sola]

    def _juntas(self, partida: PartidaDeControl, *, sola: bool) -> list[PartidaDeControl]:
        """Ella y las que van con ella (`sola`: ella nada más), como `_para_quitar`."""
        if (partida.pk, sola) not in self._ya_juntas:
            claves, como_replicas = _las_que_arrastran(self._la_rama, () if sola else [partida])
            self._ya_juntas[partida.pk, sola] = [
                otra
                for otra in self._todas
                if otra.pk in (partida.pk, *como_replicas) or otra.modelo_id in claves
            ]
        return self._ya_juntas[partida.pk, sola]


def _tienen(clases_de_uso: Iterable[str]) -> str:
    """«tiene avance y requisiciones», lo que tienen cargado una o varias partidas (los nombres de
    sus fuentes de usos, sin repetir y en orden alfabético); sin nada, vacío."""
    clases = sorted(set(clases_de_uso))
    return f"tiene {' y '.join(clases)}" if clases else ""


def _su_posicion_esta_ligada(ligas: Iterable[str]) -> str:
    """«su posición está ligada a un concepto del contrato», con los nombres de las fuentes de
    ligas de una posición (`registrar_ligas_de_posicion`); sin ninguna, vacío."""
    ligas = sorted(set(ligas))
    return f"su posición está ligada {' y '.join(ligas)}" if ligas else ""


def _claves_como_replicas(la_rama: vigente.RamaModelo, claves: set[int]) -> list[int]:
    """De esas claves de posición, el pk de las vigentes que quedaron como una réplica más
    (`RamaModelo.clave_como_replica`): cambian y se quitan con las demás de su posición."""
    return [p.pk for p in la_rama.vigentes if p.pk in claves and la_rama.clave_como_replica(p)]


def _borrar(la_rama: vigente.RamaModelo, partidas: list[PartidaDeControl]) -> None:
    """Borra esas partidas (`_para_quitar`). Si una es la clave de una posición que sigue, antes le
    pasa la clave a la que manda ahí y las demás la llevan como modelo: `modelo` es `SET_NULL`, y
    la posición se partiría en una por lote. Solo llega aquí sin nada cargado ni ligado
    (`_lo_que_impide_quitarlas`, donde lo ligado a la clave también cuenta como un uso de ella), así
    que nada guardaba la clave que se va."""
    pks = {p.pk for p in partidas}
    for partida in partidas:
        manda = la_rama.mandan.get(partida.pk)
        if manda is not None and manda.pk not in pks:
            PartidaDeControl.objects.filter(modelo=partida.pk).update(modelo=manda.pk)
            PartidaDeControl.objects.filter(pk=manda.pk).update(modelo=None)
    PartidaDeControl.objects.filter(pk__in=pks).delete()


def _claves_de_las_que_mandan(la_rama: vigente.RamaModelo, partidas) -> set[int]:
    """De esas partidas, que se quitan o cambian con su posición, la clave de la posición de las
    que mandan sin ser su clave: lo ligado a la posición guarda la clave, que puede no ir entre
    ellas (`registrar_ligas_de_posicion`); la del lote que vuelve sí va."""
    return {p.modelo_id for p in partidas if p.modelo_id is not None and la_rama.manda(p)}


def _ligas_de_las_que_mandan(la_rama: vigente.RamaModelo, partidas) -> dict[int, str]:
    """De esas partidas, que se quitan o cambian con su posición, lo que impide hacerlo en las
    que mandan sin ser la clave de su posición (`_claves_de_las_que_mandan`); la liga de la del
    lote que vuelve la cuenta también esto. {clave de la posición ligada: por qué}."""
    claves = _claves_de_las_que_mandan(la_rama, partidas)
    if not claves:
        return {}
    ligadas = _ligas_de_posiciones.de(PartidaDeControl.objects.filter(pk__in=claves))
    return {clave.pk: _su_posicion_esta_ligada(ligas) for clave, ligas in ligadas.items()}


def _lo_que_impide_quitarlas(la_rama: vigente.RamaModelo, partidas) -> list[str]:
    """Por qué no se pueden quitar ni cambiar esas partidas: lo que tiene cargado cada una (`usos`)
    y lo ligado a la posición de las que mandan. Lo que una clave retirada tiene cargado de antes
    no lo impide: no va entre ellas."""
    return [
        *(_lo_que_tiene(p, clases) for p, clases in _usos_de_partidas.de(partidas).items()),
        *_ligas_de_las_que_mandan(la_rama, partidas).values(),
    ]


@dataclass(frozen=True)
class ConceptoYaOcupado:
    """Un concepto de un lote que casa por posición con uno de una partida de varios conceptos,
    pero que en ese lote ya ocupa otra partida (`ocupado_por`): la réplica queda sin él, con los
    que caben. No es un rechazo; se avisa, como lo que no casa (ADR 0020)."""

    lote: Lote
    partida: PartidaDeControl  # la que se replica
    concepto: Nodo  # el del lote
    nombre: str  # el del concepto, con su agrupador (`_Contexto.nombre`)
    ocupado_por: PartidaDeControl

    def __str__(self) -> str:
        if self.ocupado_por.renglon_id == self.concepto.renglon_id:
            donde = "ya es partida de control"
        else:
            donde = f"ya está en «{self.ocupado_por.nombre}»"
        return (
            f"«{self.nombre}» en «{self.lote.nombre}» {donde}: la réplica de"
            f" «{self.partida.nombre}» queda sin él"
        )


@dataclass
class LoQueNoSeReplico:
    """Lo que la réplica de la rama modelo en los demás lotes no pudo hacer, al elegir, juntar,
    cambiar los conceptos o publicar (`Eleccion`, `ConceptosCambiados`). No es un rechazo; se
    avisa a quien lo hizo (ADR 0020)."""

    # (lote, partida de la rama modelo) que no se pudo replicar en ese lote: no casa ninguno de
    # sus renglones.
    sin_casar: list[tuple[Lote, PartidaDeControl]] = field(default_factory=list)
    # Los conceptos que casan por posición pero en su lote ya son de otra partida.
    ya_ocupados: list[ConceptoYaOcupado] = field(default_factory=list)


@dataclass
class Eleccion(LoQueNoSeReplico):
    """Lo que dejó una elección: las partidas creadas (con réplicas) y lo que no se replicó."""

    creadas: list[PartidaDeControl] = field(default_factory=list)


class _Contexto:
    """El árbol vigente de un presupuesto con sus lotes y partidas, para elegir y replicar.

    `arbol`: el de la versión vigente si ya se armó (la publicación lo comparte), o el del archivo
    en la revisión antes de publicar (`versiones.arbol_del_archivo`). Con `por_crear`, sus lotes
    son también los que la publicación creará en ese árbol, sin guardar (el atributo `por_crear`):
    la revisión los necesita para las réplicas que nacerán en ellos."""

    def __init__(
        self, presupuesto: Presupuesto, arbol: Arbol | None = None, *, por_crear: bool = False
    ):
        self.presupuesto = presupuesto
        if arbol is None:
            arbol = versiones.arbol_de(versiones.vigente_de(presupuesto))
        self.arbol = arbol
        self.nivel_de_lotificacion = presupuesto.nivel_de_lotificacion
        # Los lotes vigentes: los del nivel de lotificación (`Arbol.lotes`), como `vigente.lotes`,
        # en el orden del árbol aunque la base los devuelva en otro: la réplica los recorre así.
        del_nivel = self.arbol.lotes(self.nivel_de_lotificacion)
        por_renglon = {
            lote.renglon_id: lote
            for lote in Lote.objects.filter(
                renglon__in=[n.renglon_id for n in del_nivel]
            ).select_related("renglon")
        }
        # Con `por_crear`, los agrupadores del nivel que todavía no son lote, los que la publicación
        # hará lote (`lotificacion.lotificar`), en el orden del árbol: cada uno, sin guardar, con su
        # nombre y un pk negativo que no casa con ningún lote. El mismo para las partidas que
        # colgarán de él (`lote_de`) y para las réplicas que nacerán en él (`_replicas_en_lotes`).
        self.por_crear: list[Lote] = []
        for nodo in del_nivel if por_crear else ():
            if nodo.renglon_id not in por_renglon:
                renglon = Renglon(pk=nodo.renglon_id, descripcion=nodo.descripcion)
                por_renglon[nodo.renglon_id] = Lote(pk=-(len(self.por_crear) + 1), renglon=renglon)
                self.por_crear.append(por_renglon[nodo.renglon_id])
        self.lotes = {
            n.renglon_id: por_renglon[n.renglon_id]
            for n in del_nivel
            if n.renglon_id in por_renglon
        }
        # Las partidas del presupuesto (vigentes o retiradas), leídas una vez, con lo que las
        # nombra (`vigente.para_nombrar`: su renglón y su padre, el agrupador de una de varios
        # conceptos, su lote y su presupuesto). No cambia al elegir ni al replicar.
        self.todas = list(
            PartidaDeControl.objects.filter(presupuesto=presupuesto).select_related(
                *vigente.para_nombrar(partida="")
            )
        )
        # Las mismas por los renglones que ocupan.
        self.partidas = vigente.renglones_ocupados(self.todas)
        # Renglones (vigentes) que ya ocupa una partida; crece al elegir y al replicar.
        self.ocupados: set[int] = {r for r in self.partidas if r in self.arbol}
        self._rutas: dict[int, dict[Ruta, Nodo]] = {}

    def lote_de(self, nodo: Nodo) -> Lote | None:
        """El `Lote` de `Arbol.lote_de`: el agrupador del nivel de lotificación en su camino."""
        agrupador = self.arbol.lote_de(nodo, self.nivel_de_lotificacion)
        return None if agrupador is None else self.lotes.get(agrupador.renglon_id)

    def propuesta(self, nodo: Nodo) -> str:
        """La etiqueta de ubicación que la app propone para el agrupador: en un prototipo, el
        nivel de su nombre (`nivel_propuesto`); sin lotes, el nombre de su lugar (el agrupador
        del que cuelga, debajo del catálogo). La de un concepto es la de su agrupador."""
        nodo = self.arbol.agrupador_de(nodo) or nodo
        if self.nivel_de_lotificacion is not None:
            return nivel_propuesto(nodo.descripcion)
        ruta = self.arbol.ruta_en_el_lote(nodo, None)
        return _limpia(ruta[-2].descripcion) if len(ruta) > 1 else ""

    def choque(self, nodo: Nodo) -> str | None:
        """Por qué el agrupador o el concepto no puede ser partida aquí, o None. Las partidas con
        que choca se nombran con su nombre (`nombre_de_la_partida`): la que lo contiene, que es
        siempre un agrupador (de un concepto no cuelga nada), y las que contiene, una vez cada
        una, en el orden del árbol, hasta `CONTENIDAS_CON_NOMBRE`. Un concepto de una partida de
        varios conceptos está en ella («CIMENTACION EDIFICIO › Contraligas»)."""
        nombre = self.nombre(nodo)
        if nodo.renglon_id in self.ocupados:
            if juntada := self.partida_de_varios_conceptos(nodo):
                return f"«{nombre}» está en la partida «{juntada.nombre}»"
            return f"«{nombre}» ya es partida de control"
        if contenedora := self.arbol.contenedora(nodo, self.ocupados):
            suya = self.nombre_de_la_partida(contenedora)
            return f"«{nombre}» está dentro de la partida «{suya}»"
        if contenidas := self.arbol.contenidas(nodo, self.ocupados):
            # Una de varios conceptos ocupa varios renglones; un renglón ocupado en la misma
            # elección todavía no tiene partida y cuenta por sí mismo. Por `id()` y no por pk:
            # una réplica por guardar (`ocupar`) no tiene pk, y `self.partidas` guarda el mismo
            # objeto en cada renglón de una partida, así que su `id` la distingue.
            por_ocupante: dict[int, str] = {}
            for contenida in contenidas:
                ocupante = self.partidas.get(contenida.renglon_id, contenida)
                por_ocupante.setdefault(id(ocupante), self.nombre_de_la_partida(contenida))
            una = len(por_ocupante) == 1
            return (
                f"«{nombre}» contiene {'la partida' if una else 'las partidas'} "
                f"{_enumeradas(list(por_ocupante.values()))}"
            )
        return None

    def nombre_de_la_partida(self, nodo: Nodo) -> str:
        """El nombre de la partida que ocupa el renglón, el de `PartidaDeControl.nombre` (la misma
        regla, `models.nombre_de_la_partida`) con el renglón del árbol vigente, sin consultar el
        de la partida: un agrupador sin nombre corto lleva su clave. El concepto de una de varios
        conceptos da el de ella («MURO N1 › Colado»). Uno ocupado en la misma elección, todavía
        sin partida, con el del renglón (`nombre`)."""
        partida = self.partidas.get(nodo.renglon_id)
        if partida is None:
            return self.nombre(nodo)
        agrupador = self.arbol.agrupador_de(nodo) if nodo.es_concepto else None
        return nombre_de_la_partida(partida.nombre_corto, nodo, agrupador and agrupador.descripcion)

    def liberar(self, pks: set[int]) -> None:
        """Deja libres los renglones que ocupan esas partidas (sus pk), que se quitan o se
        recalculan en la misma operación."""
        for renglon in [r for r, partida in self.partidas.items() if partida.pk in pks]:
            del self.partidas[renglon]
            self.ocupados.discard(renglon)

    def ocupar(self, partida: PartidaDeControl, nodos: Iterable[Nodo]) -> None:
        """La partida (guardada o por guardar, como una réplica) ocupa esos renglones desde ya,
        en la misma operación: otra réplica que caiga en ellos choca con ella y la nombra."""
        for nodo in nodos:
            self.partidas[nodo.renglon_id] = partida
            self.ocupados.add(nodo.renglon_id)

    def ocupante(self, nodo: Nodo) -> PartidaDeControl:
        """La partida con la que choca un concepto (`choque`): la que ya lo ocupa o, si no, la
        que lo contiene."""
        if nodo.renglon_id in self.partidas:
            return self.partidas[nodo.renglon_id]
        return self.partidas[self.arbol.contenedora(nodo, self.ocupados).renglon_id]

    def vigentes(self) -> dict[PartidaDeControl, list[Nodo]]:
        """Las partidas vigentes (las que ocupan algún renglón del árbol) en el orden del árbol,
        cada una con los renglones que ocupa en él: los conceptos vigentes de una de varios
        conceptos, no los retirados."""
        resultado: dict[PartidaDeControl, list[Nodo]] = {}
        for nodo in self.arbol:
            if (partida := self.partidas.get(nodo.renglon_id)) is not None:
                resultado.setdefault(partida, []).append(nodo)
        return resultado

    def vigentes_con_su_lugar(self) -> list[PartidaDeControl]:
        """Las partidas vigentes (`vigentes`) como las da `vigente.partidas`, sin leerlas otra vez:
        en el orden del árbol y con su lugar en él (`_con_su_lugar`)."""
        vigentes = self.vigentes()
        for partida, nodos in vigentes.items():
            _con_su_lugar(partida, self.arbol, nodos)
        return list(vigentes)

    def partida_de_varios_conceptos(self, nodo: Nodo) -> PartidaDeControl | None:
        """La partida de varios conceptos de la que el renglón es concepto, o None."""
        partida = self.partidas.get(nodo.renglon_id)
        return partida if partida is not None and partida.es_de_varios_conceptos else None

    def nombre(self, nodo: Nodo) -> str:
        """Cómo se nombra el renglón en un mensaje: un agrupador, con su nombre de Opus; un
        concepto, con su agrupador («MURO N1 › Malla»), como `PartidaDeControl.nombre`."""
        agrupador = self.arbol.agrupador_de(nodo)
        return con_su_agrupador(agrupador and agrupador.descripcion, nodo.descripcion)

    def rutas(self, lote: Lote) -> dict[Ruta, Nodo]:
        """Cada renglón de un lote por su posición dentro del lote."""
        if lote.pk not in self._rutas:
            self._rutas[lote.pk] = self.arbol.posiciones_en_el_lote(lote.renglon_id)
        return self._rutas[lote.pk]


class Lectura:
    """Lo que la pantalla de Partidas de control lee una vez por petición y pasa hacia abajo, a
    los pendientes (`pendientes`), a la rama (`rama`) y a sus etiquetas: el árbol vigente con sus
    lotes y todas las partidas del presupuesto (`todas`, vigentes y retiradas), leídas una vez
    (qué ocupa cada una, cuáles están vigentes y qué es cada renglón para ellas), y quién manda en
    cada posición (`la_rama`), con las vigentes y su lugar sacados de esa lectura y del árbol.

    Al guardar en la rama modelo (`lectura_para_guardar`) la comparten quién manda, `etiquetar`,
    `nombrar` y, si se marcó algo, `elegir`. Sin nada que elegir, `con_el_arbol=False`: las
    partidas se leen con su lugar en la vigente (`vigente.partidas_y_retiradas`) y no se arma el
    árbol, así que no sirve para la rama, los pendientes ni `elegir`. La pantalla también la usa
    así para leer, con el candado, los niveles de un prototipo antes de `quitar`, `juntar`,
    `elegir_los_conceptos_sin_partida` o `cambiar_conceptos`, que no la reciben: leen lo suyo.

    No se guarda entre peticiones: al publicar o al elegir quedaría vieja. Quien no la recibe
    pregunta por su cuenta."""

    def __init__(self, presupuesto: Presupuesto, *, con_el_arbol: bool = True) -> None:
        self.presupuesto = presupuesto
        self._con_el_arbol: _Contexto | None = None
        if con_el_arbol:
            self._con_el_arbol = _Contexto(presupuesto)
            self.todas = self._con_el_arbol.todas
            vigentes = self._con_el_arbol.vigentes_con_su_lugar()
        else:
            vigentes, retiradas = vigente.partidas_y_retiradas(presupuesto)
            self.todas = [*vigentes, *retiradas]
        # Quién manda, con las partidas como se leyeron: `elegir` ocupa renglones en la lectura,
        # y de lo que crea `es_replica` responde por su modelo.
        self.la_rama = vigente.rama_modelo(presupuesto, vigentes)

    @property
    def _contexto(self) -> _Contexto:
        """El árbol vigente con sus lotes y las partidas leídas, para la rama, los pendientes y
        `elegir`."""
        if self._con_el_arbol is None:
            raise ValueError("Esta lectura de las partidas no armó el árbol (con_el_arbol=False).")
        return self._con_el_arbol


# Las etiquetas de ubicación de un prototipo: los niveles del edificio. Vacía, todo el edificio.
NIVELES = ("PB", *(f"N{n}" for n in range(1, 10)))
_PLANTA_BAJA = re.compile(r"\b(?:PB|PLANTA\s+BAJA)\b", re.IGNORECASE)
_NIVEL = re.compile(r"\bN(?:IVEL)?\.?\s*([1-9])\b", re.IGNORECASE)
_LARGO_DE_LA_ETIQUETA = PartidaDeControl._meta.get_field("etiqueta").max_length
_LARGO_DEL_NOMBRE_CORTO = PartidaDeControl._meta.get_field("nombre_corto").max_length
# Hasta cuántas cosas nombra un aviso de la pantalla de partidas (las réplicas que no casaron,
# los conceptos que una réplica no lleva); con más, no nombra ninguna: solo las cuenta.
AVISOS_CON_NOMBRE = 5
# Cuántas de las partidas que contiene un agrupador nombra el motivo para no elegirlo
# (`_Contexto.choque`): con más, nombra esas primeras y cuenta las demás.
CONTENIDAS_CON_NOMBRE = 5


def nivel_propuesto(nombre: str) -> str:
    """El nivel que dice el nombre de Opus de un agrupador («Muro N1» → N1, «LOSA NIVEL 2» → N2,
    «Escalera PB» y «PLANTA BAJA» → PB), el primero que aparezca; vacío sin pista (todo el
    edificio)."""
    encontrados = [(m.start(), "PB") for m in _PLANTA_BAJA.finditer(nombre)]
    encontrados += [(m.start(), f"N{m.group(1)}") for m in _NIVEL.finditer(nombre)]
    return min(encontrados)[1] if encontrados else ""


def _limpia(texto: str, largo: int = _LARGO_DE_LA_ETIQUETA) -> str:
    """Una etiqueta (o un nombre corto) como se guarda: su primera línea, sin espacios de más, al
    largo del campo. En blanco, vacía."""
    lineas = texto.strip().splitlines()
    return " ".join(lineas[0].split())[:largo] if lineas else ""


def _nombre_corto(texto: str) -> str:
    return _limpia(texto, _LARGO_DEL_NOMBRE_CORTO)


def _enumeradas(nombres: list[str]) -> str:
    """«A»; «A» y «B»; «A», «B» y «C»; con más de `CONTENIDAS_CON_NOMBRE`, las primeras y cuántas
    más: «A», …, «E» y 7 más."""
    partes = [f"«{n}»" for n in nombres[:CONTENIDAS_CON_NOMBRE]]
    if len(nombres) > CONTENIDAS_CON_NOMBRE:
        partes.append(f"{len(nombres) - CONTENIDAS_CON_NOMBRE} más")
    *antes, ultima = partes
    return f"{', '.join(antes)} y {ultima}" if antes else ultima


def _etiqueta_no_valida(nivel_de_lotificacion: int | None, texto: str) -> str | None:
    """Por qué no se puede usar esa etiqueta en un presupuesto con ese nivel de lotificación, o
    None. En un prototipo solo los niveles (`NIVELES`) o ninguna; sin lotes, cualquier texto (el
    área de urbanización)."""
    etiqueta = _limpia(texto)
    if nivel_de_lotificacion is None or etiqueta == "" or etiqueta in NIVELES:
        return None
    return f"«{etiqueta}» no es un nivel del edificio (PB, N1…N9, o ninguno: todo el edificio)"


def _nombre_fuera_del_arbol(renglon: Renglon) -> str:
    """Cómo se nombra en un mensaje un renglón que no está en el árbol vigente: un concepto, con
    el agrupador que guarda su renglón (el de la última versión que lo trajo), como
    `PartidaDeControl.nombre`; lo demás, con su clave."""
    if renglon.tipo != TipoDeRenglon.CONCEPTO or renglon.padre is None:
        return str(renglon)
    return con_su_agrupador(renglon.padre.descripcion, renglon.descripcion)


@transaction.atomic
def elegir(
    quien,
    presupuesto: Presupuesto,
    renglones: Iterable[Renglon],
    etiquetas: Mapping | None = None,
    nombres: Mapping | None = None,
    *,
    lectura: Lectura | None = None,
) -> Eleccion:
    """Hace partidas de control los agrupadores o conceptos dados de la versión vigente.

    `etiquetas` ({renglón o su pk: texto}) es la etiqueta de ubicación que confirmó control de
    obra para cada uno; el que no viene ahí lleva la propuesta (`Opcion.propuesta`).
    `nombres` ({renglón o su pk: texto}) es su nombre corto; sin él, ninguno.
    `lectura`: la de `lectura_para_guardar` con el árbol, si quien guarda la comparte: elige sobre
    su árbol y sus partidas, que quedan ocupando lo elegido. Sin ella, se leen aquí.

    Todo o nada: si alguno no se puede elegir, `EleccionRechazada` con el porqué de cada uno. Lo
    elegido en la rama modelo se replica en los demás lotes con su etiqueta y su nombre corto; lo
    que no casa queda en `sin_casar`.
    """
    presupuesto = Presupuesto.objects.select_for_update(of=("self",)).get(pk=presupuesto.pk)
    contexto = _Contexto(presupuesto) if lectura is None else lectura._contexto
    confirmadas = {vigente.pk_de(r): texto for r, texto in (etiquetas or {}).items()}
    cortos = {vigente.pk_de(r): _nombre_corto(texto) for r, texto in (nombres or {}).items()}
    nodos = []
    errores = []
    for renglon in renglones:
        if renglon.presupuesto_id != presupuesto.pk or renglon not in contexto.arbol:
            errores.append(f"«{_nombre_fuera_del_arbol(renglon)}» no está en la versión vigente")
            continue
        nodo = contexto.arbol.nodo(renglon)
        motivo = _motivo_para_no_elegir(contexto, nodo)
        if motivo is None and nodo.renglon_id in confirmadas:
            motivo = _etiqueta_no_valida(
                contexto.nivel_de_lotificacion, confirmadas[nodo.renglon_id]
            )
        if motivo:
            errores.append(motivo)
            continue
        contexto.ocupados.add(nodo.renglon_id)
        nodos.append(nodo)
    if errores:
        raise EleccionRechazada("; ".join(errores) + ".")

    modelo = _rama_modelo(contexto, nodos)
    eleccion = Eleccion(
        creadas=PartidaDeControl.objects.bulk_create(
            PartidaDeControl(
                renglon_id=n.renglon_id,
                presupuesto=presupuesto,
                lote=contexto.lote_de(n),
                etiqueta=(
                    _limpia(confirmadas[n.renglon_id])
                    if n.renglon_id in confirmadas
                    else contexto.propuesta(n)
                ),
                nombre_corto=cortos.get(n.renglon_id, ""),
                creada_por=quien,
            )
            for n in nodos
        )
    )
    otros_lotes = [lote for lote in contexto.lotes.values() if lote != modelo]
    replicas = []
    for partida, nodo in zip(eleccion.creadas, nodos, strict=True):
        if modelo is not None and partida.lote == modelo:
            replicas += _replicar(contexto, partida, [nodo], otros_lotes, quien, eleccion)
    eleccion.creadas += _guardar(replicas)
    return eleccion


@transaction.atomic
def juntar(
    quien,
    presupuesto: Presupuesto,
    conceptos: Iterable[Renglon],
    nombre_corto: str,
    etiqueta: str | None = None,
) -> Eleccion:
    """Hace una partida de varios conceptos (ADR 0020) con esos conceptos de la versión vigente,
    todos de un mismo agrupador: lleva su agrupador, su lote y el nombre corto, que no puede
    faltar.

    `etiqueta` es la etiqueta de ubicación que confirmó control de obra; sin ella, la propuesta,
    la de su agrupador (`Opcion.propuesta` de cualquiera de sus conceptos).

    Todo o nada: `EleccionRechazada` con el porqué de cada rechazo. En la rama modelo se replica
    en los demás lotes con los conceptos que casan por su posición, con su nombre corto y su
    etiqueta; solo queda en `sin_casar` el lote donde no casa ninguno. Un concepto que casa pero
    en ese lote ya es de otra partida no va en la réplica: se avisa en `ya_ocupados`. Como al
    elegir, juntar en otro lote deja la partida solo ahí, y si no hay rama modelo, el lote donde
    se junta lo es.

    Un concepto que ya es partida se sustituye: su partida y las réplicas de ella se quitan, y la
    nueva (con sus réplicas) toma su lugar. Si alguna tiene algo cargado (lo que impide quitarla,
    `usos`), se rechaza diciendo qué tiene. Uno que está dentro de otra partida, o en otra de
    varios conceptos, se rechaza nombrándola.
    """
    presupuesto = Presupuesto.objects.select_for_update(of=("self",)).get(pk=presupuesto.pk)
    contexto = _Contexto(presupuesto)
    errores: list[str] = []
    nodos, sustituidas = _a_juntar(contexto, conceptos, errores)
    corto = _nombre_corto(nombre_corto)
    if not corto:
        errores.append(
            "Falta el nombre corto de la partida: Opus no le da nombre a una de varios conceptos"
        )
    if etiqueta is not None and (
        motivo := _etiqueta_no_valida(contexto.nivel_de_lotificacion, etiqueta)
    ):
        errores.append(motivo)
    if errores:
        raise EleccionRechazada("; ".join(errores) + ".")
    _borrar(vigente.rama_modelo(presupuesto), sustituidas)
    modelo = _rama_modelo(contexto, nodos)
    agrupador = contexto.arbol.agrupador_de(nodos[0])
    juntada = PartidaDeControl(
        agrupador_id=agrupador.renglon_id,
        presupuesto=presupuesto,
        lote=contexto.lote_de(nodos[0]),
        etiqueta=contexto.propuesta(nodos[0]) if etiqueta is None else _limpia(etiqueta),
        nombre_corto=corto,
        creada_por=quien,
    )
    contexto.ocupar(juntada, nodos)
    eleccion = Eleccion(creadas=_guardar([(juntada, nodos)]))
    if modelo is not None and juntada.lote == modelo:
        otros_lotes = [lote for lote in contexto.lotes.values() if lote != modelo]
        replicas = _replicar(contexto, juntada, nodos, otros_lotes, quien, eleccion)
        eleccion.creadas += _guardar(replicas)
    return eleccion


def _a_juntar(
    contexto: _Contexto,
    conceptos: Iterable[Renglon],
    errores: list[str],
    partida: PartidaDeControl | None = None,
) -> tuple[list[Nodo], list[PartidaDeControl]]:
    """Los conceptos que se juntan en una partida de varios conceptos (sus nodos, sin repetir),
    con las reglas de `juntar`, y las partidas que sustituyen (`_a_sustituir`). El porqué de cada
    rechazo va a `errores`. `partida`: la que ya los junta (`cambiar_conceptos`), de cuyo
    agrupador tienen que ser."""
    pedidos = list(dict.fromkeys(conceptos))
    if len(pedidos) < 2:
        errores.append("Se juntan al menos dos conceptos: uno solo se elige como partida")
    nodos = []
    for renglon in pedidos:
        if renglon.presupuesto_id != contexto.presupuesto.pk or renglon not in contexto.arbol:
            errores.append(f"«{_nombre_fuera_del_arbol(renglon)}» no está en la versión vigente")
            continue
        nodo = contexto.arbol.nodo(renglon)
        if not nodo.es_concepto:
            errores.append(f"«{contexto.nombre(nodo)}» no es un concepto")
            continue
        nodos.append(nodo)
    sustituidas = _a_sustituir(contexto, nodos, errores)
    errores += filter(None, (contexto.choque(nodo) for nodo in nodos))
    if motivo := _de_agrupadores_distintos(contexto, nodos, partida):
        errores.append(motivo)
    return nodos, sustituidas


def _a_sustituir(
    contexto: _Contexto, conceptos: list[Nodo], errores: list[str]
) -> list[PartidaDeControl]:
    """Las partidas de esos conceptos (las de concepto) con sus réplicas, que la partida de
    varios conceptos sustituye. Deja libres en `contexto` los renglones que ocupan. Si alguna
    tiene algo cargado (`usos`, lo que impide quitarla), no se sustituye: va a `errores`, con lo
    que tiene."""
    propias = [
        (nodo, partida)
        for nodo in conceptos
        if (partida := contexto.partidas.get(nodo.renglon_id)) is not None
        and partida.renglon_id == nodo.renglon_id
    ]
    if not propias:
        return []
    la_rama = vigente.rama_modelo(contexto.presupuesto, contexto.vigentes())
    sustituidas = _para_quitar(la_rama, [partida.pk for _, partida in propias])
    usadas = _usos_de_partidas.de(sustituidas)
    ligadas = _ligas_de_las_que_mandan(la_rama, sustituidas)
    for nodo, propia in propias:
        clave = vigente.clave_de_posicion(propia)
        detalle = [
            _lo_que_tiene(partida, clases)
            for partida, clases in usadas.items()
            if vigente.clave_de_posicion(partida) == clave
        ]
        if clave in ligadas:
            detalle.append(ligadas[clave])
        if detalle:
            errores.append(
                f"«{contexto.nombre(nodo)}» ya es partida de control y no se puede sustituir: "
                + ", ".join(detalle)
            )
    contexto.liberar({p.pk for p in sustituidas})
    return list(sustituidas)


def _lo_que_tiene(partida: PartidaDeControl, clases_de_uso: list[str]) -> str:
    """«… · Entrega de Edificio 3» tiene avance: por qué no se quita ni se cambia (`usos`)."""
    return f"«{partida}» {_tienen(clases_de_uso)}"


def _de_agrupadores_distintos(
    contexto: _Contexto, conceptos: list[Nodo], partida: PartidaDeControl | None = None
) -> str | None:
    """Por qué esos conceptos no se juntan, si son de agrupadores distintos (o no son del
    agrupador de `partida`, que se nombra con él), o None. Los agrupadores se nombran con su
    descripción y, si son de lotes distintos, con su lote: las cimentaciones de dos edificios se
    llaman igual."""
    suyo = [] if partida is None else [contexto.arbol.nodo(partida.agrupador_id)]
    agrupadores = list(dict.fromkeys([*suyo, *map(contexto.arbol.agrupador_de, conceptos)]))
    if len(agrupadores) < 2:
        return None
    lotes = [contexto.lote_de(agrupador) for agrupador in agrupadores]
    con_su_lote = len(set(lotes)) > 1
    nombres = [
        f"«{agrupador.descripcion} · {lote.nombre}»"
        if con_su_lote and lote
        else f"«{agrupador.descripcion}»"
        for agrupador, lote in zip(agrupadores, lotes, strict=True)
    ]
    if partida is None:
        return f"Se juntan conceptos de un solo agrupador, no de {' y '.join(nombres)}"
    del_suyo, *de_otros = nombres
    return f"Los conceptos de «{partida}» son de {del_suyo}, no de {' y '.join(de_otros)}"


def _guardar(nuevas: list[tuple[PartidaDeControl, list[Nodo]]]) -> list[PartidaDeControl]:
    """Guarda las partidas (sin guardar), cada una con los renglones que ocupa: los de una de
    varios conceptos son sus conceptos (`_ligar`). Devuelve las partidas."""
    creadas = PartidaDeControl.objects.bulk_create([partida for partida, _ in nuevas])
    _ligar(nuevas)
    return creadas


def _ligar(partidas: list[tuple[PartidaDeControl, list[Nodo]]]) -> None:
    """Guarda los conceptos (`ConceptoDeLaPartida`) de las de varios conceptos de esas partidas
    (ya guardadas), cada una con los renglones que ocupa."""
    ConceptoDeLaPartida.objects.bulk_create(
        ConceptoDeLaPartida(partida=partida, renglon_id=nodo.renglon_id)
        for partida, nodos in partidas
        if partida.es_de_varios_conceptos
        for nodo in nodos
    )


@dataclass
class ConceptosCambiados(LoQueNoSeReplico):
    """Lo que dejó `cambiar_conceptos`: la partida primero y luego sus réplicas, las que siguen y
    las nuevas, con sus conceptos nuevos, y lo que no se replicó (en `sin_casar`, cada lote
    vigente donde no casa ninguno: el de la réplica que se quitó y el que no tenía)."""

    cambiadas: list[PartidaDeControl] = field(default_factory=list)


@transaction.atomic
def cambiar_conceptos(
    quien, partida: PartidaDeControl, conceptos: Iterable[Renglon]
) -> ConceptosCambiados:
    """Fija los conceptos de una partida de varios conceptos de la rama modelo (o juntada a mano
    en otro lote) con los de la versión vigente: al menos dos, con las reglas de `juntar`, todos
    de su agrupador. Un concepto que ya es partida se sustituye, como al juntar.

    Sus réplicas, con la clave del lote que vuelve, se recalculan por la posición de sus conceptos
    nuevos: cada una lleva los que casan en su lote, y la que se queda sin ninguno se quita. Si es
    la de la rama modelo (`RamaModelo.de_la_rama`), cada lote vigente sin réplica donde ahora casa
    alguno recibe la suya, como al juntar; una juntada a mano en otro lote o que una versión sacó de
    la rama modelo sigue sin réplicas nuevas, y esto no vuelve rama modelo a ningún lote. Todo lote
    vigente donde no casa ninguno va a `sin_casar`, tuviera réplica o no; uno retirado pierde la
    suya sin anotarse. Uno que casa pero en ese lote ya es de otra partida no va en la réplica: se
    avisa en `ya_ocupados`.

    Todo o nada: `EleccionRechazada` con el porqué de cada rechazo, también si ella o una réplica
    tiene algo cargado (lo que impide quitarla, `usos`), diciendo qué tiene, si es una réplica
    (se cambia en la rama modelo) o si es retirada: su agrupador ya no está en la vigente o no le
    queda ninguno de sus conceptos (`PartidaDeControl.por_que_retirada`).
    """
    presupuesto = Presupuesto.objects.select_for_update(of=("self",)).get(pk=partida.presupuesto_id)
    la_rama = vigente.rama_modelo(presupuesto)
    con_sus_replicas = _para_quitar(la_rama, [partida.pk])
    partida = next(p for p in con_sus_replicas if p.pk == partida.pk)
    if not partida.es_de_varios_conceptos:
        raise EleccionRechazada(f"«{partida}» no es una partida de varios conceptos.")
    if la_rama.es_replica(partida):
        raise EleccionRechazada(
            f"Los conceptos de «{partida}» se cambian en {_donde_se_cambia(la_rama, partida)}."
        )
    if detalle := _lo_que_impide_quitarlas(la_rama, con_sus_replicas):
        raise EleccionRechazada(
            f"No se pueden cambiar los conceptos de «{partida}»: {'; '.join(detalle)}."
        )
    contexto = _Contexto(presupuesto)
    if partida.agrupador_id not in contexto.arbol:
        raise EleccionRechazada(
            f"«{partida}» es una partida retirada: su agrupador no está en la versión vigente."
        )
    # La regla común de si está retirada (`vigente.partidas`): sin ninguno de sus conceptos en la
    # vigente, aunque su agrupador siga (ADR 0020).
    if partida not in la_rama.vigentes:
        raise EleccionRechazada(
            f"«{partida.nombre}» es una partida retirada: {partida.por_que_retirada}."
        )
    contexto.liberar({p.pk for p in con_sus_replicas})
    errores: list[str] = []
    nodos, sustituidas = _a_juntar(contexto, conceptos, errores, partida)
    if errores:
        raise EleccionRechazada("; ".join(errores) + ".")
    _borrar(la_rama, sustituidas)
    ConceptoDeLaPartida.objects.filter(partida__in=[p.pk for p in con_sus_replicas]).delete()
    contexto.ocupar(partida, nodos)
    resultado = ConceptosCambiados()
    ligadas = [(partida, nodos)]
    lote = partida.lote
    rutas = [contexto.arbol.posicion_en_el_lote(n, lote.renglon_id) for n in nodos] if lote else []
    quitadas = []
    for replica in con_sus_replicas:
        if replica == partida:
            continue
        destinos, ocupados = _destinos(contexto, rutas, replica.lote)
        if destinos:
            resultado.ya_ocupados += _ya_ocupados(contexto, partida, replica.lote, ocupados)
            contexto.ocupar(replica, destinos)
            ligadas.append((replica, destinos))
        else:
            quitadas.append(replica)
            # En un lote retirado no hay dónde elegirla a mano.
            if replica.lote.renglon_id in contexto.lotes:
                resultado.sin_casar.append((replica.lote, partida))
    # `_borrar`: si se va la clave del lote que vuelve, la toma esta partida y la llevan las demás.
    _borrar(la_rama, quitadas)
    partida.refresh_from_db(fields=["modelo"])
    _ligar(ligadas)
    resultado.cambiadas = [p for p, _ in ligadas]
    if partida in la_rama.de_la_rama:
        con_replica = {p.lote_id for p in con_sus_replicas}
        sin_replica = [lote for lote in contexto.lotes.values() if lote.pk not in con_replica]
        replicas = _replicar(contexto, partida, nodos, sin_replica, quien, resultado)
        resultado.cambiadas += _guardar(replicas)
    return resultado


@transaction.atomic
def elegir_los_conceptos_sin_partida(
    quien, presupuesto: Presupuesto, lote: Lote | None = None
) -> Eleccion:
    """Hace partidas de control, de una vez, los conceptos sin partida de la rama modelo (sin
    lotes, de todo el árbol; `Rama.conceptos_sin_partida`), con su etiqueta propuesta y sin
    nombre corto; se replican como en `elegir`. Lo que ya es partida, cuelga de una o
    está en una de varios conceptos se salta. `lote` es el que se ve (`rama`): mientras no hay
    rama modelo, lo es cualquier lote, y este queda de rama modelo.

    `EleccionRechazada` si `lote` es otro lote que no es la rama modelo o si ningún concepto
    queda sin partida."""
    presupuesto = Presupuesto.objects.select_for_update(of=("self",)).get(pk=presupuesto.pk)
    la_rama = rama(presupuesto, lote)
    if not la_rama.elige_de_una_vez:
        raise EleccionRechazada(
            f"Los conceptos sin partida se eligen de una vez solo en la rama modelo, no en "
            f"«{la_rama.lote.nombre}»."
        )
    faltan = [o.nodo.renglon_id for o in la_rama.conceptos_sin_partida]
    if not faltan:
        raise EleccionRechazada("Ningún concepto queda sin partida de control.")
    por_pk = Renglon.objects.in_bulk(faltan)
    return elegir(quien, presupuesto, [por_pk[pk] for pk in faltan])


def _de_la_rama_modelo(
    la_rama: vigente.RamaModelo,
    pks: Iterable[int],
    que: str,
    errores: list[str],
    todas: list[PartidaDeControl] | None = None,
) -> list[PartidaDeControl]:
    """De las partidas pedidas (sus pk), las que se cambian aquí, en el orden pedido. Las demás
    van a `errores`: las de otro presupuesto, y las réplicas, cuyo `que` («La etiqueta», «El
    nombre corto») se cambia en su partida de la rama modelo. `todas`: las partidas del
    presupuesto ya leídas (`Lectura.todas`), de donde salen; sin ellas, se leen las pedidas."""
    presupuesto = la_rama.presupuesto
    pks = list(dict.fromkeys(pks))
    if todas is None:
        para_nombrar = vigente.para_nombrar(partida="")
        por_pk = PartidaDeControl.objects.select_related(*para_nombrar).in_bulk(pks)
    else:
        por_pk = {p.pk: p for p in todas}
    resultado = []
    for pk in pks:
        partida = por_pk.get(pk)
        if partida is None or partida.presupuesto_id != presupuesto.pk:
            errores.append(f"La partida {pk} no es de {presupuesto}")
        elif la_rama.es_replica(partida):
            errores.append(
                f"{que} de «{partida}» se cambia en {_donde_se_cambia(la_rama, partida)}"
            )
        else:
            resultado.append(partida)
    return resultado


def _donde_se_cambia(la_rama: vigente.RamaModelo, partida: PartidaDeControl) -> str:
    """Dónde se cambia una partida que no manda en su posición, como lo dice un rechazo: el lote
    donde se edita su posición o la rama modelo. A una retirada también le nombra la rama modelo:
    no es una réplica, y la que se retiró con su lote ya no está en ella."""
    manda = la_rama.se_edita_en_otro_lote(partida)
    if manda is not None:
        return f"«{manda.lote.nombre}»"
    if la_rama.lote is None or partida in la_rama.vigentes:
        return "la rama modelo"
    return f"la rama modelo, «{la_rama.lote.nombre}»"


def _con_sus_replicas(
    la_rama: vigente.RamaModelo,
    partidas: Iterable[PartidaDeControl],
    todas: list[PartidaDeControl] | None = None,
) -> list[PartidaDeControl]:
    """Esas partidas (las que mandan en su posición, `_de_la_rama_modelo`) y las demás de su
    posición, las que llevan su clave como modelo, vigentes o retiradas, y la clave que quedó como
    una réplica más (`RamaModelo.clave_como_replica`), que cambian con ellas. Una clave retirada no
    cambia, porque conserva lo que tenía, ni la que llegó con su lote, que queda pendiente.
    `todas`: las partidas del presupuesto ya leídas (`Lectura.todas`), de donde salen; sin ellas,
    se leen."""
    partidas = list(partidas)
    claves = {vigente.clave_de_posicion(p) for p in partidas}
    pks = {*(p.pk for p in partidas), *_claves_como_replicas(la_rama, claves)}
    if todas is None:
        return list(PartidaDeControl.objects.filter(Q(pk__in=pks) | Q(modelo__in=claves)))
    return [p for p in todas if p.pk in pks or p.modelo_id in claves]


@transaction.atomic
def lectura_para_guardar(presupuesto: Presupuesto, *, con_el_arbol: bool = False) -> Lectura:
    """Bloquea el presupuesto, como cada orden que guarda partidas, y después lee sus partidas una
    vez (`Lectura`, del presupuesto ya bloqueado), para que quién manda, `etiquetar`, `nombrar`,
    quien avisa lo que guardaron y, con `con_el_arbol`, `elegir` la compartan. La pantalla también
    la usa para leer, con el candado, los niveles de un prototipo antes de `quitar`, `juntar`,
    `elegir_los_conceptos_sin_partida` o `cambiar_conceptos`, que no la reciben, y avisar cuántas
    viviendas dejan de contar. Va dentro de la transacción de esas órdenes; si no, el candado se
    suelta al volver."""
    bloqueado = Presupuesto.objects.select_for_update(of=("self",)).get(pk=presupuesto.pk)
    return Lectura(bloqueado, con_el_arbol=con_el_arbol)


@transaction.atomic
def etiquetar(
    quien,
    presupuesto: Presupuesto,
    etiquetas: Mapping,
    lectura: Lectura | None = None,
) -> list[PartidaDeControl]:
    """Cambia la etiqueta de ubicación de esas partidas ({partida o su pk: texto}) y, en la rama
    modelo, la de sus réplicas. Devuelve las que cambiaron, réplicas incluidas. `lectura`: la de
    `lectura_para_guardar`, si quien guarda la comparte; de ella salen quién manda y las réplicas,
    y sus partidas son las que cambian. Sin ella, se leen aquí.

    No mueve capturas ni cargos (sí los niveles del prototipo y, con ellos, qué viviendas cuentan:
    `viviendas.al_cambiar_los_niveles`), así que se permite con avance capturado. Todo o
    nada: `EtiquetaRechazada` si alguna es réplica (se cambia en la rama modelo), es de otro
    presupuesto o no es un nivel del edificio en un prototipo.
    """
    presupuesto = Presupuesto.objects.select_for_update(of=("self",)).get(pk=presupuesto.pk)
    la_rama = vigente.rama_modelo(presupuesto) if lectura is None else lectura.la_rama
    todas = None if lectura is None else lectura.todas
    pedidas = {vigente.pk_de(p): texto for p, texto in etiquetas.items()}
    errores: list[str] = []
    nuevas: dict[int, str] = {}  # por la clave de su posición
    pedidas_aqui = _de_la_rama_modelo(la_rama, pedidas, "La etiqueta", errores, todas)
    for partida in pedidas_aqui:
        if motivo := _etiqueta_no_valida(presupuesto.nivel_de_lotificacion, pedidas[partida.pk]):
            errores.append(motivo)
        else:
            nuevas[vigente.clave_de_posicion(partida)] = _limpia(pedidas[partida.pk])
    if errores:
        raise EtiquetaRechazada("; ".join(errores) + ".")
    cambiadas = []
    for partida in _con_sus_replicas(la_rama, pedidas_aqui, todas):
        antes = partida.etiqueta
        partida.etiqueta = nuevas.get(vigente.clave_de_posicion(partida), partida.etiqueta)
        if partida.etiqueta != antes:
            cambiadas.append(partida)
    PartidaDeControl.objects.bulk_update(cambiadas, ["etiqueta"])
    return cambiadas


@transaction.atomic
def nombrar(
    quien,
    presupuesto: Presupuesto,
    nombres: Mapping,
    lectura: Lectura | None = None,
) -> list[PartidaDeControl]:
    """Cambia o borra (texto en blanco) el nombre corto de esas partidas ({partida o su pk:
    texto}) y, en la rama modelo, el de sus réplicas. Devuelve las que cambiaron, réplicas
    incluidas. `lectura`: la de `lectura_para_guardar`, como en `etiquetar`.

    Solo nombra: se permite con avance o requisiciones y no deja historial. Todo o nada:
    `NombreRechazado` si alguna es réplica (se cambia en la rama modelo), es de otro presupuesto
    o es de varios conceptos y se queda sin él (Opus no la nombra).
    """
    presupuesto = Presupuesto.objects.select_for_update(of=("self",)).get(pk=presupuesto.pk)
    la_rama = vigente.rama_modelo(presupuesto) if lectura is None else lectura.la_rama
    todas = None if lectura is None else lectura.todas
    pedidos = {vigente.pk_de(p): texto for p, texto in nombres.items()}
    errores: list[str] = []
    nuevos = {}  # por la clave de su posición
    pedidas_aqui = _de_la_rama_modelo(la_rama, pedidos, "El nombre corto", errores, todas)
    for partida in pedidas_aqui:
        nuevo = _nombre_corto(pedidos[partida.pk])
        nuevos[vigente.clave_de_posicion(partida)] = nuevo
        if not nuevo and partida.es_de_varios_conceptos:
            errores.append(
                f"«{partida.nombre}» no se queda sin nombre corto: Opus no le da nombre a una de"
                " varios conceptos"
            )
    if errores:
        raise NombreRechazado("; ".join(errores) + ".")
    cambiadas = []
    for partida in _con_sus_replicas(la_rama, pedidas_aqui, todas):
        nuevo = nuevos[vigente.clave_de_posicion(partida)]
        if partida.nombre_corto != nuevo:
            partida.nombre_corto = nuevo
            cambiadas.append(partida)
    PartidaDeControl.objects.bulk_update(cambiadas, ["nombre_corto"])
    return cambiadas


@dataclass(frozen=True)
class DondeSeEdita:
    """El lote donde se edita una réplica cuya posición no se edita en la rama modelo, y `enlace`,
    la pantalla de partidas en la rama de ese lote, en su fila."""

    lote: Lote
    enlace: str


@dataclass(frozen=True)
class Opcion:
    """Un agrupador de la rama en la pantalla de elegir, o uno de sus conceptos (debajo de él)."""

    nodo: Nodo
    profundidad: int  # Desde el lote (o desde el catálogo, sin lotes), para sangrar.
    # Su descripción de Opus; un concepto, precedida de su agrupador («MURO N1 › Malla…»,
    # `_Contexto.nombre`), porque los conceptos se repiten con el mismo texto en cada nivel.
    nombre: str
    partida: PartidaDeControl | None  # Ya es partida.
    motivo: str | None  # Por qué no se puede elegir (dentro de otra partida, la contiene…).
    propuesta: str  # La etiqueta de ubicación que se propone al elegirlo.
    agrupador: Nodo | None  # El de un concepto, para mostrarlo debajo de él.
    # La partida de varios conceptos en la que está el concepto (no es partida él mismo).
    en: PartidaDeControl | None = None
    # Su partida (`partida` o `en`) se cambia en la rama modelo, no aquí (`RamaModelo.es_replica`).
    es_replica: bool = False
    # Si es réplica de una posición que se edita en otro lote: en cuál. Sin él, en la rama modelo.
    se_edita_en: DondeSeEdita | None = None
    # Por qué su partida (`partida` o `en`) no se puede quitar y, si es de varios conceptos, por
    # qué no se le pueden cambiar («Tiene avance», `Impedimentos`); vacío si se puede, y siempre
    # para quien solo ve (`rama`).
    impide_quitar: str = ""
    impide_cambiar: str = ""
    # De cuántos lotes vigentes se quitaría esa partida con las que van con ella
    # (`Impedimentos.al_quitar`); cero sin lotes y para quien solo ve.
    lotes_al_quitar: int = 0

    @property
    def es_concepto(self) -> bool:
        return self.nodo.es_concepto

    @property
    def se_elige(self) -> bool:
        """Si control de obra lo puede marcar para elegirlo o juntarlo: no es partida ni hay
        motivo para no elegirlo."""
        return self.partida is None and not self.motivo


@dataclass(frozen=True)
class PartidaDeVariosConceptosDeLaRama:
    """Una partida de varios conceptos de un agrupador de la rama, con sus conceptos de la rama
    en el orden del árbol. Dónde se cambia y por qué no se puede lo dice cualquiera de ellos, que
    lo llevan de su partida (`Opcion.en`): aquí se lee del primero."""

    partida: PartidaDeControl
    conceptos: tuple[Opcion, ...]

    @property
    def nombre(self) -> str:
        """«CIMENTACION EDIFICIO › Contraligas», como la nombran los mensajes."""
        return self.partida.nombre

    @property
    def es_replica(self) -> bool:
        """Si se cambia en la rama modelo o en otro lote (`se_edita_en`), no aquí."""
        return self.conceptos[0].es_replica

    @property
    def se_edita_en(self) -> DondeSeEdita | None:
        return self.conceptos[0].se_edita_en

    @property
    def impide_quitar(self) -> str:
        return self.conceptos[0].impide_quitar

    @property
    def impide_cambiar(self) -> str:
        return self.conceptos[0].impide_cambiar

    @property
    def lotes_al_quitar(self) -> int:
        return self.conceptos[0].lotes_al_quitar


@dataclass(frozen=True)
class AgrupadorDeLaRama:
    """Un agrupador de la rama con sus conceptos, que la pantalla muestra plegados debajo, y sus
    partidas de varios conceptos."""

    opcion: Opcion
    conceptos: tuple[Opcion, ...]
    juntadas: tuple[PartidaDeVariosConceptosDeLaRama, ...] = ()

    @property
    def elegidos(self) -> int:
        """Cuántos de sus conceptos ya son partida o están en una de varios conceptos."""
        return sum(1 for c in self.conceptos if c.partida is not None or c.en is not None)

    @property
    def partidas_de_sus_conceptos(self) -> int:
        """En cuántas partidas están: las de un concepto más sus partidas de varios conceptos."""
        return sum(1 for c in self.conceptos if c.partida is not None) + len(self.juntadas)

    @property
    def para_marcar(self) -> list[Opcion]:
        """Sus conceptos que se pueden marcar (`Opcion.se_elige`), en el orden del árbol: para
        elegirlos, juntarlos o agregarlos a una de sus partidas de varios conceptos."""
        return [c for c in self.conceptos if c.se_elige]

    @property
    def se_juntan(self) -> bool:
        """Si quedan al menos dos conceptos suyos que se puedan marcar para juntarlos."""
        return len(self.para_marcar) >= 2

    @property
    def propuesta(self) -> str:
        """La etiqueta de ubicación que se propone al juntar sus conceptos: la de cualquiera de
        ellos, que es la de su agrupador (`_Contexto.propuesta`)."""
        return next((c.propuesta for c in self.para_marcar), "")

    @property
    def ancla(self) -> str:
        """El `id` de su fila, al que llevan los pendientes (`AgrupadorSinPartida.enlace`)."""
        return ancla_en_la_rama(self.opcion.nodo)


@dataclass(frozen=True)
class Rama:
    """Dónde elige control de obra: un lote (la rama modelo u otro) o el árbol completo."""

    lote: Lote | None
    es_modelo: bool
    opciones: list[Opcion]
    # Por qué no se quita cada partida del presupuesto, también las que no están en la rama (las
    # que quedaron fuera de los lotes); None para quien solo ve (`rama`).
    impedimentos: Impedimentos | None = None

    @property
    def elige_de_una_vez(self) -> bool:
        """Si aquí se eligen de una vez los conceptos sin partida: en la rama modelo o sin
        lotes, no en otro lote."""
        return self.lote is None or self.es_modelo

    @property
    def conceptos_sin_partida(self) -> list[Opcion]:
        """Los conceptos de la rama que no son partida ni cuelgan de una, en el orden del árbol
        (el `motivo` de un concepto es solo ese: `_Contexto.choque`, la regla de
        `Arbol.sueltos`): los que elige `elegir_los_conceptos_sin_partida`. En otro lote que no
        es la rama modelo, ninguno."""
        if not self.elige_de_una_vez:
            return []
        return [o for o in self.opciones if o.es_concepto and o.se_elige]

    @property
    def agrupadores(self) -> list[AgrupadorDeLaRama]:
        """Los agrupadores de la rama en el orden del árbol, cada uno con sus conceptos: los que
        cuelgan directo de él, aunque vengan después de un subagrupador. El agrupador de cada
        concepto está en la rama: es el lote o cuelga de él (sin lotes, están todos). Cada uno
        lleva también sus partidas de varios conceptos, en el orden de su primer concepto."""
        conceptos: dict[int, list[Opcion]] = {
            o.nodo.renglon_id: [] for o in self.opciones if o.agrupador is None
        }
        juntadas: dict[int, dict[PartidaDeControl, list[Opcion]]] = {
            agrupador: {} for agrupador in conceptos
        }
        for opcion in self.opciones:
            if opcion.agrupador is not None:
                conceptos[opcion.agrupador.renglon_id].append(opcion)
                if opcion.en is not None:
                    del_agrupador = juntadas[opcion.agrupador.renglon_id]
                    del_agrupador.setdefault(opcion.en, []).append(opcion)
        return [
            AgrupadorDeLaRama(
                o,
                tuple(conceptos[o.nodo.renglon_id]),
                tuple(
                    PartidaDeVariosConceptosDeLaRama(partida, tuple(suyos))
                    for partida, suyos in juntadas[o.nodo.renglon_id].items()
                ),
            )
            for o in self.opciones
            if o.agrupador is None
        ]


def rama(
    presupuesto: Presupuesto,
    lote: Lote | None = None,
    *,
    para_editar: bool = False,
    lectura: Lectura | None = None,
) -> Rama:
    """Los agrupadores de la rama de `lote` (por omisión, la rama modelo o el primer lote) con su
    estado, cada uno seguido de sus conceptos (en el orden del árbol); sin lotes, los de todo el
    árbol. Un concepto de una partida de varios conceptos dice en cuál está (`Opcion.en`) y no
    se elige; su agrupador la lleva con sus conceptos (`AgrupadorDeLaRama.juntadas`). Con
    `para_editar`, cada partida dice por qué no se puede quitar o cambiar (`Opcion.impide_quitar`,
    `Rama.impedimentos`): a quien solo ve no se le preguntan los usos. `lectura`: la de la
    pantalla, si ya la leyó; sin ella, sabe quién manda con las vigentes del árbol."""
    if lectura is None:
        contexto = _Contexto(presupuesto)
        la_rama = vigente.rama_modelo(presupuesto, contexto.vigentes())
    else:
        contexto, la_rama = lectura._contexto, lectura.la_rama
    modelo = la_rama.lote
    impedimentos = Impedimentos(la_rama, contexto.todas) if para_editar else None
    if lote is None or lote.renglon_id not in contexto.lotes:
        vigentes = vigente.lotes(presupuesto)
        lote = modelo or (vigentes[0] if vigentes else None)
    lotes_vigentes = {suyo.pk for suyo in contexto.lotes.values()}
    if lote is None:
        nodos = [n for n in contexto.arbol if n.es_agrupador or n.es_concepto]
    else:
        inicio = contexto.arbol.nodo(lote.renglon_id)
        nodos = [inicio, *contexto.arbol.descendientes(inicio)]
    base = nodos[0].nivel if nodos else 0
    opciones = []
    for nodo in nodos:
        # Un concepto de una partida de varios conceptos está en ella; no es la partida.
        en = contexto.partida_de_varios_conceptos(nodo)
        partida = None if en else contexto.partidas.get(nodo.renglon_id)
        motivo = None if partida else _motivo_para_no_elegir(contexto, nodo)
        propuesta = "" if partida or motivo else contexto.propuesta(nodo)
        suya = partida or en
        es_replica = suya is not None and la_rama.es_replica(suya)
        opciones.append(
            Opcion(
                nodo=nodo,
                profundidad=nodo.nivel - base,
                nombre=contexto.nombre(nodo),
                partida=partida,
                motivo=motivo,
                propuesta=propuesta,
                agrupador=contexto.arbol.agrupador_de(nodo),
                en=en,
                es_replica=es_replica,
                se_edita_en=_donde_se_edita(contexto, la_rama, suya) if es_replica else None,
                impide_quitar=impedimentos.quitar(suya) if impedimentos and suya else "",
                # A una réplica no se le cambian aquí: el rechazo ya lo dice (`_donde_se_cambia`).
                impide_cambiar=impedimentos.cambiar_conceptos(en)
                if impedimentos and en and not es_replica
                else "",
                lotes_al_quitar=len(
                    {p.lote_id for p in impedimentos.al_quitar(suya)} & lotes_vigentes
                )
                if impedimentos and suya
                else 0,
            )
        )
    return Rama(lote, lote is not None and modelo in (None, lote), opciones, impedimentos)


def _donde_se_edita(
    contexto: _Contexto, la_rama: vigente.RamaModelo, replica: PartidaDeControl
) -> DondeSeEdita | None:
    """El lote donde se edita esa réplica y la liga a su fila, si su posición no se edita en la rama
    modelo. Una partida vigente tiene su lote de hoy, que es vigente: está en `contexto.lotes`, que
    ya trae con qué nombrarlo."""
    manda = la_rama.se_edita_en_otro_lote(replica)
    if manda is None:
        return None
    lote = next(lote for lote in contexto.lotes.values() if lote.pk == manda.lote_id)
    return DondeSeEdita(lote, _enlace_a_su_fila(contexto, manda))


@dataclass(frozen=True)
class Sucesion:
    """La rama modelo que una versión retira (`sale`) y el lote que la sucede (`pasa_a`). Sin
    lote que la suceda, la rama modelo será el próximo lote en que se elija. Es lo que se avisa,
    sin bloquear, antes y después de publicar."""

    sale: Lote
    pasa_a: Lote | None

    def __str__(self) -> str:
        despues = (
            f"pasa a «{self.pasa_a.nombre}»"
            if self.pasa_a
            else "ningún lote tiene sus réplicas: será el próximo lote en que se elija"
        )
        return f"La rama modelo «{self.sale.nombre}» sale de esta versión; {despues}."


def sucesion(presupuesto: Presupuesto, arbol: Arbol) -> Sucesion | None:
    """Qué pasaría con la rama modelo al publicar el archivo (`versiones.arbol_del_archivo`), para
    avisarlo antes de publicar: la misma regla con que `al_publicar` la decide."""
    return _sucesion(_Contexto(presupuesto, arbol), posiciones_de_la_rama(presupuesto))


def posiciones_de_la_rama(presupuesto: Presupuesto) -> set[int]:
    """Las claves de las posiciones que hoy se editan en la rama modelo: las que cuentan para elegir
    a su sucesor. No las de sus partidas retiradas ni las de una posición que ya se editaba en otro
    lote. Se lee con la versión que se va: `publicar`, antes de cambiar la vigente y de crear los
    lotes nuevos, porque el de un agrupador que la versión sube a lote contaría como retirado y lo
    que cuelga de él dejaría de mandar (`RamaModelo._llegaron_con_su_lote`), que no pasa en la
    revisión."""
    return {vigente.clave_de_posicion(p) for p in vigente.rama_modelo(presupuesto).de_la_rama}


def _sucesion(
    contexto: _Contexto, de_la_que_se_va: set[int], nuevos: Iterable[Lote] = ()
) -> Sucesion | None:
    """Qué lote sucede a la rama modelo con el árbol de `contexto`, o None si su lote sigue
    vigente.

    La sucede el lote vigente con más réplicas de la que se va; en empate, el primero del árbol.
    Las réplicas se cuentan por posición: en cada lote, cuántas partidas tiene de las posiciones
    que se editan en la rama que se va (`de_la_que_se_va`, `posiciones_de_la_rama`), sin las que
    llegan con ella ni las que le llegaron con otro lote. Un lote nuevo (`nuevos`: los que la
    publicación acaba de crear; en la revisión aún no existen) nunca la sucede. Lee el lote guardado
    de cada partida: va antes de que `al_publicar` los recalcule."""
    presupuesto, arbol = contexto.presupuesto, contexto.arbol
    sale = vigente.rama_modelo(presupuesto).lote
    if sale is None or sale.renglon_id in contexto.lotes:
        return None
    # Sin lo que la versión saca de su agrupador: al publicar, ya se desligó (`_desligar`).
    salen = {n.renglon_id for n in _fuera_de_su_agrupador(arbol, _ligados(presupuesto))}
    retirados = _lotes_retirados_en(contexto)
    replicas: Counter[int] = Counter()
    for partida, nodos in contexto.vigentes().items():
        suyos = [n for n in nodos if n.renglon_id not in salen]
        if (
            suyos
            and partida.lote_id != sale.pk
            and vigente.clave_de_posicion(partida) in de_la_que_se_va
            and (lote := contexto.lote_de(suyos[0])) is not None
            and arbol.contenedora(suyos[0], retirados) is None
        ):
            replicas[lote.pk] += 1
    excluidos = {lote.pk for lote in nuevos}
    candidatos = [
        contexto.lotes[n.renglon_id]
        for n in arbol.lotes(contexto.nivel_de_lotificacion)
        if n.renglon_id in contexto.lotes and contexto.lotes[n.renglon_id].pk not in excluidos
    ]
    # `max` se queda con el primero de los empatados: el primero del árbol.
    pasa_a = max(candidatos, key=lambda lote: replicas[lote.pk], default=None)
    return Sucesion(sale, pasa_a if pasa_a is not None and replicas[pasa_a.pk] else None)


def _lotes_retirados_en(contexto: _Contexto) -> set[int]:
    """Los renglones de los lotes del presupuesto que no son lotes en el árbol de `contexto`: los
    retirados con él (en la revisión, los que el archivo retira). Uno nuevo es lote en el árbol:
    no cuenta, se haya creado o no (`lotificacion.lotificar`)."""
    return set(
        Lote.objects.filter(renglon__presupuesto=contexto.presupuesto)
        .exclude(renglon__in=contexto.lotes)
        .values_list("renglon", flat=True)
    )


@dataclass
class ReplicaAlPublicar(Eleccion):
    """Lo que dejó `al_publicar`: las réplicas en los lotes nuevos y en los que vuelven, lo que no
    se replicó y, si la versión retiró la rama modelo, su sucesión."""

    sucesion: Sucesion | None = None


def al_publicar(
    quien,
    presupuesto: Presupuesto,
    arbol: Arbol,
    lotes: list[Lote],
    de_la_que_se_va: set[int],
    que_vuelven: list[Lote],
) -> ReplicaAlPublicar:
    """Lo que la publicación hace con las partidas, sobre el árbol de la versión nueva (ya
    vigente): desliga de las de varios conceptos los que salieron de su agrupador, decide qué
    lote sucede a la rama modelo si la versión la retira (`_sucesion`), pone a cada partida el
    lote del que cuelga, pone al día las claves que quedan como réplicas (el lote que vuelve) y
    replica la rama modelo en los lotes nuevos (`lotes`) y, en los que la versión trae de vuelta
    (`que_vuelven`, `lotificacion.que_vuelven`), lo que se eligió mientras no estaban. Un solo
    contexto para lo último, ya sin los desligados. Los que vuelven no son nuevos: pueden suceder
    a la rama.

    Lo llama `publicar`, en la misma transacción y con el presupuesto bloqueado (su rama modelo
    como está en la base), con las posiciones que se editaban en ella antes de crear los lotes
    nuevos y de cambiar la vigente (`de_la_que_se_va`, `posiciones_de_la_rama`). Devuelve las
    réplicas, lo que no casó y la sucesión.
    """
    _desligar(presupuesto, arbol)
    contexto = _Contexto(presupuesto, arbol)
    cambio = _sucesion(contexto, de_la_que_se_va, lotes)
    _recalcular_lotes(contexto)
    if cambio is not None:
        presupuesto.rama_modelo = cambio.pasa_a
        presupuesto.save(update_fields=["rama_modelo"])
    _poner_al_dia_las_claves_como_replicas(contexto)
    replica = _replicar_en_lotes(contexto, quien, lotes, que_vuelven)
    replica.sucesion = cambio
    return replica


def _poner_al_dia_las_claves_como_replicas(contexto: _Contexto) -> None:
    """A cada clave que queda como una réplica más (`RamaModelo.clave_como_replica`) le copia la
    etiqueta y el nombre corto de la que manda: lo editado mientras estuvo retirada no le llegó, y
    varias pantallas y `cobro.unidades` leen `partida.etiqueta` directo. Lo que se edite después
    le llega con las demás réplicas (`_con_sus_replicas`). Va después de recalcular los lotes y de
    decidir la sucesión, que dicen quién manda."""
    la_rama = vigente.rama_modelo(contexto.presupuesto, contexto.vigentes())
    cambiadas = []
    for partida in la_rama.vigentes:
        if la_rama.clave_como_replica(partida):
            manda = la_rama.mandan[partida.pk]
            if (partida.etiqueta, partida.nombre_corto) != (manda.etiqueta, manda.nombre_corto):
                partida.etiqueta, partida.nombre_corto = manda.etiqueta, manda.nombre_corto
                cambiadas.append(partida)
    PartidaDeControl.objects.bulk_update(cambiadas, ["etiqueta", "nombre_corto"])


def _ligados(presupuesto: Presupuesto) -> dict[int, tuple[int, int]]:
    """Los conceptos de sus partidas de varios conceptos (`ConceptoDeLaPartida`), por id del
    renglón: (pk de su partida, id del agrupador de ella)."""
    return {
        renglon: (partida, agrupador)
        for renglon, partida, agrupador in ConceptoDeLaPartida.objects.filter(
            partida__presupuesto=presupuesto
        ).values_list("renglon", "partida", "partida__agrupador")
    }


def _fuera_de_su_agrupador(arbol: Arbol, ligados: Mapping[int, tuple[int, int]]) -> list[Nodo]:
    """De los conceptos ligados (`_ligados`), los que `arbol` saca del agrupador de su partida
    (`Arbol.fuera_de_su_agrupador`), en orden."""
    return arbol.fuera_de_su_agrupador(
        {renglon: agrupador for renglon, (_, agrupador) in ligados.items()}
    )


def _desligar(presupuesto: Presupuesto, arbol: Arbol) -> None:
    """Desliga de su partida de varios conceptos los conceptos que la versión nueva (`arbol`)
    mueve a otro agrupador o que dejan de ser conceptos: quedan donde caigan, sin partida o en
    la partida de su agrupador nuevo, y no vuelven solos aunque otra versión los regrese. Un
    concepto retirado sigue ligado. Con o sin avance: la versión no se bloquea (ADR 0005)."""
    fuera = _fuera_de_su_agrupador(arbol, _ligados(presupuesto))
    if fuera:
        ConceptoDeLaPartida.objects.filter(renglon__in=[n.renglon_id for n in fuera]).delete()


def _replicar_en_lotes(
    contexto: _Contexto, quien, lotes: list[Lote], que_vuelven: list[Lote]
) -> ReplicaAlPublicar:
    """Replica en `lotes` y en `que_vuelven` las partidas de la rama modelo (las que mandan en
    ella), como si se hubieran elegido con ellos: un agrupador nuevo en el nivel de lotificación
    recibe las partidas de la rama modelo, y uno que vuelve, las que no tiene. Las calcula
    `_replicas_en_lotes`, con la rama modelo como está en la base (la que dejó la sucesión) y cada
    partida con el lote que ya se le puso, y aquí se guardan.
    """
    vigentes = contexto.vigentes()
    la_rama = vigente.rama_modelo(contexto.presupuesto, vigentes)
    replicas = _replicas_en_lotes(contexto, la_rama, vigentes, lotes, que_vuelven, quien)
    return ReplicaAlPublicar(
        sin_casar=replicas.sin_casar,
        ya_ocupados=replicas.ya_ocupados,
        creadas=_guardar(replicas.por_guardar),
    )


@dataclass
class _ReplicasEnLotes(LoQueNoSeReplico):
    """Las réplicas de la rama modelo que nacen en unos lotes (`_replicas_en_lotes`), sin guardar,
    cada una con los renglones que ocupará, y lo que no se replicó."""

    por_guardar: list[tuple[PartidaDeControl, list[Nodo]]] = field(default_factory=list)


def _replicas_en_lotes(
    contexto: _Contexto,
    la_rama: vigente.RamaModelo,
    vigentes: Mapping[PartidaDeControl, list[Nodo]],
    lotes: list[Lote],
    que_vuelven: list[Lote],
    quien=None,
) -> _ReplicasEnLotes:
    """Las réplicas que la publicación crea en los lotes nuevos (`lotes`) y en los que la versión
    trae de vuelta (`que_vuelven`), sin guardar: las de las partidas que mandan en la rama modelo
    de `la_rama` (la de después de la sucesión), en cada uno que es lote en el árbol de
    `contexto`, por su posición (`_replicar`). Un lote que vuelve conserva sus partidas: recibe
    solo las de las posiciones en que no tiene ninguna. Las que ya no están dentro de la rama
    modelo (cambiaron de lote) no se replican. Cada partida lleva el lote que tendrá (el de
    `la_rama`) y ocupa sus renglones de `vigentes`.

    Un solo cálculo: la publicación las guarda (`_replicar_en_lotes`) y la revisión antes de
    publicar se las pasa a la regla (`pendientes_al_publicar`), que así ve el lote nuevo que
    quedará con dos de una posición. No guarda nada, y lo único que puede consultar es lo que
    `la_rama` pregunte por su cuenta (sus lotes retirados, si no los trae). Las réplicas ocupan
    sus renglones en `contexto`, como al elegir."""
    replicas = _ReplicasEnLotes()
    modelo = la_rama.lote
    if modelo is None:
        return replicas
    lotes, que_vuelven = (
        [lote for lote in unos if lote != modelo and lote.renglon_id in contexto.lotes]
        for unos in (lotes, que_vuelven)
    )
    ya_tienen = {(vigente.clave_de_posicion(p), p.lote_id) for p in vigentes}
    de_la_rama = la_rama.de_la_rama
    fuera = _fuera_de_la_rama(contexto.arbol, contexto.presupuesto, modelo, de_la_rama)
    for partida in de_la_rama:
        if partida not in fuera:
            clave = vigente.clave_de_posicion(partida)
            sin_ella = [lote for lote in que_vuelven if (clave, lote.pk) not in ya_tienen]
            replicas.por_guardar += _replicar(
                contexto, partida, vigentes[partida], [*lotes, *sin_ella], quien, replicas
            )
    return replicas


def _recalcular_lotes(contexto: _Contexto) -> list[PartidaDeControl]:
    """Pone a cada partida vigente el lote del que cuelga en la versión vigente (una de varios
    conceptos, el de su agrupador); devuelve las que cambiaron. Las retiradas conservan el suyo.
    Va antes de replicar: lo ya cargado a una partida (requisiciones, salidas) guarda su propio
    lote y no cambia.
    """
    cambiadas = []
    for partida in contexto.vigentes():
        lote = contexto.lote_de(contexto.arbol.nodo(partida.renglon_o_agrupador_id))
        if partida.lote_id != (lote.pk if lote else None):
            partida.lote = lote
            cambiadas.append(partida)
    PartidaDeControl.objects.bulk_update(cambiadas, ["lote"])
    return cambiadas


def fuera_de_la_rama_modelo(presupuesto: Presupuesto, arbol: Arbol) -> list[PartidaDeControl]:
    """Las partidas de la rama modelo que el árbol del archivo (`versiones.arbol_del_archivo`)
    deja fuera de su lote (el agrupador sigue, pero en otro lote o fuera de los lotes), con o
    sin réplicas, para avisarlo antes de publicar. Las que el archivo ya no trae no cuentan:
    quedan retiradas. Cuáles quedarán pendientes, y cuáles sin lote, lo dice
    `pendientes_al_publicar`: la revisión nombra aquí solo las que pasan a otro lote. Por su renglón
    (`PartidasDeControl.por_su_renglon`)."""
    la_rama = vigente.rama_modelo(presupuesto)
    if la_rama.lote is None:
        return []
    de_la_rama = [
        partida
        for partida in PartidaDeControl.objects.filter(lote=la_rama.lote)
        .select_related(*vigente.para_nombrar(partida=""))
        .por_su_renglon()
        if not la_rama.es_replica(partida)
    ]
    fuera = _fuera_de_la_rama(arbol, presupuesto, la_rama.lote, de_la_rama)
    return [partida for partida in de_la_rama if partida in fuera]


def _fuera_de_la_rama(
    arbol: Arbol, presupuesto: Presupuesto, modelo: Lote | None, partidas
) -> set[PartidaDeControl]:
    """De `partidas`, las que en `arbol` cambian de lote: ya no cuelgan de la rama modelo. Una de
    varios conceptos cambia con su agrupador."""
    partidas = list(partidas)
    fuera = {
        nodo.renglon_id
        for nodo in arbol.fuera_del_lote(
            [p.renglon_o_agrupador_id for p in partidas],
            modelo and modelo.renglon_id,
            presupuesto.nivel_de_lotificacion,
        )
    }
    return {p for p in partidas if p.renglon_o_agrupador_id in fuera}


@dataclass(frozen=True)
class Anidada:
    """Una partida de control que una versión deja dentro de otra (`contenedora`)."""

    partida: PartidaDeControl
    contenedora: PartidaDeControl

    def __str__(self) -> str:
        return f"«{self.partida}» dentro de «{self.contenedora}»"


def anidadas(presupuesto: Presupuesto, arbol: Arbol) -> list[Anidada]:
    """Las partidas que el árbol del archivo (`versiones.arbol_del_archivo`) deja dentro de
    otra, con la más cercana que las contiene, en el orden del archivo, para avisarlo antes de
    publicar: las mismas que después `vigente.explosion_por_partida` no cuenta dos veces. Las que
    el archivo ya no trae no cuentan: quedan retiradas. Un concepto que el archivo saca de su
    partida de varios conceptos (`conceptos_que_salen`) ya no es de ella."""
    salen = _fuera_de_su_agrupador(arbol, _ligados(presupuesto))
    return _anidadas(
        arbol,
        PartidaDeControl.objects.filter(presupuesto=presupuesto).select_related(
            *vigente.para_nombrar(partida="")
        ),
        sin=frozenset(n.renglon_id for n in salen),
    )


def _anidadas(arbol: Arbol, partidas, sin: frozenset[int] = frozenset()) -> list[Anidada]:
    """De `partidas`, las que en `arbol` están dentro de otra (`Arbol.anidadas`, por renglón
    ocupado), juntas por partida. Los renglones de `sin` no los ocupa ninguna."""
    ocupados = {
        renglon: partida
        for renglon, partida in vigente.renglones_ocupados(partidas).items()
        if renglon not in sin
    }
    pares = (
        Anidada(ocupados[adentro], ocupados[contenedora])
        for adentro, contenedora in arbol.anidadas(ocupados).items()
    )
    return list(dict.fromkeys(pares))


@dataclass(frozen=True)
class ConceptosQueSalen:
    """Lo que el archivo de una versión le cambia a una partida de varios conceptos (ADR 0020):
    los conceptos que saca de ella, que al publicar se desligan, y si se queda sin ninguno de
    sus conceptos (`retirada`)."""

    partida: PartidaDeControl
    # Los que pasan a otro agrupador o dejan de ser conceptos, en el orden del archivo.
    conceptos: list[Nodo]
    retirada: bool
    # De la que queda retirada, sus conceptos de la vigente que el archivo ya no trae: siguen
    # ligados a ella (no salen), pero dicen por qué se quedó sin ninguno.
    ya_no_trae: list[RenglonDeVersion] = field(default_factory=list)


def conceptos_que_salen(presupuesto: Presupuesto, arbol: Arbol) -> list[ConceptosQueSalen]:
    """Las partidas de varios conceptos a las que el árbol del archivo
    (`versiones.arbol_del_archivo`) les saca conceptos o que deja sin ninguno de los suyos
    (quedarían retiradas), en el orden de la vigente, para avisarlo antes de publicar. Un
    concepto retirado no sale: sigue en su partida. Una partida que ya está retirada sale solo
    si el archivo le saca alguno."""
    ligados = _ligados(presupuesto)
    if not ligados:
        return []
    fuera = _fuera_de_su_agrupador(arbol, ligados)
    salen: dict[int, list[Nodo]] = {}
    for nodo in fuera:
        salen.setdefault(ligados[nodo.renglon_id][0], []).append(nodo)
    sacados = {n.renglon_id for n in fuera}
    con_conceptos = {
        partida
        for renglon, (partida, _) in ligados.items()
        if renglon in arbol and renglon not in sacados
    }
    # Las de varios conceptos con alguno ligado: una vigente tiene alguno en la vigente.
    de_varios = {partida for partida, _ in ligados.values()}
    vigentes = vigente.partidas(presupuesto, solo=de_varios)
    ya_retiradas = (
        PartidaDeControl.objects.filter(pk__in=salen)
        .exclude(pk__in=[p.pk for p in vigentes])
        .select_related(*vigente.para_nombrar(partida=""))
        .order_by("pk")
    )
    perdidos: dict[int, list[RenglonDeVersion]] = {}
    for fila in RenglonDeVersion.objects.filter(
        version=versiones.vigente_de(presupuesto),
        renglon__in=[
            renglon
            for renglon, (partida, _) in ligados.items()
            if partida not in con_conceptos and renglon not in arbol
        ],
    ).order_by("orden"):
        perdidos.setdefault(ligados[fila.renglon_id][0], []).append(fila)
    return [
        ConceptosQueSalen(
            partida,
            salen.get(partida.pk, []),
            partida.pk not in con_conceptos,
            perdidos.get(partida.pk, []),
        )
        for partida in [*vigentes, *ya_retiradas]
        if partida.pk in salen or partida.pk not in con_conceptos
    ]


def _motivo_para_no_elegir(contexto: _Contexto, nodo: Nodo) -> str | None:
    """Por qué el renglón no puede ser partida, o None. Solo un agrupador o un concepto: la raíz
    no (sin lotes ni partidas, sería todo el presupuesto)."""
    if not (nodo.es_agrupador or nodo.es_concepto):
        return f"«{contexto.nombre(nodo)}» no es un agrupador ni un concepto"
    if contexto.lote_de(nodo) is None and contexto.arbol.contenidas(nodo, contexto.lotes):
        return f"«{contexto.nombre(nodo)}» agrupa varios lotes"
    return contexto.choque(nodo)


def _rama_modelo(contexto: _Contexto, nodos: list[Nodo]) -> Lote | None:
    """La rama modelo; si no hay, la del lote en que se elige (si es uno solo)."""
    presupuesto = contexto.presupuesto
    actual = vigente.rama_modelo(presupuesto).lote
    if actual is not None:
        return actual
    lotes = {contexto.lote_de(nodo) for nodo in nodos}
    if len(lotes) != 1 or None in lotes:
        return None
    (presupuesto.rama_modelo,) = lotes
    presupuesto.save(update_fields=["rama_modelo"])
    return presupuesto.rama_modelo


def _replicar(
    contexto: _Contexto, partida, nodos: list[Nodo], lotes, quien, eleccion: LoQueNoSeReplico
) -> list[tuple[PartidaDeControl, list[Nodo]]]:
    """Las réplicas (sin guardar, para `_guardar`) de una partida de la rama modelo en `lotes`,
    por su posición, cada una con los renglones que ocupa y con la clave de su posición como
    modelo, no la partida que se replica: la del lote que sucedió a la rama modelo no es la clave.
    `nodos` son los renglones que ocupa la partida: el suyo, si es de un agrupador o de un
    concepto; sus conceptos, si es de varios conceptos, cuya réplica lleva los que casan y el
    agrupador de ellos.

    Un lote donde no casa ninguno se anota en `eleccion.sin_casar`. Un concepto que casa pero ya
    es de otra partida en ese lote, en `eleccion.ya_ocupados`, si la réplica lleva otros. El
    renglón en la misma posición es del mismo tipo que el de la partida: cada paso de la ruta
    lleva su tipo.
    """
    rutas = [contexto.arbol.posicion_en_el_lote(nodo, partida.lote.renglon_id) for nodo in nodos]
    replicas = []
    for lote in lotes:
        destinos, ocupados = _destinos(contexto, rutas, lote)
        if not destinos:
            eleccion.sin_casar.append((lote, partida))
            continue
        eleccion.ya_ocupados += _ya_ocupados(contexto, partida, lote, ocupados)
        de_varios = partida.es_de_varios_conceptos
        replica = PartidaDeControl(
            renglon_id=None if de_varios else destinos[0].renglon_id,
            agrupador_id=(
                contexto.arbol.agrupador_de(destinos[0]).renglon_id if de_varios else None
            ),
            presupuesto=contexto.presupuesto,
            lote=lote,
            modelo_id=vigente.clave_de_posicion(partida),
            etiqueta=partida.etiqueta,
            nombre_corto=partida.nombre_corto,
            creada_por=quien,
        )
        contexto.ocupar(replica, destinos)
        replicas.append((replica, destinos))
    return replicas


def _destinos(
    contexto: _Contexto, rutas: list[Ruta | None], lote: Lote
) -> tuple[list[Nodo], list[Nodo]]:
    """Los renglones de `lote` en esas posiciones (`_Contexto.ruta`): los que puede ocupar una
    réplica (los que hay y no chocan con otra partida) y los que hay pero chocan
    (`_Contexto.choque`). Ninguno en un lote que ya no está en la vigente."""
    destinos, ocupados = [], []
    if lote.renglon_id in contexto.lotes:
        for ruta in rutas:
            destino = None if ruta is None else contexto.rutas(lote).get(ruta)
            if destino is not None:
                (ocupados if contexto.choque(destino) else destinos).append(destino)
    return destinos, ocupados


def _ya_ocupados(
    contexto: _Contexto, partida: PartidaDeControl, lote: Lote, ocupados: list[Nodo]
) -> list[ConceptoYaOcupado]:
    """Los conceptos de `lote` que la réplica de `partida` no lleva porque ya son de otra
    partida, cada uno con la que lo ocupa."""
    return [
        ConceptoYaOcupado(lote, partida, nodo, contexto.nombre(nodo), contexto.ocupante(nodo))
        for nodo in ocupados
    ]


@dataclass(frozen=True)
class ConceptoSinPartida:
    """Concepto de la versión vigente que no cuelga de ninguna partida: no se puede requisitar.
    `agrupador`: el renglón del que cuelga (`Arbol.agrupador_de`), que lo agrupa en los
    pendientes y lleva a la rama para elegirlo."""

    nodo: Nodo
    lote: Lote | None
    agrupador: Nodo | None = None


@dataclass(frozen=True)
class AgrupadorSinPartida:
    """Un agrupador con sus conceptos sin partida, en el orden del árbol. `etiqueta`: su clave y
    su ruta desde debajo del lote (sin lote, desde debajo del catálogo: «Entrega de Edificio 1 ›
    MURO N1»), porque los agrupadores se repiten con el mismo texto. `enlace`: la pantalla de
    partidas en la rama de su lote, en su fila (`ancla_en_la_rama`), para elegirlo de una vez;
    None si ninguna rama lo muestra (fuera de los lotes)."""

    agrupador: Nodo | None
    etiqueta: str
    enlace: str | None
    conceptos: list[ConceptoSinPartida]

    @property
    def cuenta(self) -> int:
        return len(self.conceptos)

    @property
    def importe(self) -> Decimal:
        """El de sus conceptos (`nodo.total`; sin `(%)mo` si se armaron con `sin_porcentaje`)."""
        return sum((c.nodo.total for c in self.conceptos), Decimal(0))


@dataclass(frozen=True)
class LoteSinPartida:
    """Los conceptos sin partida de un lote, por agrupador. `lote` None: fuera de los lotes o,
    en un presupuesto sin lotes, todos (la etiqueta lo dice: `FUERA_DE_LOS_LOTES`,
    `SIN_PARTIDA`)."""

    lote: Lote | None
    etiqueta: str
    agrupadores: list[AgrupadorSinPartida]

    @property
    def cuenta(self) -> int:
        return sum(a.cuenta for a in self.agrupadores)

    @property
    def importe(self) -> Decimal:
        return sum((a.importe for a in self.agrupadores), Decimal(0))


SIN_PARTIDA = "Sin partida"
# Lo que ninguna partida de control cubre: en la explosión de un renglón y en el reporte de costo.
SIN_PARTIDA_DE_CONTROL = "Sin partida de control"


def ancla_en_la_rama(agrupador: Nodo) -> str:
    """El `id` de la fila del agrupador en la rama de la pantalla de partidas
    (`AgrupadorDeLaRama.ancla`)."""
    return f"rama-agrupador-{agrupador.renglon_id}"


@dataclass(frozen=True)
class SinPartidaEnLaRama:
    """Una posición sin partida en la rama modelo: `partida`, su réplica del primer lote del árbol,
    donde se edita, y `enlace`, la pantalla de partidas en la rama de ese lote, en su fila. Solo
    avisa: no detiene la captura de su avance (`vigente.pendientes`)."""

    partida: PartidaDeControl
    enlace: str


@dataclass(frozen=True)
class PendienteEnSuLote:
    """Una partida pendiente que comparte lote con otra de su posición o que llegó con su lote a
    otro (`Pendientes.comparten_lote`, `.llegaron_con_su_lote`): `enlace`, la pantalla de
    partidas en la rama de su lote, en su fila (`_enlace_a_su_fila`)."""

    partida: PartidaDeControl
    enlace: str


@dataclass
class Pendientes:
    """La lista de pendientes de control de obra de un presupuesto. Las partidas vigentes que
    quedaron pendientes van en la lista de su causa (`vigente.Causa`), una por partida; las de una
    dentro de otra, aparte."""

    conceptos: list[ConceptoSinPartida] = field(default_factory=list)
    # Los mismos conceptos por lote y, dentro, por agrupador (`sin_partida_por_lote`).
    por_lote: list[LoteSinPartida] = field(default_factory=list)
    # Partidas que ya no están en la versión vigente; cada una dice por qué
    # (`PartidaDeControl.por_que_retirada`).
    retiradas: list[PartidaDeControl] = field(default_factory=list)
    # Partidas de la rama modelo (con réplicas) que una versión movió a otro lote, solas o con su
    # lote (`Causa.SALIO_DE_LA_RAMA_MODELO`).
    fuera_de_la_rama_modelo: list[PartidaDeControl] = field(default_factory=list)
    # Las de la rama modelo (con réplicas) que mandan en su posición y una versión dejó fuera de
    # los lotes (`Causa.SALIO_DE_LA_RAMA_MODELO_SIN_LOTE`): no se quitan desde aquí, porque se
    # llevarían su posición de todos los lotes.
    de_la_rama_sin_lote: list[PartidaDeControl] = field(default_factory=list)
    # Las demás que una versión dejó fuera de los lotes (`Causa.FUERA_DE_LOS_LOTES`): réplicas, de
    # una posición sin réplicas, la que llegó con su lote y quedó sin lote, o la clave sin lote que
    # ya no manda en su posición. Quitar una quita solo esa.
    fuera_de_los_lotes: list[PartidaDeControl] = field(default_factory=list)
    # Las que comparten lote con otra de su posición (`Causa.COMPARTE_LOTE`), con la liga a su
    # fila.
    comparten_lote: list[PendienteEnSuLote] = field(default_factory=list)
    # Las que llegaron con su lote a otro, sin otra de su posición en él
    # (`Causa.LLEGO_CON_SU_LOTE`), con la liga a su fila.
    llegaron_con_su_lote: list[PendienteEnSuLote] = field(default_factory=list)
    # Partidas que una versión dejó dentro de otra.
    anidadas: list[Anidada] = field(default_factory=list)
    # Posiciones que no tienen partida en la rama modelo.
    sin_partida_en_la_rama: list[SinPartidaEnLaRama] = field(default_factory=list)

    def __bool__(self) -> bool:
        return bool(
            self.conceptos
            or self.retiradas
            or self.fuera_de_la_rama_modelo
            or self.de_la_rama_sin_lote
            or self.fuera_de_los_lotes
            or self.comparten_lote
            or self.llegaron_con_su_lote
            or self.anidadas
            or self.sin_partida_en_la_rama
        )


def pendientes(presupuesto: Presupuesto, lectura: Lectura | None = None) -> Pendientes:
    """Conceptos sin partida (por lote), partidas retiradas, las partidas vigentes que una versión
    nueva dejó pendientes, cada una en la lista de su causa, las que quedaron dentro de otra y
    posiciones sin partida en la rama modelo. `lectura`: la de la pantalla, si ya la leyó.

    Un concepto nuevo que cuelga de una partida es de esa partida: no queda pendiente. Cuáles
    partidas vigentes quedan pendientes y por qué (las que salieron de la rama modelo, las que
    quedaron fuera de los lotes, las que comparten lote con otra de su posición, las que llegaron
    con su lote a otro y las de una dentro de otra) lo dice `vigente.estado_de_las_partidas`; lo
    demás, que solo pinta esta lista (la liga a la fila de cada una), sale del árbol."""
    lectura = lectura or Lectura(presupuesto)
    contexto = lectura._contexto
    resultado = Pendientes()
    resultado.conceptos = _conceptos_sin_partida(contexto)
    resultado.por_lote = _por_lote(contexto, resultado.conceptos)
    resultado.retiradas = list(vigente.partidas_retiradas(presupuesto))
    la_rama = lectura.la_rama
    estado = vigente.estado_de_las_partidas(presupuesto, la_rama)
    causa = vigente.Causa
    resultado.fuera_de_la_rama_modelo = estado.con_causa(causa.SALIO_DE_LA_RAMA_MODELO)
    resultado.de_la_rama_sin_lote = estado.con_causa(causa.SALIO_DE_LA_RAMA_MODELO_SIN_LOTE)
    resultado.fuera_de_los_lotes = estado.con_causa(causa.FUERA_DE_LOS_LOTES)
    resultado.comparten_lote, resultado.llegaron_con_su_lote = (
        [PendienteEnSuLote(p, _enlace_a_su_fila(contexto, p)) for p in estado.con_causa(suya)]
        for suya in (causa.COMPARTE_LOTE, causa.LLEGO_CON_SU_LOTE)
    )
    resultado.anidadas = [Anidada(*par) for par in estado.anidadas]
    resultado.sin_partida_en_la_rama = [
        SinPartidaEnLaRama(p, _enlace_a_su_fila(contexto, p)) for p in la_rama.en_otro_lote
    ]
    return resultado


@dataclass(frozen=True)
class PendienteAlPublicar:
    """Una partida que quedará pendiente al publicar el árbol del archivo
    (`pendientes_al_publicar`): `partida`, con el lote y el lugar que tendrá en él, el lote que
    tiene hoy (`lote_de_hoy`; el último que tuvo, si está retirada) y por qué quedará pendiente,
    como lo dirá «Por revisar» (`causa`; None si solo queda dentro de otra o la contiene)."""

    partida: PartidaDeControl
    lote_de_hoy: Lote | None
    causa: vigente.Causa | None

    @property
    def cambia_de_lote(self) -> bool:
        """Si el archivo la pasa a otro lote: el de después no es el de hoy."""
        return self.partida.lote_id != (None if self.lote_de_hoy is None else self.lote_de_hoy.pk)

    @property
    def como_hoy(self) -> str:
        """«Cimentación · Entrega de Edificio 2»: la partida con su lote de hoy. Sin él, en un
        presupuesto con lotes (la retirada sin lote que el archivo trae de vuelta arriba de los
        lotes), con el rótulo `FUERA_DE_LOS_LOTES`, como «Por revisar» la ubica: «Cimentación ·
        Fuera de los lotes». En un presupuesto sin lotes, solo su nombre."""
        if self.lote_de_hoy is None and self.partida.presupuesto.nivel_de_lotificacion is not None:
            return f"{self.partida.nombre} · {FUERA_DE_LOS_LOTES}"
        return self.partida.en(self.lote_de_hoy)

    def __str__(self) -> str:
        """«Muros · de Entrega de Edificio 3 a Entrega de Edificio 1»; si no cambia de lote, como
        la partida, con el suyo. Sin lote, el rótulo `FUERA_DE_LOS_LOTES`."""
        if not self.cambia_de_lote:
            return str(self.partida)
        de, a = (
            FUERA_DE_LOS_LOTES if lote is None else lote.nombre
            for lote in (self.lote_de_hoy, self.partida.lote)
        )
        return f"{self.partida.nombre} · de {de} a {a}"


@dataclass(frozen=True)
class PendientesAlPublicar:
    """Lo que `pendientes_al_publicar` dice de las partidas al publicar el árbol del archivo: las
    que quedarán pendientes (`lista`), el lote de la rama modelo con que la regla las decidió
    (`lote_de_la_rama`) y, de las que quedarán vigentes, las de cada posición, para decir si una
    partida tendrá otra de su posición (`con_otra_de_su_posicion`)."""

    lista: list[PendienteAlPublicar]
    # El lote de la rama modelo tras la sucesión (`Sucesion.pasa_a`, si el archivo retira el de
    # hoy); None si no tiene.
    lote_de_la_rama: Lote | None
    # {clave de la posición (`vigente.clave_de_posicion`): pk de sus partidas vigentes al publicar}
    _de_cada_posicion: dict[int, set[int]]

    def con_otra_de_su_posicion(self, partida: PartidaDeControl) -> bool:
        """Si al publicar su posición tendrá otra partida vigente, en cualquier lote o sin él."""
        suyas = self._de_cada_posicion.get(vigente.clave_de_posicion(partida), set())
        return bool(suyas - {partida.pk})


def pendientes_al_publicar(
    presupuesto: Presupuesto, arbol: Arbol, cambio: Sucesion | None, que_vuelven: list[Lote]
) -> PendientesAlPublicar:
    """Las partidas que quedarán pendientes para control de obra al publicar el árbol del archivo
    (`versiones.arbol_del_archivo`), en su orden, para avisarlo antes de publicar, y, de las que
    quedarán vigentes, las de cada posición (`PendientesAlPublicar`). La regla es la
    de «Por revisar» (`vigente.estado_de_las_partidas`), que recibe cada partida con el lote y el
    lugar que tendrá en `arbol` (`_vigentes_al_publicar`) y la rama modelo como quedará tras la
    sucesión (`sucesion(presupuesto, arbol)`, que quien revisa calculó antes y pasa como
    `cambio`): la regla no tiene otra copia. Cada una lleva su lote de después y el de hoy, para
    decir si el archivo la mueve, y la causa que le da la regla, para la sección que la nombra; no
    se guarda ninguna.

    Entre las partidas de después van las réplicas que la publicación creará en los lotes nuevos
    y en los que el archivo trae de vuelta (`que_vuelven`, los de `lotificacion.que_vuelven`;
    `_replicas_que_naceran`), calculadas con lo mismo con que ella las crea
    (`_replicas_en_lotes`) y con la rama modelo tras la sucesión: así la regla ve el lote nuevo
    que quedará con dos partidas de una posición, la que el archivo le pasa y la réplica que nacerá
    en el renglón de esa posición. Cada una lleva su lote nuevo también como lote de hoy: no cambia
    de lote.

    Lo demás que la publicación hará con cada partida (desligar los conceptos que salen de su
    agrupador, el lote del que colgará) sí lo repite `_vigentes_al_publicar`: que la revisión y la
    publicación lean un solo cálculo del efecto de la versión quedó fuera de #600, salvo las
    réplicas de los lotes nuevos (#710). Por eso la revisión aún cuenta como ocupados por su
    partida los conceptos que la publicación desligará, y una réplica que caiga en uno no lo
    lleva."""
    contexto = _Contexto(presupuesto, arbol, por_crear=True)
    lote = vigente.rama_modelo(presupuesto).lote if cambio is None else cambio.pasa_a
    retirados = {r for r in _lotes_retirados_en(contexto) if r in arbol}
    de_hoy, suyos = _vigentes_al_publicar(contexto)

    def la_rama_con(partidas: list[PartidaDeControl]) -> vigente.RamaModelo:
        return vigente.RamaModelo.en_el_archivo(
            presupuesto, lote, partidas=partidas, arbol=arbol, retirados=retirados
        )

    for replica in _replicas_que_naceran(contexto, la_rama_con(list(de_hoy)), suyos, que_vuelven):
        de_hoy[replica] = replica.lote
    # En el orden del árbol, como las leerá «Por revisar»: las réplicas, en el lugar de su renglón.
    al_publicar = dict(sorted(de_hoy.items(), key=lambda par: par[0].orden))
    estado = vigente.estado_de_las_partidas(presupuesto, la_rama_con(list(al_publicar)))
    pendientes = estado.pendientes(al_publicar)
    de_cada_posicion: dict[int, set[int]] = {}
    for partida in al_publicar:
        de_cada_posicion.setdefault(vigente.clave_de_posicion(partida), set()).add(partida.pk)
    return PendientesAlPublicar(
        [
            PendienteAlPublicar(partida, lote_de_hoy, estado.causas.get(partida))
            for partida, lote_de_hoy in al_publicar.items()
            if partida.pk in pendientes
        ],
        lote,
        de_cada_posicion,
    )


def _vigentes_al_publicar(
    contexto: _Contexto,
) -> tuple[dict[PartidaDeControl, Lote | None], dict[PartidaDeControl, list[Nodo]]]:
    """Las partidas que quedarán vigentes al publicar el árbol de `contexto` (el del archivo), en
    su orden, como las daría `vigente.partidas` después, cada una con su lote de hoy y, aparte,
    con los renglones que ocupará: con el lote del que colgarán (`_Contexto.lote_de`, que lleva
    los lotes por crear, como `_recalcular_lotes`) y su lugar en el árbol (`orden` y `fin`); una
    de varios conceptos, sin los que el archivo saca de su agrupador, que se desligan
    (`_desligar`). Se leen aparte, con lo que las nombra, porque se les cambia el lote en
    memoria."""
    presupuesto, arbol = contexto.presupuesto, contexto.arbol
    salen = {n.renglon_id for n in _fuera_de_su_agrupador(arbol, _ligados(presupuesto))}
    ocupados = vigente.renglones_ocupados(
        PartidaDeControl.objects.filter(presupuesto=presupuesto).select_related(
            *vigente.para_nombrar(partida="")
        )
    )
    suyos: dict[PartidaDeControl, list[Nodo]] = {}
    for nodo in arbol:
        partida = ocupados.get(nodo.renglon_id)
        if partida is not None and nodo.renglon_id not in salen:
            suyos.setdefault(partida, []).append(nodo)
    de_hoy: dict[PartidaDeControl, Lote | None] = {}
    for partida, nodos in suyos.items():
        de_hoy[partida] = partida.lote
        _con_su_lugar(partida, arbol, nodos)
        partida.lote = contexto.lote_de(arbol.nodo(partida.renglon_o_agrupador_id))
    return de_hoy, suyos


def _replicas_que_naceran(
    contexto: _Contexto,
    la_rama: vigente.RamaModelo,
    vigentes: Mapping[PartidaDeControl, list[Nodo]],
    que_vuelven: list[Lote],
) -> list[PartidaDeControl]:
    """Las réplicas que la publicación creará en los lotes nuevos del árbol del archivo
    (`_Contexto.por_crear`) y en los que trae de vuelta (`que_vuelven`), calculadas como ella las
    crea (`_replicas_en_lotes`), para que la regla las vea con las demás partidas. Cada una, sin
    guardar: con un pk negativo, que no choca con el de ninguna partida (como los lotes por crear),
    su lote, su lugar en el árbol y,
    para nombrarla, el renglón del archivo en que nacerá (el agrupador, la de varios conceptos):
    uno que el archivo trae nuevo no está en la base."""
    arbol = contexto.arbol
    en_lotes = _replicas_en_lotes(contexto, la_rama, vigentes, contexto.por_crear, que_vuelven)
    replicas = en_lotes.por_guardar
    for numero, (replica, nodos) in enumerate(replicas, start=1):
        replica.pk = -numero
        if replica.es_de_varios_conceptos:
            replica.agrupador = _renglon_del_archivo(arbol, arbol.nodo(replica.agrupador_id))
        else:
            replica.renglon = _renglon_del_archivo(arbol, nodos[0])
        _con_su_lugar(replica, arbol, nodos)
    return [replica for replica, _ in replicas]


def _renglon_del_archivo(arbol: Arbol, nodo: Nodo, *, con_su_agrupador: bool = True) -> Renglon:
    """El `Renglon` de un nodo del árbol del archivo, sin guardar, con lo que nombra a una partida
    (`PartidaDeControl.nombre`): su tipo, su clave, su descripción y, el de un concepto, su
    agrupador como padre (`Arbol.agrupador_de`), que lo nombra. El de un renglón que el archivo
    trae nuevo lleva su llave negativa (`versiones.arbol_del_archivo`)."""
    agrupador = arbol.agrupador_de(nodo) if con_su_agrupador else None
    return Renglon(
        pk=nodo.renglon_id,
        opus_id=nodo.opus_id,
        tipo=nodo.tipo,
        clave=nodo.clave,
        descripcion=nodo.descripcion,
        padre=(
            None
            if agrupador is None
            else _renglon_del_archivo(arbol, agrupador, con_su_agrupador=False)
        ),
    )


def _con_su_lugar(partida: PartidaDeControl, arbol: Arbol, nodos: list[Nodo]) -> None:
    """Le pone a la partida su lugar en `arbol`, como lo trae `vigente.partidas`: `orden`, el del
    primero de los renglones que ocupa en él (`nodos`, en el orden del árbol), y `fin`, el del
    último que cuelga de ellos."""
    partida.orden = arbol.lugar(nodos[0])[0]
    partida.fin = max(arbol.lugar(nodo)[1] for nodo in nodos)


def _enlace_a_su_fila(contexto: _Contexto, partida: PartidaDeControl) -> str:
    """La pantalla de partidas en la rama de su lote, en la fila de su agrupador."""
    nodo = contexto.arbol.nodo(partida.renglon_o_agrupador_id)
    pantalla = reverse("presupuesto:partidas", args=[contexto.presupuesto.pk])
    ancla = ancla_en_la_rama(contexto.arbol.agrupador_de(nodo) or nodo)
    return f"{pantalla}?lote={partida.lote_id}#{ancla}"


def conceptos_sin_partida(presupuesto: Presupuesto) -> list[ConceptoSinPartida]:
    """Los conceptos de la versión vigente que no cuelgan de ninguna partida (por lote): lo
    primero de `pendientes`, sin revisar las partidas."""
    return _conceptos_sin_partida(_Contexto(presupuesto))


def _conceptos_sin_partida(contexto: "_Contexto") -> list[ConceptoSinPartida]:
    return [
        ConceptoSinPartida(nodo, contexto.lote_de(nodo), contexto.arbol.agrupador_de(nodo))
        for nodo in contexto.arbol.sueltos(contexto.ocupados)
        if nodo.es_concepto
    ]


def sin_partida_por_lote(
    presupuesto: Presupuesto, *, sin_porcentaje: bool = False
) -> list[LoteSinPartida]:
    """Los conceptos sin partida (`conceptos_sin_partida`) por lote, en el orden de
    los lotes y lo de fuera de los lotes al final, y dentro de cada lote por agrupador, en el
    orden del árbol. Cada agrupador trae el enlace a su fila en la rama de partidas. Sin lotes,
    un solo grupo, «Sin partida», con los agrupadores de todo el árbol.

    Con `sin_porcentaje`, el nodo de cada concepto trae su importe sin lo que va en `(%)mo` (la
    bolsa de la obra; `versiones.sin_porcentaje`), como el renglón «Sin partida de control» del
    reporte de costo: así suman lo mismo."""
    contexto = _Contexto(presupuesto)
    conceptos = _conceptos_sin_partida(contexto)
    if sin_porcentaje and conceptos:
        sin = {
            n.renglon_id: n
            for n in versiones.sin_porcentaje(
                versiones.vigente_de(presupuesto), [c.nodo for c in conceptos]
            )
        }
        conceptos = [replace(c, nodo=sin[c.nodo.renglon_id]) for c in conceptos]
    return _por_lote(contexto, conceptos)


def _por_lote(contexto: _Contexto, conceptos: list[ConceptoSinPartida]) -> list[LoteSinPartida]:
    sin_lotes = contexto.nivel_de_lotificacion is None
    orden = [
        contexto.lotes[n.renglon_id]
        for n in contexto.arbol.lotes(contexto.nivel_de_lotificacion)
        if n.renglon_id in contexto.lotes
    ]
    pantalla = reverse("presupuesto:partidas", args=[contexto.presupuesto.pk])
    resultado = []
    for del_lote in agrupar(conceptos, lambda c: c.lote, orden=orden):
        lote = del_lote.clave
        if lote is not None:
            etiqueta, rama = lote.nombre, f"{pantalla}?lote={lote.pk}"
        elif sin_lotes:
            etiqueta, rama = SIN_PARTIDA, pantalla
        else:
            etiqueta, rama = FUERA_DE_LOS_LOTES, None  # Ninguna rama los muestra.
        agrupadores = [
            AgrupadorSinPartida(
                grupo.clave,
                _etiqueta_del_agrupador(contexto, grupo.clave, lote),
                f"{rama}#{ancla_en_la_rama(grupo.clave)}" if rama and grupo.clave else None,
                grupo.filas,
            )
            for grupo in agrupar(del_lote.filas, lambda c: c.agrupador)
        ]
        resultado.append(LoteSinPartida(lote, etiqueta, agrupadores))
    return resultado


def _etiqueta_del_agrupador(contexto: _Contexto, agrupador: Nodo | None, lote: Lote | None) -> str:
    """Su clave y su ruta desde debajo del lote (o del catálogo): «MURO N1»; el propio lote, si
    los conceptos cuelgan directo de él."""
    if agrupador is None:
        return ""
    ruta = contexto.arbol.ruta_en_el_lote(agrupador, lote and lote.renglon_id) or [agrupador]
    nombre = " › ".join(n.descripcion for n in ruta)
    return " ".join(p for p in (agrupador.clave, nombre) if p)


@dataclass(frozen=True)
class Marca:
    """De qué partida de control es un renglón de la versión vigente. `propia`: el renglón es
    la partida; si no, está en `partida` (es uno de los conceptos de una partida de varios
    conceptos, o cuelga de la más cercana que lo contiene) o, sin `partida`, es un concepto
    suelto: no se puede requisitar."""

    partida: PartidaDeControl | None
    propia: bool = False


def marcas(presupuesto: Presupuesto, arbol: Arbol, renglon) -> dict[int, Marca]:
    """La marca del renglón (`Renglon`, `Nodo` o id) del árbol vigente (`arbol`) y la de cada uno
    de sus hijos, por id del `Renglon`. Un agrupador que no es partida ni cuelga de una no lleva
    marca: puede contener partidas. Lee solo las partidas que ocupan lo que cuelga del renglón y
    sus ancestros (`_alrededor`), no todas."""
    nodo = arbol.nodo(renglon)
    por_renglon = _alrededor(presupuesto, arbol, nodo)
    resultado = {}
    for uno in [nodo, *arbol.hijos(nodo)]:
        if marca := _marca(arbol, uno, por_renglon):
            resultado[uno.renglon_id] = marca
    return resultado


def _alrededor(presupuesto: Presupuesto, arbol: Arbol, nodo: Nodo) -> dict[int, PartidaDeControl]:
    """Las partidas vigentes que ocupan el renglón, lo que cuelga de él o sus ancestros, por los
    renglones que ocupan: las que `_marca` y `Arbol.contenidas` necesitan para él y sus hijos
    (la más cercana que los contiene puede ser un ancestro)."""
    ancestros = [n.renglon_id for n in arbol.ancestros(nodo)]
    return vigente.partidas_alrededor(presupuesto, nodo.renglon_id, ancestros)


def _marca(arbol: Arbol, nodo: Nodo, por_renglon: Mapping[int, PartidaDeControl]) -> Marca | None:
    if nodo.renglon_id in por_renglon:
        # Un concepto de una partida de varios conceptos está en ella; no es la partida.
        partida = por_renglon[nodo.renglon_id]
        return Marca(partida, propia=partida.renglon_id == nodo.renglon_id)
    if contenedora := arbol.contenedora(nodo, por_renglon):
        return Marca(por_renglon[contenedora.renglon_id])
    if nodo.es_concepto:
        return Marca(None)
    return None


@dataclass(frozen=True)
class ExplosionPorPartida:
    """De qué partida de control viene la explosión de un renglón de la versión vigente.

    Si el renglón es una partida o cuelga de una, toda su explosión es de ella: `duena` es esa
    `Marca` y no hay más. Si no, `partidas` son las partidas que cuelgan de él, en el orden del
    árbol, con su explosión (lo de una anidada cuenta en ella, no en la que la contiene:
    `vigente.explosion_de_las_leidas`), y `sin_partida`, la de sus conceptos que ninguna cubre."""

    duena: Marca | None = None
    partidas: list[tuple[PartidaDeControl, list[versiones.InsumoExplotado]]] = field(
        default_factory=list
    )
    sin_partida: list[versiones.InsumoExplotado] = field(default_factory=list)


def explosion_por_partida(presupuesto: Presupuesto, arbol: Arbol, renglon) -> ExplosionPorPartida:
    """La explosión del renglón (`Renglon`, `Nodo` o id) del árbol vigente (`arbol`), por partida
    de control. Un renglón sin partidas ni partida dueña no la reparte: todo es sin partida."""
    nodo = arbol.nodo(renglon)
    por_renglon = _alrededor(presupuesto, arbol, nodo)
    marca = _marca(arbol, nodo, por_renglon)
    if marca is not None and marca.partida is not None:
        return ExplosionPorPartida(duena=marca)
    contenidas = arbol.contenidas(nodo, por_renglon)
    if not contenidas:
        return ExplosionPorPartida()
    # Los renglones ocupados que cuelgan de él, con su partida: todas las que cuelgan de él, ya
    # leídas, con las que se explotan sin releerlas.
    ocupados = {n.renglon_id: por_renglon[n.renglon_id] for n in contenidas}
    elegidas = list(dict.fromkeys(ocupados.values()))
    version = versiones.vigente_de(presupuesto)
    explosiones = {
        p.pk: e for p, e in vigente.explosion_de_las_leidas(version, arbol, ocupados).items()
    }
    sin_partida = versiones.explosiones_en(version, [nodo], sin=contenidas).get(nodo.renglon_id, [])
    return ExplosionPorPartida(
        partidas=[(p, explosiones[p.pk]) for p in elegidas if explosiones.get(p.pk)],
        sin_partida=sin_partida,
    )
