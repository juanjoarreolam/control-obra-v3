"""Salidas y devoluciones al almacén en un almacén que surte a varias obras (#214): cada obra saca
de todo lo que hay, a sus partidas, y el costo es de la que usa el material.

«Cumbres» surte a Cumbres Etapa 1 y Cumbres Etapa 2; «Los Fresnos», solo a la suya. El cemento
(MAT-CEM) va en bulto: Etapa 1 recibió 100 a $200.00 y Etapa 2, 20 a $230.00, así que hay 120 a
$205.00. El tabique (MAT-TAB, en pza) está solo en el presupuesto de Etapa 1, con 40 en la explosión
de Muros de cada edificio. Con requisiciones, pedidos y recepciones de verdad:
`compras/tests/test_salidas_de_varias_obras.py`. A la vez:
`test_salidas_de_varias_obras_a_la_vez.py`."""

import html
import re
import uuid
from decimal import Decimal as D
from types import SimpleNamespace

import pytest
from django.db import connection
from django.test.utils import CaptureQueriesContext
from django.urls import reverse

from almacen import libro, salidas, traspasos, unidades
from almacen.models import Salida
from almacen.tests.almacen_comun import compartir, surtir_cumbres
from almacen.tests.fotos_de_salidas import foto_de_salida
from almacen.tests.test_libro import _insumo
from almacen.tests.test_salidas import obra_con_almacen
from almacen.unidades import Cantidad
from cuentas import doble_envio
from cuentas.acciones import Accion
from obras.tests.utiles import asignar, con_rol, crear_administrador, crear_obra, crear_usuario
from presupuesto.models import Insumo
from presupuesto.tests.utiles import con_tabique_en_la_explosion
from tests.elementos import elegida, elemento, elementos, mensajes, texto
from tests.envio import envio_al_abrir

pytestmark = pytest.mark.django_db

CEMENTO, ARENA, TABIQUE = "MAT-CEM", "MAT-ARE", "MAT-TAB"
NOTA = "No está en los presupuestos de Cumbres Etapa 2"


@pytest.fixture
def c():
    """Los datos comunes de los casos, con lo recibido de cemento."""
    una = obra_con_almacen("Cumbres Etapa 1", con_tabique_en_la_explosion())
    otra, fresnos = obra_con_almacen("Cumbres Etapa 2"), obra_con_almacen("Los Fresnos")
    surtir_cumbres(una, otra)
    fresnos.entra(CEMENTO, "15", costo="190")
    return SimpleNamespace(una=una, otra=otra, fresnos=fresnos)


@pytest.fixture
def tabique(c) -> Insumo:
    """El de Etapa 1, con 500 a $4.00 en el almacén: Etapa 2 no tiene la clave."""
    return c.una.entra(TABIQUE, "500", costo="4")


@pytest.fixture
def con_hay_10(c):
    """Quedan 10 bultos: Etapa 1 sacó 110."""
    salidas.registrar(
        c.una.almacenista, c.una.insumo(CEMENTO), c.una.muros(1), D("110"), recibe="Don Chuy"
    )
    return c


@pytest.fixture
def propuestas_de_muros(c):
    """Lo de Etapa 2 llegó con requisiciones a Muros de los edificios 1 y 2: su salida nueva es la
    de varios conceptos."""
    nombre = "salidas-de-varias-obras"
    muros = [c.otra.muros(1), c.otra.muros(2)]
    salidas.registrar_propuestas(nombre, lambda insumo: muros)
    yield muros
    salidas.registrar_propuestas(nombre, None)


def _nueva(de) -> str:
    return reverse("almacen:nueva_salida", args=[de.obra.pk])


def _a(de, insumo, partida) -> str:
    """La captura, en la obra `de`, de la salida de `insumo` a `partida`."""
    return f"{_nueva(de)}?insumo={insumo.pk}&p={partida.pk}"


def _saca(client, de, insumo, partida, cantidad: str, **datos):
    """Su almacenista abre la captura y la manda."""
    client.force_login(de.almacenista)
    url = _a(de, insumo, partida)
    envio = envio_al_abrir(client, url) | {"cantidad": cantidad, "otro": "Don Chuy"} | datos
    return client.post(url, envio, follow=True)


