"""El monto de un contrato con contratista conserva lo devengado por lo que salió de su alcance
(ADR 0021): lo que sigue va de su paso base a 100 % y lo que salió, con el paso con que salió. Así
el saldo por ejercer dice lo que falta y la amortización no se acelera."""

import datetime
import re
from decimal import Decimal as D

import pytest
from django.urls import reverse

from avance.tests.utiles import el_maistro
from cuentas.models import Rol
from cuentas.tests.montos import muestra_monto
from obras.asignaciones import asignar_rol
from obras.tests.utiles import crear_usuario
from presupuesto import partidas, vigente
from presupuesto.tests import opus_sintetico
from presupuesto.tests.utiles import de_otro_archivo, publicar_sintetico, renglon_de_opus
from subcontratos import contratos, estimaciones
from subcontratos.models import EstadoDeCambio
from subcontratos.tests.utiles import (
    autorizado,
    con_alcance,
    contrato,
    en_lotes,
    estimacion_autorizada,
)
from tests.elementos import elemento, elementos
from tests.fotos_de_avance import capturar_con_foto

pytestmark = pytest.mark.django_db

MENOS = "\N{MINUS SIGN}"
OTRO_ARCHIVO = "7E2A9C4B-0000-4000-8000-0000000000BB"  # ni el sintético ni el de `accesos`


def _hoy(time_machine, dia: int):
    """Las 22 h de ese día en la obra: en UTC ya es el siguiente."""
    time_machine.move_to(datetime.datetime(2026, 10, dia + 1, 4, tzinfo=datetime.UTC), tick=False)


def _url(nombre, *args):
    return reverse(f"subcontratos:{nombre}", args=args)


def _texto(html: str) -> str:
    return " ".join(re.sub(r"<[^>]+>", " ", html).split())


def _cifra(html: str, marca: str) -> str:
    """Lo que dice el renglón de la carátula con esa marca, como se lee."""
    return _texto(elemento(html, f"[data-{marca}]"))


@pytest.fixture
def de_100_000(obra, control, direccion, muros, time_machine):
    """Muro PB a 40,000 en el edificio 1 y Muro N3, dos lotes de 30,000, con anticipo de 20,000,
    autorizado el día 5: antes de lo que capturan las pruebas, para que su periodo propuesto, que
    termina hoy o antes, lo alcance."""
    _hoy(time_machine, 5)
    elegido = contrato(obra, control)
    con_alcance(elegido, muros["Muro PB"], D("40000"), 1)
    con_alcance(elegido, muros["Muro N3"], D("30000"), 1, 2)
    contratos.editar(elegido, contratos.Anticipo(D("20000"), datetime.date(2026, 10, 5)))
    return autorizado(elegido, control, direccion)


@pytest.fixture
def capturar(archivos_en_memoria, residente, obra):
    def a_paso(partidas, paso, **datos):
        capturar_con_foto(
            archivos_en_memoria, residente, obra, partidas, paso, maistro=el_maistro(obra), **datos
        )

    return a_paso


@pytest.fixture
def sin_costos(obra, direccion):
    """Quien ve los contratos con contratistas de la obra sin ver costos."""
    usuario = crear_usuario("sin-costos")
    rol = Rol.objects.create(nombre="Solo contratos", permisos=["subcontratos.ver"])
    asignar_rol(direccion, usuario, rol, obra)
    return usuario


@pytest.fixture
def sacar(control, direccion):
    def del_contrato(elegido, partidas):
        cambio = contratos.proponer_cambio(control, elegido, "Sale", contratos.Sale(partidas))
        contratos.autorizar_cambio(direccion, cambio)

    return del_contrato


@pytest.mark.parametrize(
    "paso, monto", [(100, D("100000")), (50, D("70000")), (0, D("40000"))], ids=str
)
def test_lo_que_sale_cuenta_lo_devengado_con_el_paso_con_que_salio(
    de_100_000, muros, capturar, sacar, time_machine, paso, monto
):
    _hoy(time_machine, 6)
    n3 = en_lotes(muros["Muro N3"], 1, 2)
    if paso:
        capturar(n3, paso)
    assert contratos.monto(de_100_000) == D("100000")  # control: antes de salir, desde su base 0

    _hoy(time_machine, 7)
    sacar(de_100_000, n3)

    assert contratos.monto(de_100_000) == monto


def test_lo_que_sale_con_la_mitad_estimada_cuenta_desde_el_dia_que_sale_y_no_se_mueve_al_cobrarlo(
    control, direccion, de_100_000, muros, capturar, sacar, time_machine
):
    n3 = en_lotes(muros["Muro N3"], 1, 2)
    _hoy(time_machine, 6)
    capturar(n3, 50)
    estimacion_autorizada(de_100_000, control, direccion)
    _hoy(time_machine, 7)
    capturar(n3, 100)
    sacar(de_100_000, n3)

    assert contratos.monto(de_100_000) == D("100000")

    _hoy(time_machine, 8)
    borrador = estimaciones.borrador(de_100_000)
    assert borrador.caratula.monto == D("100000")
    assert borrador.importe == D("30000.00")  # el resto
    assert borrador.caratula.actual.amortizacion.aplicada == D("6000.00")  # 20 % de lo que cobra
    estimacion_autorizada(de_100_000, control, direccion)

    assert contratos.monto(de_100_000) == D("100000")


def test_lo_que_salio_va_al_precio_con_que_se_estima_aunque_cambie_despues(
    control, direccion, de_100_000, muros, capturar, sacar, time_machine
):
    n3 = muros["Muro N3"]
    _hoy(time_machine, 6)
    capturar(en_lotes(n3, 1, 2), 50)
    _hoy(time_machine, 7)
    sacar(de_100_000, en_lotes(n3, 1, 2))
    assert contratos.monto(de_100_000) == D("70000")

    cambio = contratos.proponer_cambio(
        control, de_100_000, "Precio de lo que salió", contratos.Precio(n3.clave, D("20000"))
    )
    contratos.autorizar_cambio(direccion, cambio)

    assert contratos.monto(de_100_000) == D("60000")  # 40,000 más dos mitades de 20,000
    assert estimaciones.borrador(de_100_000).importe == D("20000.00")  # la regla del borrador


def test_lo_devengado_de_lo_que_salio_se_redondea_a_centavos_por_cada_uno(
    obra, control, direccion, muros, capturar, sacar, time_machine
):
    n3 = muros["Muro N3"]
    elegido = autorizado(
        con_alcance(contrato(obra, control), n3, D("333.33"), 1, 2), control, direccion
    )
    _hoy(time_machine, 6)
    capturar(en_lotes(n3, 1, 2), 25)
    _hoy(time_machine, 7)
    sacar(elegido, en_lotes(n3, 1, 2))

    # 83.3325 de cada uno son 83.33; el total sin redondear daría 166.67.
    assert contratos.monto(elegido) == D("166.66")


