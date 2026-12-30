"""Conteos y ajustes en un almacén que surte a varias obras (spec #210, ticket #215): son del
almacén y no de la obra, los mismos desde cualquiera de las que surte, y basta el permiso en una.

El mundo (`almacen.tests.cumbres`): «Cumbres» surte a Etapa 1 y Etapa 2, con 120 bulto de cemento a
$205.00 y 16 m3 de arena; «Los Fresnos», a otra. Ana solicita ajustes solo en Etapa 1; Raúl los
autoriza en las dos y Rosa, solo en Etapa 2. Los pendientes, en
`config/tests/test_pendientes_de_un_almacen_comun.py`."""

from decimal import Decimal as D

import pytest
from django.urls import reverse

from almacen import ajustes, almacenes, conteos, libro
from almacen.models import Ajuste, Conteo, EstadoDeAjuste, EstadoDeConteo
from almacen.tests.cumbres import Cumbres
from cuentas.acciones import Accion
from cuentas.tests.montos import muestra_monto
from obras.tests.utiles import asignar, avisos_de, crear_usuario
from tests.elementos import elemento, elementos, mensajes, texto

pytestmark = pytest.mark.django_db

MENOS = "\N{MINUS SIGN}"


@pytest.fixture
def m(client):
    return Cumbres(client)


def _bandeja(m, usuario, g) -> str:
    respuesta = m.abre(usuario, "ajustes", g.obra.pk)
    assert respuesta.status_code == 200
    return respuesta.text


def _lo_contado(m, usuario, conteo) -> str:
    return m.abre(usuario, "conteo", conteo.pk).text


def _mensajes(m, respuesta) -> str:
    return " ".join(m.client.get(respuesta.url).text.split())


def _hay(m) -> list[tuple]:
    """(existencia, costo promedio) del cemento, leído desde cada etapa."""
    return [
        (libro.existencias(g.obra)[cemento.pk], libro.costos_promedio(g.obra)[cemento.pk])
        for g in (m.uno, m.dos)
        for cemento in [g.insumo("MAT-CEM")]
    ]


# --- Un solo conteo por almacén --------------------------------------------------------------


def test_el_conteo_con_todo_trae_lo_que_haya_comprado_cualquiera(m):
    conteo = m.abre_conteo(m.ana, m.uno)

    assert sorted(conteo.renglones.values_list("insumo__clave", flat=True)) == [
        "MAT-ARE",
        "MAT-CEM",
    ]
    # Cada clave, con la ficha de la obra desde la que se abrió.
    assert {r.insumo.obra for r in conteo.renglones.all()} == {m.uno.obra}


def test_desde_la_otra_obra_se_ve_el_mismo_conteo_y_no_se_abre_otro(m):
    conteo = m.abre_conteo(m.ana, m.uno)
    beto = m.quien("beto", None, Accion.SOLICITAR_AJUSTES, en=[m.dos, m.fresnos])

    bandeja = _bandeja(m, beto, m.dos)
    otro = m.manda(beto, "nuevo_conteo", m.dos.obra.pk)

    assert reverse("almacen:conteo", args=[conteo.pk]) in bandeja
    assert reverse("almacen:nuevo_conteo", args=[m.dos.obra.pk]) not in bandeja
    assert "Ya hay un conteo físico abierto en el almacén Cumbres" in _mensajes(m, otro)
    assert Conteo.objects.get() == conteo
    # Control: el de otro almacén sí se abre.
    assert reverse("almacen:nuevo_conteo", args=[m.fresnos.obra.pk]) in _bandeja(m, beto, m.fresnos)
    assert m.abre_conteo(beto, m.fresnos, algunos="1") is not None


def test_el_conteo_resuelto_sale_en_los_anteriores_de_las_dos_y_no_en_los_de_otro_almacen(m):
    conteo = m.contado_por_ana()
    conteos.autorizar(m.raul, conteo)
    m.le_dan(m.raul, m.fresnos, Accion.VER_AJUSTES)

    for g, por in ((m.uno, ""), (m.dos, f"?obra={m.dos.obra.pk}")):
        liga = reverse("almacen:conteo", args=[conteo.pk]) + por
        fila = elemento(_bandeja(m, m.raul, g), f'[data-conteo="{conteo.pk}"]')
        assert f'href="{liga}"' in fila
    assert "data-conteo=" not in _bandeja(m, m.raul, m.fresnos)


