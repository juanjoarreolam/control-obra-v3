"""Pantallas de los contratos con contratistas (#224): la lista de la obra, el alta, el alcance,
el detalle, la autorización y los cambios, por `client`; y sus permisos (ADR 0002 y 0004)."""

import datetime
import re
from decimal import Decimal as D

import pytest
from django.test import Client
from django.urls import reverse

from cuentas.models import Rol
from cuentas.tests.montos import muestra_monto
from obras.asignaciones import asignar_rol
from obras.tests.utiles import asignar, crear_usuario
from subcontratos import contratos
from subcontratos.forms import FormularioDeAnticipo, FormularioDeDeduccion, FormularioDelRenglon
from subcontratos.models import (
    CambioAlContrato,
    ContratoConContratista,
    EstadoDeCambio,
    EstadoDeContrato,
)
from subcontratos.tests.utiles import (
    BLOCK,
    FALTAN_PRECIOS,
    HERRERIA,
    NO_SE_JUSTIFICA,
    autorizado,
    capturado,
    con_alcance,
    contratista,
    contrato,
    empresa,
    en_lotes,
    envio_del_cambio,
)
from tests.elementos import elemento, texto
from tests.envio import envio_al_abrir

pytestmark = pytest.mark.django_db

PRECIO = D("123456.78")  # llamativo: no aparece por casualidad


def _url(nombre, *args):
    return reverse(f"subcontratos:{nombre}", args=args)


def _mensajes(respuesta) -> list[str]:
    return [str(m) for m in respuesta.context["messages"]] if respuesta.context else []


def _al_abrir(client, elegido) -> dict:
    """Lo que manda el formulario de autorizar el contrato, como lo pinta su página."""
    return envio_al_abrir(client, _url("contrato", elegido.pk), "[data-autorizar-contrato]")


@pytest.fixture
def solo_ve(obra, direccion):
    """Con «ver contratos con contratistas» y sin «ver costos»."""
    usuario = crear_usuario("supervisor")
    rol = Rol.objects.create(nombre="Supervisor", permisos=["subcontratos.ver"])
    asignar_rol(direccion, usuario, rol, obra)
    return usuario


@pytest.fixture
def de_block(obra, control, muros):
    return con_alcance(contrato(obra, control), muros["Muro PB"], PRECIO, 1)


def test_control_de_obra_da_de_alta_elige_el_alcance_y_lo_envia(client, obra, control, muros):
    client.force_login(control)
    pb = muros["Muro PB"]

    alta = client.post(
        _url("contratos", obra.pk),
        {
            "tipo": "destajo",
            "contratista": contratista(BLOCK).pk,
            "empresa": empresa().pk,
            "dias_de_credito": "0",
            "iva": "0",
            "ya_estimado": "0",
            "anticipo_por_amortizar": "0",
            "retenciones-TOTAL_FORMS": "1",
            "retenciones-INITIAL_FORMS": "0",
            "retenciones-0-nombre": "",
            "retenciones-0-porcentaje": "",
            "retenciones-0-retenido": "0",
        },
    )
    nuevo = ContratoConContratista.objects.get()
    assert alta.url == _url("contrato", nuevo.pk)

    eleccion = client.get(_url("alcance", nuevo.pk)).text
    assert "Muro PB" in eleccion and _url("renglon", nuevo.pk, pb.clave) in eleccion
    marcadas = [f"{p.pk}:{p.lote_id}" for p in en_lotes(pb, 1, 3)]
    client.post(_url("renglon", nuevo.pk, pb.clave), {"precio": "1500", "lote": marcadas})
    assert contratos.monto(nuevo) == D("3000")

    client.post(_url("enviar", nuevo.pk))
    nuevo.refresh_from_db()
    assert nuevo.estado == EstadoDeContrato.POR_AUTORIZAR
    detalle = client.get(_url("contrato", nuevo.pk)).text
    assert "Por autorizar" in detalle
    assert "Autorizar contrato" not in detalle  # no le toca a control de obra


