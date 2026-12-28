"""Pantallas de compras previas y el saldo de la obra en la captura de la requisición."""

import datetime
import io
import re
from decimal import Decimal as D
from pathlib import Path
from urllib.parse import urlencode

import pytest
from django.conf import settings
from django.core.files.uploadedfile import SimpleUploadedFile
from django.db import connection
from django.test.utils import CaptureQueriesContext
from django.urls import reverse
from openpyxl import load_workbook

from almacen import unidades
from compras import previas, requisiciones, saldo
from compras.tests.libros import llenar, renglones
from compras.tests.utiles import arboleda, lecturas_de_la_explosion, tres_presupuestos
from cuentas.tests.montos import muestra_monto
from obras.tests.utiles import asignar, crear_usuario
from presupuesto import vigente
from presupuesto.tests.utiles import edificio_4_en_lugar_del_3, publicar_sintetico
from tests.capturas import capturas, topes
from tests.elementos import elemento, elementos, mensajes, texto
from tests.envio import envio_al_abrir

pytestmark = pytest.mark.django_db

PRECIO = D("98765.4321")
XLSX = "application/vnd.openxmlformats-officedocument.spreadsheetml.sheet"


@pytest.fixture
def g():
    return arboleda()


def _url(nombre, *args):
    return reverse(f"compras:{nombre}", args=args)


def _compra(g, **cambios):
    datos = {
        "clave": "MAT-CEM",
        "cantidad": 1,
        "unidad": "bulto",
        "precio": 200,
        "fecha": datetime.date(2026, 8, 1),
        **cambios,
    }
    return previas.guardar(g.compras, g.obra, datos)


def test_la_requisicion_muestra_el_saldo_de_la_obra_y_avisa_cuando_se_agota(client, g):
    # 194 de los 195.60612 bultos de la obra se compraron antes del corte, sin partida.
    _compra(g, cantidad=194)
    requisicion = requisiciones.crear(g.residente, g.obra)
    client.force_login(g.residente)
    cemento = g.insumo("MAT-CEM")
    url = f"{_url('agregar', requisicion.pk)}?p={g.muros(1).pk}&insumo={cemento.pk}"

    paso = client.get(url).text
    assert "Saldo de la obra" in paso
    assert "1.6061 bulto" in paso
    assert "El saldo de la obra de este insumo se agotó" not in paso

    respuesta = client.post(url, {f"cantidad-{cemento.pk}": "2"}, follow=True)

    assert requisicion.renglones.get().cantidad == D(2)
    assert "Con esto se agota el saldo de la obra de Cemento gris" in respuesta.text

    paso = client.get(url).text
    assert "-0.3939 bulto" in paso
    assert "El saldo de la obra de este insumo se agotó" in paso


def test_agregar_varios_avisa_por_cada_insumo_que_agota_el_saldo_de_la_obra(client, g):
    cemento, arena, revolvedora = (g.insumo(c) for c in ("MAT-CEM", "MAT-ARE", "EQ-REV"))
    # En la obra queda 1 bulto de cemento y 0.6 m3 de arena; de revolvedora, de sobra.
    obra = saldo.de_la_obra(g.obra)
    _compra(g, cantidad=obra[cemento.pk].explosion - 1)
    _compra(g, clave="MAT-ARE", unidad="m3", cantidad=obra[arena.pk].explosion - D("0.6"))
    _compra(g, clave="EQ-REV", unidad="hora", cantidad=1)
    requisicion = requisiciones.crear(g.residente, g.obra)
    client.force_login(g.residente)
    url = (
        f"{_url('agregar', requisicion.pk)}?p={g.muros(1).pk}"
        f"&insumo={cemento.pk}&insumo={arena.pk}&insumo={revolvedora.pk}"
    )

    respuesta = client.post(
        url,
        {
            f"cantidad-{cemento.pk}": "2",
            f"cantidad-{arena.pk}": "0.3",
            f"cantidad-{revolvedora.pk}": "1",
        },
        follow=True,
    )

    assert "3 insumos agregados." in respuesta.text
    assert "Con esto se agota el saldo de la obra de Cemento gris" in respuesta.text
    assert "Con esto se agota el saldo de la obra de Arena" not in respuesta.text
    assert "Con esto se agota el saldo de la obra de Revolvedora" not in respuesta.text

    respuesta = client.post(url, {f"cantidad-{arena.pk}": "0.3"}, follow=True)
    assert "Con esto se agota el saldo de la obra de Arena" in respuesta.text


def test_el_maximo_de_la_requisicion_toma_el_saldo_de_la_obra_si_es_menor(client, g):
    # Quedan 1.60612 bultos en la obra y 4 en la partida: el máx es el de la obra.
    _compra(g, cantidad=194)
    cemento = g.insumo("MAT-CEM")
    kilo = unidades.definir(g.compras, cemento, "kilo", D("0.02"))
    requisicion = requisiciones.crear(g.residente, g.obra)
    client.force_login(g.residente)
    url = f"{_url('agregar', requisicion.pk)}?p={g.muros(1).pk}&insumo={cemento.pk}"

    (maximos,) = topes(client.get(url).text)

    assert maximos == {"": "1.6061", str(kilo.pk): "80.306"}
    respuesta = client.post(
        url, {f"cantidad-{cemento.pk}": maximos[str(kilo.pk)], f"unidad-{cemento.pk}": kilo.pk}
    )
    assert respuesta.status_code == 302