def test_la_bandeja_y_el_conteo_dicen_de_que_almacen_son(m):
    conteo = m.abre_conteo(m.ana, m.uno)
    dice = "Almacén Cumbres: surte a Cumbres Etapa 1 y Cumbres Etapa 2"

    assert texto(elemento(_bandeja(m, m.rosa, m.dos), "[data-de-que-almacen]")) == dice
    assert texto(elemento(_lo_contado(m, m.rosa, conteo), "[data-de-que-almacen]")) == dice


# --- Basta el permiso en una ------------------------------------------------------------------


def test_ana_lo_cuenta_y_lo_envia_y_rosa_lo_autoriza_desde_la_otra_obra(m):
    conteo = m.contado_por_ana()

    assert conteo.estado == EstadoDeConteo.POR_AUTORIZAR
    (ajuste,) = conteo.ajustes.all()
    assert (ajuste.insumo.clave, ajuste.en_mas, ajuste.cantidad) == ("MAT-CEM", False, 2)
    assert _hay(m) == [(120, 205), (120, 205)]

    pagina = _lo_contado(m, m.rosa, conteo)
    assert "En menos 2 bulto" in texto(elemento(pagina, f"#insumo-{ajuste.insumo_id}"))
    assert "data-autorizar-conteo" in pagina
    respuesta = m.manda(m.rosa, "autorizar_conteo", conteo.pk)

    assert m.sigue(m.rosa, respuesta.url).status_code == 200
    assert _hay(m) == [(118, 205), (118, 205)]


def test_quien_solicita_en_la_otra_obra_sigue_el_conteo_que_abrio_ana(m):
    """Capturar, agregar y descartar, como abrirlo: basta una."""
    conteo = m.abre_conteo(m.ana, m.uno, algunos="1")
    beto = m.quien("beto", m.dos, Accion.SOLICITAR_AJUSTES)

    # Ofrece y acepta una sola vez cada clave, con la ficha de la obra que lo abrió.
    ofrece = m.abre(beto, "agregar_al_conteo", conteo.pk).text
    arena = m.uno.insumo("MAT-ARE")
    assert f'data-insumo="{arena.pk}"' in ofrece
    assert f'data-insumo="{m.dos.insumo("MAT-ARE").pk}"' not in ofrece
    # También con la ficha de su obra: es la misma clave.
    for ficha in (m.dos.insumo("MAT-ARE"), arena):
        agregada = m.manda(beto, "agregar_al_conteo", conteo.pk, insumo=ficha.pk)
        assert agregada.status_code == 302
        assert [r.insumo for r in conteo.renglones.all()] == [arena]

    m.cuenta(beto, conteo, accion="guardar", MAT_ARE="15")
    assert conteo.renglones.get().contado == 15
    assert m.manda(beto, "descartar_conteo", conteo.pk).status_code == 302
    assert not Conteo.objects.exists()


def test_quien_solicita_solo_en_otro_almacen_no_entra_al_conteo(m):
    conteo = m.abre_conteo(m.ana, m.uno)
    ajeno = m.quien("ajeno", m.fresnos, Accion.SOLICITAR_AJUSTES)

    assert m.abre(ajeno, "ajustes", m.fresnos.obra.pk).status_code == 200  # control
    assert m.abre(ajeno, "conteo", conteo.pk).status_code == 403
    assert m.abre(ajeno, "conteo", conteo.pk, obra=m.uno.obra.pk).status_code == 403
    assert m.manda(ajeno, "conteo", conteo.pk, accion="terminar").status_code == 403
    assert m.manda(ajeno, "descartar_conteo", conteo.pk).status_code == 403
    assert m.abre(ajeno, "agregar_al_conteo", conteo.pk).status_code == 403


def test_no_se_agrega_al_conteo_un_insumo_de_otro_almacen(m):
    conteo = m.abre_conteo(m.ana, m.uno, algunos="1")

    respuesta = m.manda(
        m.ana, "agregar_al_conteo", conteo.pk, insumo=m.fresnos.insumo("MAT-CEM").pk
    )

    assert respuesta.status_code == 404
    with pytest.raises(conteos.ConteoRechazado, match="no es del almacén del conteo"):
        conteos.agregar(m.ana, conteo, m.fresnos.insumo("MAT-CEM"))
    assert not conteo.renglones.exists()


