"""El motivo de quien crea un pedido que rebasa el umbral de la obra (spec #2, ticket #6): sin él
no se crea; dirección lo lee al autorizar, con cuánto rebasa el umbral y las señales que solo
informan (precio sobre el costo de Opus, cotización vencida); el aviso dice que rebasa, sin montos.

El umbral de la obra es de $50,000.00. En el sintético el cemento gris (MAT-CEM) cuesta 200 por
bulto en Opus y la arena (MAT-ARE) 300 por m3. Un bulto de cemento a $43,103.45 con IVA de 16 %
da $50,000.00 justos; a $43,103.46, $50,000.01.
"""

import datetime
import re
from decimal import Decimal as D

import pytest
from django.urls import reverse
from django.utils import timezone

from almacen import unidades
from compras import cotizaciones, pedidos, proveedores, recepciones
from compras.cotizaciones import Condiciones, Precio
from compras.models import EstadoDePedido, EstadoDeRenglon, Pedido, RenglonDeRequisicion
from compras.tests import test_recepciones as de_recepciones
from compras.tests.utiles import (
    ahora_solo_con,
    arboleda,
    cantidad_en_el_pedido_nuevo,
    clave_en_el_pedido_nuevo,
    constructora_robledo,
    los_encinos,
    pedido_de_cemento_en_kilos,
    requisitar,
    varilla_en_los_dos,
)
from cuentas.acciones import Accion
from cuentas.tests.montos import muestra_monto
from obras import avisos
from obras.tests.utiles import con_rol, crear_administrador, crear_usuario
from presupuesto.publicacion import publicar, subir
from presupuesto.tests.utiles import archivo_sintetico, recursos_con
from tests.elementos import elemento, elementos, etiqueta, texto
from tests.envio import envio_al_abrir

pytestmark = pytest.mark.django_db

URGENTE = "Urgente: colado del lunes"

almacenista, foto = de_recepciones.almacenista, de_recepciones.foto


@pytest.fixture
def g():
    g = arboleda()
    g.obra.umbral_de_autorizacion = D("50000.00")
    g.obra.save()
    return g


@pytest.fixture
def admin():
    return crear_administrador()


@pytest.fixture
def robledo():
    return constructora_robledo()


@pytest.fixture
def cemex(g):
    return proveedores.obtener_o_dar_de_alta(g.compras, "Cemex")


def _cotizar(g, cemex, *precios, vigencia=None):
    """Cemex cotiza cada (clave, precio) en una sola cotización de hace 20 días, con esa
    vigencia."""
    cotizaciones.capturar(
        g.compras,
        g.obra,
        cemex,
        [Precio(g.insumo(clave), D(precio)) for clave, precio in precios],
        fecha=timezone.localdate() - datetime.timedelta(days=20),
        condiciones=Condiciones(vigencia=vigencia),
    )


def _cemento(g, cemex, precio, bultos="1"):
    """Requisita `bultos` de cemento y Cemex los cotiza a `precio`."""
    requisitar(g, (g.muros(1), "MAT-CEM", bultos))
    _cotizar(g, cemex, ("MAT-CEM", precio))


def _crear(g, cemex, robledo, **opciones):
    return pedidos.crear(
        g.compras, g.obra, cemex, robledo, pedidos.propuesta(g.obra, cemex), **opciones
    )


def _nada_pedido(g):
    """No quedó pedido ni nada apartado: lo requisitado sigue todo por pedir."""
    assert not Pedido.objects.exists()
    assert [(r.estado, r.por_pedir) for r in RenglonDeRequisicion.objects.all()] == [
        (EstadoDeRenglon.POR_PEDIR, D("1"))
    ]


# Sobre el umbral, el motivo es obligatorio; bajo el umbral no se pide.


def test_en_el_umbral_justo_y_sin_motivo_se_emite_con_folio(g, cemex, robledo):
    _cemento(g, cemex, "43103.45")

    pedido = _crear(g, cemex, robledo)

    assert pedido.total == D("50000.00")
    assert (pedido.estado, pedido.folio) == (EstadoDePedido.EMITIDO, "CA-1")


