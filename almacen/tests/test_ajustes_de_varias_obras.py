"""El conteo físico y los ajustes son del almacén, no de una obra (spec #210): con uno que surte a
varias, el conteo abierto es el mismo desde todas, basta el permiso en una y nadie autoriza lo suyo
con el permiso de otra. Los pendientes, en `config/tests/test_pendientes_del_almacen.py`."""

from decimal import Decimal as D

import pytest
from django.contrib.auth import get_user_model
from django.db import connection
from django.test.utils import CaptureQueriesContext
from django.urls import reverse

from almacen import ajustes, almacenes, conteos, libro, salidas
from almacen.models import Ajuste, Conteo, EstadoDeAjuste, EstadoDeConteo, ObraDelAlmacen
from almacen.tests.almacen_comun import compartir, cumbres
from almacen.tests.test_libro import _insumo
from almacen.unidades import Cantidad
from cuentas.acciones import Accion
from cuentas.models import Cambio
from obras.models import AvisoRecibido
from obras.tests.utiles import asignar, avisos_de, con_rol, crear_obra, crear_usuario
from tests.elementos import elemento, elementos, etiqueta, mensajes, texto

pytestmark = pytest.mark.django_db

CEMENTO, ARENA, CAL = "MAT-CEM", "MAT-ARE", "MAT-CAL"
MENOS = "\N{MINUS SIGN}"


@pytest.fixture
def c():
    return cumbres()


def _bandeja(de) -> str:
    return reverse("almacen:ajustes", args=[de.obra.pk])


def _conteo(conteo, desde=None) -> str:
    """Su pantalla; con `desde`, vista desde esa obra, que no es en la que se abrió."""
    url = reverse("almacen:conteo", args=[conteo.pk])
    return url if desde is None else f"{url}?obra={desde.obra.pk}"


def _abrir(client, de, *, todos=True):
    url = reverse("almacen:nuevo_conteo", args=[de.obra.pk])
    return client.post(url, {"todos": "1"} if todos else {})


def _claves(conteo) -> list[str]:
    return sorted(conteo.renglones.values_list("insumo__clave", flat=True))


def _capturar(client, conteo, contado: dict[str, str], accion="terminar"):
    datos = {f"c-{conteo.renglones.get(insumo__clave=k).pk}": v for k, v in contado.items()}
    return client.post(_conteo(conteo), {**datos, "accion": accion})


def _enviado(c, quien=None, cemento="118") -> Conteo:
    """El conteo de todo, abierto desde Etapa 1, con `cemento` bulto contados y la arena cabal."""
    quien = quien or c.ana
    conteo = conteos.crear(quien, c.etapa_1.obra, todos=True)
    for clave, contado in ((CEMENTO, cemento), (ARENA, "16")):
        conteos.contar(quien, conteo.renglones.get(insumo__clave=clave), D(contado))
    conteos.terminar(quien, conteo)
    return conteo


def _pide(quien, insumo, cantidad="2", *, en_mas=False) -> Ajuste:
    return ajustes.solicitar(quien, insumo, D(cantidad), en_mas=en_mas, motivo="merma")


def _del_menu(pagina: str) -> str:
    """La obra del menú, que sale dos veces: en la barra y en el cajón."""
    [obra] = {texto(e) for e in elementos(pagina, "[data-obra-del-menu]")}
    return obra


# ───── Un solo conteo por almacén ─────


def test_el_conteo_de_todo_desde_etapa_1_trae_lo_que_compro_cualquiera(client, c):
    client.force_login(c.ana)

    respuesta = _abrir(client, c.etapa_1)

    conteo = Conteo.objects.get()
    assert respuesta.url == _conteo(conteo)
    assert (conteo.almacen, conteo.obra) == (c.almacen, c.etapa_1.obra)
    assert _claves(conteo) == [ARENA, CEMENTO]  # la arena la recibió Etapa 2
    # Con los insumos de la obra desde la que se abrió.
    assert set(conteo.renglones.values_list("insumo__obra", flat=True)) == {c.etapa_1.obra.pk}


def test_desde_etapa_2_se_ve_ese_mismo_conteo_y_abrir_otro_se_rechaza(client, c):
    conteo = conteos.crear(c.ana, c.etapa_1.obra, todos=True)
    tomas = c.con("tomas", None, Accion.SOLICITAR_AJUSTES)
    client.force_login(tomas)

    abierto = elemento(client.get(_bandeja(c.etapa_2)).text, "[data-conteo-abierto]")
    assert f'href="{_conteo(conteo, c.etapa_2)}"' in abierto
    rechazo = _abrir(client, c.etapa_2)

    assert rechazo.url == _bandeja(c.etapa_2)
    assert mensajes(client.get(rechazo.url).text) == [
        "Ya hay un conteo físico abierto en el almacén: termínalo o descártalo antes."
    ]
    assert Conteo.objects.get() == conteo
    # En Los Fresnos, que tiene su almacén, no hay ninguno y sí se puede.
    assert elementos(client.get(_bandeja(c.fresnos)).text, "[data-conteo-abierto]") == []
    _abrir(client, c.fresnos)
    assert Conteo.objects.exclude(pk=conteo.pk).get().almacen == almacenes.de(c.fresnos.obra)


def test_la_bandeja_es_la_misma_desde_las_dos_obras_y_dice_de_que_almacen(client, c):
    ajuste = _pide(c.ana, c.etapa_1.insumo(CEMENTO))
    ajeno = _pide(c.fresnos.almacenista, c.fresnos.entra(CEMENTO, "15", costo="190"), "1")
    client.force_login(c.con("tomas", None, Accion.VER_AJUSTES))

    for de in (c.etapa_1, c.etapa_2):
        pagina = client.get(_bandeja(de)).text
        assert "2 bulto en menos" in texto(elemento(pagina, f"#ajuste-{ajuste.pk}"))
        assert elementos(pagina, f"#ajuste-{ajeno.pk}") == []
        assert texto(elemento(pagina, "[data-almacen]")) == (
            "Almacén Cumbres: surte a Cumbres Etapa 1 y Cumbres Etapa 2"
        )
    de_fresnos = client.get(_bandeja(c.fresnos)).text
    assert "1 bulto en menos" in texto(elemento(de_fresnos, f"#ajuste-{ajeno.pk}"))
    assert elementos(de_fresnos, f"#ajuste-{ajuste.pk}") == []
    assert elementos(de_fresnos, "[data-almacen]") == []


