"""Pantallas del % físico (#196): obra → presupuestos → lotes con su %, filtros por etapa y
manzana, dentro del lote por etiqueta de ubicación y por posición en todos los lotes. Quien no
ve montos ve los porcentajes y no los importes (ADR 0004)."""

import re
from decimal import Decimal as D

import pytest
from django.urls import reverse

from avance.tests.utiles import (
    con_importes_redondos,
    edificio_1_con_diez,
    el_maistro,
    importes_redondos,
)
from cuentas.acciones import Accion
from cuentas.models import Rol
from cuentas.tests.montos import muestra_monto
from obras.tests.utiles import asignar, crear_obra, crear_usuario
from presupuesto import ficha_del_lote, partidas, vigente
from presupuesto.models import PartidaDeControl
from presupuesto.tests.utiles import de_otro_archivo, publicar_sintetico, renglon_de_opus
from tests.elementos import elegida, elemento, elementos, texto
from tests.fotos_de_avance import capturar_con_foto

pytestmark = pytest.mark.django_db

EDIFICIO_1, EDIFICIO_2, EDIFICIO_3 = (f"Entrega de Edificio {n}" for n in (1, 2, 3))


@pytest.fixture
def obra():
    return crear_obra()


@pytest.fixture
def control(obra):
    usuario = crear_usuario("control")
    asignar(usuario, "control-de-obra", obra)
    return usuario


@pytest.fixture
def direccion(obra):
    usuario = crear_usuario("direccion")
    asignar(usuario, "direccion", obra)
    return usuario


@pytest.fixture
def residente_sin_costos(obra):
    """Un residente cuyo rol no tiene «ver costos» (el de serie sí lo tiene)."""
    rol = Rol.objects.get(clave="residente")
    rol.permisos = [p for p in rol.permisos if p != Accion.VER_COSTOS]
    rol.save()
    usuario = crear_usuario("residente")
    asignar(usuario, "residente", obra)
    return usuario


@pytest.fixture
def redondos(obra, control, archivos_en_memoria):
    """Edificio 1: Muros de 100 y Cimentación de 300 (partidas), Limpieza de 500 (sin partida);
    Edificio 1 en la «Primera etapa», al 25 % (Muros al 100). Los edificios 2 y 3 (17,896.80
    cada uno), sin etapa y en 0."""
    presupuesto = con_importes_redondos(obra, control)
    lotes = {lote.nombre: lote for lote in vigente.lotes(presupuesto)}
    primera = ficha_del_lote.nueva_etapa(obra, "Primera etapa")
    ficha_del_lote.cambiar(lotes[EDIFICIO_1], manzana=None, etapa=primera)
    muros = next(
        p
        for p in vigente.partidas(presupuesto)
        if p.nombre == "Muros" and p.lote.nombre == EDIFICIO_1
    )
    capturar_con_foto(archivos_en_memoria, control, obra, [muros], 100, maistro=el_maistro(obra))
    return presupuesto


def _texto(respuesta) -> str:
    assert respuesta.status_code == 200
    return re.sub(r"\s+", " ", respuesta.content.decode())


def _etapa(obra):
    return ficha_del_lote.etapas(obra)[0]


def test_la_obra_muestra_su_porcentaje_y_el_de_cada_presupuesto_con_filtro_por_etapa(
    client, obra, control, redondos
):
    client.force_login(control)

    html = _texto(client.get(reverse("avance:obra", args=[obra.pk]), {"etapa": _etapa(obra).pk}))

    assert "Primera etapa" in html and "Sin etapa" in html and "Sin manzana" in html
    # La obra y su único presupuesto, solo con el Edificio 1.
    assert ">25 %<" in elemento(html, "[data-avance-fisico]")
    assert "25 %" in elemento(html, "[data-presupuestos]")
    assert f"{reverse('avance:presupuesto', args=[redondos.pk])}?etapa={_etapa(obra).pk}" in html