def test_la_misma_clave_con_la_ficha_de_cualquier_obra_es_el_mismo_renglon_y_el_mismo_ajuste(m):
    """El dominio, sin la pantalla: a la clave la representa la ficha de la obra desde la que se
    abrió el conteo o se pide el ajuste."""
    conteo = m.abre_conteo(m.ana, m.uno, algunos="1")
    renglon = conteos.agregar(m.ana, conteo, m.dos.insumo("MAT-ARE"))
    assert renglon.insumo == m.uno.insumo("MAT-ARE")
    assert conteos.agregar(m.ana, conteo, m.dos.insumo("MAT-ARE")) == renglon

    datos = {"en_mas": False, "motivo": "merma"}
    ajuste = ajustes.solicitar(m.ana, m.uno.insumo("MAT-CEM"), D("2"), obra=m.dos.obra, **datos)
    assert ajuste.insumo == m.dos.insumo("MAT-CEM")
    with pytest.raises(ajustes.AjusteRechazado, match="no es del almacén de Los Fresnos"):
        ajustes.solicitar(m.ana, m.uno.insumo("MAT-CEM"), D("2"), obra=m.fresnos.obra, **datos)


# --- Nadie autoriza lo suyo ---------------------------------------------------------------------


def test_ana_no_autoriza_el_conteo_que_lleno_con_el_permiso_de_la_otra_obra(m):
    conteo = m.contado_por_ana()
    m.le_dan(m.ana, m.dos, Accion.AUTORIZAR_AJUSTES)

    pagina = _lo_contado(m, m.ana, conteo)

    assert "data-autorizar-conteo" not in pagina
    assert "No puedes autorizarlo" in elemento(pagina, "[data-es-su-autor]")
    assert m.manda(m.ana, "autorizar_conteo", conteo.pk).status_code == 403
    assert m.manda(m.ana, "rechazar_conteo", conteo.pk, motivo="No").status_code == 403
    assert _hay(m) == [(120, 205), (120, 205)]


@pytest.mark.parametrize("donde, autoriza", [("dos", True), ("fresnos", False)])
def test_direccion_en_una_de_sus_obras_si_autoriza_lo_que_lleno(m, donde, autoriza):
    conteo = m.abre_conteo(m.ana, m.uno)
    diana = m.quien("diana", m.uno, Accion.SOLICITAR_AJUSTES)
    m.cuenta(diana, conteo, accion="guardar", MAT_ARE="16")
    m.cuenta(m.ana, conteo, MAT_CEM="118")
    m.le_dan(diana, m.uno, Accion.AUTORIZAR_AJUSTES)
    asignar(diana, "direccion", getattr(m, donde).obra)

    assert ("data-autorizar-conteo" in _lo_contado(m, diana, conteo)) == autoriza
    respuesta = m.manda(diana, "autorizar_conteo", conteo.pk)

    assert respuesta.status_code == (302 if autoriza else 403)
    assert _hay(m)[0][0] == (118 if autoriza else 120)


def test_el_ajuste_suelto_sigue_la_misma_regla_del_autor(m):
    cemento = m.uno.insumo("MAT-CEM")
    m.solicita(m.ana, cemento, m.uno)
    ajuste = Ajuste.objects.get()
    m.le_dan(m.ana, m.dos, Accion.AUTORIZAR_AJUSTES)
    autorizar = reverse("almacen:autorizar_ajuste", args=[ajuste.pk])

    for g in (m.uno, m.dos):
        assert autorizar not in _bandeja(m, m.ana, g)
    assert m.manda(m.ana, "autorizar_ajuste", ajuste.pk).status_code == 403
    assert autorizar in elemento(_bandeja(m, m.rosa, m.dos), f"#ajuste-{ajuste.pk}")
    ajuste.refresh_from_db()
    assert ajuste.estado == EstadoDeAjuste.POR_AUTORIZAR

    asignar(m.ana, "direccion", m.dos.obra)
    assert m.manda(m.ana, "autorizar_ajuste", ajuste.pk).status_code == 302
    assert _hay(m) == [(118, 205), (118, 205)]