def _errores(respuesta) -> list[str]:
    formulario = elemento(respuesta.text, "[data-subida]")
    return [texto(e) for e in re.findall(r"<li>.*?</li>", formulario, re.S)]


def _de(obra) -> list[tuple[str, D, bool]]:
    """Las salidas de la obra, de la primera a la última: clave, cantidad y si va marcada."""
    suyas = salidas.de_la_obra(obra).order_by("pk")
    return [(s.insumo.clave, s.cantidad_en_opus, s.fuera_de_explosion) for s in suyas]


def _consumido(obra) -> D:
    return sum(libro.consumo(obra).values(), D(0))


def _sin_la_clave(de) -> bool:
    return not Insumo.objects.filter(obra=de.obra, clave=TABIQUE).exists()


def _ofrecidos(pagina: str) -> list[tuple[str, str, bool]]:
    """Los renglones del paso 1: insumo, existencia y si dice que no está en los presupuestos."""
    renglones = []
    for renglon in elementos(pagina, "[data-insumo]"):
        enlace = re.search(r"<a .*?</a>", renglon, re.S).group()
        hay = re.search(r"Hay [^<]*", renglon).group().strip()
        nota = elementos(renglon, "[data-fuera-de-presupuestos]")
        renglones.append((texto(enlace), hay, bool(nota)))
    return renglones


# ───── El costo es de la obra que usa el material ─────


def test_cada_obra_consume_lo_suyo_al_costo_comun_y_las_dos_leen_lo_que_queda(client, c):
    for de, bultos in ((c.otra, "50"), (c.una, "60")):
        _saca(client, de, de.insumo(CEMENTO), de.muros(1), bultos)

    assert _consumido(c.otra.obra) == D("10250")
    assert _consumido(c.una.obra) == D("12300")
    compras = crear_usuario("compras")
    asignar(compras, "compras")
    client.force_login(compras)
    for de in (c.una, c.otra):
        pagina = client.get(reverse("almacen:existencias", args=[de.obra.pk])).text
        renglon = elemento(pagina, f"[data-existencia={de.insumo(CEMENTO).pk}]")
        assert texto(elemento(renglon, "[data-cantidades]")) == "10 bulto"
        assert texto(elemento(renglon, "[data-etiqueta=Importe]")) == "$2,050.00"


def test_el_insumo_de_la_otra_obra_se_cambia_por_el_suyo(client, c):
    """Con el cemento de Etapa 1 en la dirección, Etapa 2 saca el suyo."""
    _saca(client, c.otra, c.una.insumo(CEMENTO), c.otra.muros(1), "50")

    (salida,) = Salida.objects.all()
    assert salida.insumo == c.otra.insumo(CEMENTO)
    assert (_consumido(c.otra.obra), _consumido(c.una.obra)) == (D("10250"), D("0"))


def test_de_una_clave_que_la_obra_no_tiene_sigue_el_insumo_que_la_representa(client, c, tabique):
    """Con el de una tercera obra, que no lo ha movido, en la dirección: el de Etapa 1, con el que
    Etapa 2 ve esa existencia."""
    tercera = crear_obra("Cumbres Etapa 3")
    compartir(c.una.obra, tercera)
    de_la_tercera = _insumo(tercera, TABIQUE, unidad="pza")
    client.force_login(c.otra.almacenista)

    captura = client.get(_a(c.otra, de_la_tercera, c.otra.muros(1)))

    assert captura.context["insumo"] == tabique


# ───── Entre todas las obras no se rebasa la existencia ─────


@pytest.mark.parametrize("cual", ["una", "otra"])
def test_con_10_sacar_11_se_rechaza_desde_cualquiera_y_sacar_10_no(client, con_hay_10, cual):
    de = getattr(con_hay_10, cual)
    antes = _de(de.obra)

    rechazada = _saca(client, de, de.insumo(CEMENTO), de.muros(2), "11")

    assert _errores(rechazada) == [
        "Cemento gris: Sale más de la existencia: hay 10 bulto."  # en su campo
    ]
    assert _de(de.obra) == antes
    _saca(client, de, de.insumo(CEMENTO), de.muros(2), "10")
    assert [s[:2] for s in _de(de.obra)] == [s[:2] for s in antes] + [(CEMENTO, D("10"))]
    assert libro.existencia(de.insumo(CEMENTO)) == D("0")


