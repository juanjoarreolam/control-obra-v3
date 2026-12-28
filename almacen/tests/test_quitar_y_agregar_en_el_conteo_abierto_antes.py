"""«Quitar», «Agregar insumo» y «Enviar a autorizar» en un conteo que otra persona cambió después de
abrir la pantalla (spec #186): «Quitar» no quita a la primera lo que otra contó, y el renglón que
otra ya quitó no se vuelve a meter. Con un conflicto, la pantalla se queda y, al oprimir otra vez,
la acción sigue.

En Torre Arce, Pedro abre un conteo con la varilla (130 KG), el cemento (2,000 KG, con «1 BULTO =
50 KG») y la arena (15 m3), sin contar. Ana y Beto abren la pantalla antes de guardar."""

from decimal import Decimal as D

import pytest
from django.db import transaction
from django.urls import reverse

from almacen import conteos, unidades
from almacen.models import EstadoDeConteo, RenglonDeConteo
from almacen.tests.captura_del_conteo import GUARDADO, UNO_CAMBIO, Escenario, cambio
from almacen.tests.test_ajustes import _con_existencia
from almacen.tests.test_el_conteo_abierto_antes import A_LA_VEZ
from obras.tests.utiles import asignar, crear_obra, crear_usuario
from tests import hilos

pytestmark = pytest.mark.django_db

YA_NO_ESTA = "Varilla ya no está en el conteo."


def _torre_arce(*, inicial: bool = False) -> Escenario:
    obra = crear_obra("Torre Arce")
    gente = {nombre: crear_usuario(nombre) for nombre in ("pedro", "ana", "beto")}
    for usuario in gente.values():
        asignar(usuario, "almacenista", obra)
    pedro = gente["pedro"]
    insumos = {
        "Varilla": _con_existencia(obra, pedro, "130", "20", "MAT-VAR", "KG", "Varilla"),
        "Cemento": _con_existencia(obra, pedro, "2000", "4", "MAT-CEM", "KG", "Cemento"),
        "Arena": _con_existencia(obra, pedro, "15", "300", "MAT-ARE", "m3", "Arena"),
    }
    bulto = unidades.definir(pedro, insumos["Cemento"], "BULTO", D("50"))
    if inicial:
        conteo = conteos.crear_inventario_inicial(pedro, obra)
    else:
        conteo = conteos.crear(pedro, obra, todos=True)
    return Escenario(obra, conteo, insumos, gente, bulto)


@pytest.fixture
def e() -> Escenario:
    return _torre_arce()


def _esta(e: Escenario, nombre: str) -> bool:
    return e.conteo.renglones.filter(insumo=e.insumos[nombre]).exists()


# «Quitar» un renglón que otro contó después.


@pytest.mark.parametrize("inicial", [False, True], ids=["fisico", "inicial"])
def test_quitar_lo_que_otro_conto_despues_lo_deja_y_otra_vez_lo_quita(inicial):
    e = _torre_arce(inicial=inicial)
    ana, beto = e.abre("ana"), e.abre("beto")
    ana.manda({"Varilla": "120"})

    vuelve = beto.manda(quitar="Varilla")

    assert e.contado("Varilla") == "120 KG"
    assert vuelve.mensajes() == [UNO_CAMBIO]
    assert vuelve.aviso("Varilla") == cambio("ahora dice 120 KG")
    assert vuelve.aviso("Arena") is None
    assert vuelve.casilla("Varilla") == ("120", "")

    otra_vez = vuelve.manda(quitar="Varilla")

    assert not _esta(e, "Varilla") and _esta(e, "Arena")
    assert otra_vez.mensajes() == []


def test_si_lo_cambian_entre_los_dos_clics_tampoco_se_quita(e):
    ana, beto = e.abre("ana"), e.abre("beto")
    ana = ana.manda({"Varilla": "120"})
    vuelve = beto.manda(quitar="Varilla")
    ana.manda({"Varilla": "130"})

    otra_vez = vuelve.manda(quitar="Varilla")

    assert e.contado("Varilla") == "130 KG"
    assert otra_vez.aviso("Varilla") == cambio("ahora dice 130 KG")


