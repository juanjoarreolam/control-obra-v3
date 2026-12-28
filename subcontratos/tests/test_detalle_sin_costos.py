"""Lo que el detalle del contrato le pasa a la plantilla (#423). Los montos que el usuario no debe
ver no se pasan a la plantilla (README, Convenciones): sin ver costos, el contexto no trae precio
ni monto de ningún renglón, grupo o anticipo, ni los saldos a la fecha de alta; la pantalla sigue
diciendo lo demás, y con ver costos dice las mismas cifras."""

import datetime
import re
from collections.abc import Mapping
from dataclasses import is_dataclass
from decimal import Decimal as D

import pytest
from django.db.models import Model, QuerySet
from django.urls import reverse

from avance.tests.utiles import el_maistro
from cuentas.models import Rol
from cuentas.tests.montos import muestra_monto
from obras.asignaciones import asignar_rol
from obras.tests.utiles import crear_usuario
from presupuesto import partidas
from subcontratos import contratos
from subcontratos.tests.utiles import autorizado, con_alcance, contrato, en_lotes
from tests.elementos import elemento, elementos
from tests.fotos_de_avance import capturar_con_foto

pytestmark = pytest.mark.django_db

# Lo que `con_todo` dice en pesos: precios, montos, subtotales, anticipos y saldos.
CIFRAS_DEL_CONTRATO = {
    D(cifra)
    for cifra in (
        "20.10",
        "60.30",
        "300.60",
        "450.90",
        "150.30",
        "511.20",
        "1000.40",
        "1750.70",
        "6582.99",
        "7777.22",
        "20000.11",
        "4321.09",
        "5432.17",
        "6543.23",
    )
}


def _hoy(time_machine, dia: int):
    """Las 22 h de ese día en la obra: en UTC ya es el siguiente."""
    time_machine.move_to(datetime.datetime(2026, 10, dia + 1, 4, tzinfo=datetime.UTC), tick=False)


def _texto(html: str) -> str:
    return " ".join(re.sub(r"<[^>]+>", " ", html).split())


def _cifra(html: str, selector: str) -> str:
    return _texto(elemento(html, selector))


def _detalle(client, quien, elegido):
    client.force_login(quien)
    respuesta = client.get(reverse("subcontratos:contrato", args=[elegido.pk]))
    assert respuesta.status_code == 200
    return respuesta


def _renglones(html: str) -> dict[str, str]:
    """Los renglones del alcance por su posición, en el orden en que se pintan."""
    return {_cifra(r, "[data-posicion]"): r for r in elementos(html, "[data-renglon]")}


@pytest.fixture
def con_todo(
    obra, control, direccion, residente, presupuesto, muros, archivos_en_memoria, time_machine
):
    """Un contrato autorizado con cada cifra distinta de las demás:

    - Muro PB a $1,000.40 en dos lotes; el 1 entró en 25 %: $750.30 + $1,000.40 = $1,750.70.
    - Muro N2 a $300.60 en dos lotes; el 1 salió en 50 %: $150.30 devengados + $300.60 = $450.90.
    - Muro N1 a $20.10 en tres lotes: $60.30. Con Muro N2 (etiqueta N1), subtotal de $511.20.
    - Ya estimado $4,321.09: monto de 4,321.09 + 511.20 + 1,750.70 = $6,582.99.
    - Dos anticipos, y un cambio de precio por autorizar.
    """
    pb, n1, n2 = muros["Muro PB"], muros["Muro N1"], muros["Muro N2"]
    partidas.etiquetar(control, presupuesto, {n2.partidas[0]: "N1", pb.partidas[0]: ""})

    def capturar(posicion, lote, paso):
        capturar_con_foto(
            archivos_en_memoria,
            residente,
            obra,
            en_lotes(posicion, lote),
            paso,
            maistro=el_maistro(obra),
        )

    _hoy(time_machine, 6)
    capturar(pb, 1, 25)
    elegido = contrato(
        obra,
        control,
        ya_estimado=D("4321.09"),
        anticipo_por_amortizar=D("5432.17"),
        retencion_acumulada=D("6543.23"),
    )
    con_alcance(elegido, pb, D("1000.40"), 1, 2)
    con_alcance(elegido, n2, D("300.60"), 1, 2)
    con_alcance(elegido, n1, D("20.10"), 1, 2, 3)
    contratos.editar(
        elegido.creado_por,
        elegido,
        contratos.Anticipo(D("20000.11"), datetime.date(2026, 10, 5)),
        contratos.Anticipo(D("7777.22"), datetime.date(2026, 10, 4)),
    )
    autorizado(elegido, control, direccion)
    _hoy(time_machine, 7)
    capturar(n2, 1, 50)
    _hoy(time_machine, 8)
    salida = contratos.proponer_cambio(
        control, elegido, "Sale el edificio 1", contratos.Sale(en_lotes(n2, 1))
    )
    contratos.autorizar_cambio(direccion, salida)
    contratos.proponer_cambio(
        control, elegido, "Sube el muro", contratos.Precio(pb.clave, D("1111.33"))
    )
    return elegido


