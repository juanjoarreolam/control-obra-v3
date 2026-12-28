"""Cambiar solo la unidad de un renglón ya contado no es volver a contar (spec #186): se ve en la
unidad nueva, conserva lo contado en la unidad de Opus y lo registrado, y no hace autor del conteo.
Con un cambio de unidad el navegador convierte la cifra; aquí se manda ya convertida, y que la
convierta está en `test_otra_unidad_en_ajustes_y_conteos_en_navegador.py`.

En Arboleda, Pedro contó 500 KG de cemento con 500 registrados («1 BULTO = 50 KG» y «1 TARIMA =
1,500 KG») y 30 m3 de arena con 30. Después entraron 100 KG de cemento: volver a contarlo toma 600.
Uriel y Ana también capturan, y autorizan si no son autores."""

from dataclasses import dataclass
from decimal import Decimal as D

import pytest
from django.contrib.auth.base_user import AbstractBaseUser
from django.test import Client
from django.urls import reverse

from almacen import conteos, libro, unidades
from almacen.models import (
    Conteo,
    EstadoDeConteo,
    RenglonDeConteo,
    TipoDeDocumento,
    UnidadDeCompra,
)
from almacen.tests.test_ajustes import _con_existencia
from almacen.tests.test_quien_es_el_autor_del_conteo import DEL_ALMACEN, NO_PUEDES
from obras.tests.utiles import asignar, con_rol, crear_obra, crear_usuario
from presupuesto.models import Insumo
from tests.elementos import elemento, mensajes, texto
from tests.envio import como_datos, lo_que_manda

pytestmark = pytest.mark.django_db

SIN_DIFERENCIAS = "El conteo no tuvo diferencias: se cerró sin ajustes."


@dataclass
class Escenario:
    conteo: Conteo
    gente: dict[str, AbstractBaseUser]
    insumos: dict[str, Insumo]
    unidades: dict[str, UnidadDeCompra | None]  # por nombre; None, la de Opus

    def renglon(self, insumo: str) -> RenglonDeConteo:
        return self.conteo.renglones.get(insumo=self.insumos[insumo])

    def cuenta(self, quien: str, insumo: str, escrito: str) -> None:
        cantidad, nombre = escrito.split()
        conteos.contar(
            self.gente[quien], self.renglon(insumo), D(cantidad), unidad=self.unidades[nombre]
        )

    def dice(self, insumo: str = "Cemento") -> tuple:
        """Lo contado y su unidad, en la unidad de Opus y lo registrado."""
        r = self.renglon(insumo)
        return r.contado, r.unidad, r.contado_en_opus, r.registrado

    def es_autor(self, quien: str) -> bool:
        return self.gente[quien].pk in conteos.autores(self.conteo)

    def abre(self, quien: str) -> "Pantalla":
        cliente = Client()
        cliente.force_login(self.gente[quien])
        return Pantalla(self, cliente, cliente.get(conteos.enlace(self.conteo)).text)

    def existencia(self, insumo: str = "Cemento") -> D:
        return libro.existencia(self.insumos[insumo])


@dataclass
class Pantalla:
    e: Escenario
    cliente: Client
    html: str

    def manda(self, cambios: dict[str, str] | None = None, accion: str = "guardar") -> "Pantalla":
        """La envía como se pintó, con `{insumo: "10 BULTO"}` escrito encima."""
        datos = como_datos(lo_que_manda(self.html, "[data-captura-del-conteo]"))
        for insumo, escrito in (cambios or {}).items():
            pk = self.e.renglon(insumo).pk
            cantidad, _, nombre = escrito.rpartition(" ")
            unidad = self.e.unidades[nombre]
            assert f"c-{pk}" in datos and f"u-{pk}" in datos
            datos |= {f"c-{pk}": cantidad, f"u-{pk}": unidad.pk if unidad else ""}
        url = conteos.enlace(self.e.conteo)
        respuesta = self.cliente.post(url, {**datos, "accion": accion}, follow=True)
        assert respuesta.status_code == 200
        return Pantalla(self.e, self.cliente, respuesta.text)

    def renglon(self, insumo: str = "Cemento") -> str:
        return elemento(self.html, f"#insumo-{self.e.insumos[insumo].pk}")


@pytest.fixture
def direccion():
    return crear_usuario("direccion")