def test_tras_quitar_detenido_guardar_sin_escribir_no_vacia_el_renglon(e):
    ana, beto = e.abre("ana"), e.abre("beto")
    ana.manda({"Varilla": "120"})
    vuelve = beto.manda(quitar="Varilla")

    vuelve.manda()

    assert e.contado("Varilla") == "120 KG"
    assert not e.es_autor("beto")


def test_lo_contado_que_nadie_cambio_se_quita_a_la_primera(e):
    e.cuenta("ana", "Varilla", "120")

    vuelve = e.abre("beto").manda(quitar="Varilla")

    assert not _esta(e, "Varilla") and _esta(e, "Cemento")
    assert vuelve.mensajes() == []


def test_quitar_detenido_guarda_los_demas_y_no_lee_lo_escrito_en_el(e):
    ana, beto = e.abre("ana"), e.abre("beto")
    ana.manda({"Varilla": "120"})

    vuelve = beto.manda({"Varilla": "5", "Arena": "12"}, quitar="Varilla")

    assert (e.contado("Varilla"), e.contado("Arena")) == ("120 KG", "12 m3")
    assert vuelve.mensajes() == [UNO_CAMBIO, GUARDADO]
    assert vuelve.casilla("Varilla") == ("120", "")


def test_el_conflicto_de_otro_renglon_no_detiene_quitar(e):
    ana, beto = e.abre("ana"), e.abre("beto")
    ana.manda({"Cemento": "40 BULTO"})

    vuelve = beto.manda({"Cemento": "38 BULTO"}, quitar="Varilla")

    assert not _esta(e, "Varilla")
    assert e.contado("Cemento") == "40 BULTO"
    assert vuelve.mensajes() == [UNO_CAMBIO]
    assert vuelve.aviso("Cemento") == cambio("ahora dice 40 BULTO")
    assert vuelve.casilla("Cemento") == ("38", str(e.bulto.pk))


def test_el_que_no_se_quito_y_el_que_no_se_guardo_cuentan_los_dos(e):
    ana, beto = e.abre("ana"), e.abre("beto")
    ana.manda({"Varilla": "120", "Cemento": "40 BULTO"})

    vuelve = beto.manda({"Cemento": "38 BULTO"}, quitar="Varilla")

    assert (e.contado("Varilla"), e.contado("Cemento")) == ("120 KG", "40 BULTO")
    assert vuelve.mensajes() == [
        "2 renglones cambiaron mientras capturabas: no se guardaron. Vuelve a revisarlos."
    ]


def test_lo_que_no_se_lee_en_el_que_se_quita_no_se_avisa(e):
    vuelve = e.abre("beto").manda({"Varilla": "abc", "Arena": "12"}, quitar="Varilla")

    assert not _esta(e, "Varilla")
    assert e.contado("Arena") == "12 m3"
    assert vuelve.mensajes() == []


def test_el_quitar_detenido_no_hace_autor_y_el_que_quita_si(e):
    ana, beto = e.abre("ana"), e.abre("beto")
    ana.manda({"Varilla": "120"})

    vuelve = beto.manda(quitar="Varilla")

    assert e.es_autor("ana") and not e.es_autor("beto")
    vuelve.manda(quitar="Varilla")
    assert not _esta(e, "Varilla")
    assert e.es_autor("beto")


def test_sin_lo_mostrado_se_quita_a_la_primera(e):
    beto = e.abre("beto")
    e.cuenta("ana", "Varilla", "120")

    respuesta = beto.cliente.post(
        reverse("almacen:conteo", args=[e.conteo.pk]), {"quitar": e.renglon("Varilla").pk}
    )

    assert respuesta.status_code == 302
    assert not _esta(e, "Varilla") and _esta(e, "Arena")


# «Agregar insumo» con un renglón en conflicto.


def _agregar(e: Escenario) -> str:
    return reverse("almacen:agregar_al_conteo", args=[e.conteo.pk])


