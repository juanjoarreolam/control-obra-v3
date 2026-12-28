"""El conteo físico y el inventario inicial capturados por dos personas a la vez (spec #186): lo que
una no tocó no se reescribe, y del renglón que otra cambió se rechaza solo ese, con lo que dice
ahora. Cada caso abre la pantalla, guarda como otra persona y envía el formulario tal como se pintó.

En Torre Arce, Pedro abre un conteo con el cemento (2,000 KG, con «1 BULTO = 50 KG»), la arena
(15 m3), la grava (9 m3) y la malla (10 m2), sin contar. Ana y Beto lo capturan."""

from dataclasses import dataclass
from decimal import Decimal as D

import pytest
from django.contrib.auth.base_user import AbstractBaseUser
from django.test import Client
from django.urls import reverse

from almacen import conteos, libro, unidades
from almacen.cifras import exacta
from almacen.models import Conteo, EstadoDeConteo, RenglonDeConteo, TipoDeDocumento, UnidadDeCompra
from almacen.tests.test_ajustes import _con_existencia
from almacen.tests.test_libro import _insumo
from obras.models import Obra
from obras.tests.utiles import asignar, crear_obra, crear_usuario
from presupuesto.models import Insumo
from tests import hilos
from tests.elementos import elegida, elemento, mensajes, texto
from tests.envio import como_datos, lo_que_manda

pytestmark = pytest.mark.django_db

CAPTURA = "[data-captura-del-conteo]"
GUARDADO = "Se guardó lo contado."
UNO_CAMBIO = "1 renglón cambió mientras capturabas: no se guardó. Vuelve a revisarlo."


def cambio(ahora: str) -> str:
    return f"Cambió mientras capturabas: {ahora}. Vuelve a revisarlo."


@dataclass
class Escenario:
    obra: Obra
    conteo: Conteo
    insumos: dict[str, Insumo]
    gente: dict[str, AbstractBaseUser]
    bulto: UnidadDeCompra

    def renglon(self, nombre: str) -> RenglonDeConteo:
        return self.conteo.renglones.get(insumo=self.insumos[nombre])

    def cuenta(self, quien: str, nombre: str, cantidad: str | None, unidad=None) -> None:
        """`quien` ya lo había contado, antes de abrir nadie la pantalla."""
        cantidad = None if cantidad is None else D(cantidad)
        conteos.contar(self.gente[quien], self.renglon(nombre), cantidad, unidad=unidad)

    def contado(self, nombre: str) -> str | None:
        renglon = self.renglon(nombre)
        return None if renglon.contado is None else f"{exacta(renglon.contado)} {renglon.unidad}"

    def es_autor(self, quien: str) -> bool:
        return self.gente[quien].pk in conteos.autores(self.conteo)

    def estado(self) -> str:
        self.conteo.refresh_from_db()
        return self.conteo.estado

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

    def envio(self, cambios: dict[str, str], accion: str = "guardar") -> dict:
        """Lo que manda el formulario tal como se pintó, con lo que la persona escribió:
        `{insumo: "38 BULTO"}`, o solo la cantidad para no tocar la unidad."""
        datos = como_datos(lo_que_manda(self.html, CAPTURA)) | {"accion": accion}
        for nombre, escrito in cambios.items():
            pk = self.e.renglon(nombre).pk
            cantidad, _, unidad = escrito.partition(" ")
            assert f"c-{pk}" in datos and f"u-{pk}" in datos
            datos[f"c-{pk}"] = cantidad
            if unidad:
                datos[f"u-{pk}"] = self.e.bulto.pk if unidad == "BULTO" else ""
        return datos

    def manda(self, cambios: dict[str, str] | None = None, accion: str = "guardar") -> "Pantalla":
        """La envía y devuelve la pantalla que le contesta."""
        url = reverse("almacen:conteo", args=[self.e.conteo.pk])
        respuesta = self.cliente.post(url, self.envio(cambios or {}, accion), follow=True)
        assert respuesta.status_code == 200
        return Pantalla(self.e, self.cliente, respuesta.text, bool(respuesta.redirect_chain))

    def mensajes(self) -> list[str]:
        return mensajes(self.html)

    def _renglon(self, nombre: str) -> str:
        return elemento(self.html, f"#insumo-{self.e.insumos[nombre].pk}")

    def aviso(self, nombre: str) -> str | None:
        renglon = self._renglon(nombre)
        return texto(elemento(renglon, "[data-cambio]")) if "data-cambio" in renglon else None

    def casilla(self, nombre: str) -> tuple[str, str]:
        """Lo que dice la casilla del renglón y la unidad elegida, por su pk."""
        pk = self.e.renglon(nombre).pk
        datos = dict(lo_que_manda(self.html, CAPTURA))
        return datos[f"c-{pk}"], elegida(self._renglon(nombre))