# ───── Basta el permiso en una ─────


def test_ana_sin_rol_en_etapa_2_cuenta_y_envia_lo_de_las_dos(client, c):
    conteo = conteos.crear(c.ana, c.etapa_1.obra, todos=True)
    client.force_login(c.ana)

    _capturar(client, conteo, {CEMENTO: "118", ARENA: "16"})

    conteo.refresh_from_db()
    assert conteo.estado == EstadoDeConteo.POR_AUTORIZAR
    pagina = client.get(_conteo(conteo)).text
    assert texto(elemento(pagina, "#diferencias")) == "1 diferencia contra lo registrado al contar"
    cemento = conteo.renglones.get(insumo__clave=CEMENTO).insumo_id
    arena = conteo.renglones.get(insumo__clave=ARENA).insumo_id
    assert "En menos 2 bulto" in texto(elemento(pagina, f"#insumo-{cemento}"))
    assert "Sin diferencia" in texto(elemento(pagina, f"#insumo-{arena}"))


def test_rosa_lo_autoriza_desde_etapa_2_y_las_dos_obras_leen_118_a_205(client, c):
    conteo = _enviado(c)
    client.force_login(c.rosa)

    pagina = client.get(_conteo(conteo))
    assert "Autorizar el conteo completo" in texto(elemento(pagina.text, "[data-autorizacion]"))
    autorizar = etiqueta(pagina.text, "[data-autorizar-conteo]")
    url = f"{reverse('almacen:autorizar_conteo', args=[conteo.pk])}?obra={c.etapa_2.obra.pk}"
    assert f'action="{url}"' in autorizar
    respuesta = client.post(url)

    assert respuesta.url == _conteo(conteo, c.etapa_2)
    for etapa in (c.etapa_1, c.etapa_2):
        cemento = etapa.insumo(CEMENTO)
        assert libro.existencia(cemento) == D("118")
        assert libro.costo_promedio(cemento) == D("205")


def test_quien_solicita_ajustes_solo_en_los_fresnos_no_entra_al_conteo(client, c):
    conteo = conteos.crear(c.ana, c.etapa_1.obra, todos=True)
    suyo = conteos.crear(c.ana, c.fresnos.obra)
    pedro = c.con("pedro", c.fresnos, Accion.SOLICITAR_AJUSTES)
    client.force_login(pedro)

    # Pedirlo desde su obra, que es de otro almacén, no se la abre.
    for url in (_conteo(conteo), _conteo(conteo, c.fresnos), _conteo(conteo, c.etapa_1)):
        assert client.get(url).status_code == 403
        assert client.post(url, {"accion": "guardar"}).status_code == 403
    for nombre in ("autorizar_conteo", "rechazar_conteo", "descartar_conteo"):
        assert client.post(reverse(f"almacen:{nombre}", args=[conteo.pk])).status_code == 403
    agregar = reverse("almacen:agregar_al_conteo", args=[conteo.pk])
    assert client.get(agregar).status_code == 403
    assert client.get(_conteo(suyo)).status_code == 200


def test_quien_solo_ve_ajustes_en_una_obra_y_los_solicita_en_otra_captura(client, c):
    """El permiso de capturar es en alguna obra; la obra desde la que mira puede ser otra."""
    conteo = conteos.crear(c.ana, c.etapa_1.obra, todos=True)
    lola = c.con("lola", c.etapa_1, Accion.VER_AJUSTES)
    client.force_login(lola)
    assert elementos(client.get(_conteo(conteo)).text, "#captura-del-conteo") == []
    con_rol(c.admin, lola, c.etapa_2.obra, Accion.SOLICITAR_AJUSTES)

    assert elementos(client.get(_conteo(conteo)).text, "#captura-del-conteo") != []
    _capturar(client, conteo, {CEMENTO: "119"}, accion="guardar")

    assert conteo.renglones.get(insumo__clave=CEMENTO).contado == D("119")


# ───── La obra desde la que se mira ─────


@pytest.mark.parametrize(
    ("quien", "pedida", "sale"),
    [
        ("raul", None, "Cumbres Etapa 1"),  # en la que se abrió
        ("raul", "etapa_2", "Cumbres Etapa 2"),
        ("raul", "fresnos", "Cumbres Etapa 1"),  # no es del almacén
        ("rosa", None, "Cumbres Etapa 2"),  # en Etapa 1 no puede
        ("rosa", "etapa_1", "Cumbres Etapa 2"),
    ],
)
def test_el_conteo_se_mira_desde_una_obra_donde_puede(client, c, quien, pedida, sale):
    conteo = _enviado(c)
    client.force_login(getattr(c, quien))
    # La que quedó de la visita anterior no manda.
    con_rol(c.admin, getattr(c, quien), c.fresnos.obra, Accion.VER_AJUSTES)
    client.get(_bandeja(c.fresnos))

    pagina = client.get(_conteo(conteo, pedida and getattr(c, pedida))).text

    obra = c.etapa_1 if sale == "Cumbres Etapa 1" else c.etapa_2
    assert _del_menu(pagina) == sale
    migas = elemento(pagina, "[data-migas]")
    assert f'href="{reverse("obras:obra", args=[obra.obra.pk])}">{sale}<' in migas
    assert f'href="{_bandeja(obra)}"' in etiqueta(pagina, "[data-volver]")
    assert texto(elemento(pagina, "[data-almacen]")) == (
        "Almacén Cumbres: surte a Cumbres Etapa 1 y Cumbres Etapa 2"
    )


def test_capturar_agregar_y_descartar_siguen_en_la_obra_desde_la_que_se_mira(client, c):
    conteo = conteos.crear(c.ana, c.etapa_1.obra)
    tomas = c.con("tomas", c.etapa_2, Accion.SOLICITAR_AJUSTES)
    con_rol(c.admin, tomas, c.etapa_1.obra, Accion.SOLICITAR_AJUSTES)
    client.force_login(tomas)
    url = _conteo(conteo, c.etapa_2)
    agregar = reverse("almacen:agregar_al_conteo", args=[conteo.pk])

    respuesta = client.post(url, {"accion": "agregar"})
    assert respuesta.url == f"{agregar}?obra={c.etapa_2.obra.pk}"
    pagina = client.get(respuesta.url).text
    assert _del_menu(pagina) == "Cumbres Etapa 2"
    assert f'href="{url}"' in elemento(pagina, "[data-migas]")
    cemento = c.etapa_2.insumo(CEMENTO)
    respuesta = client.post(respuesta.url, {"insumo": cemento.pk})
    assert respuesta.url == f"{url}#insumo-{cemento.pk}"
    renglon = conteo.renglones.get()
    respuesta = client.post(url, {f"c-{renglon.pk}": "118", "accion": "guardar"})
    assert respuesta.url == url
    descartar = f"{reverse('almacen:descartar_conteo', args=[conteo.pk])}?obra={c.etapa_2.obra.pk}"
    assert f'action="{descartar}"' in elemento(client.get(url).text, "[data-descartar]")
    assert client.post(descartar).url == _bandeja(c.etapa_2)