def test_un_lote_de_otro_contrato_autorizado_sale_deshabilitado_y_el_post_se_rechaza(
    client, obra, control, direccion, muros, de_block
):
    autorizado(de_block, control, direccion)
    otro = contrato(obra, control, HERRERIA)
    pb = muros["Muro PB"]
    client.force_login(control)

    editor = client.get(_url("renglon", otro.pk, pb.clave)).text
    assert f"en el contrato C-1 de {BLOCK}" in editor
    valor = f"{pb.partidas[0].pk}:{pb.partidas[0].lote_id}"
    (casilla,) = re.findall(rf'<input[^>]*value="{valor}"[^>]*>', editor)
    assert "disabled" in casilla

    respuesta = client.post(_url("renglon", otro.pk, pb.clave), {"precio": "10", "lote": valor})
    # El rechazo, no la etiqueta de la casilla ocupada, que el formulario vuelve a pintar.
    assert f"ya está en el alcance del contrato C-1 de {BLOCK}" in respuesta.text
    assert contratos.alcance(otro) == []


def test_direccion_autoriza_desde_el_detalle_y_queda_el_paso_base(
    client, obra, control, direccion, de_block
):
    contratos.enviar(control, de_block)
    client.force_login(direccion)

    detalle = client.get(_url("contrato", de_block.pk)).text
    assert "Autorizar contrato" in detalle
    client.post(_url("autorizar", de_block.pk), _al_abrir(client, de_block))

    de_block.refresh_from_db()
    assert de_block.estado == EstadoDeContrato.AUTORIZADO
    detalle = client.get(_url("contrato", de_block.pk)).text
    assert "Autorizado" in detalle and "base 0 %" in detalle


def test_el_rechazo_con_motivo_vuelve_a_borrador_y_el_motivo_se_ve(
    client, obra, control, direccion, de_block
):
    contratos.enviar(control, de_block)
    client.force_login(direccion)

    client.post(_url("rechazar", de_block.pk), {"motivo": "Falta el anticipo"})

    client.force_login(control)
    detalle = client.get(_url("contrato", de_block.pk)).text
    assert "Borrador" in detalle and "Falta el anticipo" in detalle
    assert "Enviar a autorización" in detalle  # vuelve a ser editable


def test_quien_lo_creo_no_lo_autoriza_aunque_tenga_el_permiso(client, obra, direccion, muros):
    gerente = crear_usuario("gerente")
    rol = Rol.objects.create(
        nombre="Gerente",
        permisos=[
            "subcontratos.ver",
            "subcontratos.editar",
            "subcontratos.autorizar",
            "costos.ver",
        ],
    )
    asignar_rol(direccion, gerente, rol, obra)
    suyo = con_alcance(contrato(obra, gerente), muros["Muro PB"], D("10"), 1)
    contratos.enviar(gerente, suyo)
    client.force_login(gerente)

    assert "Autorizar contrato" not in client.get(_url("contrato", suyo.pk)).text
    assert client.post(_url("autorizar", suyo.pk)).status_code == 403
    suyo.refresh_from_db()
    assert suyo.estado == EstadoDeContrato.POR_AUTORIZAR


def test_autorizado_solo_cambia_con_un_cambio_que_direccion_autoriza(
    client, obra, control, direccion, muros, de_block
):
    autorizado(de_block, control, direccion)
    pb = muros["Muro PB"]
    client.force_login(control)
    lotes = [f"{p.pk}:{p.lote_id}" for p in en_lotes(pb, 1, 2)]

    sin_descripcion = client.post(
        _url("renglon", de_block.pk, pb.clave), {"precio": "10", "lote": lotes}
    )
    assert sin_descripcion.status_code == 200  # se queda en el formulario
    client.post(
        _url("renglon", de_block.pk, pb.clave),
        {"precio": str(PRECIO), "lote": lotes, "descripcion": "Entra el edificio 2"},
    )
    cambio = CambioAlContrato.objects.get()
    assert contratos.monto(de_block) == PRECIO  # aún no
    detalle = client.get(_url("contrato", de_block.pk)).text
    assert "Entra el edificio 2" in detalle
    assert "Entra «Muro PB» en Entrega de Edificio 2" in detalle

    client.force_login(direccion)
    client.post(_url("autorizar_cambio", cambio.pk), envio_del_cambio(client, cambio))

    cambio.refresh_from_db()
    assert cambio.estado == EstadoDeCambio.AUTORIZADO
    assert contratos.monto(de_block) == 2 * PRECIO


