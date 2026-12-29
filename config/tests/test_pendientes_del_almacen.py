"""Los pendientes de un almacén que surte a varias obras (spec #210): el conteo, el ajuste y el
traspaso por recibir salen una sola vez a cada quien que puede resolverlos, en una obra
donde puede, y en la casa de cada una de ellas."""

from decimal import Decimal as D

import pytest
from django.db import connection
from django.test.utils import CaptureQueriesContext
from django.urls import reverse

from almacen import ajustes, conteos, traspasos
from almacen.tests.almacen_comun import cumbres
from almacen.tests.test_libro import _insumo
from config import pendientes
from cuentas.acciones import Accion
from obras.tests.utiles import asignar, con_rol, crear_obra
from tests.elementos import elemento, elementos, texto

pytestmark = pytest.mark.django_db


@pytest.fixture
def c():
    return cumbres()


def _enviado(c):
    conteo = conteos.crear(c.ana, c.etapa_1.obra, todos=True)
    for clave, contado in (("MAT-CEM", "118"), ("MAT-ARE", "16")):
        conteos.contar(c.ana, conteo.renglones.get(insumo__clave=clave), D(contado))
    conteos.terminar(c.ana, conteo)
    return conteo


def _pide(quien, de, clave="MAT-CEM"):
    return ajustes.solicitar(quien, de.insumo(clave), D("2"), en_mas=False, motivo="merma")


def _conteo(conteo, desde=None) -> str:
    url = reverse("almacen:conteo", args=[conteo.pk])
    return url if desde is None else f"{url}?obra={desde.obra.pk}"


def _ajuste(ajuste, de) -> str:
    return f"{reverse('almacen:ajustes', args=[de.obra.pk])}#ajuste-{ajuste.pk}"


def _de(usuario) -> list[tuple]:
    """(qué, obra, liga) de cada pendiente, y que el contador de la barra diga los mismos."""
    suyos = pendientes.de(usuario)
    assert pendientes.contar(usuario) == len(suyos)
    return [(p.que, p.obra.nombre, p.url) for p in suyos]


def _en_la_casa(usuario, de) -> list[tuple]:
    return [(p.que, p.obra, p.url) for p in pendientes.de_la_obra(usuario, de.obra)]


def test_el_conteo_enviado_es_un_pendiente_para_raul_y_uno_para_rosa(client, c):
    ajena = c.con("ajena", c.fresnos, Accion.AUTORIZAR_AJUSTES)
    c.fresnos.entra("MAT-CEM", "15")
    propio = _pide(c.fresnos.almacenista, c.fresnos)

    conteo = _enviado(c)

    que = "Conteo por autorizar"
    assert _de(c.raul) == [(que, "Cumbres Etapa 1", _conteo(conteo))]
    assert _de(c.rosa) == [(que, "Cumbres Etapa 2", _conteo(conteo, c.etapa_2))]
    # Control: quien autoriza en Los Fresnos solo ve lo de su almacén.
    assert _de(ajena) == [("Ajuste por autorizar", "Los Fresnos", _ajuste(propio, c.fresnos))]
    client.force_login(c.rosa)
    inicio = client.get(reverse("inicio")).text
    assert texto(elemento(inicio, "[data-total-de-pendientes]")) == "1"
    grupo = elemento(inicio, '[data-grupo="Cumbres Etapa 2"]')
    assert f'href="{_conteo(conteo, c.etapa_2)}"' in grupo
    assert client.get(_conteo(conteo, c.etapa_2)).status_code == 200


def test_el_ajuste_suelto_es_un_pendiente_para_raul_y_uno_para_rosa(c):
    ajuste = _pide(c.ana, c.etapa_1)

    que = "Ajuste por autorizar"
    assert _de(c.raul) == [(que, "Cumbres Etapa 1", _ajuste(ajuste, c.etapa_1))]
    assert _de(c.rosa) == [(que, "Cumbres Etapa 2", _ajuste(ajuste, c.etapa_2))]
    assert _de(c.ana) == []