# --- El aviso, una vez y por una obra suya -----------------------------------------------------


def test_el_aviso_del_conteo_llega_una_vez_a_cada_quien_y_su_liga_le_abre(m):
    conteo = m.contado_por_ana()

    for quien in (m.raul, m.rosa):
        ((dice, liga),) = avisos_de(quien)
        assert dice == f"ana envió un {conteo} con 1 diferencia por autorizar."
        assert m.sigue(quien, liga).status_code == 200
    assert avisos_de(m.ana) == []

    conteos.autorizar(m.rosa, conteo)
    ((dice, liga),) = avisos_de(m.ana)
    assert dice == f"rosa autorizó el {conteo}."
    assert m.sigue(m.ana, liga).status_code == 200


def test_el_aviso_del_ajuste_suelto_y_el_regreso_van_por_una_obra_de_cada_quien(m):
    m.solicita(m.ana, m.uno.insumo("MAT-CEM"), m.uno)
    ajuste = Ajuste.objects.get()

    for quien, su_obra in ((m.raul, m.uno), (m.rosa, m.dos)):
        ((_, liga),) = avisos_de(quien)
        bandeja = reverse("almacen:ajustes", args=[su_obra.obra.pk])
        assert liga == f"{bandeja}#ajuste-{ajuste.pk}"
        assert m.sigue(quien, liga).status_code == 200

    respuesta = m.manda(m.rosa, "autorizar_ajuste", ajuste.pk)

    # Rosa regresa a la de Etapa 2, la única que abre; a Ana le avisan por la suya.
    de_la_dos = reverse("almacen:ajustes", args=[m.dos.obra.pk])
    assert respuesta.url == f"{de_la_dos}#ajuste-{ajuste.pk}"
    ((dice, liga),) = avisos_de(m.ana)
    assert dice.startswith("rosa autorizó tu ajuste en menos de 2 bulto")
    assert m.sigue(m.ana, liga).status_code == 200


@pytest.mark.parametrize("como, extra", [("autoriz", {}), ("rechaz", {"motivo": "Recuenta"})])
@pytest.mark.parametrize("que", ["ajuste", "conteo"])
def test_lo_resuelto_se_le_avisa_a_quien_lo_pidio_desde_la_otra_obra(m, tabique, que, como, extra):
    """Beto solo tiene Etapa 2; la ficha del tabique y el conteo son de Etapa 1. Ana, que solo tiene
    Etapa 1, no lo pidió ni lo envió: a ella no se le avisa."""
    beto = m.quien("beto", m.dos, Accion.SOLICITAR_AJUSTES)
    if que == "ajuste":
        m.solicita(beto, tabique, m.dos)
        suyo = Ajuste.objects.get()
        assert suyo.insumo.obra == m.uno.obra
    else:
        suyo = m.abre_conteo(m.ana, m.uno)
        m.cuenta(beto, suyo, MAT_CEM="118", MAT_ARE="16", MAT_TAB="500")
        assert (suyo.obra, suyo.enviado_por) == (m.uno.obra, beto)
    assert avisos_de(beto) == []

    m.manda(m.raul, f"{como}ar_{que}", suyo.pk, **extra)

    ((dice, liga),) = avisos_de(beto)
    assert dice.startswith(f"raul {como}ó {'tu' if que == 'ajuste' else 'el'} {suyo}")
    pagina = m.sigue(beto, liga)
    assert (pagina.status_code, pagina.context["obra"]) == (200, m.dos.obra)
    assert avisos_de(m.ana) == []


def test_se_regresa_a_la_bandeja_desde_la_que_se_resolvio(m):
    m.solicita(m.ana, m.uno.insumo("MAT-CEM"), m.uno)
    ajuste = Ajuste.objects.get()
    por = f"?obra={m.dos.obra.pk}"
    renglon = elemento(_bandeja(m, m.raul, m.dos), f"#ajuste-{ajuste.pk}")

    for accion in ("autorizar_ajuste", "rechazar_ajuste"):
        assert f'action="{reverse(f"almacen:{accion}", args=[ajuste.pk])}{por}"' in renglon
    respuesta = m.manda(m.raul, "rechazar_ajuste", ajuste.pk, por=por, motivo="Recuenta")

    assert respuesta.url.startswith(reverse("almacen:ajustes", args=[m.dos.obra.pk]))
    # Una que no es del almacén no cuenta: la primera suya.
    respuesta = m.manda(
        m.raul, "rechazar_ajuste", ajuste.pk, por=f"?obra={m.fresnos.obra.pk}", motivo="Recuenta"
    )
    assert respuesta.url.startswith(reverse("almacen:ajustes", args=[m.uno.obra.pk]))


