"""Lo que el menú, los atajos y Pendientes ofrecen, la pantalla lo abre; y lo que la pantalla
abre, el menú lo ofrece (spec #270, «Rojo primero»). Que el menú ofrezca una liga si y solo si su
pantalla abre lo vigila la prueba genérica (`test_la_navegacion_ofrece_lo_que_abre.py`); aquí
quedan los montos, los controles y la regla del autor.

Con roles hechos a la medida, de uno o dos permisos: en la matriz de serie quien edita o
autoriza también ve, y ahí nada de esto se nota. Los datos son los del sintético: 3 bultos de
cemento a 195 sin IVA son 585 + 93.60 de IVA = 678.60; un destajo en un edificio es de 1,500
(con 16 % de IVA y 5 % de retención).
"""

import datetime
from decimal import Decimal as D

import pytest
from django.contrib.auth import get_user_model
from django.urls import reverse

import archivos
from compras import (
    cotizaciones,
    empresas,
    pedidos,
    previas,
    proveedores,
    recepciones,
    requisiciones,
)
from compras.cotizaciones import Precio
from compras.models import EstadoDePedido
from compras.tests.utiles import arboleda
from config import pendientes
from config.tests.utiles import MOTIVO_DE_AUTORIZACION
from cuentas.models import Contratista, Rol
from cuentas.tests.montos import muestra_monto
from obras.asignaciones import asignar_rol
from obras.tests.utiles import asignar, crear_administrador, crear_usuario
from presupuesto import vigente
from subcontratos import contratos as subcontratos
from subcontratos.models import EstadoDeCambio, EstadoDeContrato
from subcontratos.tests.utiles import empresa, en_lotes
from tests.elementos import elemento
from tests.envio import como_datos, lo_que_manda

pytestmark = pytest.mark.django_db

PRECIO_PREVIO = D("98765.43")
FOTO = b"\xff\xd8\xff remision 1"


@pytest.fixture
def admin():
    return crear_administrador()


@pytest.fixture
def g(admin):
    return arboleda()


@pytest.fixture
def robledo(admin):
    return empresas.dar_de_alta(admin, "Constructora Robledo", clave="CA", rfc="CAA010101AB1")


def _rol(*permisos) -> Rol:
    """Un rol hecho a la medida (sin clave: no es dirección) con solo esos permisos."""
    return Rol.objects.create(
        nombre=f"Rol {Rol.objects.count()}", permisos=[str(p) for p in permisos]
    )


def _con_rol(admin, nombre, obra, *permisos):
    """Un usuario con un rol hecho a la medida con solo esos permisos en `obra`."""
    usuario = crear_usuario(nombre)
    asignar_rol(admin, usuario, _rol(*permisos), obra)
    return usuario


def _menu(respuesta) -> str:
    return elemento(respuesta.text, "#menu")


def _contenido(respuesta) -> str:
    return elemento(respuesta.text, "#contenido")


# Compras previas: la abre quien abre la familia de los pedidos; la edita quien edita pedidos y
# ve costos.


def test_quien_edita_pedidos_sin_ver_costos_abre_las_compras_previas_sin_precios_ni_captura(
    client, g, admin
):
    previas.guardar(
        g.compras,
        g.obra,
        {
            "clave": "MAT-CEM",
            "cantidad": 2,
            "unidad": "bulto",
            "precio": PRECIO_PREVIO,
            "fecha": datetime.date(2026, 8, 1),
        },
    )
    sin_costos = _con_rol(admin, "comprador", g.obra, "pedidos.editar")
    con_costos = _con_rol(admin, "comprador-con-costos", g.obra, "pedidos.editar", "costos.ver")
    url = reverse("compras:previas", args=[g.obra.pk])
    nueva = reverse("compras:nueva_compra_previa", args=[g.obra.pk])

    client.force_login(sin_costos)
    # El menú y el botón de las cotizaciones la ofrecen: la pantalla abre.
    cotizaciones = client.get(reverse("compras:cotizaciones", args=[g.obra.pk]))
    assert url in _menu(cotizaciones)
    assert url in _contenido(cotizaciones)
    pantalla = client.get(url)

    assert pantalla.status_code == 200
    assert url in _menu(pantalla)
    contenido = _contenido(pantalla)
    assert "Cemento gris" in contenido
    assert not muestra_monto(contenido, PRECIO_PREVIO)
    assert not muestra_monto(contenido, PRECIO_PREVIO * 2)
    assert nueva not in contenido
    assert client.post(url, {}).status_code == 403
    assert client.get(nueva).status_code == 403

    client.force_login(con_costos)
    pantalla = client.get(url)
    contenido = _contenido(pantalla)
    assert muestra_monto(contenido, PRECIO_PREVIO)
    assert nueva in contenido