def test_rebasar_el_saldo_de_la_obra_avisa_y_solo_lo_por_requisitar_pide_motivo(client, g):
    # Quedan 1.60612 bultos en la obra y 4 en la partida: el máx es el de la obra, pero el
    # motivo se pide solo al rebasar lo por requisitar de la partida.
    _compra(g, cantidad=194)
    cemento = g.insumo("MAT-CEM")
    kilo = unidades.definir(g.compras, cemento, "kilo", D("0.02"))
    requisicion = requisiciones.crear(g.residente, g.obra)
    client.force_login(g.residente)
    url = f"{_url('agregar', requisicion.pk)}?p={g.muros(1).pk}&insumo={cemento.pk}"

    (captura,) = capturas(client.get(url).text)

    assert [(u["tope"], u["sin-motivo"], u["aviso"], u["aviso-de-motivo"]) for u in captura] == [
        (
            "1.6061",
            "4",
            "Rebasa el saldo de la obra: 1.6061 bulto.",
            "Te pasas por {exceso} bulto: pides {pides} y quedan 4. Escribe el motivo.",
        ),
        (
            "80.306",
            "200",
            "Rebasa el saldo de la obra: 80.306 kilo = 1.6061 bulto de Opus.",
            "Te pasas por {exceso} kilo: pides {pides} y quedan 200 kilo = 4 bulto de Opus. "
            "Escribe el motivo.",
        ),
    ]
    respuesta = client.post(url, {f"cantidad-{cemento.pk}": "200", f"unidad-{cemento.pk}": kilo.pk})
    assert respuesta.status_code == 302


def test_sin_compras_previas_a_nivel_obra_la_requisicion_no_muestra_el_saldo_de_la_obra(client, g):
    _compra(g, cantidad=3, partida=g.muros(2))
    requisicion = requisiciones.crear(g.residente, g.obra)
    client.force_login(g.residente)
    url = f"{_url('agregar', requisicion.pk)}?p={g.muros(1).pk}&insumo={g.insumo('MAT-CEM').pk}"

    assert "Saldo de la obra" not in client.get(url).text


CEMENTO = {
    "clave": "MAT-CEM",
    "cantidad": 10,
    "unidad": "bulto",
    "precio": 210.5,
    "fecha": datetime.date(2026, 8, 14),
    "proveedor": "Materiales del Valle",
}


# Lo que se lee de toda la obra (spec #753, A3a): el paso 4 de «Agregar por partida» y el aviso
# de que se agota el saldo de la obra leen la explosión de la obra una vez, sin importar cuántos
# insumos tienen compras previas sin partida.

SE_AGOTA_EL_CEMENTO = (
    "Con esto se agota el saldo de la obra de Cemento gris: las compras previas a la fecha de "
    "corte ya cubren su explosión."
)


def _tres_con_previas(g):
    """Cemento, arena y revolvedora, cada uno con su compra previa sin partida (1 bulto, 1 m3 y
    1 hora)."""
    _compra(g)
    _compra(g, clave="MAT-ARE", unidad="m3")
    _compra(g, clave="EQ-REV", unidad="hora")
    return tuple(g.insumo(c) for c in ("MAT-CEM", "MAT-ARE", "EQ-REV"))


def _paso_4(g, requisicion, insumos) -> str:
    """El paso 4 de «Agregar por partida» en los Muros del Edificio 1 con esos insumos marcados."""
    return f"{_url('agregar', requisicion.pk)}?p={g.muros(1).pk}" + "".join(
        f"&insumo={i.pk}" for i in insumos
    )


def _con_saldo_de_la_obra(html: str, insumos) -> list[bool]:
    """Si el bloque de cada insumo en el paso 4 dice «Saldo de la obra»."""
    return ["Saldo de la obra" in elemento(html, f"[data-insumo={i.pk}]") for i in insumos]


def test_el_paso_4_lee_la_explosion_lo_mismo_con_1_y_con_3_insumos_con_compras_previas(client, g):
    cemento, arena, revolvedora = _tres_con_previas(g)
    requisicion = requisiciones.crear(g.residente, g.obra)
    client.force_login(g.residente)
    urls = (
        _paso_4(g, requisicion, [cemento]),
        _paso_4(g, requisicion, [cemento, arena, revolvedora]),
    )

    lecturas = []
    for url in urls:
        with CaptureQueriesContext(connection) as consultas:
            respuesta = client.get(url)
        lecturas.append(lecturas_de_la_explosion(consultas))

    assert lecturas[0] == lecturas[1]
    # Control: los tres bloques dicen el saldo de la obra.
    assert _con_saldo_de_la_obra(respuesta.text, [cemento, arena, revolvedora]) == [True] * 3


def test_agregar_3_con_compras_previas_lee_la_explosion_lo_mismo_que_agregar_1(client, g):
    cemento, arena, revolvedora = _tres_con_previas(g)
    requisicion = requisiciones.crear(g.residente, g.obra)
    client.force_login(g.residente)
    envios = (
        (_paso_4(g, requisicion, [cemento]), {f"cantidad-{cemento.pk}": "2"}),
        (
            _paso_4(g, requisicion, [cemento, arena, revolvedora]),
            {
                f"cantidad-{cemento.pk}": "2",
                f"cantidad-{arena.pk}": "0.3",
                f"cantidad-{revolvedora.pk}": "1",
            },
        ),
    )

    lecturas = []
    for url, datos in envios:
        with CaptureQueriesContext(connection) as consultas:
            respuesta = client.post(url, datos)
        assert respuesta.status_code == 302
        lecturas.append(lecturas_de_la_explosion(consultas))

    assert lecturas[0] == lecturas[1]
    # El cemento se suma a su renglón (ADR 0026): 4 bulto, la arena y la revolvedora.
    assert requisicion.renglones.count() == 3


