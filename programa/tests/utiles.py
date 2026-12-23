"""Ayudas para las pruebas del programa (hoy es el martes 20/10/2026, `conftest._martes`)."""

import datetime
from dataclasses import dataclass
from decimal import Decimal

from django.urls import reverse

from avance.tests.utiles import barda_y_losa_en_el_edificio_1
from obras.tests.utiles import asignar, crear_obra, crear_usuario
from presupuesto import partidas, vigente
from presupuesto.models import PartidaDeControl
from presupuesto.tests.utiles import (
    CIMBRA,
    CONCRETO,
    MALLA,
    clasificar,
    con_edificios,
    concepto_del_muro,
    muro,
    prototipo_de_muros,
    publicar_sintetico,
    renglon_de_opus,
)
from programa import actividades
from programa.models import ActividadProgramada
from programa.reglas import Cambio
from subcontratos import contratos
from subcontratos.tests import utiles as de_subcontratos

EN_CURSO = datetime.date(2026, 10, 19)  # el lunes de la semana en curso


@dataclass
class Muros:
    """Lo de `muros_de_conceptos`: la obra, su presupuesto y quienes la trabajan."""

    obra: object
    presupuesto: object
    control: object
    residente: object
    compras: object
    direccion: object

    def partida(self, edificio: int, nivel: int, cual: int | None = None) -> PartidaDeControl:
        """La partida del concepto `cual` de ese muro o, sin `cual`, la del muro entero."""
        opus_id = (
            muro(edificio, nivel) if cual is None else concepto_del_muro(edificio, nivel, cual)
        )
        return PartidaDeControl.objects.get(presupuesto=self.presupuesto, renglon__opus_id=opus_id)

    def cimbra(self, edificio: int) -> PartidaDeControl:
        return self.partida(edificio, 1, CIMBRA)

    def malla(self, edificio: int) -> PartidaDeControl:
        return self.partida(edificio, 1, MALLA)

    def concreto(self, edificio: int) -> PartidaDeControl:
        return self.partida(edificio, 1, CONCRETO)

    def muro_n2(self, edificio: int) -> PartidaDeControl:
        return self.partida(edificio, 2)

    def lote(self, edificio: int):
        return vigente.lotes(self.presupuesto)[edificio - 1]

    def clave(self, partida) -> int:
        """La de su posición: lo que manda el paso de la partida (`paso-<clave>`)."""
        return vigente.posicion(partida).clave

    @property
    def url(self) -> str:
        """«Programar en varios lotes» del presupuesto."""
        return reverse("programa:en_masa", args=[self.presupuesto.pk])


def muros_de_conceptos() -> Muros:
    """`prototipo_de_muros` con tres lotes, clasificados (`clasificar`), en el que el Edificio 3
    no trae la malla del «MURO N1». Como en `test_conceptos_como_partidas`, control de obra elige
    el «MURO N2» entero y la cimbra del «MURO N1» y después los conceptos que le faltan a la rama
    modelo: con etiqueta «N1», «MURO N1 › Cimbra de muro» (3 lotes), «MURO N1 › Malla
    electrosoldada en muro» (2) y «MURO N1 › Concreto en muro» (3); con «N2», «MURO N2» (3).
    Con un residente, compras y dirección."""
    obra = crear_obra()
    control = crear_usuario("control")
    asignar(control, "control-de-obra", obra)
    usuarios = {}
    for rol in ("residente", "compras", "direccion"):
        usuarios[rol] = crear_usuario(rol)
        asignar(usuarios[rol], rol, obra)
    presupuesto = prototipo_de_muros(obra, sin_malla_en=(3,))
    elegidos = [muro(1, 2), concepto_del_muro(1, 1, CIMBRA)]
    partidas.elegir(control, presupuesto, [renglon_de_opus(presupuesto, i) for i in elegidos])
    partidas.elegir_los_conceptos_sin_partida(control, presupuesto)
    clasificar(obra, vigente.lotes(presupuesto))
    return Muros(obra, presupuesto, control, **usuarios)