def test_un_cambio_de_iva_y_un_anticipo_de_un_autorizado_van_por_autorizar(
    client, obra, control, direccion, de_block
):
    autorizado(de_block, control, direccion)
    client.force_login(control)

    suya = de_block.retenciones.get()
    client.post(
        _url("datos", de_block.pk),
        {"iva": "8", f"porcentaje_{suya.pk}": "5", "descripcion": "Baja el IVA"},
    )
    client.post(
        _url("anticipos", de_block.pk),
        {"monto": "30000", "fecha": "2026-10-15", "descripcion": "Anticipo de arranque"},
    )

    de_block.refresh_from_db()
    assert de_block.iva == D("16")
    assert not de_block.anticipos.exists()
    assert list(de_block.cambios.values_list("descripcion", flat=True)) == [
        "Baja el IVA",
        "Anticipo de arranque",
    ]


def _anticipos(elegido) -> list:
    return sorted(elegido.anticipos.values_list("monto", flat=True))


def test_el_anticipo_de_un_contrato_que_otro_envio_a_autorizar_responde_el_rechazo_verdadero(
    obra, control, muros, de_block
):
    otro_control = crear_usuario("otro-control")
    asignar(otro_control, "control-de-obra", obra)
    primero, segundo = Client(), Client()
    primero.force_login(control)
    segundo.force_login(otro_control)
    arranque = contratos.Anticipo(D("30000"), datetime.date(2026, 10, 15))
    contratos.editar(de_block.creado_por, de_block, arranque)
    (anticipo,) = de_block.anticipos.all()
    # Control: un borrador de los mismos dos usuarios agrega y quita directo.
    borrador = con_alcance(contrato(obra, control, HERRERIA), muros["Muro N1"], PRECIO, 1)
    contratos.editar(borrador.creado_por, borrador, arranque)
    (del_borrador,) = borrador.anticipos.all()

    assert primero.get(_url("contrato", de_block.pk)).status_code == 200
    segundo.post(_url("enviar", de_block.pk))
    agrega = primero.post(
        _url("anticipos", de_block.pk), {"monto": "12500", "fecha": "2026-10-20"}, follow=True
    )
    quita = primero.post(_url("quitar_anticipo", de_block.pk, anticipo.pk), follow=True)
    sin_monto = primero.post(
        _url("anticipos", de_block.pk), {"monto": "", "fecha": "2026-10-20"}, follow=True
    )

    porque = "El C-1 está por autorizar: no se edita mientras dirección lo revisa."
    assert _mensajes(agrega) == [porque]
    assert _mensajes(quita) == [porque]
    assert _mensajes(sin_monto) == [porque]
    assert _anticipos(de_block) == [D("30000")]

    # Control: en el borrador, el mismo POST sin monto sí pide el monto.
    sin_monto = primero.post(
        _url("anticipos", borrador.pk), {"monto": "", "fecha": "2026-10-20"}, follow=True
    )
    assert _mensajes(sin_monto) == ["Escribe el monto y la fecha del anticipo."]

    agrega = primero.post(
        _url("anticipos", borrador.pk), {"monto": "12500", "fecha": "2026-10-20"}, follow=True
    )
    quita = primero.post(_url("quitar_anticipo", borrador.pk, del_borrador.pk), follow=True)
    assert _mensajes(agrega) == ["Anticipo agregado."]
    assert _mensajes(quita) == ["Anticipo quitado."]
    assert _anticipos(borrador) == [D("12500")]