def test_el_bloque_dice_el_saldo_de_la_obra_solo_con_compras_previas_sin_partida(client, g):
    cemento, arena, revolvedora = (g.insumo(c) for c in ("MAT-CEM", "MAT-ARE", "EQ-REV"))
    requisicion = requisiciones.crear(g.residente, g.obra)
    client.force_login(g.residente)
    url = _paso_4(g, requisicion, [cemento, arena, revolvedora])

    assert _con_saldo_de_la_obra(client.get(url).text, [cemento, arena, revolvedora]) == [
        False,
        False,
        False,
    ]

    _compra(g, clave="MAT-ARE", unidad="m3")

    assert _con_saldo_de_la_obra(client.get(url).text, [cemento, arena, revolvedora]) == [
        False,
        True,
        False,
    ]


def _queda_1_de_cemento_y_0_6_de_arena(g):
    cemento, arena = g.insumo("MAT-CEM"), g.insumo("MAT-ARE")
    obra = saldo.de_la_obra(g.obra)
    _compra(g, cantidad=obra[cemento.pk].explosion - 1)
    _compra(g, clave="MAT-ARE", unidad="m3", cantidad=obra[arena.pk].explosion - D("0.6"))
    return cemento, arena


def test_agregar_por_partida_avisa_solo_del_cemento_que_agota_el_saldo_de_la_obra(client, g):
    cemento, arena = _queda_1_de_cemento_y_0_6_de_arena(g)
    revolvedora = g.insumo("EQ-REV")
    requisicion = requisiciones.crear(g.residente, g.obra)
    client.force_login(g.residente)
    url = _paso_4(g, requisicion, [cemento, arena, revolvedora])
    datos = {
        f"cantidad-{cemento.pk}": "2",
        f"cantidad-{arena.pk}": "0.3",
        f"cantidad-{revolvedora.pk}": "1",
    }

    respuesta = client.post(url, datos, follow=True)

    assert mensajes(respuesta.text) == ["3 insumos agregados.", SE_AGOTA_EL_CEMENTO]


def _por_insumo(client, g, requisicion, escrito: dict):
    """«Agregar a la requisición» de «Agregar por insumo» con lo `escrito` ({insumo: cantidad}) en
    los Muros del Edificio 1: cuántas veces lee la explosión el envío y los mensajes de la
    requisición."""
    direccion = {
        "insumo": [i.pk for i in escrito],
        "lote": [g.muros(n).lote.pk for n in (1, 2, 3)],
        "cantidades": "1",
    }
    url = f"{_url('agregar_por_insumo', requisicion.pk)}?{urlencode(direccion, doseq=True)}"
    formulario = elemento(client.get(url).text, "[data-captura-por-insumo]")
    campos = re.findall(r'name="(q-\d+-\d+)"', formulario)
    en_su_unidad = dict(
        re.findall(r'<input type="hidden" name="(unidad-\d+)" value="([^"]*)"', formulario)
    )
    datos = {**en_su_unidad, **{campo: "" for campo in campos}}
    for insumo, cantidad in escrito.items():
        datos[f"q-{insumo.pk}-{g.muros(1).pk}"] = cantidad
    with CaptureQueriesContext(connection) as consultas:
        respuesta = client.post(url, datos)
    assert respuesta.status_code == 302
    return lecturas_de_la_explosion(consultas), mensajes(client.get(respuesta.url).text)


def test_agregar_por_insumo_avisa_del_cemento_y_relee_la_explosion_una_vez_para_los_dos(client, g):
    cemento, arena = _queda_1_de_cemento_y_0_6_de_arena(g)
    requisicion = requisiciones.crear(g.residente, g.obra)
    client.force_login(g.residente)
    # Con un solo insumo que todavía se puede pedir: la arena queda en 0.5.
    solo_la_arena, avisos = _por_insumo(client, g, requisicion, {arena: "0.1"})
    assert avisos == ["Arena agregado."]

    los_dos, avisos = _por_insumo(client, g, requisicion, {cemento: "2", arena: "0.3"})

    assert avisos == ["2 insumos agregados.", SE_AGOTA_EL_CEMENTO]
    assert los_dos == solo_la_arena


@pytest.mark.parametrize(
    ("previas_", "avisos"),
    [
        # Saldo de la obra 0.00004: ya agotado, no se le avisa.
        ("195.60608", ["Cemento gris agregado."]),
        # Control: saldo 0.0001, todavía se puede pedir.
        ("195.60602", ["Cemento gris agregado.", SE_AGOTA_EL_CEMENTO]),
    ],
)
def test_agregar_por_partida_al_que_ya_estaba_agotado_no_le_avisa(client, g, previas_, avisos):
    _compra(g, cantidad=D(previas_))
    cemento = g.insumo("MAT-CEM")
    requisicion = requisiciones.crear(g.residente, g.obra)
    client.force_login(g.residente)

    respuesta = client.post(
        _paso_4(g, requisicion, [cemento]), {f"cantidad-{cemento.pk}": "1"}, follow=True
    )

    assert mensajes(respuesta.text) == avisos