def test_el_conteo_se_queda_en_la_obra_desde_la_que_se_abrio_la_pantalla(m):
    conteo = m.contado_por_ana()
    por = f"?obra={m.dos.obra.pk}"
    liga = reverse("almacen:conteo", args=[conteo.pk]) + por
    assert liga in _bandeja(m, m.raul, m.dos)

    pagina = m.sigue(m.raul, liga).text

    assert reverse("almacen:ajustes", args=[m.dos.obra.pk]) in elemento(pagina, "[data-volver]")
    assert reverse("almacen:autorizar_conteo", args=[conteo.pk]) + por in elemento(
        pagina, "[data-autorizar-conteo]"
    )
    assert m.manda(m.raul, "autorizar_conteo", conteo.pk, por=por).url == liga
    # Sin decir cuál, por la primera suya: Rosa solo tiene Etapa 2.
    de_rosa = _lo_contado(m, m.rosa, conteo)
    assert reverse("almacen:ajustes", args=[m.dos.obra.pk]) in elemento(de_rosa, "[data-volver]")


def test_al_agregar_un_insumo_al_conteo_se_sigue_en_la_obra_de_la_que_se_viene(m):
    """Beto captura en las dos: sin decir cuál, entraría por Etapa 1, la que abrió el conteo."""
    beto = m.quien("beto", None, Accion.SOLICITAR_AJUSTES, en=[m.uno, m.dos])
    conteo = m.abre_conteo(m.ana, m.uno, algunos="1")
    de_dos = f"?obra={m.dos.obra.pk}"
    agregar = reverse("almacen:agregar_al_conteo", args=[conteo.pk])

    assert m.manda(beto, "conteo", conteo.pk, por=de_dos, accion="agregar").url == agregar + de_dos
    buscador = elemento(m.sigue(beto, agregar + de_dos).text, "[data-buscador]")
    assert f'name="obra" value="{m.dos.obra.pk}"' in buscador
    # Control: por la que lo abrió, la dirección no la dice.
    de_uno = f"?obra={m.uno.obra.pk}"
    assert m.manda(beto, "conteo", conteo.pk, por=de_uno, accion="agregar").url == agregar


@pytest.mark.parametrize("con_insumos", [True, False], ids=["pregunta-antes", "vacio"])
def test_al_descartar_el_conteo_se_regresa_a_la_obra_de_la_que_se_viene(m, con_insumos):
    """Con insumos, el botón pregunta antes; sin ninguno, descarta: son dos formularios."""
    beto = m.quien("beto", None, Accion.SOLICITAR_AJUSTES, en=[m.uno, m.dos])
    conteo = m.abre_conteo(m.ana, m.uno, **({} if con_insumos else {"algunos": "1"}))
    assert conteo.renglones.exists() == con_insumos
    por = f"?obra={m.dos.obra.pk}"

    pagina = m.abre(beto, "conteo", conteo.pk, obra=m.dos.obra.pk).text

    descartar = reverse("almacen:descartar_conteo", args=[conteo.pk]) + por
    assert f'action="{descartar}"' in elemento(pagina, "[data-descartar]")
    respuesta = m.manda(beto, "descartar_conteo", conteo.pk, por=por)
    assert respuesta.url == reverse("almacen:ajustes", args=[m.dos.obra.pk])


# --- No es costo de ninguna obra -----------------------------------------------------------------