def test_el_anticipo_sin_descripcion_de_un_contrato_ya_autorizado_pide_la_descripcion(
    client, obra, control, direccion, de_block
):
    client.force_login(control)
    autorizado(de_block, control, direccion)  # entre la pantalla en borrador y el POST

    sin_descripcion = client.post(
        _url("anticipos", de_block.pk), {"monto": "30000", "fecha": "2026-10-15"}, follow=True
    )

    assert _mensajes(sin_descripcion) == ["Describe el cambio: lo verá dirección al autorizarlo."]
    assert not de_block.cambios.exists()
    con_descripcion = client.post(
        _url("anticipos", de_block.pk),
        {"monto": "30000", "fecha": "2026-10-15", "descripcion": "Anticipo de arranque"},
        follow=True,
    )
    (cambio,) = de_block.cambios.all()
    assert cambio.descripcion == "Anticipo de arranque"
    assert _mensajes(con_descripcion) == [f"{cambio} enviado a autorización."]
    assert not de_block.anticipos.exists()


def test_en_borrador_el_anticipo_y_los_datos_se_cambian_directo(client, obra, control, de_block):
    client.force_login(control)

    client.post(_url("anticipos", de_block.pk), {"monto": "30000", "fecha": "2026-10-15"})
    (anticipo,) = de_block.anticipos.all()
    client.post(_url("quitar_anticipo", de_block.pk, anticipo.pk))
    respuesta = client.post(
        _url("datos", de_block.pk),
        {
            "tipo": "subcontrato",
            "contratista": contratista(BLOCK).pk,
            "empresa": empresa().pk,
            "dias_de_credito": "0",
            "iva": "16",
            "ya_estimado": "40000",
            "anticipo_por_amortizar": "12000",
            "retenciones-TOTAL_FORMS": "1",
            "retenciones-INITIAL_FORMS": "1",
            "retenciones-0-nombre": contratos.RETENCION,
            "retenciones-0-porcentaje": "5",
            "retenciones-0-retenido": "2000",
        },
    )

    assert respuesta.status_code == 302
    de_block.refresh_from_db()
    assert not de_block.anticipos.exists()
    assert (
        de_block.ya_estimado,
        de_block.anticipo_por_amortizar,
        contratos.datos_de(de_block)["retenciones"],
    ) == (
        D("40000"),
        D("12000"),
        [contratos.RetencionDelAlta(contratos.RETENCION, D("5"), D("2000"))],
    )


# Permisos por pantalla (ADR 0004).


@pytest.mark.parametrize("nombre", ["contrato", "datos", "alcance"])
def test_sin_ver_contratos_con_contratistas_no_entra(client, obra, de_block, nombre):
    compras = crear_usuario("compras")
    asignar(compras, "compras", obra)
    client.force_login(compras)

    assert client.get(_url(nombre, de_block.pk)).status_code == 403
    assert client.get(_url("contratos", obra.pk)).status_code == 403


def test_sin_ver_no_entra_al_editor_del_renglon_ni_autoriza(client, obra, muros, de_block):
    compras = crear_usuario("compras")
    asignar(compras, "compras", obra)
    client.force_login(compras)

    assert client.get(_url("renglon", de_block.pk, muros["Muro PB"].clave)).status_code == 403
    assert client.post(_url("autorizar", de_block.pk)).status_code == 403


