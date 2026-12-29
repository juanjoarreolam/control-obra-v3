"""«Cumbres», el almacén que surte a varias etapas, para probarlo por el camino de siempre: el
material llega con su pedido, las compras previas se capturan en compras y el inventario inicial se
abre, se cuenta, se envía y se autoriza.

Cada etapa es la obra sintética: el cemento (MAT-CEM) va en bulto a $200.00 de Opus y la arena
(MAT-ARE) en m3 a $300.00. Todas en curso y sin movimientos."""

import datetime
from dataclasses import dataclass
from decimal import Decimal as D

from almacen import almacenes, conteos, libro, traspasos, unidades
from almacen.models import Conteo, EstadoDeConteo, ParteDeAjuste
from almacen.tests.inventario_inicial import direccion_de
from compras import cotizaciones, empresas, pedidos, previas, proveedores
from compras.cotizaciones import Precio
from compras.models import Empresa, Pedido
from compras.tests.utiles import Arboleda, arboleda, recibido_entero, requisitar
from obras.tests.utiles import asignar, crear_administrador, crear_usuario
from presupuesto.models import Insumo

CEMENTO, ARENA = "MAT-CEM", "MAT-ARE"
UNIDADES = {CEMENTO: "bulto", ARENA: "m3"}
EN_AGOSTO = datetime.date(2026, 8, 14)
FOTO = b"\xff\xd8\xff remision 216"


@dataclass
class Etapa(Arboleda):
    """Una obra en curso, con su almacenista."""

    almacenista: object = None

    def compro(self, cantidad, precio, clave=CEMENTO, **campos):
        """Una compra previa de agosto, capturada en compras."""
        datos = {"clave": clave, "cantidad": cantidad, "unidad": UNIDADES[clave], "precio": precio}
        return previas.guardar(self.compras, self.obra, {**datos, "fecha": EN_AGOSTO, **campos})

    def pide(self, precios: dict[str, str], *renglones: tuple) -> Pedido:
        """Requisita cada (partida, clave, cantidad) de `renglones` y se los pide a Cemex, que los
        cotiza a `precios` ({clave: precio sin IVA})."""
        robledo = Empresa.objects.filter(clave="CA").first() or empresas.dar_de_alta(
            self.compras, "Constructora Robledo", clave="CA", rfc="CAA010101AB1"
        )
        cemex = proveedores.obtener_o_dar_de_alta(self.compras, "Cemex")
        requisitar(self, *renglones)
        cotizados = [Precio(self.insumo(clave), D(precio)) for clave, precio in precios.items()]
        cotizaciones.capturar(self.compras, self.obra, cemex, cotizados)
        return pedidos.crear(
            self.compras, self.obra, cemex, robledo, pedidos.propuesta(self.obra, cemex)
        )

    def le_llega(self, pedido: Pedido, *, bucket, directo=False):
        """El pedido completo, al almacén o, si es `directo`, al frente; la recepción."""
        al_frente = pedido.renglones.all() if directo else ()
        return recibido_entero(self.almacenista, pedido, bucket, FOTO, directo_al_frente=al_frente)

    def recibe(self, cantidad: str, precio: str, clave=ARENA, *, bucket, directo=False):
        """Pide `cantidad` a `precio` sin IVA para Muros y llega completa; la recepción."""
        pedido = self.pide({clave: precio}, (self.muros(1), clave, cantidad))
        return self.le_llega(pedido, bucket=bucket, directo=directo)

    def tiene(self, clave: str, unidad: str, costo: str) -> Insumo:
        """Un insumo más del catálogo de la obra, con su costo de Opus."""
        return Insumo.objects.create(
            obra=self.obra,
            clave=clave,
            descripcion=f"Insumo {clave}",
            unidad=unidad,
            tipo=1,
            naturaleza="Material",
            costo=D(costo),
        )

    @property
    def consumo_previo(self) -> D:
        """Lo que la obra consumió antes de la app: sus compras previas sin lo que seguía en el
        almacén y su parte del faltante del inventario inicial."""
        de_las_previas = previas.importes(self.obra, datetime.date(2027, 12, 31))
        return (
            de_las_previas.sin_partida
            + de_las_previas.con_partida
            + libro.consumo(self.obra).get((None, None), D(0))
        )


