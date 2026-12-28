"""El PDF de la estimación al cliente (#205): carta horizontal con el encabezado del contrato y el
pie de firmas en cada página y sus cinco secciones (Carátula, Estimación, Generador, Croquis y
Reporte fotográfico). El de borrador lleva la marca de agua y ninguna imagen de firma (ADR 0007);
el definitivo (#206 lo emite) lleva las firmas y no la marca. Todo con datos inventados."""

import datetime
import io
import re
import time
from decimal import Decimal as D

import pypdf
import pytest
from reportlab import rl_config
from reportlab.lib.units import cm

import archivos
from cobro import borradores, catalogo, contratos, estimaciones, pdf
from cobro.models import Firmante, FotoDeLaEstimacion, Papel, PlanoDeConjunto
from cobro.tests.imagenes import paginas, plano_pdf, plano_png, png, tamanos_de_imagenes
from cobro.tests.utiles import a_mano, capturar, emitir, ligado

pytestmark = pytest.mark.django_db

SECCIONES = ["Carátula", "Estimación", "Generador", "Croquis", "Reporte fotográfico"]
FIRMA = (123, 45)  # el tamaño de la imagen de firma: ninguna otra imagen lo tiene


def _guardar(datos: bytes, tipo="image/png", prefijo="pruebas/") -> str:
    return archivos.guardar(prefijo, datos, tipo)


@pytest.fixture
def firmado(archivos_en_memoria, del_valle):
    for papel, nombre, cargo in [
        (Papel.REALIZO, "Ana Torres Ruiz", "Representante legal"),
        (Papel.AUTORIZO, "Luis Pérez Gómez", "Gerente estatal de obras"),
    ]:
        Firmante.objects.create(
            contrato=del_valle,
            papel=papel,
            nombre=nombre,
            cargo=cargo,
            firma=_guardar(png(*FIRMA, transparente=True), prefijo="firmas/"),
        )
    return del_valle


def _plano(contrato, control, nombre="Conjunto etapa 1", datos=None, tipo="image/png"):
    return PlanoDeConjunto.objects.create(
        contrato=contrato,
        nombre=nombre,
        archivo=_guardar(datos or plano_png(), tipo),
        subido_por=control,
        subido_en=datetime.datetime(2026, 10, 1, tzinfo=datetime.UTC),
    )


def _fotos(estimacion, concepto, cuantas):
    from cobro.tests.imagenes import foto

    for i in range(cuantas):
        FotoDeLaEstimacion.objects.create(
            estimacion=estimacion,
            concepto=concepto,
            clave=_guardar(foto(i), "image/jpeg", "fotos/"),
        )


@pytest.fixture
def borrador(obra, control, firmado, lotes, muros, archivos_en_memoria):
    """Un concepto por edificio ligado al Muro PB (terminado en el Edificio 1), uno a mano, con
    su plano y sus fotos."""
    contratos.agregar_anticipo(
        firmado, numero="A-1", fecha=datetime.date(2026, 10, 1), monto=D("3000000")
    )
    muro = ligado(firmado, control, "edificio", [muros["Muro PB"]], clave="VIV-MU-4.2.1")
    banqueta = a_mano(firmado, control, clave="URB-9.1")
    capturar(archivos_en_memoria, obra, control, lotes[0], [muros["Muro PB"]])
    plano = _plano(firmado, control)
    muro.planos.add(plano)
    banqueta.planos.add(plano)
    elegido = borradores.crear(control, firmado)
    borradores.a_mano(elegido, banqueta, volumen=D("12.5"), renglones=[("Calle Pino", D("12.5"))])
    _fotos(elegido, muro, 2)
    _fotos(elegido, banqueta, 1)
    return elegido


def test_el_borrador_tiene_las_cinco_secciones_en_orden_con_encabezado_y_marca_en_cada_hoja(
    borrador,
):
    hojas = paginas(pdf.de_la_estimacion(borrador))

    primeras = [next(i for i, h in enumerate(hojas) if s in h.splitlines()) for s in SECCIONES]
    assert primeras == sorted(primeras)
    assert primeras[0] == 0
    for n, hoja in enumerate(hojas, start=1):
        assert "Contrato INF-0001" in hoja, n
        assert "Constructora del Valle de Ayala" in hoja, n
        assert f"Hoja {n:02d} de {len(hojas):02d}" in hoja, n
        assert "Estimación 1" in hoja, n
        assert "BORRADOR" in hoja, n
        assert "Ana Torres Ruiz" in hoja and "Gerente estatal de obras" in hoja, n


