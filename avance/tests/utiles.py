"""Obras, fotos y alcance de contratistas para las pruebas del avance (y de las apps de
arriba)."""

import contextlib
import datetime
from decimal import Decimal as D
from types import SimpleNamespace

from django.contrib.auth import get_user_model

from avance import alcance
from avance.models import CapturaDeAvance
from compras.tests.utiles import arboleda
from cuentas.models import Contratista
from obras.models import Maistro
from obras.tests.utiles import asignar, crear_maistro, crear_usuario
from presupuesto import partidas, vigente
from presupuesto.models import PartidaDeControl, Presupuesto, Renglon, RenglonDeVersion
from presupuesto.tests import opus_sintetico
from presupuesto.tests.utiles import (
    BARDA,
    CIMBRA_DE_LOSA,
    LOSA,
    MALLA_DE_LOSA,
    TRABES,
    archivo_sintetico,
    barda_y_losa_tras_la_version,
    cimentacion,
    con_barda_y_losa_en_el_edificio_1,
    con_cimentacion_y_losas,
    concepto_de_la_losa,
    elegir_barda_y_losa,
    partida_de_opus,
    prototipo_de_cimentacion_y_losas,
    publicar_sintetico,
    renglon_de_opus,
)

# El muro partido vive en la raíz (almacén y compras no dependen de avance); se reexporta para
# las pruebas que lo importan de aquí.
from tests.muro_partido import muro_partido as muro_partido

# Lo que el Edificio 1 gana en `con_diez_partidas`, en el orden del árbol (después de
# «Cimentación» y «Muros»): con el nivel en el nombre, la etiqueta propuesta es ese nivel.
OTRAS_DEL_EDIFICIO_1 = (
    "Muro PB",
    "Losa PB",
    "Escalera PB",
    "Muro N1",
    "Losa N1",
    "Muro N2",
    "Losa N2",
    "Pintura",
)
_IMPORTE = D("113.40")  # el de cada concepto nuevo: un m2 de muro


def con_diez_partidas(otras=OTRAS_DEL_EDIFICIO_1) -> bytes:
    """El sintético con ocho agrupadores más en el Edificio 1 (renglones 100 a 107), cada uno con
    un concepto de muro (200 a 207): con «Muros» y «Cimentación», diez en ese lote. Con `otras`
    (hasta 99 nombres), esos agrupadores en lugar de los ocho."""
    renglones = opus_sintetico.renglones()
    muros, muro = renglones[4], renglones[5]  # «Muros» del Edificio 1 (21) y su concepto (22)
    for i, nombre in enumerate(otras):
        renglones += [
            {
                **muros,
                "RenglonDePresupuestoId": 100 + i,
                "RenglonPadreId": 20,
                "Indice": 3 + i,
                "Descripcion": nombre,
                "Total": _IMPORTE,
            },
            {
                **muro,
                "RenglonDePresupuestoId": 200 + i,
                "RenglonPadreId": 100 + i,
                "Indice": 1,
                "Cantidad": D("1"),
                "Total": _IMPORTE,
            },
        ]
    importe = opus_sintetico.tablas().proyecto["ImporteTotal"] + _IMPORTE * len(otras)
    return archivo_sintetico(
        renglones=renglones, proyecto={**opus_sintetico.tablas().proyecto, "ImporteTotal": importe}
    )


def edificio_1_con_diez(obra, control, otras=OTRAS_DEL_EDIFICIO_1):
    """Publica `con_diez_partidas` en la obra (lotes en el nivel 2) y control de obra elige las
    diez del Edificio 1 (sus etiquetas, las propuestas). Devuelve las diez, en el orden del
    árbol. Con `otras`, las de `con_diez_partidas(otras)`: dos más que `otras`."""
    contenido = con_diez_partidas(otras)
    presupuesto = publicar_sintetico(obra, contenido, nivel_de_lotificacion=2).presupuesto
    ids = [21, 23, *range(100, 100 + len(otras))]
    partidas.elegir(
        control, presupuesto, list(Renglon.objects.filter(presupuesto=presupuesto, opus_id__in=ids))
    )
    return [p for p in vigente.partidas(presupuesto) if p.lote.nombre == "Entrega de Edificio 1"]