def test_con_costos_el_detalle_dice_cada_cifra_en_su_lugar(client, direccion, con_todo):
    opus = {
        r.nombre: contratos.importes_de_opus(con_todo, sin_porcentaje=False)[r.renglon.pk]
        for r in contratos.alcance(con_todo)
    }
    assert len(set(opus.values())) == 3  # distintos: un Opus cruzado da otra cifra

    html = _detalle(client, direccion, con_todo).text

    renglones = _renglones(html)
    assert list(renglones) == ["Muro N1", "Muro N2", "Muro PB"]
    for nombre, precio, monto in (
        ("Muro N1", "$20.10", "$60.30"),
        ("Muro N2", "$300.60", "$450.90 incluye $150.30 devengados de lo que salió"),
        ("Muro PB", "$1,000.40", "$1,750.70 descuenta $250.10 ya hechos en 1 lote"),
    ):
        renglon = renglones[nombre]
        assert _cifra(renglon, '[data-etiqueta="Precio por lote"]') == precio
        assert _cifra(renglon, "[data-monto-del-renglon]") == monto
        assert muestra_monto(elemento(renglon, "[data-etiqueta=Opus]"), opus[nombre])
    assert [_texto(q) for q in elementos(renglones["Muro N2"], "[data-quitada]")] == [
        "Salió Entrega de Edificio 1 el 8 Oct 2026 en 50 % · $150.30 devengados"
    ]
    assert "por lo devengado" in _cifra(html, "[data-por-que-no-baja]")

    de_n1, de_pb = elementos(html, "[data-grupo]")
    assert _cifra(de_n1, "[data-subtotal-monto]") == "$511.20"
    assert muestra_monto(
        elemento(de_n1, "[data-segundo-subtotal]"), opus["Muro N1"] + opus["Muro N2"]
    )
    assert _cifra(de_pb, "[data-subtotal-monto]") == "$1,750.70"
    assert muestra_monto(elemento(de_pb, "[data-segundo-subtotal]"), opus["Muro PB"])

    assert _cifra(html, "[data-ya-estimado-en-el-pie]") == (
        "Ya estimado a la fecha de alta $4,321.09"
    )
    total = elemento(html, "[data-total-del-alcance]")
    assert _cifra(total, "[data-etiqueta=Monto]") == "$6,582.99"
    assert muestra_monto(elemento(total, "[data-etiqueta=Opus]"), sum(opus.values()))
    assert _cifra(html, "[data-monto-del-titulo]") == "$6,582.99 monto sin IVA"
    assert _cifra(html, "[data-monto-en-el-resumen]") == "$6,582.99"

    assert [
        (_cifra(a, "[data-etiqueta=Fecha]"), _cifra(a, "[data-etiqueta=Monto]"))
        for a in elementos(html, "[data-anticipo]")
    ] == [("4 Oct 2026", "$7,777.22 sin IVA"), ("5 Oct 2026", "$20,000.11 sin IVA")]

    assert _cifra(html, "[data-saldo-ya-estimado]") == "$4,321.09"
    assert _cifra(html, "[data-saldo-anticipo-por-amortizar]") == "$5,432.17"
    assert _cifra(html, "[data-saldo-retencion-acumulada]") == "$6,543.23"
    (cambio,) = [c for c in con_todo.cambios.all() if c.descripcion == "Sube el muro"]
    assert "a $1,111.33" in _cifra(html, f"#cambio-{cambio.pk}")


def _hijos(valor) -> Mapping:
    """Lo que una plantilla alcanza de `valor` sin otra consulta: lo que traen sus contenedores,
    los campos de un dataclass y, de un modelo, sus campos y las relaciones ya cargadas."""
    if isinstance(valor, Mapping):
        return valor
    if isinstance(valor, list | tuple | set | frozenset | QuerySet):
        return dict(enumerate(valor))
    if is_dataclass(valor):
        return vars(valor)
    if isinstance(valor, Model):
        return vars(valor) | valor._state.fields_cache
    return {}


