"""Un almacén que surte a varias obras, con compras de por medio (spec #210): «Cumbres», que surte
a Cumbres Etapa 1 y Cumbres Etapa 2. Vive en la raíz de las pruebas porque lo usan las de varias
apps (compras, reportes), y ninguna importa los ayudantes de pruebas de otra. Las de `almacen`, que
no conoce las compras, tienen el suyo en `almacen/tests/cumbres.py`.

    CumbresConCompras(conectadas=True)       # las dos etapas, sin movimientos
        .otra(nombre, conectada=)            # una obra más, en Cumbres o en su propio almacén
        .recibe / .devuelve / .trae          # movimientos directo en el libro y por traspaso
        .compro / .pide                      # una compra previa; un pedido emitido
        .cuenta / .inventario                # el inventario inicial, enviado o ya autorizado
    CumbresEnPantalla(archivos_en_memoria)   # con Los Fresnos y Carla, de compras en las tres:
        .recibe_el_pedido / .lee             # recibir y Existencias, por sus pantallas

Cada obra trae el presupuesto sintético con lotes (`compras.tests.utiles.arboleda`), con su
residente, compras y dirección. El cemento (MAT-CEM) va en bulto y la arena (MAT-ARE) en m3."""

import datetime
import re
from decimal import Decimal as D
from functools import cached_property

from django.test import Client
from django.urls import reverse

import archivos
from almacen import almacenes, conexiones, conteos, libro, traspasos
from almacen.models import Conteo, EstadoDeConteo
from almacen.tests.inventario_inicial import direccion_de
from almacen.unidades import Cantidad
from compras import cotizaciones, pedidos, previas, proveedores, recepciones, requisiciones
from compras.cotizaciones import Precio
from compras.models import EstadoDePedido
from compras.tests.utiles import arboleda, campos_por_insumo, constructora_robledo
from obras.tests.utiles import asignar, crear_administrador, crear_usuario
from presupuesto.models import Insumo
from tests.almacen_compartido import comparten
from tests.elementos import elementos, texto
from tests.envio import envio_al_abrir

ETAPA_1, ETAPA_2 = "Cumbres Etapa 1", "Cumbres Etapa 2"
EN_AGOSTO = datetime.date(2026, 8, 14)  # antes de la fecha de corte
UNIDADES = {"MAT-CEM": "bulto", "MAT-ARE": "m3"}
FOTO = b"\xff\xd8\xff remision 4471"