# Lo que cuesta cada edificio del sintético que `importes_redondos` deja como estaba, y lo que
# pesa en el % físico: sin la bolsa (Muros 4,440 y Firme 13,332.4444).
EDIFICIO_DEL_SINTETICO = D("17896.80")
EDIFICIO_SIN_LA_BOLSA = D("17772.4444")


def importes_redondos(muros=100, cimentacion=300, limpieza=500) -> bytes:
    """El sintético con el Edificio 1 a importes redondos, con un concepto nuevo de 100 el m2:
    «Muros» (21) de 100, «Cimentación» (23) de 300 y un agrupador más, «Limpieza» (25, con su
    concepto 26), de 500 (o los importes que se le den, múltiplos de 100). Los edificios 2 y 3
    quedan como estaban."""
    muro = next(r for r in opus_sintetico.recursos() if r["RecursoId"] == 701)
    cien = {**muro, "RecursoId": 703, "Clave": "C-CIEN", "CostoUnitario": D("100")}
    medio_bulto = {
        **opus_sintetico.componentes()[0],
        "MatrizDeRecursosId": 703,
        "RecursoId": 101,  # cemento, 200 el bulto
        "Cantidad": D("0.5"),
        "Total": D("100"),
    }
    edificio_1 = muros + cimentacion + limpieza
    total = 2 * EDIFICIO_DEL_SINTETICO + edificio_1
    renglones = []
    for renglon in opus_sintetico.renglones():
        rid = renglon["RenglonDePresupuestoId"]
        importe = {1: total, 2: total, 3: total, 20: edificio_1, 21: muros, 22: muros}
        importe |= {23: cimentacion, 24: cimentacion}
        if rid in importe:
            renglon["Total"] = D(importe[rid])
        if rid in (22, 24):
            renglon.update(
                RecursoConceptoId=703, PrecioUnitario=D("100"), Cantidad=D(importe[rid]) / 100
            )
        renglones.append(renglon)
        if rid == 24:
            muros, concepto = renglones[-4], renglones[-1]
            renglones += [
                {**muros, "RenglonDePresupuestoId": 25, "Indice": 3, "Descripcion": "Limpieza"},
                {**concepto, "RenglonDePresupuestoId": 26, "RenglonPadreId": 25},
            ]
            renglones[-2]["Total"] = renglones[-1]["Total"] = D(limpieza)
            renglones[-1]["Cantidad"] = D(limpieza) / 100
    return archivo_sintetico(
        renglones=renglones,
        recursos=[*opus_sintetico.recursos(), cien],
        componentes=[*opus_sintetico.componentes(), medio_bulto],
        proyecto={**opus_sintetico.tablas().proyecto, "ImporteTotal": total},
    )


def con_importes_redondos(obra, control):
    """Publica `importes_redondos` en la obra (lotes en el nivel 2) y control de obra elige
    «Muros» y «Cimentación» (con sus réplicas); «Limpieza» se queda sin partida. Devuelve el
    presupuesto."""
    presupuesto = publicar_sintetico(obra, importes_redondos(), nivel_de_lotificacion=2).presupuesto
    partidas.elegir(
        control,
        presupuesto,
        list(Renglon.objects.filter(presupuesto=presupuesto, opus_id__in=(21, 23))),
    )
    return presupuesto


class AlcanceFalso:
    """Una fuente de alcance (`avance.alcance.FuenteDeAlcance`) sin contratos: las partidas ×
    lote que la prueba le da a un contratista (`dar`), en cualquier obra."""

    def __init__(self):
        self._contratista: dict = {}

    def dar(self, *cargos, contratista: str = "Muros del Arboleda") -> None:
        """Deja los cargos en el alcance del contratista con ese nombre (se da de alta la
        primera vez)."""
        suyo = Contratista.objects.get_or_create(nombre=contratista)[0]
        for par in {vigente.par_de_pk(cargo) for cargo in cargos}:
            self._contratista[par] = suyo

    def contratistas(self, pares):
        return {par: self._contratista[par] for par in pares if par in self._contratista}