def test_sale_en_la_casa_de_cada_obra_donde_puede(c):
    conteo = _enviado(c)
    cal = _insumo(c.etapa_2.obra, "MAT-CAL", "ton")
    ajuste = ajustes.solicitar(c.ana, cal, D("3"), en_mas=True, motivo="merma")

    for etapa, liga in ((c.etapa_1, _conteo(conteo)), (c.etapa_2, _conteo(conteo, c.etapa_2))):
        assert _en_la_casa(c.raul, etapa) == [
            ("Conteo por autorizar", etapa.obra, liga),
            ("Ajuste por autorizar", etapa.obra, _ajuste(ajuste, etapa)),
        ]
    assert _en_la_casa(c.raul, c.fresnos) == []
    assert _en_la_casa(c.rosa, c.etapa_1) == []  # ahí no puede
    assert len(_en_la_casa(c.rosa, c.etapa_2)) == 2


def test_mis_obras_cuenta_en_cada_obra_lo_mismo_que_ensena_su_casa(client, c):
    """Lo que es del almacén sale una vez en la lista y en el total, y cuenta en cada obra que lo
    enseña en su casa."""
    _enviado(c)
    cal = _insumo(c.etapa_2.obra, "MAT-CAL", "ton")
    ajustes.solicitar(c.etapa_2.almacenista, cal, D("3"), en_mas=True, motivo="merma")
    c.fresnos.entra("MAT-CEM", "15")
    _pide(c.fresnos.almacenista, c.fresnos)
    con_rol(c.admin, c.raul, c.fresnos.obra, Accion.AUTORIZAR_AJUSTES)
    vecina = crear_obra("Torre Arce")
    con_rol(c.admin, c.raul, vecina, Accion.AUTORIZAR_AJUSTES)
    client.force_login(c.raul)

    inicio = client.get(reverse("inicio")).text

    assert texto(elemento(inicio, "[data-total-de-pendientes]")) == "3"
    assert len(elementos(inicio, "[data-pendiente]")) == 3
    dicen = {}
    for obra in (c.etapa_1.obra, c.etapa_2.obra, c.fresnos.obra, vecina):
        renglon = elemento(inicio, f'[data-mi-obra="{obra.pk}"]')
        dicen[obra.nombre] = texto(renglon).removeprefix(f"{obra.nombre} ")
        en_la_casa = len(pendientes.de_la_obra(c.raul, obra))
        assert dicen[obra.nombre].startswith(f"{en_la_casa} " if en_la_casa else "Al corriente")
    assert dicen == {
        "Cumbres Etapa 1": "2 pendientes",
        "Cumbres Etapa 2": "2 pendientes",
        "Los Fresnos": "1 pendiente",
        "Torre Arce": "Al corriente",
    }


def test_mis_obras_no_cuenta_lo_del_almacen_donde_la_casa_no_lo_ensena(client, c):
    """Rosa autoriza solo en Etapa 2: en Etapa 1, donde solo ve, no le espera nada."""
    con_rol(c.admin, c.rosa, c.etapa_1.obra, Accion.VER_AJUSTES)
    _enviado(c)
    client.force_login(c.rosa)

    inicio = client.get(reverse("inicio")).text

    for obra, dice in ((c.etapa_1.obra, "Al corriente"), (c.etapa_2.obra, "1 pendiente")):
        assert dice in texto(elemento(inicio, f'[data-mi-obra="{obra.pk}"]'))


def test_quien_autoriza_en_todas_lo_ve_una_vez_en_la_obra_en_que_se_pidio(c):
    tomas = c.con("tomas", None, Accion.AUTORIZAR_AJUSTES)
    conteo = _enviado(c)
    cal = _insumo(c.etapa_2.obra, "MAT-CAL", "ton")
    ajuste = ajustes.solicitar(c.etapa_2.almacenista, cal, D("3"), en_mas=True, motivo="merma")

    assert _de(tomas) == [
        ("Conteo por autorizar", "Cumbres Etapa 1", _conteo(conteo)),
        ("Ajuste por autorizar", "Cumbres Etapa 2", _ajuste(ajuste, c.etapa_2)),
    ]