@pytest.fixture
def gente():
    return {nombre: crear_usuario(nombre) for nombre in ("pedro", "ana", "beto")}


def _obra_con(gente, nombre: str) -> tuple[Obra, dict[str, Insumo], UnidadDeCompra]:
    """Una obra con existencia de cemento y arena, donde los tres son almacenistas."""
    obra = crear_obra(nombre)
    for usuario in gente.values():
        asignar(usuario, "almacenista", obra)
    pedro = gente["pedro"]
    insumos = {
        "Cemento": _con_existencia(obra, pedro, "2000", "4", "MAT-CEM", "KG", "Cemento"),
        "Arena": _con_existencia(obra, pedro, "15", "300", "MAT-ARE", "m3", "Arena"),
    }
    return obra, insumos, unidades.definir(pedro, insumos["Cemento"], "BULTO", D("50"))


@pytest.fixture
def e(gente) -> Escenario:
    obra, insumos, bulto = _obra_con(gente, "Torre Arce")
    pedro = gente["pedro"]
    insumos["Grava"] = _con_existencia(obra, pedro, "9", "350", "MAT-GRA", "m3", "Grava")
    insumos["Malla"] = _con_existencia(obra, pedro, "10", "60", "MAT-MAL", "m2", "Malla")
    return Escenario(obra, conteos.crear(pedro, obra, todos=True), insumos, gente, bulto)


# Se guarda lo que la persona cambió y se rechaza solo lo que otro cambió.


def test_se_rechaza_solo_el_renglon_que_otro_cambio_y_lo_demas_se_guarda(e):
    ana, beto = e.abre("ana"), e.abre("beto")
    beto.manda({"Cemento": "40 BULTO"})

    vuelve = ana.manda({"Cemento": "38 BULTO", "Arena": "12"})

    assert (e.contado("Cemento"), e.contado("Arena")) == ("40 BULTO", "12 m3")
    assert e.estado() == EstadoDeConteo.CAPTURANDO
    assert not vuelve.redirigio
    assert vuelve.mensajes() == [UNO_CAMBIO, GUARDADO]
    assert vuelve.aviso("Cemento") == cambio("ahora dice 40 BULTO")
    assert vuelve.aviso("Arena") is None
    # A ciegas: ni la existencia ni lo registrado.
    del_cemento = texto(vuelve._renglon("Cemento"))
    assert "2,000" not in del_cemento and "2000" not in del_cemento


def test_el_aviso_dice_cuantos_cambiaron_y_que_se_guardo_solo_si_se_guardo_algo(e):
    ana, otra_de_ana, beto = e.abre("ana"), e.abre("ana"), e.abre("beto")
    beto.manda({"Cemento": "40 BULTO", "Grava": "7"})
    dos = "2 renglones cambiaron mientras capturabas: no se guardaron. Vuelve a revisarlos."

    solo_en_conflicto = otra_de_ana.manda({"Cemento": "38 BULTO", "Grava": "6"})
    con_arena = ana.manda({"Cemento": "38 BULTO", "Grava": "6", "Arena": "12"})

    assert solo_en_conflicto.mensajes() == [dos]
    assert con_arena.mensajes() == [dos, GUARDADO]
    assert con_arena.aviso("Grava") == cambio("ahora dice 7 m3")
    assert [e.contado(n) for n in ("Cemento", "Grava", "Arena")] == ["40 BULTO", "7 m3", "12 m3"]