def test_compras_descarga_la_plantilla_y_la_sube_hasta_que_esta_limpia(client, g):
    client.force_login(g.compras)
    pantalla = client.get(_url("previas", g.obra.pk)).text
    assert _url("plantilla_de_previas", g.obra.pk) in pantalla

    descarga = client.get(_url("plantilla_de_previas", g.obra.pk))
    assert descarga["Content-Type"] == XLSX
    assert "attachment" in descarga["Content-Disposition"]
    plantilla = b"".join(descarga.streaming_content) if descarga.streaming else descarga.content
    assert ("MAT-CEM", "Cemento gris", "bulto", None) in renglones(plantilla, "Insumos")

    con_error = llenar(plantilla, CEMENTO, {**CEMENTO, "clave": "MAT-XYZ"})
    respuesta = client.post(_url("previas", g.obra.pk), {"archivo": _subido(con_error)})
    assert respuesta.status_code == 200
    assert "Fila 3" in respuesta.text
    assert "La clave «MAT-XYZ» no existe en los presupuestos vigentes de la obra." in respuesta.text
    assert not previas.de(g.obra).exists()

    limpio = llenar(plantilla, CEMENTO, {**CEMENTO, "cantidad": 5})
    respuesta = client.post(_url("previas", g.obra.pk), {"archivo": _subido(limpio)}, follow=True)
    assert "Se cargaron 2 compras previas." in respuesta.text
    assert "Materiales del Valle" in respuesta.text
    assert 'name="archivo"' not in respuesta.text  # una sola vez
    assert previas.de(g.obra).count() == 2


SIGUE_EN_EL_ALMACEN = (
    "Descuenta del saldo por requisitar y cuenta en el costo real, menos lo que de ellas siga en "
    "el almacén al hacer el inventario inicial;"
)
VALUA_EL_SOBRANTE = (
    "su precio valúa ese sobrante, que cuenta en el costo real cuando sale. No crea pedidos ni "
    "pagos."
)


def test_tras_capturar_una_a_mano_la_pagina_dice_por_que_ya_no_sale_la_plantilla(client, g):
    url = _url("previas", g.obra.pk)
    client.force_login(g.compras)
    antes = client.get(url).text
    assert "súbela antes de capturar a mano" in texto(elemento(antes, "[data-subir-la-plantilla]"))
    assert elementos(antes, "[data-sin-plantilla]") == []

    previa = _compra(g)
    con_una = client.get(url).text

    assert elementos(con_una, "[data-subir-la-plantilla]") == []
    assert texto(elemento(con_una, "[data-sin-plantilla]")) == (
        "La plantilla ya no se puede subir: la obra ya tiene compras previas, cargadas o "
        "capturadas a mano. Al quitarlas todas, vuelve a salir aquí."
    )
    # Quien la consulta sin editarla nunca la sube: no hay nada que explicarle.
    client.force_login(g.residente)
    de_consulta = client.get(url).text
    assert "Cemento gris" in de_consulta
    assert elementos(de_consulta, "[data-sin-plantilla]") == []
    # Al quitarla, la plantilla vuelve, como dice la página.
    client.force_login(g.compras)
    client.post(_url("quitar_compra_previa", previa.pk))
    assert len(elementos(client.get(url).text, "[data-subir-la-plantilla]")) == 1


def _leeme(libro: bytes) -> list[str]:
    """Las líneas con texto de la hoja LEEME."""
    hoja = load_workbook(io.BytesIO(libro))["LEEME"]
    return [fila[0] for fila in hoja.iter_rows(values_only=True) if fila[0]]


def test_la_plantilla_dice_que_lo_que_siga_en_el_almacen_cuenta_cuando_sale(client, g):
    client.force_login(g.compras)
    descarga = client.get(_url("plantilla_de_previas", g.obra.pk))
    plantilla = b"".join(descarga.streaming_content) if descarga.streaming else descarga.content

    lineas = _leeme(plantilla)
    que_es = next(linea for linea in lineas if linea.startswith("Qué es:"))
    assert que_es.endswith(f"({g.obra.fecha_de_corte:%Y-%m-%d}). {SIGUE_EN_EL_ALMACEN}"), que_es
    assert lineas[lineas.index(que_es) + 1] == VALUA_EL_SOBRANTE
    assert lineas[lineas.index(que_es) + 2] == (
        "Encabezado azul = obligatorio; gris = opcional. Cada encabezado tiene una nota con su "
        "regla."
    )


def test_el_modelo_de_la_plantilla_dice_lo_mismo_que_la_descarga():
    modelo = Path(settings.BASE_DIR, "docs", "plantillas", "plantilla-compras-previas.xlsx")
    lineas = _leeme(modelo.read_bytes())
    que_es = next(linea for linea in lineas if linea.startswith("Qué es:"))
    assert que_es.endswith(SIGUE_EN_EL_ALMACEN), que_es
    assert lineas[lineas.index(que_es) + 1] == VALUA_EL_SOBRANTE
    assert lineas[lineas.index(que_es) + 2].startswith("Encabezado azul = obligatorio; gris")


def _subido(contenido: bytes):
    return SimpleUploadedFile("compras-previas.xlsx", contenido, content_type=XLSX)


ARENA = {**CEMENTO, "clave": "MAT-ARE"}


def _subir(client, g, *filas):
    """Sube la plantilla de la obra con `filas` como compras; la página que responde."""
    client.force_login(g.compras)
    archivo = _subido(llenar(previas.plantilla(g.obra), *filas))
    return client.post(_url("previas", g.obra.pk), {"archivo": archivo})


def test_la_carga_rechaza_un_nombre_que_se_parece_a_otro_y_dice_a_cual(client, g):
    unidades.definir(g.compras, g.insumo("MAT-ARE"), "CAMIÓN", D("7"))
    respuesta = _subir(
        client,
        g,
        {**CEMENTO, "unidad": "CAMIONES", "factor": 300},  # el camión del catálogo
        {**ARENA, "unidad": "Cubeta", "factor": 0.019},  # nueva y sin parecidos
        {**ARENA, "unidad": "CUBETAS", "factor": 0.019},  # la cubeta de la fila anterior
        {**CEMENTO, "unidad": "camión", "factor": 300},  # el mismo camión: no se parece, es él
        {**CEMENTO, "unidad": "Bultos"},  # la de Opus del cemento
    )

    assert not previas.de(g.obra).exists()
    errores = elementos(respuesta.text, "[data-error]")
    assert [re.search(r"Fila (\d+)", e).group(1) for e in errores] == ["2", "4", "6"]
    assert "«CAMIONES» se parece a «CAMIÓN»" in errores[0]
    assert "«CUBETAS» se parece a «Cubeta» (fila 3)" in errores[1]
    assert "«Bultos» se parece a «bulto»" in errores[2]
    # Si es otra unidad, se da de alta antes en la página de unidades de su clave.
    cemento, arena = g.insumo("MAT-CEM"), g.insumo("MAT-ARE")
    assert f'href="{_url("unidades", cemento.pk)}"' in errores[0]
    assert f'href="{_url("unidades", arena.pk)}"' in errores[1]