def test_lo_suyo_no_le_espera_ni_con_permiso_en_otra_obra_salvo_con_direccion(c):
    con_rol(c.admin, c.ana, c.etapa_2.obra, Accion.AUTORIZAR_AJUSTES)
    conteo = _enviado(c)
    cal = _insumo(c.etapa_1.obra, "MAT-CAL", "ton")
    suyo = ajustes.solicitar(c.ana, cal, D("3"), en_mas=True, motivo="merma")
    yeso = _insumo(c.etapa_1.obra, "MAT-YES", "ton")
    ajeno = ajustes.solicitar(c.etapa_1.almacenista, yeso, D("4"), en_mas=True, motivo="merma")

    de_ajeno = ("Ajuste por autorizar", "Cumbres Etapa 2", _ajuste(ajeno, c.etapa_2))
    assert _de(c.ana) == [de_ajeno]
    asignar(c.ana, "direccion", c.fresnos.obra)  # la de otro almacén no cuenta
    assert _de(c.ana) == [de_ajeno]
    asignar(c.ana, "direccion", c.etapa_2.obra)
    assert _de(c.ana) == [
        ("Conteo por autorizar", "Cumbres Etapa 2", _conteo(conteo, c.etapa_2)),
        ("Ajuste por autorizar", "Cumbres Etapa 2", _ajuste(suyo, c.etapa_2)),
        de_ajeno,
    ]


def test_el_conteo_en_captura_le_espera_a_quien_lo_abrio_en_una_obra_donde_aun_captura(c):
    tomas = c.con("tomas", None, Accion.SOLICITAR_AJUSTES)
    conteo = conteos.crear(c.ana, c.etapa_1.obra, todos=True)
    que = "Conteo en captura"
    assert _de(c.ana) == [(que, "Cumbres Etapa 1", _conteo(conteo))]
    assert _de(tomas) == []  # también captura, pero no lo abrió

    c.ana.asignaciones.all().delete()
    con_rol(c.admin, c.ana, c.etapa_2.obra, Accion.SOLICITAR_AJUSTES)

    assert _de(c.ana) == [(que, "Cumbres Etapa 2", _conteo(conteo, c.etapa_2))]
    assert _en_la_casa(c.ana, c.etapa_2) == [
        (que, c.etapa_2.obra, _conteo(conteo, c.etapa_2)),
    ]
    c.ana.asignaciones.all().delete()
    con_rol(c.admin, c.ana, c.etapa_2.obra, Accion.VER_AJUSTES)
    assert _de(c.ana) == []


def test_mis_obras_cuenta_el_conteo_en_captura_en_las_dos_etapas(client, c):
    for etapa in (c.etapa_2, c.fresnos):
        con_rol(c.admin, c.ana, etapa.obra, Accion.SOLICITAR_AJUSTES)
    conteos.crear(c.ana, c.etapa_1.obra, todos=True)
    client.force_login(c.ana)

    inicio = client.get(reverse("inicio")).text

    assert texto(elemento(inicio, "[data-total-de-pendientes]")) == "1"
    for de, dice, en_la_casa in (
        (c.etapa_1, "1 pendiente", 1),
        (c.etapa_2, "1 pendiente", 1),
        (c.fresnos, "Al corriente", 0),
    ):
        assert dice in texto(elemento(inicio, f'[data-mi-obra="{de.obra.pk}"]'))
        assert len(_en_la_casa(c.ana, de)) == en_la_casa


def test_mas_ajustes_no_son_mas_consultas(c):
    def consultas(que) -> int:
        with CaptureQueriesContext(connection) as hechas:
            que(c.rosa)
        return len(hechas)

    _pide(c.ana, c.etapa_1)
    uno = [consultas(que) for que in (pendientes.de, pendientes.contar)]
    for n in range(4):
        insumo = _insumo(c.etapa_1.obra, f"MAT-{n}", "pza")
        ajustes.solicitar(c.ana, insumo, D("3"), en_mas=True, motivo="merma")

    assert [consultas(que) for que in (pendientes.de, pendientes.contar)] == uno


# ───── El traspaso por recibir ─────


