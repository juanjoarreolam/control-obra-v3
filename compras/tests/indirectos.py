"""Los artículos de indirectos (spec #36, ticket #52) con los datos de los casos del ticket.

Todo es de Arboleda (`utiles.arboleda`): el sintético, con la bolsa de la obra en $374.40288 (la
pantalla dice $374.40) y el umbral de autorización en $50,000.00. El residente R pide:

    B-1 Guantes de carnaza     bolsa de la obra      12 par   Cemex a $10.00, sin IVA     $120.00
    B-2 Garrafones de agua     bolsa de indirectos   20 pza   Cemex a $35.00              $700.00
    B-3 Tóner para impresora   bolsa de indirectos    2 pza   Cemex a $1,250.00         $2,500.00
    B-4 Botas de hule          bolsa de la obra       1 par   Cemex a $300.00             $300.00

y S, con solo el permiso de crear requisiciones, B-5 Escobas, 3 pza, a la bolsa de indirectos.

Los pedidos a Cemex, de Constructora Robledo (folios CA-n):

    CA-1  10 bultos de cemento de una requisición de Muros del Edificio 1, a $190.00
          ($1,900.00; Opus lo trae a $200.00), B-1 y B-2                       subtotal $2,720.00
    CA-2  B-3                                                                  subtotal $2,500.00
    CA-3  B-4                                                                  subtotal $300.00
"""

from dataclasses import dataclass
from decimal import Decimal as D

import pytest

import archivos
from compras import bolsa, cotizaciones, empresas, pedidos, proveedores, recepciones
from compras.cotizaciones import Precio
from compras.models import ArticuloDeLaBolsa, BolsaDelArticulo, Pedido
from compras.tests.utiles import Arboleda, arboleda, requisitar
from cuentas.acciones import Accion
from obras.tests.utiles import asignar, con_rol, crear_administrador, crear_usuario

OBRA, INDIRECTOS = BolsaDelArticulo.OBRA, BolsaDelArticulo.INDIRECTOS
FOTO = b"\xff\xd8\xff remision de cemex"


@pytest.fixture
def g() -> Arboleda:
    return arboleda()


@pytest.fixture
def s(g):
    """S, con solo el permiso de crear requisiciones (y pedir artículos de las dos bolsas)."""
    return con_rol(
        crear_administrador("admin-de-s"), crear_usuario("s"), g.obra, Accion.EDITAR_REQUISICIONES
    )


@pytest.fixture
def cemex(g):
    return proveedores.obtener_o_dar_de_alta(g.compras, "Cemex")


@pytest.fixture
def robledo():
    return empresas.dar_de_alta(
        crear_administrador(), "Constructora Robledo SA", clave="CA", rfc="CAA010101AB1"
    )


@pytest.fixture
def almacenista(g):
    usuario = crear_usuario("almacenista")
    asignar(usuario, "almacenista", g.obra)
    return usuario


@pytest.fixture
def foto(archivos_en_memoria):
    """Sube una foto de la remisión del pedido y devuelve su ficha."""

    def subir(pedido):
        subida = archivos.subida(recepciones.prefijo_de_fotos(pedido), "image/jpeg", len(FOTO))
        archivos_en_memoria.subir(subida.url, FOTO, subida.cabeceras)
        return subida.ficha

    return subir


def guantes(g) -> ArticuloDeLaBolsa:
    return bolsa.pedir(g.residente, g.obra, "Guantes de carnaza", "par", D("12"), bolsa=OBRA)


def garrafones(g) -> ArticuloDeLaBolsa:
    return bolsa.pedir(g.residente, g.obra, "Garrafones de agua", "pza", D("20"), bolsa=INDIRECTOS)


def toner(g) -> ArticuloDeLaBolsa:
    return bolsa.pedir(g.residente, g.obra, "Tóner para impresora", "pza", D("2"), bolsa=INDIRECTOS)


def botas(g) -> ArticuloDeLaBolsa:
    return bolsa.pedir(g.residente, g.obra, "Botas de hule", "par", D("1"), bolsa=OBRA)


def escobas(g, s) -> ArticuloDeLaBolsa:
    return bolsa.pedir(s, g.obra, "Escobas", "pza", D("3"), bolsa=INDIRECTOS)


@dataclass
class Caso:
    """R ya pidió B-1, B-2 y B-3; el cemento se requisita y todo se cotiza a Cemex al cotizar."""

    g: Arboleda
    cemex: object
    robledo: object
    b1: ArticuloDeLaBolsa
    b2: ArticuloDeLaBolsa
    b3: ArticuloDeLaBolsa

    def cotizar(self) -> None:
        """La requisición de 10 bultos de cemento para Muros del Edificio 1, y Cemex cotiza el
        cemento a $190.00 y B-1, B-2 y B-3 en su unidad, sin factor."""
        requisitar(self.g, (self.g.muros(1), "MAT-CEM", "10"))
        cotizaciones.capturar(
            self.g.compras,
            self.g.obra,
            self.cemex,
            [
                Precio(self.g.insumo("MAT-CEM"), D("190")),
                Precio(self.b1, D("10")),
                Precio(self.b2, D("35")),
                Precio(self.b3, D("1250")),
            ],
        )

    def ca_1(self) -> Pedido:
        """El cemento, B-1 y B-2: lo cotizado a Cemex sin B-3."""
        propuesta = pedidos.propuesta(self.g.obra, self.cemex)
        return self._pedir([r for r in propuesta if r.fila != self.b3])

    def ca_2(self) -> Pedido:
        """B-3, lo que queda cotizado a Cemex."""
        return self._pedir(pedidos.propuesta(self.g.obra, self.cemex))

    def pedido_de_b4(self, b4: ArticuloDeLaBolsa) -> Pedido:
        """B-4, cotizado a Cemex a $300.00, solo: CA-3 si va después de CA-1 y CA-2."""
        cotizaciones.capturar(self.g.compras, self.g.obra, self.cemex, [Precio(b4, D("300"))])
        propuesta = pedidos.propuesta(self.g.obra, self.cemex)
        return self._pedir([r for r in propuesta if r.fila == b4])

    def _pedir(self, renglones) -> Pedido:
        return pedidos.crear(self.g.compras, self.g.obra, self.cemex, self.robledo, renglones)


@pytest.fixture
def caso(g, cemex, robledo) -> Caso:
    return Caso(g, cemex, robledo, guantes(g), garrafones(g), toner(g))


def recibir_completo(almacenista, pedido, foto, *, directo_al_frente=()):
    """El almacenista recibe todo el pedido."""
    return recepciones.recibir(
        almacenista,
        pedido,
        {r: r.cantidad for r in pedido.renglones.all()},
        ficha_de_la_foto=foto(pedido),
        directo_al_frente=directo_al_frente,
    )