@pytest.mark.parametrize(
    ("mostraba", "de_beto", "de_ana", "queda", "ahora"),
    [
        ("40 BULTO", "", "38", None, "ahora está sin contar"),
        (None, "0 BULTO", "38 BULTO", "0 BULTO", "ahora dice 0 BULTO"),
        ("500 KG", "10 BULTO", "480", "10 BULTO", "ahora dice 10 BULTO"),
        # La misma cifra en otra unidad también es otro valor.
        ("500 KG", "500 BULTO", "480", "500 BULTO", "ahora dice 500 BULTO"),
        (None, "1250.00005 KG", "38 BULTO", "1250.00005 KG", "ahora dice 1,250.00005 KG"),
    ],
    ids=["vaciado", "en-cero", "otra-unidad", "misma-cifra", "con-sus-decimales"],
)
def test_el_renglon_dice_lo_que_dice_ahora_en_su_unidad(e, mostraba, de_beto, de_ana, queda, ahora):
    if mostraba:
        cantidad, unidad = mostraba.split()
        e.cuenta("pedro", "Cemento", cantidad, e.bulto if unidad == "BULTO" else None)
    ana, beto = e.abre("ana"), e.abre("beto")
    beto.manda({"Cemento": de_beto})

    vuelve = ana.manda({"Cemento": de_ana, "Arena": "12"})

    assert e.contado("Cemento") == queda
    assert vuelve.aviso("Cemento") == cambio(ahora)
    assert e.contado("Arena") == "12 m3"
    # Vuelve lo que escribió Ana, con su unidad: 480 KG, nunca 480 BULTO.
    en_bulto = mostraba is None or mostraba.endswith("BULTO")
    unidad = str(e.bulto.pk) if en_bulto else ""
    assert vuelve.casilla("Cemento") == (de_ana.split()[0], unidad)


# Lo que la persona no tocó se queda como está ahora.


def test_lo_que_no_toco_se_queda_como_otro_lo_dejo(e):
    ana, beto = e.abre("ana"), e.abre("beto")
    beto.manda({"Cemento": "40 BULTO"})

    vuelve = ana.manda({"Arena": "12"})

    assert (e.contado("Cemento"), e.contado("Arena")) == ("40 BULTO", "12 m3")
    assert vuelve.mensajes() == [GUARDADO]
    assert "data-cambio" not in vuelve.html


def test_lo_que_otro_vacio_no_se_vuelve_a_llenar(e):
    e.cuenta("pedro", "Cemento", "40", e.bulto)
    ana, beto = e.abre("ana"), e.abre("beto")
    beto.manda({"Cemento": ""})

    ana.manda({"Arena": "12"})

    assert (e.contado("Cemento"), e.contado("Arena")) == (None, "12 m3")


def test_lo_que_no_toco_conserva_lo_registrado(e):
    e.cuenta("pedro", "Cemento", "40", e.bulto)
    libro.registrar_entrada(
        e.insumos["Cemento"],
        unidades.Cantidad(D("100")),
        costo_unitario=D("4"),
        origen=e.obra,
        quien=e.gente["pedro"],
    )

    ana = e.abre("ana")
    ana.manda({"Arena": "12"})

    assert e.renglon("Cemento").registrado == D("2000")
    assert e.renglon("Arena").registrado == D("15")
    # Control: si lo vuelve a contar, toma los 2,100 de ahora.
    ana.manda({"Cemento": "41"})
    assert e.renglon("Cemento").registrado == D("2100")


def test_el_insumo_que_otro_agrego_despues_de_abrir_se_respeta(e):
    ana = e.abre("ana")
    e.insumos["Varilla"] = _insumo(e.obra, "MAT-VAR", "KG", "Varilla")
    conteos.agregar(e.gente["beto"], e.conteo, e.insumos["Varilla"])
    e.abre("beto").manda({"Varilla": "7"})

    ana.manda({"Arena": "12"})

    assert (e.contado("Varilla"), e.contado("Arena")) == ("7 KG", "12 m3")