def test_un_centavo_sobre_el_umbral_y_sin_motivo_se_rechaza_sin_dejar_nada(g, cemex, robledo):
    _cemento(g, cemex, "43103.46")

    with pytest.raises(pedidos.PedidoRechazado, match="rebasa el umbral"):
        _crear(g, cemex, robledo)

    _nada_pedido(g)


def test_un_motivo_de_solo_espacios_se_rechaza(g, cemex, robledo):
    _cemento(g, cemex, "43103.46")

    with pytest.raises(pedidos.PedidoRechazado, match="rebasa el umbral"):
        _crear(g, cemex, robledo, motivo_de_autorizacion="   \n  ")

    _nada_pedido(g)


def test_con_motivo_queda_por_autorizar_con_ese_motivo(g, cemex, robledo):
    _cemento(g, cemex, "43103.46")

    pedido = _crear(g, cemex, robledo, motivo_de_autorizacion=f"  {URGENTE} ")

    pedido.refresh_from_db()
    assert pedido.total == D("50000.01")
    assert (pedido.estado, pedido.numero) == (EstadoDePedido.POR_AUTORIZAR, None)
    assert pedido.motivo_de_autorizacion == URGENTE


def test_bajo_el_umbral_el_motivo_no_se_guarda(g, cemex, robledo):
    _cemento(g, cemex, "43103.45")

    pedido = _crear(g, cemex, robledo, motivo_de_autorizacion=URGENTE)

    pedido.refresh_from_db()
    assert (pedido.estado, pedido.motivo_de_autorizacion) == (EstadoDePedido.EMITIDO, "")


# El ajuste de IVA cuenta para el umbral.


def test_sin_ajuste_de_iva_se_emite_sin_motivo(g, cemex, robledo):
    _cemento(g, cemex, "43103.45")

    pedido = _crear(g, cemex, robledo)

    assert (pedido.subtotal, pedido.iva, pedido.total) == (
        D("43103.45"),
        D("6896.55"),
        D("50000.00"),
    )
    assert pedido.estado == EstadoDePedido.EMITIDO


def test_con_un_centavo_de_ajuste_de_iva_pide_motivo(g, cemex, robledo):
    _cemento(g, cemex, "43103.45")

    with pytest.raises(pedidos.PedidoRechazado, match="rebasa el umbral"):
        _crear(g, cemex, robledo, ajuste_de_iva=D("0.01"))
    _nada_pedido(g)

    pedido = _crear(g, cemex, robledo, ajuste_de_iva=D("0.01"), motivo_de_autorizacion=URGENTE)
    assert (pedido.total, pedido.estado) == (D("50000.01"), EstadoDePedido.POR_AUTORIZAR)


# En la pantalla del pedido nuevo: sin motivo regresa con el aviso en su campo y lo capturado.


def _valor_del_campo(html: str, nombre: str) -> str:
    """El `value` con que la pantalla pinta el campo `nombre`."""
    campo = re.search(rf'<input[^>]*name="{re.escape(nombre)}"[^>]*>', html)
    assert campo is not None, f"No hay campo {nombre}."
    return re.search(r'value="([^"]*)"', campo.group(0)).group(1)


def test_el_pedido_nuevo_sin_motivo_regresa_con_lo_capturado_y_con_el_motivo_se_crea(
    client, g, cemex, robledo
):
    """Se piden 3 de los 5 bultos por pedir, a $20,000.00: $69,600.00 con IVA. El formulario
    abre con los 5; al regresar trae los 3 que se escribieron."""
    _cemento(g, cemex, "20000", bultos="5")
    (renglon,) = RenglonDeRequisicion.objects.all()
    campo = cantidad_en_el_pedido_nuevo(renglon)

    url = reverse("compras:nuevo_pedido", args=[g.obra.pk]) + f"?proveedor={cemex.pk}"
    client.force_login(g.compras)
    datos = {
        "token": envio_al_abrir(client, url)["token"][0],
        "empresa": robledo.pk,
        "condiciones": "Entrega en obra",
        campo: "3",
        f"iva-{clave_en_el_pedido_nuevo(renglon.insumo)}": "16",
    }

    respuesta = client.post(url, datos)

    assert respuesta.status_code == 200
    # El aviso va en su campo, no arriba con los del pedido: la etiqueta y la ayuda del campo
    # también dicen «rebasa el umbral», así que se busca lo que solo dice el aviso.
    assert "escribe por qué" in elemento(respuesta.text, "[data-motivo-de-autorizacion]")
    assert "escribe por qué" not in elemento(respuesta.text, "[data-errores-del-pedido]")
    assert respuesta.context["form"]["condiciones"].value() == "Entrega en obra"
    assert _valor_del_campo(respuesta.text, campo) == "3"
    assert _valor_del_campo(client.get(url).text, campo) == "5"  # control: abre con lo por pedir
    assert not Pedido.objects.exists()

    respuesta = client.post(url, {**datos, "motivo_de_autorizacion": URGENTE})

    pedido = Pedido.objects.get()
    assert respuesta.status_code == 302
    assert (pedido.estado, pedido.motivo_de_autorizacion, pedido.total) == (
        EstadoDePedido.POR_AUTORIZAR,
        URGENTE,
        D("69600.00"),
    )