def test_lo_que_sale_por_debajo_de_su_paso_base_resta_lo_que_bajo(
    obra, control, direccion, muros, capturar, sacar, time_machine
):
    pb, n1 = muros["Muro PB"], muros["Muro N1"]
    _hoy(time_machine, 6)
    capturar(en_lotes(pb, 1), 50)
    elegido = contrato(obra, control)
    con_alcance(elegido, pb, D("1000"), 1)
    autorizado(con_alcance(elegido, n1, D("700"), 1), control, direccion)
    _hoy(time_machine, 7)
    capturar(en_lotes(pb, 1), 25, motivo="Se demolió")
    _hoy(time_machine, 8)
    sacar(elegido, en_lotes(pb, 1))

    assert contratos.monto(elegido) == D("450")  # 700 de lo que sigue, menos 250 que bajó


def test_la_caratula_del_borrador_de_la_e2_amortiza_y_dice_el_saldo_con_lo_que_salio(
    client, control, direccion, de_100_000, muros, capturar, sacar, time_machine
):
    n3 = en_lotes(muros["Muro N3"], 1, 2)
    _hoy(time_machine, 6)
    capturar(n3, 100)
    estimacion_autorizada(de_100_000, control, direccion)  # 60,000 y amortiza 12,000
    _hoy(time_machine, 7)
    sacar(de_100_000, n3)
    _hoy(time_machine, 8)
    capturar(en_lotes(muros["Muro PB"], 1), 25)  # 10,000 más
    client.force_login(control)

    html = client.get(_url("borrador", de_100_000.pk)).text

    assert _cifra(html, "monto-del-contrato") == "$100,000.00"
    assert _cifra(html, "importe-acumulado") == "$70,000.00"
    assert _cifra(html, "saldo-por-ejercer") == "$30,000.00"
    assert _cifra(html, "amortizacion") == f"{MENOS}$2,000.00"
    assert _cifra(html, "saldo-por-amortizar") == "$6,000.00"


def test_una_estimacion_ya_enviada_conserva_lo_que_congelo_aunque_salga_algo_despues(
    client, control, direccion, de_100_000, muros, capturar, sacar, time_machine
):
    n3 = en_lotes(muros["Muro N3"], 1, 2)
    _hoy(time_machine, 6)
    capturar(n3, 50)
    primera = estimacion_autorizada(de_100_000, control, direccion)  # 30,000 y amortiza 6,000
    _hoy(time_machine, 7)
    sacar(de_100_000, n3)
    client.force_login(control)

    congelada = client.get(_url("estimacion", primera.pk)).text

    assert _cifra(congelada, "monto-del-contrato") == "$100,000.00"
    assert _cifra(congelada, "importe-acumulado") == "$30,000.00"
    assert _cifra(congelada, "saldo-por-ejercer") == "$70,000.00"
    assert _cifra(congelada, "amortizacion") == f"{MENOS}$6,000.00"
    assert _cifra(congelada, "saldo-por-amortizar") == "$14,000.00"
    # Control: el contrato de hoy sí es otro, y es el que usa el borrador siguiente.
    siguiente = client.get(_url("borrador", de_100_000.pk)).text
    assert _cifra(siguiente, "monto-del-contrato") == "$70,000.00"
    assert _cifra(siguiente, "saldo-por-ejercer") == "$40,000.00"


def _bajar_el_precio(client, elegido, posicion, precio, lotes, control, direccion):
    """Por la pantalla del renglón: control de obra lo propone y dirección lo autoriza."""
    client.force_login(control)
    client.post(
        _url("renglon", elegido.pk, posicion.clave),
        {
            "precio": precio,
            "lote": [f"{p.pk}:{p.lote_id}" for p in lotes],
            "descripcion": "Se renegoció el precio",
        },
    )
    cambio = elegido.cambios.get(estado=EstadoDeCambio.POR_AUTORIZAR)
    client.force_login(direccion)
    assert client.post(_url("autorizar_cambio", cambio.pk)).status_code == 302
    cambio.refresh_from_db()
    assert cambio.estado == EstadoDeCambio.AUTORIZADO  # no se bloquea
    client.force_login(control)


def test_bajar_el_precio_de_lo_ya_estimado_deja_el_saldo_negativo_y_lo_dice_en_el_borrador(
    client, obra, control, direccion, muros, capturar, time_machine
):
    pb = muros["Muro PB"]
    _hoy(time_machine, 5)
    elegido = autorizado(con_alcance(contrato(obra, control), pb, D("1000"), 1), control, direccion)
    _hoy(time_machine, 6)
    capturar(en_lotes(pb, 1), 100)
    estimacion_autorizada(elegido, control, direccion)
    client.force_login(control)
    al_estimar = client.get(_url("borrador", elegido.pk)).text
    assert _cifra(al_estimar, "saldo-por-ejercer") == "$0.00"  # control: cero no lleva el texto

    _hoy(time_machine, 7)
    _bajar_el_precio(client, elegido, pb, "800", en_lotes(pb, 1), control, direccion)

    html = client.get(_url("borrador", elegido.pk)).text
    assert _cifra(html, "monto-del-contrato") == "$800.00"
    assert _cifra(html, "importe-acumulado") == "$1,000.00"
    assert _cifra(html, "saldo-por-ejercer") == f"{MENOS}$200.00 se le estimó más que el monto"


def test_el_saldo_negativo_tambien_se_dice_en_la_pantalla_imprimible_y_el_positivo_no(
    client, obra, control, direccion, muros, capturar, time_machine
):
    pb, n1 = muros["Muro PB"], muros["Muro N1"]
    _hoy(time_machine, 5)
    elegido = contrato(obra, control)
    con_alcance(elegido, pb, D("1000"), 1)
    autorizado(con_alcance(elegido, n1, D("500"), 1), control, direccion)
    _hoy(time_machine, 6)
    capturar(en_lotes(pb, 1), 100)
    primera = estimacion_autorizada(elegido, control, direccion)
    _hoy(time_machine, 7)
    _bajar_el_precio(client, elegido, pb, "800", en_lotes(pb, 1), control, direccion)

    # Control positivo: 1,300 de monto y 1,000 estimados, en las dos pantallas.
    con_saldo = client.get(_url("borrador", elegido.pk)).text
    assert _cifra(con_saldo, "saldo-por-ejercer") == "$300.00"
    assert "se le estimó más que el monto" not in con_saldo
    congelada = client.get(_url("estimacion", primera.pk)).text
    assert _cifra(congelada, "saldo-por-ejercer") == "$500.00"
    assert "se le estimó más que el monto" not in congelada

    _hoy(time_machine, 8)
    capturar(en_lotes(n1, 1), 100)
    segunda = estimaciones.enviar(control, elegido)

    imprimible = client.get(_url("estimacion", segunda.pk)).text
    assert _cifra(imprimible, "monto-del-contrato") == "$1,300.00"
    assert _cifra(imprimible, "importe-acumulado") == "$1,500.00"
    assert (
        _cifra(imprimible, "saldo-por-ejercer") == f"{MENOS}$200.00 se le estimó más que el monto"
    )