def _manda_a_varios(client, de, insumo, cantidades: dict):
    client.force_login(de.almacenista)
    url = f"{_nueva(de)}?insumo={insumo.pk}"
    campos = {f"cantidad-{partida.pk}": cuanto for partida, cuanto in cantidades.items()}
    return client.post(url, envio_al_abrir(client, url) | campos | {"otro": "Don Chuy"})


def test_a_varios_conceptos_de_etapa_2_pasan_todas_o_ninguna(
    client, con_hay_10, propuestas_de_muros
):
    otra = con_hay_10.otra
    cemento = otra.insumo(CEMENTO)
    uno, dos = propuestas_de_muros

    rechazada = _manda_a_varios(client, otra, cemento, {uno: "6", dos: "5"})

    assert texto(elemento(rechazada.text, "[data-errores-de-la-salida]")) == (
        "Entre todas las partidas salen 11 bulto y hay 10 bulto en el almacén: no se registró "
        "ninguna."
    )
    assert _de(otra.obra) == []
    assert _manda_a_varios(client, otra, cemento, {uno: "6", dos: "4"}).status_code == 302
    assert libro.cargado([uno, dos]) == {(uno.pk, cemento.pk): D("6"), (dos.pk, cemento.pk): D("4")}
    assert libro.existencia(cemento) == D("0")


# ───── Una clave que la obra no tiene ─────


def test_la_nueva_salida_ofrece_todo_lo_del_almacen_un_renglon_por_clave(client, c, tabique):
    client.force_login(c.otra.almacenista)
    pagina = client.get(_nueva(c.otra)).text

    assert _ofrecidos(pagina) == [
        ("Cemento gris", "Hay 120 bulto", False),
        ("Tabique rojo recocido", "Hay 500 pza", True),
    ]
    renglon = elemento(pagina, f"[data-insumo={tabique.pk}]")
    assert texto(elemento(renglon, "[data-fuera-de-presupuestos]")) == NOTA
    assert f"?insumo={tabique.pk}" in renglon
    buscado = client.get(_nueva(c.otra), {"q": "recocido"}).text
    assert [insumo for insumo, *_ in _ofrecidos(buscado)] == ["Tabique rojo recocido"]
    # En Etapa 1, que lo presupuesta, sin nota.
    client.force_login(c.una.almacenista)
    assert [nota for *_, nota in _ofrecidos(client.get(_nueva(c.una)).text)] == [False, False]


def test_salen_40_tabiques_a_muros_de_etapa_2_y_se_da_de_alta_la_clave(client, c, tabique):
    client.force_login(c.otra.almacenista)
    muros = c.otra.muros(1)
    captura = client.get(_a(c.otra, tabique, muros)).text
    assert texto(elemento(captura, "[data-fuera-de-presupuestos]")) == (
        f"{NOTA}: la salida queda marcada «fuera de explosión»."
    )
    assert texto(elemento(captura, "[data-almacen]")) == "Almacén Cumbres"
    assert _sin_la_clave(c.otra)  # abrir la captura no la da de alta

    respuesta = _saca(client, c.otra, tabique, muros, "40")

    (salida,) = salidas.de_la_obra(c.otra.obra)
    assert respuesta.redirect_chain == [(reverse("almacen:salida", args=[salida.pk]), 302)]
    assert (salida.cantidad_en_opus, salida.fuera_de_explosion) == (D("40"), True)
    assert libro.existencia(tabique) == D("460")
    de_etapa_2 = c.otra.insumo(TABIQUE)
    assert salida.insumo == de_etapa_2
    copiado = ("descripcion", "unidad", "tipo", "naturaleza", "costo")
    assert [getattr(de_etapa_2, campo) for campo in copiado] == [
        getattr(tabique, campo) for campo in copiado
    ]
    assert (_consumido(c.otra.obra), _consumido(c.una.obra)) == (D("160"), D("0"))
    assert any(
        "Tabique rojo recocido no está en la explosión de «Muros · Entrega de Edificio 1»" in m
        for m in mensajes(respuesta.text)
    )
    # Ya es suya, pero sigue fuera de sus presupuestos.
    assert _ofrecidos(client.get(_nueva(c.otra)).text)[1] == (
        "Tabique rojo recocido",
        "Hay 460 pza",
        True,
    )
    captura = client.get(_a(c.otra, de_etapa_2, muros)).text
    assert texto(elemento(captura, "[data-fuera-de-presupuestos]")) == (
        f"{NOTA}: la salida queda marcada «fuera de explosión»."
    )