def _nuevo_pedido(client, usuario, g, cemex) -> str:
    client.force_login(usuario)
    url = reverse("compras:nuevo_pedido", args=[g.obra.pk]) + f"?proveedor={cemex.pk}"
    respuesta = client.get(url)
    assert respuesta.status_code == 200
    return respuesta.text


@pytest.mark.parametrize(
    ("precio", "avisa"),
    [("20000", True), ("200", False)],
    ids=["5-bultos-a-20-mil-rebasan", "5-bultos-a-200-no"],
)
def test_el_pedido_nuevo_avisa_antes_de_enviar_si_rebasa_el_umbral(
    client, g, cemex, robledo, precio, avisa
):
    """Historia 4 de la spec: con el total con que abre (5 bultos: $116,000.00 o $1,160.00 con
    IVA), el aviso junto al motivo sale o va escondido; static/js/total-del-pedido.js lo sigue con
    el umbral de la obra, que va en el total."""
    _cemento(g, cemex, precio, bultos="5")

    pantalla = _nuevo_pedido(client, g.compras, g, cemex)

    aviso = etiqueta(elemento(pantalla, "[data-motivo-de-autorizacion]"), "[data-rebasa-el-umbral]")
    assert ("hidden" not in aviso) is avisa
    assert 'data-umbral="50000.00"' in etiqueta(pantalla, "[data-total-del-pedido]")


def test_sin_ver_costos_el_pedido_nuevo_no_trae_el_umbral(client, g, cemex, robledo):
    """El umbral es un monto, y el total no se ve: el motivo se pide al enviar."""
    _cemento(g, cemex, "20000", bultos="5")
    sin_costos = ahora_solo_con(g.compras, g.obra, Accion.VER_PEDIDOS, Accion.EDITAR_PEDIDOS)

    pantalla = _nuevo_pedido(client, sin_costos, g, cemex)

    assert "Por qué rebasa el umbral" in elemento(pantalla, "[data-motivo-de-autorizacion]")
    assert "data-rebasa-el-umbral" not in pantalla
    assert "data-umbral" not in pantalla
    assert not muestra_monto(pantalla, D("50000.00"))


# Dirección ve el motivo y cuánto rebasa, y las señales solo informan.
#
# El pedido de $58,000.00: 100 bultos de cemento a $210.00 (5 % sobre los $200.00 de Opus) y
# 100 m3 de arena a $290.00 (bajo los $300.00 de Opus): $50,000.00 más $8,000.00 de IVA.


def _de_58_mil(g, cemex, robledo, **opciones):
    requisitar(g, (g.muros(1), "MAT-CEM", "100"), (g.muros(1), "MAT-ARE", "100"))
    _cotizar(g, cemex, ("MAT-CEM", "210"), ("MAT-ARE", "290"))
    return _crear(g, cemex, robledo, motivo_de_autorizacion=URGENTE, **opciones)


def _pantalla(client, usuario, pedido):
    client.force_login(usuario)
    pantalla = client.get(reverse("compras:pedido", args=[pedido.pk]))
    assert pantalla.status_code == 200
    return pantalla


