"""Solicitar un ajuste y agregar al conteo exigen que el insumo pase por el almacén: que se
almacene (`presupuesto.models.se_compra`) o que ya tenga existencia, aunque su tipo de recurso
haya cambiado. La búsqueda ofrece solo lo que se almacena; la URL tecleada con el pk de otro
insumo responde 404 y la operación llamada directo lo rechaza con un mensaje que lo nombra."""

from decimal import Decimal as D

import pytest
from django.urls import reverse

from almacen import ajustes, conteos, libro
from almacen.models import Ajuste, EstadoDeAjuste, MotivoDeAjuste
from almacen.tests.test_ajustes import _con_existencia
from almacen.tests.test_busqueda_de_insumo import _ofrecidos
from almacen.unidades import Cantidad
from obras.tests.utiles import asignar, crear_obra, crear_usuario
from presupuesto.models import Insumo, TipoRecurso

pytestmark = pytest.mark.django_db

NO_PASA = "Albañil no pasa por el almacén: no se ajusta ni se cuenta."


@pytest.fixture
def arboleda():
    return crear_obra()


@pytest.fixture
def almacenista(arboleda):
    usuario = crear_usuario("almacenista")
    asignar(usuario, "almacenista", arboleda)
    return usuario


def _de_tipo(obra, clave, descripcion, unidad, tipo):
    """Como `_insumo` de `test_libro`, con su descripción y su tipo de recurso."""
    return Insumo.objects.create(
        obra=obra,
        clave=clave,
        descripcion=descripcion,
        unidad=unidad,
        tipo=tipo,
        naturaleza=TipoRecurso(tipo).label,
        costo=D("400"),
    )


@pytest.fixture
def albanil(arboleda):
    return _de_tipo(arboleda, "MO-ALB", "Albañil", "jor", TipoRecurso.MANO_DE_OBRA)


@pytest.fixture
def cemento(arboleda):
    return _de_tipo(arboleda, "MAT-CEM", "Cemento gris", "ton", TipoRecurso.MATERIAL)


def _ajustar(client, insumo, cantidad="2", en_mas="1"):
    return client.post(
        reverse("almacen:solicitar_ajuste", args=[insumo.pk]),
        {"en_mas": en_mas, "cantidad": cantidad, "unidad": "", "motivo": "merma"},
    )


def _agregar(client, conteo, insumo):
    return client.post(
        reverse("almacen:agregar_al_conteo", args=[conteo.pk]), {"insumo": insumo.pk}
    )


# La búsqueda


def test_la_busqueda_del_ajuste_y_del_conteo_ofrece_solo_el_material(client, arboleda, almacenista):
    material = _de_tipo(arboleda, "MAT-ARE", "Arena de río", "m3", TipoRecurso.MATERIAL)
    _de_tipo(arboleda, "MO-ARE", "Arenero", "jor", TipoRecurso.MANO_DE_OBRA)
    # Herramienta: su tipo se compra, pero va en porcentaje de la mano de obra.
    _de_tipo(arboleda, "HE-ARE", "Arenas herramienta menor", "(%)mo", TipoRecurso.HERRAMIENTA)
    conteo = conteos.crear(almacenista, arboleda)
    client.force_login(almacenista)

    del_ajuste = client.get(reverse("almacen:nuevo_ajuste", args=[arboleda.pk]), {"q": "are"})
    del_conteo = client.get(reverse("almacen:agregar_al_conteo", args=[conteo.pk]), {"q": "are"})

    assert _ofrecidos(del_ajuste.content.decode()) == [material.pk]
    assert _ofrecidos(del_conteo.content.decode()) == [material.pk]


# Solicitar un ajuste


def test_el_ajuste_de_inventario_de_albanil_por_la_url_tecleada_responde_404_y_no_se_crea(
    client, almacenista, albanil
):
    client.force_login(almacenista)

    pagina = client.get(reverse("almacen:solicitar_ajuste", args=[albanil.pk]))
    envio = _ajustar(client, albanil, cantidad="10")

    assert (pagina.status_code, envio.status_code) == (404, 404)
    assert not Ajuste.objects.exists()


def test_el_ajuste_de_inventario_de_cemento_se_pide_y_se_solicita(client, almacenista, cemento):
    client.force_login(almacenista)

    pagina = client.get(reverse("almacen:solicitar_ajuste", args=[cemento.pk]))
    envio = _ajustar(client, cemento, cantidad="10")

    assert (pagina.status_code, envio.status_code) == (200, 302)
    ajuste = Ajuste.objects.get()
    assert (ajuste.insumo, ajuste.estado) == (cemento, EstadoDeAjuste.POR_AUTORIZAR)


