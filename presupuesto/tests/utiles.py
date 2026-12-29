"""Archivos del importador y publicaciones para las pruebas de cualquier app."""

from collections.abc import Iterable, Iterator, Mapping
from contextlib import contextmanager
from decimal import Decimal as D
from types import SimpleNamespace
from typing import NamedTuple

from django.contrib.auth import get_user_model
from django.urls import reverse

from obras.tests.utiles import asignar, crear_administrador, crear_obra, crear_usuario
from presupuesto import ficha_del_lote, lotificacion, partidas, vigente
from presupuesto.models import PartidaDeControl, Presupuesto, Renglon, RenglonDeVersion, Version
from presupuesto.opus.archivo import escribir
from presupuesto.opus.armado import armar
from presupuesto.publicacion import (
    Publicacion,
    publicar,
    registrar_saldo_inicial_abierto,
    subir,
)
from presupuesto.tests import opus_sintetico
from presupuesto.tipo_de_presupuesto import URBANIZACION, VIVIENDA


def clasificar(obra, lotes) -> None:
    """Los tres primeros lotes en sus manzanas y etapas: el 1 en la Manzana 2 y la Primera etapa,
    el 2 en la Manzana 10 sin etapa y el 3 en la Manzana 2 sin etapa (la Manzana 2 no es
    consecutiva en el orden de los lotes, y «Manzana 2» va antes que «Manzana 10» aunque el texto
    diga lo contrario); los demás sin ficha."""
    dos = ficha_del_lote.nueva_manzana(obra, "Manzana 2")
    diez = ficha_del_lote.nueva_manzana(obra, "Manzana 10")
    primera = ficha_del_lote.nueva_etapa(obra, "Primera etapa")
    ficha_del_lote.cambiar(lotes[0], manzana=dos, etapa=primera)
    ficha_del_lote.cambiar(lotes[1], manzana=diez, etapa=None)
    ficha_del_lote.cambiar(lotes[2], manzana=dos, etapa=None)


def renglon_de_opus(presupuesto, opus_id: int) -> Renglon:
    """El renglón (identidad estable) con ese ID de Opus, para elegir partidas en las pruebas de
    cualquier app (`Renglon.DoesNotExist` si nunca se publicó)."""
    return Renglon.objects.get(presupuesto=presupuesto, opus_id=opus_id)


def medir(presupuesto, opus_id: int, cantidad: str, unidad: str) -> None:
    """La cantidad y la unidad del concepto con ese ID de Opus en la versión vigente, como si Opus
    las trajera: su medida del avance (ADR 0031)."""
    la_vigente = Presupuesto.objects.get(pk=presupuesto.pk).vigente_id
    RenglonDeVersion.objects.filter(
        version=la_vigente, renglon=renglon_de_opus(presupuesto, opus_id)
    ).update(cantidad=D(cantidad), unidad=unidad)


def partida_de_opus(opus_id: int) -> PartidaDeControl:
    """La partida de control del renglón con ese ID de Opus, en una prueba de una sola obra."""
    return PartidaDeControl.objects.get(renglon__opus_id=opus_id)


def con_etiqueta(partida: PartidaDeControl, etiqueta: str) -> PartidaDeControl:
    """La partida con su etiqueta de ubicación cambiada a `etiqueta` directo en la base, releída
    como la leen las pantallas (`vigente.partidas`, con lo de nombrarla)."""
    PartidaDeControl.objects.filter(pk=partida.pk).update(etiqueta=etiqueta)
    (leida,) = vigente.partidas(partida.presupuesto, solo=[partida.pk])
    return leida


def etiqueta_y_nombre_corto(*opus_ids: int) -> list[tuple[str, str]]:
    """La etiqueta y el nombre corto de la partida de cada uno de esos renglones."""
    return [(p.etiqueta, p.nombre_corto) for p in map(partida_de_opus, opus_ids)]


def de_cada_posicion(presupuesto) -> dict[str, list[int]]:
    """{nombre de la posición: los ID de Opus de sus partidas, en el orden del árbol}."""
    return {
        posicion.nombre: [p.renglon.opus_id for p in posicion.partidas]
        for posicion in vigente.posiciones(presupuesto)
    }


def pantalla_de_partidas(presupuesto, lote=None) -> str:
    """La pantalla de partidas de control, en la rama modelo o en la de `lote`."""
    return reverse("presupuesto:partidas", args=[presupuesto.pk]) + (
        f"?lote={lote.pk}" if lote else ""
    )


def con_control_de_obra(client, escenario):
    """El escenario (`escenario(obra, usuario)`, que devuelve el presupuesto) en una obra, con
    control de obra en la pantalla: (presupuesto, sus lotes por el ID de Opus de su renglón)."""
    obra = crear_obra()
    usuario = crear_usuario("de-la-obra")
    asignar(usuario, "control-de-obra", obra)
    presupuesto = escenario(obra, usuario)
    client.force_login(usuario)
    return presupuesto, {lote.renglon.opus_id: lote for lote in vigente.lotes(presupuesto)}


_FUENTES_DE_USOS = {
    "partidas": partidas._usos_de_partidas,
    "posiciones": partidas._ligas_de_posiciones,
    "lotes": lotificacion._usos_de_lotes,
}


@contextmanager
def usos_dobles(de: str, *fuentes: str) -> Iterator[dict[str, set[int]]]:
    """Dobles de las fuentes de usos (`presupuesto.usos`) de las partidas, las ligas de las
    posiciones o los lotes (`de`: «partidas», «posiciones» o «lotes»), p. ej. «requisiciones» y
    «avance»: {fuente: pk de los que tienen algo cargado}, que la prueba llena. Al salir, quedan
    las reales (las de compras, avance…)."""
    registro = _FUENTES_DE_USOS[de]
    reales = {fuente: registro._fuentes.get(fuente) for fuente in fuentes}
    cargados: dict[str, set[int]] = {fuente: set() for fuente in fuentes}
    for fuente, pks in cargados.items():
        registro.registrar(fuente, lambda cosas, pks=pks: [c.pk for c in cosas if c.pk in pks])
    try:
        yield cargados
    finally:
        for fuente, real in reales.items():
            registro.registrar(fuente, real)


@contextmanager
def saldo_inicial_doble(*, abierto: bool | None) -> Iterator[None]:
    """Un doble de la fuente del saldo inicial de avance de la revisión antes de publicar
    (`publicacion.registrar_saldo_inicial_abierto`, la que registra el avance): toda obra lo tiene
    abierto (`True`) o no (`False`); con None, sin fuente. Al salir, queda la real."""
    real = registrar_saldo_inicial_abierto(None if abierto is None else lambda obra: abierto)
    try:
        yield
    finally:
        registrar_saldo_inicial_abierto(real)


def archivo_sintetico(**cambios) -> bytes:
    """El archivo del importador del respaldo sintético (`opus_sintetico.tablas(**cambios)`)."""
    return escribir(armar(opus_sintetico.tablas(**cambios)))


def recursos_con(clave: str, **campos) -> list[dict]:
    """Los recursos del sintético con `campos` cambiados en el de esa clave."""
    recursos = opus_sintetico.recursos()
    for recurso in recursos:
        if recurso["Clave"] == clave:
            recurso.update(campos)
    return recursos


def modificado_en_opus(**cambios) -> bytes:
    """El sintético tras una modificación en Opus del mismo archivo: Edificio 3 pierde «Muros»
    (renglón 31 y su concepto 32) y Edificio 1 gana un muro de 10 m2 (renglón 40). `cambios`, las
    demás tablas que cambien (`recursos=`)."""
    renglones = [
        r for r in opus_sintetico.renglones() if r["RenglonDePresupuestoId"] not in (31, 32)
    ]
    muro_nuevo = dict(next(r for r in renglones if r["RenglonDePresupuestoId"] == 22))
    muro_nuevo.update(RenglonDePresupuestoId=40, Indice=2, Cantidad=D("10"), Total=D("1134.00"))
    proyecto = {**opus_sintetico.tablas().proyecto, "ImporteTotal": D("50288.40")}
    return archivo_sintetico(renglones=[*renglones, muro_nuevo], proyecto=proyecto, **cambios)


def muros_del_3_de_vuelta() -> bytes:
    """El sintético tras `modificado_en_opus` y otra modificación en Opus: Edificio 3 recupera
    «Muros» (31 y su concepto 32), y el muro 40 del Edificio 1 se cambia por otro de 10 m2 (renglón
    41). Contra `modificado_en_opus`, 3 renglones nuevos (31, 32 y 41) y 1 retirado (40)."""
    renglones = opus_sintetico.renglones()
    muro_nuevo = dict(next(r for r in renglones if r["RenglonDePresupuestoId"] == 22))
    muro_nuevo.update(RenglonDePresupuestoId=41, Indice=2, Cantidad=D("10"), Total=D("1134.00"))
    proyecto = {**opus_sintetico.tablas().proyecto, "ImporteTotal": D("54824.40")}
    return archivo_sintetico(renglones=[*renglones, muro_nuevo], proyecto=proyecto)


def cimentacion_del_3_en_el_edificio_4(*, arriba: int | None = None) -> bytes:
    """Como `muros_del_3_en_el_edificio_4`, pero lo que queda en el 4 es la «Cimentación» del 3
    (33, con su concepto 34): el Edificio 3 (30, con su «Muros», 31 y 32) cambia por el 4 (50, 51
    y 52), así que el lote del 3 se retira y su «Cimentación» sigue vigente, en el lote nuevo. Con
    `arriba`, en la misma versión, ese agrupador de otro edificio sube arriba de los lotes
    (`arriba_de_los_lotes`)."""
    renglones = []
    for renglon in opus_sintetico.renglones():
        rid = renglon["RenglonDePresupuestoId"]
        if rid in (30, 31, 32):
            renglon = {**renglon, "RenglonDePresupuestoId": rid + 20}
            if renglon["RenglonPadreId"] != 3:
                renglon["RenglonPadreId"] += 20
            if rid == 30:
                renglon["Descripcion"] = "Entrega de Edificio 4"
        elif rid == 33:
            renglon = {**renglon, "RenglonPadreId": 50}
        renglones.append(renglon)
    if arriba is not None:
        subir_arriba_de_los_lotes(renglones, arriba)
    return archivo_sintetico(renglones=renglones)


def edificio_4_en_lugar_del_3() -> bytes:
    """El sintético tras quitar en Opus el Edificio 3 (30-34) y agregar el 4 (50-54), igual."""
    return archivo_sintetico(renglones=renglones_con_el_4_en_lugar_del_3())


def renglones_con_el_4_en_lugar_del_3() -> list[dict]:
    """Los renglones de `edificio_4_en_lugar_del_3`, para otro archivo (`de_otro_archivo`)."""
    renglones = []
    for renglon in opus_sintetico.renglones():
        rid = renglon["RenglonDePresupuestoId"]
        if 30 <= rid <= 34:
            renglon = {**renglon, "RenglonDePresupuestoId": rid + 20}
            if renglon["RenglonPadreId"] != 3:
                renglon["RenglonPadreId"] += 20
            if rid == 30:
                renglon["Descripcion"] = "Entrega de Edificio 4"
        renglones.append(renglon)
    return renglones


def sin_el_edificio_1() -> bytes:
    """El sintético tras quitar en Opus la «Entrega de Edificio 1» entera (renglones 20 a 24): su
    lote se retira, con sus partidas, y los totales quedan en la suma de lo que sigue."""
    renglones = con_totales(
        [r for r in opus_sintetico.renglones() if not 20 <= r["RenglonDePresupuestoId"] <= 24]
    )
    raiz = next(r for r in renglones if r["RenglonPadreId"] is None)
    return archivo_sintetico(
        renglones=renglones,
        proyecto={**opus_sintetico.tablas().proyecto, "ImporteTotal": raiz["Total"]},
    )