def _autorizacion(client, usuario, pedido):
    return elemento(_pantalla(client, usuario, pedido).text, "[data-autorizacion]")


def test_direccion_ve_el_motivo_cuanto_rebasa_y_el_precio_sobre_opus(client, g, cemex, robledo):
    pedido = _de_58_mil(g, cemex, robledo)
    assert pedido.total == D("58000.00")

    seccion = _autorizacion(client, g.direccion, pedido)

    assert URGENTE in elemento(seccion, "[data-motivo]")
    assert "rebasa por $8,000.00" in elemento(seccion, "[data-rebasa]")
    senales = elemento(seccion, "[data-senales]")
    assert "Cemento gris" in senales and "+5 %" in senales
    assert "$10.00 más por bulto" in senales  # la diferencia
    assert "$210.00" in senales and "$200.00" in senales
    assert "Arena" not in senales  # bajo el costo de Opus, sin señal
    assert reverse("compras:autorizar_pedido", args=[pedido.pk]) in seccion


def test_lo_que_rebasa_no_resta_el_ajuste_de_iva(client, g, cemex, robledo):
    """El umbral cuenta el IVA a 16 % sin restar el ajuste (ADR 0036): el total baja a $57,987.66,
    pero para el umbral cuenta $58,000.00, y la sección lo dice."""
    pedido = _de_58_mil(g, cemex, robledo, ajuste_de_iva=D("-12.34"))
    assert pedido.total == D("57987.66")

    seccion = _autorizacion(client, g.direccion, pedido)

    assert "rebasa por $8,000.00" in elemento(seccion, "[data-rebasa]")
    assert texto(elemento(seccion, "[data-valor-del-umbral]")) == (
        "Total del pedido $57,987.66; para el umbral cuenta $58,000.00, con IVA de 16 % y sin "
        "restar ajustes."
    )


def test_si_el_umbral_sube_despues_ya_no_lo_rebasa(client, g, cemex, robledo):
    """El pedido de $58,000.00 sigue por autorizar, y la obra sube su umbral a $60,000.00: no
    rebasa por -$2,000.00."""
    pedido = _de_58_mil(g, cemex, robledo)
    g.obra.umbral_de_autorizacion = D("60000.00")
    g.obra.save()

    seccion = _autorizacion(client, g.direccion, pedido)

    rebasa = texto(elemento(seccion, "[data-rebasa]"))
    assert rebasa == "ya no lo rebasa: el umbral cambió después de crearlo"
    assert URGENTE in elemento(seccion, "[data-motivo]")  # control: la sección sí se pinta


def test_la_senal_compara_en_la_unidad_en_que_se_pidio(client, g, cemex, robledo):
    """El cemento pedido en kilos (1 kilo = 0.02 bulto) a $4.10: los $200.00 por bulto de Opus
    son $4.00 por kilo, y el precio va 2.5 % arriba, con su decimal."""
    pedido = pedido_de_cemento_en_kilos(g, cemex, robledo, bultos="300")
    assert (pedido.subtotal, pedido.estado) == (D("61500.00"), EstadoDePedido.POR_AUTORIZAR)

    senales = texto(elemento(_autorizacion(client, g.direccion, pedido), "[data-senales]"))

    assert senales == (
        "Cemento gris: +2.5 % sobre el costo de Opus, $0.10 más por kilo ($4.10 contra $4.00)"
    )


def test_la_senal_dice_los_precios_unitarios_con_sus_cuatro_decimales(client, g, cemex, robledo):
    """El cemento en kilos de 0.02001 bulto a $4.1049: los $200.00 por bulto de Opus son $4.002 por
    kilo. A centavos se leería «$0.10 más por kilo ($4.10 contra $4.00)». Lo que rebasa el umbral es
    un importe: sigue a centavos."""
    cemento = g.insumo("MAT-CEM")
    kilo = unidades.definir(g.compras, cemento, "kilo", D("0.02001"))
    requisitar(g, (g.muros(1), "MAT-CEM", "300"))
    cotizaciones.capturar(g.compras, g.obra, cemex, [Precio(cemento, D("4.1049"), kilo)])
    pedido = _crear(g, cemex, robledo, motivo_de_autorizacion=URGENTE)

    seccion = _autorizacion(client, g.direccion, pedido)

    assert texto(elemento(seccion, "[data-senales]")) == (
        "Cemento gris: +2.6 % sobre el costo de Opus, $0.1029 más por kilo ($4.1049 contra $4.002)"
    )
    rebasa = texto(elemento(seccion, "[data-rebasa]"))
    assert re.fullmatch(r"rebasa por \$[\d,]+\.\d\d", rebasa), rebasa


