"""Unidades de compra compartidas por clave (ADR 0019), en pantalla: el selector de la captura,
la página de unidades y lo ya capturado.

Arboleda y Fresnos tienen el mismo presupuesto (las mismas claves en las mismas unidades de
Opus); Mezquital también, pero su cemento está en kg en lugar de bulto.
"""

import re
from datetime import UTC, datetime
from decimal import Decimal as D

import pytest
from django.urls import reverse

import archivos
from almacen import libro, salidas, unidades
from almacen.unidades import Cantidad
from compras import cotizaciones, empresas, pedidos, proveedores, recepciones, requisiciones
from compras.cotizaciones import Precio
from compras.models import EstadoDePedido
from compras.tests.utiles import arboleda, tomar_la_unidad_del_archivo
from cuentas.acciones import Accion
from obras import avisos
from obras.asignaciones import quitar_rol
from obras.tests.utiles import (
    asignar,
    con_rol,
    crear_administrador,
    crear_usuario,
    enlaces_de_la_bandeja,
    nombrar,
)
from presupuesto.models import Insumo
from tests.elementos import elemento, elementos, texto

pytestmark = pytest.mark.django_db


@pytest.fixture
def g():
    return arboleda(obra="Arboleda")


@pytest.fixture
def fresnos():
    return arboleda(obra="Fresnos", sufijo="-f")


@pytest.fixture
def mezquital():
    m = arboleda(obra="Mezquital", sufijo="-m")
    Insumo.objects.filter(obra=m.obra, clave="MAT-CEM").update(unidad="kg")
    return m


def _paso_4(client, g, insumo) -> str:
    requisicion = requisiciones.crear(g.residente, g.obra)
    client.force_login(g.residente)
    url = reverse("compras:agregar", args=[requisicion.pk])
    return client.get(f"{url}?p={g.muros(1).pk}&insumo={insumo.pk}").text


def test_la_captura_ofrece_la_unidad_de_otra_obra_con_la_clave_y_la_unidad_de_opus(
    client, g, fresnos, mezquital
):
    unidades.definir(fresnos.compras, fresnos.insumo("MAT-CEM"), "kilo", D("0.02"))
    unidades.definir(mezquital.compras, mezquital.insumo("MAT-CEM"), "costal", D("50"))

    cemento = g.insumo("MAT-CEM")
    selector = elemento(_paso_4(client, g, cemento), f"#id_unidad-{cemento.pk}")
    assert "1 kilo = 0.02 bulto" in selector
    assert "costal" not in selector

    en_kilos = mezquital.insumo("MAT-CEM")
    selector = elemento(_paso_4(client, mezquital, en_kilos), f"#id_unidad-{en_kilos.pk}")
    assert "1 costal = 50 kg" in selector
    assert "kilo" not in selector


def test_el_almacenista_da_de_alta_en_la_pagina_de_unidades_y_quien_solo_ve_recibe_403(client, g):
    cemento = g.insumo("MAT-CEM")
    url = reverse("compras:unidades", args=[cemento.pk])
    almacenista = crear_usuario("almacenista")
    asignar(almacenista, "almacenista", g.obra)
    consulta = crear_usuario("consulta")
    con_rol(crear_administrador(), consulta, g.obra, Accion.VER_PEDIDOS)

    client.force_login(consulta)
    pagina = client.get(url)
    assert pagina.status_code == 200  # control: la abre
    assert "data-alta-de-unidad" not in pagina.text
    assert client.post(url, {"nombre": "caja", "factor": "2"}).status_code == 403
    assert unidades.de(cemento) == []

    client.force_login(almacenista)
    assert "Dar de alta" in elemento(client.get(url).text, "[data-alta-de-unidad]")
    respuesta = client.post(url, {"nombre": "caja", "factor": "2"})
    assert respuesta.status_code == 302
    (caja,) = unidades.de(cemento)
    assert (caja.nombre, caja.factor, caja.dada_de_alta_por, caja.obra) == (
        "caja",
        D("2"),
        almacenista,
        g.obra,
    )


