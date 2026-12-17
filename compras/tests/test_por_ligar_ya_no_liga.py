"""«Por ligar» deja de ligar (ticket #146 de la spec #129): el detalle de una factura ya no liga, y
su tabla «Pedidos a {proveedor}» enlaza a la pantalla «Ligar facturas al pedido» de cada pedido, con
la factura marcada, desplegada, resaltada y con un ancla en su fila.

Los datos son los del ticket: Constructora Encinal, las obras Torre Arce, Casa Olmo y Plaza
Ciprés, y los pedidos PE-421, PE-412, PE-415, PE-418, PE-419 y PE-425 a Materiales del Bajío.
Tomás liga en Torre Arce y en Casa Olmo, y no tiene rol en Plaza Ciprés."""

import datetime
import re
from dataclasses import dataclass
from html import unescape
from urllib.parse import parse_qs, urlsplit

import pytest
from django.urls import reverse
from django.utils import timezone

from compras import empresas, proveedores
from compras.models import EstadoDePedido, Pedido, Proveedor, SituacionDeLaFactura
from compras.tests.ligar_al_pedido import LIGADA, Concepto, Escenario, dia
from cuentas.acciones import Accion
from cuentas.models import Cambio
from obras.tests.utiles import con_rol, crear_administrador, crear_obra, crear_usuario
from tests.elementos import columnas, elemento, elementos, mensajes, texto

pytestmark = pytest.mark.django_db

CEN = "CEN100101AA1"
MBA = "MBA120303AB1"
POR_LIGAR = SituacionDeLaFactura.POR_LIGAR

BV_1340 = (
    Concepto("ARE-01", "ARENA DE RIO", "10", "m3", "600.00"),
    Concepto("GRA-01", "GRAVA 3/4", "8", "m3", "500.00"),
)


@dataclass
class Datos:
    e: Escenario
    encinal: object
    tomas: object  # liga en Torre Arce y en Casa Olmo; sin rol en Plaza Ciprés

    def __getitem__(self, folio):
        return self.e.facturas[folio]

    def pedido(self, folio) -> Pedido:
        return self.e.pedidos[folio]


def _validado(admin, nombre: str, rfc: str) -> Proveedor:
    proveedor = proveedores.dar_de_alta(admin, nombre, rfc=rfc)
    Proveedor.objects.filter(pk=proveedor.pk).update(validado_en=timezone.now(), validado_por=admin)
    proveedor.refresh_from_db()
    return proveedor


def _creado(pedido: Pedido, cuando: datetime.date) -> None:
    Pedido.objects.filter(pk=pedido.pk).update(
        creado_en=timezone.make_aware(datetime.datetime.combine(cuando, datetime.time(9)))
    )


@pytest.fixture
def d() -> Datos:
    admin = crear_administrador("admin-del-146")
    encinal = empresas.dar_de_alta(admin, "Constructora Encinal", clave="PE", rfc=CEN)
    torre, casa, plaza = (crear_obra(n) for n in ("Torre Arce", "Casa Olmo", "Plaza Ciprés"))
    bajio = _validado(admin, "Materiales del Bajío", MBA)
    e = Escenario(admin, encinal, None, torre, casa, plaza, bajio, None)
    emitido, cerrado = EstadoDePedido.EMITIDO, EstadoDePedido.CERRADO
    # (folio, obra, estado, creado el, líneas): el total con IVA de cada uno es el del ticket.
    for folio, obra, estado, creado, lineas in (
        ("PE-421", torre, emitido, dia(11, 1), (("Arena", "1", "5000.00"), ("Clavo", "1", "0.86"))),
        ("PE-412", torre, emitido, dia(11, 2), (("Grava", "1", "20000.00"),)),
        ("PE-415", casa, emitido, dia(11, 9), (("Cemento", "1", "10000.00"),)),
        ("PE-418", torre, cerrado, dia(11, 20), (("Varilla", "1", "8000.00"),)),
        ("PE-419", casa, emitido, dia(11, 25), (("Block", "1", "5000.00"),)),
        ("PE-425", plaza, emitido, dia(11, 26), (("Tabique", "1", "3000.00"),)),
    ):
        _creado(e.pedido(folio, obra, lineas, estado=estado), creado)
    factura = e.factura
    factura(
        "BV-1300", "5800.00", dia(10, 20), emisor=MBA, pedido=e.pedidos["PE-412"], situacion=LIGADA
    )
    factura(
        "BV-1301", "3480.00", dia(10, 21), emisor=MBA, pedido=e.pedidos["PE-418"], situacion=LIGADA
    )
    factura("BV-1340", "11600.00", dia(12, 1), emisor=MBA, conceptos=BV_1340)
    factura("BV-1341", "5800.00", dia(12, 2), emisor=MBA)
    factura("BV-1342", "500.00", dia(12, 3), emisor=MBA, moneda="USD")
    factura("BV-1343", "3480.00", dia(12, 4), emisor=MBA)
    factura(
        "BV-1344",
        "1160.00",
        dia(11, 30),
        emisor=MBA,
        situacion=SituacionDeLaFactura.NO_ES_DE_PEDIDO,
    )
    tomas = crear_usuario("tomas")
    for obra in (torre, casa):
        con_rol(admin, tomas, obra, Accion.EDITAR_PEDIDOS, Accion.VER_COSTOS)
    return Datos(e, encinal, tomas)