def test_el_borrador_no_lleva_ninguna_imagen_de_firma_y_el_definitivo_en_cada_hoja(borrador):
    del_borrador = pdf.de_la_estimacion(borrador)
    definitivo = pdf.de_la_estimacion(borrador, definitivo=True)

    assert all(FIRMA not in imagenes for imagenes in tamanos_de_imagenes(del_borrador))
    assert all(FIRMA in imagenes for imagenes in tamanos_de_imagenes(definitivo))
    assert all("BORRADOR" not in hoja for hoja in paginas(definitivo))


# Carátula.


def test_con_dos_emitidas_y_un_borrador_la_caratula_lleva_tres_filas_dobles_y_resta_las_tres(
    archivos_en_memoria, control, del_valle
):
    banqueta = a_mano(del_valle, control, cantidad=D("1000"))
    for volumen in (D("100"), D("200")):
        anterior = borradores.crear(control, del_valle)
        borradores.a_mano(anterior, banqueta, volumen=volumen, renglones=[("Calle", volumen)])
        emitir(anterior)
    borrador = borradores.crear(control, del_valle)
    borradores.a_mano(borrador, banqueta, volumen=D("300"), renglones=[("Calle", D("300"))])

    (caratula,) = [h for h in paginas(pdf.de_la_estimacion(borrador)) if "Carátula" in h]

    assert caratula.count(" Financiero $") == 3
    assert caratula.count(" Físico ") == 3
    # Importes de 35 000, 70 000 y 105 000 sobre un monto de 10 000 000.
    assert "Financiero $35,000.00 0.35 %" in caratula
    assert "Financiero $105,000.00 1.05 %" in caratula
    assert "Saldo por ejercer $9,790,000.00" in caratula


# Estimación y Generador.


@pytest.fixture
def con_viviendas(obra, control, presupuesto, del_valle, lotes, muros, archivos_en_memoria):
    """Un concepto por vivienda (dos por nivel, Norte y Sur) con 8 viviendas en la estimación 1
    emitida, 2 en la 2 y 5 en el borrador; los edificios 2 y 3 en la manzana M-7."""
    from presupuesto import ficha_del_lote, viviendas

    viviendas.guardar_prototipo(
        control, presupuesto, {nivel: ["Norte", "Sur"] for nivel in ("PB", "N1", "N2", "N3")}
    )
    manzana = ficha_del_lote.nueva_manzana(obra, "M-7")
    for lote in lotes[1:]:
        ficha_del_lote.cambiar(lote, manzana=manzana, etapa=None)
    todos = [muros[f"Muro {n}"] for n in ("PB", "N1", "N2", "N3")]
    concepto = ligado(del_valle, control, "vivienda", todos, clave="VIV-1")
    capturar(archivos_en_memoria, obra, control, lotes[0], todos)
    emitir(borradores.crear(control, del_valle))
    capturar(archivos_en_memoria, obra, control, lotes[1], [muros["Muro PB"]])
    emitir(borradores.crear(control, del_valle))
    capturar(archivos_en_memoria, obra, control, lotes[1], [muros["Muro N1"]])
    capturar(archivos_en_memoria, obra, control, lotes[2], [muros["Muro PB"], muros["Muro N1"]])
    borrador = borradores.crear(control, del_valle)
    borradores.elegir_unidades(borrador, concepto, excluidas=[(lotes[2], "N1", "Sur")])
    return borrador


def test_la_estimacion_muestra_anterior_de_esta_acumulado_e_importe(
    archivos_en_memoria, con_viviendas
):
    hojas = paginas(pdf.de_la_estimacion(con_viviendas))

    (estimacion,) = [h for h in hojas if "Estimación" in h.splitlines()]
    # Contractual 100, P.A. 1 000, presupuestado 100 000; anterior 2 (la 2), acumulado anterior
    # 10 (8 de la 1 y 2 de la 2), de esta 5, acumulado 15 e importe 5 × 1 000.
    assert "VIV-1 Muros VIVIENDA 100 $1,000.00 $100,000.00 2 10 5 15 $5,000.00" in estimacion
    assert "Total de la estimación $5,000.00" in estimacion
    assert "Total de esta hoja $5,000.00 · Acumulado $5,000.00" in estimacion