def test_el_ajuste_autorizado_no_cambia_el_consumo_de_ninguna_obra(m):
    for g, cuanto in ((m.uno, "3"), (m.dos, "5")):
        muros = g.muros(1)
        libro.registrar_salida(
            g.insumo("MAT-CEM"),
            libro.unidades.Cantidad(D(cuanto)),
            partida=muros,
            lote=muros.lote,
            origen=g.obra,
            quien=g.almacenista,
        )
    antes = [libro.consumo(g.obra) for g in (m.uno, m.dos)]
    assert [sum(consumo.values()) for consumo in antes] == [615, 1025]  # a $205.00

    conteo = m.abre_conteo(m.ana, m.uno)
    m.cuenta(m.ana, conteo, MAT_CEM="110", MAT_ARE="16")  # de 112
    conteos.autorizar(m.rosa, conteo)

    assert _hay(m) == [(110, 205), (110, 205)]
    assert [libro.consumo(g.obra) for g in (m.uno, m.dos)] == antes


# --- Un insumo, un ajuste a la vez ---


def test_un_insumo_no_tiene_dos_ajustes_por_autorizar_aunque_se_pidan_desde_dos_obras(m):
    beto = m.quien("beto", m.dos, Accion.SOLICITAR_AJUSTES)
    m.solicita(m.ana, m.uno.insumo("MAT-CEM"), m.uno)
    cemento = m.dos.insumo("MAT-CEM")
    cemento.descripcion = "Cemento CPC 30R"
    cemento.save()

    rechazado = m.solicita(beto, cemento, m.dos, cantidad="1")

    assert rechazado.status_code == 200
    # Lo nombra como la obra desde la que se pide, no como la del que espera («Cemento gris»).
    dice = "Cemento CPC 30R ya tiene un ajuste por autorizar"
    assert dice in texto(elemento(rechazado.text, "[data-captura]"))
    assert Ajuste.objects.count() == 1
    assert m.solicita(beto, m.dos.insumo("MAT-ARE"), m.dos).status_code == 302
    assert Ajuste.objects.count() == 2


def test_lo_que_esta_en_el_conteo_abierto_no_se_ajusta_suelto_desde_la_otra_obra(m):
    beto = m.quien("beto", None, Accion.SOLICITAR_AJUSTES, en=[m.dos, m.fresnos])
    conteo = m.abre_conteo(m.ana, m.uno, algunos="1")
    conteos.agregar(m.ana, conteo, m.uno.insumo("MAT-CEM"))
    cemento = m.dos.insumo("MAT-CEM")

    avisa = m.abre(beto, "solicitar_ajuste", cemento.pk).text
    rechazado = m.solicita(beto, cemento, m.dos)

    motivo = "está en el conteo físico abierto: corrígelo en el conteo"
    assert motivo in elemento(avisa, "[data-en-un-conteo]")
    assert motivo in texto(elemento(rechazado.text, "[data-captura]"))
    assert not Ajuste.objects.exists()
    # Controles: lo que no está en él, y la misma clave en otro almacén.
    assert m.solicita(beto, m.dos.insumo("MAT-ARE"), m.dos).status_code == 302
    en_fresnos = m.solicita(beto, m.fresnos.insumo("MAT-CEM"), m.fresnos, en_mas="1")
    assert en_fresnos.status_code == 302


def test_no_se_cuenta_lo_que_tiene_un_ajuste_pedido_desde_la_otra_obra(m):
    beto = m.quien("beto", m.dos, Accion.SOLICITAR_AJUSTES)
    m.solicita(beto, m.dos.insumo("MAT-CEM"), m.dos)
    conteo = m.abre_conteo(m.ana, m.uno)

    m.cuenta(m.ana, conteo, accion="guardar", MAT_CEM="118", MAT_ARE="16")

    contado = dict(conteo.renglones.values_list("insumo__clave", "contado"))
    assert contado == {"MAT-CEM": None, "MAT-ARE": 16}


# --- El costo de lo que nunca ha entrado ---


