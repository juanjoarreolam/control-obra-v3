"""Los lotes, los planos y las unidades que manda la pantalla se buscan solo entre los que tocan:
para agregar, los lotes de la obra del contrato; para quitar, los del contrato; para un concepto,
los planos del contrato y las unidades que el borrador le propone o ya excluyó. Lo demás se contesta
igual que un número que no existe, sin decir su nombre.

`del_valle` es el contrato de Bosques Arboleda con sus tres edificios. «Entrega de Edificio 4» es
un lote de Valle del Sur, donde control de obra no tiene rol, y está en su contrato, con el plano
«Plataformas del sur».
"""

from types import SimpleNamespace

import pytest
from django.urls import reverse

from cobro import borradores, catalogo, contratos
from cobro.models import PlanoDeConjunto, UnidadExcluida
from cobro.tests.utiles import capturar, contrato, en_la_estimacion, ligado
from obras.tests.utiles import crear_obra, crear_usuario
from presupuesto import vigente
from presupuesto.tests.utiles import edificio_4_en_lugar_del_3, publicar_sintetico
from tests.consultas import anotar_consultas
from tests.elementos import elemento, mensajes, texto

pytestmark = pytest.mark.django_db

NO_EXISTE = 999999
AJENO, PLANO_AJENO = "Entrega de Edificio 4", "Plataformas del sur"


def _plano(elegido, quien, nombre: str) -> PlanoDeConjunto:
    return PlanoDeConjunto.objects.create(
        contrato=elegido,
        nombre=nombre,
        archivo=f"planos/{elegido.pk}/{nombre}.pdf",
        subido_por=quien,
        subido_en="2026-10-19T12:00Z",
    )


@pytest.fixture
def del_sur():
    """El contrato de la otra obra, con su lote y su plano."""
    otra = crear_obra("Valle del Sur")
    publicar_sintetico(otra, edificio_4_en_lugar_del_3(), nivel_de_lotificacion=2)
    (presupuesto,) = vigente.presupuestos(otra)
    (lote,) = [uno for uno in vigente.lotes(presupuesto) if uno.nombre == AJENO]
    elegido = contrato(otra, "SUR-0001")
    contratos.agregar_lotes(elegido, [lote])
    return SimpleNamespace(
        contrato=elegido,
        lote=lote,
        plano=_plano(elegido, crear_usuario("control-del-sur"), PLANO_AJENO),
    )


def _de(elegido) -> list:
    return [fila.lote for fila in contratos.lotes(elegido)]


# Quitar un lote.


def test_quitar_un_lote_que_no_es_del_contrato_responde_404_como_el_que_no_existe(
    client, obra, control, del_valle, lotes, del_sur
):
    contratos.quitar_lote(del_valle, lotes[2])  # de la obra, y ya en ningún contrato
    client.force_login(control)
    url = reverse("cobro:quitar_lote", args=[del_valle.pk])

    for lote in (del_sur.lote.pk, lotes[2].pk, NO_EXISTE):
        respuesta = client.post(url, {"lote": lote}, follow=True)
        assert respuesta.status_code == 404
        assert AJENO not in respuesta.text
    assert _de(del_valle) == lotes[:2]
    assert _de(del_sur.contrato) == [del_sur.lote]

    # Control: uno del contrato sale, y el mensaje lo nombra.
    respuesta = client.post(url, {"lote": lotes[0].pk}, follow=True)
    assert mensajes(respuesta.text) == [f"«{lotes[0].nombre}» ya no está en el contrato."]
    assert _de(del_valle) == [lotes[1]]


def test_quitar_lote_rechaza_sin_nombrarlo_el_que_no_esta_en_el_contrato(del_valle, lotes, del_sur):
    with pytest.raises(contratos.ContratoRechazado) as rechazo:
        contratos.quitar_lote(del_valle, del_sur.lote)

    assert str(rechazo.value) == "Ese lote no está en el contrato."
    assert _de(del_valle) == lotes
    assert _de(del_sur.contrato) == [del_sur.lote]


# Agregar lotes.