@pytest.fixture
def sin_contar(direccion) -> Escenario:
    """El conteo de Pedro, con 500 KG de cemento y 30 m3 de arena en existencia."""
    obra = crear_obra()
    asignar(direccion, "direccion", obra)
    gente = {
        nombre: con_rol(direccion, crear_usuario(nombre), obra, *DEL_ALMACEN)
        for nombre in ("pedro", "uriel", "ana")
    }
    pedro = gente["pedro"]
    cemento = _con_existencia(obra, pedro, "500", "4", "MAT-CEM", "KG", "Cemento")
    arena = _con_existencia(obra, pedro, "30", "300", "MAT-ARE", "m3", "Arena")
    de_compra = {
        "KG": None,
        "m3": None,
        "BULTO": unidades.definir(pedro, cemento, "BULTO", D("50")),
        "TARIMA": unidades.definir(pedro, cemento, "TARIMA", D("1500")),
    }
    conteo = conteos.crear(pedro, obra, todos=True)
    return Escenario(conteo, gente, {"Cemento": cemento, "Arena": arena}, de_compra)


def _contado(e: Escenario, cemento: str = "500 KG", arena: str = "30 m3") -> Escenario:
    """Pedro los cuenta y después entran 100 KG de cemento."""
    e.cuenta("pedro", "Cemento", cemento)
    e.cuenta("pedro", "Arena", arena)
    libro.registrar_entrada(
        e.insumos["Cemento"],
        unidades.Cantidad(D("100")),
        costo_unitario=D("4"),
        origen=e.conteo.obra,
        quien=e.gente["pedro"],
    )
    return e


@pytest.fixture
def e(sin_contar) -> Escenario:
    return _contado(sin_contar)


def test_cambiar_solo_la_unidad_conserva_lo_contado_y_lo_registrado_y_no_hace_autor(e):
    contado_en = e.renglon("Cemento").contado_en

    vuelve = e.abre("uriel").manda({"Cemento": "10 BULTO"})

    assert mensajes(vuelve.html) == ["Se guardó lo contado."]
    assert e.dice() == (D("10"), "BULTO", D("500"), D("500"))
    renglon = e.renglon("Cemento")
    assert (renglon.unidad_de_compra, renglon.factor) == (e.unidades["BULTO"], D("50"))
    assert renglon.contado_en == contado_en
    assert not e.es_autor("uriel")
    # El siguiente conteo arranca en la última unidad usada, como siempre.
    cemento = e.insumos["Cemento"]
    assert unidades.por_omision([cemento], TipoDeDocumento.CONTEO) == {
        cemento.pk: e.unidades["BULTO"]
    }

    enviado = e.abre("pedro").manda(accion="terminar")

    assert mensajes(enviado.html) == [SIN_DIFERENCIAS]
    assert not e.conteo.ajustes.exists()
    assert e.existencia() == D("600")


def test_otra_cantidad_en_otra_unidad_es_volver_a_contar(e):
    e.abre("uriel").manda({"Cemento": "11 BULTO"})

    assert e.dice() == (D("11"), "BULTO", D("550"), D("600"))
    assert e.es_autor("uriel")
    enviado = e.abre("pedro").manda(accion="terminar")
    assert "En menos 50 KG" in texto(enviado.renglon())


@pytest.mark.parametrize(
    ("escrito", "en_opus"),
    [
        ("10.00001 BULTO", "500.0005"),
        # Sin JavaScript la cifra no se convierte.
        ("500 BULTO", "25000"),
    ],
    ids=["por-poco", "sin-javascript"],
)
def test_la_cifra_que_no_es_la_conversion_es_volver_a_contar(e, escrito, en_opus):
    e.abre("uriel").manda({"Cemento": escrito})

    assert e.dice() == (D(escrito.split()[0]), "BULTO", D(en_opus), D("600"))
    assert e.es_autor("uriel")


def test_ida_y_vuelta_de_unidad_conserva_la_diferencia_que_habia(sin_contar, direccion):
    e = _contado(sin_contar, cemento="480 KG")

    ida = e.abre("uriel").manda({"Cemento": "9.6 BULTO"})
    assert e.dice() == (D("9.6"), "BULTO", D("480"), D("500"))
    ida.manda({"Cemento": "480 KG"})
    assert e.dice() == (D("480"), "KG", D("480"), D("500"))
    assert not e.es_autor("uriel")

    enviado = e.abre("pedro").manda(accion="terminar")
    assert "En menos 20 KG" in texto(enviado.renglon())
    conteos.autorizar(direccion, Conteo.objects.get(pk=e.conteo.pk))
    assert e.existencia() == D("580")