def edificio_2_antes_que_el_1() -> bytes:
    """El sintético tras poner en Opus la «Entrega de Edificio 2» (renglón 10) antes que la del 1
    (20), sin quitar nada: cambia el orden del árbol."""
    renglones = opus_sintetico.renglones()
    indices = {10: 1, 20: 2}
    for renglon in renglones:
        if renglon["RenglonDePresupuestoId"] in indices:
            renglon["Indice"] = indices[renglon["RenglonDePresupuestoId"]]
    return archivo_sintetico(renglones=renglones)


# Un concepto directo en «Presupuesto» (renglón 2), antes de «Vivienda vertical»: arriba del
# nivel de los lotes (2), fuera de todos. 10 de Firme (702) a $111.34.
FUERA_DE_LOS_LOTES = 40


def con_un_concepto_fuera_de_los_lotes(renglones: list[dict] | None = None) -> bytes:
    """El sintético (o sus `renglones` cambiados) con el concepto `FUERA_DE_LOS_LOTES` al
    principio del árbol, antes de todos los lotes; la raíz, «Presupuesto» y la hoja suman su
    importe."""
    renglones = list(opus_sintetico.renglones() if renglones is None else renglones)
    importe = D("1113.40")
    concepto = {
        **next(r for r in renglones if r["RenglonDePresupuestoId"] == 24),
        "RenglonDePresupuestoId": FUERA_DE_LOS_LOTES,
        "RenglonPadreId": 2,
        "Indice": 0,
        "Nivel": 1,
        "Cantidad": D("10"),
        "Total": importe,
    }
    renglones = [
        {**r, "Total": r["Total"] + importe} if r["RenglonDePresupuestoId"] in (1, 2) else r
        for r in renglones
    ]
    donde = next(i for i, r in enumerate(renglones) if r["RenglonDePresupuestoId"] == 3)
    proyecto = opus_sintetico.tablas().proyecto
    return archivo_sintetico(
        renglones=[*renglones[:donde], concepto, *renglones[donde:]],
        proyecto={**proyecto, "ImporteTotal": proyecto["ImporteTotal"] + importe},
    )


def muros_del_3_en_el_edificio_4(
    *, fuera_de_los_lotes: bool = False, arriba: int | None = None
) -> bytes:
    """El sintético tras cambiar en Opus el Edificio 3 (30, 33, 34) por el 4 (50, 53, 54) sin
    tocar su «Muros» (31, con su concepto 32), que queda en el 4: con lotes, el lote del
    Edificio 3 se retira y la partida sigue vigente, en el lote nuevo. Con `fuera_de_los_lotes`,
    también con el concepto de `con_un_concepto_fuera_de_los_lotes`; con `arriba`, en la misma
    versión, ese agrupador de otro edificio sube arriba de los lotes (`arriba_de_los_lotes`)."""
    renglones = []
    for renglon in opus_sintetico.renglones():
        rid = renglon["RenglonDePresupuestoId"]
        if rid in (30, 33, 34):
            renglon = {**renglon, "RenglonDePresupuestoId": rid + 20}
            if renglon["RenglonPadreId"] != 3:
                renglon["RenglonPadreId"] += 20
            if rid == 30:
                renglon["Descripcion"] = "Entrega de Edificio 4"
        elif rid == 31:
            renglon = {**renglon, "RenglonPadreId": 50}
        renglones.append(renglon)
    if arriba is not None:
        subir_arriba_de_los_lotes(renglones, arriba)
    if fuera_de_los_lotes:
        return con_un_concepto_fuera_de_los_lotes(renglones)
    return archivo_sintetico(renglones=renglones)


def con_tabique_en_la_explosion(
    unidad: str = "pza", *, descripcion: str = "Tabique rojo recocido", costo: str = "6"
) -> bytes:
    """El sintético con tabique (MAT-TAB, en `unidad`) en lugar de la arena: Muros de cada edificio
    lleva 40 (50 × 0.02 × 40), y a $6.00 los importes no cambian."""
    componentes = [
        c | {"Cantidad": D("50")} if c["RecursoId"] == 102 else c
        for c in opus_sintetico.componentes()
    ]
    recursos = recursos_con(
        "MAT-ARE",
        Clave="MAT-TAB",
        Descripcion=descripcion,
        UnidadMedida=unidad,
        CostoUnitario=D(costo),
    )
    return archivo_sintetico(recursos=recursos, componentes=componentes)


def con_unidades_de_opus(unidades_de_opus: Mapping[str, str]) -> bytes:
    """El sintético con la unidad de Opus de cada clave de `unidades_de_opus` cambiada."""
    recursos = opus_sintetico.recursos()
    for recurso in recursos:
        recurso["UnidadMedida"] = unidades_de_opus.get(recurso["Clave"], recurso["UnidadMedida"])
    return archivo_sintetico(recursos=recursos)


def con_jornales_distintos(**cambios) -> bytes:
    """El sintético con la cuadrilla del muro (210) de 1.3 jornales de albañil y 0.5 de peón, al
    mismo costo ($650 + $150 = $800): las dos categorías, de FSR distintos, traen además jornales
    distintos. Por m2 de muro, 0.13 jornales de albañil y 0.05 de peón."""
    componentes = [c for c in opus_sintetico.componentes() if c["MatrizDeRecursosId"] != 210] + [
        opus_sintetico.linea(210, 201, "1.3", "650"),
        opus_sintetico.linea(210, 202, "0.5", "150"),
    ]
    return archivo_sintetico(**{"componentes": componentes, **cambios})


def de_otro_archivo(nombre: str = "Urbanización sintética", **cambios) -> bytes:
    """El sintético como si viniera de otro archivo de Opus (otro fork, otro nombre)."""
    tablas = opus_sintetico.tablas()
    respaldo = {**tablas.respaldo, "RecoveryForkID": "7E2A9C4B-0000-4000-8000-0000000000AA"}
    proyecto = {**tablas.proyecto, "Nombre": nombre}
    return archivo_sintetico(**{"respaldo": respaldo, "proyecto": proyecto, **cambios})


# Los forks de otros archivos de Opus de la misma obra (el de `de_otro_archivo` termina en AA).
FORK_DE_UN_TERCERO = "7E2A9C4B-0000-4000-8000-0000000000BB"
_FORK_SIN_EL_PEON = "7E2A9C4B-0000-4000-8000-0000000000CC"
_FORK_CON_FIERRERO = "7E2A9C4B-0000-4000-8000-0000000000DD"


def _respaldo_de(fork: str) -> dict:
    """El respaldo del sintético como si fuera de otro archivo de Opus: con ese fork."""
    return {**opus_sintetico.tablas().respaldo, "RecoveryForkID": fork}


def de_un_tercer_archivo(nombre: str, fork: str = FORK_DE_UN_TERCERO, **cambios) -> bytes:
    """Como `de_otro_archivo`, de un tercer archivo de Opus (otro fork)."""
    return de_otro_archivo(nombre, **{"respaldo": _respaldo_de(fork), **cambios})


class _DeLosCuatro(NamedTuple):
    fork: str  # el de su propio archivo de Opus
    nivel_de_lotificacion: int | None  # su tipo: None, urbanización


# Los cuatro presupuestos del orden común (spec #572), en el orden en que se dan de alta: el
# alfabético, el de alta y el común dan tres resultados distintos.
CUATRO_PRESUPUESTOS = {
    "Prototipo 10": _DeLosCuatro("7E2A9C4B-0000-4000-8000-0000000000E1", 2),
    "Banquetas": _DeLosCuatro("7E2A9C4B-0000-4000-8000-0000000000E2", None),
    "Accesos": _DeLosCuatro("7E2A9C4B-0000-4000-8000-0000000000E3", None),
    "Prototipo 2": _DeLosCuatro("7E2A9C4B-0000-4000-8000-0000000000E4", 2),
}
# Los mismos como los lista la app: la vivienda antes que la urbanización y, en cada tipo, por
# nombre en orden natural. Lo que afirma cada prueba de orden de una pantalla.
EN_EL_ORDEN_COMUN = ["Prototipo 2", "Prototipo 10", "Accesos", "Banquetas"]

# Las partidas de control que eligen los ayudantes en el sintético, por ID de Opus: en la
# vivienda (lotes en el nivel 2), Muros y Cimentación de la rama modelo; en la urbanización, los
# tres edificios.
PARTIDAS_DE_CADA_TIPO = {VIVIENDA: (21, 23), URBANIZACION: (10, 20, 30)}


def elegir_las_de_su_tipo(quien, presupuesto) -> None:
    """Elige en el sintético recién publicado las partidas de control de su tipo
    (`PARTIDAS_DE_CADA_TIPO`)."""
    elegidos = [renglon_de_opus(presupuesto, i) for i in PARTIDAS_DE_CADA_TIPO[presupuesto.tipo]]
    partidas.elegir(quien, presupuesto, elegidos)


def arboleda(*, con_partidas: bool = True, **opciones) -> SimpleNamespace:
    """Arboleda sintético, como el de las pruebas de compras (`compras.tests.utiles.arboleda`), que
    presupuesto no importa: «Bosques Arboleda» con el sintético publicado con lotes en el nivel 2
    (o con `opciones` de publicar), un usuario de cada rol de la obra (`control`, `residente`,
    `compras` y `direccion`) y, con `con_partidas`, las partidas de su tipo elegidas por control
    de obra (`elegir_las_de_su_tipo`). Devuelve también `obra` y `presupuesto`."""
    obra = crear_obra("Bosques Arboleda")
    opciones.setdefault("nivel_de_lotificacion", 2)
    presupuesto = publicar_sintetico(obra, **opciones).presupuesto
    usuarios = {}
    for rol in ("control-de-obra", "residente", "compras", "direccion"):
        nombre = rol.split("-")[0]
        usuarios[nombre] = crear_usuario(nombre)
        asignar(usuarios[nombre], rol, obra)
    if con_partidas:
        elegir_las_de_su_tipo(usuarios["control"], presupuesto)
    return SimpleNamespace(obra=obra, presupuesto=presupuesto, **usuarios)


def publicar_arboleda(
    obra, *, nivel: int | None = 2, partidas_en: Iterable[int] = ()
) -> Presupuesto:
    """«Arboleda», el nombre que dicen los mensajes del nivel de lotificación: el sintético
    publicado en `obra` con lotes en el `nivel` (None: sin lotes) y partidas de control en los
    renglones `partidas_en` (ID de Opus), replicadas en sus lotes: «Muros» del Edificio 1 (21) da
    3 con lotes en el nivel 2, una por edificio, y 1 sin lotes."""
    presupuesto = publicar_sintetico(
        obra, nivel_de_lotificacion=nivel, nombre="Arboleda"
    ).presupuesto
    if partidas_en:
        renglones = [renglon_de_opus(presupuesto, i) for i in partidas_en]
        partidas.elegir(crear_administrador("control"), presupuesto, renglones)
    return presupuesto


def respaldo_de_los_cuatro(nombre: str) -> dict:
    """El respaldo del archivo de Opus de uno de los cuatro (su fork), para publicarle otra
    versión con un archivo que arma otro ayudante:
    `publicar_sintetico(obra, modificado_en_opus(respaldo=respaldo_de_los_cuatro("Accesos")))`."""
    return _respaldo_de(CUATRO_PRESUPUESTOS[nombre].fork)