def test_la_carga_rechaza_una_unidad_de_la_clave_con_otro_factor_y_manda_a_proponer_la_correccion(
    client, g
):
    # El saco es de la clave: lo dio de alta otra obra con el mismo cemento.
    otra = arboleda(obra="Otra", sufijo="-otra")
    unidades.definir(otra.compras, otra.insumo("MAT-CEM"), "SACO", D("0.5"))
    respuesta = _subir(
        client,
        g,
        {**CEMENTO, "unidad": "saco.", "factor": 0.4},
        {**CEMENTO, "unidad": "SACO", "factor": 0.5},  # con el suyo
        {**CEMENTO, "unidad": "Saco"},  # sin factor: el suyo
        {**ARENA, "unidad": "Cubeta"},  # nueva, sin factor
    )

    assert not previas.de(g.obra).exists()
    errores = elementos(respuesta.text, "[data-error]")
    assert [re.search(r"Fila (\d+)", e).group(1) for e in errores] == ["2", "5"]
    assert (
        "La unidad «SACO» de MAT-CEM ya existe con factor 0.5: deja vacío el factor o, si está "
        "mal, propón la corrección en la página de unidades de MAT-CEM." in errores[0]
    )
    assert f'href="{_url("unidades", g.insumo("MAT-CEM").pk)}"' in errores[0]
    assert "falta su factor" in errores[1]
    assert "href" not in errores[1]


def test_con_mas_de_200_unidades_nuevas_la_carga_manda_a_agregarlas_antes_al_catalogo(client, g):
    cemento = g.insumo("MAT-CEM")
    unidades.definir(g.compras, cemento, "SACO", D("0.5"))
    respuesta = _subir(
        client,
        g,
        {**CEMENTO, "unidad": "saco", "factor": 0.4},  # la de la clave, con otro factor
        *[{**ARENA, "unidad": f"{i:04d}-{i:04d}", "factor": 2} for i in range(201)],
    )

    assert not previas.de(g.obra).exists()
    de_la_clave, demasiadas = elementos(respuesta.text, "[data-error]")
    assert "Fila 203" in demasiadas
    assert "más de 200 unidades que no están en el catálogo de unidades" in demasiadas
    assert "o, si son unidades nuevas, agrégalas antes en el catálogo de unidades." in demasiadas
    catalogo = reverse("almacen:catalogo")
    assert f'<a href="{catalogo}">Abrir el catálogo de unidades</a>' in demasiadas
    # Cada error lleva a su página: el de la unidad de la clave, a la de unidades del cemento.
    assert "Fila 2" in de_la_clave
    unidades_del_cemento = _url("unidades", cemento.pk)
    assert f'<a href="{unidades_del_cemento}">Abrir la página de unidades</a>' in de_la_clave
    # Quien sube la plantilla abre el catálogo y agrega ahí.
    pagina = client.get(catalogo)
    assert pagina.status_code == 200
    assert 'name="nombre"' in elemento(pagina.text, "#contenido")


def test_la_unidad_sin_nombre_y_la_cantidad_que_no_cabe_se_senalan_en_su_fila(client, g):
    respuesta = _subir(
        client,
        g,
        {**CEMENTO, "unidad": "...", "factor": 2},
        {**ARENA, "cantidad": "9999999999999", "unidad": "Tarima", "factor": "9999999999999"},
        CEMENTO,
    )

    assert respuesta.status_code == 200
    assert not previas.de(g.obra).exists()
    sin_unidad, no_cabe = elementos(respuesta.text, "[data-error]")
    assert "Fila 2" in sin_unidad
    assert "Falta la unidad." in sin_unidad
    assert "Fila 3" in no_cabe
    assert "La cantidad es demasiado grande." in no_cabe


def test_compras_corrige_y_quita_compras_previas_en_pantalla(client, g):
    compra = _compra(g, cantidad=3)
    client.force_login(g.compras)
    url = _url("compra_previa", compra.pk)
    formulario = client.get(url).text
    assert "MAT-CEM" in elemento(formulario, "[data-insumo-de-la-compra]")
    assert "Muros · Entrega de Edificio 1" not in formulario  # el lote va antes de la partida
    assert "Arboleda sintético · Entrega de Edificio 1 · Muros" in formulario

    datos = {
        "cantidad": "2",
        "unidad": "",  # la de Opus
        "precio": "200",
        "fecha": "2026-10-05",
        "partida": str(g.muros(1).pk),
    }
    respuesta = client.post(url, datos)
    assert "no es anterior a la fecha de corte" in respuesta.text

    respuesta = client.post(url, {**datos, "fecha": "2026-09-30"}, follow=True)
    assert "Compra previa de Cemento gris corregida." in respuesta.text
    assert saldo.de(g.muros(1), g.insumo("MAT-CEM")).por_requisitar == D(2)

    respuesta = client.post(_url("quitar_compra_previa", compra.pk), follow=True)
    assert "Compra previa de Cemento gris quitada." in respuesta.text
    assert not previas.de(g.obra).exists()