def test_el_presupuesto_muestra_sus_lotes_con_su_porcentaje_y_sus_filtros(
    client, obra, control, redondos
):
    client.force_login(control)
    url = reverse("avance:presupuesto", args=[redondos.pk])

    todos = _texto(client.get(url))
    sin_etapa = _texto(client.get(url, {"etapa": ficha_del_lote.SIN}))

    assert re.search(rf"{EDIFICIO_1}.*?25 %", todos)
    assert EDIFICIO_2 in todos and EDIFICIO_3 in todos
    assert EDIFICIO_1 not in sin_etapa and EDIFICIO_2 in sin_etapa and EDIFICIO_3 in sin_etapa
    assert reverse("avance:posiciones", args=[redondos.pk]) in todos


def test_dentro_del_lote_cada_etiqueta_muestra_su_porcentaje(
    client, obra, control, archivos_en_memoria
):
    diez = edificio_1_con_diez(obra, control)  # Muro PB, Losa PB y Escalera PB: 113.40 cada una
    capturar_con_foto(archivos_en_memoria, control, obra, diez[2:4], 100, maistro=el_maistro(obra))
    client.force_login(control)

    html = _texto(
        client.get(reverse("avance:lote", args=[diez[0].presupuesto.pk, diez[0].lote_id]))
    )

    def del_grupo(etiqueta: str) -> str:
        banda = elemento(elemento(html, f"[data-grupo={etiqueta}]"), "[data-banda]")
        return texto(elemento(banda, "[data-avance-del-grupo]"))

    assert del_grupo("PB") == "66.7 %"
    assert del_grupo("N1") == "0 %"


def test_por_posicion_cada_partida_muestra_su_porcentaje_en_todos_los_lotes(
    client, obra, control, redondos
):
    client.force_login(control)

    html = _texto(client.get(reverse("avance:posiciones", args=[redondos.pk])))

    # Muros: 100 al 100 % de 100 + 2 × 4,536.00.
    muros = next(p for p in vigente.posiciones(redondos) if p.nombre == "Muros")
    assert re.search(r"Muros.*?1.1 %", html)
    assert reverse("avance:posicion", args=[muros.partidas[0].pk]) in html


def _grupos_por_posicion(client, presupuesto) -> list[tuple[str, list[str]]]:
    """Los grupos de «Cada partida en todos los lotes», como se leen: su título (con su cuenta)
    y sus posiciones."""
    html = _texto(client.get(reverse("avance:posiciones", args=[presupuesto.pk])))
    return [
        (
            texto(elemento(grupo, f"#grupo-{n}")),
            [
                texto(elemento(fila, "[data-nombre-de-la-posicion]"))
                for fila in elementos(grupo, "[data-posicion]")
            ],
        )
        for n, grupo in enumerate(elementos(html, "[data-grupo]"), start=1)
    ]


def _con_etiqueta(presupuesto, nombre: str, etiqueta: str) -> None:
    """Le pone esa etiqueta de ubicación a las partidas de control del presupuesto que se
    llaman así (en todos sus lotes)."""
    suyas = [p.pk for p in vigente.partidas(presupuesto) if p.nombre == nombre]
    assert suyas
    PartidaDeControl.objects.filter(pk__in=suyas).update(etiqueta=etiqueta)


def test_por_posicion_lo_sin_etiqueta_va_bajo_el_rotulo_del_presupuesto(
    client, control, redondos, urbanizacion
):
    """Con lotes, «Todo el edificio»; sin lotes, «Sin área». En cada uno, otra posición con
    etiqueta: su grupo va primero y con su nombre."""
    _con_etiqueta(redondos, "Muros", "PB")
    _con_etiqueta(urbanizacion, EDIFICIO_1, "Acceso")
    _con_etiqueta(urbanizacion, EDIFICIO_2, "")  # la propuesta era su área
    client.force_login(control)

    con_lotes = _grupos_por_posicion(client, redondos)
    sin_lotes = _grupos_por_posicion(client, urbanizacion)

    assert con_lotes == [("PB 1", ["Muros"]), ("Todo el edificio 1", ["Cimentación"])]
    assert sin_lotes == [("Acceso 1", [EDIFICIO_1]), ("Sin área 1", [EDIFICIO_2])]


