"""Siembra una base local con muchas facturas, para medir las listas de General › Facturas con
`scripts/medir_pantallas.py` (spec v3#187, tickets v3#198 y v3#199). Lo corre una persona, en una
base vacía y migrada cuyo nombre empieza con «medir_»:

    POSTGRES_DB=medir_187_1000 uv run python manage.py migrate
    POSTGRES_DB=medir_187_1000 uv run python scripts/sembrar_facturas_para_medir.py --facturas 1000
    POSTGRES_DB=medir_187_1000 uv run python scripts/medir_pantallas.py --usuario control \\
        --ruta "/compras/facturas/?pestana=ligadas" \\
        --ruta "/compras/facturas/?pestana=no_son_de_pedido" \\
        --ruta "/compras/facturas/?pestana=egresos_y_pagos"

La última ruta mide el número de «Pedidos por facturar», que sale en las cinco pestañas: sin
egresos ni complementos de pago en la siembra, esa pestaña no trae nada más que pese.

    --facturas N  cuántas, en múltiplos de 10

Se siembra por bloques de 10 facturas y 5 pedidos de un mismo proveedor (hay 20, que se turnan):
7 ligadas, 1 que no es de pedido y 2 por ligar; de los pedidos, 4 facturados completos (dos con dos
facturas y dos con una) y 1 por facturar, con la mitad facturada. Cada pedido lleva 5 renglones y
cada factura 5 conceptos con su IVA de 16 %. Todo es inventado, y dos siembras del mismo tamaño
dejan los mismos datos. El administrador «control» no lleva contraseña: con él solo entra el
script que mide.

Se niega a correr si la base no es local, si su nombre no empieza con «medir_» o si ya tiene obras.
"""

import argparse
import datetime
import sys
from dataclasses import dataclass, field
from decimal import Decimal as D
from pathlib import Path
from zoneinfo import ZoneInfo

RAIZ = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(RAIZ))

from scripts.medir_pantallas import arrancar, no_es_local  # noqa: E402

PREFIJO = "medir_"
USUARIO = "control"
POR_BLOQUE = 10  # facturas; los pedidos, la mitad
PROVEEDORES = 20
OBRAS = 4
RENGLONES = 5
EMPIEZA = datetime.datetime(2025, 1, 6, 9, tzinfo=ZoneInfo("America/Mexico_City"))
# Importes sin IVA en múltiplos de 25: el 16 % da centavos exactos, y las facturas de un pedido
# suman lo mismo que él.
MATERIALES = (
    ("Cemento gris 50 kg", "bulto", "H87"),
    ("Varilla corrugada 3/8 pulg", "pza", "H87"),
    ("Tubo PVC sanitario 4 pulg", "tramo", "H87"),
    ("Arena de río", "m3", "MTQ"),
    ("Malla electrosoldada 6x6-10/10", "rollo", "H87"),
    ("Block hueco 15x20x40", "pza", "H87"),
    ("Impermeabilizante 19 L", "cubeta", "H87"),
)


def main(argv=None) -> int:
    lector = argparse.ArgumentParser(description=__doc__.split("\n\n")[0])
    lector.add_argument("--facturas", type=int, required=True)
    argumentos, base = arrancar(lector, argv)
    cuantas = argumentos.facturas
    if motivo := por_que_no(base, cuantas):
        print(motivo, file=sys.stderr)
        return 1
    from django.db import connection, transaction

    with transaction.atomic():
        sembrar(cuantas)
    # Con las estadísticas al día, dos medidas de la misma base usan el mismo plan.
    with connection.cursor() as cursor:
        cursor.execute("ANALYZE")
    print(f"{cuantas} facturas y {cuantas // 2} pedidos en {base['NAME']}")
    return 0


def por_que_no(base: dict, cuantas: int) -> str:
    """Por qué no se siembran `cuantas` facturas en esa base (la de `settings.DATABASES`); vacío
    si se puede. Solo lee la base si es local y de medir."""
    if motivo := no_es_local(base, "no siembro nada"):
        return motivo
    if not base["NAME"].startswith(PREFIJO):
        return f"La base «{base['NAME']}» no empieza con «{PREFIJO}»: no siembro nada."
    if cuantas <= 0 or cuantas % POR_BLOQUE:
        return f"--facturas va en múltiplos de {POR_BLOQUE}."
    from obras.models import Obra

    if Obra.objects.exists():
        return f"La base «{base['NAME']}» ya tiene obras: no siembro nada."
    return ""