def test_solicitar_un_ajuste_de_albanil_lo_rechaza_nombrandolo(almacenista, albanil):
    with pytest.raises(ajustes.AjusteRechazado) as error:
        ajustes.solicitar(almacenista, albanil, D("10"), en_mas=True, motivo=MotivoDeAjuste.MERMA)

    assert str(error.value) == NO_PASA
    assert not Ajuste.objects.exists()


# Agregar al conteo


def test_agregar_albanil_al_conteo_por_un_envio_armado_responde_404(
    client, arboleda, almacenista, albanil, cemento
):
    conteo = conteos.crear(almacenista, arboleda)
    client.force_login(almacenista)

    con_albanil = _agregar(client, conteo, albanil)
    con_cemento = _agregar(client, conteo, cemento)

    assert (con_albanil.status_code, con_cemento.status_code) == (404, 302)
    assert list(conteo.renglones.values_list("insumo", flat=True)) == [cemento.pk]


def test_agregar_albanil_al_conteo_lo_rechaza_nombrandolo(arboleda, almacenista, albanil):
    conteo = conteos.crear(almacenista, arboleda)

    with pytest.raises(conteos.ConteoRechazado) as error:
        conteos.agregar(conteo.creado_por, conteo, albanil)

    assert str(error.value) == NO_PASA
    assert not conteo.renglones.exists()


def test_agregar_otra_vez_el_que_ya_esta_en_el_conteo_devuelve_su_renglon_aunque_ya_no_pase(
    arboleda, almacenista, albanil, cemento
):
    """El cemento se agregó como material sin existencia y después pasó a mano de obra."""
    conteo = conteos.crear(almacenista, arboleda)
    renglon = conteos.agregar(conteo.creado_por, conteo, cemento)
    Insumo.objects.filter(pk=cemento.pk).update(tipo=TipoRecurso.MANO_DE_OBRA)
    cemento.refresh_from_db()

    otra_vez = conteos.agregar(conteo.creado_por, conteo, cemento)

    assert otra_vez == renglon
    # Control: el que no pasa y no está en el conteo se sigue rechazando.
    with pytest.raises(conteos.ConteoRechazado):
        conteos.agregar(conteo.creado_por, conteo, albanil)
    assert list(conteo.renglones.all()) == [renglon]


# El que tiene existencia y le cambió el tipo


def test_el_material_con_existencia_que_paso_a_mano_de_obra_se_sigue_ajustando_y_contando(
    client, arboleda, almacenista
):
    cambiado = _con_existencia(arboleda, almacenista, "10")
    Insumo.objects.filter(pk=cambiado.pk).update(tipo=TipoRecurso.MANO_DE_OBRA)
    sin_existencia = _de_tipo(arboleda, "MO-PEO", "Peón", "jor", TipoRecurso.MANO_DE_OBRA)
    # El que tuvo existencia y ya salió toda: haber entrado alguna vez no basta.
    agotado = _con_existencia(arboleda, almacenista, "10", clave="MAT-ARE")
    libro.registrar_salida(agotado, Cantidad(D("10")), origen=arboleda, quien=almacenista)
    Insumo.objects.filter(pk=agotado.pk).update(tipo=TipoRecurso.MANO_DE_OBRA)
    client.force_login(almacenista)

    pagina = client.get(reverse("almacen:solicitar_ajuste", args=[cambiado.pk]))
    envio = _ajustar(client, cambiado, cantidad="2", en_mas="0")
    pagina_del_peon = client.get(reverse("almacen:solicitar_ajuste", args=[sin_existencia.pk]))

    assert (pagina.status_code, envio.status_code) == (200, 302)
    ajuste = Ajuste.objects.get()
    assert (ajuste.insumo, ajuste.en_mas, ajuste.cantidad) == (cambiado, False, D("2"))
    assert pagina_del_peon.status_code == 404
    pagina_del_agotado = client.get(reverse("almacen:solicitar_ajuste", args=[agotado.pk]))
    assert pagina_del_agotado.status_code == 404

    conteo = conteos.crear(almacenista, arboleda)
    agregado = _agregar(client, conteo, cambiado)
    del_peon = _agregar(client, conteo, sin_existencia)
    del_agotado = _agregar(client, conteo, agotado)

    assert (agregado.status_code, del_peon.status_code, del_agotado.status_code) == (302, 404, 404)
    assert list(conteo.renglones.values_list("insumo", flat=True)) == [cambiado.pk]