def test_el_residente_sin_ver_costos_ve_los_porcentajes_y_no_los_importes(
    client, obra, direccion, residente_sin_costos, redondos
):
    edificio_2 = next(lote for lote in vigente.lotes(redondos) if lote.nombre == EDIFICIO_2)
    # Lo de las partidas: 400 + 2 × 17,896.80 en el presupuesto y la obra; 17,896.80 el lote.
    importes = {
        reverse("avance:obra", args=[obra.pk]): D("36193.60"),
        reverse("avance:presupuesto", args=[redondos.pk]): D("36193.60"),
    }
    client.force_login(direccion)
    for url, importe in importes.items():
        assert muestra_monto(client.get(url), importe), url
    assert muestra_monto(
        client.get(reverse("avance:presupuesto", args=[redondos.pk])), D("17896.80")
    )

    # El % es el de todos: Muros del Edificio 1 al 100 es el 25 % de su lote, el 0.3 % del
    # presupuesto y de la obra (100 / 36,193.60) y el 1.1 % de Muros en los tres lotes
    # (100 / 9,172.00).
    edificio_1 = next(lote for lote in vigente.lotes(redondos) if lote.nombre == EDIFICIO_1)
    muros = next(p for p in vigente.posiciones(redondos) if p.nombre == "Muros")
    porcentajes = {
        reverse("avance:obra", args=[obra.pk]): {"[data-avance-fisico]": "0.3 %"},
        reverse("avance:presupuesto", args=[redondos.pk]): {
            "[data-avance-fisico]": "0.3 %",
            f"[data-lote={edificio_1.pk}]": "25 %",
        },
        reverse("avance:lote", args=[redondos.pk, edificio_1.pk]): {"[data-avance-fisico]": "25 %"},
        reverse("avance:lote", args=[redondos.pk, edificio_2.pk]): {"[data-avance-fisico]": "0 %"},
        reverse("avance:posiciones", args=[redondos.pk]): {
            f"[data-posicion={muros.partidas[0].pk}]": "1.1 %"
        },
    }

    client.force_login(residente_sin_costos)
    for url in porcentajes:
        html = _texto(client.get(url))
        for marca, porcentaje in porcentajes[url].items():
            assert f">{porcentaje}<" in elemento(html, marca), (url, marca)
        assert not muestra_monto(html, D("17896.80")), url
        assert not muestra_monto(html, D("36193.60")), url


def test_quien_ve_costos_y_no_la_bolsa_ve_los_importes_sin_ella(client, control, redondos):
    edificio_2 = next(lote for lote in vigente.lotes(redondos) if lote.nombre == EDIFICIO_2)
    client.force_login(control)

    respuesta = client.get(reverse("avance:presupuesto", args=[redondos.pk]))

    # El Edificio 2: Muros 40 m2 × 111.00 y Firme 120.004 m2 × 111.10, sin la herramienta menor.
    assert muestra_monto(respuesta, D("17772.44"))
    assert not muestra_monto(respuesta, D("17896.80"))
    assert edificio_2.nombre in respuesta.content.decode()


@pytest.fixture
def urbanizacion(obra, control, redondos, archivos_en_memoria):
    """Además de `redondos`, el Edificio 2 en la manzana «M1» con su Cimentación al 100 (75 % del
    lote), y un presupuesto sin lotes con sus dos áreas al 100. Su tercer concepto no lo cubre
    ninguna partida (17,772.44 sin la bolsa)."""
    lotes = {lote.nombre: lote for lote in vigente.lotes(redondos)}
    ficha_del_lote.cambiar(
        lotes[EDIFICIO_2], manzana=ficha_del_lote.nueva_manzana(obra, "M1"), etapa=None
    )
    cimentacion = next(
        p
        for p in vigente.partidas(redondos)
        if p.nombre == "Cimentación" and p.lote.nombre == EDIFICIO_2
    )
    presupuesto = publicar_sintetico(obra, de_otro_archivo()).presupuesto
    elegidos = [renglon_de_opus(presupuesto, opus_id) for opus_id in (10, 20)]
    partidas.elegir(control, presupuesto, elegidos)
    capturar_con_foto(
        archivos_en_memoria,
        control,
        obra,
        [cimentacion, *vigente.partidas(presupuesto)],
        100,
        maistro=el_maistro(obra),
    )
    return presupuesto