def test_control_los_40_tabiques_a_la_partida_de_etapa_1_que_los_lleva_salen_sin_marca(
    client, c, tabique
):
    captura = _saca(client, c.una, tabique, c.una.muros(1), "")
    assert elementos(captura.text, "[data-fuera-de-presupuestos]") == []

    _saca(client, c.una, tabique, c.una.muros(1), "40")

    assert _de(c.una.obra) == [(TABIQUE, D("40"), False)]


def test_sacar_501_se_rechaza_y_etapa_2_sigue_sin_la_clave(client, c, tabique):
    rechazada = _saca(client, c.otra, tabique, c.otra.muros(1), "501")

    assert _errores(rechazada) == ["Tabique rojo recocido: Sale más de la existencia: hay 500 pza."]
    assert _sin_la_clave(c.otra)
    assert _de(c.otra.obra) == []
    assert libro.existencia(tabique) == D("500")


def test_a_varios_conceptos_tambien_da_de_alta_la_clave(c, tabique):
    uno, dos = c.otra.muros(1), c.otra.cimentacion(2)

    registradas = salidas.registrar_envio(
        c.otra.almacenista,
        tabique,
        {uno: D("30"), dos: D("10")},
        obra=c.otra.obra,
        recibe="Don Chuy",
    )

    assert {s.insumo for s in registradas} == {c.otra.insumo(TABIQUE)}
    assert _de(c.otra.obra) == [(TABIQUE, D("30"), True), (TABIQUE, D("10"), True)]
    assert libro.existencia(tabique) == D("460")


def _lo_que_falla(c, archivos_en_memoria, que_falla: str, a_varios: bool) -> dict:
    """Lo que cambia en la salida de tabique de Etapa 2, a una partida o a varios conceptos, para
    que se rechace por `que_falla`."""
    if que_falla == "la foto de otra obra":
        return {"fotos": [foto_de_salida(archivos_en_memoria, c.una.obra)]}
    if que_falla == "sin quien recibe":
        return {"recibe": "  "}
    if que_falla == "caduco":  # el token ya lo apartó el mismo formulario, el de Etapa 1
        datos = {"recibe": "Don Chuy", "token": uuid.uuid4()}
        cemento, muros = c.una.insumo(CEMENTO), c.una.muros(3)
        if a_varios:
            salidas.registrar_envio(c.una.almacenista, cemento, {muros: D("1")}, **datos)
        else:
            salidas.registrar(c.una.almacenista, cemento, muros, D("1"), **datos)
        return {"token": datos["token"]}
    return {}


@pytest.mark.parametrize("a_varios", [False, True], ids=["a-una-partida", "a-varios-conceptos"])
@pytest.mark.parametrize(
    ("que_falla", "cantidad", "error"),
    [
        ("la existencia", "501", (libro.MovimientoRechazado, salidas.SalidaRechazada)),
        ("sin quien recibe", "40", salidas.SalidaRechazada),
        ("la foto de otra obra", "40", salidas.SalidaRechazada),
        ("caduco", "40", doble_envio.Caduco),
        ("la partida es de otra obra", "40", salidas.SalidaRechazada),
    ],
)
def test_si_la_salida_se_rechaza_la_obra_sigue_sin_la_clave(
    c, tabique, archivos_en_memoria, a_varios, que_falla, cantidad, error
):
    malos = _lo_que_falla(c, archivos_en_memoria, que_falla, a_varios)
    antes = Salida.objects.count()

    def saca(cuanto: str, partida, **cambios):
        datos = {"obra": c.otra.obra, "recibe": "Don Chuy"} | cambios
        if a_varios:
            envio = {partida: D(cuanto)}
            return salidas.registrar_envio(c.otra.almacenista, tabique, envio, **datos)
        return salidas.registrar(c.otra.almacenista, tabique, partida, D(cuanto), **datos)

    de = c.una if que_falla == "la partida es de otra obra" else c.otra
    with pytest.raises(error):
        saca(cantidad, de.muros(1), **malos)

    assert _sin_la_clave(c.otra)
    assert Salida.objects.count() == antes
    assert libro.existencia(tabique) == D("500")
    saca("40", c.otra.muros(1))  # control: sin eso, pasa
    assert not _sin_la_clave(c.otra)


