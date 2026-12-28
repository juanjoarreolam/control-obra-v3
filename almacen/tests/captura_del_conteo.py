"""Ayudante de las pruebas que abren la captura del conteo, la dejan abierta mientras otra persona
guarda y la envían tal como se pintó, con lo que se escribió encima (spec #186)."""

import re
from dataclasses import dataclass
from decimal import Decimal as D

from django.contrib.auth.base_user import AbstractBaseUser
from django.test import Client
from django.urls import reverse

from almacen import conteos, unidades
from almacen.cifras import exacta
from almacen.models import Conteo, RenglonDeConteo, UnidadDeCompra
from obras.models import Obra
from presupuesto.models import Insumo
from tests.elementos import elegida, elemento, mensajes, texto
from tests.envio import como_datos, lo_que_manda

CAPTURA = "[data-captura-del-conteo]"
GUARDADO = "Se guardó lo contado."
UNO_CAMBIO = "1 renglón cambió mientras capturabas: no se guardó. Vuelve a revisarlo."


def cambio(ahora: str) -> str:
    return f"Cambió mientras capturabas: {ahora}. Vuelve a revisarlo."


@dataclass
class Escenario:
    """Un conteo abierto, con sus insumos y quienes lo capturan, por nombre."""

    obra: Obra
    conteo: Conteo
    insumos: dict[str, Insumo]
    gente: dict[str, AbstractBaseUser]
    bulto: UnidadDeCompra  # la del cemento

    def renglon(self, nombre: str) -> RenglonDeConteo:
        return self.conteo.renglones.get(insumo=self.insumos[nombre])

    def cuenta(self, quien: str, nombre: str, cantidad: str | None, unidad=None) -> None:
        """`quien` ya lo había contado, antes de abrir nadie la pantalla."""
        cantidad = None if cantidad is None else D(cantidad)
        conteos.contar(self.gente[quien], self.renglon(nombre), cantidad, unidad=unidad)

    def contado(self, nombre: str) -> str | None:
        renglon = self.renglon(nombre)
        return None if renglon.contado is None else f"{exacta(renglon.contado)} {renglon.unidad}"

    def dice(self, nombre: str) -> tuple:
        """Lo contado y su unidad, en la unidad de Opus y lo registrado."""
        r = self.renglon(nombre)
        return r.contado, r.unidad, r.contado_en_opus, r.registrado

    def es_autor(self, quien: str) -> bool:
        return self.gente[quien].pk in conteos.autores(self.conteo)

    def estado(self) -> str:
        self.conteo.refresh_from_db()
        return self.conteo.estado

    def valor_de(self, nombre: str, unidad: str) -> str:
        """El de la opción de `unidad` en el selector del insumo: vacío, la de Opus."""
        insumo = self.insumos[nombre]
        if unidad == insumo.unidad:
            return ""
        return {u.nombre: str(u.pk) for u in unidades.de(insumo)}[unidad]

    def abre(self, quien: str) -> "Pantalla":
        cliente = Client()
        cliente.force_login(self.gente[quien])
        respuesta = cliente.get(reverse("almacen:conteo", args=[self.conteo.pk]))
        return Pantalla(self, cliente, respuesta.text)


@dataclass
class Pantalla:
    """La captura del conteo como la tiene abierta una persona."""

    e: Escenario
    cliente: Client
    html: str
    redirigio: bool = False
    a_donde: str = ""  # a qué dirección, si redirigió

    def pk(self, nombre: str) -> int:
        """El renglón del insumo como lo tiene la pantalla, aunque otro ya lo haya quitado."""
        return int(re.search(r'name="c-(\d+)"', self.renglon(nombre))[1])

    def envio(
        self, cambios: dict[str, str], accion: str = "guardar", quitar: str | None = None
    ) -> dict:
        """Lo que manda el formulario tal como se pintó, con lo que la persona escribió:
        `{insumo: "38 BULTO"}`, o solo la cantidad para no tocar la unidad. Con `quitar` (un
        insumo), oprime el «Quitar» de su renglón en lugar del botón de `accion`."""
        boton = {"quitar": self.pk(quitar)} if quitar else {"accion": accion}
        datos = como_datos(lo_que_manda(self.html, CAPTURA)) | boton
        for nombre, escrito in cambios.items():
            pk = self.pk(nombre)
            cantidad, _, unidad = escrito.partition(" ")
            assert f"c-{pk}" in datos and f"u-{pk}" in datos
            datos[f"c-{pk}"] = cantidad
            if unidad:
                datos[f"u-{pk}"] = self.e.valor_de(nombre, unidad)
        return datos

    def manda(
        self,
        cambios: dict[str, str] | None = None,
        accion: str = "guardar",
        quitar: str | None = None,
    ) -> "Pantalla":
        """La envía y devuelve la pantalla que le contesta."""
        return self.manda_tal_cual(self.envio(cambios or {}, accion, quitar))

    def manda_tal_cual(self, envio: dict) -> "Pantalla":
        url = reverse("almacen:conteo", args=[self.e.conteo.pk])
        respuesta = self.cliente.post(url, envio, follow=True)
        assert respuesta.status_code == 200
        a_donde = respuesta.redirect_chain[-1][0] if respuesta.redirect_chain else ""
        return Pantalla(self.e, self.cliente, respuesta.text, bool(a_donde), a_donde)

    def mensajes(self) -> list[str]:
        return mensajes(self.html) if "data-mensajes" in self.html else []

    def renglon(self, nombre: str) -> str:
        return elemento(self.html, f"#insumo-{self.e.insumos[nombre].pk}")

    def aviso(self, nombre: str) -> str | None:
        renglon = self.renglon(nombre)
        return texto(elemento(renglon, "[data-cambio]")) if "data-cambio" in renglon else None

    def casilla(self, nombre: str) -> tuple[str, str]:
        """Lo que dice la casilla del renglón y la unidad elegida, por su pk."""
        pk = self.pk(nombre)
        datos = dict(lo_que_manda(self.html, CAPTURA))
        return datos[f"c-{pk}"], elegida(self.renglon(nombre))