def etapa(nombre: str, **opciones_de_publicar) -> Etapa:
    sufijo = f"-{nombre.lower().replace(' ', '-')}"
    g = arboleda(obra=nombre, sufijo=sufijo, **opciones_de_publicar)
    almacenista = crear_usuario(f"almacenista{sufijo}")
    asignar(almacenista, "almacenista", g.obra)
    return Etapa(g.obra, g.presupuesto, g.residente, g.compras, g.direccion, almacenista)


def conectar(una: Etapa, *otras: Etapa, nombre: str = "Cumbres") -> None:
    """El almacén de `una`, que se llama `nombre`, surte también a `otras`."""
    admin = crear_administrador(f"admin-de-{otras[0].obra.pk}")
    almacen = almacenes.de(una.obra)
    if almacen.nombre != nombre:
        almacenes.renombrar(admin, almacen, nombre)
    for otra in otras:
        assert almacenes.conectar(admin, otra.obra, almacen)


def cumbres(etapas: int = 2, nombre: str = "Cumbres") -> list[Etapa]:
    """Las `etapas` del almacén «Cumbres» (o como se llame), ya conectadas."""
    todas = [etapa(f"{nombre} Etapa {n}") for n in range(1, etapas + 1)]
    conectar(*todas, nombre=nombre)
    return todas


def enviar(una: Etapa, contado: dict[str, str]) -> Conteo:
    """Abre el inventario inicial desde `una`, cuenta `contado` ({clave: cantidad en la de Opus}) y
    lo envía."""
    conteo = conteos.crear_inventario_inicial(una.almacenista, una.obra)
    return contar_y_enviar(una, conteo, contado)


def contar_y_enviar(una: Etapa, conteo: Conteo, contado: dict[str, str]) -> Conteo:
    """Cuenta `contado` y, lo que no diga, como está registrado."""
    for clave, cantidad in contado.items():
        renglon = conteos.agregar(una.almacenista, conteo, una.insumo(clave))
        conteos.contar(una.almacenista, renglon, D(cantidad))
    for renglon in conteo.renglones.filter(contado=None):
        conteos.contar(una.almacenista, renglon, libro.existencia(renglon.insumo))
    return conteos.terminar(una.almacenista, conteo)


def hacer(una: Etapa, contado: dict[str, str]) -> Conteo:
    """`enviar`, y lo autoriza Dirección si tuvo diferencias."""
    conteo = enviar(una, contado)
    if conteo.estado == EstadoDeConteo.POR_AUTORIZAR:
        conteos.autorizar(direccion_de(una.obra), conteo)
    return conteo


def partes(conteo: Conteo, clave: str = CEMENTO) -> dict[str, D]:
    """{nombre de la obra: cantidad} de las partes del ajuste de esa clave."""
    suyas = ParteDeAjuste.objects.filter(ajuste__conteo=conteo, ajuste__insumo__clave=clave)
    return {parte.obra.nombre: parte.cantidad for parte in suyas}


def movido(conteo: Conteo, clave: str = CEMENTO):
    """El movimiento del ajuste de esa clave."""
    (movimiento,) = libro.del_origen(conteo.ajustes.get(insumo__clave=clave))
    return movimiento


def llega_por_traspaso(a: Etapa, clave: str, unidad: str, cantidad: str, costo: str) -> None:
    """`cantidad` a `costo` que manda otra obra, con su propio almacén."""
    torre = etapa("Torre Norte")
    insumo = torre.tiene(clave, unidad, costo)
    libro.registrar_entrada(
        insumo,
        unidades.Cantidad(D(cantidad)),
        costo_unitario=D(costo),
        origen=torre.obra,
        quien=torre.almacenista,
    )
    traspaso = traspasos.enviar(
        torre.almacenista, torre.obra, a.obra, [traspasos.PorEnviar(insumo, D(cantidad))]
    )
    (renglon,) = traspaso.renglones.all()
    traspasos.recibir(a.almacenista, traspaso, {renglon: D(cantidad)})