def test_el_buscador_de_agregar_conserva_la_obra_desde_la_que_se_mira(client, c):
    conteo = conteos.crear(c.ana, c.etapa_1.obra)
    tomas = c.con("tomas", c.etapa_2, Accion.SOLICITAR_AJUSTES)
    client.force_login(tomas)
    agregar = reverse("almacen:agregar_al_conteo", args=[conteo.pk])

    pagina = client.get(agregar, {"q": "cemento"}).text

    cemento = c.etapa_2.insumo(CEMENTO)
    assert [f'value="{cemento.pk}"' in r for r in elementos(pagina, "[data-insumo]")] == [True]
    buscador = pagina[pagina.index('class="buscador"') :].split("</form>")[0]
    assert f'name="obra" value="{c.etapa_2.obra.pk}"' in buscador


def test_en_una_obra_que_no_comparte_ninguna_liga_lleva_obra(client, c):
    conteo = conteos.crear(c.ana, c.fresnos.obra)
    client.force_login(c.fresnos.almacenista)

    assert _abrir(client, c.fresnos).url == _bandeja(c.fresnos)
    respuesta = client.get(_bandeja(c.fresnos), follow=True)
    assert mensajes(respuesta.text) == [
        "Ya hay un conteo físico abierto en la obra: termínalo o descártalo antes."
    ]
    for url in (
        _bandeja(c.fresnos),
        _conteo(conteo),
        reverse("almacen:agregar_al_conteo", args=[conteo.pk]),
    ):
        assert "?obra=" not in elemento(client.get(url).text, "#contenido")
    assert texto(elemento(client.get(_conteo(conteo)).text, "[data-almacen]")) == (
        "Almacén de Los Fresnos"
    )


# ───── Ningún autor autoriza lo suyo, tampoco con permiso de otra obra ─────


def test_ana_con_permiso_de_autorizar_en_etapa_2_no_autoriza_el_conteo_que_lleno(client, c):
    conteo = _enviado(c)
    con_rol(c.admin, c.ana, c.etapa_2.obra, Accion.AUTORIZAR_AJUSTES)
    client.force_login(c.ana)
    autorizar = reverse("almacen:autorizar_conteo", args=[conteo.pk])

    for desde in (None, c.etapa_2):
        pagina = client.get(_conteo(conteo, desde)).text
        assert elementos(pagina, "[data-autorizacion]") == []
        assert "No puedes autorizarlo" in texto(elemento(pagina, "[data-es-su-autor]"))
    assert client.post(autorizar).status_code == 403
    assert not conteos.le_toca_autorizar(c.ana, conteo)
    assert conteos.le_toca_autorizar(c.rosa, conteo)
    client.force_login(c.rosa)
    assert elementos(client.get(_conteo(conteo)).text, "[data-es-su-autor]") == []
    assert client.post(autorizar).status_code == 302
    conteo.refresh_from_db()
    assert (conteo.estado, conteo.resuelto_por) == (EstadoDeConteo.AUTORIZADO, c.rosa)


@pytest.mark.parametrize(("donde", "autoriza"), [("etapa_2", True), ("fresnos", False)])
def test_quien_lleno_un_renglon_lo_autoriza_solo_con_direccion_en_una_obra_del_almacen(
    client, c, donde, autoriza
):
    dora = c.con("dora", c.etapa_1, Accion.SOLICITAR_AJUSTES, Accion.AUTORIZAR_AJUSTES)
    asignar(dora, "direccion", getattr(c, donde).obra)
    conteo = conteos.crear(c.ana, c.etapa_1.obra, todos=True)
    conteos.contar(dora, conteo.renglones.get(insumo__clave=CEMENTO), D("118"))
    conteos.contar(c.ana, conteo.renglones.get(insumo__clave=ARENA), D("16"))
    conteos.terminar(c.ana, conteo)
    client.force_login(dora)

    pagina = client.get(_conteo(conteo)).text
    respuesta = client.post(reverse("almacen:autorizar_conteo", args=[conteo.pk]))

    assert bool(elementos(pagina, "[data-autorizacion]")) == autoriza
    assert bool(elementos(pagina, "[data-es-su-autor]")) != autoriza
    assert respuesta.status_code == (302 if autoriza else 403)
    assert libro.existencia(c.etapa_1.insumo(CEMENTO)) == D("118" if autoriza else "120")


@pytest.mark.parametrize(("donde", "autoriza"), [("etapa_2", True), ("fresnos", False)])
def test_quien_solicito_un_ajuste_lo_autoriza_solo_con_direccion_en_una_obra_del_almacen(
    client, c, donde, autoriza
):
    dora = c.con("dora", c.etapa_1, Accion.SOLICITAR_AJUSTES, Accion.AUTORIZAR_AJUSTES)
    asignar(dora, "direccion", getattr(c, donde).obra)
    suyo = _pide(dora, c.etapa_1.insumo(CEMENTO))
    ajeno = _pide(c.ana, c.etapa_1.insumo(ARENA), "1")
    client.force_login(dora)

    pagina = client.get(_bandeja(c.etapa_1)).text

    def boton(ajuste) -> bool:
        return f'form="autorizar-{ajuste.pk}"' in elemento(pagina, f"#ajuste-{ajuste.pk}")

    assert (boton(suyo), boton(ajeno)) == (autoriza, True)
    respuesta = client.post(reverse("almacen:autorizar_ajuste", args=[suyo.pk]))
    assert respuesta.status_code == (302 if autoriza else 403)
    if not autoriza:
        with pytest.raises(ajustes.AjusteRechazado):
            ajustes.autorizar(dora, suyo)


