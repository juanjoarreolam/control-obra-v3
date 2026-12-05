"""Obras, fotos y alcance de contratistas para las pruebas del avance (y de las apps de
arriba)."""

import contextlib
from decimal import Decimal as D

from django.contrib.auth import get_user_model

from avance import alcance
from compras.tests.utiles import arboleda
from cuentas.models import Contratista
from obras.models import Maistro
from obras.tests.utiles import crear_maistro
from presupuesto import partidas, vigente
from presupuesto.models import PartidaDeControl, Renglon
from presupuesto.tests import opus_sintetico
from presupuesto.tests.utiles import (
    BARDA,
    LOSA,
    archivo_sintetico,
    barda_y_losa_tras_la_version,
    con_barda_y_losa_en_el_edificio_1,
    elegir_barda_y_losa,
    partida_de_opus,
    publicar_sintetico,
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