def _renglon_de(html: str, nombre: str) -> str:
    (renglon,) = [r for r in elementos(html, "[data-renglon]") if nombre in r]
    return renglon


def _quitadas(renglon: str) -> list[str]:
    return [_texto(q) for q in elementos(renglon, "[data-quitada]")]


def test_el_detalle_muestra_lo_devengado_de_lo_que_salio_y_lo_que_se_ve_suma_el_monto(
    client, control, de_100_000, muros, capturar, sacar, time_machine
):
    n3 = muros["Muro N3"]
    _hoy(time_machine, 6)
    capturar(en_lotes(n3, 1), 100)
    capturar(en_lotes(n3, 2), 50)
    _hoy(time_machine, 7)
    sacar(de_100_000, en_lotes(n3, 1, 2))
    client.force_login(control)

    html = client.get(_url("contrato", de_100_000.pk)).text

    de_n3, de_pb = _renglon_de(html, "Muro N3"), _renglon_de(html, "Muro PB")
    assert _quitadas(de_n3) == [
        "Salió Entrega de Edificio 1 el 7 Oct 2026 en 100 % · $30,000.00 devengados",
        "Salió Entrega de Edificio 2 el 7 Oct 2026 en 50 % · $15,000.00 devengados",
    ]
    assert _cifra(de_n3, "monto-del-renglon") == (
        "$45,000.00 incluye $45,000.00 devengados de lo que salió"
    )
    # Control: lo que sigue en el alcance, con base 0, solo lleva su precio.
    assert _cifra(de_pb, "monto-del-renglon") == "$40,000.00"
    assert muestra_monto(elemento(html, "[data-total-del-alcance]"), D("85000"))
    por_que = _texto(elemento(html, "[data-por-que-no-baja]"))
    assert "por lo devengado hasta el paso con que salió" in por_que


def test_el_renglon_con_una_parte_afuera_suma_lo_que_sigue_y_lo_devengado(
    client, obra, control, direccion, muros, capturar, sacar, time_machine
):
    pb = muros["Muro PB"]
    _hoy(time_machine, 6)
    capturar(en_lotes(pb, 1), 25)
    elegido = autorizado(
        con_alcance(contrato(obra, control), pb, D("1000"), 1, 2), control, direccion
    )
    _hoy(time_machine, 7)
    capturar(en_lotes(pb, 1), 75)
    _hoy(time_machine, 8)
    sacar(elegido, en_lotes(pb, 1))
    client.force_login(control)

    html = client.get(_url("contrato", elegido.pk)).text

    (renglon,) = elementos(html, "[data-renglon]")
    assert _quitadas(renglon) == [
        "Salió Entrega de Edificio 1 el 8 Oct 2026 en 75 % · $500.00 devengados"
    ]
    assert _cifra(renglon, "monto-del-renglon") == (
        "$1,500.00 incluye $500.00 devengados de lo que salió"
    )
    assert muestra_monto(elemento(html, "[data-total-del-alcance]"), D("1500"))


def test_lo_que_sale_sin_avance_no_lleva_devengado_en_el_detalle(
    client, control, de_100_000, muros, sacar, time_machine
):
    _hoy(time_machine, 7)
    sacar(de_100_000, en_lotes(muros["Muro N3"], 1))
    client.force_login(control)

    html = client.get(_url("contrato", de_100_000.pk)).text

    de_n3 = _renglon_de(html, "Muro N3")
    assert _quitadas(de_n3) == ["Salió Entrega de Edificio 1 el 7 Oct 2026 en 0 %"]  # sí salió
    assert _cifra(de_n3, "monto-del-renglon") == "$30,000.00"  # el edificio 2, que sigue
    assert elementos(html, "[data-por-que-no-baja]") == []


def test_lo_que_sale_por_debajo_de_su_paso_base_lleva_el_signo_antes_del_peso(
    client, obra, control, direccion, muros, capturar, sacar, time_machine
):
    pb, n1 = muros["Muro PB"], muros["Muro N1"]
    _hoy(time_machine, 6)
    capturar(en_lotes(pb, 1), 50)
    elegido = contrato(obra, control)
    con_alcance(elegido, pb, D("1000"), 1)
    autorizado(con_alcance(elegido, n1, D("700"), 1), control, direccion)
    _hoy(time_machine, 7)
    capturar(en_lotes(pb, 1), 25, motivo="Se demolió")
    _hoy(time_machine, 8)
    sacar(elegido, en_lotes(pb, 1))
    client.force_login(control)

    html = client.get(_url("contrato", elegido.pk)).text

    de_pb = _renglon_de(html, "Muro PB")
    assert _quitadas(de_pb) == [
        f"Salió Entrega de Edificio 1 el 8 Oct 2026 en 25 % · {MENOS}$250.00 devengados"
    ]
    assert _cifra(de_pb, "monto-del-renglon") == (
        f"{MENOS}$250.00 incluye {MENOS}$250.00 devengados de lo que salió"
    )
    assert muestra_monto(elemento(html, "[data-total-del-alcance]"), D("450"))


def test_sin_costos_el_detalle_dice_lo_que_salio_sin_ninguna_cifra(
    client, sin_costos, de_100_000, muros, capturar, sacar, time_machine
):
    n3 = en_lotes(muros["Muro N3"], 1, 2)
    _hoy(time_machine, 6)
    capturar(n3, 100)
    _hoy(time_machine, 7)
    sacar(de_100_000, n3)
    client.force_login(sin_costos)

    html = client.get(_url("contrato", de_100_000.pk)).text

    assert _quitadas(_renglon_de(html, "Muro N3"))[0] == (  # control positivo
        "Salió Entrega de Edificio 1 el 7 Oct 2026 en 100 %"
    )
    assert "30,000" not in html and "60,000" not in html
    assert "devengado" not in html
    assert elementos(html, "[data-por-que-no-baja]") == []


def _el_cambio(client, cambio) -> str:
    html = client.get(_url("contrato", cambio.contrato_id)).text
    return _texto(elemento(html, f"#cambio-{cambio.pk}"))


def test_el_cambio_por_autorizar_dice_lo_devengado_que_sigue_en_el_monto(
    client, control, direccion, de_100_000, muros, capturar, time_machine
):
    n3 = muros["Muro N3"]
    _hoy(time_machine, 6)
    capturar(en_lotes(n3, 1), 100)
    capturar(en_lotes(n3, 2), 50)
    _hoy(time_machine, 7)
    cambio = contratos.proponer_cambio(
        control, de_100_000, "Pasa a otro contratista", contratos.Sale(en_lotes(n3, 1, 2))
    )
    _hoy(time_machine, 9)
    capturar(en_lotes(n3, 2), 75)  # sale con lo validado al autorizarse, no al proponerse
    client.force_login(direccion)

    assert (
        "Sale «Muro N3» de Entrega de Edificio 1 y Entrega de Edificio 2: "
        "$52,500.00 ya devengados siguen en el monto"
    ) in _el_cambio(client, cambio)
    assert contratos.monto(de_100_000) == D("100000")  # aún no

    contratos.autorizar_cambio(direccion, cambio)

    assert contratos.monto(de_100_000) == D("92500")  # 40,000 y lo que el cambio decía
    ya_autorizado = _el_cambio(client, cambio)
    assert "Sale «Muro N3»" in ya_autorizado  # control: el cambio se sigue viendo…
    assert "ya devengados" not in ya_autorizado  # …y lo devengado ya lo dice su renglón