def test_si_otra_obra_del_almacen_la_tiene_en_otra_unidad_se_rechaza(c, tabique):
    """No pasa por conectar, que lo impide; sí por publicar en ella el tabique en millar."""
    tercera = crear_obra("Cumbres Etapa 3")
    compartir(c.una.obra, tercera)
    en_millar = _insumo(tercera, TABIQUE, unidad="millar")

    def saca():
        salidas.registrar(
            c.otra.almacenista,
            tabique,
            c.otra.muros(1),
            D("40"),
            obra=c.otra.obra,
            recibe="Don Chuy",
        )

    with pytest.raises(salidas.SalidaRechazada) as rechazo:
        saca()

    assert str(rechazo.value) == (
        "Tabique rojo recocido: la clave MAT-TAB está en millar en Cumbres Etapa 3 y en pza en "
        "Cumbres Etapa 1; no se puede sacar."
    )
    assert _sin_la_clave(c.otra)
    en_millar.unidad = "PZA."  # la misma, escrita de otro modo
    en_millar.save()
    saca()
    assert _de(c.otra.obra) == [(TABIQUE, D("40"), True)]


@pytest.fixture
def en_millar(c, tabique):
    """Etapa 3, del mismo almacén, con el tabique en millar."""
    tercera = obra_con_almacen("Cumbres Etapa 3")
    compartir(c.una.obra, tercera.obra)
    _insumo(tercera.obra, TABIQUE, unidad="millar", descripcion="Tabique rojo recocido")
    return tercera


def test_con_su_propio_insumo_en_otra_unidad_que_la_del_almacen_tampoco_saca(
    client, c, tabique, en_millar
):
    """2 millares no son 2 de las 500 piezas que hay. Con cualquiera de los insumos en la
    dirección, la pantalla pone el de Etapa 3."""
    en_pieza = "en pza en Cumbres Etapa 1"
    for insumo in (tabique, en_millar.insumo(TABIQUE)):
        rechazada = _saca(client, en_millar, insumo, en_millar.muros(1), "2")

        assert _errores(rechazada) == [
            f"Tabique rojo recocido: la clave MAT-TAB está {en_pieza} y en millar en Cumbres "
            "Etapa 3; no se puede sacar."
        ]
    assert _de(en_millar.obra) == []
    assert libro.existencia(tabique) == D("500")

    # Control: en la misma unidad, escrita de otro modo, sale.
    Insumo.objects.filter(obra=en_millar.obra, clave=TABIQUE).update(unidad="PZA.")
    _saca(client, en_millar, tabique, en_millar.muros(1), "2")
    assert _de(en_millar.obra) == [(TABIQUE, D("2"), True)]
    assert libro.existencia(tabique) == D("498")


def test_a_varios_conceptos_con_su_propio_insumo_en_otra_unidad_tampoco(c, tabique, en_millar):
    def saca():
        salidas.registrar_envio(
            en_millar.almacenista,
            en_millar.insumo(TABIQUE),
            {en_millar.muros(1): D("2"), en_millar.muros(2): D("3")},
            recibe="Don Chuy",
        )

    with pytest.raises(salidas.SalidaRechazada, match="en pza en Cumbres Etapa 1"):
        saca()

    assert libro.existencia(tabique) == D("500")
    Insumo.objects.filter(obra=en_millar.obra, clave=TABIQUE).update(unidad="PZA.")
    saca()
    assert libro.existencia(tabique) == D("495")


# ───── Las unidades y las fotos con el insumo de otra obra ─────