def _valor_del_filtro(obra, por: str, nombre: str) -> str:
    if nombre == ficha_del_lote.SIN:
        return ficha_del_lote.SIN
    catalogo = ficha_del_lote.etapas(obra) if por == "etapa" else ficha_del_lote.manzanas(obra)
    return str(next(c.pk for c in catalogo if c.nombre == nombre))


@pytest.mark.parametrize(
    ("por", "nombre", "banda", "cifra"),
    [
        # El Edificio 1: 100 de 400.
        ("etapa", "Primera etapa", "Primera etapa", "25 %"),
        # El Edificio 2: 13,332.44 de 17,772.44.
        ("manzana", "M1", "M1", "75.0 %"),
        # Los edificios 2 y 3: 13,332.44 de 35,544.89.
        ("etapa", ficha_del_lote.SIN, "Sin etapa", "37.5 %"),
        # Los edificios 1 y 3: 100 de 18,172.44.
        ("manzana", ficha_del_lote.SIN, "Sin manzana", "0.6 %"),
    ],
)
def test_con_un_filtro_la_cifra_de_arriba_cuenta_solo_lotes_y_coincide_con_la_banda(
    client, obra, control, urbanizacion, por, nombre, banda, cifra
):
    client.force_login(control)

    html = _texto(
        client.get(
            reverse("avance:obra", args=[obra.pk]),
            {por: _valor_del_filtro(obra, por, nombre), "agrupar": por},
        )
    )

    assert f">{cifra}<" in elemento(html, "[data-avance-fisico]")
    de_la_banda = elemento(elemento(html, f'[data-grupo="{banda}"]'), "[data-avance-del-grupo]")
    assert f">{cifra}<" in de_la_banda


def test_sin_filtro_la_urbanizacion_va_en_su_propia_cifra_y_no_en_la_de_los_lotes(
    client, obra, control, urbanizacion
):
    client.force_login(control)

    html = _texto(client.get(reverse("avance:obra", args=[obra.pk])))

    # 100 + 13,332.44 de 400 + 2 × 17,772.44, y las dos áreas al 100.
    de_vivienda = elemento(html, "[data-cifra-de=vivienda]")
    assert ">37.4 %<" in elemento(de_vivienda, "[data-avance-fisico]")
    de_urbanizacion = elemento(html, "[data-cifra-de=urbanizacion]")
    assert ">100 %<" in elemento(de_urbanizacion, "[data-avance-fisico]")
    # Juntas, 100 + 13,332.44 + 2 × 17,772.44 de 400 + 4 × 17,772.44: lo que decía antes.
    assert "68.5 %" not in html


@pytest.mark.parametrize(
    ("por", "nombre"),
    [
        ("etapa", "Primera etapa"),
        ("manzana", "M1"),
        ("etapa", ficha_del_lote.SIN),
        ("manzana", ficha_del_lote.SIN),
    ],
)
def test_con_un_filtro_el_presupuesto_sin_lotes_no_sale_en_la_lista(
    client, obra, control, redondos, urbanizacion, por, nombre
):
    client.force_login(control)

    html = _texto(
        client.get(
            reverse("avance:obra", args=[obra.pk]), {por: _valor_del_filtro(obra, por, nombre)}
        )
    )

    lista = elemento(html, "[data-presupuestos]")
    assert "Urbanización sintética" not in lista
    assert redondos.nombre in lista  # Control: el de lotes sí sale.


def test_sin_filtro_el_presupuesto_sin_lotes_si_sale_en_la_lista(
    client, obra, control, redondos, urbanizacion
):
    client.force_login(control)

    html = _texto(client.get(reverse("avance:obra", args=[obra.pk])))

    lista = elemento(html, "[data-presupuestos]")
    assert "Urbanización sintética · Urbanización" in lista
    assert redondos.nombre in lista