def test_el_generador_de_un_concepto_por_vivienda_imprime_donde_esta_cada_una_y_suma_5(
    archivos_en_memoria, con_viviendas
):
    hojas = paginas(pdf.de_la_estimacion(con_viviendas))

    (generador,) = [h for h in hojas if "Generador" in h.splitlines()]
    renglones = [linea for linea in generador.splitlines() if linea.startswith("M-7 ")]
    assert renglones == [
        "M-7 Entrega de Edificio 2 N1 Norte 1",
        "M-7 Entrega de Edificio 2 N1 Sur 1",
        "M-7 Entrega de Edificio 3 PB Norte 1",
        "M-7 Entrega de Edificio 3 PB Sur 1",
        "M-7 Entrega de Edificio 3 N1 Norte 1",
    ]
    assert "Total 5" in generador.splitlines()


def test_cada_hoja_de_la_estimacion_lleva_su_total_y_el_acumulado(
    archivos_en_memoria, control, del_valle
):
    conceptos = [
        a_mano(del_valle, control, clave=f"URB-{n:02d}", precio=D("100")) for n in range(1, 61)
    ]
    borrador = borradores.crear(control, del_valle)
    for concepto in conceptos:
        borradores.a_mano(borrador, concepto, volumen=D("1"), renglones=[("Calle", D("1"))])

    hojas = [h for h in paginas(pdf.de_la_estimacion(borrador)) if "URB-01 " in h or "URB-60 " in h]
    totales = [
        linea for h in hojas for linea in h.splitlines() if linea.startswith("Total de esta hoja")
    ]

    assert len(totales) >= 2
    assert totales[-1].endswith("Acumulado $6,000.00")
    # «Total de esta hoja $X · Acumulado $Y»: las dos cifras de cada hoja.
    cifras = [[D(c.split(" ")[0].replace(",", "")) for c in t.split("$")[1:]] for t in totales]
    por_hoja = [total for total, _ in cifras]
    acumulados = [acumulado for _, acumulado in cifras]
    assert sum(por_hoja) == D("6000")
    # El acumulado de cada hoja es la suma de los totales hasta ella, no el de la estimación.
    assert acumulados == [sum(por_hoja[: n + 1]) for n in range(len(por_hoja))]
    assert acumulados[0] == por_hoja[0] < D("6000")


# Una descripción de tantas letras, en palabras numeradas: ninguna se pierde ni se repite.