@pytest.mark.parametrize("ya_hay, valen", [(False, (900, 950)), (True, (800, 800))])
def test_el_ajuste_en_mas_usa_el_costo_de_la_obra_desde_la_que_se_pide(m, ya_hay, valen):
    cales = [
        m.insumo(m.uno, "MAT-CAL", "kg", "90", "Cal hidratada"),
        m.insumo(m.dos, "MAT-CAL", "kg", "95", "Cal hidratada"),
    ]
    if ya_hay:
        libro.registrar_entrada(
            cales[0],
            libro.unidades.Cantidad(D("4")),
            costo_unitario=D("80"),
            origen=m.uno.obra,
            quien=m.ana,
        )
    beto = m.quien("beto", None, Accion.SOLICITAR_AJUSTES, Accion.VER_COSTOS, en=[m.uno, m.dos])

    for g, vale in zip((m.uno, m.dos), valen, strict=True):
        # Con la ficha de Etapa 1 en la dirección: la obra la dice `?obra=`.
        assert m.solicita(beto, cales[0], g, cantidad="10", en_mas="1").status_code == 302
        ajuste = Ajuste.objects.get(estado=EstadoDeAjuste.POR_AUTORIZAR)
        renglon = texto(elemento(_bandeja(m, beto, g), f"#ajuste-{ajuste.pk}"))
        assert f"Importe ${vale}.00 sin IVA" in renglon
        m.manda(m.raul, "rechazar_ajuste", ajuste.pk, motivo="Recuenta")

    m.solicita(beto, cales[0], m.dos, cantidad="10", en_mas="1")
    ajuste = Ajuste.objects.get(estado=EstadoDeAjuste.POR_AUTORIZAR)
    m.manda(m.raul, "autorizar_ajuste", ajuste.pk)
    (movimiento,) = libro.del_origen(ajuste)
    assert movimiento.cantidad * movimiento.costo_unitario == valen[1]
    assert movimiento.obra is None


# --- Lo que solo está en el presupuesto de una ---


@pytest.fixture
def tabique(m):
    """500 pza a $7.00, con ficha solo en Etapa 1."""
    tabique = m.insumo(m.uno, "MAT-TAB", "pza", "6", "Tabique rojo")
    libro.registrar_entrada(
        tabique,
        libro.unidades.Cantidad(D("500")),
        costo_unitario=D("7"),
        origen=m.uno.obra,
        quien=m.ana,
    )
    return tabique


def test_se_ajusta_desde_la_obra_que_no_lo_tiene_con_el_permiso_de_ella(m, tabique):
    beto = m.quien("beto", m.dos, Accion.SOLICITAR_AJUSTES)
    ofrece = m.abre(beto, "nuevo_ajuste", m.dos.obra.pk).text
    liga = reverse("almacen:solicitar_ajuste", args=[tabique.pk]) + f"?obra={m.dos.obra.pk}"
    assert liga in ofrece

    assert m.sigue(beto, liga).status_code == 200
    respuesta = m.solicita(beto, tabique, m.dos)

    ajuste = Ajuste.objects.get()
    assert ajuste.insumo == tabique  # no da de alta ninguna ficha
    assert respuesta.url.startswith(reverse("almacen:ajustes", args=[m.dos.obra.pk]))
    assert f"ajuste-{ajuste.pk}" in _bandeja(m, beto, m.dos)
    # El permiso es el de la obra de la dirección, que tiene que ser de ese almacén.
    assert m.abre(beto, "solicitar_ajuste", tabique.pk).status_code == 403
    assert m.abre(beto, "solicitar_ajuste", tabique.pk, obra=m.uno.obra.pk).status_code == 403
    m.le_dan(beto, m.fresnos, Accion.SOLICITAR_AJUSTES)
    assert m.abre(beto, "solicitar_ajuste", tabique.pk, obra=m.fresnos.obra.pk).status_code == 404
    assert m.abre(beto, "solicitar_ajuste", tabique.pk, obra="x").status_code == 404


def test_lo_ajeno_sin_existencia_no_se_ofrece_para_un_ajuste_suelto_y_si_para_contarlo(m, tabique):
    m.insumo(m.uno, "MAT-TEJ", "pza", "9", "Teja roja")
    beto = m.quien("beto", m.dos, Accion.SOLICITAR_AJUSTES)
    conteo = m.abre_conteo(beto, m.dos, algunos="1")

    def halla(vista, *args):
        pagina = m.abre(beto, vista, *args, q="roj").text
        return [texto(fila).split()[0] for fila in elementos(pagina, "[data-insumo]")]

    assert halla("nuevo_ajuste", m.dos.obra.pk) == ["Tabique"]
    assert halla("agregar_al_conteo", conteo.pk) == ["Tabique", "Teja"]