def test_la_ruta_de_unidades_lleva_a_la_obra_solo_a_quien_la_ve(client, g):
    """El administrador abre la página sin rol en la obra: su ruta va a la lista de obras."""
    url = reverse("compras:unidades", args=[g.insumo("MAT-CEM").pk])

    def ruta(usuario):
        client.force_login(usuario)
        return elemento(client.get(url).text, "[data-migas]")

    a_la_obra = f'href="{reverse("obras:obra", args=[g.obra.pk])}">Arboleda</a>'
    a_la_lista = f'href="{reverse("obras:lista")}">Arboleda</a>'
    del_administrador, de_compras = ruta(crear_administrador()), ruta(g.compras)
    assert a_la_lista in del_administrador and a_la_obra not in del_administrador
    assert a_la_obra in de_compras and a_la_lista not in de_compras


def test_dar_de_alta_en_la_pagina_un_nombre_que_la_clave_ya_tiene_dice_que_ya_existe(
    client, g, fresnos
):
    unidades.definir(fresnos.compras, fresnos.insumo("MAT-CEM"), "PZA", D("0.0016666667"))
    cemento = g.insumo("MAT-CEM")
    url = reverse("compras:unidades", args=[cemento.pk])
    client.force_login(g.compras)

    respuesta = client.post(url, {"nombre": "pza.", "factor": "0.002"})

    assert respuesta.status_code == 200
    assert (
        "La unidad «PZA» ya existe para la clave MAT-CEM: 1 PZA = 0.0016666667 bulto."
        in elemento(respuesta.text, "[data-alta-de-unidad]")
    )
    assert [(u.nombre, u.factor) for u in unidades.de(cemento)] == [("PZA", D("0.0016666667"))]
    # Control: la misma pantalla sí da de alta un nombre que la clave no tiene.
    assert client.post(url, {"nombre": "caja", "factor": "2"}).status_code == 302
    assert [u.nombre for u in unidades.de(cemento)] == ["caja", "PZA"]


def test_lo_ya_enviado_se_sigue_viendo_en_su_unidad_con_su_equivalente_en_opus(client, g, fresnos):
    kilo = unidades.definir(fresnos.compras, fresnos.insumo("MAT-CEM"), "kilo", D("0.02"))
    requisicion = requisiciones.crear(g.residente, g.obra)
    (renglon,) = requisiciones.agregar(
        requisicion, [g.muros(1)], g.insumo("MAT-CEM"), D("75"), unidad=kilo
    )
    requisiciones.enviar(g.residente, requisicion)

    # Fresnos corrige el factor: lo ya enviado en Arboleda conserva el suyo.
    unidades.cambiar_factor(fresnos.compras, kilo, D("0.025"), obra=fresnos.obra)

    client.force_login(g.compras)
    en_su_lote = {"insumo": renglon.insumo_id, "lote": renglon.lote_id}
    detalle = client.get(reverse("compras:requisicion", args=[requisicion.pk]), en_su_lote).text
    fila = elemento(detalle, f"#renglon-{renglon.pk}")
    assert "75 kilo" in fila
    assert "= 1.5 bulto" in fila


def test_el_pedido_emitido_y_la_salida_se_siguen_viendo_en_su_unidad_con_su_equivalente_en_opus(
    client, g, fresnos
):
    kilo = unidades.definir(fresnos.compras, fresnos.insumo("MAT-CEM"), "kilo", D("0.02"))
    cemento = g.insumo("MAT-CEM")
    requisicion = requisiciones.crear(g.residente, g.obra)
    requisiciones.agregar(requisicion, [g.muros(1)], cemento, D("75"), unidad=kilo)
    requisiciones.enviar(g.residente, requisicion)
    cemex = proveedores.obtener_o_dar_de_alta(g.compras, "Cemex")
    cotizaciones.capturar(g.compras, g.obra, cemex, [Precio(cemento, D("4"), unidad=kilo)])
    g.obra.umbral_de_autorizacion = D("50000")
    g.obra.save()
    robledo = empresas.dar_de_alta(
        crear_administrador(), "Constructora Robledo", clave="CA", rfc="CAA010101AB1"
    )
    pedido = pedidos.crear(g.compras, g.obra, cemex, robledo, pedidos.propuesta(g.obra, cemex))
    assert pedido.estado == EstadoDePedido.EMITIDO
    almacenista = crear_usuario("almacenista")
    asignar(almacenista, "almacenista", g.obra)
    libro.registrar_entrada(
        cemento, Cantidad(D("10")), costo_unitario=D("190"), origen=g.obra, quien=almacenista
    )
    salida = salidas.registrar(
        almacenista, cemento, g.muros(1), D("50"), unidad=kilo, recibe="Don Chuy"
    )

    # Fresnos corrige el factor: lo ya emitido y lo que ya salió conservan el suyo.
    unidades.cambiar_factor(crear_administrador("admin-2"), kilo, D("0.025"), obra=fresnos.obra)

    client.force_login(g.compras)
    (renglon,) = pedido.renglones.all()
    # Su insumo del pedido tiene un solo renglón: una sola partida en su tabla de partidas.
    detalle = elemento(
        client.get(reverse("compras:pedido", args=[pedido.pk])).text,
        f"[data-detalle-del-insumo=r{renglon.renglon_de_requisicion_id}]",
    )
    fila = elemento(elemento(detalle, "[data-partidas]"), "[data-partida-del-insumo]")
    assert "75 kilo" in fila
    assert "= 1.5 bulto" in fila
    client.force_login(almacenista)
    salio = elemento(client.get(reverse("almacen:salida", args=[salida.pk])).text, "[data-salio]")
    assert "50 kilo" in salio
    assert "= 1 bulto" in salio