def test_rosa_resuelve_desde_etapa_2_el_ajuste_que_pidio_ana_en_etapa_1(client, c):
    uno, otro = _pide(c.ana, c.etapa_1.insumo(CEMENTO)), _pide(c.ana, c.etapa_1.insumo(ARENA))
    client.force_login(c.rosa)
    pagina = client.get(_bandeja(c.etapa_2)).text
    desde = f"?obra={c.etapa_2.obra.pk}"
    autorizar = reverse("almacen:autorizar_ajuste", args=[uno.pk]) + desde
    rechazar = reverse("almacen:rechazar_ajuste", args=[otro.pk]) + desde

    assert f'action="{autorizar}"' in elemento(pagina, f"#ajuste-{uno.pk}")
    assert f'action="{rechazar}"' in elemento(pagina, f"#ajuste-{otro.pk}")
    assert client.post(autorizar).url == f"{_bandeja(c.etapa_2)}#ajuste-{uno.pk}"
    respuesta = client.post(rechazar, {"motivo": "Recuenta"})
    assert respuesta.url == f"{_bandeja(c.etapa_2)}#ajuste-{otro.pk}"

    uno.refresh_from_db()
    otro.refresh_from_db()
    assert (uno.estado, otro.estado) == (EstadoDeAjuste.AUTORIZADO, EstadoDeAjuste.RECHAZADO)
    assert libro.existencia(c.etapa_2.insumo(CEMENTO)) == D("118")


# ───── El historial dice el almacén ─────


def test_el_historial_dice_el_almacen_comun_y_no_la_obra_en_que_se_pidio(c):
    ajustes.autorizar(c.raul, _pide(c.ana, c.etapa_1.insumo(CEMENTO)))
    ajustes.rechazar(c.raul, _pide(c.ana, c.etapa_1.insumo(ARENA)), "Recuenta")
    conteos.rechazar(c.raul, _enviado(c, cemento="117"), "Recuenta")
    conteos.autorizar(c.raul, _enviado(c, cemento="117"))

    dicen = _historial_de(c.raul)

    donde = ["en el almacén Cumbres", "del almacén Cumbres"]
    assert [sum(d in dice for d in donde) for dice in dicen] == [1, 1, 1, 1]
    assert [donde[0] in dice for dice in dicen] == [True, True, False, False]
    assert not any("Cumbres Etapa" in dice for dice in dicen)


def test_el_historial_de_una_obra_que_no_comparte_dice_la_obra(c):
    con_rol(c.admin, c.raul, c.fresnos.obra, Accion.AUTORIZAR_AJUSTES)
    cemento = c.fresnos.entra(CEMENTO, "15", costo="190")
    ajustes.autorizar(c.raul, _pide(c.fresnos.almacenista, cemento, "1"))
    conteo = conteos.crear(c.fresnos.almacenista, c.fresnos.obra, todos=True)
    conteos.contar(c.fresnos.almacenista, conteo.renglones.get(), D("13"))
    conteos.terminar(c.fresnos.almacenista, conteo)
    conteos.autorizar(c.raul, conteo)

    del_ajuste, del_conteo = _historial_de(c.raul)

    assert "en Los Fresnos" in del_ajuste and "de Los Fresnos" in del_conteo
    assert "almacén" not in del_ajuste + del_conteo


def _historial_de(quien) -> list[str]:
    return list(
        Cambio.objects.filter(quien=quien).order_by("pk").values_list("descripcion", flat=True)
    )


# ───── Un aviso por persona ─────


def test_ana_envia_el_conteo_y_raul_y_rosa_reciben_un_aviso_cada_uno(c):
    # Control: quien autoriza en Los Fresnos no tiene nada que ver.
    ajena = c.con("ajena", c.fresnos, Accion.AUTORIZAR_AJUSTES)

    conteo = _enviado(c)

    dice = f"ana envió un {conteo} con 1 diferencia por autorizar."
    assert avisos_de(c.raul) == [(dice, _conteo(conteo))]
    assert avisos_de(c.rosa) == [(dice, _conteo(conteo, c.etapa_2))]
    assert avisos_de(ajena) == avisos_de(c.ana) == []


def test_ana_pide_un_ajuste_suelto_y_raul_y_rosa_reciben_un_aviso_cada_uno(c):
    ajuste = _pide(c.ana, c.etapa_1.insumo(CEMENTO))

    dice = f"ana solicitó un {ajuste} (merma)."
    assert avisos_de(c.raul) == [(dice, f"{_bandeja(c.etapa_1)}#ajuste-{ajuste.pk}")]
    assert avisos_de(c.rosa) == [(dice, f"{_bandeja(c.etapa_2)}#ajuste-{ajuste.pk}")]


def test_el_aviso_cuelga_de_la_obra_donde_puede_y_no_de_otra_donde_solo_lo_ve(c):
    con_rol(c.admin, c.rosa, c.etapa_1.obra, Accion.VER_AJUSTES)

    conteo = _enviado(c)

    assert [liga for _, liga in avisos_de(c.rosa)] == [_conteo(conteo, c.etapa_2)]


def test_lo_que_resuelve_rosa_desde_etapa_2_le_llega_a_ana_en_la_suya(c):
    conteo = _enviado(c)

    conteos.autorizar(c.rosa, conteo)

    assert avisos_de(c.ana) == [(f"rosa autorizó el {conteo}.", _conteo(conteo))]


def test_quien_pidio_y_perdio_su_rol_en_esa_obra_recibe_el_aviso_en_la_otra(c):
    ajuste = _pide(c.ana, c.etapa_1.insumo(CEMENTO))
    c.ana.asignaciones.all().delete()
    con_rol(c.admin, c.ana, c.etapa_2.obra, Accion.VER_AJUSTES)

    ajustes.rechazar(c.raul, ajuste, "Recuenta")

    assert avisos_de(c.ana) == [
        (f"raul rechazó tu {ajuste}: Recuenta", f"{_bandeja(c.etapa_2)}#ajuste-{ajuste.pk}")
    ]


def test_quien_puede_en_las_dos_recibe_el_aviso_en_la_obra_en_que_se_pidio(c):
    """Aunque no sea la primera por nombre."""
    ajuste = _pide(c.etapa_2.almacenista, c.etapa_2.insumo(CEMENTO))

    assert [liga for _, liga in avisos_de(c.raul)] == [f"{_bandeja(c.etapa_2)}#ajuste-{ajuste.pk}"]