def _a_cumbres(c):
    c.fresnos.entra("MAT-CEM", "15", costo="190")
    renglon = traspasos.PorEnviar(c.fresnos.insumo("MAT-CEM"), D("8"))
    return traspasos.enviar(c.fresnos.almacenista, c.fresnos.obra, c.etapa_2.obra, [renglon])


def _recibir(traspaso, de) -> str:
    return f"{reverse('almacen:recibir_traspaso', args=[traspaso.pk])}?obra={de.obra.pk}"


def test_el_traspaso_a_cumbres_es_un_pendiente_y_no_dos_para_quien_edita_en_las_dos(client, c):
    tomas = c.con("tomas", c.etapa_2, Accion.EDITAR_ALMACEN)
    lupe = c.con("lupe", c.etapa_1, Accion.EDITAR_ALMACEN)
    con_rol(c.admin, lupe, c.etapa_2.obra, Accion.EDITAR_ALMACEN)
    traspaso = _a_cumbres(c)

    que = "Traspaso por recibir"
    en_etapa_1 = (que, "Cumbres Etapa 1", _recibir(traspaso, c.etapa_1))
    assert _de(lupe) == [en_etapa_1]
    assert _de(tomas) == [(que, "Cumbres Etapa 2", _recibir(traspaso, c.etapa_2))]
    (pendiente,) = pendientes.de(lupe)
    assert pendiente.titulo == "De Los Fresnos"
    # En la casa de cada etapa sale desde ella.
    for etapa in (c.etapa_1, c.etapa_2):
        assert _en_la_casa(lupe, etapa) == [(que, etapa.obra, _recibir(traspaso, etapa))]
    assert _en_la_casa(tomas, c.etapa_1) == []
    # Quien lo envió no lo tiene por recibir, y a quien edita en Los Fresnos sí le espera el suyo.
    assert _de(c.fresnos.almacenista) == []
    arena = traspasos.PorEnviar(c.etapa_2.insumo("MAT-ARE"), D("2"))
    vuelta = traspasos.enviar(tomas, c.etapa_2.obra, c.fresnos.obra, [arena])
    sin_obra = reverse("almacen:recibir_traspaso", args=[vuelta.pk])
    assert _de(c.fresnos.almacenista) == [(que, "Los Fresnos", sin_obra)]
    # La liga abre la pantalla de recibir, pintada desde la obra del pendiente.
    client.force_login(tomas)
    assert client.get(_recibir(traspaso, c.etapa_2)).context["obra"] == c.etapa_2.obra


def test_mis_obras_cuenta_el_traspaso_en_las_dos_etapas(client, c):
    lupe = c.con("lupe", c.etapa_1, Accion.EDITAR_ALMACEN)
    con_rol(c.admin, lupe, c.etapa_2.obra, Accion.EDITAR_ALMACEN)
    con_rol(c.admin, lupe, c.fresnos.obra, Accion.VER_ALMACEN)
    _a_cumbres(c)
    client.force_login(lupe)

    inicio = client.get(reverse("inicio")).text

    assert texto(elemento(inicio, "[data-total-de-pendientes]")) == "1"
    for de, dice in (
        (c.etapa_1, "1 pendiente"),
        (c.etapa_2, "1 pendiente"),
        (c.fresnos, "Al corriente"),
    ):
        assert dice in texto(elemento(inicio, f'[data-mi-obra="{de.obra.pk}"]'))


def test_mas_traspasos_por_recibir_cuestan_las_mismas_consultas(c):
    tomas = c.con("tomas", c.etapa_2, Accion.EDITAR_ALMACEN)

    def consultas():
        with CaptureQueriesContext(connection) as hechas:
            cuantos = len(pendientes.de(tomas))
        return len(hechas), cuantos

    _a_cumbres(c)
    con_uno, uno = consultas()
    dos_bultos = [traspasos.PorEnviar(c.fresnos.insumo("MAT-CEM"), D("2"))]
    traspasos.enviar(c.fresnos.almacenista, c.fresnos.obra, c.etapa_1.obra, dos_bultos)
    con_dos, dos = consultas()

    assert (uno, dos) == (1, 2)
    assert con_dos == con_uno