def test_una_obra_solo_con_urbanizacion_conserva_el_filtro_y_no_dice_que_no_hay_presupuestos(
    client, obra, control
):
    presupuesto = publicar_sintetico(obra, de_otro_archivo()).presupuesto
    partidas.elegir(control, presupuesto, [renglon_de_opus(presupuesto, 10)])
    client.force_login(control)
    url = reverse("avance:obra", args=[obra.pk])

    filtrada = _texto(client.get(url, {"etapa": ficha_del_lote.SIN}))

    assert "aún no tiene presupuestos publicados" not in filtrada
    assert "no tiene presupuestos con lotes" in elemento(filtrada, "[data-sin-presupuestos]")
    assert elegida(elemento(filtrada, "#etapa")) == ficha_del_lote.SIN
    # Control: sin filtro, su presupuesto sí sale.
    assert "Urbanización sintética" in elemento(_texto(client.get(url)), "[data-presupuestos]")


@pytest.mark.parametrize(
    ("consulta", "titulo"),
    [
        ({"etapa": "Primera etapa"}, "Avance físico de la Primera etapa"),
        ({"manzana": "M1"}, "Avance físico de la manzana M1"),
        (
            {"etapa": "Primera etapa", "manzana": "M1"},
            "Avance físico de la Primera etapa, manzana M1",
        ),
        ({"etapa": ficha_del_lote.SIN}, "Avance físico de los lotes sin etapa"),
        ({"manzana": ficha_del_lote.SIN}, "Avance físico de los lotes sin manzana"),
    ],
)
def test_con_un_filtro_el_titulo_dice_lo_filtrado(
    client, obra, control, redondos, urbanizacion, consulta, titulo
):
    client.force_login(control)
    valores = {por: _valor_del_filtro(obra, por, nombre) for por, nombre in consulta.items()}

    for url in _urls_del_aviso(obra, redondos):
        resumen = elemento(_texto(client.get(url, valores)), "[data-resumen-de-avance]")
        assert f">{titulo}<" in resumen, url


def test_sin_filtro_el_titulo_dice_de_que_es(client, obra, control, redondos):
    client.force_login(control)
    obra_url, presupuesto_url = _urls_del_aviso(obra, redondos)

    de_la_obra = elemento(_texto(client.get(obra_url)), "[data-resumen-de-avance]")
    del_presupuesto = elemento(_texto(client.get(presupuesto_url)), "[data-resumen-de-avance]")

    assert ">Avance físico de vivienda<" in de_la_obra
    assert ">Avance físico del presupuesto<" in del_presupuesto


def test_el_nombre_de_la_etapa_en_el_titulo_va_escapado(client, obra, control, redondos):
    etapa = ficha_del_lote.nueva_etapa(obra, "<b>Etapa</b> 2")
    client.force_login(control)

    resumen = elemento(
        _texto(client.get(reverse("avance:obra", args=[obra.pk]), {"etapa": etapa.pk})),
        "[data-resumen-de-avance]",
    )

    assert "&lt;b&gt;Etapa&lt;/b&gt; 2" in resumen
    assert "<b>" not in resumen


def _urls_del_aviso(obra, presupuesto) -> tuple[str, str]:
    return (
        reverse("avance:obra", args=[obra.pk]),
        reverse("avance:presupuesto", args=[presupuesto.pk]),
    )


def test_quien_ve_costos_lee_con_su_importe_lo_que_no_entra_y_quien_no_sin_monto(
    client, obra, direccion, residente_sin_costos, redondos
):
    client.force_login(residente_sin_costos)
    for url in _urls_del_aviso(obra, redondos):
        html = _texto(client.get(url))
        aviso = elemento(html, "[data-no-entra]")
        assert "Hay conceptos que no entran en el %: lo que ninguna partida de" in aviso, url
        assert "$" not in aviso, url
        assert not muestra_monto(html, D("500")), url

    # Control: Limpieza (500), sin partida, se lee con su importe.
    client.force_login(direccion)
    for url in _urls_del_aviso(obra, redondos):
        aviso = elemento(_texto(client.get(url)), "[data-no-entra]")
        assert "$500.00 del importe no entra en el %: lo que ninguna partida de" in aviso, url
        assert "Hay conceptos" not in aviso, url