def test_la_pagina_es_de_la_clave_y_la_abre_quien_ve_el_almacen_en_otra_obra_que_la_comparte(
    client, g, fresnos, mezquital
):
    nombrar(fresnos.compras, "Ana Sofía", "Treviño Morales")
    kilo = unidades.definir(fresnos.compras, fresnos.insumo("MAT-CEM"), "kilo", D("0.02"))
    # De noche en UTC ya es el día siguiente: en la obra son las 23:30 del 15.
    kilo.cambios.update(cuando=datetime(2026, 10, 16, 5, 30, tzinfo=UTC))
    url = reverse("compras:unidades", args=[g.insumo("MAT-CEM").pk])
    admin = crear_administrador()
    en_fresnos = con_rol(admin, crear_usuario("almacen-f"), fresnos.obra, Accion.VER_ALMACEN)
    # En Mezquital el cemento va en kg: el kilo (contra bulto) no le aplica.
    en_mezquital = con_rol(admin, crear_usuario("almacen-m"), mezquital.obra, Accion.VER_ALMACEN)

    client.force_login(en_fresnos)
    pagina = client.get(url)
    assert pagina.status_code == 200
    fila = elemento(pagina.text, f"[data-unidad='{kilo.pk}']")
    assert "1 kilo = 0.02 bulto" in fila
    (cambio,) = elementos(fila, "[data-cambio]")
    assert "15 Oct 2026 23:30" in cambio
    # Quién, con su nombre como en el resto de la app, y desde qué obra.
    assert "· Ana Sofía Treviño Morales (compras-f) desde Fresnos:" in cambio
    assert "Dio de alta 1 kilo = 0.02 bulto." in cambio

    client.force_login(en_mezquital)
    assert client.get(url).status_code == 403
    client.force_login(crear_usuario("sin-rol"))
    assert client.get(url).status_code == 403