@contextlib.contextmanager
def alcance_falso():
    """Registra un `AlcanceFalso` mientras dura el bloque y restaura la fuente anterior."""
    falso = AlcanceFalso()
    anterior = alcance.registrar_fuente_de_alcance(falso)
    try:
        yield falso
    finally:
        alcance.registrar_fuente_de_alcance(anterior)


def el_maistro(obra):
    """El maistro mayor con el que las pruebas capturan lo que no es de un contratista (#233):
    «Chuy Ibarra», activo en la obra; se da de alta la primera vez."""
    nombre = "Chuy Ibarra"
    return Maistro.objects.filter(nombre=nombre, obras=obra).first() or crear_maistro(
        obra, nombre=nombre
    )


def barda_y_losa_en_el_edificio_1():
    """El caso base de #853 antes de la versión (`con_barda_y_losa_en_el_edificio_1`), sin
    programa ni avance: el `arboleda` con «Barda» y «Losa» del Edificio 1 elegidas, sus dos lotes,
    «Entrega de Edificio 1» y «Entrega de Edificio 2» (`g.e1`, `g.e2`), y en el primero
    «Muros», «Cimentación», «Barda» y «Losa» (`g.muros_1`, `g.cimentacion_1`, `g.barda`,
    `g.losa`). `publicar_la_version_de_barda_y_losa` publica la versión."""
    g = arboleda(contenido=con_barda_y_losa_en_el_edificio_1())
    elegir_barda_y_losa(get_user_model().objects.get(username="control"), g.presupuesto)
    g.e1, g.e2 = vigente.lotes(g.presupuesto)
    g.muros_1, g.cimentacion_1, g.barda, g.losa = (
        partida_de_opus(opus_id) for opus_id in (21, 23, BARDA, LOSA)
    )
    assert {p.lote for p in (g.muros_1, g.cimentacion_1, g.barda, g.losa)} == {g.e1}
    return g


def publicar_la_version_de_barda_y_losa(g) -> None:
    """Publica la versión del caso base (`barda_y_losa_tras_la_version`): pasa «Muros» a «Entrega
    de Edificio 2», deja «Cimentación» fuera de los lotes y quita «Barda»; «Losa» se queda. Relee
    las cuatro partidas de `g` (`barda_y_losa_en_el_edificio_1`), con su lote de hoy."""
    publicar_sintetico(g.obra, barda_y_losa_tras_la_version())
    for nombre in ("muros_1", "cimentacion_1", "barda", "losa"):
        partida = PartidaDeControl.objects.select_related("lote").get(pk=getattr(g, nombre).pk)
        setattr(g, nombre, partida)


# Las partidas con medida del avance (#23, spec #20) en el Edificio 1 de `con_cimentacion_y_losas`:
# «Cimbra de losa» (la cimbra de «LOSA N1»), «Losa de azotea» (la malla de «LOSA N2», con ese
# nombre corto) y «Muro de block» (las trabes de «LOSA N1», con ese nombre corto), conceptos; y el
# agrupador «CIMENTACION» («CIMENTACION EDIFICIO», con ese nombre corto), sin medida.
CIMBRA_1 = concepto_de_la_losa(1, 1, CIMBRA_DE_LOSA)
LOSA_DE_AZOTEA_1 = concepto_de_la_losa(1, 2, MALLA_DE_LOSA)
MURO_DE_BLOCK_1 = concepto_de_la_losa(1, 1, TRABES)
CIMENTACION_1 = cimentacion(1)
MEDIDAS_DEL_EDIFICIO_1 = {
    CIMBRA_1: ("40", "M2"),
    LOSA_DE_AZOTEA_1: ("51.80", "M3"),
    MURO_DE_BLOCK_1: ("120", "M2"),
}


def medir(presupuesto, opus_id: int, cantidad: str, unidad: str) -> None:
    """La cantidad y la unidad del concepto con ese ID de Opus en la versión vigente, como si Opus
    las trajera: su medida del avance."""
    la_vigente = Presupuesto.objects.get(pk=presupuesto.pk).vigente_id
    RenglonDeVersion.objects.filter(
        version=la_vigente, renglon=renglon_de_opus(presupuesto, opus_id)
    ).update(cantidad=D(cantidad), unidad=unidad)