def test_sin_ver_costos_no_ve_montos_ni_el_comparativo_con_opus(
    client, obra, control, direccion, solo_ve, de_block
):
    contratos.editar(de_block.creado_por, de_block, contratos.Anticipo(D("98765.43"), "2026-10-15"))
    opus = contratos.importes_de_opus(de_block, sin_porcentaje=False)
    (de_opus,) = opus.values()

    client.force_login(direccion)
    lista, detalle = (
        client.get(_url("contratos", obra.pk)),
        client.get(_url("contrato", de_block.pk)),
    )
    assert muestra_monto(lista, PRECIO)
    assert muestra_monto(detalle, PRECIO)
    assert muestra_monto(detalle, D("98765.43"))
    assert muestra_monto(detalle, de_opus) and "Opus" in detalle.text

    client.force_login(solo_ve)
    lista, detalle = (
        client.get(_url("contratos", obra.pk)),
        client.get(_url("contrato", de_block.pk)),
    )
    assert lista.status_code == detalle.status_code == 200
    assert "C-1" in lista.text and "Muro PB" in detalle.text
    assert not muestra_monto(lista, PRECIO)
    assert not muestra_monto(detalle, PRECIO)
    assert not muestra_monto(detalle, D("98765.43"))
    assert not muestra_monto(detalle, de_opus)
    assert "Opus" not in detalle.text


def test_ver_sin_costos_no_captura(client, obra, solo_ve, de_block):
    client.force_login(solo_ve)

    assert "Nuevo contrato" not in client.get(_url("contratos", obra.pk)).text
    assert client.get(_url("alcance", de_block.pk)).status_code == 403
    assert client.post(_url("enviar", de_block.pk)).status_code == 403


def test_la_obra_lleva_el_modulo_a_quien_ve_los_contratos(client, obra, control, solo_ve):
    compras = crear_usuario("compras")
    asignar(compras, "compras", obra)

    client.force_login(solo_ve)
    assert _url("contratos", obra.pk) in client.get(reverse("obras:obra", args=[obra.pk])).text
    client.force_login(compras)
    assert _url("contratos", obra.pk) not in client.get(reverse("obras:obra", args=[obra.pk])).text


# El contratista.


def test_el_administrador_captura_rfc_contacto_telefono_y_notas_del_contratista(client):
    from obras.tests.utiles import crear_administrador

    admin = crear_administrador()
    soto = contratista(HERRERIA)
    client.force_login(admin)

    client.post(
        reverse("cuentas:contratista", args=[soto.pk]),
        {
            "nombre": HERRERIA,
            "rfc": "HHS010203AB1",
            "contacto": "Ramón Soto",
            "telefono": "618 123 4567",
            "notas": "Herrería y cancelería",
        },
    )

    soto.refresh_from_db()
    assert (soto.rfc, soto.contacto, soto.telefono, soto.notas) == (
        "HHS010203AB1",
        "Ramón Soto",
        "618 123 4567",
        "Herrería y cancelería",
    )
    assert "Ramón Soto" in client.get(reverse("cuentas:contratistas")).text
    client.force_login(crear_usuario("cualquiera"))
    assert client.get(reverse("cuentas:contratista", args=[soto.pk])).status_code == 403


AYUDA_DEL_ANTICIPO = (
    "Solo si el contrato ya iba antes de la app; los anticipos con fecha hasta el alta se dan por "
    "pagados."
)


@pytest.mark.parametrize("pantalla", ["alta", "datos"])
def test_el_alta_dice_que_el_saldo_del_anticipo_da_por_pagados_los_anticipos_hasta_el_alta(
    client, obra, control, de_block, pantalla
):
    """Spec #805: la ayuda va bajo «Saldo del anticipo por amortizar a la fecha de alta», en el
    alta y en los datos del borrador."""
    client.force_login(control)
    url = _url("contratos", obra.pk) if pantalla == "alta" else _url("datos", de_block.pk)

    html = client.get(url).text

    assert texto(elemento(html, "#id_anticipo_por_amortizar_helptext")) == AYUDA_DEL_ANTICIPO
    # Control: el importe ya estimado sigue con su ayuda, y la nueva no va bajo él ni bajo la
    # retención acumulada.
    assert texto(elemento(html, "#id_ya_estimado_helptext")) == (
        "Solo si el contrato ya iba antes de la app; si no, 0."
    )
    assert html.count(AYUDA_DEL_ANTICIPO) == 1
    assert "id_retencion_acumulada_helptext" not in html


