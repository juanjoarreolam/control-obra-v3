"""El mundo de los casos del ticket #215 (spec #210): el almacén «Cumbres», que surte a Cumbres
Etapa 1 y Cumbres Etapa 2, y «Los Fresnos», que surte solo a Los Fresnos.

El cemento (MAT-CEM) va en bulto y la arena (MAT-ARE) en m3. En Cumbres hay 120 bulto de cemento a
$205.00 (los compraron las dos obras) y 16 m3 de arena. Ana solicita ajustes solo en Etapa 1. Raúl
los autoriza en las dos y Rosa, solo en Etapa 2.

`LasTresObras` son las mismas sin material ni gente, para la prueba que pone lo suyo."""

from decimal import Decimal as D

from django.urls import reverse

from almacen import almacenes, conexiones
from almacen.models import Conteo
from almacen.tests.test_libro import _insumo
from almacen.tests.test_salidas import obra_con_almacen
from cuentas.acciones import Accion
from obras.tests.utiles import asignar, con_rol, crear_administrador, crear_usuario
from presupuesto.tests import opus_sintetico
from presupuesto.tests.utiles import archivo_sintetico
from tests.almacen_compartido import comparten


def con_tabique(unidad: str = "pza") -> bytes:
    """El sintético con 2 de tabique por m2 de muro: 80 en Muros de cada edificio."""
    recurso, linea = opus_sintetico.recurso, opus_sintetico.linea
    return archivo_sintetico(
        recursos=[
            *opus_sintetico.recursos(),
            recurso(103, "MAT-TAB", "Tabique rojo", unidad, 1, "0"),
        ],
        componentes=[*opus_sintetico.componentes(), linea(701, 103, "2", "0")],
    )


class Pantallas:
    """Las pantallas del almacén y quién las abre, sin el mundo: para la prueba que arma el suyo."""

    def __init__(self, client, admin):
        self.client, self.admin = client, admin

    def quien(self, nombre: str, g, *permisos, en=()):
        """Alguien con solo esos permisos en la obra de `g` (o en las de `en`)."""
        usuario = crear_usuario(nombre)
        for suya in en or [g]:
            con_rol(self.admin, usuario, suya.obra, *permisos)
        return usuario

    def le_dan(self, usuario, g, *permisos) -> None:
        con_rol(self.admin, usuario, g.obra, *permisos)

    def abre(self, usuario, vista: str, *args, **pedido):
        self.client.force_login(usuario)
        return self.client.get(reverse(f"almacen:{vista}", args=args), pedido)

    def sigue(self, usuario, url: str):
        self.client.force_login(usuario)
        return self.client.get(url)

    def manda(self, usuario, vista: str, *args, por="", **datos):
        """El POST de `vista`; `por`, el resto de la dirección («?obra=5»)."""
        self.client.force_login(usuario)
        return self.client.post(reverse(f"almacen:{vista}", args=args) + por, datos)


class LasTresObras(Pantallas):
    def __init__(self, client, de_etapa_1: bytes | None = None, *, etapa_2_primero=False):
        """`de_etapa_1`: su presupuesto, si no es el sintético. `etapa_2_primero`: de alta antes
        que Etapa 1."""
        super().__init__(client, crear_administrador("ines"))
        if etapa_2_primero:
            self.dos = obra_con_almacen("Cumbres Etapa 2")
        self.uno = obra_con_almacen("Cumbres Etapa 1", de_etapa_1)
        if not etapa_2_primero:
            self.dos = obra_con_almacen("Cumbres Etapa 2")
        self.fresnos = obra_con_almacen("Los Fresnos")
        comparten(self.dos.obra, con=self.uno.obra)
        self.almacen = almacenes.de(self.uno.obra)
        conexiones.renombrar(self.admin, self.almacen, "Cumbres")

    def en_las_tres(self, nombre: str, rol: str):
        usuario = crear_usuario(nombre)
        for g in (self.uno, self.dos, self.fresnos):
            asignar(usuario, rol, g.obra)
        return usuario


class Cumbres(LasTresObras):
    def __init__(self, client, de_etapa_1: bytes | None = None):
        super().__init__(client, de_etapa_1)
        self.uno.entra("MAT-CEM", "100", costo="200")
        self.dos.entra("MAT-CEM", "20", costo="230")
        self.dos.entra("MAT-ARE", "16", costo="310")
        self.ana = self.quien("ana", self.uno, Accion.SOLICITAR_AJUSTES)
        self.raul = self.quien("raul", None, Accion.AUTORIZAR_AJUSTES, en=[self.uno, self.dos])
        self.rosa = self.quien("rosa", self.dos, Accion.AUTORIZAR_AJUSTES)

    def insumo(self, g, clave: str, unidad: str, costo: str, descripcion: str = ""):
        """Uno que el presupuesto sintético no trae, con su costo de Opus en esa obra."""
        insumo = _insumo(g.obra, clave, unidad, descripcion)
        insumo.costo = D(costo)
        insumo.save(update_fields=["costo"])
        return insumo

    # --- Las pantallas ---

    def abre_conteo(self, usuario, g, **datos) -> Conteo | None:
        """El que abre desde la obra de `g`, con todo; None si no se abrió ninguno."""
        antes = set(Conteo.objects.values_list("pk", flat=True))
        self.manda(usuario, "nuevo_conteo", g.obra.pk, **(datos or {"todos": "1"}))
        return Conteo.objects.exclude(pk__in=antes).first()

    def cuenta(self, usuario, conteo, accion="terminar", **contado):
        """Captura {clave: cantidad} (con «_» por «-») y lo envía."""
        renglones = {r.insumo.clave: r for r in conteo.renglones.select_related("insumo")}
        campos = {
            f"c-{renglones[clave.replace('_', '-')].pk}": cantidad
            for clave, cantidad in contado.items()
        }
        respuesta = self.manda(usuario, "conteo", conteo.pk, accion=accion, **campos)
        conteo.refresh_from_db()
        return respuesta

    def solicita(self, usuario, insumo, g, cantidad="2", en_mas="0"):
        """El ajuste suelto, por la pantalla, capturado desde la obra de `g`."""
        return self.manda(
            usuario,
            "solicitar_ajuste",
            insumo.pk,
            por=f"?obra={g.obra.pk}",
            en_mas=en_mas,
            cantidad=cantidad,
            unidad="",
            motivo="merma",
        )

    def contado_por_ana(self) -> Conteo:
        """El conteo que Ana abre desde Etapa 1, cuenta (118 bulto y 16 m3) y envía."""
        conteo = self.abre_conteo(self.ana, self.uno)
        self.cuenta(self.ana, conteo, MAT_CEM="118", MAT_ARE="16")
        return conteo