def con_medidas(obra, control) -> SimpleNamespace:
    """Publica `con_cimentacion_y_losas` (dos edificios) en la obra y control de obra elige
    «Cimbra de losa» (40 M2), «Losa de azotea» (51.80 M3), «Muro de block» (120 M2) y el agrupador
    «CIMENTACION», del Edificio 1 (con sus réplicas en el 2). Con un residente que captura y el
    maistro mayor «Maistro A», activo en la obra. Devuelve todo eso, las partidas como las lee la
    hoja (`vigente.partidas`)."""
    presupuesto = prototipo_de_cimentacion_y_losas(obra, edificios=2)
    nombres = {
        LOSA_DE_AZOTEA_1: "Losa de azotea",
        MURO_DE_BLOCK_1: "Muro de block",
        CIMENTACION_1: "CIMENTACION",
    }
    partidas.elegir(
        control,
        presupuesto,
        [renglon_de_opus(presupuesto, i) for i in (CIMBRA_1, *nombres)],
        nombres={renglon_de_opus(presupuesto, i): nombre for i, nombre in nombres.items()},
    )
    for opus_id, (cantidad, unidad) in MEDIDAS_DEL_EDIFICIO_1.items():
        medir(presupuesto, opus_id, cantidad, unidad)
    residente = crear_usuario("residente")
    asignar(residente, "residente", obra)
    por_su_renglon = {p.renglon.opus_id: p for p in vigente.partidas(presupuesto)}
    return SimpleNamespace(
        obra=obra,
        presupuesto=presupuesto,
        residente=residente,
        maistro=crear_maistro(obra, nombre="Maistro A"),
        cimbra=por_su_renglon[CIMBRA_1],
        losa=por_su_renglon[LOSA_DE_AZOTEA_1],
        muro=por_su_renglon[MURO_DE_BLOCK_1],
        cimentacion=por_su_renglon[CIMENTACION_1],
    )


def version_nueva_con(presupuesto, medidas: dict) -> None:
    """Publica una versión nueva del presupuesto de `con_medidas` con las mismas medidas, salvo
    las que se le den por ID de Opus (`{CIMBRA_1: ("36", "M2")}`)."""
    publicar_sintetico(presupuesto.obra, con_cimentacion_y_losas(2))
    nuevas = {**MEDIDAS_DEL_EDIFICIO_1, **medidas}
    for opus_id, (cantidad, unidad) in nuevas.items():
        medir(presupuesto, opus_id, cantidad, unidad)


# La rejilla de la hoja de avance (#24, spec #20): un edificio con sus agrupadores y conceptos a la
# medida (`opus_de_la_rejilla`). Cada concepto: (descripción, unidad, cantidad, importe, bolsa);
# cada agrupador: (clave, descripción, [conceptos]). El agrupador i (desde 1) es el renglón
# 1000 + 100·i y su concepto j, 1000 + 100·i + j.
CONCRETO_EN_ZAPATAS = 'CONCRETO F\u00b4C=250 KG/CM2 TMA 3/4" EN ZAPATAS'  # con el acento suelto
FIRME_DE_CONCRETO = "FIRME DE CONCRETO"
BARRENANCLA = "BARRENANCLA CON ADHESIVO HIT-RE 500"
# A, B, C y D de los casos de #24: A, concepto de «CIMENTACION EDIFICIO», 51.80 M3; B, de «LOSA
# N1», 498.80 M2; C, el agrupador «M-02 MURO N2» (un muro de 10 M2 adentro); D, concepto de un
# agrupador sin descripción, 5 PZA. Todos a 200 la unidad.
CUATRO = [
    ("", "CIMENTACION EDIFICIO", [(CONCRETO_EN_ZAPATAS, "M3", "51.80", "10360", "0")]),
    ("", "LOSA N1", [(FIRME_DE_CONCRETO, "M2", "498.80", "99760", "0")]),
    ("M-02", "MURO N2", [("MURO DE BLOCK", "M2", "10", "2000", "0")]),
    ("", "", [(BARRENANCLA, "PZA", "5", "1000", "0")]),
]
OPUS_A, OPUS_B, OPUS_C, OPUS_D = 1101, 1201, 1300, 1401