def _cifras_del_contexto(respuesta) -> dict[str, D]:
    """Cada `Decimal` que le llegó a alguna plantilla de la pantalla (también a sus parciales),
    con la ruta por la que llegó."""
    cifras, vistos = {}, {}
    pendientes = [("", contexto.flatten()) for contexto in respuesta.context]
    while pendientes:
        ruta, valor = pendientes.pop()
        if isinstance(valor, D):
            cifras[ruta] = valor
        elif id(valor) not in vistos:
            vistos[id(valor)] = valor  # guardarlo: su id no se reusa mientras se recorre
            pendientes += [(f"{ruta}.{k}", hijo) for k, hijo in _hijos(valor).items()]
    return cifras


def _sin_costos(obra, direccion):
    usuario = crear_usuario("supervisor")
    rol = Rol.objects.create(nombre="Supervisor", permisos=["subcontratos.ver"])
    asignar_rol(direccion, usuario, rol, obra)
    return usuario


def test_sin_ver_costos_el_contexto_solo_trae_los_porcentajes_del_contrato(
    client, obra, direccion, con_todo
):
    cifras = _cifras_del_contexto(_detalle(client, _sin_costos(obra, direccion), con_todo))

    # Por su nombre y no por su valor: una cifra derivada que nadie previó también se pone roja.
    # El umbral y el % de indirectos son de la obra (autorizar pedidos, la bolsa de indirectos),
    # no de este contrato, y ninguno es un monto.
    assert {
        ruta: cifra
        for ruta, cifra in cifras.items()
        if ruta.rsplit(".", 1)[-1]
        not in ("iva", "porcentaje", "umbral_de_autorizacion", "porcentaje_de_indirectos")
    } == {}
    # Control: sí llegó hasta el contrato.
    assert {D("16"), D("5")} <= set(cifras.values())


def test_con_costos_el_mismo_recorrido_encuentra_cada_cifra(client, direccion, con_todo):
    """El control de la prueba de arriba: el recorrido sabe encontrar lo que ella no halla."""
    cifras = set(_cifras_del_contexto(_detalle(client, direccion, con_todo)).values())

    assert cifras >= CIFRAS_DEL_CONTRATO


def test_sin_ver_costos_la_pantalla_no_dice_ninguna_cifra(client, obra, direccion, con_todo):
    opus = contratos.importes_de_opus(con_todo, sin_porcentaje=False).values()

    respuesta = _detalle(client, _sin_costos(obra, direccion), con_todo)

    assert [c for c in (*CIFRAS_DEL_CONTRATO, *opus) if muestra_monto(respuesta, c)] == []
    assert not muestra_monto(respuesta, D("1111.33"))  # el precio del cambio por autorizar


def test_sin_ver_costos_la_pantalla_sigue_diciendo_el_alcance_y_cada_anticipo_con_su_fecha(
    client, obra, direccion, presupuesto, con_todo
):
    html = _detalle(client, _sin_costos(obra, direccion), con_todo).text

    assert _cifra(html, "[data-cuenta-de-renglones]") == "3"
    assert [_cifra(g, "[data-banda]") for g in elementos(html, "[data-grupo]")] == [
        f"{presupuesto.nombre} › N1 2",
        f"{presupuesto.nombre} › Todo el edificio 1",
    ]
    renglones = _renglones(html)
    assert list(renglones) == ["Muro N1", "Muro N2", "Muro PB"]
    for nombre, cuenta, lotes in (
        (
            "Muro N1",
            "3 lotes",
            [
                "Entrega de Edificio 1 · base 0 % desde el 6 Oct 2026",
                "Entrega de Edificio 2 · base 0 % desde el 6 Oct 2026",
                "Entrega de Edificio 3 · base 0 % desde el 6 Oct 2026",
            ],
        ),
        ("Muro N2", "1 lote", ["Entrega de Edificio 2 · base 0 % desde el 6 Oct 2026"]),
        (
            "Muro PB",
            "2 lotes",
            [
                "Entrega de Edificio 1 · base 25 % desde el 6 Oct 2026",
                "Entrega de Edificio 2 · base 0 % desde el 6 Oct 2026",
            ],
        ),
    ):
        assert _cifra(renglones[nombre], "[data-cuenta-de-lotes]") == cuenta
        assert [
            _texto(li) for li in elementos(renglones[nombre], "[data-lote-del-alcance]")
        ] == lotes
    assert [_texto(q) for q in elementos(renglones["Muro N2"], "[data-quitada]")] == [
        "Salió Entrega de Edificio 1 el 8 Oct 2026 en 50 %"
    ]

    anticipos = elementos(html, "[data-anticipo]")
    assert [_cifra(a, "[data-etiqueta=Fecha]") for a in anticipos] == ["4 Oct 2026", "5 Oct 2026"]
    (cambio,) = [c for c in con_todo.cambios.all() if c.descripcion == "Sube el muro"]
    assert "Cambia el precio de «Muro PB»" in _cifra(html, f"#cambio-{cambio.pk}")