def test_el_cambio_por_autorizar_cuenta_lo_devengado_con_el_precio_que_trae(
    client, control, direccion, de_100_000, muros, capturar, time_machine
):
    n3 = muros["Muro N3"]
    _hoy(time_machine, 6)
    capturar(en_lotes(n3, 1), 100)
    _hoy(time_machine, 7)
    cambio = contratos.proponer_cambio(
        control,
        de_100_000,
        "Sale y se renegocia",
        contratos.Sale(en_lotes(n3, 1)),
        contratos.Precio(n3.clave, D("20000")),
    )
    client.force_login(direccion)

    assert (
        "Sale «Muro N3» de Entrega de Edificio 1: $20,000.00 ya devengados siguen en el monto"
    ) in _el_cambio(client, cambio)

    contratos.autorizar_cambio(direccion, cambio)

    assert contratos.monto(de_100_000) == D("80000")  # 40,000, el 2 a 20,000 y lo devengado


def test_el_cambio_por_autorizar_de_lo_que_bajo_de_su_paso_base_lleva_el_signo_antes_del_peso(
    client, obra, control, direccion, muros, capturar, time_machine
):
    pb, n1 = muros["Muro PB"], muros["Muro N1"]
    _hoy(time_machine, 6)
    capturar(en_lotes(pb, 1), 50)
    elegido = contrato(obra, control)
    con_alcance(elegido, pb, D("1000"), 1)
    autorizado(con_alcance(elegido, n1, D("700"), 1), control, direccion)
    _hoy(time_machine, 7)
    capturar(en_lotes(pb, 1), 25, motivo="Se demolió")
    cambio = contratos.proponer_cambio(control, elegido, "Sale", contratos.Sale(en_lotes(pb, 1)))
    client.force_login(direccion)

    assert (
        f"Sale «Muro PB» de Entrega de Edificio 1: {MENOS}$250.00 ya devengados siguen en el monto"
    ) in _el_cambio(client, cambio)


def test_el_cambio_rechazado_ya_no_habla_de_lo_devengado(
    client, control, direccion, de_100_000, muros, capturar, time_machine
):
    n3 = en_lotes(muros["Muro N3"], 1)
    _hoy(time_machine, 6)
    capturar(n3, 100)
    _hoy(time_machine, 7)
    cambio = contratos.proponer_cambio(control, de_100_000, "Sale", contratos.Sale(n3))
    client.force_login(direccion)
    assert "$30,000.00 ya devengados" in _el_cambio(client, cambio)  # control positivo

    contratos.rechazar_cambio(direccion, cambio, "No sale")

    texto = _el_cambio(client, cambio)
    assert "Sale «Muro N3»" in texto
    assert "devengados" not in texto


def test_el_cambio_por_autorizar_de_lo_que_no_tiene_avance_no_habla_de_devengado(
    client, control, direccion, de_100_000, muros, time_machine
):
    _hoy(time_machine, 7)
    cambio = contratos.proponer_cambio(
        control, de_100_000, "Sale", contratos.Sale(en_lotes(muros["Muro N3"], 1))
    )
    client.force_login(direccion)

    texto = _el_cambio(client, cambio)

    assert "Sale «Muro N3» de Entrega de Edificio 1" in texto  # control positivo
    assert "devengados" not in texto


def test_sin_costos_el_cambio_por_autorizar_dice_lo_que_sale_sin_ninguna_cifra(
    client, control, sin_costos, de_100_000, muros, capturar, time_machine
):
    n3 = en_lotes(muros["Muro N3"], 1)
    _hoy(time_machine, 6)
    capturar(n3, 100)
    _hoy(time_machine, 7)
    cambio = contratos.proponer_cambio(control, de_100_000, "Sale", contratos.Sale(n3))
    client.force_login(sin_costos)

    texto = _el_cambio(client, cambio)

    assert "Sale «Muro N3» de Entrega de Edificio 1" in texto  # control positivo
    assert "devengados" not in texto and "$" not in texto


# Lo que entra con un cambio por autorizar cuenta desde el paso de hoy de cada lote: el texto lo
# dice, y a quien ve costos, cuánto suman al monto (spec #579).


@pytest.fixture
def con_pb_fuera_al_50_en_el_2(obra, control, direccion, muros, capturar, time_machine):
    """Autorizado el día 5 con «Muro N1» a 700 en el Edificio 1; el día 6, «Muro PB» va al 50 %
    en el Edificio 2 y sin avance en el 3."""
    _hoy(time_machine, 5)
    elegido = con_alcance(contrato(obra, control), muros["Muro N1"], D("700"), 1)
    autorizado(elegido, control, direccion)
    _hoy(time_machine, 6)
    capturar(en_lotes(muros["Muro PB"], 2), 50)
    return elegido


# Como se lee lo que mete `_mete_pb` cuando el cambio ya no está por autorizar.
ENTRA_PB_SIN_SU_PASO = (
    "Entra «Muro PB» en Entrega de Edificio 2 y Entrega de Edificio 3 a $1,000.00 por lote"
)


def _mete_pb(control, elegido, muros):
    return contratos.proponer_cambio(
        control,
        elegido,
        "Entra Muro PB",
        contratos.Entra(muros["Muro PB"].clave, en_lotes(muros["Muro PB"], 2, 3), D("1000")),
    )


def test_el_cambio_por_autorizar_dice_desde_que_paso_cuentan_los_lotes_que_entran(
    client, control, direccion, con_pb_fuera_al_50_en_el_2, muros, time_machine
):
    _hoy(time_machine, 7)
    cambio = _mete_pb(control, con_pb_fuera_al_50_en_el_2, muros)
    client.force_login(direccion)

    assert (
        "Entra «Muro PB» en Entrega de Edificio 2 · desde 50 % hoy y Entrega de Edificio 3 "
        "a $1,000.00 por lote: suman $1,500.00 al monto"
    ) in _el_cambio(client, cambio)
    assert contratos.monto(con_pb_fuera_al_50_en_el_2) == D("700")  # aún no se aplica

    contratos.autorizar_cambio(direccion, cambio)

    assert contratos.monto(con_pb_fuera_al_50_en_el_2) == D("2200")  # sube lo que el texto decía
    html = client.get(_url("contrato", con_pb_fuera_al_50_en_el_2.pk)).text
    lotes = [_texto(lote) for lote in elementos(html, "[data-lote-del-alcance]")]
    assert "Entrega de Edificio 2 · base 50 % desde el 7 Oct 2026" in lotes
    ya_autorizado = _el_cambio(client, cambio)
    assert ENTRA_PB_SIN_SU_PASO in ya_autorizado
    assert "desde" not in ya_autorizado and "al monto" not in ya_autorizado