def test_el_aviso_cuelga_de_la_obra_donde_abre_la_liga_y_no_de_otra_donde_solo_ve_el_almacen(c):
    ajuste = _pide(c.ana, c.etapa_1.insumo(CEMENTO))
    c.ana.asignaciones.all().delete()
    con_rol(c.admin, c.ana, c.etapa_1.obra, Accion.VER_ALMACEN)
    con_rol(c.admin, c.ana, c.etapa_2.obra, Accion.VER_AJUSTES)

    ajustes.rechazar(c.raul, ajuste, "Recuenta")

    assert [liga for _, liga in avisos_de(c.ana)] == [f"{_bandeja(c.etapa_2)}#ajuste-{ajuste.pk}"]


def test_quien_ya_no_ve_los_ajustes_en_ninguna_recibe_el_aviso_sin_liga_donde_tiene_un_rol(c):
    """En Etapa 1, donde lo pidió y ya no tiene rol, no lo vería."""
    ajuste = _pide(c.ana, c.etapa_1.insumo(CEMENTO))
    c.ana.asignaciones.all().delete()
    con_rol(c.admin, c.ana, c.etapa_2.obra, Accion.VER_ALMACEN)

    ajustes.rechazar(c.raul, ajuste, "Recuenta")

    assert avisos_de(c.ana) == [(f"raul rechazó tu {ajuste}: Recuenta", "")]
    assert AvisoRecibido.objects.get(usuario=c.ana).aviso.obra == c.etapa_2.obra


# ───── Un ajuste no es costo de ninguna obra ─────


def test_el_ajuste_en_menos_autorizado_no_cambia_el_consumo_de_ninguna(c):
    cabo = crear_usuario("cabo")
    for etapa, cuanto in ((c.etapa_1, "10"), (c.etapa_2, "7")):
        salidas.registrar(
            etapa.almacenista, etapa.insumo(CEMENTO), etapa.muros(1), D(cuanto), recibe=cabo
        )

    def consumos():
        return [sum(libro.consumo(e.obra).values()) for e in (c.etapa_1, c.etapa_2)]

    assert consumos() == [D("2050"), D("1435")]  # 10 y 7 bulto a $205.00
    suelto = _pide(c.ana, c.etapa_1.insumo(CEMENTO))
    ajustes.autorizar(c.rosa, suelto)

    assert libro.existencia(c.etapa_2.insumo(CEMENTO)) == D("101")  # sí salieron los 2
    assert consumos() == [D("2050"), D("1435")]
    conteos.autorizar(c.rosa, _enviado(c, cemento="99"))
    assert libro.existencia(c.etapa_2.insumo(CEMENTO)) == D("99")
    assert consumos() == [D("2050"), D("1435")]


# ───── Un insumo no tiene dos ajustes a la vez en el almacén ─────


def test_con_uno_de_cemento_por_autorizar_desde_etapa_1_otro_desde_etapa_2_se_rechaza(client, c):
    _pide(c.ana, c.etapa_1.insumo(CEMENTO))
    c.fresnos.entra(CEMENTO, "15", costo="190")
    tomas = c.con("tomas", None, Accion.SOLICITAR_AJUSTES)
    client.force_login(tomas)

    def pedir(insumo):
        url = reverse("almacen:solicitar_ajuste", args=[insumo.pk])
        return client.post(
            url, {"en_mas": "0", "cantidad": "3", "unidad": "", "motivo": "merma", "detalle": "x"}
        )

    rechazo = pedir(c.etapa_2.insumo(CEMENTO))
    assert "ya tiene un ajuste por autorizar" in texto(elemento(rechazo.text, "#contenido"))
    assert Ajuste.objects.count() == 1
    assert pedir(c.etapa_2.insumo(ARENA)).status_code == 302
    assert pedir(c.fresnos.insumo(CEMENTO)).status_code == 302  # el de otro almacén
    assert Ajuste.objects.count() == 3


def test_lo_que_esta_en_el_conteo_abierto_no_se_ajusta_suelto_desde_etapa_2(client, c):
    conteo = conteos.crear(c.ana, c.etapa_1.obra)
    conteos.agregar(c.ana, conteo, c.etapa_1.insumo(CEMENTO))
    c.fresnos.entra(CEMENTO, "15", costo="190")
    tomas = c.con("tomas", None, Accion.SOLICITAR_AJUSTES)
    cemento = c.etapa_2.insumo(CEMENTO)
    client.force_login(tomas)

    pagina = client.get(reverse("almacen:solicitar_ajuste", args=[cemento.pk])).text
    dice = f"{cemento.descripcion} está en el conteo físico abierto: corrígelo en el conteo."
    assert texto(elemento(pagina, "[data-en-un-conteo]")) == dice
    with pytest.raises(ajustes.AjusteRechazado) as rechazo:
        _pide(tomas, cemento)

    assert str(rechazo.value) == dice
    _pide(tomas, c.etapa_2.insumo(ARENA))  # no está en el conteo
    _pide(tomas, c.fresnos.insumo(CEMENTO))  # es de otro almacén


def test_no_se_cuenta_lo_que_tiene_un_ajuste_pedido_desde_la_otra_obra(c):
    _pide(c.etapa_2.almacenista, c.etapa_2.insumo(CEMENTO))
    conteo = conteos.crear(c.ana, c.etapa_1.obra, todos=True)

    with pytest.raises(ajustes.AjusteRechazado, match="ya tiene un ajuste por autorizar"):
        conteos.contar(c.ana, conteo.renglones.get(insumo__clave=CEMENTO), D("118"))
    conteos.contar(c.ana, conteo.renglones.get(insumo__clave=ARENA), D("15"))


# ───── Un renglón por clave ─────


def test_agregar_la_misma_clave_desde_la_otra_obra_devuelve_su_renglon(client, c):
    conteo = conteos.crear(c.ana, c.etapa_1.obra)
    del_primero = conteos.agregar(c.ana, conteo, c.etapa_1.insumo(CEMENTO))
    tomas = c.con("tomas", c.etapa_2, Accion.SOLICITAR_AJUSTES)
    client.force_login(tomas)
    agregar = reverse("almacen:agregar_al_conteo", args=[conteo.pk])

    # Ni se ofrece: se dice que ya está.
    pagina = client.get(agregar, {"q": "cemento"}).text
    assert elementos(pagina, "[data-insumo]") == []
    respuesta = client.post(agregar, {"insumo": c.etapa_2.insumo(CEMENTO).pk})

    assert respuesta.url == f"{_conteo(conteo, c.etapa_2)}#insumo-{c.etapa_1.insumo(CEMENTO).pk}"
    assert conteo.renglones.get() == del_primero
    client.post(agregar, {"insumo": c.etapa_2.insumo(ARENA).pk})
    # El que no estaba entra con el insumo de la obra desde la que se agrega.
    assert set(conteo.renglones.values_list("insumo", flat=True)) == {
        c.etapa_1.insumo(CEMENTO).pk,
        c.etapa_2.insumo(ARENA).pk,
    }