def renglon_de_la_rejilla(agrupador: int, concepto: int = 0) -> int:
    """El ID de Opus del agrupador (desde 1) de `opus_de_la_rejilla` o de su concepto (desde 1)."""
    return 1000 + 100 * agrupador + concepto


def opus_de_la_rejilla(agrupadores, *, edificio: str = "Edificio A", movidos=None) -> bytes:
    """Un sintético con un solo edificio (`edificio`, en el nivel 2) y en él `agrupadores`, cada
    uno con su clave, su descripción y sus conceptos (`CUATRO`). Cada concepto, con su propio
    recurso en su unidad: el importe sin la bolsa en cemento y, con `bolsa`, la mano de obra que
    la lleva y la herramienta en `(%)mo` (la bolsa de la obra) al 100 % de ella. `movidos`:
    {ID de Opus de un concepto: el del agrupador al que pasa}, como si se hubiera movido en Opus:
    conserva su ID y queda al final del agrupador."""
    raiz, catalogo, vertical, *_ = opus_sintetico.renglones()
    plantilla = next(r for r in opus_sintetico.renglones() if r["RenglonDePresupuestoId"] == 22)
    recursos, componentes, renglones = [], [], []
    total = D(0)
    for i, (clave, descripcion, conceptos) in enumerate(agrupadores, start=1):
        del_agrupador = D(0)
        filas = []
        for j, (nombre, unidad, cantidad, importe, bolsa) in enumerate(conceptos, start=1):
            rid = renglon_de_la_rejilla(i, j)
            recurso = 800 + 10 * i + j
            cantidad, importe, bolsa = D(cantidad), D(importe), D(bolsa)
            pu = importe / cantidad
            con_bolsa = bolsa / cantidad
            cemento = pu - 2 * con_bolsa
            recursos.append(opus_sintetico.recurso(recurso, f"C-{rid}", nombre, unidad, 7, pu, 2))
            componentes.append(opus_sintetico.linea(recurso, 101, cemento / 200, cemento))
            if bolsa:
                componentes += [
                    opus_sintetico.linea(recurso, 210, con_bolsa / 800, con_bolsa),
                    opus_sintetico.linea(recurso, 301, "1", con_bolsa),
                ]
            filas.append(
                {
                    **plantilla,
                    "RenglonDePresupuestoId": rid,
                    "RenglonPadreId": renglon_de_la_rejilla(i),
                    "Indice": j,
                    "Nivel": 4,
                    "RecursoConceptoId": recurso,
                    "Cantidad": cantidad,
                    "PrecioUnitario": pu,
                    "Total": importe,
                }
            )
            del_agrupador += importe
        renglones += [
            {
                **vertical,
                "RenglonDePresupuestoId": renglon_de_la_rejilla(i),
                "RenglonPadreId": 1000,
                "Indice": i,
                "Nivel": 3,
                "ClaveDeRenglon": clave or None,
                "Descripcion": descripcion,
                "Total": del_agrupador,
            },
            *filas,
        ]
        total += del_agrupador
    for renglon in renglones:
        if (destino := (movidos or {}).get(renglon["RenglonDePresupuestoId"])) is not None:
            renglon.update(RenglonPadreId=destino, Indice=renglon["Indice"] + 10)
    for agrupador in (r for r in renglones if r["Nivel"] == 3):
        agrupador["Total"] = sum(
            (
                r["Total"]
                for r in renglones
                if r["RenglonPadreId"] == agrupador["RenglonDePresupuestoId"]
            ),
            D(0),
        )
    del_edificio = {
        **vertical,
        "RenglonDePresupuestoId": 1000,
        "RenglonPadreId": vertical["RenglonDePresupuestoId"],
        "Indice": 1,
        "Nivel": 2,
        "Descripcion": edificio,
        "Total": total,
    }
    arriba = [{**r, "Total": total} for r in (raiz, catalogo, vertical)]
    return archivo_sintetico(
        renglones=[*arriba, del_edificio, *renglones],
        recursos=[*opus_sintetico.recursos(), *recursos],
        componentes=[*opus_sintetico.componentes(), *componentes],
        proyecto={**opus_sintetico.tablas().proyecto, "ImporteTotal": total},
    )