def test_la_captura_de_etapa_2_arranca_en_la_de_opus_y_saca_en_la_de_compra(client, c, tabique):
    """Etapa 1 saca el tabique en millar; Etapa 2, que no lo tiene, no arranca en millar."""
    millar = unidades.definir(c.una.almacenista, tabique, "millar", D("1000"))
    _saca(client, c.una, tabique, c.una.muros(1), "0.01", unidad=millar.pk)

    def arranca_en(de) -> str:
        client.force_login(de.almacenista)
        captura = client.get(_a(de, tabique, de.muros(1))).text
        return elegida(elemento(captura, "[data-selector-de-unidad]"))

    assert arranca_en(c.una) == str(millar.pk)
    assert arranca_en(c.otra) == ""

    _saca(client, c.otra, tabique, c.otra.muros(1), "0.04", unidad=millar.pk)

    (salida,) = salidas.de_la_obra(c.otra.obra)
    assert (salida.cantidad, salida.unidad, salida.cantidad_en_opus) == (D("0.04"), "millar", 40)
    assert arranca_en(c.otra) == str(millar.pk)


def test_otra_unidad_desde_etapa_2_regresa_a_la_captura_del_tabique(client, c, tabique):
    client.force_login(c.otra.almacenista)
    url = _a(c.otra, tabique, c.otra.muros(1))
    selector = elemento(client.get(url).text, "[data-selector-de-unidad]")

    enlace = html.unescape(re.search(r'<a href="([^"]*)"[^>]*data-otra-unidad', selector).group(1))
    pagina = client.get(enlace)

    assert pagina.status_code == 200
    alta = re.search(r'data-alta="([^"]*)"', selector).group(1)
    assert client.post(alta, {"nombre": "millar", "factor": "1000"}).status_code == 201
    assert "millar" in texto(elemento(client.get(url).text, "[data-selector-de-unidad]"))


def test_la_foto_de_etapa_2_va_con_la_salida_del_tabique(client, c, tabique, archivos_en_memoria):
    ajena = foto_de_salida(archivos_en_memoria, c.una.obra)
    suya = foto_de_salida(archivos_en_memoria, c.otra.obra)

    _saca(client, c.otra, tabique, c.otra.muros(1), "40", foto=ajena)
    assert _sin_la_clave(c.otra)
    _saca(client, c.otra, tabique, c.otra.muros(1), "40", foto=suya)

    (salida,) = salidas.de_la_obra(c.otra.obra)
    (foto,) = salida.fotos.all()
    assert foto.clave.startswith(f"fotos/salidas/obra-{c.otra.obra.pk}/")


# ───── El doble envío ─────


def test_dos_envios_del_formulario_que_da_de_alta_la_clave_registran_una_salida(client, c, tabique):
    client.force_login(c.otra.almacenista)
    url = _a(c.otra, tabique, c.otra.muros(1))
    envio = envio_al_abrir(client, url) | {"cantidad": "40", "otro": "Don Chuy"}

    client.post(url, envio)
    segundo = client.post(url, envio, follow=True)

    (salida,) = salidas.de_la_obra(c.otra.obra)
    assert segundo.redirect_chain == [(reverse("almacen:salida", args=[salida.pk]), 302)]
    assert "no se registró otra salida" in " ".join(mensajes(segundo.text))
    assert libro.existencia(tabique) == D("460")
    # Control: abierto de nuevo, registra otra.
    _saca(client, c.otra, tabique, c.otra.muros(1), "40")
    assert libro.existencia(tabique) == D("420")


def test_dos_envios_de_la_devolucion_de_esa_salida_devuelven_una_vez(client, c, tabique):
    _saca(client, c.otra, tabique, c.otra.muros(1), "40")
    (salida,) = salidas.de_la_obra(c.otra.obra)
    abierta = envio_al_abrir(client, reverse("almacen:salida", args=[salida.pk]))
    devolver = reverse("almacen:devolver", args=[salida.pk])

    for _ in range(2):
        respuesta = client.post(devolver, abierta | {"cantidad": "15"}, follow=True)

    assert "no se registró otra devolución" in " ".join(mensajes(respuesta.text))
    assert libro.existencia(tabique) == D("475")
    assert _consumido(c.otra.obra) == D("100")


# ───── La partida es de la obra de la salida ─────