def _por_ligar(client, d: Datos, folio: str) -> str:
    """El detalle de `folio` en «Por ligar» de la bandeja de Encinal, como lo ve Tomás."""
    client.force_login(d.tomas)
    respuesta = client.get(
        reverse("compras:facturas"),
        {"empresa": d.encinal.pk, "pestana": "por_ligar", "factura": d[folio].pk},
    )
    assert respuesta.status_code == 200
    return respuesta.content.decode()


def _tabla(html: str) -> str:
    return elemento(html, "[data-pedidos-a-proveedor]")


def _filas(html: str) -> list[str]:
    return elementos(_tabla(html), "[data-propuesto]")


def _orden(html: str) -> list[str]:
    return [texto(f).split()[0] for f in _filas(html)]


def _leyendas(html: str) -> dict[str, str]:
    return {
        texto(f).split()[0]: texto(elemento(f, "[data-con-esta-factura]")) for f in _filas(html)
    }


def _enlace(html: str, folio: str) -> str:
    """El destino del enlace del pedido `folio` en la tabla."""
    fila = next(f for f in _filas(html) if texto(f).split()[0] == folio)
    (enlace,) = elementos(fila, "[data-a-ligar]")
    return unescape(re.search(r'href="([^"]*)"', enlace)[1])


# En «Por ligar», el detalle ya no liga.


def test_el_detalle_ya_no_ofrece_ligar_y_conserva_lo_demas(client, d):
    html = _por_ligar(client, d, "BV-1340")

    assert "Ligar al pedido elegido" not in html
    assert 'type="radio"' not in html
    assert "data-elegir" not in html
    assert f"/compras/facturas/{d['BV-1340'].pk}/ligar/" not in html
    # Control: lo que se queda.
    detalle = elemento(html, "[data-detalle]")
    assert [texto(c).split()[-1] for c in elementos(detalle, "[data-concepto]")] == [
        "$6,000.00",
        "$4,000.00",
    ]
    assert texto(elemento(detalle, "[data-marcar]")) == "No es de pedido"
    assert "Revisar estatus" in texto(elemento(detalle, "[data-revisar-estatus]"))
    saltar = elemento(detalle, "[data-saltar]")
    assert texto(saltar) == "Saltar"
    assert f"factura={d['BV-1341'].pk}" in saltar


def test_la_direccion_del_ligar_viejo_ya_no_existe(client, d):
    client.force_login(d.tomas)
    bv_1340 = d["BV-1340"]

    respuesta = client.post(
        f"/compras/facturas/{bv_1340.pk}/ligar/", {"pedido": d.pedido("PE-415").pk}
    )

    assert respuesta.status_code == 404
    bv_1340.refresh_from_db()
    assert (bv_1340.situacion, bv_1340.pedido_id) == (POR_LIGAR, None)


# La tabla «Pedidos a {proveedor}» conserva sus columnas, su leyenda y sus avisos.


def test_la_tabla_conserva_sus_columnas(client, d):
    html = _por_ligar(client, d, "BV-1340")

    assert columnas(_tabla(html)) == [
        "Pedido",
        "Obra",
        "Estado",
        "Total",
        "Ya facturado",
        "Falta facturar",
        "Con esta factura",
    ]


def test_la_tabla_conserva_su_leyenda(client, d):
    html = _por_ligar(client, d, "BV-1340")

    assert _leyendas(html) == {
        "PE-415": "igual a lo que falta por facturar",
        "PE-412": "parcial: faltarían $5,800.00 por facturar",
        "PE-418": "rebasa por $5,800.00",
        "PE-419": "rebasa por $5,800.00",
        "PE-421": "rebasa por $5,799.00",
    }


def test_la_tabla_avisa_de_los_pedidos_en_obras_que_no_ve(client, d):
    html = _por_ligar(client, d, "BV-1340")

    seccion = elemento(html, "[data-pedidos-a-proveedor]")
    assert texto(elemento(seccion, "[data-otros-pedidos]")) == (
        "Hay 1 pedido más de este proveedor en obras que no ves."
    )
    assert "PE-425" not in _orden(html)
    assert "PE-415" in _orden(html)  # control


def test_en_otra_moneda_ningun_pedido_se_compara(client, d):
    html = _por_ligar(client, d, "BV-1342")

    leyendas = _leyendas(html)
    assert len(leyendas) == 5
    assert set(leyendas.values()) == {"en USD: no se compara"}


# El orden: por la diferencia sin signo y, entre dos que dan lo mismo, el más antiguo primero.