def test_quien_edita_pedidos_en_otra_obra_que_la_comparte_propone_y_sigue_valiendo_el_actual(
    client, g, fresnos
):
    kilo = unidades.definir(g.residente, g.insumo("MAT-CEM"), "kilo", D("0.02"))
    cemento = g.insumo("MAT-CEM")
    pagina = reverse("compras:unidades", args=[cemento.pk])
    proponer = reverse("compras:proponer_factor", args=[cemento.pk, kilo.pk])
    en_fresnos = con_rol(
        crear_administrador(), crear_usuario("pedidos-f"), fresnos.obra, Accion.EDITAR_PEDIDOS
    )
    nombrar(en_fresnos, "Mariana", "Quiñones Leal")

    # El residente edita requisiciones en Arboleda (y da de alta), pero no edita pedidos.
    client.force_login(g.residente)
    fila = elemento(client.get(pagina).text, f"[data-unidad='{kilo.pk}']")
    assert "1 kilo = 0.02 bulto" in fila  # control: la ve
    assert "data-proponer" not in fila
    assert (
        client.post(proponer, {"factor": "0.025", "motivo": "Bulto de 40 kg."}).status_code == 403
    )
    assert unidades.pendiente(kilo) is None

    client.force_login(en_fresnos)
    assert "data-proponer" in elemento(client.get(pagina).text, f"[data-unidad='{kilo.pk}']")
    client.post(proponer, {"factor": "0.025", "motivo": "Bulto de 40 kg."})
    respuesta = client.post(
        proponer, {"factor": "0.0222222222", "motivo": "El proveedor ya vende el bulto de 45 kg."}
    )

    assert respuesta.status_code == 302
    kilo.refresh_from_db()
    assert kilo.factor == D("0.02")
    fila = elemento(client.get(pagina).text, f"[data-unidad='{kilo.pk}']")
    (propuesta,) = elementos(fila, "[data-propuesta]")
    assert "1 kilo = 0.02 bulto" in propuesta  # el actual, que sigue valiendo
    assert "1 kilo = 0.0222222222 bulto" in propuesta
    assert "El proveedor ya vende el bulto de 45 kg." in propuesta
    # Quién la propuso, con su nombre, desde la obra donde edita pedidos (no la del insumo).
    assert "La propuso Mariana Quiñones Leal (pedidos-f) desde Fresnos," in propuesta
    assert "Bulto de 40 kg." not in propuesta  # la reemplazó


@pytest.fixture
def propuesta(g, fresnos):
    """El kilo del cemento (0.02 bulto), dado de alta en Arboleda, con una corrección a
    0.0222222222 que propuso compras desde Fresnos."""
    kilo = unidades.definir(g.residente, g.insumo("MAT-CEM"), "kilo", D("0.02"))
    return unidades.proponer(
        fresnos.compras, kilo, D("0.0222222222"), "Bulto de 45 kg.", obra=fresnos.obra
    )


def test_el_administrador_autoriza_y_quien_propuso_recibe_el_aviso_con_su_pagina(
    client, g, fresnos, propuesta
):
    kilo = propuesta.unidad
    cemento = g.insumo("MAT-CEM")
    pagina = reverse("compras:unidades", args=[cemento.pk])
    autorizar = reverse("compras:autorizar_correccion", args=[cemento.pk, propuesta.pk])
    rechazar = reverse("compras:rechazar_correccion", args=[cemento.pk, propuesta.pk])

    # El residente ve la propuesta, pero no propone otra: no edita pedidos.
    client.force_login(g.residente)
    fila = elemento(client.get(pagina).text, f"[data-unidad='{kilo.pk}']")
    assert "Bulto de 45 kg." in elemento(fila, "[data-propuesta]")  # control: la ve
    assert "data-proponer" not in fila

    # Compras de Arboleda edita pedidos: ve la propuesta, pero no la autoriza ni la rechaza.
    client.force_login(g.compras)
    pendiente = elemento(client.get(pagina).text, "[data-propuesta]")
    assert "Bulto de 45 kg." in pendiente  # control: la ve
    assert "data-autorizar" not in pendiente and "data-rechazar" not in pendiente
    assert client.post(autorizar).status_code == 403
    assert client.post(rechazar, {"motivo": "No."}).status_code == 403
    assert unidades.pendiente(kilo) == propuesta

    client.force_login(crear_administrador())
    pendiente = elemento(client.get(pagina).text, "[data-propuesta]")
    assert "data-autorizar" in pendiente and "data-rechazar" in pendiente
    assert client.post(autorizar).status_code == 302
    kilo.refresh_from_db()
    assert kilo.factor == D("0.0222222222")

    # El aviso lleva a la página en la obra desde la que propuso, que sí abre.
    (enlace,) = enlaces_de_la_bandeja(fresnos.compras)
    assert enlace == reverse("compras:unidades", args=[fresnos.insumo("MAT-CEM").pk])
    client.force_login(fresnos.compras)
    fila = elemento(client.get(enlace).text, f"[data-unidad='{kilo.pk}']")
    assert "1 kilo = 0.0222222222 bulto" in fila
    assert "data-propuesta" not in fila