def test_lo_que_no_llega_a_la_decima_no_se_lee_cero_por_ciento(client, g, cemex, robledo):
    """El cemento a $200.01 contra los $200.00 de Opus: 0.005 % más caro, que a un decimal se
    leería «+0 %»."""
    _cemento(g, cemex, "200.01", bultos="300")
    pedido = _crear(g, cemex, robledo, motivo_de_autorizacion=URGENTE)

    senales = texto(elemento(_autorizacion(client, g.direccion, pedido), "[data-senales]"))

    assert senales == (
        "Cemento gris: +0.005 % sobre el costo de Opus, $0.01 más por bulto ($200.01 contra "
        "$200.00)"
    )


def test_con_dos_presupuestos_la_senal_compara_con_el_promedio_de_sus_costos(client):
    """La varilla a $21,500.00 la TON, media para la vivienda (su costo de Opus, 20,000.00) y media
    para la urbanización (22,000.00): un solo insumo del pedido, cuyo costo es 21,000.00, el
    promedio por lo pedido en cada uno. Contra el primer renglón sería +7.5 %; contra el último, no
    habría señal."""
    e = los_encinos()
    e.obra.umbral_de_autorizacion = D("1000")
    e.obra.save()
    pedido = varilla_en_los_dos(e, constructora_robledo(), "21500", motivo_de_autorizacion=URGENTE)
    assert pedido.estado == EstadoDePedido.POR_AUTORIZAR

    senales = texto(elemento(_autorizacion(client, e.direccion, pedido), "[data-senales]"))

    assert senales == (
        "Varilla corrugada: +2.4 % sobre el costo de Opus, $500.00 más por TON ($21,500.00 contra "
        "$21,000.00)"
    )


def test_un_precio_igual_al_de_opus_no_lleva_senal(client, g, cemex, robledo):
    requisitar(g, (g.muros(1), "MAT-CEM", "300"), (g.muros(1), "MAT-ARE", "1"))
    _cotizar(g, cemex, ("MAT-CEM", "210"), ("MAT-ARE", "300"))
    pedido = _crear(g, cemex, robledo, motivo_de_autorizacion=URGENTE)

    senales = elemento(_autorizacion(client, g.direccion, pedido), "[data-senales]")

    assert "Cemento gris" in senales  # control: la del cemento sí sale
    assert "Arena" not in senales


def test_la_senal_usa_el_costo_de_opus_de_cuando_se_creo_el_pedido(client, g, cemex, robledo):
    """Con el pedido creado, una versión sube el cemento a $220.00: la señal sigue en +5 % sobre
    los $200.00 que guardó el renglón, como su ahorro de compra."""
    pedido = _de_58_mil(g, cemex, robledo)
    admin = crear_administrador("admin-de-la-version-2")
    v2 = archivo_sintetico(recursos=recursos_con("MAT-CEM", CostoUnitario=D("220")))
    publicar(admin, subir(admin, g.obra, "v2.json.gz", v2))

    pantalla = _pantalla(client, g.direccion, pedido).text

    senales = elemento(elemento(pantalla, "[data-autorizacion]"), "[data-senales]")
    assert "Cemento gris" in senales and "+5 %" in senales and "$200.00" in senales
    # Las cotizaciones del insumo comparan con el costo de hoy, y lo dicen: 210 contra 220.
    (del_cemento,) = [
        d for d in elementos(pantalla, "[data-detalle-del-insumo]") if "Cemento gris" in d
    ]
    assert "Opus vigente -4.5 %" in texto(elemento(del_cemento, "[data-ofertas]"))