def test_entre_los_que_empatan_va_primero_el_mas_antiguo(client, d):
    html = _por_ligar(client, d, "BV-1340")

    assert _orden(html) == ["PE-415", "PE-421", "PE-412", "PE-418", "PE-419"]


def test_un_peso_de_diferencia_va_despues_aunque_sea_el_mas_antiguo(client, d):
    html = _por_ligar(client, d, "BV-1341")

    assert _orden(html) == ["PE-418", "PE-419", "PE-421", "PE-415", "PE-412"]
    leyendas = _leyendas(html)
    assert [leyendas[p] for p in ("PE-418", "PE-419", "PE-421")] == [
        "igual a lo que falta por facturar"
    ] * 3
    assert leyendas["PE-415"] == "parcial: faltarían $5,800.00 por facturar"
    assert leyendas["PE-412"] == "parcial: faltarían $11,600.00 por facturar"


def test_en_otra_moneda_van_del_mas_antiguo_al_mas_reciente(client, d):
    html = _por_ligar(client, d, "BV-1342")

    assert _orden(html) == ["PE-421", "PE-412", "PE-415", "PE-418", "PE-419"]


# Cada pedido enlaza a su pantalla de ligar con la factura marcada; seguir el enlace no liga.


def _candidata(html: str, factura) -> str:
    return elemento(html, f'[data-candidata="{factura.pk}"]')


def test_el_enlace_abre_la_pantalla_con_la_factura_marcada_desplegada_y_resaltada(client, d):
    bv_1340, bv_1343 = d["BV-1340"], d["BV-1343"]
    enlace = _enlace(_por_ligar(client, d, "BV-1340"), "PE-415")

    direccion = urlsplit(enlace)
    assert direccion.path == reverse("compras:ligar_facturas", args=[d.pedido("PE-415").pk])
    assert direccion.fragment == f"candidata-{bv_1340.pk}"
    html = client.get(enlace).content.decode()

    fila = _candidata(html, bv_1340)
    assert f'id="candidata-{bv_1340.pk}"' in fila
    assert " checked" in elemento(fila, "[data-casilla]")
    assert elementos(fila, "[data-cuerpo]")
    assert "data-resaltada" in fila.split(">", 1)[0]
    # Control: la vecina, sin marcar, sin desplegar y sin resaltar.
    vecina = _candidata(html, bv_1343)
    assert " checked" not in elemento(vecina, "[data-casilla]")
    assert not elementos(vecina, "[data-cuerpo]")
    assert "data-resaltada" not in vecina.split(">", 1)[0]


def test_el_enlace_de_cada_pedido_abre_su_propia_pantalla(client, d):
    html = _por_ligar(client, d, "BV-1340")
    enlace = _enlace(html, "PE-412")

    assert urlsplit(enlace).path == reverse("compras:ligar_facturas", args=[d.pedido("PE-412").pk])
    assert _enlace(html, "PE-415") != enlace  # control
    pantalla = client.get(enlace).content.decode()
    assert " checked" in elemento(_candidata(pantalla, d["BV-1340"]), "[data-casilla]")
    assert parse_qs(urlsplit(enlace).query)["marcada"] == [str(d["BV-1340"].pk)]


def test_seguir_el_enlace_no_liga_nada(client, d):
    enlace = _enlace(_por_ligar(client, d, "BV-1340"), "PE-415")
    cambios = Cambio.objects.count()

    assert client.get(enlace).status_code == 200

    bv_1340 = d["BV-1340"]
    bv_1340.refresh_from_db()
    assert (bv_1340.situacion, bv_1340.pedido_id) == (POR_LIGAR, None)
    assert Cambio.objects.count() == cambios


# Marcar, regresar y revisar el estatus siguen desde la factura.


def test_marcar_no_es_de_pedido_pasa_a_la_siguiente(client, d):
    client.force_login(d.tomas)

    respuesta = client.post(reverse("compras:marcar_factura", args=[d["BV-1340"].pk]), follow=True)

    html = respuesta.content.decode()
    assert mensajes(html) == ["Marcaste la factura BV-1340 como «no es de pedido»."]
    assert texto(elemento(html, "#factura-elegida")).startswith("BV-1341")


def test_regresar_a_por_ligar_sigue_desde_la_factura(client, d):
    client.force_login(d.tomas)

    respuesta = client.post(
        reverse("compras:regresar_factura", args=[d["BV-1344"].pk]), follow=True
    )

    assert mensajes(respuesta.content.decode()) == ["Regresaste la factura BV-1344 a por ligar."]


def test_revisar_estatus_sigue_desde_la_factura(client, d, sat_en_memoria):
    client.force_login(d.tomas)

    respuesta = client.post(
        reverse("compras:revisar_estatus_de_la_factura", args=[d["BV-1340"].pk]), follow=True
    )

    (mensaje,) = mensajes(respuesta.content.decode())
    assert mensaje.startswith("Estatus de la factura BV-1340 en el SAT:")