def test_el_cambio_rechazado_dice_lo_que_entra_sin_su_paso(
    client, control, direccion, con_pb_fuera_al_50_en_el_2, muros, time_machine
):
    _hoy(time_machine, 7)
    cambio = _mete_pb(control, con_pb_fuera_al_50_en_el_2, muros)
    client.force_login(direccion)

    contratos.rechazar_cambio(direccion, cambio, "No entra")

    texto = _el_cambio(client, cambio)
    assert ENTRA_PB_SIN_SU_PASO in texto
    assert "desde" not in texto and "al monto" not in texto


def test_lo_que_entra_cuenta_desde_el_paso_de_hoy_y_no_el_del_dia_en_que_se_propuso(
    client, control, direccion, con_pb_fuera_al_50_en_el_2, muros, capturar, time_machine
):
    _hoy(time_machine, 7)
    cambio = _mete_pb(control, con_pb_fuera_al_50_en_el_2, muros)
    _hoy(time_machine, 9)
    capturar(en_lotes(muros["Muro PB"], 2), 75)
    client.force_login(direccion)

    texto = _el_cambio(client, cambio)

    assert "Entrega de Edificio 2 · desde 75 % hoy y Entrega de Edificio 3" in texto
    assert "a $1,000.00 por lote: suman $1,250.00 al monto" in texto
    contratos.autorizar_cambio(direccion, cambio)
    assert contratos.monto(con_pb_fuera_al_50_en_el_2) == D("1950")  # 700 y los 1,250 que decía


def test_lo_que_entra_suma_con_el_precio_con_que_quedaria_su_renglon(
    client, obra, control, direccion, muros, capturar, time_machine
):
    pb = muros["Muro PB"]
    _hoy(time_machine, 5)
    elegido = con_alcance(contrato(obra, control), pb, D("1000"), 1)
    autorizado(elegido, control, direccion)
    _hoy(time_machine, 6)
    capturar(en_lotes(pb, 2), 50)
    cambio = contratos.proponer_cambio(
        control,
        elegido,
        "Entra y baja",
        contratos.Entra(pb.clave, en_lotes(pb, 2, 3)),
        contratos.Precio(pb.clave, D("800")),
    )
    client.force_login(direccion)

    assert (
        "Entra «Muro PB» en Entrega de Edificio 2 · desde 50 % hoy y Entrega de Edificio 3 "
        "a $800.00 por lote: suman $1,200.00 al monto"
    ) in _el_cambio(client, cambio)
    contratos.autorizar_cambio(direccion, cambio)
    assert contratos.monto(elegido) == D("2000")  # el 1 a 800 y los 1,200 que decía


def test_una_posicion_sin_lotes_lleva_su_paso_tras_su_nombre(
    client, control, direccion, con_pb_fuera_al_50_en_el_2, accesos, capturar, time_machine
):
    edificio_1, _ = vigente.posiciones(accesos)
    capturar(edificio_1.partidas, 50)
    _hoy(time_machine, 7)
    cambio = contratos.proponer_cambio(
        control,
        con_pb_fuera_al_50_en_el_2,
        "Entra el acceso",
        contratos.Entra(edificio_1.clave, edificio_1.partidas, D("1000")),
    )
    client.force_login(direccion)

    assert (
        f"Entra «{edificio_1.nombre}» · desde 50 % hoy a $1,000.00 por lote: suma $500.00 al monto"
    ) in _el_cambio(client, cambio)


def test_cada_posicion_que_entra_dice_lo_que_suman_sus_lotes_y_no_los_de_todo_el_cambio(
    client, control, direccion, con_pb_fuera_al_50_en_el_2, muros, accesos, capturar, time_machine
):
    pb = muros["Muro PB"]
    edificio_1, _ = vigente.posiciones(accesos)
    capturar(edificio_1.partidas, 75)  # no 50 %: lo que falta (25 %) no es lo que lleva (75 %)
    _hoy(time_machine, 7)
    cambio = contratos.proponer_cambio(
        control,
        con_pb_fuera_al_50_en_el_2,
        "Entran dos posiciones",
        contratos.Entra(pb.clave, en_lotes(pb, 2, 3), D("1000")),
        contratos.Entra(edificio_1.clave, edificio_1.partidas, D("600")),
    )
    client.force_login(direccion)

    texto = _el_cambio(client, cambio)

    assert (
        "Entra «Muro PB» en Entrega de Edificio 2 · desde 50 % hoy y Entrega de Edificio 3 "
        "a $1,000.00 por lote: suman $1,500.00 al monto"
    ) in texto
    assert (
        f"Entra «{edificio_1.nombre}» · desde 75 % hoy a $600.00 por lote: suma $150.00 al monto"
    ) in texto
    contratos.autorizar_cambio(direccion, cambio)
    assert contratos.monto(con_pb_fuera_al_50_en_el_2) == D(
        "2350"
    )  # 700, los 1,500 y los 150 que decía


def test_lo_que_suman_los_lotes_que_entran_va_a_centavos_por_lote(
    client, control, direccion, con_pb_fuera_al_50_en_el_2, muros, capturar, time_machine
):
    pb = muros["Muro PB"]
    capturar(en_lotes(pb, 3), 50)  # el 2 ya iba al 50 %
    _hoy(time_machine, 7)
    cambio = contratos.proponer_cambio(
        control,
        con_pb_fuera_al_50_en_el_2,
        "Entra",
        contratos.Entra(pb.clave, en_lotes(pb, 2, 3), D("333.33")),
    )
    client.force_login(direccion)

    # 166.665 por lote: 166.67 cada uno. Redondear la suma daría 333.33.
    assert "a $333.33 por lote: suman $333.34 al monto" in _el_cambio(client, cambio)
    contratos.autorizar_cambio(direccion, cambio)
    assert contratos.monto(con_pb_fuera_al_50_en_el_2) == D("1033.34")  # 700 y los 333.34 que decía


def test_quien_propuso_el_cambio_lee_lo_mismo_que_direccion(
    client, control, con_pb_fuera_al_50_en_el_2, muros, time_machine
):
    _hoy(time_machine, 7)
    cambio = _mete_pb(control, con_pb_fuera_al_50_en_el_2, muros)
    client.force_login(control)

    assert (
        "Entra «Muro PB» en Entrega de Edificio 2 · desde 50 % hoy y Entrega de Edificio 3 "
        "a $1,000.00 por lote: suman $1,500.00 al monto"
    ) in _el_cambio(client, cambio)