def _opciones_de_partida(pantalla: str) -> dict[str, str]:
    """Las opciones del campo «Partida de control»: {valor: texto}; la elegida lleva « *»."""
    select = re.search(r'<select name="partida"[^>]*>(.*?)</select>', pantalla, re.S).group(1)
    return {
        valor: texto.strip() + (" *" if elegida else "")
        for valor, elegida, texto in re.findall(
            r'<option value="([^"]*)"( selected)?>([^<]*)</option>', select
        )
    }


def test_corregir_el_precio_de_una_compra_previa_en_una_partida_retirada_la_conserva(client, g):
    muros_del_3, cimentacion_del_3 = g.muros(3), g.cimentacion(3)
    compra = _compra(g, cantidad=3, partida=muros_del_3)
    publicar_sintetico(g.obra, edificio_4_en_lugar_del_3())
    client.force_login(g.compras)
    url = _url("compra_previa", compra.pk)

    opciones = _opciones_de_partida(client.get(url).text)
    # La que ya tiene, elegida y marcada como retirada; para cambiarla, solo las vigentes.
    assert opciones[str(muros_del_3.pk)] == (
        "Arboleda sintético · Entrega de Edificio 3 · Muros (retirada) *"
    )
    assert str(cimentacion_del_3.pk) not in opciones
    assert opciones[""] == "A nivel obra (sin partida)"
    assert opciones[str(g.muros(1).pk)] == "Arboleda sintético · Entrega de Edificio 1 · Muros"
    vigentes = {str(p.pk) for p in vigente.partidas(g.presupuesto)}
    assert set(opciones) == {"", str(muros_del_3.pk)} | vigentes

    datos = {
        "cantidad": "3",
        "unidad": "",
        "precio": "215",
        "fecha": "2026-08-01",
        "partida": str(muros_del_3.pk),
    }
    respuesta = client.post(url, datos, follow=True)

    assert "Compra previa de Cemento gris corregida." in respuesta.text
    corregida = previas.de(g.obra).get()
    assert corregida.precio == D(215)
    assert corregida.partida == muros_del_3
    assert corregida.lote.nombre == "Entrega de Edificio 3"


def test_una_compra_previa_en_una_partida_retirada_cambia_a_una_vigente_o_a_nivel_obra(client, g):
    muros_del_3, cimentacion_del_3 = g.muros(3), g.cimentacion(3)
    compra = _compra(g, cantidad=3, partida=muros_del_3)
    publicar_sintetico(g.obra, edificio_4_en_lugar_del_3())
    client.force_login(g.compras)
    url = _url("compra_previa", compra.pk)
    datos = {
        "cantidad": "3",
        "unidad": "",
        "precio": "200",
        "fecha": "2026-08-01",
    }

    respuesta = client.post(url, {**datos, "partida": str(cimentacion_del_3.pk)})
    assert respuesta.status_code == 200
    assert previas.de(g.obra).get().partida == muros_del_3

    client.post(url, {**datos, "partida": str(g.muros(1).pk)}, follow=True)
    assert previas.de(g.obra).get().partida == g.muros(1)
    # Ya en una vigente, la retirada deja de ofrecerse.
    assert str(muros_del_3.pk) not in _opciones_de_partida(client.get(url).text)

    client.post(url, {**datos, "partida": ""}, follow=True)
    assert previas.de(g.obra).get().partida is None


def _lecturas_al_abrir_y_al_enviar(client, url, datos) -> tuple[int, int, int]:
    """Cuántas veces lee la explosión la pantalla de captura al abrirse y al recibir `datos`,
    escritos sobre lo que manda el formulario abierto (en la captura nueva, con su token), y el
    código con que responde el envío."""
    with CaptureQueriesContext(connection) as al_abrir:
        abierto = envio_al_abrir(client, url, "[data-captura]")
    with CaptureQueriesContext(connection) as al_enviar:
        respuesta = client.post(url, {**abierto, **datos})
    return (
        lecturas_de_la_explosion(al_abrir),
        lecturas_de_la_explosion(al_enviar),
        respuesta.status_code,
    )


CEMENTO_EN_PANTALLA = {
    "cantidad": "3",
    "unidad": "",  # la de Opus
    "precio": "215",
    "fecha": "2026-08-01",
    "partida": "",
}


def test_capturar_una_compra_previa_lee_la_explosion_lo_mismo_que_al_abrir(client, g):
    client.force_login(g.compras)
    url = f"{_url('nueva_compra_previa', g.obra.pk)}?clave=MAT-CEM"

    al_abrir, al_enviar, codigo = _lecturas_al_abrir_y_al_enviar(client, url, CEMENTO_EN_PANTALLA)

    assert codigo == 302
    assert al_abrir > 0
    assert al_enviar == al_abrir
    capturada = previas.de(g.obra).get()
    assert (capturada.insumo, capturada.cantidad) == (g.insumo("MAT-CEM"), D(3))


def test_corregir_una_compra_previa_lee_la_explosion_lo_mismo_que_al_abrir(client, g):
    compra = _compra(g, cantidad=2)
    client.force_login(g.compras)
    url = _url("compra_previa", compra.pk)

    al_abrir, al_enviar, codigo = _lecturas_al_abrir_y_al_enviar(client, url, CEMENTO_EN_PANTALLA)

    assert codigo == 302
    assert al_abrir > 0
    assert al_enviar == al_abrir
    compra.refresh_from_db()
    assert (compra.cantidad, compra.precio) == (D(3), D(215))