@pytest.mark.parametrize("cambios", [{}, {"Cemento": "38 BULTO"}], ids=["sin-tocar", "rechazado"])
def test_quien_no_guardo_nada_no_queda_entre_los_autores(e, cambios):
    ana, beto = e.abre("ana"), e.abre("beto")
    beto.manda({"Cemento": "40 BULTO"})

    ana.manda(cambios)

    assert e.contado("Cemento") == "40 BULTO"
    assert e.es_autor("beto") and not e.es_autor("ana")
    # Control: si además cuenta la arena, sí queda.
    ana.manda({**cambios, "Arena": "12"})
    assert e.contado("Cemento") == "40 BULTO"
    assert e.es_autor("ana")


# Lo que sigue vacío, o ya dice lo mismo, no es conflicto.


@pytest.fixture
def abre_en_bulto(e) -> Escenario:
    """El cemento, sin contar, abre en BULTO: así se contó la última vez. Guarda la de Opus."""
    unidades.anotar(e.insumos["Cemento"], TipoDeDocumento.CONTEO, e.bulto)
    assert e.abre("ana").casilla("Cemento") == ("", str(e.bulto.pk))
    assert e.renglon("Cemento").unidad == "KG"
    return e


def test_un_renglon_vacio_que_abre_en_otra_unidad_se_cuenta_sin_aviso(abre_en_bulto):
    e = abre_en_bulto

    vuelve = e.abre("ana").manda({"Cemento": "38", "Arena": "12"})

    assert (e.contado("Cemento"), e.contado("Arena")) == ("38 BULTO", "12 m3")
    assert vuelve.mensajes() == [GUARDADO]


def test_un_renglon_vacio_que_abre_en_otra_unidad_y_no_se_toca_no_es_contarlo(abre_en_bulto):
    e = abre_en_bulto
    ana = e.abre("ana")

    ana.manda()

    assert e.contado("Cemento") is None
    assert not e.es_autor("ana")
    # Control.
    ana.manda({"Arena": "12"})
    assert (e.contado("Cemento"), e.contado("Arena")) == (None, "12 m3")
    assert e.es_autor("ana")


@pytest.mark.parametrize("de_beto", ["500 KG", "40 BULTO"])
def test_la_unidad_de_un_renglon_vacio_no_se_compara(abre_en_bulto, de_beto):
    """Al vaciarlo, el renglón se queda con la unidad en que Beto lo contó."""
    e = abre_en_bulto
    ana, beto = e.abre("ana"), e.abre("beto")
    beto = beto.manda({"Cemento": de_beto})
    assert e.contado("Cemento") == de_beto
    beto.manda({"Cemento": ""})

    vuelve = ana.manda({"Cemento": "38", "Arena": "12"})

    assert (e.contado("Cemento"), e.contado("Arena")) == ("38 BULTO", "12 m3")
    assert vuelve.mensajes() == [GUARDADO]


def test_si_los_dos_escribieron_lo_mismo_se_da_por_bueno_sin_aviso(e):
    ana, beto = e.abre("ana"), e.abre("beto")
    beto.manda({"Cemento": "40 BULTO"})

    vuelve = ana.manda({"Cemento": "40.0 BULTO"})

    assert e.contado("Cemento") == "40 BULTO"
    assert vuelve.mensajes() == [GUARDADO]
    assert not e.es_autor("ana")
    # Controles: con otra cifra sí hay aviso, y con la arena sí queda entre los autores.
    assert ana.manda({"Cemento": "41 BULTO"}).aviso("Cemento") == cambio("ahora dice 40 BULTO")
    assert e.contado("Cemento") == "40 BULTO"
    ana.manda({"Cemento": "40 BULTO", "Arena": "12"})
    assert e.contado("Arena") == "12 m3"
    assert e.es_autor("ana")


# El renglón rechazado conserva lo escrito y, reenviado, gana.