def test_el_cambio_dice_el_paso_con_las_mismas_palabras_que_el_contrato_por_autorizar(
    client, obra, control, direccion, con_pb_fuera_al_50_en_el_2, muros, capturar, time_machine
):
    capturar(en_lotes(muros["Muro N2"], 2), 50)  # como «Muro PB» en el mismo lote
    por_autorizar = con_alcance(contrato(obra, control, "Otro"), muros["Muro N2"], D("400"), 2)
    contratos.enviar(control, por_autorizar)
    _hoy(time_machine, 7)
    cambio = _mete_pb(control, con_pb_fuera_al_50_en_el_2, muros)
    client.force_login(direccion)

    html = client.get(_url("contrato", por_autorizar.pk)).text
    (en_el_contrato,) = [_texto(lote) for lote in elementos(html, "[data-lote-del-alcance]")]

    assert en_el_contrato == "Entrega de Edificio 2 · desde 50 % hoy"  # control: sí dice su paso
    assert f"Entra «Muro PB» en {en_el_contrato} y " in _el_cambio(client, cambio)


def test_dos_posiciones_sin_lotes_del_mismo_nombre_dicen_cada_una_su_paso(
    client, obra, control, direccion, con_pb_fuera_al_50_en_el_2, accesos, capturar, time_machine
):
    otro_archivo = {**opus_sintetico.tablas().respaldo, "RecoveryForkID": OTRO_ARCHIVO}
    vialidades = publicar_sintetico(
        obra, de_otro_archivo("Vialidades", respaldo=otro_archivo), nivel_de_lotificacion=None
    ).presupuesto
    partidas.elegir(control, vialidades, [renglon_de_opus(vialidades, 20)])
    de_accesos, _ = vigente.posiciones(accesos)
    (de_vialidades,) = vigente.posiciones(vialidades)
    assert de_accesos.nombre == de_vialidades.nombre  # el dato: dos posiciones, un nombre
    capturar(de_accesos.partidas, 50)
    capturar(de_vialidades.partidas, 25)
    _hoy(time_machine, 7)
    cambio = contratos.proponer_cambio(
        control,
        con_pb_fuera_al_50_en_el_2,
        "Entran los dos accesos",
        contratos.Entra(de_accesos.clave, de_accesos.partidas, D("1000")),
        contratos.Entra(de_vialidades.clave, de_vialidades.partidas, D("1000")),
    )
    client.force_login(direccion)

    texto = _el_cambio(client, cambio)

    entra = f"Entra «{de_accesos.nombre}»"
    assert f"{entra} · desde 50 % hoy a $1,000.00 por lote: suma $500.00 al monto" in texto
    assert f"{entra} · desde 25 % hoy a $1,000.00 por lote: suma $750.00 al monto" in texto


def test_sin_costos_el_cambio_por_autorizar_dice_el_paso_de_lo_que_entra_sin_ninguna_cifra(
    client, control, sin_costos, con_pb_fuera_al_50_en_el_2, muros, time_machine
):
    _hoy(time_machine, 7)
    cambio = _mete_pb(control, con_pb_fuera_al_50_en_el_2, muros)
    client.force_login(sin_costos)

    texto = _el_cambio(client, cambio)

    assert (
        "Entra «Muro PB» en Entrega de Edificio 2 · desde 50 % hoy y Entrega de Edificio 3"
    ) in texto
    assert "$" not in texto


# Lo que entra con un cambio por autorizar cuenta con el precio que usará la autorización: el que
# el mismo cambio le pone, si no el de su renglón de hoy, si no el de su fila; si es otro que el
# propuesto, el texto dice el propuesto (spec #716).


@pytest.fixture
def pb_a_1000_en_el_1(obra, control, direccion, muros, capturar, time_machine):
    """Autorizado el día 5 con «Muro PB» a 1,000 en el Edificio 1, sin avance (monto 1,000); el
    día 6, «Muro PB» va al 50 % en el Edificio 2 y sin avance en el 3. Las pruebas siguen el 7."""
    pb = muros["Muro PB"]
    _hoy(time_machine, 5)
    elegido = con_alcance(contrato(obra, control), pb, D("1000"), 1)
    autorizado(elegido, control, direccion)
    _hoy(time_machine, 6)
    capturar(en_lotes(pb, 2), 50)
    _hoy(time_machine, 7)
    assert contratos.monto(elegido) == D("1000")
    return elegido


def _mete_pb_al_precio_del_renglon(control, elegido, muros, *edificios):
    """El cambio 1: control de obra mete «Muro PB» en esos edificios a 1,000, el de su renglón."""
    pb = muros["Muro PB"]
    return contratos.proponer_cambio(
        control,
        elegido,
        "Entra Muro PB",
        contratos.Entra(pb.clave, en_lotes(pb, *edificios), D("1000")),
    )


def _precio_de_pb(control, elegido, muros, precio):
    """Un cambio que solo mueve el precio de «Muro PB»."""
    return contratos.proponer_cambio(
        control, elegido, "Precio de Muro PB", contratos.Precio(muros["Muro PB"].clave, precio)
    )


def _autorizar_precio_de_pb(control, direccion, elegido, muros, precio):
    """Control de obra propone mover el precio de «Muro PB» y dirección lo autoriza."""
    contratos.autorizar_cambio(direccion, _precio_de_pb(control, elegido, muros, precio))


@pytest.mark.parametrize("quien", ["direccion", "control"])
def test_si_otro_cambio_ya_autorizado_bajo_el_precio_lo_que_entra_cuenta_con_el_de_hoy(
    client, request, control, direccion, pb_a_1000_en_el_1, muros, quien
):
    cambio = _mete_pb_al_precio_del_renglon(control, pb_a_1000_en_el_1, muros, 2, 3)
    _autorizar_precio_de_pb(control, direccion, pb_a_1000_en_el_1, muros, D("800"))
    assert contratos.monto(pb_a_1000_en_el_1) == D("800")
    client.force_login(request.getfixturevalue(quien))

    assert (
        "Entra «Muro PB» en Entrega de Edificio 2 · desde 50 % hoy y Entrega de Edificio 3 "
        "a $800.00 por lote (se propuso a $1,000.00): suman $1,200.00 al monto"
    ) in _el_cambio(client, cambio)
    contratos.autorizar_cambio(direccion, cambio)
    assert contratos.monto(pb_a_1000_en_el_1) == D("2000")  # el 1 a 800 y los 1,200 que decía


@pytest.mark.parametrize(
    "precio, texto, monto",
    [
        (D("800"), "a $800.00 por lote (se propuso a $1,000.00): suma $400.00 al monto", D("1200")),
        (
            D("1250"),
            "a $1,250.00 por lote (se propuso a $1,000.00): suma $625.00 al monto",
            D("1875"),
        ),
    ],
    ids=["baja", "sube"],
)
def test_un_solo_lote_que_entra_cuenta_con_el_precio_de_hoy_y_dice_el_propuesto(
    client, control, direccion, pb_a_1000_en_el_1, muros, precio, texto, monto
):
    cambio = _mete_pb_al_precio_del_renglon(control, pb_a_1000_en_el_1, muros, 2)
    contratos.autorizar_cambio(direccion, _precio_de_pb(control, pb_a_1000_en_el_1, muros, precio))
    client.force_login(direccion)

    entra = "Entra «Muro PB» en Entrega de Edificio 2 · desde 50 % hoy"
    assert f"{entra} {texto}" in _el_cambio(client, cambio)
    contratos.autorizar_cambio(direccion, cambio)
    assert contratos.monto(pb_a_1000_en_el_1) == monto