def test_agregar_un_lote_de_otra_obra_se_contesta_como_el_que_no_existe(
    client, obra, control, lotes, del_sur
):
    nuevo = contrato(obra, "INF-0002", quien=control)
    client.force_login(control)
    url = reverse("cobro:lotes", args=[nuevo.pk])

    ajeno = client.post(url, {"lote": [del_sur.lote.pk]})
    no_existe = client.post(url, {"lote": [NO_EXISTE]})

    for respuesta in (ajeno, no_existe):
        assert respuesta.status_code == 200
        assert "Marca los lotes que cubre el contrato." in texto(
            elemento(respuesta.text, "#contenido")
        )
        assert AJENO not in respuesta.text
    assert _de(nuevo) == []

    # Control: con uno de la obra, entra ese y solo se cuenta ese.
    respuesta = client.post(url, {"lote": [del_sur.lote.pk, lotes[1].pk]}, follow=True)
    assert mensajes(respuesta.text) == ["1 lote en el contrato."]
    assert _de(nuevo) == [lotes[1]]


def test_agregar_lotes_rechaza_sin_nombrarlo_el_de_otra_obra(obra, control, lotes, del_sur):
    nuevo = contrato(obra, "INF-0002", quien=control)

    with pytest.raises(contratos.ContratoRechazado) as rechazo:
        contratos.agregar_lotes(nuevo, [lotes[0], del_sur.lote])

    assert str(rechazo.value) == f"Ese lote no es de {obra}."
    assert _de(nuevo) == []


# Los planos de un concepto.


def test_un_plano_de_otro_contrato_se_contesta_como_el_que_no_existe(
    client, control, del_valle, muros, del_sur
):
    concepto = ligado(del_valle, control, "nivel", muros.values())
    conjunto = _plano(del_valle, control, "Conjunto")
    client.force_login(control)
    url = reverse("cobro:planos_del_concepto", args=[concepto.pk])

    ajeno = client.post(url, {"plano": [conjunto.pk, del_sur.plano.pk]}, follow=True)
    quedaron = list(concepto.planos.all())
    no_existe = client.post(url, {"plano": [conjunto.pk, NO_EXISTE]}, follow=True)

    assert quedaron == list(concepto.planos.all()) == [conjunto]
    assert mensajes(ajeno.text) == mensajes(no_existe.text)
    assert mensajes(ajeno.text) == [f"Planos de {concepto.clave} guardados."]
    assert PLANO_AJENO not in ajeno.text
    assert "Conjunto" in elemento(ajeno.text, "#contenido")  # control: el suyo sí se nombra


def test_asignar_planos_rechaza_sin_nombrarlo_el_de_otro_contrato(
    control, del_valle, muros, del_sur
):
    concepto = ligado(del_valle, control, "nivel", muros.values())

    with pytest.raises(catalogo.CatalogoRechazado) as rechazo:
        catalogo.asignar_planos(concepto, [del_sur.plano])

    assert str(rechazo.value) == "Ese plano no es de este contrato."
    assert list(concepto.planos.all()) == []


# Las unidades del borrador.

NO_SE_PROPONE = (
    "Esa unidad no es de este concepto o ya no se propone en el borrador: revisa las unidades y "
    "vuelve a guardar."
)


@pytest.fixture
def con_unidades(control, obra, del_valle, lotes, muros, archivos_en_memoria):
    """El borrador con «Muro PB» terminado en los tres edificios, que es del concepto `muro`, y
    «Muro N1» terminado en el Edificio 1, que es del concepto `otro`."""
    muro = ligado(del_valle, control, "nivel", [muros["Muro PB"]])
    otro = ligado(del_valle, control, "nivel", [muros["Muro N1"]], clave="4.2.2")
    for lote in lotes:
        capturar(archivos_en_memoria, obra, control, lote, [muros["Muro PB"]])
    capturar(archivos_en_memoria, obra, control, lotes[0], [muros["Muro N1"]])
    return SimpleNamespace(
        borrador=borradores.crear(control, del_valle), muro=muro, otro=otro, lotes=lotes
    )


def _excluidas(c) -> set[tuple[str, str]]:
    return {
        (u.nombre_del_lote, u.etiqueta)
        for u in UnidadExcluida.objects.filter(estimacion=c.borrador)
    }