@pytest.fixture
def rechazada(e) -> Pantalla:
    """La pantalla de Ana, a la que se le rechazó 38 BULTO de cemento (Beto guardó 40) y se le
    guardó la arena en 12."""
    ana, beto = e.abre("ana"), e.abre("beto")
    beto.manda({"Cemento": "40 BULTO"})
    return ana.manda({"Cemento": "38 BULTO", "Arena": "12"})


def test_reenviado_tal_como_volvio_gana_lo_que_escribio(e, rechazada):
    assert rechazada.casilla("Cemento") == ("38", str(e.bulto.pk))
    assert rechazada.casilla("Arena") == ("12", "")

    vuelve = rechazada.manda()

    assert (e.contado("Cemento"), e.contado("Arena")) == ("38 BULTO", "12 m3")
    assert vuelve.mensajes() == [GUARDADO]


def test_si_lo_vuelven_a_cambiar_se_rechaza_otra_vez(e, rechazada):
    e.abre("beto").manda({"Cemento": "45"})

    vuelve = rechazada.manda()

    assert (e.contado("Cemento"), e.contado("Arena")) == ("45 BULTO", "12 m3")
    assert vuelve.aviso("Cemento") == cambio("ahora dice 45 BULTO")
    assert vuelve.mensajes() == [UNO_CAMBIO]


def test_lo_que_si_se_guardo_ya_cuenta_como_mostrado(e, rechazada):
    e.abre("beto").manda({"Arena": "15"})

    vuelve = rechazada.manda()

    assert (e.contado("Cemento"), e.contado("Arena")) == ("38 BULTO", "15 m3")
    assert vuelve.mensajes() == [GUARDADO]


def test_lo_que_no_toco_sigue_sin_tocar_al_volver_y_lo_que_no_se_lee_se_conserva(e):
    e.cuenta("pedro", "Grava", "5")
    ana, beto = e.abre("ana"), e.abre("beto")
    beto.manda({"Cemento": "40 BULTO", "Grava": "7"})

    vuelve = ana.manda({"Cemento": "38 BULTO", "Arena": "abc"})

    assert vuelve.mensajes() == ["Arena: «abc» no es una cantidad.", UNO_CAMBIO]
    assert vuelve.casilla("Arena")[0] == "abc"
    assert vuelve.aviso("Grava") is None
    al_final = vuelve.manda({"Arena": "12"})
    assert [e.contado(n) for n in ("Grava", "Arena", "Cemento")] == ["7 m3", "12 m3", "38 BULTO"]
    assert al_final.mensajes() == [GUARDADO]


def test_lo_que_no_toco_sigue_sin_tocar_aunque_lo_cambien_despues_de_volver(e):
    e.cuenta("pedro", "Grava", "5")
    ana, beto = e.abre("ana"), e.abre("beto")
    beto = beto.manda({"Cemento": "40 BULTO", "Grava": "7"})
    vuelve = ana.manda({"Cemento": "38 BULTO"})
    beto.manda({"Grava": "8"})

    al_final = vuelve.manda()

    assert (e.contado("Grava"), e.contado("Cemento")) == ("8 m3", "38 BULTO")
    assert al_final.mensajes() == [GUARDADO]


# «Enviar a autorizar» no envía un conteo con un renglón en conflicto.


def test_no_se_envia_con_un_renglon_en_conflicto_y_reenviado_si(e):
    for nombre, cantidad in (("Arena", "12"), ("Grava", "9"), ("Malla", "9")):
        e.cuenta("pedro", nombre, cantidad)
    ana, beto = e.abre("ana"), e.abre("beto")
    beto.manda({"Cemento": "40 BULTO"})

    vuelve = ana.manda({"Cemento": "38 BULTO", "Malla": "10"}, accion="terminar")

    assert e.estado() == EstadoDeConteo.CAPTURANDO
    assert not e.conteo.ajustes.exists()
    assert (e.contado("Cemento"), e.contado("Malla")) == ("40 BULTO", "10 m2")
    assert vuelve.mensajes() == [UNO_CAMBIO, GUARDADO]
    assert vuelve.aviso("Cemento") == cambio("ahora dice 40 BULTO")

    enviado = vuelve.manda(accion="terminar")

    assert e.estado() == EstadoDeConteo.POR_AUTORIZAR
    assert e.contado("Cemento") == "38 BULTO"
    assert enviado.mensajes() == ["Se envió el conteo. Falta que lo autoricen."]