def test_un_envio_sin_cantidad_regresa_con_su_error_y_lee_lo_mismo_que_al_abrir(client, g):
    client.force_login(g.compras)
    url = f"{_url('nueva_compra_previa', g.obra.pk)}?clave=MAT-CEM"
    sin_cantidad = {**CEMENTO_EN_PANTALLA, "cantidad": ""}

    al_abrir, al_enviar, codigo = _lecturas_al_abrir_y_al_enviar(client, url, sin_cantidad)

    assert codigo == 200
    assert al_abrir > 0
    assert al_enviar == al_abrir
    assert not previas.de(g.obra).exists()


def test_quien_no_debe_ver_montos_no_los_ve_en_las_compras_previas(client, g):
    _compra(g, cantidad=2, precio=PRECIO)
    almacenista = crear_usuario("almacenista")
    asignar(almacenista, "almacenista", g.obra)
    url = _url("previas", g.obra.pk)

    client.force_login(g.compras)
    assert muestra_monto(client.get(url), PRECIO)
    client.force_login(almacenista)
    pantalla = client.get(url)
    assert "Cemento gris" in pantalla.text
    assert not muestra_monto(pantalla, PRECIO)
    assert not muestra_monto(pantalla, PRECIO * 2)
    assert 'name="archivo"' not in pantalla.text
    assert client.get(_url("plantilla_de_previas", g.obra.pk)).status_code == 403
    assert client.post(url, {}).status_code == 403


def test_desde_las_cotizaciones_se_llega_a_las_compras_previas(client, g):
    client.force_login(g.compras)
    assert _url("previas", g.obra.pk) in client.get(_url("cotizaciones", g.obra.pk)).text


SIN_PARTIDA = "A nivel obra (sin partida)"
CIMENTACION = "Arboleda sintético · Cimentación"
MUROS = "Arboleda sintético · Muros"


def _texto(html: str) -> str:
    return " ".join(re.sub(r"<[^>]+>", " ", html).split())


def _bloques(html: str) -> list[tuple[str, str | None, str | None, list[str]]]:
    """Cada <tbody> de las compras cargadas: (su partida, la banda de la partida si la lleva, la
    del lote si la lleva, las fechas de sus compras en orden)."""
    bloques = []
    for bloque in elementos(elemento(html, "[data-cargadas]"), "[data-grupo]"):
        partida = re.match(r'<tbody[^>]*data-partida="([^"]*)"', bloque).group(1)
        bandas = elementos(bloque, "[data-banda]")
        lotes = elementos(bloque, "[data-sub-banda]")
        fechas = [
            re.search(r'datetime="([^"]+)"', compra).group(1)
            for compra in elementos(bloque, "[data-compra]")
        ]
        banda = _texto(bandas[0]) if bandas else None
        lote = _texto(lotes[0]) if lotes else None
        bloques.append((partida, banda, lote, fechas))
    return bloques


def _ancho(fila: str) -> int:
    """Cuántas columnas abarcan las celdas de una fila."""
    celdas = re.findall(r"<t[hd](?:\s[^>]*)?>", fila)
    return sum(int((re.search(r'colspan="(\d+)"', c) or ["", "1"])[1]) for c in celdas)


def _cargadas_en_desorden(g):
    """Cinco compras capturadas fuera del orden del árbol y de la fecha. Por fecha: sin partida,
    Muros del 2, Muros del 1, Cimentación del 2 y otra vez Muros del 1 (no consecutivas); el
    árbol pone en cada lote Cimentación antes que Muros. Importes: 600, 701, 501, 432.10 y 210."""
    _compra(g, cantidad=3, precio=200, fecha=datetime.date(2026, 8, 9), partida=g.muros(1))
    _compra(
        g,
        clave="MAT-ARE",
        unidad="m3",
        cantidad=2,
        precio=D("350.5"),
        fecha=datetime.date(2026, 7, 31),
    )
    _compra(
        g,
        clave="EQ-REV",
        unidad="hora",
        cantidad=4,
        precio=D("125.25"),
        fecha=datetime.date(2026, 8, 3),
        partida=g.cimentacion(2),
    )
    _compra(
        g,
        clave="MAT-ARE",
        unidad="m3",
        cantidad=1,
        precio=D("432.1"),
        fecha=datetime.date(2026, 8, 2),
        partida=g.muros(1),
    )
    _compra(g, cantidad=1, precio=210, fecha=datetime.date(2026, 8, 1), partida=g.muros(2))


def test_las_compras_previas_se_agrupan_por_presupuesto_partida_y_lote_en_el_orden_del_arbol(
    client, g
):
    _cargadas_en_desorden(g)
    client.force_login(g.compras)

    pantalla = client.get(_url("previas", g.obra.pk)).text

    # En el orden del árbol, no en el de la fecha: la partida con el nombre de su presupuesto y
    # su cuenta, una sola vez aunque tenga dos lotes; dentro de cada lote, por fecha. Lo que no
    # tiene partida, al final aunque sea lo más antiguo.
    assert _bloques(pantalla) == [
        (CIMENTACION, f"{CIMENTACION} 1", "Entrega de Edificio 2 1", ["2026-08-03"]),
        (MUROS, f"{MUROS} 3", "Entrega de Edificio 1 2", ["2026-08-02", "2026-08-09"]),
        (MUROS, None, "Entrega de Edificio 2 1", ["2026-08-01"]),
        (SIN_PARTIDA, f"{SIN_PARTIDA} 1", None, ["2026-07-31"]),
    ]
    assert "Cargado a" not in elemento(pantalla, "[data-cargadas]")  # ya no es una columna