def test_con_un_filtro_el_aviso_con_importe_dice_de_que_es_y_el_importe_no_cambia(
    client, obra, direccion, redondos, urbanizacion
):
    """La Limpieza de la vivienda (500) y el concepto sin partida de la urbanización (17,772.44):
    con el filtro, la obra solo mide vivienda y su aviso es solo de la vivienda, de toda la obra
    (ADR 0024). Sin él, cada cifra avisa lo suyo."""
    client.force_login(direccion)
    de_la_obra, del_presupuesto = _urls_del_aviso(obra, redondos)
    etapa = {"etapa": _etapa(obra).pk}
    que = "no entra en el %: lo que ninguna partida de"

    pagina = _texto(client.get(de_la_obra, etapa))
    filtrado = elemento(pagina, "[data-no-entra]")
    assert f"$500.00 del importe de la vivienda de toda la obra {que}" in filtrado
    assert not muestra_monto(pagina, D("18272.44"))
    assert not muestra_monto(pagina, D("17772.44"))
    filtrado = elemento(_texto(client.get(del_presupuesto, etapa)), "[data-no-entra]")
    assert f"$500.00 del importe de todo el presupuesto {que}" in filtrado

    # Control: sin filtro, lo de siempre, en cada cifra.
    sin_filtro = _texto(client.get(de_la_obra))
    aviso = elemento(elemento(sin_filtro, "[data-cifra-de=vivienda]"), "[data-no-entra]")
    assert f"$500.00 del importe {que}" in aviso
    aviso = elemento(elemento(sin_filtro, "[data-cifra-de=urbanizacion]"), "[data-no-entra]")
    assert f"$17,772.44 del importe {que}" in aviso
    sin_filtro = elemento(_texto(client.get(del_presupuesto)), "[data-no-entra]")
    assert f"$500.00 del importe {que}" in sin_filtro


def test_con_un_filtro_el_aviso_sin_importe_dice_de_que_es(
    client, obra, residente_sin_costos, redondos, urbanizacion
):
    client.force_login(residente_sin_costos)
    de_la_obra, del_presupuesto = _urls_del_aviso(obra, redondos)
    filtro = {"manzana": ficha_del_lote.SIN}
    que = "hay conceptos que no entran en el %: lo que ninguna partida de"

    for url, de_que in [
        (de_la_obra, "la vivienda de toda la obra"),
        (del_presupuesto, "todo el presupuesto"),
    ]:
        filtrado = elemento(_texto(client.get(url, filtro)), "[data-no-entra]")
        assert f"En {de_que} {que}" in filtrado, url
        assert "$" not in filtrado, url
        # Control: sin filtro, lo de siempre (en la obra, en cada una de sus dos cifras).
        for sin_filtro in elementos(_texto(client.get(url)), "[data-no-entra]"):
            assert "Hay conceptos que no entran en el %: lo que ninguna partida de" in sin_filtro, (
                url
            )


@pytest.mark.parametrize("quien", ["direccion", "residente_sin_costos"])
def test_con_un_filtro_la_obra_no_avisa_lo_que_solo_es_de_urbanizacion(
    client, obra, control, quien, request
):
    """La vivienda cubre todo; lo que no entra es solo de la urbanización, que con el filtro ya no
    sale: no hay aviso que dar bajo la cifra de vivienda (ADR 0024)."""
    vivienda = publicar_sintetico(obra, nivel_de_lotificacion=2).presupuesto
    partidas.elegir(control, vivienda, [renglon_de_opus(vivienda, i) for i in (21, 23)])
    presupuesto = publicar_sintetico(obra, de_otro_archivo()).presupuesto
    partidas.elegir(control, presupuesto, [renglon_de_opus(presupuesto, 10)])
    client.force_login(request.getfixturevalue(quien))
    de_la_obra, del_presupuesto = _urls_del_aviso(obra, vivienda)
    filtro = {"etapa": ficha_del_lote.SIN}

    filtrada = _texto(client.get(de_la_obra, filtro))

    assert "data-no-entra" not in filtrada
    assert ">0 %<" in elemento(filtrada, "[data-avance-fisico]")
    # Control: sin filtro, el aviso sale bajo la urbanización, y solo ahí.
    sin_filtro = _texto(client.get(de_la_obra))
    assert "no entra" in elemento(
        elemento(sin_filtro, "[data-cifra-de=urbanizacion]"), "[data-no-entra]"
    )
    assert "data-no-entra" not in elemento(sin_filtro, "[data-cifra-de=vivienda]")
    # En su presupuesto tampoco hay nada que avisar, y la pantalla sí trae su %.
    html = _texto(client.get(del_presupuesto, filtro))
    assert "data-no-entra" not in html
    assert ">0 %<" in elemento(html, "[data-avance-fisico]")