def test_sin_compras_previas_quien_edita_pedidos_sin_ver_costos_no_ve_la_carga_de_la_plantilla(
    client, g, admin
):
    sin_costos = _con_rol(admin, "comprador", g.obra, "pedidos.editar")
    con_costos = _con_rol(admin, "comprador-con-costos", g.obra, "pedidos.editar", "costos.ver")
    url = reverse("compras:previas", args=[g.obra.pk])
    plantilla = reverse("compras:plantilla_de_previas", args=[g.obra.pk])

    client.force_login(sin_costos)
    pantalla = client.get(url)

    assert pantalla.status_code == 200
    contenido = _contenido(pantalla)
    assert "Aún no hay compras previas" in contenido
    assert 'name="archivo"' not in contenido
    assert plantilla not in contenido
    assert client.post(url, {}).status_code == 403

    client.force_login(con_costos)
    contenido = _contenido(client.get(url))
    assert 'name="archivo"' in contenido
    assert plantilla in contenido


# Autorizar abre lo que se autoriza: los pedidos.


def _pedido(g, empresa, quien):
    """Requisita 3 bultos de cemento y `quien` se los pide a Cemex a 195 (678.60 con IVA)."""
    cemex = proveedores.obtener_o_dar_de_alta(g.compras, "Cemex")
    requisicion = requisiciones.crear(g.residente, g.obra)
    requisiciones.agregar(requisicion, [g.muros(1)], g.insumo("MAT-CEM"), D("3"), motivo="Prueba")
    requisiciones.enviar(g.residente, requisicion)
    cotizaciones.capturar(g.compras, g.obra, cemex, [Precio(g.insumo("MAT-CEM"), D("195"))])
    return pedidos.crear(
        quien,
        g.obra,
        cemex,
        empresa,
        pedidos.propuesta(g.obra, cemex),
        motivo_de_autorizacion=MOTIVO_DE_AUTORIZACION,
    )


def _navegacion_inferior(respuesta) -> str:
    return elemento(respuesta.text, "[data-navegacion-inferior]")


def test_quien_solo_autoriza_pedidos_abre_el_pedido_por_autorizar_de_sus_pendientes(
    client, g, admin, robledo
):
    g.obra.umbral_de_autorizacion = D("100")
    g.obra.save()
    jefe = _con_rol(admin, "jefe-de-compras", g.obra, "pedidos.autorizar")
    de_compras = _pedido(g, robledo, g.compras)
    suyo = _pedido(g, robledo, jefe)
    client.force_login(jefe)

    (pendiente,) = [p for p in pendientes.de(jefe) if p.que == "Pedido por autorizar"]
    assert pendiente.url == reverse("compras:pedido", args=[de_compras.pk])
    pantalla = client.get(pendiente.url)

    assert pantalla.status_code == 200
    contenido = _contenido(pantalla)
    assert "Cemex" in contenido
    assert reverse("compras:autorizar_pedido", args=[de_compras.pk]) in contenido
    assert reverse("compras:rechazar_pedido", args=[de_compras.pk]) in contenido
    assert not muestra_monto(contenido, D("678.60"))
    assert not muestra_monto(contenido, D("195.00"))
    # La navegación inferior lo lleva a los pedidos de la obra, y el menú a su familia.
    lista = reverse("compras:pedidos", args=[g.obra.pk])
    assert lista in _navegacion_inferior(pantalla)
    menu = _menu(pantalla)
    for liga in (
        lista,
        reverse("compras:cotizaciones", args=[g.obra.pk]),
        reverse("compras:previas", args=[g.obra.pk]),
        reverse("compras:proveedores"),
    ):
        assert liga in menu
        assert client.get(liga).status_code == 200

    # El que creó él mismo lo abre, pero no lo autoriza: no es dirección.
    contenido = _contenido(client.get(reverse("compras:pedido", args=[suyo.pk])))
    assert "Cemex" in contenido
    assert reverse("compras:autorizar_pedido", args=[suyo.pk]) not in contenido
    assert client.post(reverse("compras:autorizar_pedido", args=[suyo.pk])).status_code == 403
    respuesta = client.post(reverse("compras:autorizar_pedido", args=[de_compras.pk]))
    assert respuesta.status_code == 302
    de_compras.refresh_from_db()
    assert de_compras.estado == EstadoDePedido.EMITIDO


def test_quien_solo_autoriza_pedidos_ve_la_recepcion_del_pedido(
    client, g, admin, robledo, archivos_en_memoria
):
    jefe = _con_rol(admin, "jefe-de-compras", g.obra, "pedidos.autorizar")
    sin_pedidos = _con_rol(admin, "residente-sin-pedidos", g.obra, "requisiciones.ver")
    pedido = _pedido(g, robledo, g.compras)  # emitido: el umbral de la obra es 50,000
    almacenista = crear_usuario("almacenista")
    asignar(almacenista, "almacenista", g.obra)
    subida = archivos.subida(recepciones.prefijo_de_fotos(pedido), "image/jpeg", len(FOTO))
    archivos_en_memoria.subir(subida.url, FOTO, subida.cabeceras)
    recepcion = recepciones.recibir(
        almacenista, pedido, {pedido.renglones.get(): D("1")}, ficha_de_la_foto=subida.ficha
    )
    url = reverse("compras:recepcion", args=[recepcion.pk])

    client.force_login(jefe)
    pantalla = client.get(url)
    assert pantalla.status_code == 200
    assert "Cemex" in _contenido(pantalla)
    client.force_login(sin_pedidos)
    assert client.get(url).status_code == 403