class CumbresConCompras:
    """`uno` y `dos` son las etapas. Inés es administradora y Tomás, almacenista de las dos."""

    def __init__(self, *, conectadas: bool = True):
        self.uno = arboleda(obra=ETAPA_1, sufijo="-1")
        self.dos = arboleda(obra=ETAPA_2, sufijo="-2")
        self.ines, self.tomas = crear_administrador("ines"), crear_usuario("tomas")
        for g in (self.uno, self.dos):
            self.entran_a(g)
        if conectadas:
            comparten(self.dos.obra, con=self.uno.obra)
        conexiones.renombrar(self.ines, almacenes.de(self.uno.obra), "Cumbres")

    def entran_a(self, g) -> None:
        """Quienes trabajan en todas las obras, a la de `g`."""
        asignar(self.tomas, "almacenista", g.obra)

    def otra(self, nombre: str, *, conectada: bool):
        g = arboleda(obra=nombre, sufijo=f"-{nombre.split()[-1].lower()}")
        self.entran_a(g)
        if conectada:
            comparten(g.obra, con=self.uno.obra)
        return g

    def conecta_etapa_2(self):
        return conexiones.conectar(self.ines, self.dos.obra, almacenes.de(self.uno.obra))

    # --- El material ---

    def recibe(self, g, clave: str, cantidad, costo="300") -> None:
        libro.registrar_entrada(
            g.insumo(clave),
            Cantidad(D(cantidad)),
            costo_unitario=D(costo),
            origen=g.obra,
            quien=self.tomas,
        )

    def devuelve(self, g, clave: str, cantidad) -> None:
        """Al proveedor: sale sin partida."""
        libro.registrar_salida(
            g.insumo(clave), Cantidad(D(cantidad)), origen=g.obra, quien=self.tomas
        )

    def trae(self, de, clave: str, cantidad) -> None:
        """Un traspaso del almacén de la obra `de` a Cumbres, recibido completo."""
        traspaso = traspasos.enviar(
            self.tomas,
            de.obra,
            self.dos.obra,
            [traspasos.PorEnviar(de.insumo(clave), D(cantidad))],
        )
        traspasos.recibir(self.tomas, traspaso, {r: D(cantidad) for r in traspaso.renglones.all()})

    # --- Las compras ---

    def compro(
        self, g, clave: str, cantidad, precio, partida=None, fecha: datetime.date = EN_AGOSTO
    ) -> None:
        """Una compra previa: antes de la app."""
        datos = {
            "clave": clave,
            "cantidad": D(cantidad),
            "unidad": UNIDADES[clave],
            "precio": D(precio),
            "fecha": fecha,
        }
        if partida is not None:
            datos["partida"] = partida
        previas.guardar(g.compras, g.obra, datos)

    @cached_property
    def robledo(self):
        return constructora_robledo()

    def pide(self, g, bultos: str, precio: str, partida=None):
        """El pedido emitido de `bultos` de cemento a `precio`, sin recibir, requisitado para
        `partida` (sin ella, Muros del Edificio 1)."""
        cemento = g.insumo("MAT-CEM")
        cemex = proveedores.obtener_o_dar_de_alta(g.compras, "Cemex")
        requisicion = requisiciones.crear(g.residente, g.obra)
        requisiciones.agregar(
            requisicion, [partida or g.muros(1)], cemento, D(bultos), motivo="Prueba"
        )
        requisiciones.enviar(g.residente, requisicion)
        cotizaciones.capturar(g.compras, g.obra, cemex, [Precio(cemento, D(precio))])
        pedido = pedidos.crear(
            g.compras, g.obra, cemex, self.robledo, pedidos.propuesta(g.obra, cemex)
        )
        assert pedido.estado == EstadoDePedido.EMITIDO
        return pedido

    # --- El inventario inicial ---

    def cuenta(self, contado: dict[str, str], g=None) -> Conteo:
        """El inventario inicial abierto desde la obra de `g` (la de Etapa 1), contado y enviado."""
        g = g or self.uno
        conteo = conteos.crear_inventario_inicial(self.tomas, g.obra)
        for clave, cantidad in contado.items():
            ficha = Insumo.objects.filter(
                clave=clave, obra__in=almacenes.obras(conteo.almacen)
            ).first()
            conteos.contar(self.tomas, conteos.agregar(self.tomas, conteo, ficha), D(cantidad))
        conteos.terminar(self.tomas, conteo)
        return conteo

    def inventario(self, contado: dict[str, str], g=None) -> Conteo:
        """El mismo, ya autorizado."""
        conteo = self.cuenta(contado, g)
        if conteo.estado == EstadoDeConteo.POR_AUTORIZAR:
            conteos.autorizar(direccion_de(conteo.obra), conteo)
        return conteo


class CumbresEnPantalla(CumbresConCompras):
    """Con Los Fresnos (`fresnos`), en su propio almacén. Carla es compras de las tres obras."""

    def __init__(self, bucket):
        self.bucket, self.carla = bucket, crear_usuario("carla")
        super().__init__()
        self.fresnos = self.otra("Los Fresnos", conectada=False)

    def entran_a(self, g) -> None:
        super().entran_a(g)
        asignar(self.carla, "compras", g.obra)

    def envio(self, cliente: Client, pedido, bultos: str) -> dict:
        """Recibir de `pedido` recién abierto, con `bultos` y la foto ya subida."""
        url = reverse("compras:recibir", args=[pedido.pk])
        campo = campos_por_insumo(cliente.get(url).text)["Cemento gris"]
        subida = archivos.subida(recepciones.prefijo_de_fotos(pedido), "image/jpeg", len(FOTO))
        self.bucket.subir(subida.url, FOTO, subida.cabeceras)
        return envio_al_abrir(cliente, url) | {campo: bultos, "foto": subida.ficha}

    def recibe_el_pedido(self, g, bultos: str, precio: str, partida=None):
        """Tomás recibe en la pantalla el pedido entero de la obra de `g` (`pide`). La recepción."""
        cliente, pedido = con_sesion(self.tomas), self.pide(g, bultos, precio, partida)
        envio = self.envio(cliente, pedido, bultos)
        respuesta = cliente.post(reverse("compras:recibir", args=[pedido.pk]), envio)
        assert respuesta.status_code == 302
        return pedido.recepciones.get()

    def lee(self, g) -> list[str]:
        """El renglón del cemento en Existencias de la obra de `g`, como lo ve Carla: existencia,
        costo promedio e importe."""
        existencias = reverse("almacen:existencias", args=[g.obra.pk])
        (fila,) = elementos(con_sesion(self.carla).get(existencias).text, "[data-existencia]")
        celdas = re.findall(r"<td\b.*?</td>", fila, re.S)
        return [texto(celda) for celda in celdas[2:5]]


def con_sesion(quien) -> Client:
    cliente = Client()
    cliente.force_login(quien)
    return cliente