@pytest.mark.parametrize("resolver", ["autorizar_correccion", "rechazar_correccion"])
def test_quien_propuso_y_ya_no_abre_la_pagina_recibe_el_aviso_sin_liga(
    client, g, fresnos, resolver
):
    admin = crear_administrador()
    cemento = g.insumo("MAT-CEM")
    kilo = unidades.definir(g.residente, cemento, "kilo", D("0.02"))
    costal = unidades.definir(g.residente, cemento, "costal", D("0.5"))
    pedidos_f = con_rol(admin, crear_usuario("pedidos-f"), fresnos.obra, Accion.EDITAR_PEDIDOS)
    con_rol(admin, pedidos_f, fresnos.obra, Accion.VER_PAGOS)
    del_kilo = unidades.proponer(pedidos_f, kilo, D("0.025"), "Bulto de 40 kg.", obra=fresnos.obra)
    del_costal = unidades.proponer(
        fresnos.compras, costal, D("0.45"), "Costal de 22.5 kg.", obra=fresnos.obra
    )
    # Ya no edita pedidos en Fresnos: le quedan los pagos, que no abren la página de unidades.
    quitar_rol(admin, pedidos_f.asignaciones.get(rol__permisos=[str(Accion.EDITAR_PEDIDOS)]))

    client.force_login(admin)
    for correccion in (del_kilo, del_costal):
        url = reverse(f"compras:{resolver}", args=[cemento.pk, correccion.pk])
        assert client.post(url, {"motivo": "No."}).status_code == 302

    assert enlaces_de_la_bandeja(pedidos_f) == [""]
    # Control: compras de Fresnos sí abre la página, y la recibe con su liga.
    pagina = reverse("compras:unidades", args=[fresnos.insumo("MAT-CEM").pk])
    assert enlaces_de_la_bandeja(fresnos.compras) == [pagina]


def test_el_administrador_rechaza_con_motivo_desde_la_pagina(client, g, fresnos, propuesta):
    kilo = propuesta.unidad
    cemento = g.insumo("MAT-CEM")
    rechazar = reverse("compras:rechazar_correccion", args=[cemento.pk, propuesta.pk])
    client.force_login(crear_administrador())

    client.post(rechazar, {"motivo": "  "})
    assert unidades.pendiente(kilo) == propuesta  # sin motivo, no
    client.post(rechazar, {"motivo": "El de 45 kg es otra clave."})

    assert unidades.pendiente(kilo) is None
    kilo.refresh_from_db()
    assert kilo.factor == D("0.02")
    pagina = client.get(reverse("compras:unidades", args=[cemento.pk])).text
    ultimo, *_ = elementos(elemento(pagina, f"[data-unidad='{kilo.pk}']"), "[data-cambio]")
    assert "admin desde Arboleda" in ultimo
    assert "Rechazó cambiar 1 kilo de 0.02 a 0.0222222222 bulto" in ultimo
    (aviso,) = avisos.bandeja(fresnos.compras)
    assert aviso.aviso.texto.endswith("El de 45 kg es otra clave.")


def test_el_motivo_mas_largo_queda_entero_en_el_historial_de_la_unidad(client, g, fresnos):
    """Los 500 caracteres que ofrece la pantalla, al proponer y al rechazar: el historial los
    guarda dentro de una frase más larga."""
    cemento = g.insumo("MAT-CEM")
    kilo = unidades.definir(g.residente, cemento, "kilo", D("0.02"))
    de_proponer, de_rechazar = "p" * 500, "r" * 500
    client.force_login(g.compras)
    propone = client.post(
        reverse("compras:proponer_factor", args=[cemento.pk, kilo.pk]),
        {"factor": "0.025", "motivo": de_proponer},
    )
    client.force_login(crear_administrador())
    rechaza = client.post(
        reverse("compras:rechazar_correccion", args=[cemento.pk, unidades.pendiente(kilo).pk]),
        {"motivo": de_rechazar},
    )

    assert (propone.status_code, rechaza.status_code) == (302, 302)
    pagina = client.get(reverse("compras:unidades", args=[cemento.pk])).text
    rechazo, propuesta, _alta = elementos(
        elemento(pagina, f"[data-unidad='{kilo.pk}']"), "[data-cambio]"
    )
    assert "Propuso cambiar 1 kilo de 0.02 a 0.025 bulto" in propuesta and de_proponer in propuesta
    assert "Rechazó cambiar 1 kilo de 0.02 a 0.025 bulto" in rechazo and de_rechazar in rechazo