def test_lo_contado_en_la_de_opus_no_se_recalcula_con_la_cifra_redondeada(e):
    vuelve = e.abre("uriel").manda({"Cemento": "0.3333333333 TARIMA"})

    # 0.3333333333 × 1,500 serían 499.99999995.
    assert e.dice() == (D("0.3333333333"), "TARIMA", D("500"), D("500"))
    # De regreso, los 500 KG que se contaron siguen siendo los mismos aunque se escriban a mano.
    vuelve.manda({"Cemento": "500 KG"})
    assert e.dice() == (D("500"), "KG", D("500"), D("500"))
    assert not e.es_autor("uriel")


def test_cambiar_la_unidad_de_un_renglon_sin_contar_no_lo_cuenta_ni_hace_autor(sin_contar):
    e = sin_contar

    uriel = e.abre("uriel").manda({"Cemento": " BULTO"})

    assert e.renglon("Cemento").contado is None
    assert not e.es_autor("uriel")
    # Control: con una cifra sí lo cuenta.
    uriel.manda({"Cemento": "10 BULTO"})
    assert e.dice() == (D("10"), "BULTO", D("500"), D("500"))
    assert e.es_autor("uriel")


# Dos cambios de unidad antes de guardar acumulan el redondeo de la primera conversión.


@pytest.mark.parametrize(
    "escrito",
    ["9.999999999 BULTO", "499.99999995 KG"],
    ids=["tarima-y-bulto", "tarima-y-de-regreso"],
)
def test_dos_cambios_de_unidad_seguidos_tambien_son_solo_la_unidad(e, escrito):
    """500 KG son 0.3333333333 TARIMA, y eso, 9.999999999 BULTO o 499.99999995 KG."""
    cantidad, unidad = escrito.split()

    e.abre("uriel").manda({"Cemento": escrito})

    assert e.dice() == (D(cantidad), unidad, D("500"), D("500"))
    assert not e.es_autor("uriel")


@pytest.mark.parametrize(
    ("escrito", "en_opus"),
    [("10.001 BULTO", "500.05"), ("9.999999998 BULTO", "499.9999999")],
    ids=["por-poco", "casi-la-conversion"],
)
def test_la_que_no_sale_de_convertir_dos_veces_es_volver_a_contar(e, escrito, en_opus):
    e.abre("uriel").manda({"Cemento": escrito})

    assert e.dice() == (D(escrito.split()[0]), "BULTO", D(en_opus), D("600"))
    assert e.es_autor("uriel")


# Quien solo cambió la unidad lo autoriza.


@pytest.mark.parametrize("escrito", ["10 BULTO", "11 BULTO"], ids=["solo-la-unidad", "contado"])
def test_autoriza_el_conteo_quien_solo_cambio_la_unidad(sin_contar, escrito):
    e = _contado(sin_contar, arena="28 m3")
    e.abre("uriel").manda({"Cemento": escrito})
    e.abre("pedro").manda(accion="terminar")

    de_uriel = e.abre("uriel")

    autorizar = reverse("almacen:autorizar_conteo", args=[e.conteo.pk])
    if escrito == "11 BULTO":
        assert "Autorizar el conteo completo" not in de_uriel.html
        assert texto(elemento(de_uriel.html, "[data-es-su-autor]")) == NO_PUEDES
        assert de_uriel.cliente.post(autorizar).status_code == 403
        return
    assert "data-es-su-autor" not in de_uriel.html
    assert "Autorizar el conteo completo" in de_uriel.html
    de_uriel.cliente.post(autorizar)
    e.conteo.refresh_from_db()
    assert e.conteo.estado == EstadoDeConteo.AUTORIZADO
    assert (e.existencia("Cemento"), e.existencia("Arena")) == (D("600"), D("28"))


# Primero se compara con lo mostrado al abrir.


def test_el_cambio_de_unidad_no_pasa_por_encima_de_lo_que_otro_conto(e):
    uriel = e.abre("uriel")
    e.abre("ana").manda({"Cemento": "480 KG"})

    vuelve = uriel.manda({"Cemento": "10 BULTO", "Arena": "29 m3"})

    assert e.dice() == (D("480"), "KG", D("480"), D("600"))
    assert texto(elemento(vuelve.renglon(), "[data-cambio]")) == (
        "Cambió mientras capturabas: ahora dice 480 KG. Vuelve a revisarlo."
    )
    assert e.dice("Arena")[0] == D("29")


def test_reenviado_ya_no_es_la_conversion_de_lo_que_dice_ahora_y_es_contar(e):
    uriel = e.abre("uriel")
    e.abre("ana").manda({"Cemento": "480 KG"})
    vuelve = uriel.manda({"Cemento": "10 BULTO"})
    assert not e.es_autor("uriel")

    vuelve.manda()

    assert e.dice() == (D("10"), "BULTO", D("500"), D("600"))
    assert e.es_autor("uriel")