def test_el_conteo_abierto_desde_la_obra_que_no_lo_tiene_ensena_su_diferencia_y_su_importe(
    m, tabique
):
    beto = m.quien("beto", m.dos, Accion.SOLICITAR_AJUSTES, Accion.VER_COSTOS)
    conteo = m.abre_conteo(beto, m.dos)
    m.cuenta(beto, conteo, MAT_CEM="120", MAT_ARE="16", MAT_TAB="498")

    renglon = texto(elemento(_lo_contado(m, beto, conteo), f"#insumo-{tabique.pk}"))

    assert "En menos 2 pza" in renglon
    assert "$14.00 sin IVA" in renglon


def test_quien_quita_un_insumo_ajeno_a_la_obra_del_conteo_no_lo_pierde_de_vista(m, tabique):
    """El renglón que otra persona ya quitó se dice, también si su ficha es de otra obra."""
    beto = m.quien("beto", m.dos, Accion.SOLICITAR_AJUSTES)
    conteo = m.abre_conteo(beto, m.dos)
    renglon = conteo.renglones.get(insumo=tabique)
    campos = {f"tenia-{renglon.pk}": f"{tabique.pk}::", f"c-{renglon.pk}": "498"}
    conteos.quitar(beto, renglon)

    respuesta = m.manda(beto, "conteo", conteo.pk, accion="guardar", **campos)

    assert respuesta.status_code == 200
    (dice,) = mensajes(respuesta.text)
    assert dice.startswith("Tabique rojo ya no está en el conteo.")


# --- Los importes ---


def test_los_importes_los_ve_quien_ve_costos_en_alguna_de_las_obras(m):
    conteo = m.contado_por_ana()
    ve = m.quien("ve", None, Accion.VER_AJUSTES, en=[m.uno, m.dos])
    m.le_dan(ve, m.uno, Accion.VER_COSTOS)
    no_ve = m.quien("no_ve", m.dos, Accion.VER_AJUSTES)
    m.le_dan(no_ve, m.fresnos, Accion.VER_COSTOS)

    for g in (m.uno, m.dos):
        pagina = m.abre(ve, "conteo", conteo.pk, obra=g.obra.pk).text
        assert f"{MENOS}$410.00" in elemento(pagina, "[data-importe-neto]")
    sin_costos = m.abre(no_ve, "conteo", conteo.pk)
    cemento = elemento(sin_costos.text, f"#insumo-{m.uno.insumo('MAT-CEM').pk}")
    assert "En menos 2 bulto" in texto(cemento)
    assert "data-importe-neto" not in sin_costos.text
    assert not muestra_monto(sin_costos, D("410"))


def test_los_importes_de_la_bandeja_siguen_la_misma_regla(m):
    m.solicita(m.ana, m.uno.insumo("MAT-CEM"), m.uno)
    ve = m.quien("ve", m.dos, Accion.VER_AJUSTES)

    assert not muestra_monto(m.abre(ve, "ajustes", m.dos.obra.pk), D("410"))
    m.le_dan(ve, m.uno, Accion.VER_COSTOS)
    assert muestra_monto(m.abre(ve, "ajustes", m.dos.obra.pk), D("410"))


# --- El inventario inicial también ---


def test_el_inventario_inicial_es_uno_y_lo_captura_quien_edita_el_almacen_en_cualquiera(m):
    tomas = crear_usuario("tomas")
    asignar(tomas, "almacenista", m.dos.obra)

    conteo = conteos.crear_inventario_inicial(m.uno.almacenista, m.uno.obra)

    assert conteos.inventario_inicial(m.dos.obra) == conteo
    respuesta = m.manda(tomas, "inventario_inicial", m.dos.obra.pk)
    pagina = m.sigue(tomas, respuesta.url)
    assert "data-captura-del-conteo" in pagina.text
    existencias = reverse("almacen:existencias", args=[m.dos.obra.pk])
    assert existencias in elemento(pagina.text, "[data-volver]")


def test_la_base_no_deja_dos_conteos_abiertos_en_un_almacen(m):
    from django.db import IntegrityError, transaction

    m.abre_conteo(m.ana, m.uno)

    with pytest.raises(IntegrityError, match="un_conteo_abierto_por_almacen"), transaction.atomic():
        Conteo.objects.create(almacen=m.almacen, obra=m.dos.obra, creado_por=m.ana)
    Conteo.objects.create(
        almacen=almacenes.de(m.fresnos.obra), obra=m.fresnos.obra, creado_por=m.ana
    )