def de_la_rejilla(
    obra,
    control,
    agrupadores,
    elegidos,
    etiquetas=(),
    *,
    con_lotes=True,
    juntas=None,
    residente="residente",
    edificio="Edificio A",
):
    """Publica `opus_de_la_rejilla(agrupadores)` en la obra (con lotes en el nivel 2, o sin
    lotes) y control de obra elige los renglones `elegidos` (IDs de Opus), con sus `etiquetas`
    (una por elegido; vacía, la propuesta), y junta en una partida de varios conceptos los de cada
    nombre de `juntas` (`{nombre: [IDs de Opus]}`). Con un residente que captura y el maistro
    mayor «Maistro A», activo en la obra. Devuelve todo eso, con las partidas como las lee la hoja
    (`vigente.partidas`) en `partidas`: las de `elegidos` en su orden y luego las de
    `juntas`; y el lote de la primera (None sin lotes). `residente`: el usuario del residente,
    distinto en cada obra si una prueba arma dos; `edificio`, el nombre del lote."""
    contenido = opus_de_la_rejilla(agrupadores, edificio=edificio)
    nivel = 2 if con_lotes else None
    presupuesto = publicar_sintetico(obra, contenido, nivel_de_lotificacion=nivel).presupuesto
    if elegidos:
        partidas.elegir(control, presupuesto, [renglon_de_opus(presupuesto, i) for i in elegidos])
    for nombre, conceptos in (juntas or {}).items():
        partidas.juntar(
            control, presupuesto, [renglon_de_opus(presupuesto, i) for i in conceptos], nombre
        )
    for opus_id, etiqueta in zip(elegidos, etiquetas, strict=False):
        if etiqueta:
            PartidaDeControl.objects.filter(
                renglon__opus_id=opus_id, presupuesto=presupuesto
            ).update(etiqueta=etiqueta)
    residente = crear_usuario(residente)
    asignar(residente, "residente", obra)
    vigentes = vigente.partidas(presupuesto)
    por_su_renglon = {p.renglon.opus_id: p for p in vigentes if p.renglon_id}
    por_su_nombre = {p.nombre_corto: p for p in vigentes if not p.renglon_id}
    elegidas = [por_su_renglon[i] for i in elegidos] + [por_su_nombre[n] for n in juntas or {}]
    return SimpleNamespace(
        obra=obra,
        presupuesto=presupuesto,
        lote=elegidas[0].lote,
        residente=residente,
        maistro=crear_maistro(obra, nombre="Maistro A"),
        partidas=elegidas,
    )


def cuatro(obra, control) -> SimpleNamespace:
    """A, B, C y D (`CUATRO`) en el lote «Edificio A», con las etiquetas PB, N1, N2 y N2, como
    `de_la_rejilla`: `a`, `b`, `c` y `d`."""
    elegidos = (OPUS_A, OPUS_B, OPUS_C, OPUS_D)
    datos = de_la_rejilla(obra, control, CUATRO, elegidos, ("PB", "N1", "N2", "N2"))
    datos.a, datos.b, datos.c, datos.d = datos.partidas
    return datos


def ya_en(datos, partida, paso: int, medida: tuple[str, str, str] | None = None, **campos):
    """La partida de `datos` (`con_medidas`) ya está en `paso` en su lote: una captura de antes,
    del residente, con la instantánea `medida` (cantidad, total y unidad) si se capturó en
    cantidad. Escrita directo en la base: es el punto de partida de una prueba."""
    cantidad, total, unidad = medida or (None, None, "")
    return CapturaDeAvance.objects.create(
        obra=datos.obra,
        partida=partida,
        lote_id=partida.lote_id,
        paso=paso,
        fecha=datetime.date(2026, 10, 1),
        capturada_por=datos.residente,
        medida_cantidad=cantidad and D(cantidad),
        medida_total=total and D(total),
        medida_unidad=unidad,
        **campos,
    )