@pytest.mark.parametrize("entra", [False, True], ids=["la excluye", "la incluye"])
@pytest.mark.parametrize(
    "de_mas",
    ["|N9|", "|N1|", "|PB|Norte", "|xxxxxxxxxxx|", "|PB|" + "x" * 41],
    ids=["nivel que no hay", "la de otro concepto", "otra orientacion", "nivel largo", "larga"],
)
def test_una_unidad_que_el_borrador_no_propone_del_concepto_se_rechaza(
    client, control, con_unidades, de_mas, entra
):
    c = con_unidades
    client.force_login(control)
    url = reverse("cobro:unidades_del_borrador", args=[c.borrador.pk, c.muro.pk])
    suya, ajena = f"{c.lotes[0].pk}|PB|", f"{c.lotes[0].pk}{de_mas}"
    envio = {"mostrada": [suya, ajena], "unidad": [ajena] if entra else []}

    respuesta = client.post(url, envio, follow=True)

    assert mensajes(respuesta.text) == [NO_SE_PROPONE]
    assert _excluidas(c) == set()
    # Control: con solo la suya, se excluye.
    client.post(url, {"mostrada": [suya]})
    assert _excluidas(c) == {(c.lotes[0].nombre, "PB")}


def test_una_unidad_de_un_lote_de_otra_obra_se_contesta_como_la_que_no_existe(
    client, control, con_unidades, del_sur
):
    client.force_login(control)
    url = reverse(
        "cobro:unidades_del_borrador", args=[con_unidades.borrador.pk, con_unidades.muro.pk]
    )

    for lote in (del_sur.lote.pk, NO_EXISTE):
        respuesta = client.post(url, {"mostrada": [f"{lote}|PB|"]}, follow=True)
        assert mensajes(respuesta.text) == [NO_SE_PROPONE]
        assert AJENO not in respuesta.text
    assert _excluidas(con_unidades) == set()


def test_una_ya_excluida_que_dejo_de_proponerse_se_queda_o_vuelve(
    obra, control, con_unidades, muros, archivos_en_memoria
):
    c = con_unidades
    pb = (c.lotes[0], "PB", "")
    borradores.elegir_unidades(c.borrador, c.muro, excluidas=[pb])
    capturar(archivos_en_memoria, obra, control, c.lotes[0], [muros["Muro PB"]], 75)
    assert [u.lote for u in en_la_estimacion(c.borrador, c.muro).excluidas] == []

    borradores.elegir_unidades(c.borrador, c.muro, excluidas=[pb])
    assert _excluidas(c) == {(c.lotes[0].nombre, "PB")}
    borradores.elegir_unidades(c.borrador, c.muro, incluidas=[pb])
    assert _excluidas(c) == set()


def test_volver_a_guardar_con_una_ya_excluida_la_deja_una_sola_vez(
    client, control, obra, del_valle, lotes, muros, archivos_en_memoria
):
    """La pantalla manda todas las casillas en cada envío: la excluida vuelve a ir sin marcar."""
    dos = [muros["Muro PB"], muros["Muro N1"]]
    concepto = ligado(del_valle, control, "nivel", dos)
    capturar(archivos_en_memoria, obra, control, lotes[0], dos)
    borrador = borradores.crear(control, del_valle)
    client.force_login(control)
    url = reverse("cobro:unidades_del_borrador", args=[borrador.pk, concepto.pk])
    pb, n1 = f"{lotes[0].pk}|PB|", f"{lotes[0].pk}|N1|"

    def quedan_tras(**envio) -> list[str]:
        assert client.post(url, {"mostrada": [pb, n1], **envio}).status_code == 302
        guardadas = UnidadExcluida.objects.filter(estimacion=borrador, concepto=concepto)
        return sorted(u.etiqueta for u in guardadas)

    assert quedan_tras(unidad=[n1]) == ["PB"]
    assert quedan_tras(unidad=[n1]) == ["PB"]
    # Control: sin ninguna marcada, la otra también se excluye.
    assert quedan_tras() == ["N1", "PB"]


def test_guardar_mas_unidades_no_hace_mas_consultas(con_unidades):
    c = con_unidades
    uno, dos, tres = ((lote, "PB", "") for lote in c.lotes)

    with anotar_consultas() as de_una:
        borradores.elegir_unidades(c.borrador, c.muro, excluidas=[uno])
    borradores.elegir_unidades(c.borrador, c.muro, incluidas=[uno])
    with anotar_consultas() as de_tres:
        borradores.elegir_unidades(c.borrador, c.muro, excluidas=[uno, dos, tres])

    assert len(de_tres) == len(de_una)
    assert _excluidas(c) == {(lote.nombre, "PB") for lote in c.lotes}  # control: las guarda