def test_no_se_agrega_el_insumo_de_una_obra_de_otro_almacen(client, c):
    conteo = conteos.crear(c.ana, c.etapa_1.obra)
    client.force_login(c.ana)
    agregar = reverse("almacen:agregar_al_conteo", args=[conteo.pk])

    assert client.post(agregar, {"insumo": c.fresnos.insumo(CEMENTO).pk}).status_code == 404
    with pytest.raises(conteos.ConteoRechazado):
        conteos.agregar(c.ana, conteo, c.fresnos.insumo(CEMENTO))
    assert _claves(conteo) == []
    client.post(agregar, {"insumo": c.etapa_2.insumo(CEMENTO).pk})
    # Aunque se mande el de Etapa 2: desde Etapa 1 lo representa el suyo.
    assert conteo.renglones.get().insumo == c.etapa_1.insumo(CEMENTO)


def test_una_clave_que_solo_tiene_etapa_1_se_cuenta_y_se_ajusta_desde_etapa_2(client, c):
    tabique = _insumo(c.etapa_1.obra, "MAT-TAB", "pza", "Tabique rojo")
    libro.registrar_entrada(
        tabique, Cantidad(D("500")), costo_unitario=D("4"), origen=c.etapa_1.obra, quien=c.ana
    )
    tomas = c.con("tomas", c.etapa_2, Accion.SOLICITAR_AJUSTES)
    client.force_login(tomas)
    elegir = client.get(reverse("almacen:nuevo_ajuste", args=[c.etapa_2.obra.pk])).text

    solicitar = f"{reverse('almacen:solicitar_ajuste', args=[tabique.pk])}?obra={c.etapa_2.obra.pk}"
    assert f'href="{solicitar}"' in elemento(elegir, f"[data-insumo={tabique.pk}]")
    pagina = client.get(solicitar).text
    assert _del_menu(pagina) == "Cumbres Etapa 2"
    datos = {"en_mas": "0", "cantidad": "6", "unidad": "", "motivo": "merma", "detalle": "x"}
    respuesta = client.post(solicitar, datos)
    ajuste = Ajuste.objects.get()
    assert respuesta.url == f"{_bandeja(c.etapa_2)}#ajuste-{ajuste.pk}"
    ajustes.rechazar(c.raul, ajuste, "Recuenta")

    conteo = conteos.crear(tomas, c.etapa_2.obra, todos=True)
    assert _claves(conteo) == [ARENA, CEMENTO, "MAT-TAB"]
    assert conteo.renglones.get(insumo__clave="MAT-TAB").insumo == tabique


def test_lo_que_nunca_ha_entrado_se_busca_una_vez_por_clave(client, c):
    """La cal que solo tiene Etapa 1 se ofrece en Etapa 2; la que tienen las dos, una vez y con el
    insumo de la obra desde la que se busca."""
    _insumo(c.etapa_1.obra, CAL, "ton", "Cal hidra")
    suya = _insumo(c.etapa_2.obra, CAL, "ton", "Cal hidra")
    yeso = _insumo(c.etapa_1.obra, "MAT-YES", "ton", "Yeso y cal hidra")
    _insumo(c.fresnos.obra, "MAT-CAF", "ton", "Cal hidra fina")
    client.force_login(c.con("tomas", None, Accion.SOLICITAR_AJUSTES))

    url = reverse("almacen:nuevo_ajuste", args=[c.etapa_2.obra.pk])
    renglones = elementos(client.get(url, {"q": "cal hidra"}).text, "[data-insumo]")

    assert [etiqueta(r, "[data-insumo]") for r in renglones] == [
        f'<tr data-insumo="{suya.pk}">',
        f'<tr data-insumo="{yeso.pk}">',
    ]


def test_la_clave_que_la_obra_no_tiene_se_ofrece_con_el_insumo_de_su_ultimo_movimiento(client, c):
    """Ni con el de pk menor ni dos veces: desde Etapa 3, que no tiene cemento."""
    nueva = _etapa_3(c)
    primero, ultimo = c.etapa_1.insumo(CEMENTO), c.etapa_2.insumo(CEMENTO)
    assert primero.pk < ultimo.pk  # el último movimiento es la entrada de Etapa 2
    client.force_login(c.con("tomas", None, Accion.SOLICITAR_AJUSTES))
    url = reverse("almacen:nuevo_ajuste", args=[nueva.pk])

    def ofrecidos() -> list[str]:
        renglones = elementos(client.get(url, {"q": "cemento"}).text, "[data-insumo]")
        return [etiqueta(r, "[data-insumo]") for r in renglones]

    assert ofrecidos() == [f'<tr data-insumo="{ultimo.pk}">']
    c.etapa_1.entra(CEMENTO, "1", costo="205")
    assert ofrecidos() == [f'<tr data-insumo="{primero.pk}">']


def test_en_una_obra_que_todavia_no_tiene_almacen_se_buscan_los_suyos(client, c):
    """La que dio de alta la versión anterior mientras se despliega (ADR 0038)."""
    cemento = c.fresnos.insumo(CEMENTO)
    ObraDelAlmacen.objects.filter(obra=c.fresnos.obra).delete()
    client.force_login(c.con("tomas", None, Accion.SOLICITAR_AJUSTES))

    url = reverse("almacen:nuevo_ajuste", args=[c.fresnos.obra.pk])
    renglones = elementos(client.get(url, {"q": "cemento"}).text, "[data-insumo]")

    assert [etiqueta(r, "[data-insumo]") for r in renglones] == [f'<tr data-insumo="{cemento.pk}">']


# ───── El costo de lo que nunca ha entrado ─────