def test_una_salida_de_etapa_2_con_una_partida_de_etapa_1_no_saca_nada(client, c, tabique):
    client.force_login(c.otra.almacenista)
    for insumo in (c.otra.insumo(CEMENTO), tabique):
        ajena, propia = c.una.muros(1), c.otra.muros(1)
        envio = envio_al_abrir(client, _a(c.otra, insumo, propia)) | {
            "cantidad": "40",
            "otro": "Don Chuy",
        }

        respuesta = client.post(_a(c.otra, insumo, ajena), envio)

        # No es una de sus partidas: pide elegir una de las suyas.
        ofrecidas = elementos(respuesta.text, "[data-posicion]")
        assert ofrecidas
        assert f"p={ajena.pk}" not in "".join(ofrecidas)
        with pytest.raises(salidas.SalidaRechazada, match="es de otra obra"):
            salidas.registrar(
                c.otra.almacenista, insumo, ajena, D("40"), obra=c.otra.obra, recibe="Don Chuy"
            )
    assert not Salida.objects.exists()
    assert _sin_la_clave(c.otra)


# ───── Cada quien, donde edita el almacén ─────


def test_tomas_saca_a_etapa_1_y_en_etapa_2_403(client, c):
    tomas, admin = crear_usuario("tomas"), crear_administrador()
    con_rol(admin, tomas, c.una.obra, Accion.EDITAR_ALMACEN)
    con_rol(admin, tomas, c.otra.obra, Accion.VER_ALMACEN)
    de_etapa_2 = salidas.registrar(
        c.otra.almacenista, c.otra.insumo(CEMENTO), c.otra.muros(1), D("50"), recibe="Don Chuy"
    )
    client.force_login(tomas)

    a_etapa_1 = _a(c.una, c.una.insumo(CEMENTO), c.una.muros(1))
    envio = envio_al_abrir(client, a_etapa_1) | {"cantidad": "5", "otro": "Don Chuy"}
    assert client.post(a_etapa_1, envio).status_code == 302
    assert libro.existencia(c.una.insumo(CEMENTO)) == D("65")

    assert client.get(_nueva(c.otra)).status_code == 403
    a_etapa_2 = _a(c.otra, c.una.insumo(CEMENTO), c.otra.muros(1))
    assert client.post(a_etapa_2, envio).status_code == 403
    # Ve la salida de Etapa 2, pero no la devuelve; la suya sí.
    detalle = client.get(reverse("almacen:salida", args=[de_etapa_2.pk]))
    assert detalle.status_code == 200
    devolver = reverse("almacen:devolver", args=[de_etapa_2.pk])
    assert client.post(devolver, {"cantidad": "1"}).status_code == 403
    (suya,) = salidas.de_la_obra(c.una.obra)
    abierta = envio_al_abrir(client, reverse("almacen:salida", args=[suya.pk]))
    client.post(reverse("almacen:devolver", args=[suya.pk]), abierta | {"cantidad": "2"})
    assert libro.existencia(c.una.insumo(CEMENTO)) == D("67")


def test_un_insumo_de_una_obra_de_otro_almacen_no_se_puede_elegir_ni_sacar(client, c, tabique):
    ajeno = _insumo(c.fresnos.obra, "MAT-VAR", unidad="kg", descripcion="Varilla")
    libro.registrar_entrada(
        ajeno,
        Cantidad(D("70")),
        costo_unitario=D("9"),
        origen=c.fresnos.obra,
        quien=c.fresnos.almacenista,
    )
    client.force_login(c.otra.almacenista)
    muros = c.otra.muros(1)
    envio = envio_al_abrir(client, _a(c.otra, tabique, muros)) | {
        "cantidad": "40",
        "otro": "Don Chuy",
    }

    for respuesta in (
        client.get(_a(c.otra, ajeno, muros)),
        client.post(_a(c.otra, ajeno, muros), envio),
    ):
        # De vuelta a «¿Qué sale?», donde no está.
        ofrecidos = [insumo for insumo, *_ in _ofrecidos(respuesta.text)]
        assert ofrecidos == ["Cemento gris", "Tabique rojo recocido"]
    with pytest.raises(salidas.SalidaRechazada) as rechazo:
        salidas.registrar(
            c.otra.almacenista, ajeno, muros, D("40"), obra=c.otra.obra, recibe="Don Chuy"
        )
    assert str(rechazo.value) == "Varilla no es del almacén de Cumbres Etapa 2."
    assert not Salida.objects.exists()
    assert not Insumo.objects.filter(obra=c.otra.obra, clave="MAT-VAR").exists()