def test_la_cotizacion_vencida_lleva_senal_y_la_vigente_hasta_hoy_no(client, g, cemex, robledo):
    hoy = timezone.localdate()
    requisitar(g, (g.muros(1), "MAT-CEM", "300"), (g.muros(1), "MAT-ARE", "1"))
    _cotizar(g, cemex, ("MAT-CEM", "190"), vigencia=hoy - datetime.timedelta(days=1))
    _cotizar(g, cemex, ("MAT-ARE", "290"), vigencia=hoy)
    pedido = _crear(g, cemex, robledo, motivo_de_autorizacion=URGENTE)

    senales = elemento(_autorizacion(client, g.direccion, pedido), "[data-senales]")

    assert "Cemento gris" in senales and "vencida" in senales
    assert "Arena" not in senales


def test_bajo_el_umbral_un_precio_20_por_ciento_sobre_opus_se_emite(g, cemex, robledo):
    _cemento(g, cemex, "240", bultos="10")

    pedido = _crear(g, cemex, robledo)

    assert (pedido.estado, pedido.folio) == (EstadoDePedido.EMITIDO, "CA-1")


def test_por_autorizar_el_motivo_se_lee_una_sola_vez(client, g, cemex, robledo):
    """Mientras está por autorizar se lee en su sección; al lado, con las condiciones, no."""
    pedido = _de_58_mil(g, cemex, robledo, condiciones="Entrega en obra")

    pantalla = _pantalla(client, g.direccion, pedido).text

    assert URGENTE in elemento(pantalla, "[data-autorizacion]")
    al_lado = elemento(pantalla, "[data-motivos-del-pedido]")
    assert "Entrega en obra" in al_lado  # control: el bloque del lado sí sale
    assert "Por qué rebasa el umbral" not in al_lado
    assert pantalla.count(URGENTE) == 1


def test_por_autorizar_y_sin_condiciones_no_sale_el_bloque_del_lado(client, g, cemex, robledo):
    pedido = _de_58_mil(g, cemex, robledo)

    pantalla = _pantalla(client, g.direccion, pedido).text

    assert URGENTE in elemento(pantalla, "[data-autorizacion]")  # control
    assert "data-motivos-del-pedido" not in pantalla


def test_el_por_autorizar_de_antes_del_motivo_dice_que_no_lo_trae(client, g, cemex, robledo):
    """Los pedidos que ya estaban por autorizar cuando el motivo se volvió obligatorio no lo
    traen: la sección lo dice en lugar de dejar el renglón vacío."""
    pedido = _de_58_mil(g, cemex, robledo)
    Pedido.objects.filter(pk=pedido.pk).update(motivo_de_autorizacion="")

    seccion = _autorizacion(client, g.direccion, pedido)

    assert texto(elemento(seccion, "[data-motivo]")) == "Sin motivo: se creó antes de pedirlo."
    assert "rebasa por $8,000.00" in elemento(seccion, "[data-rebasa]")  # control


# Sin ver costos, el motivo sí y las cifras no.


def test_sin_ver_costos_se_ve_el_motivo_sin_cifras(client, g, admin, cemex, robledo):
    pedido = _de_58_mil(g, cemex, robledo)
    ve_pedidos = con_rol(admin, crear_usuario("ve-pedidos"), g.obra, Accion.VER_PEDIDOS)

    seccion = _autorizacion(client, ve_pedidos, pedido)

    montos = (D("8000.00"), D("210.00"), D("200.00"))
    assert URGENTE in seccion
    assert "Cemento gris" in elemento(seccion, "[data-senales]")
    assert not any(muestra_monto(seccion, monto) for monto in montos)
    assert "+5 %" not in seccion
    assert "$" not in seccion
    # Control: quien ve costos ve los tres.
    seccion = _autorizacion(client, g.direccion, pedido)
    assert URGENTE in seccion and "+5 %" in seccion
    assert all(muestra_monto(seccion, monto) for monto in montos)