def test_agregar_insumo_con_un_conflicto_se_queda_y_otra_vez_va_a_agregar(e):
    ana, beto = e.abre("ana"), e.abre("beto")
    ana.manda({"Cemento": "40 BULTO"})

    vuelve = beto.manda({"Cemento": "38 BULTO", "Arena": "12"}, accion="agregar")

    assert not vuelve.redirigio
    assert (e.contado("Cemento"), e.contado("Arena")) == ("40 BULTO", "12 m3")
    assert vuelve.mensajes() == [UNO_CAMBIO, GUARDADO]
    assert vuelve.aviso("Cemento") == cambio("ahora dice 40 BULTO")
    assert vuelve.casilla("Cemento") == ("38", str(e.bulto.pk))

    otra_vez = vuelve.manda(accion="agregar")

    assert e.contado("Cemento") == "38 BULTO"
    assert otra_vez.a_donde == _agregar(e)


def test_agregar_insumo_sin_conflicto_va_a_la_primera(e):
    vuelve = e.abre("beto").manda({"Arena": "12"}, accion="agregar")

    assert vuelve.a_donde == _agregar(e)
    assert e.contado("Arena") == "12 m3"


# El renglón que otro ya quitó.


def test_el_que_otro_quito_no_se_vuelve_a_meter_y_se_dice(e):
    ana, beto = e.abre("ana"), e.abre("beto")
    ana.manda(quitar="Varilla")

    vuelve = beto.manda({"Varilla": "120", "Arena": "12"})

    assert not _esta(e, "Varilla")
    assert e.contado("Arena") == "12 m3"
    assert vuelve.mensajes() == [YA_NO_ESTA, GUARDADO]


def test_quitar_el_que_otro_ya_quito_lo_dice_y_guarda_los_demas(e):
    ana, beto = e.abre("ana"), e.abre("beto")
    ana.manda(quitar="Varilla")

    vuelve = beto.manda({"Varilla": "120", "Arena": "12"}, quitar="Varilla")

    assert e.contado("Arena") == "12 m3"
    assert vuelve.mensajes() == [YA_NO_ESTA, GUARDADO]


def test_el_doble_clic_en_quitar_dice_que_ya_no_esta(e):
    beto = e.abre("beto")

    primero, segundo = beto.manda(quitar="Varilla"), beto.manda(quitar="Varilla")

    assert not _esta(e, "Varilla") and _esta(e, "Arena")
    assert primero.mensajes() == []
    assert segundo.mensajes() == [YA_NO_ESTA]


def test_quitar_el_que_otro_ya_quito_no_hace_autor(e):
    ana, beto = e.abre("ana"), e.abre("beto")
    ana.manda(quitar="Varilla")

    beto.manda(quitar="Varilla")

    assert e.es_autor("ana") and not e.es_autor("beto")


def test_si_no_toco_el_que_otro_quito_no_se_dice_nada(e):
    e.cuenta("pedro", "Varilla", "120")
    ana, beto = e.abre("ana"), e.abre("beto")
    ana.manda(quitar="Varilla")

    vuelve = beto.manda({"Arena": "12"})

    assert not _esta(e, "Varilla")
    assert e.contado("Arena") == "12 m3"
    assert vuelve.mensajes() == [GUARDADO]


def test_del_que_otro_quito_y_llega_sin_su_casilla_no_se_dice_nada(e):
    ana, beto = e.abre("ana"), e.abre("beto")
    ana.manda(quitar="Varilla")
    envio = beto.envio({"Varilla": "120", "Arena": "12"})
    sin_su_casilla = {campo: v for campo, v in envio.items() if campo != f"c-{beto.pk('Varilla')}"}

    vuelve = beto.manda_tal_cual(sin_su_casilla)

    assert e.contado("Arena") == "12 m3"
    assert vuelve.mensajes() == [GUARDADO]
    # Control: con ella, sí.
    assert beto.manda_tal_cual(envio).mensajes() == [YA_NO_ESTA]