def test_se_envia_con_lo_que_otro_conto_si_no_lo_toco(e):
    for nombre, cantidad in (("Arena", "12"), ("Grava", "9"), ("Malla", "10")):
        e.cuenta("pedro", nombre, cantidad)
    ana, beto = e.abre("ana"), e.abre("beto")
    beto.manda({"Cemento": "40 BULTO"})

    enviado = ana.manda(accion="terminar")

    assert e.estado() == EstadoDeConteo.POR_AUTORIZAR
    assert e.contado("Cemento") == "40 BULTO"
    assert enviado.mensajes() == ["Se envió el conteo. Falta que lo autoricen."]


def test_no_se_envia_con_el_renglon_que_otro_vacio(e):
    e.cuenta("pedro", "Cemento", "40", e.bulto)
    for nombre, cantidad in (("Grava", "9"), ("Malla", "10")):
        e.cuenta("pedro", nombre, cantidad)
    ana, beto = e.abre("ana"), e.abre("beto")
    beto.manda({"Cemento": ""})

    vuelve = ana.manda({"Arena": "12"}, accion="terminar")

    assert e.estado() == EstadoDeConteo.CAPTURANDO
    assert vuelve.mensajes() == ["Falta contar: Cemento (0 si no hay)."]
    assert (e.contado("Cemento"), e.contado("Arena")) == (None, "12 m3")


def test_el_inventario_inicial_se_porta_igual(gente):
    obra, insumos, bulto = _obra_con(gente, "Torre Olmo")
    inicial = conteos.crear_inventario_inicial(gente["pedro"], obra)
    e = Escenario(obra, inicial, insumos, gente, bulto)
    ana, beto = e.abre("ana"), e.abre("beto")
    beto.manda({"Cemento": "40 BULTO"})

    vuelve = ana.manda({"Cemento": "38 BULTO", "Arena": "12"}, accion="terminar")

    assert (e.contado("Cemento"), e.contado("Arena")) == ("40 BULTO", "12 m3")
    assert e.estado() == EstadoDeConteo.CAPTURANDO
    assert vuelve.mensajes() == [UNO_CAMBIO, GUARDADO]
    assert vuelve.aviso("Cemento") == cambio("ahora dice 40 BULTO")

    vuelve.manda(accion="terminar")

    assert e.estado() == EstadoDeConteo.POR_AUTORIZAR
    assert e.contado("Cemento") == "38 BULTO"


# Lo que llega sin lo mostrado, lo que no se lee y las otras acciones, como antes.


@pytest.mark.parametrize(
    "tenia",
    # Leídas por encima, las tres últimas dirían 12, y Ana chocaría con los 15 de Beto.
    [None, "", "abc", "{insumo}:abc:", "{insumo}:NaN:", "{insumo}:12:x", "0:12:", "{insumo}:12::4"],
)
def test_sin_lo_mostrado_o_si_no_se_lee_se_guarda_como_llega(e, tenia):
    e.cuenta("beto", "Arena", "15")
    arena = e.renglon("Arena")
    ana = e.abre("ana")
    datos = {f"c-{arena.pk}": "9", "accion": "guardar"}
    if tenia is not None:
        datos[f"tenia-{arena.pk}"] = tenia.format(insumo=arena.insumo_id)

    respuesta = ana.cliente.post(reverse("almacen:conteo", args=[e.conteo.pk]), datos, follow=True)

    assert mensajes(respuesta.text) == [GUARDADO]
    assert e.contado("Arena") == "9 m3"