@pytest.fixture
def cales(c):
    """La cal en Opus a $90.00 en Etapa 1 y a $95.00 en Etapa 2."""
    cales = {}
    for etapa, costo in ((c.etapa_1, "90"), (c.etapa_2, "95")):
        cal = _insumo(etapa.obra, CAL, "ton", "Cal hidra")
        cal.costo = D(costo)
        cal.save()
        cales[etapa.obra.pk] = cal
    return cales


@pytest.mark.parametrize(
    ("desde", "ya_hay", "importe"),
    [
        ("etapa_2", False, "950.00"),
        ("etapa_1", False, "900.00"),
        ("etapa_2", True, "800.00"),
        ("etapa_1", True, "800.00"),
    ],
)
def test_el_ajuste_en_mas_vale_lo_de_la_obra_desde_la_que_se_pide(
    client, c, cales, desde, ya_hay, importe
):
    if ya_hay:
        libro.registrar_entrada(
            cales[c.etapa_1.obra.pk],
            Cantidad(D("5")),
            costo_unitario=D("80"),
            origen=c.etapa_1.obra,
            quien=c.ana,
        )
    de = getattr(c, desde)
    tomas = c.con("tomas", None, Accion.SOLICITAR_AJUSTES, Accion.VER_COSTOS)
    client.force_login(tomas)
    # Con el insumo de la otra obra: manda la obra desde la que se pide.
    otra = c.etapa_1 if de is c.etapa_2 else c.etapa_2
    url = reverse("almacen:solicitar_ajuste", args=[cales[otra.obra.pk].pk])
    datos = {
        "en_mas": "1",
        "cantidad": "10",
        "unidad": "",
        "motivo": "error_de_captura",
        "detalle": "x",
    }
    client.post(f"{url}?obra={de.obra.pk}", datos)
    ajuste = Ajuste.objects.get()
    assert ajuste.insumo == cales[de.obra.pk]

    # Antes de autorizarlo ya lo dice, desde cualquiera de las dos.
    for mira in (c.etapa_1, c.etapa_2):
        renglon = elemento(client.get(_bandeja(mira)).text, f"#ajuste-{ajuste.pk}")
        assert f"Importe ${importe} sin IVA" in texto(renglon)
    ajustes.autorizar(c.rosa, ajuste)

    movimiento = libro.de_los_origenes([ajuste]).get()
    assert movimiento.cantidad * movimiento.costo_unitario == D(importe)


@pytest.mark.parametrize(
    ("quien", "obra", "importe"), [("ana", "etapa_1", "900.00"), ("tomas", "etapa_2", "950.00")]
)
def test_pedir_desde_una_obra_donde_no_los_solicita_se_queda_en_la_suya(
    client, c, cales, quien, obra, importe
):
    """Ana, que solo los solicita en Etapa 1, abre la liga con el `?obra=` de Etapa 2: ni la mira
    desde ahí ni le vale el costo de Etapa 2. Tomás, que los solicita en las dos, sí."""
    c.con("tomas", None, Accion.SOLICITAR_AJUSTES)
    client.force_login(get_user_model().objects.get(username=quien))
    url = reverse("almacen:solicitar_ajuste", args=[cales[c.etapa_1.obra.pk].pk])
    url += f"?obra={c.etapa_2.obra.pk}"
    su_obra = getattr(c, obra)

    assert _del_menu(client.get(url).text) == su_obra.obra.nombre
    datos = {"en_mas": "1", "cantidad": "10", "unidad": "", "motivo": "error_de_captura"}
    client.post(url, datos | {"detalle": "x"})

    ajuste = Ajuste.objects.get()
    assert ajuste.insumo == cales[su_obra.obra.pk]
    assert ajustes.importes([ajuste])[ajuste.pk] == D(importe)


# ───── Importes por permiso de costos ─────


@pytest.mark.parametrize("ve_costos_en", ["etapa_1", "etapa_2"])
def test_ve_los_importes_quien_ve_costos_en_alguna_obra_del_almacen(client, c, ve_costos_en):
    """En la que abrió el conteo (Etapa 1) o en la otra."""
    conteo = _enviado(c)
    con_costos = c.con("costos", getattr(c, ve_costos_en), Accion.VER_COSTOS)
    sin_costos = c.con("sin", c.fresnos, Accion.VER_COSTOS)  # en otro almacén no cuenta
    for quien in (con_costos, sin_costos):
        con_rol(c.admin, quien, c.etapa_2.obra, Accion.VER_AJUSTES)
    cemento = c.etapa_1.insumo(CEMENTO).pk

    client.force_login(con_costos)
    pagina = client.get(_conteo(conteo, c.etapa_2)).text
    neto = texto(elemento(pagina, "[data-importe-neto]"))
    assert neto.startswith(f"{MENOS}$410.00")
    assert "$410.00" in texto(elemento(pagina, f"#insumo-{cemento}"))
    client.force_login(sin_costos)
    pagina = client.get(_conteo(conteo, c.etapa_2)).text
    assert elementos(pagina, "[data-importe-neto]") == []
    renglon = texto(elemento(pagina, f"#insumo-{cemento}"))
    assert "En menos 2 bulto" in renglon and "$" not in renglon


def test_la_bandeja_da_los_importes_a_quien_ve_costos_en_alguna_obra_del_almacen(client, c):
    ajuste = _pide(c.ana, c.etapa_1.insumo(CEMENTO))
    con_costos = c.con("costos", c.etapa_1, Accion.VER_COSTOS)
    sin_costos = c.con("sin", c.fresnos, Accion.VER_COSTOS)  # en otro almacén no cuenta
    renglones = {}
    for quien in (con_costos, sin_costos):
        con_rol(c.admin, quien, c.etapa_2.obra, Accion.VER_AJUSTES)
        client.force_login(quien)
        pagina = client.get(_bandeja(c.etapa_2)).text
        renglones[quien] = texto(elemento(pagina, f"#ajuste-{ajuste.pk}"))

    assert "$410.00" in renglones[con_costos]
    assert "2 bulto en menos" in renglones[sin_costos] and "$" not in renglones[sin_costos]


# ───── Lo que otro cambió (spec #186), desde otra obra ─────