# Lo que entra a 1,000 en los edificios 2 y 3, como se lee si el precio no se movió.
ENTRA_PB_A_1000 = (
    "Entra «Muro PB» en Entrega de Edificio 2 · desde 50 % hoy y Entrega de Edificio 3 "
    "a $1,000.00 por lote: suman $1,500.00 al monto"
)


def test_sin_otro_cambio_lo_que_entra_no_dice_el_propuesto(
    client, control, direccion, pb_a_1000_en_el_1, muros
):
    cambio = _mete_pb_al_precio_del_renglon(control, pb_a_1000_en_el_1, muros, 2, 3)
    client.force_login(direccion)

    texto = _el_cambio(client, cambio)

    assert ENTRA_PB_A_1000 in texto
    assert "se propuso" not in texto


@pytest.mark.parametrize("rechazado", [False, True], ids=["por-autorizar", "rechazado"])
def test_otro_cambio_que_no_se_autorizo_no_mueve_el_precio_de_lo_que_entra(
    client, control, direccion, pb_a_1000_en_el_1, muros, rechazado
):
    cambio = _mete_pb_al_precio_del_renglon(control, pb_a_1000_en_el_1, muros, 2, 3)
    baja = _precio_de_pb(control, pb_a_1000_en_el_1, muros, D("800"))
    if rechazado:
        contratos.rechazar_cambio(direccion, baja, "Se queda en 1,000")
    client.force_login(direccion)

    texto = _el_cambio(client, cambio)

    assert "Cambia el precio de «Muro PB» a $800.00" in _el_cambio(client, baja)  # control
    assert ENTRA_PB_A_1000 in texto
    assert "se propuso" not in texto


def test_si_el_precio_vuelve_al_propuesto_lo_que_entra_no_dice_el_propuesto(
    client, control, direccion, pb_a_1000_en_el_1, muros
):
    cambio = _mete_pb_al_precio_del_renglon(control, pb_a_1000_en_el_1, muros, 2, 3)
    _autorizar_precio_de_pb(control, direccion, pb_a_1000_en_el_1, muros, D("800"))
    _autorizar_precio_de_pb(control, direccion, pb_a_1000_en_el_1, muros, D("1000"))
    client.force_login(direccion)

    texto = _el_cambio(client, cambio)

    assert ENTRA_PB_A_1000 in texto
    assert "se propuso" not in texto


def test_el_precio_que_pone_el_mismo_cambio_manda_sobre_el_que_otro_le_dejo_al_renglon(
    client, control, direccion, pb_a_1000_en_el_1, muros
):
    pb = muros["Muro PB"]
    cambio = contratos.proponer_cambio(
        control,
        pb_a_1000_en_el_1,
        "Entra y baja",
        contratos.Entra(pb.clave, en_lotes(pb, 2, 3)),
        contratos.Precio(pb.clave, D("800")),
    )
    _autorizar_precio_de_pb(control, direccion, pb_a_1000_en_el_1, muros, D("900"))
    client.force_login(direccion)

    texto = _el_cambio(client, cambio)

    assert (
        "Entra «Muro PB» en Entrega de Edificio 2 · desde 50 % hoy y Entrega de Edificio 3 "
        "a $800.00 por lote: suman $1,200.00 al monto"
    ) in texto
    assert "se propuso" not in texto
    contratos.autorizar_cambio(direccion, cambio)
    assert contratos.monto(pb_a_1000_en_el_1) == D("2000")  # el 1 a 800 y los 1,200 que decía


def _mete_n3(control, elegido, muros, edificio, precio):
    n3 = muros["Muro N3"]
    return contratos.proponer_cambio(
        control, elegido, "Entra Muro N3", contratos.Entra(n3.clave, en_lotes(n3, edificio), precio)
    )


def test_una_posicion_que_otro_cambio_metio_despues_entra_con_el_precio_que_ese_le_dejo(
    client, control, direccion, pb_a_1000_en_el_1, muros
):
    primero = _mete_n3(control, pb_a_1000_en_el_1, muros, 2, D("600"))
    client.force_login(direccion)
    assert (  # control: antes de que el otro entre, el que se propuso
        "Entra «Muro N3» en Entrega de Edificio 2 a $600.00 por lote: suma $600.00 al monto"
    ) in _el_cambio(client, primero)
    contratos.autorizar_cambio(direccion, _mete_n3(control, pb_a_1000_en_el_1, muros, 3, D("500")))
    assert contratos.monto(pb_a_1000_en_el_1) == D("1500")

    assert (
        "Entra «Muro N3» en Entrega de Edificio 2 a $500.00 por lote (se propuso a $600.00): "
        "suma $500.00 al monto"
    ) in _el_cambio(client, primero)
    contratos.autorizar_cambio(direccion, primero)
    assert contratos.monto(pb_a_1000_en_el_1) == D("2000")
    html = client.get(_url("contrato", pb_a_1000_en_el_1.pk)).text
    precio = elemento(_renglon_de(html, "Muro N3"), '[data-etiqueta="Precio por lote"]')
    assert _texto(precio) == "$500.00"


def test_sin_costos_lo_que_entra_con_otro_precio_no_dice_ninguna_cifra(
    client, control, direccion, sin_costos, pb_a_1000_en_el_1, muros
):
    cambio = _mete_pb_al_precio_del_renglon(control, pb_a_1000_en_el_1, muros, 2, 3)
    _autorizar_precio_de_pb(control, direccion, pb_a_1000_en_el_1, muros, D("800"))
    client.force_login(direccion)
    assert "(se propuso a $1,000.00)" in _el_cambio(client, cambio)  # control positivo
    client.force_login(sin_costos)

    html = client.get(_url("contrato", pb_a_1000_en_el_1.pk)).text
    texto = _texto(elemento(html, f"#cambio-{cambio.pk}"))

    assert (
        "Entra «Muro PB» en Entrega de Edificio 2 · desde 50 % hoy y Entrega de Edificio 3"
    ) in texto
    assert "$" not in texto
    assert "se propuso" not in html