def archivo_de_los_cuatro(nombre: str, **cambios) -> bytes:
    """El archivo de Opus de uno de los cuatro: el sintético con su nombre y su fork. Con
    `cambios` (`renglones=`, `mano_de_obra=`), otra versión suya:
    `publicar_sintetico(obra, archivo_de_los_cuatro("Prototipo 10", renglones=…))`."""
    return de_otro_archivo(nombre, respaldo=respaldo_de_los_cuatro(nombre), **cambios)


def de_los_cuatro_presupuestos(
    obra, *nombres: str, control=None, **cambios
) -> dict[str, Presupuesto]:
    """Publica en `obra` los cuatro presupuestos del orden común, en su orden de alta
    (`CUATRO_PRESUPUESTOS`): «Prototipo 10» (vivienda), «Banquetas» (urbanización), «Accesos»
    (urbanización) y «Prototipo 2» (vivienda). Con `nombres`, solo esos de los cuatro, escritos
    en ese mismo orden de alta (en otro se rechaza: la llamada diría un orden que no es). Cada
    uno es el sintético de su propio archivo de Opus; la vivienda, con lotes en el nivel 2. Con
    `control` (quien elige), cada uno trae partidas de control. `cambios` va a cada archivo
    (`archivo_de_los_cuatro`; con `mano_de_obra=[]`, sin salario base). Devuelve {nombre:
    presupuesto}, en el orden de alta."""
    pedidos = list(nombres or CUATRO_PRESUPUESTOS)
    if desconocidos := set(pedidos) - set(CUATRO_PRESUPUESTOS):
        raise ValueError(f"No es de los cuatro presupuestos: {sorted(desconocidos)}")
    de_alta = [nombre for nombre in CUATRO_PRESUPUESTOS if nombre in pedidos]
    if pedidos != de_alta:
        raise ValueError(f"Se dan de alta en este orden: {de_alta}; se pidieron {pedidos}")
    publicados = {}
    for nombre in de_alta:
        nivel = CUATRO_PRESUPUESTOS[nombre].nivel_de_lotificacion
        contenido = archivo_de_los_cuatro(nombre, **cambios)
        presupuesto = publicar_sintetico(obra, contenido, nivel_de_lotificacion=nivel).presupuesto
        if control is not None:
            elegir_las_de_su_tipo(control, presupuesto)
        publicados[nombre] = presupuesto
    return publicados


# El salario de una categoría en la tabla `ManoDeObra`: (salario base, FSR), o None sin su fila.
Salario = tuple[str, str] | None


class Copia(NamedTuple):
    """Otro recurso de Opus con la clave de uno del sintético (`de`): su misma unidad y tipo, con
    otro `id`, su `salario` y, si se dan, otra `descripcion` y otro `costo`."""

    id: int
    de: int
    salario: Salario = None
    descripcion: str | None = None
    costo: str | None = None


def con_copias(
    *copias: Copia, salarios: Mapping[int, Salario] | None = None, recursos=None
) -> dict:
    """Las tablas que cambian en el sintético (o en sus `recursos` cambiados) con `copias`: cada
    una va en la primera matriz que usa al recurso que copia, donde este conserva la mitad de su
    línea y sus copias se reparten la otra mitad (con una copia, medio jornal de cada una en la
    cuadrilla 210): el importe no cambia. `salarios` cambia la fila de `ManoDeObra` de los
    recursos del sintético (None: sin su fila)."""
    recursos = list(opus_sintetico.recursos() if recursos is None else recursos)
    componentes = opus_sintetico.componentes()
    mano_de_obra = {m["RecursoId"]: m for m in opus_sintetico.mano_de_obra()}
    for rid, salario in (salarios or {}).items():
        mano_de_obra.pop(rid, None)
        if salario is not None:
            mano_de_obra[rid] = _fila_de_salario(rid, salario)
    por_id = {r["RecursoId"]: r for r in recursos}
    for de in dict.fromkeys(c.de for c in copias):
        suyas = [c for c in copias if c.de == de]
        donde = next(i for i, c in enumerate(componentes) if c["RecursoId"] == de)
        original = componentes[donde]
        mitad = (original["Cantidad"] / 2, original["Total"] / 2)
        partes = [
            opus_sintetico.linea(
                original["MatrizDeRecursosId"], c.id, *(m / len(suyas) for m in mitad)
            )
            for c in suyas
        ]
        componentes[donde : donde + 1] = [
            {**original, "Cantidad": mitad[0], "Total": mitad[1]},
            *partes,
        ]
        for copia in suyas:
            recursos.append(
                {
                    **por_id[de],
                    "RecursoId": copia.id,
                    "Descripcion": copia.descripcion or por_id[de]["Descripcion"],
                    "CostoUnitario": D(copia.costo or por_id[de]["CostoUnitario"]),
                }
            )
            if copia.salario is not None:
                mano_de_obra[copia.id] = _fila_de_salario(copia.id, copia.salario)
    return {
        "recursos": recursos,
        "componentes": componentes,
        "mano_de_obra": list(mano_de_obra.values()),
    }


def _fila_de_salario(rid: int, salario: tuple[str, str]) -> dict:
    base, fsr = salario
    return {"RecursoId": rid, "SalarioBase": D(base), "FactorDeSalarioReal": D(fsr)}


def con_el_peon_dos_veces(
    copia: Salario = ("240.00", "1.25"), *, peon: Salario = ("218.45", "1.37332")
) -> dict:
    """El sintético con el peón dos veces (`con_copias`): la copia 203, «Peón» (MO-PEON), con el
    salario `copia` (por omisión, $240.00 × 1.25 → $300.00); el 202, con `peon` (por omisión, el
    del sintético). La cuadrilla toma medio jornal de cada una: 7.80006 jornales de cada una en
    los tres edificios. Publicar guarda uno por clave, el primero."""
    return con_copias(Copia(203, 202, copia), salarios={202: peon})


def mano_de_obra_sin_el_peon() -> list[dict]:
    """La tabla `ManoDeObra` del sintético sin la fila del peón (`RecursoId` 202): al «Peón»
    (MO-PEON) le falta el salario base en Opus y el «Albañil» (MO-ALB) sí lo trae."""
    return [m for m in opus_sintetico.mano_de_obra() if m["RecursoId"] != 202]


def publicar_sin_salarios(obra, nombre: str = "Sin salarios", **cambios) -> Version:
    """Publica en `obra`, como otro archivo, el sintético sin ningún salario: una versión que se
    publicó antes de que el importador leyera salarios (spec #566)."""
    return publicar_sintetico(obra, de_otro_archivo(nombre, mano_de_obra=[], **cambios))


def publicar_sin_el_peon(obra, nombre: str = "Sin el peón", **cambios) -> Version:
    """Publica en `obra`, como un tercer archivo (otro fork que `de_otro_archivo`), el sintético
    con `mano_de_obra_sin_el_peon`: la versión guarda el salario del albañil y no el del peón
    (spec #566)."""
    contenido = de_un_tercer_archivo(
        nombre, _FORK_SIN_EL_PEON, mano_de_obra=mano_de_obra_sin_el_peon(), **cambios
    )
    return publicar_sintetico(obra, contenido)


# «Habilitado de acero» (C-ACERO, 10 ton a $40.00), el concepto que `con_un_fierrero` agrega a
# «Muros» del Edificio 1 (renglón 21), junto al muro (22).
ACERO = 60
MUROS_DEL_1 = 21


def con_un_fierrero() -> dict:
    """Las tablas que cambian en el sintético para traer una tercera categoría de mano de obra,
    «Fierrero» (MO-FIE, 203: 290.00 × 1.37931 → 400), que solo usa el concepto `ACERO` (0.1
    jornales por tonelada): un alcance que no usa al albañil ni al peón, y un agrupador
    (`MUROS_DEL_1`) que usa a los tres."""
    importe = D("400.00")
    acero = {
        **next(r for r in opus_sintetico.renglones() if r["RenglonDePresupuestoId"] == 22),
        "RenglonDePresupuestoId": ACERO,
        "Indice": 2,
        "RecursoConceptoId": 703,
        "Cantidad": D("10"),
        "PrecioUnitario": D("40"),
        "Total": importe,
    }
    proyecto = opus_sintetico.tablas().proyecto
    return {
        "renglones": [*opus_sintetico.renglones(), acero],
        "recursos": [
            *opus_sintetico.recursos(),
            opus_sintetico.recurso(203, "MO-FIE", "Fierrero", "jor", 2, "400"),
            opus_sintetico.recurso(703, "C-ACERO", "Habilitado de acero", "ton", 7, "40", 2),
        ],
        "componentes": [*opus_sintetico.componentes(), opus_sintetico.linea(703, 203, "0.1", "40")],
        "proyecto": {**proyecto, "ImporteTotal": proyecto["ImporteTotal"] + importe},
        "mano_de_obra": [
            *opus_sintetico.mano_de_obra(),
            {"RecursoId": 203, "SalarioBase": D("290.00"), "FactorDeSalarioReal": D("1.37931")},
        ],
    }


def publicar_sin_el_peon_ni_el_fierrero(obra, nombre: str = "Sin el peón ni el fierrero"):
    """Publica en `obra`, como un archivo más (su propio fork), el sintético `con_un_fierrero` con
    el salario del albañil y sin los del peón y el fierrero: a dos categorías les falta el
    salario base en Opus y la versión sí guardó alguno (spec #566)."""
    tablas = con_un_fierrero()
    tablas["mano_de_obra"] = [m for m in tablas["mano_de_obra"] if m["RecursoId"] not in (202, 203)]
    tablas["proyecto"] = {**tablas["proyecto"], "Nombre": nombre}
    return publicar_sintetico(obra, de_un_tercer_archivo(nombre, _FORK_CON_FIERRERO, **tablas))


def administrador_que_publica():
    """El administrador que publica en las pruebas: el mismo en todas las publicaciones de una
    prueba."""
    quien = get_user_model().objects.filter(username="admin-presupuestos").first()
    return quien or crear_administrador("admin-presupuestos")


def publicacion_sintetica(
    obra, contenido: bytes | None = None, *, quien=None, **opciones
) -> Publicacion:
    """Sube y publica en `obra` el archivo sintético (o `contenido`), como `quien` (sin él, como
    `administrador_que_publica`). Devuelve la publicación: la versión y su réplica en los lotes
    nuevos."""
    quien = quien or administrador_que_publica()
    archivo = subir(quien, obra, "arboleda.presupuesto.json.gz", contenido or archivo_sintetico())
    return publicar(quien, archivo, **opciones)


def publicar_sintetico(obra, contenido: bytes | None = None, *, quien=None, **opciones):
    """Como `publicacion_sintetica`, pero devuelve solo la versión."""
    return publicacion_sintetica(obra, contenido, quien=quien, **opciones).version


def obra_con_edificios_y_urbanizacion():
    """Una obra con «Edificios» (el sintético como vivienda, con lotes en el nivel 2) y
    «Urbanización sintética» (`de_otro_archivo`), publicados en su versión 1."""
    obra = crear_obra()
    publicar_sintetico(obra, nivel_de_lotificacion=2, nombre="Edificios")
    publicar_sintetico(obra, de_otro_archivo())
    return obra


def tercer_archivo_con_dos_conflictos() -> bytes:
    """«Tercer archivo», de un tercer archivo de Opus, con MAT-CEM en saco (el sintético la trae en
    bulto) y MAT-ARE como «Arena fina» (en el sintético, «Arena»): en una obra con el sintético,
    las dos claves chocan."""
    recursos = recursos_con("MAT-CEM", UnidadMedida="saco")
    next(r for r in recursos if r["Clave"] == "MAT-ARE")["Descripcion"] = "Arena fina"
    return de_un_tercer_archivo("Tercer archivo", recursos=recursos)