def test_lo_escrito_para_un_renglon_que_volvio_con_el_insumo_de_la_otra_obra_se_juzga(client, c):
    """Ana lo tiene abierto; otra persona lo quita y Tomás lo vuelve a agregar desde Etapa 2 y lo
    cuenta: lo de Ana no se guarda encima, y no sale como quitado."""
    conteo = conteos.crear(c.ana, c.etapa_1.obra)
    viejo = conteos.agregar(c.ana, conteo, c.etapa_1.insumo(CEMENTO))
    client.force_login(c.ana)
    pagina = client.get(_conteo(conteo)).text
    tenia = _valor_del_campo(pagina, f"tenia-{viejo.pk}")
    tomas = c.con("tomas", c.etapa_2, Accion.SOLICITAR_AJUSTES)
    pk = viejo.pk
    conteos.quitar(tomas, viejo)
    nuevo = conteos.agregar(tomas, conteo, c.etapa_2.insumo(CEMENTO))
    conteos.contar(tomas, nuevo, D("117"))

    respuesta = client.post(
        _conteo(conteo), {f"c-{pk}": "118", f"tenia-{pk}": tenia, "accion": "guardar"}
    )

    assert respuesta.status_code == 200
    renglon = elemento(respuesta.text, f"#insumo-{c.etapa_2.insumo(CEMENTO).pk}")
    assert "Cambió mientras capturabas" in texto(elemento(renglon, "[data-cambio]"))
    assert f'id="c-{nuevo.pk}" value="118"' in renglon
    assert conteo.renglones.get().contado == D("117")


@pytest.mark.parametrize("de", ["etapa_1", "etapa_2"])
def test_lo_escrito_para_un_renglon_que_otro_quito_dice_que_ya_no_esta(client, c, de):
    """También el que se agregó con el insumo de una obra que no es en la que se abrió."""
    conteo = conteos.crear(c.ana, c.etapa_1.obra)
    cemento = getattr(c, de).insumo(CEMENTO)
    renglon = conteos.agregar(c.ana, conteo, cemento)
    client.force_login(c.ana)
    tenia = _valor_del_campo(client.get(_conteo(conteo)).text, f"tenia-{renglon.pk}")
    pk = renglon.pk
    conteos.quitar(c.etapa_2.almacenista, renglon)

    respuesta = client.post(
        _conteo(conteo),
        {f"c-{pk}": "118", f"tenia-{pk}": tenia, "accion": "guardar"},
        follow=True,
    )

    assert f"{cemento.descripcion} ya no está en el conteo" in " ".join(mensajes(respuesta.text))
    assert _claves(conteo) == []


def _valor_del_campo(pagina: str, nombre: str) -> str:
    """El valor del campo oculto `nombre`."""
    return pagina.split(f'name="{nombre}" value="')[1].split('"')[0]


# ───── Lo que ya no se puede conectar ─────


def test_un_insumo_suyo_en_el_conteo_de_otra_obra_es_historia(c):
    ajenas = {c.etapa_1.obra.pk, c.etapa_2.obra.pk}
    nueva = _etapa_3(c)
    assert almacenes.con_historia([nueva.pk]) == set()
    conteo = conteos.crear(c.ana, c.etapa_1.obra)
    conteos.agregar(c.ana, conteo, c.etapa_1.insumo(CEMENTO))
    assert almacenes.con_historia([nueva.pk]) == set()  # el conteo es de otra y sin nada suyo

    conteos.agregar(c.ana, conteo, _insumo(nueva, "MAT-TAB", "pza"))

    assert almacenes.con_historia([nueva.pk, *ajenas]) == {nueva.pk, *ajenas}


def test_el_conteo_que_abrio_es_historia_aunque_solo_tenga_insumos_de_otra(c):
    """También ya cerrado: si se separara, quedaría en un almacén que no es el de su conteo."""
    nueva, otra = _etapa_3(c), crear_obra("Cumbres Etapa 4")
    compartir(c.etapa_1.obra, otra)
    tomas = c.con("tomas", None, Accion.SOLICITAR_AJUSTES)

    conteo = conteos.crear(tomas, nueva)
    conteos.contar(tomas, conteos.agregar(tomas, conteo, c.etapa_1.insumo(CEMENTO)), D("120"))
    conteos.terminar(tomas, conteo)

    assert conteo.estado == EstadoDeConteo.CERRADO
    assert set(conteo.renglones.values_list("insumo__obra", flat=True)) == {c.etapa_1.obra.pk}
    assert almacenes.con_historia([nueva.pk, otra.pk]) == {nueva.pk}


def _etapa_3(c):
    nueva = crear_obra("Cumbres Etapa 3")
    compartir(c.etapa_1.obra, nueva)
    return nueva


# ───── El inventario inicial (su reparto, en `compras` y `reportes`) ─────


def test_el_inventario_inicial_de_un_almacen_comun_se_abre_se_envia_y_se_autoriza(client, c):
    capataz = c.con("capataz", c.etapa_1, Accion.EDITAR_ALMACEN, Accion.VER_COSTOS)
    client.force_login(capataz)
    client.post(reverse("almacen:inventario_inicial", args=[c.etapa_1.obra.pk]))
    conteo = Conteo.objects.get()
    assert conteo.inicial and _claves(conteo) == [ARENA, CEMENTO]

    _capturar(client, conteo, {CEMENTO: "118", ARENA: "17"})
    assert client.get(_conteo(conteo)).status_code == 200
    client.force_login(c.rosa)
    client.post(reverse("almacen:autorizar_conteo", args=[conteo.pk]))

    conteo.refresh_from_db()
    assert conteo.estado == EstadoDeConteo.AUTORIZADO
    assert libro.existencia(c.etapa_2.insumo(ARENA)) == D("17")
    for etapa in (c.etapa_1, c.etapa_2):
        client.force_login(etapa.almacenista)
        pagina = client.get(reverse("almacen:existencias", args=[etapa.obra.pk]))
        assert "Inventario inicial del" in texto(elemento(pagina.text, "[data-inventario-hecho]"))


# ───── Cuántas consultas ─────


def test_la_bandeja_no_pregunta_por_cada_ajuste(client, c):
    client.force_login(c.rosa)

    def consultas() -> int:
        with CaptureQueriesContext(connection) as hechas:
            assert client.get(_bandeja(c.etapa_2)).status_code == 200
        return len(hechas)

    _pide(c.ana, c.etapa_1.insumo(CEMENTO))
    consultas()
    con_uno = consultas()
    _pide(c.ana, c.etapa_1.insumo(ARENA))
    for n in range(4):
        insumo = _insumo(c.etapa_1.obra, f"MAT-{n}", "pza")
        _pide(c.ana, insumo, en_mas=True)

    assert consultas() == con_uno