def test_sin_ver_costos_las_cifras_no_llegan_a_la_plantilla(client, g, admin, cemex, robledo):
    """README «Convenciones»: los montos que el usuario no debe ver no se pasan a la plantilla."""
    pedido = _de_58_mil(g, cemex, robledo)
    ve_pedidos = con_rol(admin, crear_usuario("ve-pedidos"), g.obra, Accion.VER_PEDIDOS)

    def cifras(usuario) -> tuple:
        para_autorizar = _pantalla(client, usuario, pedido).context["para_autorizar"]
        (senal,) = para_autorizar.sobre_opus
        assert senal.descripcion == "Cemento gris"
        return para_autorizar.rebasa, senal.fraccion, senal.precio, senal.costo_de_opus

    assert cifras(ve_pedidos) == (None, None, None, None)
    # Control: a quien ve costos sí le llegan.
    assert cifras(g.direccion) == (D("8000.00"), D("0.05"), D("210.00"), D("200.00"))


# El aviso dice que rebasa el umbral, sin el motivo ni montos.


def test_el_aviso_dice_que_rebasa_el_umbral_sin_el_motivo_ni_montos(g, cemex, robledo):
    _cemento(g, cemex, "43103.46")

    _crear(g, cemex, robledo, motivo_de_autorizacion="Urgente $9,999")

    (texto,) = [
        r.aviso.texto for r in avisos.bandeja(g.direccion) if "por autorizar" in r.aviso.texto
    ]
    assert "rebasa el umbral de la obra" in texto
    assert "Urgente" not in texto
    assert "$" not in texto


# El motivo se conserva.


def test_autorizado_el_pedido_emitido_sigue_mostrando_el_motivo(client, g, cemex, robledo):
    pedido = _de_58_mil(g, cemex, robledo)
    pedidos.autorizar(g.direccion, pedido)
    client.force_login(g.compras)

    pantalla = client.get(reverse("compras:pedido", args=[pedido.pk])).text

    assert "data-autorizacion" not in pantalla  # ya no está por autorizar
    motivos = elemento(pantalla, "[data-motivos-del-pedido]")
    assert "Por qué rebasa el umbral" in motivos and URGENTE in motivos


def test_rechazado_muestra_los_dos_motivos_cada_uno_con_su_etiqueta(client, g, cemex, robledo):
    pedido = _de_58_mil(g, cemex, robledo)
    pedidos.rechazar(g.direccion, pedido, "Pide otra cotización")
    client.force_login(g.compras)

    motivos = elemento(
        client.get(reverse("compras:pedido", args=[pedido.pk])).text, "[data-motivos-del-pedido]"
    )

    assert URGENTE in elemento(motivos, "[data-motivo-de-autorizacion]")
    assert "Por qué rebasa el umbral" in motivos
    rechazo = elemento(motivos, "[data-motivo-de-resolucion]")
    assert "Pide otra cotización" in rechazo
    assert "Motivo del rechazo" in motivos


def _motivos_del_pedido(client, usuario, pedido) -> str:
    return elemento(_pantalla(client, usuario, pedido).text, "[data-motivos-del-pedido]")


def test_cancelado_rotula_el_motivo_de_la_cancelacion(client, g, cemex, robledo):
    pedido = _de_58_mil(g, cemex, robledo)
    pedidos.cancelar(g.compras, pedido, "Se pidió dos veces")

    motivos = _motivos_del_pedido(client, g.compras, pedido)

    assert "Se pidió dos veces" in elemento(motivos, "[data-motivo-de-resolucion]")
    assert "Motivo de la cancelación" in motivos
    assert "Motivo del rechazo" not in motivos and "Motivo del cierre" not in motivos


def test_cerrado_con_faltante_rotula_el_motivo_del_cierre(
    client, g, cemex, robledo, almacenista, foto
):
    _cemento(g, cemex, "200", bultos="10")
    pedido = _crear(g, cemex, robledo)
    (renglon,) = pedido.renglones.all()
    recepciones.recibir(almacenista, pedido, {renglon: D("4")}, ficha_de_la_foto=foto(pedido))
    recepciones.cerrar_con_faltante(g.compras, pedido, "Ya no hay en la región")

    motivos = _motivos_del_pedido(client, g.compras, pedido)

    assert "Ya no hay en la región" in elemento(motivos, "[data-motivo-de-resolucion]")
    assert "Motivo del cierre" in motivos
    assert "Motivo de la cancelación" not in motivos and "Motivo del rechazo" not in motivos