# Ni quien capturó el contrato ni quien lo envió lo autoriza, salvo dirección (spec #805).


def test_quien_envio_el_contrato_que_capturo_otro_no_lo_autoriza_ni_lo_rechaza(
    client, obra, residente, direccion, gerente, muros
):
    c1 = capturado(obra, residente, muros["Muro PB"])
    contratos.editar(c1.creado_por, c1, contratos.Precio(muros["Muro PB"].clave, D("1200")))
    contratos.enviar(gerente, c1)
    client.force_login(gerente)

    detalle = client.get(_url("contrato", c1.pk)).text
    # Tiene el permiso y lo envió: la pantalla le dice por qué no lo autoriza.
    assert texto(elemento(detalle, "[data-es-su-autor]")) == (
        "No puedes autorizarlo: lo creaste, lo llenaste o lo enviaste tú. Lo autoriza dirección u "
        "otra persona con ese permiso."
    )
    assert "Autorizar contrato" not in detalle
    assert client.post(_url("autorizar", c1.pk)).status_code == 403
    assert client.post(_url("rechazar", c1.pk), {"motivo": FALTAN_PRECIOS}).status_code == 403
    c1.refresh_from_db()
    assert c1.estado == EstadoDeContrato.POR_AUTORIZAR

    client.force_login(direccion)
    client.post(_url("autorizar", c1.pk), _al_abrir(client, c1))
    c1.refresh_from_db()
    assert c1.estado == EstadoDeContrato.AUTORIZADO


def test_el_gerente_autoriza_el_contrato_que_ni_capturo_ni_envio(
    client, obra, residente, control, gerente, muros
):
    pb = muros["Muro PB"]
    capturado(obra, residente, pb, envia=control)  # el C-1
    c2 = capturado(obra, gerente, pb, 2, envia=control)
    c3 = capturado(obra, control, pb, 3, envia=control)
    client.force_login(gerente)

    assert "Autorizar contrato" not in client.get(_url("contrato", c2.pk)).text
    assert client.post(_url("autorizar", c2.pk)).status_code == 403
    autorizacion = elemento(client.get(_url("contrato", c3.pk)).text, "[data-autorizacion]")
    assert "Autorizar contrato" in texto(autorizacion)
    autorizo = client.post(_url("autorizar", c3.pk), _al_abrir(client, c3), follow=True)
    assert _mensajes(autorizo) == ["C-3 autorizado."]
    c3.refresh_from_db()
    assert c3.estado == EstadoDeContrato.AUTORIZADO

    otra_vez = client.post(_url("autorizar", c3.pk), follow=True)
    assert otra_vez.status_code == 200
    assert _mensajes(otra_vez) == ["El contrato C-3 no está por autorizar."]


def test_un_borrador_que_nunca_se_envio_no_esta_por_autorizar_ni_responde_403(
    client, obra, control, gerente, muros
):
    c1 = capturado(obra, control, muros["Muro PB"])
    client.force_login(gerente)

    autorizar = client.post(_url("autorizar", c1.pk), follow=True)
    rechazar = client.post(_url("rechazar", c1.pk), {"motivo": FALTAN_PRECIOS}, follow=True)

    for respuesta in (autorizar, rechazar):
        assert respuesta.status_code == 200
        assert _mensajes(respuesta) == ["El contrato C-1 no está por autorizar."]
    c1.refresh_from_db()
    assert c1.estado == EstadoDeContrato.BORRADOR


def test_el_borrador_que_capturo_el_gerente_le_responde_403(client, obra, control, gerente, muros):
    suyo = capturado(obra, gerente, muros["Muro PB"])
    de_control = capturado(obra, control, muros["Muro PB"], 2)
    client.force_login(gerente)

    assert client.post(_url("autorizar", suyo.pk)).status_code == 403
    assert client.post(_url("rechazar", suyo.pk), {"motivo": FALTAN_PRECIOS}).status_code == 403
    # Control: al borrador de control de obra no le responde 403, sino que no está por autorizar.
    al_de_control = client.post(_url("autorizar", de_control.pk), follow=True)
    assert _mensajes(al_de_control) == ["El contrato C-2 no está por autorizar."]