def test_sin_nada_fuera_nadie_lee_el_aviso(client, obra, control, direccion, residente_sin_costos):
    presupuesto = publicar_sintetico(obra, nivel_de_lotificacion=2).presupuesto
    # Muros y Cimentación, con sus réplicas: cubren los tres edificios.
    partidas.elegir(control, presupuesto, [renglon_de_opus(presupuesto, i) for i in (21, 23)])

    for quien in (direccion, residente_sin_costos):
        client.force_login(quien)
        for url in _urls_del_aviso(obra, presupuesto):
            html = _texto(client.get(url))
            assert "data-no-entra" not in html, (quien, url)
            # Control: la pantalla sí trae su %.
            assert ">0 %<" in elemento(html, "[data-avance-fisico]"), (quien, url)


def test_el_aviso_dice_el_mismo_importe_sin_la_bolsa_a_todo_el_que_ve_costos(
    client, obra, control, direccion
):
    """La Cimentación de los tres edificios, sin partida: 3 × 13,332.4444 sin la bolsa y
    3 × 13,360.80 con ella. Con la bolsa, dirección leería otro importe que en «Por semana»."""
    presupuesto = publicar_sintetico(obra, nivel_de_lotificacion=2).presupuesto
    partidas.elegir(control, presupuesto, [renglon_de_opus(presupuesto, 21)])

    for quien in (direccion, control):
        client.force_login(quien)
        for url in _urls_del_aviso(obra, presupuesto):
            aviso = elemento(_texto(client.get(url)), "[data-no-entra]")
            assert "$39,997.33" in aviso, (quien, url)
            assert not muestra_monto(aviso, D("40082.40")), (quien, url)


def test_el_lote_pondera_el_porcentaje_libre_y_solo_cuenta_al_100_la_completa(
    client, obra, control, direccion, residente_sin_costos, archivos_en_memoria
):
    """El % libre (#22): en el Edificio 1, Muros (A, $1,000.00) al 40 %, Cimentación (B,
    $3,000.00) al 100 % y Limpieza (C, $2,000.00) al 99 %: 5,380 de 6,000, el 89.7 %. A redondeada
    a 50 daría 91.3 % y a 25, 87.2 %. C, al 99 %, no cuenta entre las del 100 %."""
    contenido = importes_redondos(muros=1000, cimentacion=3000, limpieza=2000)
    presupuesto = publicar_sintetico(obra, contenido, nivel_de_lotificacion=2).presupuesto
    partidas.elegir(control, presupuesto, [renglon_de_opus(presupuesto, i) for i in (21, 23, 25)])
    del_1 = {p.nombre: p for p in vigente.partidas(presupuesto) if p.lote.nombre == EDIFICIO_1}
    chuy = el_maistro(obra)
    for nombre, paso in (("Muros", 40), ("Cimentación", 100), ("Limpieza", 99)):
        capturar_con_foto(archivos_en_memoria, control, obra, [del_1[nombre]], paso, maistro=chuy)
    url = reverse("avance:presupuesto", args=[presupuesto.pk])
    lote = del_1["Muros"].lote_id

    client.force_login(direccion)
    con_costos = texto(elemento(client.get(url).content.decode(), f"[data-lote={lote}]"))
    client.force_login(residente_sin_costos)
    sin_costos = texto(elemento(client.get(url).content.decode(), f"[data-lote={lote}]"))

    assert "1 de 3 al 100 %" in con_costos and "89.7 %" in con_costos
    assert "de $6,000.00" in con_costos
    assert "1 de 3 al 100 %" in sin_costos and "89.7 %" in sin_costos
    assert "$" not in sin_costos