def test_solo_el_administrador_corrige_un_factor_directo(client, g, fresnos):
    kilo = unidades.definir(fresnos.compras, fresnos.insumo("MAT-CEM"), "kilo", D("0.02"))
    cemento = g.insumo("MAT-CEM")
    pagina = reverse("compras:unidades", args=[cemento.pk])
    corregir = reverse("compras:corregir_factor", args=[cemento.pk, kilo.pk])

    # Compras edita pedidos y requisiciones en Arboleda, pero no corrige directo.
    client.force_login(g.compras)
    fila = elemento(client.get(pagina).text, f"[data-unidad='{kilo.pk}']")
    assert "1 kilo = 0.02 bulto" in fila  # control: la ve
    assert "data-corregir" not in fila
    assert client.post(corregir, {"factor": "0.0222222222"}).status_code == 403
    kilo.refresh_from_db()
    assert kilo.factor == D("0.02")

    admin = crear_administrador()
    client.force_login(admin)
    assert "data-corregir" in elemento(client.get(pagina).text, f"[data-unidad='{kilo.pk}']")
    respuesta = client.post(corregir, {"factor": "0.0222222222"})
    assert respuesta.status_code == 302
    kilo.refresh_from_db()
    assert kilo.factor == D("0.0222222222")
    ultimo = kilo.cambios.first()
    assert (ultimo.quien, ultimo.obra, ultimo.descripcion) == (
        admin,
        g.obra,
        "Cambió 1 kilo de 0.02 a 0.0222222222 bulto.",
    )


def test_corregir_directo_con_una_propuesta_pendiente_la_reemplaza_y_avisa_con_su_pagina(
    client, g, fresnos, propuesta
):
    kilo = propuesta.unidad
    cemento = g.insumo("MAT-CEM")
    pagina = reverse("compras:unidades", args=[cemento.pk])
    client.force_login(crear_administrador())
    assert "Bulto de 45 kg." in elemento(client.get(pagina).text, "[data-propuesta]")  # control

    corregir = reverse("compras:corregir_factor", args=[cemento.pk, kilo.pk])
    assert client.post(corregir, {"factor": "0.025"}).status_code == 302

    assert unidades.pendiente(kilo) is None
    fila = elemento(client.get(pagina).text, f"[data-unidad='{kilo.pk}']")
    assert "1 kilo = 0.025 bulto" in fila
    assert "data-propuesta" not in fila
    (enlace,) = enlaces_de_la_bandeja(fresnos.compras)
    assert enlace == reverse("compras:unidades", args=[fresnos.insumo("MAT-CEM").pk])


def _primarios(html) -> list[str]:
    """Los botones primarios (`class="boton"`, sin variante) del contenido de la página."""
    return re.findall(r'<button[^>]*class="boton"[^>]*>([^<]*)<', elemento(html, "#contenido"))


def test_la_pagina_tiene_un_solo_boton_primario(client, g, fresnos, propuesta):
    cemento = g.insumo("MAT-CEM")
    unidades.definir(fresnos.compras, fresnos.insumo("MAT-CEM"), "Costal", D("0.5"))
    pagina = reverse("compras:unidades", args=[cemento.pk])

    # El administrador revisa dos unidades y autoriza una propuesta: todo secundario.
    client.force_login(crear_administrador())
    html = client.get(pagina).text
    assert len(elementos(html, "[data-revisar]")) == 2  # control: ahí están sus acciones
    assert elemento(html, "[data-autorizar]")
    assert _primarios(html) == []
    # Quien da de alta, el suyo.
    client.force_login(g.residente)
    assert _primarios(client.get(pagina).text) == ["Dar de alta"]