# Autorizar abre lo que se autoriza: los contratos con contratistas y sus cambios.


def _contrato_por_autorizar(g, quien, posicion: str, edificio: int):
    """Un destajo de `posicion` en el edificio a 1,500, con 16 % de IVA y 5 % de retención,
    enviado por `quien`."""
    elegida = next(p for p in vigente.posiciones(g.presupuesto) if p.nombre == posicion)
    elegido = subcontratos.dar_de_alta(
        quien,
        g.obra,
        tipo="destajo",
        contratista=Contratista.objects.get_or_create(nombre="Block y Acabados del Norte")[0],
        empresa=empresa(),
        dias_de_credito=0,
        iva=D("16"),
        retenciones=[subcontratos.RetencionDelAlta(subcontratos.RETENCION, D("5"))],
    )
    subcontratos.editar(
        elegido.creado_por,
        elegido,
        subcontratos.Entra(elegida.clave, en_lotes(elegida, edificio), D("1500")),
    )
    subcontratos.enviar(quien, elegido)
    return elegido


def test_quien_solo_autoriza_contratos_con_contratistas_los_abre_y_autoriza_los_de_otro(
    client, g, admin
):
    control = get_user_model().objects.get(username="control")
    gerente = _con_rol(admin, "gerente", g.obra, "subcontratos.autorizar")
    por_autorizar = _contrato_por_autorizar(g, control, "Muros", 1)
    con_cambio = _contrato_por_autorizar(g, control, "Muros", 2)
    subcontratos.autorizar(g.direccion, con_cambio)
    cambio = subcontratos.proponer_cambio(
        control, con_cambio, "Baja el IVA", subcontratos.Iva(D("8"))
    )
    suyo = _contrato_por_autorizar(g, gerente, "Cimentación", 1)
    client.force_login(gerente)

    por_que = {p.que: p for p in pendientes.de(gerente)}
    contrato = por_que["Contrato por autorizar"]
    assert contrato.url == reverse("subcontratos:contrato", args=[por_autorizar.pk])
    pantalla = client.get(contrato.url)
    assert pantalla.status_code == 200
    contenido = _contenido(pantalla)
    assert por_autorizar.folio in contenido
    assert reverse("subcontratos:autorizar", args=[por_autorizar.pk]) in contenido
    assert reverse("subcontratos:rechazar", args=[por_autorizar.pk]) in contenido
    assert not muestra_monto(contenido, D("1500.00"))
    client.force_login(g.direccion)  # control: quien ve costos sí lo ve
    assert muestra_monto(_contenido(client.get(contrato.url)), D("1500.00"))
    client.force_login(gerente)

    del_cambio = por_que["Cambio al contrato por autorizar"]
    assert del_cambio.url.endswith(f"#cambio-{cambio.pk}")
    pantalla = client.get(del_cambio.url.partition("#")[0])
    assert pantalla.status_code == 200
    assert reverse("subcontratos:autorizar_cambio", args=[cambio.pk]) in _contenido(pantalla)

    # El menú lo lleva a los contratos de la obra; de sus pagos se vuelve al contrato.
    lista = reverse("subcontratos:contratos", args=[g.obra.pk])
    assert lista in _menu(pantalla)
    assert client.get(lista).status_code == 200
    pagos_del_contrato = client.get(reverse("subcontratos:pagos", args=[con_cambio.pk]))
    assert pagos_del_contrato.status_code == 200
    assert reverse("subcontratos:contrato", args=[con_cambio.pk]) in _contenido(pagos_del_contrato)

    # Nadie autoriza lo que creó, salvo dirección: el suyo lo abre, sin autorizarlo.
    contenido = _contenido(client.get(reverse("subcontratos:contrato", args=[suyo.pk])))
    assert suyo.folio in contenido
    assert reverse("subcontratos:autorizar", args=[suyo.pk]) not in contenido
    assert client.post(reverse("subcontratos:autorizar", args=[suyo.pk])).status_code == 403

    # Cada formulario manda lo que pinta la página de su contrato.
    del_contrato = _contenido(client.get(contrato.url))
    envio = como_datos(lo_que_manda(del_contrato, "[data-autorizar-contrato]"))
    del_que_cambia = _contenido(client.get(del_cambio.url.partition("#")[0]))
    su_cambio = elemento(del_que_cambia, f"#cambio-{cambio.pk}")
    envio_del_cambio = como_datos(lo_que_manda(su_cambio, "[data-autorizar-cambio]"))
    for autorizar, datos in (
        (reverse("subcontratos:autorizar", args=[por_autorizar.pk]), envio),
        (reverse("subcontratos:autorizar_cambio", args=[cambio.pk]), envio_del_cambio),
    ):
        assert client.post(autorizar, datos).status_code == 302
    por_autorizar.refresh_from_db()
    cambio.refresh_from_db()
    assert por_autorizar.estado == EstadoDeContrato.AUTORIZADO
    assert cambio.estado == EstadoDeCambio.AUTORIZADO