def test_sin_conflicto_lo_que_no_se_lee_se_avisa_y_no_se_envia(e):
    vuelve = e.abre("ana").manda({"Grava": "7", "Arena": "abc"}, accion="terminar")

    assert (e.contado("Grava"), e.contado("Arena")) == ("7 m3", None)
    assert vuelve.mensajes() == ["Arena: «abc» no es una cantidad."]
    assert vuelve.redirigio
    assert e.estado() == EstadoDeConteo.CAPTURANDO


@pytest.mark.parametrize("accion", ["quitar", "agregar"])
def test_quitar_y_agregar_siguen_y_avisan_del_renglon_que_otro_cambio(e, accion):
    ana, beto = e.abre("ana"), e.abre("beto")
    beto.manda({"Cemento": "40 BULTO"})
    malla = e.renglon("Malla")
    envio = ana.envio({"Cemento": "38 BULTO", "Arena": "12"}, accion)
    if accion == "quitar":
        envio["quitar"] = malla.pk

    respuesta = ana.cliente.post(reverse("almacen:conteo", args=[e.conteo.pk]), envio, follow=True)

    assert (e.contado("Cemento"), e.contado("Arena")) == ("40 BULTO", "12 m3")
    assert mensajes(respuesta.text) == [UNO_CAMBIO]
    assert e.conteo.renglones.filter(pk=malla.pk).exists() == (accion == "agregar")
    destino = "almacen:agregar_al_conteo" if accion == "agregar" else "almacen:conteo"
    assert respuesta.redirect_chain[-1][0] == reverse(destino, args=[e.conteo.pk])


def test_contar_un_renglon_que_otro_acaba_de_quitar_no_lo_vuelve_a_meter(e):
    del_cemento, de_la_arena = e.renglon("Cemento"), e.renglon("Arena")
    conteos.quitar(e.gente["beto"], e.renglon("Cemento"))

    captura = conteos.capturar(
        e.gente["ana"], e.conteo, {del_cemento: (D("38"), e.bulto), de_la_arena: (D("12"), None)}
    )

    assert captura.errores == ["Cemento ya no está en el conteo."]
    assert not e.conteo.renglones.filter(insumo=e.insumos["Cemento"]).exists()
    assert e.contado("Arena") == "12 m3"


# Dos envíos a la vez: cada uno en su hilo, el segundo esperando a que el primero termine.

A_LA_VEZ = pytest.mark.django_db(transaction=True, serialized_rollback=True)


@A_LA_VEZ
@pytest.mark.parametrize("primero", ["ana", "beto"])
def test_del_mismo_renglon_queda_el_que_entro_primero_y_al_otro_se_le_dice(e, monkeypatch, primero):
    cifras = {"ana": "38 BULTO", "beto": "40 BULTO"}
    segundo = "beto" if primero == "ana" else "ana"
    pantallas = {quien: e.abre(quien) for quien in cifras}
    # Ya contó, con el conteo bloqueado y sin terminar su transacción.
    detenida = hilos.detener(monkeypatch, unidades, "anotar")

    uno, otro = hilos.la_segunda_espera(
        detenida,
        lambda: pantallas[primero].manda({"Cemento": cifras[primero]}),
        lambda: pantallas[segundo].manda({"Cemento": cifras[segundo]}),
    )

    assert uno.resultado().mensajes() == [GUARDADO]
    vuelve = otro.resultado()
    assert e.contado("Cemento") == cifras[primero]
    assert vuelve.mensajes() == [UNO_CAMBIO]
    assert vuelve.aviso("Cemento") == cambio(f"ahora dice {cifras[primero]}")


@A_LA_VEZ
def test_de_renglones_distintos_quedan_los_dos(e, monkeypatch):
    ana, beto = e.abre("ana"), e.abre("beto")
    detenida = hilos.detener(monkeypatch, unidades, "anotar")

    uno, otro = hilos.la_segunda_espera(
        detenida,
        lambda: ana.manda({"Cemento": "38 BULTO"}),
        lambda: beto.manda({"Arena": "12"}),
    )

    assert uno.resultado().mensajes() == otro.resultado().mensajes() == [GUARDADO]
    assert (e.contado("Cemento"), e.contado("Arena")) == ("38 BULTO", "12 m3")