def _de_largo(letras: int) -> str:
    palabras = [f"p{n:04d}" for n in range(1, letras // 6 + 2)]
    return " ".join(palabras)[:letras].rsplit(" ", 1)[0]


def _concepto_de_largo(contrato, quien, letras: int):
    return catalogo.agregar(
        quien,
        contrato,
        clave="URB-LARGO",
        grupo="9 Urbanización",
        descripcion=_de_largo(letras),
        unidad="M2",
        cantidad=D("250"),
        precio_alzado=D("100"),
    )


# Con 1,600 letras su renglón ya mide más que la hoja; con 7,000, más que tres.
@pytest.mark.parametrize("letras", [1600, 7000])
@pytest.mark.parametrize("volumen", [None, D("2")], ids=["sin-volumen", "con-volumen"])
def test_un_concepto_de_descripcion_larga_sigue_en_la_otra_hoja(
    archivos_en_memoria, control, del_valle, letras, volumen
):
    largo = _concepto_de_largo(del_valle, control, letras)
    corto = a_mano(del_valle, control, clave="URB-CORTO", precio=D("30"))
    borrador = borradores.crear(control, del_valle)
    borradores.a_mano(borrador, corto, volumen=D("1"), renglones=[("Calle", D("1"))])
    if volumen is not None:
        borradores.a_mano(borrador, largo, volumen=volumen, renglones=[("Calle", volumen)])

    hojas = paginas(pdf.de_la_estimacion(borrador))

    # Las de la sección, de su título al del Generador.
    de_la_seccion = [
        n
        for n, hoja in enumerate(hojas)
        if "Estimación" in hoja.splitlines() or "Total de la estimación" in hoja
    ]
    seccion = "\n".join(hojas[de_la_seccion[0] : de_la_seccion[-1] + 1])
    assert re.findall(r"\bp\d{4}\b", seccion) == largo.descripcion.split()
    # Su importe cuenta una sola vez, en la hoja donde empieza su renglón.
    total = D("30") + 100 * (volumen or 0)
    por_hoja = re.findall(r"Total de esta hoja \$([\d.]+) · Acumulado \$([\d.]+)", seccion)
    assert sum(D(de_la_hoja) for de_la_hoja, _ in por_hoja) == total
    assert D(por_hoja[-1][1]) == total


# Croquis y reporte fotográfico.


def _altos_de_las_imagenes(datos: bytes) -> list[list[float]]:
    """Por página, el alto en puntos con que se dibuja cada imagen."""
    por_pagina = []
    for pagina in pypdf.PdfReader(io.BytesIO(datos)).pages:
        altos = []

        def visitar(operador, _, matriz, __, altos=altos):
            if operador == b"Do":
                altos.append(matriz[3])

        pagina.extract_text(visitor_operand_before=visitar)
        por_pagina.append(altos)
    return por_pagina


@pytest.mark.parametrize("letras", [60, 400, 1200, 2500, 7000])
def test_las_cuatro_fotos_van_en_la_misma_hoja_y_se_ven_aunque_la_descripcion_sea_larga(
    archivos_en_memoria, control, del_valle, letras
):
    """La descripción les quita lugar, pero ninguna foto baja de unos 4 cm de alto: si no caben
    así en la hoja de la descripción, van en la siguiente."""
    largo = _concepto_de_largo(del_valle, control, letras)
    borrador = borradores.crear(control, del_valle)
    borradores.a_mano(borrador, largo, volumen=D("1"), renglones=[("Calle", D("1"))])
    _fotos(borrador, largo, 5)

    datos = pdf.de_la_estimacion(borrador)

    fotos_por_hoja = [len(i) for i in tamanos_de_imagenes(datos)]
    assert [cuantas for cuantas in fotos_por_hoja if cuantas] == [4, 1]
    altos = [round(alto / cm, 1) for hoja in _altos_de_las_imagenes(datos) for alto in hoja]
    assert len(altos) == 5
    assert min(altos) >= 3.7  # los 4 cm de su renglón, menos el relleno de la tabla


def test_el_reporte_fotografico_pone_cuatro_fotos_por_hoja_reducidas(
    archivos_en_memoria, control, del_valle
):
    banqueta = a_mano(del_valle, control, clave="URB-9.1")
    borrador = borradores.crear(control, del_valle)
    borradores.a_mano(borrador, banqueta, volumen=D("1"), renglones=[("Calle", D("1"))])
    from cobro.tests.imagenes import foto

    for semilla in range(6):
        FotoDeLaEstimacion.objects.create(
            estimacion=borrador,
            concepto=banqueta,
            clave=_guardar(foto(semilla, 2400, 1800), "image/jpeg", "fotos/"),
        )

    datos = pdf.de_la_estimacion(borrador)

    hojas, imagenes = paginas(datos), tamanos_de_imagenes(datos)
    del_reporte = [i for i, h in enumerate(hojas) if "Fotos, hoja" in h]
    assert [len(imagenes[i]) for i in del_reporte] == [4, 2]
    assert all(max(t) <= 1600 for i in del_reporte for t in imagenes[i])
    assert "Fotos, hoja 2 de 2" in hojas[del_reporte[1]]


def test_un_plano_en_pdf_se_pega_en_su_hoja_del_croquis(archivos_en_memoria, control, del_valle):
    banqueta = a_mano(del_valle, control, clave="URB-9.1")
    banqueta.planos.add(
        _plano(
            del_valle, control, datos=plano_pdf("LOTIFICACION ETAPA UNO"), tipo="application/pdf"
        )
    )
    borrador = borradores.crear(control, del_valle)
    borradores.a_mano(borrador, banqueta, volumen=D("1"), renglones=[("Calle", D("1"))])

    hojas = paginas(pdf.de_la_estimacion(borrador))

    (croquis,) = [h for h in hojas if "Croquis" in h.splitlines()]
    assert "LOTIFICACION ETAPA UNO" in croquis
    assert all("Hoja" in h and "BORRADOR" in h for h in hojas)


def _con_contrasena() -> bytes:
    cerrado = pypdf.PdfWriter(clone_from=pypdf.PdfReader(io.BytesIO(plano_pdf("CERRADO"))))
    cerrado.encrypt("abeto", algorithm="RC4-128")
    return _escrito(cerrado)


def _sin_medidas() -> bytes:
    sin_ancho = pypdf.PdfWriter()
    sin_ancho.add_blank_page(width=0, height=500)
    return _escrito(sin_ancho)


def _escrito(escritor: pypdf.PdfWriter) -> bytes:
    salida = io.BytesIO()
    escritor.write(salida)
    return salida.getvalue()


PLANOS_QUE_NO_SE_LEEN = {
    "con contraseña": _con_contrasena,
    "cortado": lambda: plano_pdf("CORTADO")[:400],
    "no es PDF": lambda: b"<html>no es un plano</html>",
    "sin páginas": lambda: _escrito(pypdf.PdfWriter()),
    "sin medidas": _sin_medidas,
}


@pytest.fixture(params=PLANOS_QUE_NO_SE_LEEN)
def con_un_plano_malo(request, archivos_en_memoria, control, del_valle):
    """Un borrador con dos conceptos y su plano en PDF: el de URB-1 se lee; el de URB-2, no."""
    bueno, malo = (a_mano(del_valle, control, clave=clave) for clave in ("URB-1", "URB-2"))
    for concepto, nombre, datos in (
        (bueno, "Etapa uno", plano_pdf("LOTIFICACION ETAPA UNO")),
        (malo, "Etapa dos", PLANOS_QUE_NO_SE_LEEN[request.param]()),
    ):
        concepto.planos.add(_plano(del_valle, control, nombre, datos, "application/pdf"))
    borrador = borradores.crear(control, del_valle)
    for concepto in (bueno, malo):
        borradores.a_mano(borrador, concepto, volumen=D("1"), renglones=[("Calle", D("1"))])
    return borrador


def test_el_borrador_sale_aunque_un_plano_en_pdf_no_se_pueda_leer(con_un_plano_malo):
    hojas = paginas(pdf.de_la_estimacion(con_un_plano_malo))

    (el_bueno,) = [h for h in hojas if "Plano de conjunto: Etapa uno" in h]
    (el_malo,) = [h for h in hojas if "Plano de conjunto: Etapa dos" in h]
    assert "No se pudo leer el plano." in el_malo
    # Control: el que se lee sale pegado, sin el aviso.
    assert "LOTIFICACION ETAPA UNO" in el_bueno
    assert "No se pudo leer el plano." not in el_bueno


def test_el_definitivo_no_sale_con_un_plano_en_pdf_que_no_se_puede_leer(con_un_plano_malo):
    with pytest.raises(pdf.PdfRechazado) as rechazo:
        pdf.de_la_estimacion(con_un_plano_malo, definitivo=True)

    assert str(rechazo.value) == (
        "El plano «Etapa dos» de URB-2 no se puede leer (¿pide contraseña o está dañado?)."
    )


FALTANTE = "fotos/ya-no-esta.jpg"  # la clave de una foto que ya no está en el bucket


def _heic() -> str:
    return _guardar(b"\x00\x00\x00\x18ftypheic no es jpeg", "image/heic", "fotos/")


def _con_fotos(control, del_valle, *claves):
    """Un borrador con el concepto URB-9.1 y una foto por cada clave del bucket."""
    banqueta = a_mano(del_valle, control, clave="URB-9.1")
    borrador = borradores.crear(control, del_valle)
    borradores.a_mano(borrador, banqueta, volumen=D("1"), renglones=[("Calle", D("1"))])
    for clave in claves:
        FotoDeLaEstimacion.objects.create(estimacion=borrador, concepto=banqueta, clave=clave)
    return borrador


def test_el_borrador_sale_aunque_una_foto_no_se_pueda_leer(archivos_en_memoria, control, del_valle):
    borrador = _con_fotos(control, del_valle, _heic(), FALTANTE)

    hojas = paginas(pdf.de_la_estimacion(borrador))

    assert sum(h.count("No se pudo leer la imagen.") for h in hojas) == 2


# Cada razón con su foto sola: con las dos, la otra lanzaría el mismo rechazo.


def test_el_definitivo_no_sale_con_una_foto_que_no_se_puede_leer(
    archivos_en_memoria, control, del_valle
):
    borrador = _con_fotos(control, del_valle, _heic())

    with pytest.raises(pdf.PdfRechazado, match=r"Una foto de URB-9\.1 no se puede leer"):
        pdf.de_la_estimacion(borrador, definitivo=True)


def test_el_definitivo_no_sale_con_una_foto_que_ya_no_esta(archivos_en_memoria, control, del_valle):
    borrador = _con_fotos(control, del_valle, FALTANTE)

    with pytest.raises(pdf.PdfRechazado, match=r"Una foto de URB-9\.1 ya no está"):
        pdf.de_la_estimacion(borrador, definitivo=True)


def test_20_conceptos_con_20_planos_y_80_fotos_de_3_mb_caben_en_20_mb_y_60_segundos(
    archivos_en_memoria, control, firmado
):
    from cobro.tests.imagenes import foto_de_celular

    fotos = [foto_de_celular(semilla) for semilla in range(8)]
    assert min(len(f) for f in fotos) >= 3 * archivos.MEGA
    conceptos = [
        a_mano(firmado, control, clave=f"URB-{n:02d}", precio=D("1000")) for n in range(20)
    ]
    borrador = borradores.crear(control, firmado)
    for n, concepto in enumerate(conceptos):
        borradores.a_mano(borrador, concepto, volumen=D("1"), renglones=[("Calle", D("1"))])
        concepto.planos.add(
            _plano(firmado, control, nombre=f"Conjunto {n}", datos=plano_png(n, 3300, 2550))
        )
        for i in range(4):
            FotoDeLaEstimacion.objects.create(
                estimacion=borrador,
                concepto=concepto,
                clave=_guardar(fotos[(n * 4 + i) % len(fotos)], "image/jpeg", "fotos/"),
            )

    inicio = time.perf_counter()
    datos = pdf.de_la_estimacion(borrador)
    segundos = time.perf_counter() - inicio

    assert len(datos) < pdf.PESO_MAXIMO
    assert segundos < 60
    assert pdf.peso_estimado(estimaciones.de(borrador)) < pdf.PESO_MAXIMO
    assert sum(len(i) for i in tamanos_de_imagenes(datos)) == 80 + 20


def test_el_peso_estimado_cuenta_el_tope_de_cada_foto_y_cada_plano_una_vez(
    archivos_en_memoria, control, del_valle
):
    muros = a_mano(del_valle, control, clave="VIV-1")
    banqueta = a_mano(del_valle, control, clave="URB-9.1")
    borrador = borradores.crear(control, del_valle)
    for concepto in (muros, banqueta):
        borradores.a_mano(borrador, concepto, volumen=D("1"), renglones=[("Calle", D("1"))])
    sin_nada = pdf.peso_estimado(estimaciones.de(borrador))

    _fotos(borrador, muros, 3)
    con_fotos = pdf.peso_estimado(estimaciones.de(borrador))
    plano = _plano(del_valle, control, datos=b"\x89PNG" + b"0" * 5000)
    muros.planos.add(plano)
    con_plano = pdf.peso_estimado(estimaciones.de(borrador))
    banqueta.planos.add(plano)

    assert con_fotos - sin_nada == 3 * pdf.TOPE_POR_FOTO
    assert con_plano - con_fotos == 5004
    assert pdf.peso_estimado(estimaciones.de(borrador)) == con_plano


# El web atiende con hilos (`gunicorn.conf.py`).


def test_armar_el_pdf_no_cambia_un_ajuste_de_reportlab_que_comparten_los_hilos(borrador):
    """Apagarlo y devolverlo alrededor de cada PDF lo dejaba apagado o encendido a media
    construcción del de otro hilo: se apaga una vez, al importar."""
    assert rl_config.useA85 == 0

    datos = pdf.de_la_estimacion(borrador)

    assert b"ASCII85Decode" not in datos
    assert rl_config.useA85 == 0