def test_a_direccion_el_motivo_del_rechazo_dice_a_quien_se_avisa(
    client, obra, residente, control, direccion, muros
):
    c1 = capturado(obra, residente, muros["Muro PB"], envia=control)
    client.force_login(direccion)

    autorizacion = elemento(client.get(_url("contrato", c1.pk)).text, "[data-autorizacion]")

    assert "Motivo (vuelve a borrador y se avisa a quien lo capturó y a quien lo envió)" in texto(
        autorizacion
    )


# El cambio al contrato sigue con quien lo propuso (spec #805).


def test_las_vistas_del_cambio_preguntan_por_quien_lo_propuso_y_no_por_quien_envio_el_contrato(
    client, obra, residente, control, direccion, gerente, muros
):
    pb = muros["Muro PB"]
    c1 = autorizado(capturado(obra, residente, pb), gerente, direccion)  # lo envió el gerente
    uno = contratos.proponer_cambio(
        control, c1, "Sube el precio", contratos.Precio(pb.clave, D("1200"))
    )
    dos = contratos.proponer_cambio(gerente, c1, "Baja el IVA", contratos.Iva(D("8")))
    tres = contratos.proponer_cambio(
        control, c1, "Baja la retención", contratos.Retencion(D("3"), c1.retenciones.get())
    )
    client.force_login(gerente)

    detalle = client.get(_url("contrato", c1.pk)).text
    assert "Autorizar cambio" in texto(elemento(detalle, f"#cambio-{uno.pk}"))
    assert "Autorizar cambio" not in texto(elemento(detalle, f"#cambio-{dos.pk}"))
    assert client.post(_url("autorizar_cambio", dos.pk)).status_code == 403
    rechazar_el_suyo = client.post(_url("rechazar_cambio", dos.pk), {"motivo": NO_SE_JUSTIFICA})
    assert rechazar_el_suyo.status_code == 403
    autorizo = client.post(
        _url("autorizar_cambio", uno.pk), envio_del_cambio(client, uno), follow=True
    )
    rechazo = client.post(
        _url("rechazar_cambio", tres.pk), {"motivo": NO_SE_JUSTIFICA}, follow=True
    )

    assert _mensajes(autorizo) == ["Cambio 1 al C-1 autorizado."]
    assert _mensajes(rechazo) == ["Cambio 3 al C-1 rechazado."]
    assert list(c1.cambios.order_by("numero").values_list("estado", "resuelto_por")) == [
        (EstadoDeCambio.AUTORIZADO, gerente.pk),
        (EstadoDeCambio.POR_AUTORIZAR, None),
        (EstadoDeCambio.RECHAZADO, gerente.pk),
    ]

    client.force_login(direccion)
    client.post(_url("autorizar_cambio", dos.pk), envio_del_cambio(client, dos))
    dos.refresh_from_db()
    assert dos.estado == EstadoDeCambio.AUTORIZADO


@pytest.mark.parametrize(
    ("formulario", "datos", "campo"),
    [
        (FormularioDeAnticipo, {"fecha": "2026-10-05"}, "monto"),
        (FormularioDelRenglon, {}, "precio"),
        (FormularioDeDeduccion, {"texto": "Préstamo"}, "monto"),
    ],
    ids=["anticipo", "precio-del-renglon", "deduccion"],
)
def test_un_centavo_es_el_monto_mas_chico_que_aceptan_los_formularios(formulario, datos, campo):
    assert formulario(datos | {campo: "0.01"}).is_valid()
    # Control: cero no.
    assert not formulario(datos | {campo: "0"}).is_valid()