@pytest.mark.parametrize("escrito", ["", "121", "abc"])
def test_vaciar_o_cambiar_el_que_otro_quito_tambien_se_dice(e, escrito):
    e.cuenta("pedro", "Varilla", "120")
    ana, beto = e.abre("ana"), e.abre("beto")
    ana.manda(quitar="Varilla")

    vuelve = beto.manda({"Varilla": escrito})

    assert not _esta(e, "Varilla")
    assert vuelve.mensajes() == [YA_NO_ESTA]


def test_agregar_insumo_con_un_renglon_ya_quitado_se_queda_y_otra_vez_va_a_agregar(e):
    ana, beto = e.abre("ana"), e.abre("beto")
    ana.manda(quitar="Varilla")

    vuelve = beto.manda({"Varilla": "120"}, accion="agregar")

    assert not vuelve.redirigio
    assert vuelve.mensajes() == [YA_NO_ESTA]
    otra_vez = vuelve.manda(accion="agregar")
    assert otra_vez.a_donde == _agregar(e)
    assert not _esta(e, "Varilla")


def test_no_se_envia_con_un_renglon_ya_quitado_y_otra_vez_si(e):
    e.cuenta("pedro", "Cemento", "40", e.bulto)
    ana, beto = e.abre("ana"), e.abre("beto")
    ana.manda(quitar="Varilla")

    vuelve = beto.manda({"Varilla": "120", "Arena": "12"}, accion="terminar")

    assert e.estado() == EstadoDeConteo.CAPTURANDO
    assert vuelve.mensajes() == [YA_NO_ESTA, GUARDADO]
    vuelve.manda(accion="terminar")
    assert e.estado() == EstadoDeConteo.POR_AUTORIZAR
    assert not _esta(e, "Varilla")


# El que otro quitó y volvió a agregar sí está, en otro renglón: se juzga contra ese.


def _vuelve_a_agregar(e: Escenario, contada: str | None = None) -> None:
    conteos.quitar(e.gente["ana"], e.renglon("Varilla"))
    conteos.agregar(e.gente["ana"], e.conteo, e.insumos["Varilla"])
    if contada:
        e.cuenta("ana", "Varilla", contada)


def test_lo_escrito_en_el_que_quitaron_y_volvieron_a_agregar_se_guarda(e):
    beto = e.abre("beto")
    _vuelve_a_agregar(e)

    vuelve = beto.manda({"Varilla": "120"})

    assert e.contado("Varilla") == "120 KG"
    assert vuelve.mensajes() == [GUARDADO]


def test_si_ademas_lo_contaron_lo_escrito_choca_con_el_renglon_de_ahora(e):
    beto = e.abre("beto")
    _vuelve_a_agregar(e, "125")

    vuelve = beto.manda({"Varilla": "120"})

    assert e.contado("Varilla") == "125 KG"
    assert vuelve.aviso("Varilla") == cambio("ahora dice 125 KG")
    assert vuelve.casilla("Varilla") == ("120", "")


def test_si_ademas_lo_contaron_quitar_lo_deja_y_otra_vez_lo_quita(e):
    beto = e.abre("beto")
    _vuelve_a_agregar(e, "125")

    vuelve = beto.manda(quitar="Varilla")

    assert e.contado("Varilla") == "125 KG"
    assert vuelve.aviso("Varilla") == cambio("ahora dice 125 KG")
    vuelve.manda(quitar="Varilla")
    assert not _esta(e, "Varilla")


# Lo que nunca fue de este conteo.