def muros_del_edificio_1_al_2() -> bytes:
    """El sintético tras mover en Opus «Muros» del Edificio 1 (renglón 21, con su concepto 22) al
    Edificio 2 (renglón 10), después de su «Muros» (11): cambia de lote sin cambiar de ID."""
    renglones = opus_sintetico.renglones()
    _muros_del_1_al_2(renglones)
    return archivo_sintetico(renglones=renglones)


def _muros_del_1_al_2(renglones: list[dict]) -> None:
    """Mueve entre `renglones` «Muros» del Edificio 1 (21) al Edificio 2 (10), después de su
    «Muros» (11), como `muros_del_edificio_1_al_2`."""
    muros = next(r for r in renglones if r["RenglonDePresupuestoId"] == 21)
    muros.update(RenglonPadreId=10, Indice=3)


def muros_del_2_en_el_1(*, arriba: tuple[int, ...] = ()) -> bytes:
    """El sintético tras mover en Opus «Muros» del Edificio 2 (renglón 11, con su concepto 12) al
    Edificio 1 (renglón 20), al final: si el 1 es la rama modelo, una réplica entra a su lote,
    donde está la clave (21). Con `arriba`, en la misma versión, esos agrupadores suben arriba de
    los lotes (`arriba_de_los_lotes`)."""
    renglones = opus_sintetico.renglones()
    for renglon in renglones:
        if renglon["RenglonDePresupuestoId"] == 11:
            renglon.update(RenglonPadreId=20, Indice=3)
    for agrupador in arriba:
        subir_arriba_de_los_lotes(renglones, agrupador)
    return archivo_sintetico(renglones=renglones)


def muros_dentro_de_la_cimentacion(*, arriba: int | None = None, en: int = 23) -> bytes:
    """El sintético tras mover en Opus «Muros» del Edificio 1 (renglón 21, con su concepto 22)
    dentro de su «Cimentación» (23), después del Firme (24): si las dos son partidas de control,
    una queda dentro de la otra. No cambia de lote ni de ID. Con `arriba`, en la misma versión,
    ese agrupador de otro edificio sube arriba de los lotes (`arriba_de_los_lotes`). Con `en`,
    dentro de la «Cimentación» de otro edificio (13 o 33): cambia de lote."""
    renglones = opus_sintetico.renglones()
    for renglon in renglones:
        if renglon["RenglonDePresupuestoId"] == 21:
            renglon.update(RenglonPadreId=en, Indice=2, Nivel=4)
        if renglon["RenglonDePresupuestoId"] == 22:
            renglon.update(Nivel=5)
    if arriba is not None:
        subir_arriba_de_los_lotes(renglones, arriba)
    return archivo_sintetico(renglones=renglones)


def muro_en_la_cimentacion_que_sube() -> bytes:
    """El sintético tras subir en Opus la «Cimentación» del Edificio 1 (23, con su Firme) a
    «Presupuesto», arriba de los lotes, y meter en ella el muro de «Muros» del Edificio 1 (su
    concepto, 22), después del Firme: si las dos son partidas de control, una queda dentro de la
    otra, las dos fuera de los lotes. El agrupador «Muros» no puede ir: dentro de la que subió
    queda en el nivel de lotificación (2) y sería un lote más (`Arbol.lotes`); su concepto, en
    ese nivel, no lo es."""
    renglones = opus_sintetico.renglones()
    subir_arriba_de_los_lotes(renglones, 23)
    for renglon in renglones:
        if renglon["RenglonDePresupuestoId"] == 22:
            renglon.update(RenglonPadreId=23, Indice=2, Nivel=2)
    return archivo_sintetico(renglones=renglones)


def arriba_de_los_lotes(*agrupadores: int) -> bytes:
    """El sintético tras subir en Opus un agrupador de un edificio (p. ej. «Cimentación» del
    Edificio 1, renglón 23), o varios, cada uno con su concepto (el renglón siguiente), a
    «Presupuesto» (renglón 2), al principio del árbol: queda en el nivel 1, arriba del de los
    lotes (2), sin cambiar de ID. Su partida sigue vigente, fuera de los lotes; su lote de antes
    sigue vigente."""
    renglones = opus_sintetico.renglones()
    for agrupador in agrupadores:
        subir_arriba_de_los_lotes(renglones, agrupador)
    return archivo_sintetico(renglones=renglones)


def subir_arriba_de_los_lotes(renglones: list[dict], agrupador: int) -> None:
    """Lo que hace `arriba_de_los_lotes`, sobre esos renglones (los cambia ahí mismo): para armar
    un archivo con más cambios."""
    for renglon in renglones:
        rid = renglon["RenglonDePresupuestoId"]
        if rid == agrupador:
            renglon.update(RenglonPadreId=2, Indice=0, Nivel=1)
        if rid == agrupador + 1:
            renglon.update(Nivel=2)


# El renglón de «Cimentación» en cada edificio del sintético, en el orden del árbol.
_CIMENTACIONES = {1: 23, 2: 13, 3: 33}


def cimentacion_fuera_de_los_lotes(
    obra, edificio: int
) -> tuple[PartidaDeControl, list[PartidaDeControl]]:
    """En la obra del sintético con lotes y «Cimentación» elegida en el Edificio 1 (la rama
    modelo), con sus réplicas en el 2 y en el 3: publica la versión que sube arriba de los lotes
    la del `edificio` (`arriba_de_los_lotes`). Devuelve la que quedó fuera, ya sin lote, y las de
    su posición que siguen en su lote, en el orden del árbol. En una prueba de una sola obra."""
    publicar_sintetico(obra, arriba_de_los_lotes(_CIMENTACIONES[edificio]))
    fuera = partida_de_opus(_CIMENTACIONES[edificio])
    assert fuera.lote is None
    por_opus = {p.renglon.opus_id: p for p in vigente.partidas(fuera.presupuesto)}
    demas = [i for n, i in _CIMENTACIONES.items() if n != edificio]
    return fuera, [por_opus[i] for i in demas if i in por_opus]


def unica_cimentacion_fuera_de_los_lotes(obra, control) -> PartidaDeControl:
    """Como `cimentacion_fuera_de_los_lotes` con la del Edificio 1, después de quitarle sus
    réplicas (`control`: quien las quita): la posición se queda sin ninguna partida en un lote.
    Devuelve su única partida, ya sin lote."""
    for edificio in (2, 3):
        partidas.quitar(control, partida_de_opus(_CIMENTACIONES[edificio]))
    fuera, en_sus_lotes = cimentacion_fuera_de_los_lotes(obra, 1)
    assert not en_sus_lotes
    return fuera


def edificio_3_dentro_del_1() -> bytes:
    """El sintético tras meter en Opus «Entrega de Edificio 3» (30) dentro del Edificio 1 (20),
    después de su «Muros», con su subárbol un nivel abajo: con lotes en el nivel 2, el Edificio 3
    sale del nivel de lotificación sin cambiar de ID."""
    renglones = opus_sintetico.renglones()
    for renglon in renglones:
        rid = renglon["RenglonDePresupuestoId"]
        if rid == 30:
            renglon.update(RenglonPadreId=20, Indice=3)
        if 30 <= rid <= 34:
            renglon["Nivel"] += 1
    return archivo_sintetico(renglones=renglones)


def rama_modelo_dentro_del_1(obra, control, *, sin: tuple[int, ...] = ()):
    """El Edificio 3 es la rama modelo («Muros» y «Cimentación», con réplicas en el 1 y en el 2),
    sin las réplicas `sin`, y `edificio_3_dentro_del_1` lo mete dentro del 1, que recibe sus dos
    partidas. Sin quitar nada, el 1 y el 2 empatan y lo sucede el 1, el primero del árbol. Devuelve
    el presupuesto."""
    presupuesto = publicar_sintetico(obra, nivel_de_lotificacion=2).presupuesto
    partidas.elegir(control, presupuesto, [renglon_de_opus(presupuesto, i) for i in (31, 33)])
    for opus_id in sin:
        partidas.quitar(control, partida_de_opus(opus_id))
    publicar_sintetico(obra, edificio_3_dentro_del_1())
    return presupuesto


def con_el_firme_en_su_edificio(*, edificio_3_arriba: bool = False) -> bytes:
    """El sintético con el Firme de cada edificio (14, 24, 34) colgando directo de él, sin
    «Cimentación» en medio. Con `edificio_3_arriba`, tras poner en Opus «Entrega de Edificio 3»
    (30) arriba de su nivel, en «Presupuesto» (2), con su subárbol un nivel arriba: con lotes en
    el nivel 2, sale del nivel de lotificación sin quedar dentro de ningún lote y sin cambiar de
    ID, su Firme queda fuera de los lotes y sus agrupadores pasan a ser lotes."""
    renglones = opus_sintetico.renglones()
    for renglon in renglones:
        rid = renglon["RenglonDePresupuestoId"]
        if rid in (14, 24, 34):
            renglon.update(RenglonPadreId=rid - 4, Indice=3, Nivel=3)
    if edificio_3_arriba:
        for renglon in renglones:
            rid = renglon["RenglonDePresupuestoId"]
            if rid == 30:
                renglon.update(RenglonPadreId=2, Indice=2)
            if 30 <= rid <= 34:
                renglon["Nivel"] -= 1
    return archivo_sintetico(renglones=renglones)


def con_nombres(*, muros: str | None = None, cimentacion: str | None = None) -> bytes:
    """El sintético con otros nombres de Opus para «Muros» (11, 21, 31) y «Cimentación» (13, 23,
    33) en los tres edificios, p. ej. con el nivel en el nombre («Muro N1», «Escalera PB»)."""
    renglones = opus_sintetico.renglones()
    for renglon in renglones:
        rid = renglon["RenglonDePresupuestoId"]
        if rid in (11, 21, 31) and muros is not None:
            renglon["Descripcion"] = muros
        if rid in (13, 23, 33) and cimentacion is not None:
            renglon["Descripcion"] = cimentacion
    return archivo_sintetico(renglones=renglones)


# Los niveles de cada edificio de `con_edificios`: un agrupador «Muro <nivel>» por nivel.
NIVELES_DE_CUATRO = ("PB", "N1", "N2", "N3")
# Un edificio rehecho en Opus (`rehechos` de `con_edificios`) suma esto a su número en sus IDs.
_REHECHO = 50