@dataclass(frozen=True)
class _LineaDelPedido:
    """`cantidad` de un material a `precio` sin IVA: lo que se pide, o la parte de ello que cobra
    una factura."""

    material: tuple[str, str, str]
    cantidad: int
    precio: int

    @property
    def importe(self) -> D:
        return D(self.cantidad * self.precio)

    @property
    def iva(self) -> D:
        return self.importe * 16 / 100

    @property
    def mitad(self) -> "_LineaDelPedido":
        return _LineaDelPedido(self.material, self.cantidad // 2, self.precio)


def sembrar(facturas: int) -> None:
    """`facturas` facturas (un múltiplo de 10) y la mitad de pedidos, en la base de la conexión."""
    from django.contrib.auth import get_user_model

    from almacen import almacenes
    from compras.models import Empresa, Proveedor
    from obras.models import Obra

    control = get_user_model().objects.create_user(USUARIO, es_administrador=True)
    empresa = Empresa.objects.create(
        nombre="Constructora de Medir", clave="MED", rfc="CME250101AB1"
    )
    obras = Obra.objects.bulk_create(
        Obra(
            nombre=f"Obra de medir {n + 1}",
            fecha_de_corte=EMPIEZA.date(),
            umbral_de_autorizacion=D(50_000),
        )
        for n in range(OBRAS)
    )
    for obra in obras:  # `bulk_create` no manda la señal con que cada obra nace con su almacén
        almacenes.nace_con(obra)
    proveedores = Proveedor.objects.bulk_create(
        Proveedor(
            nombre=f"Proveedor de medir {n + 1:02d}",
            rfc=f"PME2501{n + 1:02d}XX{n % 10}",
            dado_de_alta_por=control,
            validado_en=EMPIEZA,
            validado_por=control,
        )
        for n in range(PROVEEDORES)
    )
    siembra = _Siembra(control, empresa, obras)
    for bloque in range(facturas // POR_BLOQUE):
        siembra.bloque(bloque, proveedores[bloque % PROVEEDORES])
    siembra.guardar()


def _lineas(numero: int) -> list[_LineaDelPedido]:
    """Las del pedido `numero`: materiales, cantidades pares y precios que cambian de uno a otro."""
    return [
        _LineaDelPedido(
            MATERIALES[(numero + n) % len(MATERIALES)],
            cantidad=2 * (1 + (numero + 3 * n) % 15),
            precio=25 * (1 + (7 * numero + 5 * n) % 23),
        )
        for n in range(RENGLONES)
    ]


@dataclass(frozen=True)
class _Siembra:
    """Lo que comparten todos los pedidos y las facturas (quién los captura, la empresa y las obras,
    ya en la base) y las filas que se van juntando, para guardarlas juntas."""

    control: object
    empresa: object
    obras: list
    pedidos: list = field(default_factory=list)
    articulos: list = field(default_factory=list)
    renglones: list = field(default_factory=list)
    facturas: list = field(default_factory=list)
    conceptos: list = field(default_factory=list)
    impuestos: list = field(default_factory=list)

    def bloque(self, bloque: int, proveedor) -> None:
        """Junta las 10 facturas y los 5 pedidos del bloque número `bloque`, de `proveedor`."""
        from compras.models import SituacionDeLaFactura

        # Cada pedido con las partes de él que se facturan, y al final las que no llevan pedido.
        lineas = [_lineas(bloque * POR_BLOQUE // 2 + n) for n in range(POR_BLOQUE // 2)]
        mitades = [[linea.mitad for linea in suyas] for suyas in lineas]
        con_pedido = [
            (0, [mitades[0], mitades[0]]),
            (1, [mitades[1], mitades[1]]),
            (2, [lineas[2]]),
            (3, [lineas[3]]),
            (4, [mitades[4]]),
        ]
        dia = EMPIEZA + datetime.timedelta(hours=bloque)
        for n, partes in con_pedido:
            pedido = self._pedido(proveedor, self.obras[n % OBRAS], lineas[n], dia)
            for parte in partes:
                self._factura(proveedor, parte, SituacionDeLaFactura.LIGADA, pedido)
        self._factura(proveedor, mitades[3], SituacionDeLaFactura.NO_ES_DE_PEDIDO)
        for _ in range(2):
            self._factura(proveedor, mitades[4], SituacionDeLaFactura.POR_LIGAR)

    def _pedido(self, proveedor, obra, lineas: list[_LineaDelPedido], dia: datetime.datetime):
        from compras.models import ArticuloDeLaBolsa, EstadoDePedido, Pedido, RenglonDePedido

        pedido = Pedido(
            obra=obra,
            proveedor=proveedor,
            empresa=self.empresa,
            numero=len(self.pedidos) + 1,
            estado=EstadoDePedido.EMITIDO,
            emitido_en=dia,
            creado_por=self.control,
        )
        self.pedidos.append(pedido)
        for linea in lineas:
            descripcion, unidad, _ = linea.material
            articulo = ArticuloDeLaBolsa(
                obra=obra,
                numero=len(self.articulos) + 1,
                pedido_por=self.control,
                descripcion=descripcion,
                unidad=unidad,
                cantidad=linea.cantidad,
                cantidad_pedida=linea.cantidad,
            )
            self.articulos.append(articulo)
            self.renglones.append(
                RenglonDePedido(
                    pedido=pedido,
                    articulo=articulo,
                    descripcion=descripcion,
                    unidad=unidad,
                    cantidad=linea.cantidad,
                    precio=linea.precio,
                )
            )
        return pedido

    def _factura(self, proveedor, lineas: list[_LineaDelPedido], situacion, pedido=None) -> None:
        from cfdi import estatus
        from compras.models import (
            Comprobante,
            ConceptoDelComprobante,
            ImpuestoDelConcepto,
            SituacionDeLaFactura,
            TipoDeComprobante,
        )

        numero = len(self.facturas) + 1
        emitida = EMPIEZA + datetime.timedelta(days=1, minutes=30 * numero)
        decidida = situacion != SituacionDeLaFactura.POR_LIGAR
        subtotal = sum((linea.importe for linea in lineas), D(0))
        iva = sum((linea.iva for linea in lineas), D(0))
        factura = Comprobante(
            uuid=f"00000000-0000-4000-8000-{numero:012d}",
            tipo=TipoDeComprobante.FACTURA,
            empresa=self.empresa,
            rfc_emisor=proveedor.rfc,
            nombre_emisor=proveedor.nombre.upper(),
            serie="A",
            folio=str(numero),
            fecha_emision=emitida,
            fecha_timbrado=emitida,
            metodo_pago="PPD",
            forma_pago="99",
            moneda="MXN",
            subtotal=subtotal,
            descuento=D(0),
            trasladados=iva,
            retenidos=D(0),
            total=subtotal + iva,
            sello="ABCD1234",
            estado=estatus.VIGENTE,
            codigo_estatus="S - Comprobante obtenido",
            validacion_efos="200",
            consultado_en=emitida,
            xml=f"facturas/medir-{numero}.xml",
            subido_por=self.control,
            situacion=situacion,
            pedido=pedido,
            decidida_por=self.control if decidida else None,
            decidida_en=emitida if decidida else None,
        )
        self.facturas.append(factura)
        for linea in lineas:
            descripcion, unidad, clave_unidad = linea.material
            concepto = ConceptoDelComprobante(
                comprobante=factura,
                clave_prod_serv="30111601",
                cantidad=linea.cantidad,
                clave_unidad=clave_unidad,
                unidad=unidad,
                descripcion=descripcion.upper(),
                valor_unitario=linea.precio,
                importe=linea.importe,
                descuento=D(0),
                objeto_imp="02",
            )
            self.conceptos.append(concepto)
            self.impuestos.append(
                ImpuestoDelConcepto(
                    concepto=concepto,
                    es_retencion=False,
                    base=linea.importe,
                    impuesto="002",
                    tipo_factor="Tasa",
                    tasa_o_cuota=D("0.16"),
                    importe=linea.iva,
                )
            )

    def guardar(self) -> None:
        from compras.models import (
            ArticuloDeLaBolsa,
            Comprobante,
            ConceptoDelComprobante,
            ImpuestoDelConcepto,
            Pedido,
            RenglonDePedido,
        )

        for modelo, filas in (
            (Pedido, self.pedidos),
            (ArticuloDeLaBolsa, self.articulos),
            (RenglonDePedido, self.renglones),
            (Comprobante, self.facturas),
            (ConceptoDelComprobante, self.conceptos),
            (ImpuestoDelConcepto, self.impuestos),
        ):
            modelo.objects.bulk_create(filas, batch_size=2000)


if __name__ == "__main__":
    sys.exit(main())