@pytest.mark.parametrize("cual", ["de-otro-conteo", "no-existe", "abc"])
def test_quitar_lo_que_nunca_fue_del_conteo_da_404(e, cual):
    otra = crear_obra("Torre Olmo")
    pedro = e.gente["pedro"]
    asignar(pedro, "almacenista", otra)
    _con_existencia(otra, pedro, "9", clave="MAT-VAR")
    ajeno = conteos.crear(pedro, otra, todos=True).renglones.get()
    malo = {"de-otro-conteo": ajeno.pk, "no-existe": 999_999, "abc": "abc"}[cual]
    beto = e.abre("beto")
    envio = beto.envio({"Cemento": "38"}, quitar="Arena")
    url = reverse("almacen:conteo", args=[e.conteo.pk])
    # Aunque el envío le ponga lo mostrado: el de otro conteo existe, y su insumo no es de la obra.
    con_lo_mostrado = {f"tenia-{malo}": f"{ajeno.insumo_id}::"}

    for de_mas in ({}, con_lo_mostrado):
        assert beto.cliente.post(url, {**envio, **de_mas, "quitar": malo}).status_code == 404

    assert e.conteo.renglones.count() == 3
    assert RenglonDeConteo.objects.filter(pk=ajeno.pk).exists()
    assert e.contado("Cemento") is None
    # Control: el que sí es del conteo se quita.
    assert beto.cliente.post(url, envio).status_code == 302
    assert not _esta(e, "Arena")


def test_quitar_el_renglon_de_otro_conteo_de_la_obra_da_404(e):
    """El conteo anterior de la misma obra: su insumo sí es de ella."""
    anterior = e.conteo
    for nombre in e.insumos:
        e.cuenta("pedro", nombre, {"Varilla": "130", "Cemento": "2000", "Arena": "15"}[nombre])
    conteos.terminar(e.gente["pedro"], anterior)
    viejo = anterior.renglones.get(insumo=e.insumos["Varilla"])
    e.conteo = conteos.crear(e.gente["pedro"], e.obra, todos=True)
    e.cuenta("pedro", "Varilla", "130")
    beto = e.abre("beto")

    def quita(renglon: RenglonDeConteo) -> int:
        datos = {"quitar": renglon.pk, f"tenia-{renglon.pk}": f"{renglon.insumo_id}:130:"}
        url = reverse("almacen:conteo", args=[e.conteo.pk])
        return beto.cliente.post(url, datos).status_code

    assert quita(viejo) == 404
    assert _esta(e, "Varilla") and anterior.renglones.count() == 3
    # Control: el mismo envío con el renglón de ahora sí la quita.
    assert quita(e.renglon("Varilla")) == 302
    assert not _esta(e, "Varilla") and anterior.renglones.count() == 3


# «Quitar» y contar a la vez, cada uno en su hilo: el segundo espera a que el primero termine.


@A_LA_VEZ
def test_quitar_mientras_otro_lo_cuenta_no_pierde_lo_contado(e, monkeypatch):
    ana, beto = e.abre("ana"), e.abre("beto")
    detenida = hilos.detener(monkeypatch, unidades, "anotar")

    uno, otro = hilos.la_segunda_espera(
        detenida,
        lambda: ana.manda({"Varilla": "120"}),
        lambda: beto.manda(quitar="Varilla"),
    )

    assert uno.resultado().mensajes() == [GUARDADO]
    vuelve = otro.resultado()
    assert e.contado("Varilla") == "120 KG"
    assert vuelve.mensajes() == [UNO_CAMBIO]
    assert vuelve.aviso("Varilla") == cambio("ahora dice 120 KG")


@A_LA_VEZ
@pytest.mark.parametrize("de_ana", [{"cambios": {"Varilla": "120"}}, {"quitar": "Varilla"}])
def test_contar_o_quitar_mientras_otro_lo_quita_no_lo_revive_y_se_dice(e, monkeypatch, de_ana):
    ana, beto = e.abre("ana"), e.abre("beto")
    detenida = hilos.detener(monkeypatch, conteos, "quitar")

    def quita_sin_terminar():
        # La transacción de afuera deja a «Quitar» detenido ya hecho y sin confirmar.
        with transaction.atomic():
            return beto.manda(quitar="Varilla")

    uno, otro = hilos.la_segunda_espera(detenida, quita_sin_terminar, lambda: ana.manda(**de_ana))

    assert uno.resultado().mensajes() == []
    assert otro.resultado().mensajes() == [YA_NO_ESTA]
    assert not _esta(e, "Varilla") and _esta(e, "Arena")
    assert not e.es_autor("ana")