def test_cada_compra_previa_conserva_corregir_y_quitar_dentro_de_su_grupo(client, g):
    _cargadas_en_desorden(g)
    sin_partida = previas.de(g.obra).get(partida=None)
    de_muros = list(previas.de(g.obra).filter(partida=g.muros(1)))
    client.force_login(g.compras)

    pantalla = client.get(_url("previas", g.obra.pk)).text

    grupo = elemento(pantalla, f'[data-grupo="{SIN_PARTIDA}"]')
    assert _url("compra_previa", sin_partida.pk) in grupo
    assert _url("quitar_compra_previa", sin_partida.pk) in grupo
    muros = elemento(pantalla, '[data-grupo="Entrega de Edificio 1"]')
    assert len(de_muros) == 2
    for compra in de_muros:
        assert _url("compra_previa", compra.pk) in muros
        assert _url("quitar_compra_previa", compra.pk) in muros
        assert _url("quitar_compra_previa", compra.pk) not in grupo


def test_solo_quien_ve_costos_ve_el_subtotal_de_cada_grupo_y_el_total(client, g):
    _cargadas_en_desorden(g)
    almacenista = crear_usuario("almacenista")
    asignar(almacenista, "almacenista", g.obra)
    url = _url("previas", g.obra.pk)

    client.force_login(g.compras)
    pantalla = client.get(url).text
    pies = elementos(elemento(pantalla, "[data-cargadas]"), "[data-subtotal-de-grupo]")

    # El de cada partida y, la que se parte en dos lotes, el de cada uno.
    assert [_texto(pie) for pie in pies] == [
        f"Subtotal de {CIMENTACION} $501.00",
        "Subtotal de Entrega de Edificio 1 $1,032.10",
        "Subtotal de Entrega de Edificio 2 $210.00",
        f"Subtotal de {MUROS} $1,242.10",
        f"Subtotal de {SIN_PARTIDA} $701.00",
    ]
    assert muestra_monto(elemento(pantalla, "[data-total]"), D("2444.10"))
    # Bajo el importe y cerrando la columna de acciones, como el total.
    columnas = len(re.findall(r'<th scope="col"', elemento(pantalla, "[data-cargadas]")))
    assert columnas == 7
    assert {_ancho(pie) for pie in pies} == {columnas}
    assert _ancho(elemento(pantalla, "[data-total]")) == columnas

    client.force_login(almacenista)
    pantalla = client.get(url).text
    assert len(elementos(pantalla, "[data-grupo]")) == 4
    assert "data-subtotal-de-grupo" not in pantalla
    assert "data-total" not in pantalla
    assert not muestra_monto(pantalla, D("1032.10"))
    assert not muestra_monto(pantalla, D("2444.10"))


def test_las_partidas_y_los_lotes_retirados_salen_al_final_y_rotulados(client, g):
    _compra(g, cantidad=3, fecha=datetime.date(2026, 8, 1), partida=g.muros(3))
    _compra(g, cantidad=1, fecha=datetime.date(2026, 8, 2), partida=g.muros(2))
    _compra(g, cantidad=2, fecha=datetime.date(2026, 8, 3))
    publicar_sintetico(g.obra, edificio_4_en_lugar_del_3())
    client.force_login(g.compras)

    pantalla = client.get(_url("previas", g.obra.pk)).text

    assert [(banda, lote) for _, banda, lote, _ in _bloques(pantalla)] == [
        (f"{MUROS} 1", "Entrega de Edificio 2 1"),
        (f"{MUROS} · retirada 1", "Entrega de Edificio 3 · retirado 1"),
        (f"{SIN_PARTIDA} 1", None),
    ]


def test_las_compras_previas_y_sus_partidas_van_en_el_orden_comun_de_los_presupuestos(client):
    """Una compra en cada presupuesto, capturadas en el orden de alta (Prototipo 10, Accesos,
    Prototipo 2): las bandas y las partidas del catálogo (el selector de partida y la plantilla)
    salen Prototipo 2, Prototipo 10, Accesos (spec #572), no por nombre ni por el de alta."""
    t = tres_presupuestos()
    edificio_1 = "Entrega de Edificio 1"
    for presupuesto, nombre, lote in (
        ("Prototipo 10", "Muros", edificio_1),
        ("Accesos", "Entrega de Edificio 2", None),
        ("Prototipo 2", "Muros", edificio_1),
    ):
        datos = {
            "clave": "MAT-CEM",
            "cantidad": 1,
            "unidad": "bulto",
            "precio": 200,
            "fecha": datetime.date(2026, 8, 1),
            "partida": t.partida(presupuesto, nombre, lote),
        }
        previas.guardar(t.compras, t.obra, datos)
    client.force_login(t.compras)

    pantalla = client.get(_url("previas", t.obra.pk)).text

    assert [partida for partida, _, _, _ in _bloques(pantalla)] == [
        "Prototipo 2 · Muros",
        "Prototipo 10 · Muros",
        "Accesos · Entrega de Edificio 2",
    ]
    catalogo = previas.Catalogo.de(t.obra).partidas
    assert list(dict.fromkeys(p.presupuesto for p in catalogo)) == [
        "Prototipo 2",
        "Prototipo 10",
        "Accesos",
    ]
    for nombre in ("Prototipo 2", "Prototipo 10", "Accesos"):
        suyas = [p.partida for p in catalogo if p.presupuesto == nombre]
        assert suyas == list(vigente.partidas(t.presupuestos[nombre]))
    # Cada presupuesto con todas las suyas, una tras otra: la vivienda, Muros y Cimentación en
    # cada uno de sus tres lotes; Accesos, sus tres edificios.
    assert [p.presupuesto for p in catalogo] == (
        ["Prototipo 2"] * 6 + ["Prototipo 10"] * 6 + ["Accesos"] * 3
    )