# ───── Lo que regresa ─────


def test_lo_que_regresa_se_resta_a_la_obra_que_lo_uso(client, c):
    for de, bultos in ((c.otra, "50"), (c.una, "60")):
        _saca(client, de, de.insumo(CEMENTO), de.muros(1), bultos)
    (de_etapa_2,) = salidas.de_la_obra(c.otra.obra)
    client.force_login(c.otra.almacenista)

    def regresan(cuantos: str):
        abierta = envio_al_abrir(client, reverse("almacen:salida", args=[de_etapa_2.pk]))
        url = reverse("almacen:devolver", args=[de_etapa_2.pk])
        return client.post(url, abierta | {"cantidad": cuantos}, follow=True)

    # Aunque Etapa 1 haya sacado 60.
    assert mensajes(regresan("51").text) == [
        "No se devuelve más de lo que salió. Quedan 50 bulto por devolver."
    ]
    assert libro.existencia(c.otra.insumo(CEMENTO)) == D("10")
    regresan("8")

    assert libro.existencia(c.otra.insumo(CEMENTO)) == D("18")
    assert libro.existencia(c.una.insumo(CEMENTO)) == D("18")
    assert _consumido(c.otra.obra) == D("8610")
    assert _consumido(c.una.obra) == D("12300")


# ───── En un almacén de una sola obra ─────


def test_los_fresnos_ve_la_salida_de_hoy(client, c, tabique):
    """También con una clave que le llegó en un traspaso y no está en sus presupuestos: en un
    almacén que comparte llevaría la nota."""
    enviado = traspasos.enviar(
        c.una.almacenista, c.una.obra, c.fresnos.obra, [traspasos.PorEnviar(tabique, D("30"))]
    )
    (renglon,) = enviado.renglones.all()
    traspasos.recibir(c.fresnos.almacenista, enviado, {renglon: D("30")})
    c.una.entra(TABIQUE, "1")
    client.force_login(c.fresnos.almacenista)

    pagina = client.get(_nueva(c.fresnos)).text
    captura = client.get(_a(c.fresnos, c.fresnos.insumo(TABIQUE), c.fresnos.muros(1))).text

    assert _ofrecidos(pagina) == [
        ("Cemento gris", "Hay 15 bulto", False),
        ("Tabique rojo recocido", "Hay 30 pza", False),
    ]
    assert "presupuestos de" not in elemento(pagina, "#contenido")
    assert "presupuestos de" not in elemento(captura, "#contenido")
    assert texto(elemento(captura, "[data-almacen]")) == "Almacén de Los Fresnos"


def test_la_lista_de_salidas_dice_el_almacen_de_donde_salen(client, c):
    def almacen(de) -> str:
        client.force_login(de.almacenista)
        pagina = client.get(reverse("almacen:salidas", args=[de.obra.pk])).text
        return texto(elemento(pagina, "[data-almacen]"))

    assert almacen(c.una) == almacen(c.otra) == "Almacén Cumbres"
    assert almacen(c.fresnos) == "Almacén de Los Fresnos"


# ───── Las consultas ─────


def test_ofrecer_lo_de_la_otra_obra_no_hace_mas_consultas_por_insumo(client, c, tabique):
    client.force_login(c.otra.almacenista)

    def consultas() -> tuple[int, int]:
        with CaptureQueriesContext(connection) as capturadas:
            pagina = client.get(_nueva(c.otra)).text
        return len(capturadas), len(_ofrecidos(pagina))

    consultas()
    con_2, ofrecidos = consultas()
    assert ofrecidos == 2
    for n in range(6):
        libro.registrar_entrada(
            _insumo(c.una.obra, f"MAT-X{n}", unidad="pza"),
            Cantidad(D("5")),
            costo_unitario=D("7"),
            origen=c.una.obra,
            quien=c.una.almacenista,
        )

    assert consultas() == (con_2, 8)