@pytest.mark.parametrize("se_autoriza", [True, False], ids=["autorizado", "rechazado"])
def test_el_cambio_ya_resuelto_dice_lo_que_entra_con_el_precio_propuesto(
    client, control, direccion, pb_a_1000_en_el_1, muros, se_autoriza
):
    cambio = _mete_pb_al_precio_del_renglon(control, pb_a_1000_en_el_1, muros, 2, 3)
    _autorizar_precio_de_pb(control, direccion, pb_a_1000_en_el_1, muros, D("800"))
    if se_autoriza:
        contratos.autorizar_cambio(direccion, cambio)
    else:
        contratos.rechazar_cambio(direccion, cambio, "No entra")
    client.force_login(direccion)

    texto = _el_cambio(client, cambio)

    assert (
        "Entra «Muro PB» en Entrega de Edificio 2 y Entrega de Edificio 3 a $1,000.00 por lote"
    ) in texto
    assert "desde" not in texto and "se propuso" not in texto and "al monto" not in texto
    assert contratos.monto(pb_a_1000_en_el_1) == (D("2000") if se_autoriza else D("800"))


# Una cifra negativa lleva el signo antes del peso: en ninguna pantalla se lee «$-».


def test_lo_por_ejercer_a_la_fecha_de_alta_lleva_el_signo_antes_del_peso(
    client, obra, control, direccion, muros, capturar, sacar, time_machine
):
    """Lo ya estimado cuenta en el monto: solo baja de cero con lo que salió bajo su paso base."""
    pb = muros["Muro PB"]
    _hoy(time_machine, 6)
    capturar(en_lotes(pb, 1), 50)
    elegido = con_alcance(contrato(obra, control, ya_estimado=D("50000")), pb, D("1000"), 1)
    autorizado(elegido, control, direccion)
    _hoy(time_machine, 7)
    capturar(en_lotes(pb, 1), 25, motivo="Se demolió")
    _hoy(time_machine, 8)
    sacar(elegido, en_lotes(pb, 1))
    client.force_login(control)

    html = client.get(_url("borrador", elegido.pk)).text

    assert _cifra(html, "monto-del-contrato") == "$49,750.00"
    assert f"por ejercer {MENOS}$250.00 ·" in _cifra(html, "a-la-fecha-de-alta")
    assert "$-" not in html


@pytest.fixture
def con_monto_negativo(obra, control, direccion, muros, capturar, sacar, time_machine):
    """Solo «Muro PB», que entró en 50 %, bajó a 25 % y salió: el monto es -$250."""
    pb = muros["Muro PB"]
    _hoy(time_machine, 6)
    capturar(en_lotes(pb, 1), 50)
    elegido = autorizado(con_alcance(contrato(obra, control), pb, D("1000"), 1), control, direccion)
    _hoy(time_machine, 7)
    capturar(en_lotes(pb, 1), 25, motivo="Se demolió")
    _hoy(time_machine, 8)
    sacar(elegido, en_lotes(pb, 1))
    assert contratos.monto(elegido) == D("-250")
    return elegido


def test_el_monto_negativo_lleva_el_signo_antes_del_peso_en_el_detalle(
    client, control, con_monto_negativo
):
    client.force_login(control)

    html = client.get(_url("contrato", con_monto_negativo.pk)).text

    assert _texto(elemento(html, "[data-monto-del-titulo]")) == f"{MENOS}$250.00 monto sin IVA"
    assert _texto(elemento(html, "[data-subtotal-monto]")) == f"{MENOS}$250.00"
    assert f"Total {MENOS}$250.00" in _texto(elemento(html, "[data-total-del-alcance]"))
    assert _cifra(html, "monto-en-el-resumen") == f"{MENOS}$250.00"
    assert "$-" not in html


def test_el_monto_negativo_lleva_el_signo_antes_del_peso_en_la_lista_y_en_la_caratula(
    client, obra, control, con_monto_negativo
):
    client.force_login(control)

    lista = client.get(_url("contratos", obra.pk)).text
    borrador = client.get(_url("borrador", con_monto_negativo.pk)).text

    assert f"{MENOS}$250.00" in elemento(lista, "[data-monto-en-la-lista]")
    assert "$-" not in lista
    assert _cifra(borrador, "monto-del-contrato") == f"{MENOS}$250.00"
    assert "$-" not in borrador


def test_el_borrador_con_importe_negativo_lleva_el_signo_antes_del_peso(
    client, obra, control, direccion, muros, capturar, time_machine
):
    pb = muros["Muro PB"]
    _hoy(time_machine, 5)
    elegido = autorizado(con_alcance(contrato(obra, control), pb, D("1000"), 1), control, direccion)
    _hoy(time_machine, 6)
    capturar(en_lotes(pb, 1), 100)
    estimacion_autorizada(elegido, control, direccion)
    _hoy(time_machine, 7)
    capturar(en_lotes(pb, 1), 50, motivo="Se demolió")
    client.force_login(control)

    html = client.get(_url("borrador", elegido.pk)).text

    periodo = _texto(elemento(html, "[data-caratula-del-periodo]"))
    assert "Avance del periodo $0.00" in periodo  # control: lo que no es negativo no lleva signo
    assert f"Importe {MENOS}$500.00" in periodo
    assert f"Subtotal {MENOS}$500.00" in periodo
    assert f"IVA (16 %) {MENOS}$80.00" in periodo
    assert f"Líquido a pagar {MENOS}$580.00" in periodo
    renglones = elemento(html, "[data-renglones-de-la-estimacion]")
    assert f"{MENOS}$500.00" in elemento(renglones, "[data-renglon]")
    assert f"{MENOS}$500.00" in elemento(renglones, "[data-subtotal-monto]")
    assert f"Total {MENOS}$500.00" in _texto(elemento(renglones, "[data-total-de-la-estimacion]"))
    assert f"El importe del periodo es de {MENOS}$500.00" in _texto(html)
    assert f"{MENOS}$580.00 líquido · importe {MENOS}$500.00" in _texto(html)
    assert "$-" not in html


def test_los_saldos_negativos_de_la_caratula_llevan_el_signo_antes_del_peso(
    client, obra, control, direccion, muros, capturar, time_machine
):
    """Una liberación mayor que lo retenido y una amortización sin anticipo que amortizar."""
    pb, n1 = muros["Muro PB"], muros["Muro N1"]
    _hoy(time_machine, 5)
    elegido = contrato(obra, control)
    con_alcance(elegido, pb, D("1000"), 1)
    autorizado(con_alcance(elegido, n1, D("700"), 1), control, direccion)
    _hoy(time_machine, 6)
    capturar(en_lotes(pb, 1), 100)
    estimacion_autorizada(elegido, control, direccion)  # retiene 50
    _hoy(time_machine, 7)
    capturar(en_lotes(n1, 1), 100)
    estimaciones.sobrescribir_retencion(
        elegido, contratos.la_retencion(elegido), monto=D("-200"), motivo="Se libera"
    )
    estimaciones.sobrescribir_amortizacion(elegido, monto=D("100"), motivo="Se acordó")
    client.force_login(control)

    html = client.get(_url("borrador", elegido.pk)).text

    assert _cifra(html, "saldo-por-amortizar") == f"{MENOS}$100.00"
    assert _cifra(html, "retencion-acumulada") == f"{MENOS}$150.00"
    assert f"{MENOS}$200.00" in _texto(elemento(html, "[data-estimaciones-del-contrato]"))
    assert "$-" not in html