def una_escalera_entre_dos_muros(obra, control):
    """Un edificio, un solo lote («Entrega de Edificio 1»), con tres agrupadores seguidos en el
    árbol: «Muro N1», «Escalera N1» y otro «Muro N1», que se llama igual que el primero. Cada uno
    trae su m2 de muro de block y control de obra elige los tres conceptos, todos con etiqueta
    «N1»: «Muro N1 › Muro de block», «Escalera N1 › Muro de block» y otra vez «Muro N1 › Muro de
    block». La escalera se mete entre los dos «Muro N1». Devuelve el presupuesto."""
    forma = ("N1", "Escalera N1", "Muro N1")  # «N1» es el «Muro N1» de siempre (1020)
    presupuesto = publicar_sintetico(
        obra, con_edificios(1, formas={1: forma}), nivel_de_lotificacion=2
    ).presupuesto
    conceptos = [renglon_de_opus(presupuesto, agrupador + 1) for agrupador in (1020, 1050, 1060)]
    partidas.elegir(control, presupuesto, conceptos, etiquetas={c: "N1" for c in conceptos})
    return presupuesto


def semana(n: int) -> datetime.date:
    """El inicio de la semana `n` de una obra que empieza en lunes: 0 la en curso, 1 a 4 las
    editables."""
    return EN_CURSO + datetime.timedelta(weeks=n)


def programar(quien, obra, partida, n: int, paso: int | None, *, lote="hoy", parcial=False):
    """Programa la partida en su lote de hoy (o en `lote`) al `paso` en la semana `n`."""
    lote = partida.lote if lote == "hoy" else lote
    return actividades.guardar(
        quien, obra, [Cambio(partida, lote, semana(n), paso)], parcial=parcial
    )


def programado(partida, lote="hoy") -> dict[int, int]:
    """{n de la semana: paso} de la partida en su lote de hoy (o en `lote`)."""
    lote = partida.lote if lote == "hoy" else lote
    filas = ActividadProgramada.objects.filter(partida=partida, lote=lote)
    return {(a.semana - EN_CURSO).days // 7: a.paso for a in filas}


def de_un_contratista(g, nombre: str, *partidas, precio=Decimal("1000")):
    """Un contrato autorizado del contratista `nombre` con esas partidas (cada una en su lote de
    hoy) en el alcance, que captura el residente y autoriza dirección de la obra de `g`
    (`compras.tests.utiles.arboleda`)."""
    elegido = de_subcontratos.contrato(g.obra, g.residente, nombre)
    pks = {p.pk for p in partidas}
    entran = [
        contratos.Entra(posicion.clave, cargos, precio)
        for posicion in vigente.posiciones(g.presupuesto)
        if (cargos := [p for p in posicion.partidas if p.pk in pks])
    ]
    contratos.editar(elegido.creado_por, elegido, *entran)
    return de_subcontratos.autorizado(elegido, g.residente, g.direccion)


def quitar_del_contrato(g, elegido, *partidas):
    """Un cambio al contrato, autorizado, que quita esas partidas de su alcance."""
    cambio = contratos.proponer_cambio(
        g.residente, elegido, "Se las queda la constructora", contratos.Sale(list(partidas))
    )
    contratos.autorizar_cambio(g.direccion, cambio)


def escrituras(consultas) -> list[tuple[str, int]]:
    """(orden, filas) de cada escritura sobre las actividades programadas entre lo anotado
    (`tests.consultas.anotar_consultas`), en su orden: las consultas cuyo SQL es un INSERT, un
    UPDATE o un DELETE de su tabla, con las filas que contó el cursor."""
    tabla = ActividadProgramada._meta.db_table
    ordenes = (f'INSERT INTO "{tabla}"', f'UPDATE "{tabla}"', f'DELETE FROM "{tabla}"')
    return [(c.sql.split(" ", 1)[0], c.filas) for c in consultas if c.sql.startswith(ordenes)]


def barda_y_losa_programadas():
    """El caso base de #853 antes de la versión, con su programa
    (`avance.tests.utiles.barda_y_losa_en_el_edificio_1`): en «Entrega de Edificio 1» (`g.e1`;
    el otro lote, `g.e2`), programadas para la semana siguiente y sin avance, «Muros» a 50 %,
    «Cimentación» a 25 %, «Barda» a 75 % y «Losa» a 50 % (`g.muros_1`, `g.cimentacion_1`,
    `g.barda` y `g.losa`). Devuelve el `arboleda`;
    `avance.tests.utiles.publicar_la_version_de_barda_y_losa` publica la versión."""
    g = barda_y_losa_en_el_edificio_1()
    for partida, paso in ((g.muros_1, 50), (g.cimentacion_1, 25), (g.barda, 75), (g.losa, 50)):
        programar(g.residente, g.obra, partida, 1, paso)
    return g