def con_edificios(
    cuantos: int,
    *,
    sin: tuple[int, ...] = (),
    niveles: tuple[str, ...] = NIVELES_DE_CUATRO,
    rehechos: tuple[int, ...] = (),
    movidos: Mapping[int, int] | None = None,
    formas: Mapping[int, tuple[str, ...]] | None = None,
    suben: tuple[int, ...] = (),
    **cambios,
) -> bytes:
    """Un prototipo vertical sintético de `cuantos` edificios («Entrega de Edificio n», en el
    nivel 2, renglón 1000·n), cada uno con un agrupador por nivel («Muro PB» a «Muro N3»,
    renglones 1000·n + 10, + 20, + 30 y + 40) con un m2 de muro (el renglón siguiente).
    `sin`: los edificios que no trae, como si se hubieran quitado en Opus. `niveles`: los muros
    que trae, de los de `NIVELES_DE_CUATRO` (sin «N3», se retira «Muro N3»); cada uno conserva
    su renglón. `rehechos`: los edificios que Opus rehízo con otros ID, con los mismos nombres y
    en el mismo lugar: el renglón del Edificio 1 rehecho es 51000. `movidos`: {ID de Opus de un
    agrupador: el del edificio al que pasa}, al final de él y con lo que cuelga de él.
    `formas`: {edificio: sus agrupadores, en orden}, los que no tienen la forma de los demás: un
    nivel conserva su renglón, y un nombre que no es nivel («Escalera») es un agrupador de más,
    con los renglones de 1000·n + 50 en adelante. `suben`: los agrupadores de edificios de `sin`
    que Opus sube al nivel de los lotes, después de los edificios y con su m2 de muro: conservan
    su ID y al publicar se hacen lote. `cambios`, las demás tablas que cambien (`recursos=`)."""
    raiz, catalogo, vertical, *_ = opus_sintetico.renglones()
    muro = next(r for r in opus_sintetico.renglones() if r["RenglonDePresupuestoId"] == 22)
    edificios = [n for n in range(1, cuantos + 1) if n not in sin]
    de_cada_uno = {n: (formas or {}).get(n, niveles) for n in edificios}
    total = sum((muro["PrecioUnitario"] * len(forma) for forma in de_cada_uno.values()), D(0))
    total += muro["PrecioUnitario"] * len(suben)
    renglones = [{**r, "Total": total} for r in (raiz, catalogo, vertical)]

    def con_su_muro(agrupador, padre, indice, nivel, descripcion):
        return [
            {
                **vertical,
                "RenglonDePresupuestoId": agrupador,
                "RenglonPadreId": padre,
                "Indice": indice,
                "Nivel": nivel,
                "Descripcion": descripcion,
                "Total": muro["PrecioUnitario"],
            },
            {
                **muro,
                "RenglonDePresupuestoId": agrupador + 1,
                "RenglonPadreId": agrupador,
                "Indice": 1,
                "Nivel": nivel + 1,
                "Cantidad": D("1"),
                "Total": muro["PrecioUnitario"],
            },
        ]

    for n in edificios:
        edificio = 1000 * (n + _REHECHO if n in rehechos else n)
        renglones.append(
            {
                **vertical,
                "RenglonDePresupuestoId": edificio,
                "RenglonPadreId": vertical["RenglonDePresupuestoId"],
                "Indice": n,
                "Nivel": 2,
                "Descripcion": f"Entrega de Edificio {n}",
                "Total": muro["PrecioUnitario"] * len(de_cada_uno[n]),
            }
        )
        de_mas = len(NIVELES_DE_CUATRO)
        for indice, nivel in enumerate(de_cada_uno[n], start=1):
            if nivel in NIVELES_DE_CUATRO:
                agrupador = edificio + 10 * (NIVELES_DE_CUATRO.index(nivel) + 1)
                descripcion = f"Muro {nivel}"
            else:
                de_mas += 1
                agrupador = edificio + 10 * de_mas
                descripcion = nivel
            renglones += con_su_muro(agrupador, edificio, indice, 3, descripcion)
    for indice, agrupador in enumerate(suben, start=cuantos + 1):
        nivel = NIVELES_DE_CUATRO[agrupador % 1000 // 10 - 1]
        padre = vertical["RenglonDePresupuestoId"]
        renglones += con_su_muro(agrupador, padre, indice, 2, f"Muro {nivel}")
    if movidos:
        _mover(renglones[3:], movidos)
    proyecto = {**opus_sintetico.tablas().proyecto, "ImporteTotal": total}
    return archivo_sintetico(renglones=renglones, proyecto=proyecto, **cambios)


def prototipo_de_cuatro_niveles(obra, control, edificios: int = 3, **opciones):
    """Publica `con_edificios(edificios, **opciones)` en la obra (lotes en el nivel 2) y control de
    obra elige los cuatro muros del Edificio 1, la rama modelo, que se replican en los demás: el
    prototipo tiene los niveles PB, N1, N2 y N3 (las etiquetas propuestas). Devuelve el
    presupuesto."""
    presupuesto = publicar_sintetico(
        obra, con_edificios(edificios, **opciones), nivel_de_lotificacion=2
    ).presupuesto
    muros = [1000 + 10 * i for i in range(1, len(NIVELES_DE_CUATRO) + 1)]
    partidas.elegir(
        control,
        presupuesto,
        list(Renglon.objects.filter(presupuesto=presupuesto, opus_id__in=muros)),
    )
    return presupuesto


def prototipo_con_menos_replicas_en_el_2(obra, control, edificios: int = 4):
    """`prototipo_de_cuatro_niveles` con pocos edificios, al que se le quita su réplica de «Muro
    PB» en el Edificio 2, el primer lote después de la rama modelo: «el de más réplicas» es el 3
    y «el primero del árbol» sería el 2. El 3 y el 4 empatan: en el empate gana el 3. Devuelve el
    presupuesto."""
    presupuesto = prototipo_de_cuatro_niveles(obra, control, edificios=edificios)
    partidas.quitar(control, PartidaDeControl.objects.get(renglon__opus_id=2010))
    return presupuesto


def edificio_1_rehecho(edificios: int = 4) -> bytes:
    """`con_edificios(edificios)` tras rehacer en Opus el Edificio 1 (la rama modelo de
    `prototipo_de_cuatro_niveles`) con otros ID: su lote se retira y el edificio llega como un
    lote nuevo que se llama igual, con «Muro PB» a «Muro N3» en los renglones 51010 a 51040."""
    return con_edificios(edificios, rehechos=(1,))


def rama_modelo_rehecha(obra, control, edificios: int = 4):
    """`prototipo_con_menos_replicas_en_el_2` tras publicar `edificio_1_rehecho`: el Edificio 3
    sucede a la rama modelo. Devuelve el presupuesto."""
    presupuesto = prototipo_con_menos_replicas_en_el_2(obra, control, edificios)
    publicar_sintetico(obra, edificio_1_rehecho(edificios))
    return presupuesto


def dos_de_una_posicion_en_el_edificio_1(obra, control):
    """«Muro N1» del sucesor (3020) sale solo al Edificio 1 rehecho, que ya tiene la suya (51020):
    las dos quedan de más, y la del 51020 manda en la posición."""
    presupuesto = rama_modelo_rehecha(obra, control)
    publicar_sintetico(obra, con_edificios(4, rehechos=(1,), movidos={3020: 51000}))
    return presupuesto


def el_1_se_fue(obra, control):
    """`prototipo_de_cuatro_niveles` de tres edificios tras una versión sin el 1, la rama modelo:
    lo sucede el 2. Devuelve el presupuesto."""
    presupuesto = prototipo_de_cuatro_niveles(obra, control, edificios=3)
    publicar_sintetico(obra, con_edificios(3, sin=(1,)))
    return presupuesto


def el_1_volvio(obra, control):
    """`el_1_se_fue` tras una versión que trae de vuelta el Edificio 1 con los mismos ID: sus
    claves quedan como réplicas, porque la rama modelo se quedó en el 2. Devuelve el
    presupuesto."""
    presupuesto = el_1_se_fue(obra, control)
    publicar_sintetico(obra, con_edificios(3))
    return presupuesto


def prototipo_con_replicas_salteadas(obra, control):
    """`prototipo_de_cuatro_niveles` de cinco edificios, sin algunas réplicas: al 2 le faltan «Muro
    PB» y «Muro N1»; al 3, «Muro N3»; al 4, «Muro PB», y al 5, «Muro N1». Con el 1 retirado, el 3,
    el 4 y el 5 empatan y lo sucede el 3, y el primer lote con «Muro N3» es el 2, el de menos
    réplicas. Devuelve el presupuesto."""
    presupuesto = prototipo_de_cuatro_niveles(obra, control, edificios=5)
    for opus_id in (2010, 2020, 3040, 4010, 5020):
        partidas.quitar(control, PartidaDeControl.objects.get(renglon__opus_id=opus_id))
    return presupuesto


def sucesor_sin_muro_n3(obra, control):
    """`prototipo_con_replicas_salteadas` tras publicar `edificio_1_rehecho`: el Edificio 3 sucede
    a la rama modelo y no tiene «Muro N3», que se edita en el 2. El Edificio 1 rehecho es un lote
    nuevo, el primero del árbol, y recibe las réplicas de lo demás. Devuelve el presupuesto."""
    presupuesto = prototipo_con_replicas_salteadas(obra, control)
    publicar_sintetico(obra, edificio_1_rehecho(5))
    return presupuesto


# El muro de conceptos (`con_muros_de_conceptos`): cada edificio tiene un agrupador por nivel
# («MURO N1», «MURO N2») con los mismos tres conceptos, cada uno con su propia explosión.
MUROS = ("MURO N1", "MURO N2")
CIMBRA, MALLA, CONCRETO = 1, 2, 3  # el lugar de cada concepto en su muro
CONCEPTOS_DEL_MURO = {
    CIMBRA: "Cimbra de muro",
    MALLA: "Malla electrosoldada en muro",
    CONCRETO: "Concreto en muro",
}
# El importe de cada concepto por nivel: en N1, $97 mil, $133 mil y $215 mil ($445 mil el muro);
# en N2, la mitad.
IMPORTES_DEL_MURO = {
    1: {CIMBRA: D("97000"), MALLA: D("133000"), CONCRETO: D("215000")},
    2: {CIMBRA: D("48500"), MALLA: D("66500"), CONCRETO: D("107500")},
}
# (recurso del concepto, clave, unidad, precio unitario) y su único insumo (recurso, clave,
# descripción, unidad, tipo, costo): la cimbra es mano de obra, la malla es acero y el concreto,
# premezclado. Ninguno comparte insumo: la malla no trae concreto.
_RECURSOS_DEL_MURO = {
    CIMBRA: ((711, "C-CIMBRA", "m2", D("97")), (211, "MO-CIMB", "Cimbrero", "jor", 2, "970")),
    MALLA: ((712, "C-MALLA", "m2", D("133")), (111, "MAT-MALLA", "Malla 6x6", "pza", 1, "1330")),
    CONCRETO: (
        (713, "C-CONC", "m3", D("2150")),
        (112, "MAT-CONC", "Concreto premezclado", "m3", 1, "2150"),
    ),
}
# Un cuarto concepto que solo traen los muros de `con_curado_en` (el último de cada muro): en
# N1, $41 mil; en N2, la mitad. Su único insumo es mano de obra.
CURADO = 4
CURADO_DEL_MURO = "Curado de muro"
_IMPORTES_DEL_CURADO = {1: D("41000"), 2: D("20500")}
_RECURSOS_DEL_CURADO = (
    (714, "C-CURADO", "m2", D("41")),
    (213, "MO-CURA", "Curador", "jor", 2, "410"),
)


def muro(edificio: int, nivel: int = 1) -> int:
    """El ID de Opus del «MURO N<nivel>» del Edificio `edificio` en `con_muros_de_conceptos`."""
    return 1000 * edificio + 100 * nivel


def concepto_del_muro(edificio: int, nivel: int, cual: int) -> int:
    """El ID de Opus del concepto `cual` (CIMBRA, MALLA o CONCRETO) de ese muro."""
    return muro(edificio, nivel) + cual


def cimentacion_del_edificio(edificio: int) -> int:
    """El ID de Opus de la «Cimentación» del Edificio `edificio` en `con_muros_de_conceptos` con
    `con_cimentacion`."""
    return 1000 * edificio + 50


def con_muros_de_conceptos(
    edificios: int = 3,
    *,
    sin_malla_en: tuple[int, ...] = (),
    con_curado_en: tuple[int, ...] = (),
    claves_de_los_muros: Mapping[int, str] | None = None,
    con_cimentacion: bool = False,
) -> bytes:
    """Un prototipo vertical sintético de `edificios` edificios («Entrega de Edificio n», en el
    nivel 2, renglón 1000·n), cada uno con «MURO N1» y «MURO N2» (`muro(n, nivel)`) y en cada
    muro tres conceptos (`concepto_del_muro`): la cimbra, la malla y el concreto, con los importes
    de `IMPORTES_DEL_MURO` y una explosión que no comparte insumos (la malla no trae concreto).
    Los dos muros tienen los mismos textos de concepto.

    `sin_malla_en`: los edificios cuyo «MURO N1» no tiene malla, para que no case en ese lote.
    `con_curado_en`: los edificios cuyos dos muros traen, al final, un cuarto concepto (CURADO).
    `claves_de_los_muros`: {nivel: clave de Opus} de los muros que traen clave («M-02»); los
    demás, como siempre en estos datos, sin ella.
    `con_cimentacion`: cada edificio trae además, después de sus muros, la «Cimentación» de la
    obra sintética (`cimentacion_del_edificio(n)`), con su firme de concreto: pide cemento y
    arena, y no malla.
    Se publica con lotes en el nivel 2 (`prototipo_de_muros`) o sin lotes."""
    raiz, catalogo, vertical, *_ = opus_sintetico.renglones()
    plantilla = next(r for r in opus_sintetico.renglones() if r["RenglonDePresupuestoId"] == 22)
    recursos = opus_sintetico.recursos()
    componentes = opus_sintetico.componentes()
    recursos_del_muro = dict(_RECURSOS_DEL_MURO)
    nombres = dict(CONCEPTOS_DEL_MURO)
    importes = {nivel: dict(de_nivel) for nivel, de_nivel in IMPORTES_DEL_MURO.items()}
    if con_curado_en:
        recursos_del_muro[CURADO] = _RECURSOS_DEL_CURADO
        nombres[CURADO] = CURADO_DEL_MURO
        for nivel, importe in _IMPORTES_DEL_CURADO.items():
            importes[nivel][CURADO] = importe
    for cual, ((rid, clave, unidad, pu), insumo) in recursos_del_muro.items():
        recursos += [
            opus_sintetico.recurso(*insumo),
            opus_sintetico.recurso(rid, clave, nombres[cual], unidad, 7, pu, 2),
        ]
        componentes.append(opus_sintetico.linea(rid, insumo[0], pu / D(insumo[5]), pu))
    renglones = []
    total = D(0)
    for n in range(1, edificios + 1):
        hijos = []
        del_edificio = D(0)
        for nivel, nombre in enumerate(MUROS, start=1):
            conceptos = [
                cual
                for cual in nombres
                if not (cual == MALLA and nivel == 1 and n in sin_malla_en)
                and not (cual == CURADO and n not in con_curado_en)
            ]
            del_muro = sum((importes[nivel][c] for c in conceptos), D(0))
            hijos.append(
                {
                    **vertical,
                    "RenglonDePresupuestoId": muro(n, nivel),
                    "RenglonPadreId": 1000 * n,
                    "Indice": nivel,
                    "Nivel": 3,
                    "ClaveDeRenglon": (claves_de_los_muros or {}).get(nivel),
                    "Descripcion": nombre,
                    "Total": del_muro,
                }
            )
            for indice, cual in enumerate(conceptos, start=1):
                (rid, _, _, pu), _ = recursos_del_muro[cual]
                importe = importes[nivel][cual]
                hijos.append(
                    {
                        **plantilla,
                        "RenglonDePresupuestoId": concepto_del_muro(n, nivel, cual),
                        "RenglonPadreId": muro(n, nivel),
                        "Indice": indice,
                        "Nivel": 4,
                        "RecursoConceptoId": rid,
                        "Cantidad": importe / pu,
                        "PrecioUnitario": pu,
                        "Total": importe,
                    }
                )
            del_edificio += del_muro
        if con_cimentacion:
            firme = D("13360.80")
            hijos += [
                {
                    **vertical,
                    "RenglonDePresupuestoId": cimentacion_del_edificio(n),
                    "RenglonPadreId": 1000 * n,
                    "Indice": len(MUROS) + 1,
                    "Nivel": 3,
                    "Descripcion": "Cimentación",
                    "Total": firme,
                },
                {
                    **plantilla,
                    "RenglonDePresupuestoId": cimentacion_del_edificio(n) + 1,
                    "RenglonPadreId": cimentacion_del_edificio(n),
                    "Indice": 1,
                    "Nivel": 4,
                    "RecursoConceptoId": 702,
                    "Cantidad": D("120.004"),
                    "PrecioUnitario": D("111.34"),
                    "Total": firme,
                },
            ]
            del_edificio += firme
        renglones += [
            {
                **vertical,
                "RenglonDePresupuestoId": 1000 * n,
                "RenglonPadreId": vertical["RenglonDePresupuestoId"],
                "Indice": n,
                "Nivel": 2,
                "Descripcion": f"Entrega de Edificio {n}",
                "Total": del_edificio,
            },
            *hijos,
        ]
        total += del_edificio
    renglones = [*({**r, "Total": total} for r in (raiz, catalogo, vertical)), *renglones]
    proyecto = {**opus_sintetico.tablas().proyecto, "ImporteTotal": total}
    return archivo_sintetico(
        renglones=renglones, recursos=recursos, componentes=componentes, proyecto=proyecto
    )


def prototipo_de_muros(obra, edificios: int = 3, **opciones):
    """Publica `con_muros_de_conceptos(edificios, **opciones)` en la obra con lotes en el nivel
    2 (un lote por edificio), sin partidas todavía. Devuelve el presupuesto."""
    return publicar_sintetico(
        obra, con_muros_de_conceptos(edificios, **opciones), nivel_de_lotificacion=2
    ).presupuesto


# La cimentación y las losas de cada edificio (`con_cimentacion_y_losas`), como en Bosques
# Arboleda (spec #375): «CIMENTACION EDIFICIO» trae la excavación y cuatro contraligas de
# importes distintos, con la losa plana entre la primera y las otras tres; «LOSA N1» y «LOSA N2»
# traen los mismos cuatro conceptos, con la cimbra entre la malla y el anclaje: su fierro (malla,
# anclaje y trabes) no es contiguo.
CIMENTACION = "CIMENTACION EDIFICIO"
LOSAS = ("LOSA N1", "LOSA N2")
# El lugar de cada concepto en la cimentación y en cada losa.
EXCAVACION, CT0_25X40, LOSA_PLANA, CT0_25X35, CT2_25X35, CT3_25X40 = range(1, 7)
CONTRALIGAS = (CT0_25X40, CT0_25X35, CT2_25X35, CT3_25X40)
# La que una versión le agrega a la cimentación (`con_contraliga_nueva_en`), al final: otra CT-3.
CONTRALIGA_NUEVA = 7
MALLA_DE_LOSA, CIMBRA_DE_LOSA, ANCLAJE, TRABES = range(1, 5)
FIERRO = (MALLA_DE_LOSA, ANCLAJE, TRABES)

# Los insumos: (recurso, clave, descripción, unidad, tipo, costo).
_CONCRETO = (131, "MAT-CONCRETO", "Concreto premezclado", "m3", 1, "2500")
_VARILLA = (132, "MAT-VARILLA", "Varilla corrugada", "kg", 1, "25")
_MALLA_6X6 = (133, "MAT-MALLA-6X6", "Malla electrosoldada 6x6", "m2", 1, "40")
_TRIPLAY = (134, "MAT-TRIPLAY", "Triplay de pino", "hoja", 1, "500")
_EPOXICO = (135, "MAT-EPOXICO", "Adhesivo epóxico", "pza", 1, "250")
_ALAMBRE = (136, "MAT-ALAMBRE", "Alambre recocido", "kg", 1, "37.5")
_EXCAVADOR = (231, "MO-EXCAVADOR", "Excavador", "jor", 2, "500")
_CIMBRERO = (232, "MO-CIMBRERO", "Cimbrero", "jor", 2, "1000")
_COLADOR = (233, "MO-COLADO", "Cuadrilla de colado", "jor", 2, "1000")
# Cada concepto: (recurso, clave, descripción, unidad, [(insumo, cantidad por unidad)]). Las
# contraligas y la losa plana comparten el concreto y la varilla; el anclaje y las trabes, la
# varilla; la cimbra no comparte nada con el fierro.
_CONCEPTOS_DE_LA_CIMENTACION = {
    EXCAVACION: (731, "C-EXCAVACION", "Excavación de cimentación", "m3", [(_EXCAVADOR, "0.4")]),
    CT0_25X40: (
        732,
        "C-CT0-25X40",
        "Contraliga perimetral CT-0, 25x40",
        "m",
        [(_CONCRETO, "0.1"), (_VARILLA, "10")],
    ),
    LOSA_PLANA: (
        733,
        "C-LOSA-PLANA",
        "Losa plana de cimentación",
        "m2",
        [(_CONCRETO, "0.2"), (_VARILLA, "12")],
    ),
    CT0_25X35: (
        734,
        "C-CT0-25X35",
        "Contraliga perimetral CT-0, 25x35",
        "m",
        [(_CONCRETO, "0.08"), (_VARILLA, "8")],
    ),
    CT2_25X35: (
        735,
        "C-CT2-25X35",
        "Contraliga perimetral CT-2, 25x35",
        "m",
        [(_CONCRETO, "0.08"), (_VARILLA, "8")],
    ),
    CT3_25X40: (
        736,
        "C-CT3-25X40",
        "Contraliga perimetral CT-3, 25x40",
        "m",
        [(_CONCRETO, "0.1"), (_VARILLA, "10")],
    ),
}
_CONCEPTOS_DE_LA_LOSA = {
    MALLA_DE_LOSA: (741, "C-MALLA-LOSA", "Malla electrosoldada en losa", "m2", [(_MALLA_6X6, "1")]),
    CIMBRA_DE_LOSA: (
        742,
        "C-CIMBRA-LOSA",
        "Cimbra de losa",
        "m2",
        [(_CIMBRERO, "0.1"), (_TRIPLAY, "0.1")],
    ),
    ANCLAJE: (743, "C-ANCLAJE", "Anclaje de losa", "pza", [(_VARILLA, "2"), (_EPOXICO, "0.2")]),
    TRABES: (
        744,
        "C-TRABES",
        "Acero en trabes de losa",
        "kg",
        [(_VARILLA, "1.05"), (_ALAMBRE, "0.1")],
    ),
}
# Con `mano_de_obra_en_los_colados`, las jornadas de la cuadrilla de colado por unidad de cada
# colado de la cimentación: el precio de las contraligas de 25x40 y de la losa plana sube a
# $1,000 y el de las de 25x35, a $500. Su mano de obra es la mitad del importe de las de 25x40 y
# la quinta parte del de las de 25x35 y de la losa plana.
_COLADO = {
    CT0_25X40: "0.5",
    LOSA_PLANA: "0.2",
    CT0_25X35: "0.1",
    CT2_25X35: "0.1",
    CT3_25X40: "0.5",
}
# El importe de cada concepto en cada edificio: las contraligas suman $176,759; la cimentación,
# $458,782. En «LOSA N1», la malla $8,000 (200 m2), la cimbra $30,000 (200 m2), el anclaje
# $4,000 (40 pzas) y las trabes $30,000 (1,000 kg); en «LOSA N2», la mitad.
IMPORTES_DE_LA_CIMENTACION = {
    EXCAVACION: D("38000"),
    CT0_25X40: D("157133"),
    LOSA_PLANA: D("244023"),
    CT0_25X35: D("4976"),
    CT2_25X35: D("2832"),
    CT3_25X40: D("11818"),
}
IMPORTES_DE_LA_LOSA = {
    1: {
        MALLA_DE_LOSA: D("8000"),
        CIMBRA_DE_LOSA: D("30000"),
        ANCLAJE: D("4000"),
        TRABES: D("30000"),
    },
    2: {
        MALLA_DE_LOSA: D("4000"),
        CIMBRA_DE_LOSA: D("15000"),
        ANCLAJE: D("2000"),
        TRABES: D("15000"),
    },
}
IMPORTE_DE_LA_CONTRALIGA_NUEVA = D("5909")


def cimentacion(edificio: int) -> int:
    """El ID de Opus de la «CIMENTACION EDIFICIO» del Edificio `edificio`."""
    return 1000 * edificio + 100


def concepto_de_la_cimentacion(edificio: int, cual: int) -> int:
    """El ID de Opus del concepto `cual` (EXCAVACION, CT0_25X40…) de esa cimentación."""
    return cimentacion(edificio) + cual


def losa(edificio: int, nivel: int) -> int:
    """El ID de Opus de la «LOSA N<nivel>» del Edificio `edificio`."""
    return 1000 * edificio + 100 * (nivel + 1)


def concepto_de_la_losa(edificio: int, nivel: int, cual: int) -> int:
    """El ID de Opus del concepto `cual` (MALLA_DE_LOSA, CIMBRA_DE_LOSA…) de esa losa."""
    return losa(edificio, nivel) + cual


def con_cimentacion_y_losas(
    edificios: int = 2,
    *,
    sin_conceptos: Iterable[int] = (),
    movidos: Mapping[int, int] | None = None,
    con_contraliga_nueva_en: Iterable[int] = (),
    mano_de_obra_en_los_colados: bool = False,
    sin_edificios: Iterable[int] = (),
    mano_de_obra: list[dict] | None = None,
) -> bytes:
    """Un prototipo vertical sintético de `edificios` edificios («Entrega de Edificio n», en el
    nivel 2, renglón 1000·n), cada uno con «CIMENTACION EDIFICIO» (`cimentacion(n)`), «LOSA N1»
    y «LOSA N2» (`losa(n, nivel)`) y sus conceptos (`concepto_de_la_cimentacion`,
    `concepto_de_la_losa`), con los importes de `IMPORTES_DE_LA_CIMENTACION` y
    `IMPORTES_DE_LA_LOSA`.

    `sin_conceptos`: los ID de Opus de los conceptos que el archivo no trae, como si se hubieran
    quitado en Opus (o nunca hubieran estado en ese edificio). `movidos`: {ID de Opus de un
    concepto o de un agrupador: el del agrupador al que pasa}, como si se hubiera movido en Opus:
    conserva su ID y queda al final del agrupador, con lo que cuelga de él (la cimentación pasa
    con sus conceptos). `con_contraliga_nueva_en`: los edificios a cuya cimentación el
    archivo le agrega al final una contraliga (`CONTRALIGA_NUEVA`, de
    `IMPORTE_DE_LA_CONTRALIGA_NUEVA`). `mano_de_obra_en_los_colados`: las contraligas y la losa
    plana traen además la cuadrilla de colado (`_COLADO`): con los mismos importes, sube su
    precio y baja su cantidad. Sin ella, en la cimentación solo la excavación es mano de obra.
    `sin_edificios`: los que el archivo no trae, como si se hubieran quitado en Opus.
    `mano_de_obra`: la tabla `ManoDeObra` (`opus_sintetico.mano_de_obra`); sin ella, la del
    sintético, que no trae a sus categorías (la excavación, la cimbra y el colado van sin
    salario base). Se publica con lotes en el nivel 2
    (`prototipo_de_cimentacion_y_losas`) o sin lotes."""
    raiz, catalogo, vertical, *_ = opus_sintetico.renglones()
    plantilla = next(r for r in opus_sintetico.renglones() if r["RenglonDePresupuestoId"] == 22)
    sin_conceptos = set(sin_conceptos)
    movidos = movidos or {}
    con_contraliga_nueva_en = set(con_contraliga_nueva_en)
    de_la_cimentacion = dict(_CONCEPTOS_DE_LA_CIMENTACION)
    if mano_de_obra_en_los_colados:
        for cual, jornadas in _COLADO.items():
            rid, clave, descripcion, unidad, lineas = de_la_cimentacion[cual]
            colado = [*lineas, (_COLADOR, jornadas)]
            de_la_cimentacion[cual] = (rid, clave, descripcion, unidad, colado)
    insumos = {}
    recursos, componentes, precios = [], [], {}
    for rid, clave, descripcion, unidad, lineas in (
        *de_la_cimentacion.values(),
        *_CONCEPTOS_DE_LA_LOSA.values(),
    ):
        precios[rid] = sum((D(cantidad) * D(insumo[5]) for insumo, cantidad in lineas), D(0))
        recursos.append(opus_sintetico.recurso(rid, clave, descripcion, unidad, 7, precios[rid], 2))
        for insumo, cantidad in lineas:
            insumos[insumo[0]] = insumo
            componentes.append(
                opus_sintetico.linea(rid, insumo[0], cantidad, D(cantidad) * D(insumo[5]))
            )
    recursos += [opus_sintetico.recurso(*insumo) for insumo in insumos.values()]
    de_la_cimentacion[CONTRALIGA_NUEVA] = de_la_cimentacion[CT3_25X40]  # otra CT-3: su recurso

    def agrupador(rid, padre, indice, descripcion, total):
        return {
            **vertical,
            "RenglonDePresupuestoId": rid,
            "RenglonPadreId": padre,
            "Indice": indice,
            "Nivel": 3,
            "Descripcion": descripcion,
            "Total": total,
        }

    def conceptos(padre, de_cada_uno, importes):
        filas = []
        for cual, importe in importes.items():
            rid = padre + cual
            if rid in sin_conceptos:
                continue
            recurso = de_cada_uno[cual][0]
            filas.append(
                {
                    **plantilla,
                    "RenglonDePresupuestoId": rid,
                    "RenglonPadreId": padre,
                    "Indice": cual,
                    "Nivel": 4,
                    "RecursoConceptoId": recurso,
                    "Cantidad": importe / precios[recurso],
                    "PrecioUnitario": precios[recurso],
                    "Total": importe,
                }
            )
        return filas

    renglones = []
    total = D(0)
    for n in range(1, edificios + 1):
        if n in sin_edificios:
            continue
        importes = IMPORTES_DE_LA_CIMENTACION
        if n in con_contraliga_nueva_en:
            importes = {**importes, CONTRALIGA_NUEVA: IMPORTE_DE_LA_CONTRALIGA_NUEVA}
        hijos = conceptos(cimentacion(n), de_la_cimentacion, importes)
        hijos = [agrupador(cimentacion(n), 1000 * n, 1, CIMENTACION, _suma(hijos)), *hijos]
        for nivel, nombre in enumerate(LOSAS, start=1):
            de_la_losa = conceptos(
                losa(n, nivel), _CONCEPTOS_DE_LA_LOSA, IMPORTES_DE_LA_LOSA[nivel]
            )
            hijos += [
                agrupador(losa(n, nivel), 1000 * n, nivel + 1, nombre, _suma(de_la_losa)),
                *de_la_losa,
            ]
        del_edificio = _suma(hijos)
        renglones += [
            {
                **vertical,
                "RenglonDePresupuestoId": 1000 * n,
                "RenglonPadreId": vertical["RenglonDePresupuestoId"],
                "Indice": n,
                "Nivel": 2,
                "Descripcion": f"Entrega de Edificio {n}",
                "Total": del_edificio,
            },
            *hijos,
        ]
        total += del_edificio
    if movidos:
        _mover(renglones, movidos)
    renglones = [*({**r, "Total": total} for r in (raiz, catalogo, vertical)), *renglones]
    proyecto = {**opus_sintetico.tablas().proyecto, "ImporteTotal": total}
    salarios = {} if mano_de_obra is None else {"mano_de_obra": mano_de_obra}
    return archivo_sintetico(
        renglones=renglones,
        recursos=recursos,
        componentes=componentes,
        proyecto=proyecto,
        **salarios,
    )


def _mover(renglones: list[dict], movidos: Mapping[int, int]) -> None:
    """Pasa cada renglón de `movidos` al final del agrupador que dice, con lo que cuelga de él,
    un nivel abajo de su padre nuevo. Rehace el total de cada agrupador, de abajo arriba, con lo
    que ahora cuelga de él."""
    for renglon in renglones:
        if (destino := movidos.get(renglon["RenglonDePresupuestoId"])) is not None:
            renglon.update(RenglonPadreId=destino, Indice=renglon["Indice"] + 10)
    por_id = {r["RenglonDePresupuestoId"]: r for r in renglones}

    def nivel(renglon: dict) -> int:
        padre = por_id.get(renglon["RenglonPadreId"])  # Un edificio cuelga de «Vivienda vertical».
        return renglon["Nivel"] if padre is None else nivel(padre) + 1

    for renglon in renglones:
        renglon["Nivel"] = nivel(renglon)
    agrupadores = [r for r in renglones if r["TipoRenglonPresupuesto"] == 1]
    for de_arriba in sorted(agrupadores, key=lambda r: r["Nivel"], reverse=True):
        de_arriba["Total"] = sum(
            (
                r["Total"]
                for r in renglones
                if r["RenglonPadreId"] == de_arriba["RenglonDePresupuestoId"]
            ),
            D(0),
        )


def _suma(renglones: list[dict]) -> D:
    """La suma del `Total` de los conceptos de esos renglones (los del nivel 4)."""
    return sum((r["Total"] for r in renglones if r["Nivel"] == 4), D(0))


def prototipo_de_cimentacion_y_losas(obra, edificios: int = 2, **opciones):
    """Publica `con_cimentacion_y_losas(edificios, **opciones)` en la obra con lotes en el nivel
    2 (un lote por edificio), sin partidas todavía. Devuelve el presupuesto."""
    return publicar_sintetico(
        obra, con_cimentacion_y_losas(edificios, **opciones), nivel_de_lotificacion=2
    ).presupuesto


# Las partidas de Opus del sintético (`con_partidas_de_opus`, spec #515): con los conceptos del
# sintético, Firme (702, $111.34 el m2) y Muro (701, $113.40 el m2), que bajan a material, a las
# dos categorías de mano de obra (FSR distintos), a la herramienta en `(%)mo` y al equipo. Por m2
# de muro, 0.1 jornales de albañil y 0.1 de peón; por m2 de firme, 0.01 de cada uno.
FIRME, MURO_DE_BLOCK = 702, 701
# El muro de block en piezas (`muro_en_piezas_en`): la misma descripción y la misma explosión que
# el de m2, en otra unidad.
MURO_EN_PIEZAS = 703
_PRECIOS = {FIRME: D("111.34"), MURO_DE_BLOCK: D("113.40"), MURO_EN_PIEZAS: D("113.40")}
# El firme directo en «Presupuesto», arriba de los lotes: 3 m2.
FIRME_FUERA_DE_LOS_LOTES = 4


def edificio(n: int) -> int:
    """El ID de Opus de la «Entrega de Edificio n» de `con_partidas_de_opus`."""
    return 1000 * n


def con_partidas_de_opus(edificios: int = 3, *, muro_en_piezas_en: tuple[int, ...] = ()) -> bytes:
    """Un prototipo vertical sintético de `edificios` edificios («Entrega de Edificio n», en el
    nivel 2, `edificio(n)`), con cantidades distintas en cada uno:

    - «Cimentación» (+100): Firme × (100 + 10·n) m2 (110, 120, 130…).
    - «Muros» (+200): Muro × (40 + 10·n) m2 (50, 60, 70…); en el Edificio 3, además, Firme × 10.
    - Solo el Edificio 1: un Muro × 5 directo en el lote (+1), sin partida de Opus.
    - Solo el Edificio 3: «Azotea» (+300) con Muro × 7.
    - Arriba de los lotes, directo en «Presupuesto»: Firme × 3 (`FIRME_FUERA_DE_LOS_LOTES`).

    `muro_en_piezas_en`: los edificios cuyo muro de «Muros» va en piezas (`MURO_EN_PIEZAS`): el
    mismo lugar y el mismo nombre, otra unidad. Se publica con lotes en el nivel 2
    (`prototipo_de_partidas_de_opus`)."""
    raiz, catalogo, vertical, *_ = opus_sintetico.renglones()
    renglones = [
        raiz,
        catalogo,
        concepto_sintetico(FIRME_FUERA_DE_LOS_LOTES, 2, 0, 1, FIRME, "3"),
        vertical,
    ]
    for n in range(1, edificios + 1):
        lote = edificio(n)
        renglones.append(agrupador_sintetico(lote, 3, n, 2, f"Entrega de Edificio {n}"))
        if n == 1:
            renglones.append(concepto_sintetico(lote + 1, lote, 0, 3, MURO_DE_BLOCK, "5"))
        muro = MURO_EN_PIEZAS if n in muro_en_piezas_en else MURO_DE_BLOCK
        renglones += [
            agrupador_sintetico(lote + 100, lote, 1, 3, "Cimentación"),
            concepto_sintetico(lote + 101, lote + 100, 1, 4, FIRME, 100 + 10 * n),
            agrupador_sintetico(lote + 200, lote, 2, 3, "Muros"),
            concepto_sintetico(lote + 201, lote + 200, 1, 4, muro, 40 + 10 * n),
        ]
        if n == 3:
            renglones += [
                concepto_sintetico(lote + 202, lote + 200, 2, 4, FIRME, "10"),
                agrupador_sintetico(lote + 300, lote, 3, 3, "Azotea"),
                concepto_sintetico(lote + 301, lote + 300, 1, 4, MURO_DE_BLOCK, "7"),
            ]
    return _archivo_con_totales(renglones)


def prototipo_de_partidas_de_opus(obra, edificios: int = 3, **opciones):
    """Publica `con_partidas_de_opus(edificios, **opciones)` en la obra con lotes en el nivel 2,
    sin partidas de control. Devuelve el presupuesto."""
    return publicar_sintetico(
        obra, con_partidas_de_opus(edificios, **opciones), nivel_de_lotificacion=2
    ).presupuesto


def con_partidas_de_urbanizacion() -> bytes:
    """Una urbanización sintética, sin lotes: debajo de «Presupuesto» (el catálogo, renglón 2),
    «Terracerías» (3) con Firme × 20 (4); «Pavimentos» (5) con Firme × 30 (6) y, dentro,
    «Banquetas» (7) con Muro × 15 (8); y un Muro × 4 directo en el catálogo (9), sin partida de
    Opus."""
    raiz, catalogo, *_ = opus_sintetico.renglones()
    return _archivo_con_totales(
        [
            raiz,
            catalogo,
            agrupador_sintetico(3, 2, 1, 1, "Terracerías"),
            concepto_sintetico(4, 3, 1, 2, FIRME, "20"),
            agrupador_sintetico(5, 2, 2, 1, "Pavimentos"),
            concepto_sintetico(6, 5, 1, 2, FIRME, "30"),
            agrupador_sintetico(7, 5, 2, 2, "Banquetas"),
            concepto_sintetico(8, 7, 1, 3, MURO_DE_BLOCK, "15"),
            concepto_sintetico(9, 2, 3, 1, MURO_DE_BLOCK, "4"),
        ]
    )


GRAVA = 103


def con_grava_en_el_firme(**cambios) -> bytes:
    """El sintético como de otro archivo («Urbanización sintética», `de_otro_archivo`), con el
    cemento directo del firme cambiado por grava (MAT-GRA, $200 el m3; 0.5 m3 por m2 de firme, al
    mismo importe): la grava solo la trae este presupuesto. Por m2 de firme, 0.5 m3 de grava y la
    décima parte de un muro (0.01 bultos de cemento, 0.01 jornales de cada categoría)."""
    componentes = [
        c
        for c in opus_sintetico.componentes()
        if (c["MatrizDeRecursosId"], c["RecursoId"]) != (FIRME, 101)
    ] + [opus_sintetico.linea(FIRME, GRAVA, "0.5", "100")]
    recursos = [
        *opus_sintetico.recursos(),
        opus_sintetico.recurso(GRAVA, "MAT-GRA", "Grava", "m3", 1, "200"),
    ]
    return de_otro_archivo(**{"recursos": recursos, "componentes": componentes, **cambios})


def obra_de_dos_presupuestos(obra, edificios: int = 3, **cambios):
    """Publica en la obra dos presupuestos que comparten insumos con cantidades distintas: la
    vivienda (`prototipo_de_partidas_de_opus(obra, edificios)`, «Arboleda sintético», con lotes) y
    la urbanización (`con_grava_en_el_firme(**cambios)`, sin lotes), que trae además la grava.
    Devuelve los dos presupuestos, en ese orden (el de la obra, por nombre)."""
    vivienda = prototipo_de_partidas_de_opus(obra, edificios)
    urbanizacion = publicar_sintetico(obra, con_grava_en_el_firme(**cambios)).presupuesto
    return vivienda, urbanizacion


def agrupador_sintetico(rid: int, padre: int, indice: int, nivel: int, nombre: str) -> dict:
    """Un agrupador del sintético: el renglón `rid` bajo `padre`, en su lugar (`indice`) y su
    nivel, con ese nombre. Su total lo pone `con_totales`."""
    vertical = opus_sintetico.renglones()[2]
    return {
        **vertical,
        "RenglonDePresupuestoId": rid,
        "RenglonPadreId": padre,
        "Indice": indice,
        "Nivel": nivel,
        "Descripcion": nombre,
    }


def concepto_sintetico(
    rid: int, padre: int, indice: int, nivel: int, recurso: int, cantidad, precio=None
) -> dict:
    """Un concepto del sintético: el renglón `rid` bajo `padre`, en su lugar (`indice`) y su
    nivel, de esa cantidad del `recurso` a su `precio` unitario (sin él, el del Firme o el del
    Muro del sintético)."""
    plantilla = next(r for r in opus_sintetico.renglones() if r["RenglonDePresupuestoId"] == 22)
    precio = _PRECIOS[recurso] if precio is None else D(precio)
    return {
        **plantilla,
        "RenglonDePresupuestoId": rid,
        "RenglonPadreId": padre,
        "Indice": indice,
        "Nivel": nivel,
        "RecursoConceptoId": recurso,
        "Cantidad": D(cantidad),
        "PrecioUnitario": precio,
        "Total": D(cantidad) * precio,
    }


def con_totales(renglones: list[dict]) -> list[dict]:
    """Los mismos renglones con el total de cada agrupador (y el de la raíz): la suma de los
    conceptos que cuelgan de él."""
    padres = {r["RenglonDePresupuestoId"]: r["RenglonPadreId"] for r in renglones}
    totales: dict[int, D] = {}
    for renglon in renglones:
        if renglon["RecursoConceptoId"] is None:
            continue
        actual = renglon["RenglonPadreId"]
        while actual is not None:
            totales[actual] = totales.get(actual, D(0)) + renglon["Total"]
            actual = padres[actual]
    return [
        r if r["RecursoConceptoId"] else {**r, "Total": totales.get(r["RenglonDePresupuestoId"], 0)}
        for r in renglones
    ]


def _archivo_con_totales(renglones: list[dict]) -> bytes:
    """El archivo del sintético con esos renglones: cada agrupador (y la raíz) con la suma de sus
    conceptos (`_archivo_sumado`), y el recurso del muro en piezas."""
    recursos = [
        *opus_sintetico.recursos(),
        opus_sintetico.recurso(
            MURO_EN_PIEZAS, "C-MURO-PZA", "Muro de block", "pza", 7, "113.40", 2
        ),
    ]
    componentes = opus_sintetico.componentes()
    componentes += [
        {**c, "MatrizDeRecursosId": MURO_EN_PIEZAS}
        for c in componentes
        if c["MatrizDeRecursosId"] == MURO_DE_BLOCK
    ]
    return _archivo_sumado(renglones, recursos=recursos, componentes=componentes)


def _archivo_sumado(renglones: list[dict], **tablas) -> bytes:
    """El archivo del sintético con esos renglones, cada agrupador (y la raíz) con la suma de sus
    conceptos (`con_totales`) y el proyecto con el importe de la raíz; `tablas`, las demás que
    cambian (`archivo_sintetico`)."""
    renglones = con_totales(renglones)
    raiz = next(r for r in renglones if r["RenglonPadreId"] is None)
    proyecto = {**opus_sintetico.tablas().proyecto, "ImporteTotal": raiz["Total"]}
    return archivo_sintetico(renglones=renglones, proyecto=proyecto, **tablas)


# «Barda» y «Losa» del Edificio 1 en `con_barda_y_losa_en_el_edificio_1`: cada agrupador con su
# concepto en el renglón siguiente.
BARDA, LOSA = 25, 27


def con_barda_y_losa_en_el_edificio_1() -> bytes:
    """El sintético con dos edificios, sin el 3: el Edificio 1 trae, además de «Cimentación» (23) y
    «Muros» (21), «Barda» (`BARDA`, 10 m2 de muro) y «Losa» (`LOSA`, 10 m2 de firme), en ese
    orden."""
    return _archivo_sumado(_renglones_con_barda_y_losa())


def barda_y_losa_tras_la_version() -> bytes:
    """`con_barda_y_losa_en_el_edificio_1` tras la versión que pasa «Muros» del Edificio 1 al 2
    (como `muros_del_edificio_1_al_2`), sube su «Cimentación» arriba de los lotes (como
    `arriba_de_los_lotes(23)`) y quita su «Barda»; «Losa» se queda. Los dos lotes siguen
    vigentes."""
    renglones = [
        r
        for r in _renglones_con_barda_y_losa()
        if r["RenglonDePresupuestoId"] not in (BARDA, BARDA + 1)
    ]
    _muros_del_1_al_2(renglones)
    subir_arriba_de_los_lotes(renglones, 23)
    return _archivo_sumado(renglones)


def _renglones_con_barda_y_losa() -> list[dict]:
    """Los renglones de `con_barda_y_losa_en_el_edificio_1`, sin sumar."""
    renglones = [
        r for r in opus_sintetico.renglones() if not 30 <= r["RenglonDePresupuestoId"] <= 34
    ]
    por_id = {r["RenglonDePresupuestoId"]: r for r in renglones}
    for agrupador, nombre, concepto, indice in ((BARDA, "Barda", 22, 3), (LOSA, "Losa", 24, 4)):
        plantilla = por_id[concepto]
        renglones += [
            {
                **por_id[21],
                "RenglonDePresupuestoId": agrupador,
                "Indice": indice,
                "Descripcion": nombre,
            },
            {
                **plantilla,
                "RenglonDePresupuestoId": agrupador + 1,
                "RenglonPadreId": agrupador,
                "Cantidad": D("10"),
                "Total": plantilla["PrecioUnitario"] * 10,
            },
        ]
    return renglones


def elegir_barda_y_losa(quien, presupuesto) -> None:
    """Elige como partidas de control «Barda» y «Losa» del Edificio 1
    (`con_barda_y_losa_en_el_edificio_1`), que no tienen réplicas."""
    partidas.elegir(quien, presupuesto, [renglon_de_opus(presupuesto, i) for i in (BARDA, LOSA)])