def test_solo_el_administrador_marca_revisada_una_unidad_desde_su_pagina(client, g, fresnos):
    costal = unidades.definir(fresnos.compras, fresnos.insumo("MAT-CEM"), "Costal", D("0.5"))
    kilo = unidades.definir(g.residente, g.insumo("MAT-CEM"), "kilo", D("0.02"))
    cemento = g.insumo("MAT-CEM")
    pagina = reverse("compras:unidades", args=[cemento.pk])
    revisar = reverse("compras:revisar_unidad", args=[cemento.pk, costal.pk])

    # Compras edita pedidos y da de alta unidades en Arboleda, pero no las revisa.
    client.force_login(g.compras)
    fila = elemento(client.get(pagina).text, f"[data-unidad='{costal.pk}']")
    assert "1 Costal = 0.5 bulto" in fila  # control: la ve
    assert "data-revisar" not in fila
    assert client.post(revisar).status_code == 403
    costal.refresh_from_db()
    assert not costal.revisada

    admin = crear_administrador()
    client.force_login(admin)
    assert "data-revisar" in elemento(client.get(pagina).text, f"#unidad-{costal.pk}")
    assert client.post(revisar).status_code == 302

    costal.refresh_from_db()
    assert costal.revisada
    html = client.get(pagina).text
    fila = elemento(html, f"[data-unidad='{costal.pk}']")
    assert "data-revisar" not in fila
    assert "data-revisar" in elemento(html, f"[data-unidad='{kilo.pk}']")  # el kilo, aún no
    ultimo, *_ = elementos(fila, "[data-cambio]")
    assert "admin desde Arboleda: Revisó 1 Costal = 0.5 bulto." in ultimo


def test_al_tomar_la_unidad_del_archivo_la_obra_ofrece_las_de_la_clave_en_la_unidad_nueva(
    client, g, fresnos, mezquital
):
    unidades.definir(fresnos.compras, fresnos.insumo("MAT-CEM"), "kilo", D("0.02"))
    unidades.definir(mezquital.compras, mezquital.insumo("MAT-CEM"), "costal", D("50"))

    tomar_la_unidad_del_archivo(g, "Kg.")  # Mezquital lo escribe «kg»

    cemento = g.insumo("MAT-CEM")
    selector = elemento(_paso_4(client, g, cemento), f"#id_unidad-{cemento.pk}")
    assert "1 costal = 50 kg" in selector
    assert "kilo" not in selector
    # Control: la de bulto sigue en Fresnos, que tiene el cemento en bulto.
    en_bultos = fresnos.insumo("MAT-CEM")
    selector = elemento(_paso_4(client, fresnos, en_bultos), f"#id_unidad-{en_bultos.pk}")
    assert "1 kilo = 0.02 bulto" in selector
    assert "costal" not in selector


def test_lo_ya_capturado_conserva_su_unidad_y_su_factor_al_tomar_la_unidad_del_archivo(
    client, g, fresnos, mezquital
):
    kilo = unidades.definir(fresnos.compras, fresnos.insumo("MAT-CEM"), "kilo", D("0.02"))
    unidades.definir(mezquital.compras, mezquital.insumo("MAT-CEM"), "costal", D("50"))
    requisicion = requisiciones.crear(g.residente, g.obra)
    (renglon,) = requisiciones.agregar(
        requisicion, [g.muros(1)], g.insumo("MAT-CEM"), D("75"), unidad=kilo
    )
    requisiciones.enviar(g.residente, requisicion)

    tomar_la_unidad_del_archivo(g, "kg")

    renglon.refresh_from_db()
    assert (renglon.unidad_de_compra, renglon.unidad, renglon.factor) == (kilo, "kilo", D("0.02"))
    client.force_login(g.compras)
    en_su_lote = {"insumo": renglon.insumo_id, "lote": renglon.lote_id}
    detalle = client.get(reverse("compras:requisicion", args=[requisicion.pk]), en_su_lote).text
    fila = elemento(detalle, f"#renglon-{renglon.pk}")
    assert "75 kilo" in fila
    assert "costal" not in fila


# El equivalente con una unidad de factor 1 (spec #781, D9): el cemento en bulto con «saco»
# (1 saco = 1 bulto) y, de control, «kilo» (1 kilo = 0.02 bulto). Cemex le surte al cemento.

FOTO = b"\xff\xd8\xff remision 4471"
EN_CADA_UNIDAD = {"saco": ("saco", "1", "5"), "kilo": ("kilo", "0.02", "250"), "bulto": None}


def _pedido_de_5_bultos(g, en: str):
    """5 bultos de cemento para los muros del Edificio 1, pedidos a Cemex en `en` (todo lo que
    falta): 5 saco, 250 kilo o 5 bulto."""
    cemento = g.insumo("MAT-CEM")
    unidad = None
    if EN_CADA_UNIDAD[en]:
        nombre, factor, _ = EN_CADA_UNIDAD[en]
        unidad = unidades.definir(g.compras, cemento, nombre, D(factor))
    requisicion = requisiciones.crear(g.residente, g.obra)
    requisiciones.agregar(requisicion, [g.muros(1)], cemento, D("5"), motivo="Prueba")
    requisiciones.enviar(g.residente, requisicion)
    cemex = proveedores.obtener_o_dar_de_alta(g.compras, "Cemex")
    cotizaciones.capturar(g.compras, g.obra, cemex, [Precio(cemento, D("4"), unidad)])
    g.obra.umbral_de_autorizacion = D("50000")
    g.obra.save()
    robledo = empresas.dar_de_alta(
        crear_administrador(), "Constructora Robledo", clave="CA", rfc="CAA010101AB1"
    )
    pedido = pedidos.crear(g.compras, g.obra, cemex, robledo, pedidos.propuesta(g.obra, cemex))
    assert pedido.estado == EstadoDePedido.EMITIDO
    return pedido


def _almacenista(g):
    usuario = crear_usuario("almacenista")
    asignar(usuario, "almacenista", g.obra)
    return usuario


@pytest.mark.parametrize(
    ("en", "esperado"),
    [
        ("saco", "Entró al almacén: 5 bulto"),
        ("kilo", "Entró al almacén: 5 bulto"),
        ("bulto", "Entró al almacén"),
    ],
    ids=["factor-1", "otro-factor", "de-opus"],
)
def test_la_recepcion_dice_lo_que_entro_al_almacen_si_se_pidio_en_una_unidad_de_compra(
    client, g, archivos_en_memoria, en, esperado
):
    pedido = _pedido_de_5_bultos(g, en)
    (renglon,) = pedido.renglones.all()
    assert renglon.cantidad == D(EN_CADA_UNIDAD[en][2] if EN_CADA_UNIDAD[en] else "5")
    almacenista = _almacenista(g)
    ficha = archivos.subida(recepciones.prefijo_de_fotos(pedido), "image/jpeg", len(FOTO))
    archivos_en_memoria.subir(ficha.url, FOTO, ficha.cabeceras)
    recepcion = recepciones.recibir(
        almacenista, pedido, {renglon: renglon.cantidad}, ficha_de_la_foto=ficha.ficha
    )
    client.force_login(almacenista)

    html = client.get(reverse("compras:recepcion", args=[recepcion.pk])).text
    linea = elemento(elemento(html, "[data-insumo-recibido]"), "[data-entro-al-almacen]")

    assert texto(linea) == esperado


@pytest.mark.parametrize(
    ("en", "esperado"),
    [
        ("saco", "1 saco = 1 bulto · entra al almacén"),
        ("kilo", "1 kilo = 0.02 bulto · entra al almacén"),
        ("bulto", "entra al almacén"),
    ],
    ids=["factor-1", "otro-factor", "de-opus"],
)
def test_recibir_dice_el_factor_si_se_pidio_en_una_unidad_de_compra(client, g, en, esperado):
    pedido = _pedido_de_5_bultos(g, en)
    client.force_login(_almacenista(g))

    html = client.get(reverse("compras:recibir", args=[pedido.pk])).text
    # El renglón dice además «bulto» en su línea de «faltan»: se recorta la del factor.
    linea = elemento(elemento(html, "[data-insumo-del-pedido]"), "[data-entra-al-almacen]")

    assert texto(linea) == esperado


def test_la_salida_en_una_unidad_de_factor_1_sigue_diciendo_su_equivalente(client, g):
    cemento = g.insumo("MAT-CEM")
    saco = unidades.definir(g.compras, cemento, "saco", D("1"))
    almacenista = _almacenista(g)
    libro.registrar_entrada(
        cemento, Cantidad(D("10")), costo_unitario=D("190"), origen=g.obra, quien=almacenista
    )
    salida = salidas.registrar(
        almacenista, cemento, g.muros(1), D("5"), unidad=saco, recibe="Don Chuy"
    )
    client.force_login(almacenista)

    html = client.get(reverse("almacen:salida", args=[salida.pk])).text

    assert texto(elemento(html, "[data-salio]")) == "5 saco = 5 bulto"
