"""Un concepto cuenta por unidades o a mano, no por las dos (ADR 0006, #406). Las cifras delatan
la suma: 120 M2 a mano a P.A. $350 frente a 2 edificios terminados son 2 y $700, no 122 y $42,700.
Todo con datos inventados."""

import re
from decimal import Decimal as D
from html import unescape

import pytest
from django.urls import reverse

from cobro import borradores, catalogo, emision, estimaciones, pdf
from cobro.models import RenglonDelGenerador, VolumenAMano
from cobro.tests.imagenes import paginas
from cobro.tests.utiles import a_mano, capturar, emitir, ligado
from tests.elementos import elemento, mensajes

pytestmark = pytest.mark.django_db

# El aviso de un concepto ligado después de emitir su volumen a mano: cierto se haya traído o no.
AVISO_DE_120 = (
    ">Los 120 M2 a mano de la estimación cancelada ya no cuentan: este concepto tiene posiciones "
    "ligadas y cuenta por unidades.<"
)


@pytest.fixture
def banqueta(control, del_valle):
    """«9.1 Banqueta» a P.A. $350: ya tiene unidad de conteo y todavía ninguna posición."""
    return catalogo.agregar(
        control,
        del_valle,
        clave="9.1",
        grupo="9 Urbanización",
        descripcion="Banqueta",
        unidad="M2",
        cantidad=D("250"),
        precio_alzado=D("350"),
        unidad_de_conteo="edificio",
    )


def _a_mano(borrador, concepto, volumen, donde="Calle Pino"):
    borradores.a_mano(borrador, concepto, volumen=volumen, renglones=[(donde, volumen)])


def _ligadas(concepto):
    return [p.nombre for p in catalogo.ligadas(concepto)]


# Ligar un concepto que ya lleva volumen a mano.


@pytest.mark.parametrize("liga", [catalogo.ligar, catalogo.elegir_posiciones])
def test_ligar_un_concepto_con_volumen_en_el_borrador_se_rechaza_y_vaciarlo_lo_deja_ligar(
    liga, control, del_valle, muros, banqueta
):
    borrador = borradores.crear(control, del_valle)
    _a_mano(borrador, banqueta, D("120"))

    with pytest.raises(catalogo.CatalogoRechazado) as rechazo:
        liga(banqueta, [muros["Muro PB"].clave])

    assert "«9.1 Banqueta»" in str(rechazo.value)
    assert "Vacía primero su volumen a mano" in str(rechazo.value)
    assert _ligadas(banqueta) == []

    # Lo que el mensaje pide es lo que destraba: sin volumen se liga.
    borradores.a_mano(borrador, banqueta, volumen=None, renglones=[])
    liga(banqueta, [muros["Muro PB"].clave])
    assert _ligadas(banqueta) == ["Muro PB"]


def test_guardar_posiciones_en_la_pantalla_lo_rechaza_con_el_mensaje_y_otro_concepto_se_liga(
    client, control, del_valle, muros, banqueta
):
    muro = catalogo.agregar(
        control,
        del_valle,
        clave="4.2.1",
        grupo="4.2 Obra civil",
        descripcion="Muros",
        unidad="EDIFICIO",
        cantidad=D("100"),
        precio_alzado=D("1000"),
        unidad_de_conteo="edificio",
    )
    borrador = borradores.crear(control, del_valle)
    _a_mano(borrador, banqueta, D("120"))
    client.force_login(control)

    rechazo = client.post(
        reverse("cobro:posiciones", args=[banqueta.pk]),
        {"posicion": [muros["Muro PB"].clave]},
        follow=True,
    )
    aceptado = client.post(
        reverse("cobro:posiciones", args=[muro.pk]),
        {"posicion": [muros["Muro N1"].clave]},
        follow=True,
    )

    (mensaje,) = mensajes(rechazo.text)
    assert "«9.1 Banqueta» tiene volumen a mano" in mensaje
    assert "Vacía primero su volumen a mano" in mensaje
    assert _ligadas(banqueta) == []
    # El mismo borrador, otro concepto sin volumen: se liga igual que hoy.
    assert mensajes(aceptado.text) == ["Posiciones de 4.2.1 guardadas."]
    assert _ligadas(muro) == ["Muro N1"]


def test_guardar_sin_marcar_ninguna_no_se_rechaza_aunque_lleve_volumen(
    control, del_valle, muros, banqueta
):
    """No liga nada: el concepto sigue a mano, con su volumen."""
    borrador = borradores.crear(control, del_valle)
    _a_mano(borrador, banqueta, D("120"))

    catalogo.elegir_posiciones(banqueta, [])

    assert _ligadas(banqueta) == []
    assert VolumenAMano.objects.filter(estimacion=borrador, concepto=banqueta).exists()


def test_el_volumen_de_una_estimacion_ya_emitida_no_estorba_para_ligar(
    control, del_valle, muros, banqueta
):
    borrador = borradores.crear(control, del_valle)
    _a_mano(borrador, banqueta, D("120"))
    emitir(borrador)

    catalogo.ligar(banqueta, [muros["Muro PB"].clave])

    assert _ligadas(banqueta) == ["Muro PB"]


def test_un_ligado_sigue_rechazando_la_captura_a_mano_y_uno_sin_ligar_la_guarda(
    control, del_valle, muros, banqueta
):
    muro = ligado(del_valle, control, "edificio", [muros["Muro PB"]])
    guarnicion = a_mano(del_valle, control, clave="9.2")
    borrador = borradores.crear(control, del_valle)

    with pytest.raises(borradores.EstimacionRechazada, match=r"«4\.2\.1» tiene posiciones"):
        _a_mano(borrador, muro, D("120"))
    _a_mano(borrador, guarnicion, D("30"))

    assert list(
        VolumenAMano.objects.filter(estimacion=borrador).values_list("concepto", "volumen")
    ) == [(guarnicion.pk, D("30"))]


# Un borrador que quedó con las dos cosas.


@pytest.fixture
def con_los_dos(obra, control, del_valle, lotes, muros, banqueta, archivos_en_memoria):
    """El borrador con la banqueta ligada, 2 edificios terminados y además 120 a mano, y una
    guarnición a mano (30 a P.A. $80). Las guardas ya no dejan llegar a las dos cosas: se pone
    directo, como lo dejaría un borrador de antes de ellas."""
    catalogo.ligar(banqueta, [muros["Muro PB"].clave])
    guarnicion = a_mano(del_valle, control, clave="9.2", precio=D("80"))
    for lote in lotes[:2]:
        capturar(archivos_en_memoria, obra, control, lote, [muros["Muro PB"]])
    borrador = borradores.crear(control, del_valle)
    volumen = VolumenAMano.objects.create(estimacion=borrador, concepto=banqueta, volumen=D("120"))
    RenglonDelGenerador.objects.create(volumen=volumen, texto="Calle Pino", cantidad=D("120"))
    _a_mano(borrador, guarnicion, D("30"), donde="Calle Reforma")
    return borrador, guarnicion


def _fila(client, borrador, concepto):
    html = client.get(reverse("cobro:borrador", args=[borrador.pk])).text
    return elemento(html, f"[data-concepto='{concepto.pk}']")


def _celda(fila, etiqueta):
    """Lo que dice la celda de esa columna, como se lee."""
    celda = elemento(fila, f"[data-etiqueta='{etiqueta}']")
    return " ".join(unescape(re.sub(r"<[^>]+>", " ", celda)).split())


def test_la_fila_de_un_concepto_ligado_cuenta_solo_sus_unidades(
    client, control, banqueta, con_los_dos
):
    borrador, guarnicion = con_los_dos
    client.force_login(control)

    ligada = _fila(client, borrador, banqueta)
    a_mano_sigue = _fila(client, borrador, guarnicion)

    assert _celda(ligada, "Esta estimación") == "2 M2"
    assert _celda(ligada, "Acumulado") == "2 de 250"
    assert _celda(ligada, "Importe") == "$700.00"
    # El concepto a mano del mismo borrador sigue contando su volumen.
    assert _celda(a_mano_sigue, "Esta estimación") == "30 M2"
    assert _celda(a_mano_sigue, "Importe") == "$2,400.00"
    assert estimaciones.de(borrador).importe == D("3100.00")


def test_la_vista_previa_y_el_pdf_imprimen_las_unidades_sin_el_volumen_que_no_cuenta(
    client, control, con_los_dos
):
    borrador, guarnicion = con_los_dos
    client.force_login(control)

    vista_previa = client.get(reverse("cobro:estimacion", args=[borrador.pk])).text
    impreso = "\n".join(paginas(pdf.de_la_estimacion(borrador)))

    assert "Calle Pino" not in vista_previa
    assert "Calle Reforma" in elemento(vista_previa, f"[data-generador='{guarnicion.pk}']")
    assert "9.1 · Banqueta · 2 M2" in impreso
    assert "9.2 · Banqueta · 30 M2" in impreso


def test_lo_que_el_borrador_no_conto_no_se_emite_ni_lo_arrastra_la_siguiente(
    client, control, del_valle, banqueta, con_los_dos
):
    borrador, guarnicion = con_los_dos
    client.force_login(control)

    emitida = emitir(borrador)

    emitida.refresh_from_db()
    assert emitida.importe == D("3100.00")
    por_concepto = {c.concepto.pk: c for c in estimaciones.de(emitida).conceptos}
    assert por_concepto[banqueta.pk].de_esta == 2
    assert por_concepto[guarnicion.pk].de_esta == 30
    assert "9.1 · Banqueta · 2 M2" in "\n".join(paginas(emision.pdf_guardado(emitida)))

    siguiente = borradores.crear(control, del_valle)

    assert _celda(_fila(client, siguiente, banqueta), "Acumulado") == "2 de 250"
    assert _celda(_fila(client, siguiente, guarnicion), "Acumulado") == "30 de 250"


def test_un_ligado_sin_unidades_terminadas_no_cuenta_el_volumen_ni_al_emitir(
    control, del_valle, muros, banqueta
):
    catalogo.ligar(banqueta, [muros["Muro PB"].clave])
    guarnicion = a_mano(del_valle, control, clave="9.2", precio=D("80"))
    borrador = borradores.crear(control, del_valle)
    VolumenAMano.objects.create(estimacion=borrador, concepto=banqueta, volumen=D("120"))
    _a_mano(borrador, guarnicion, D("30"))

    emitida = emitir(borrador)

    emitida.refresh_from_db()
    assert emitida.importe == D("2400.00")
    assert [c.de_esta for c in estimaciones.de(emitida).conceptos] == [0, 30]


def test_una_emitida_conserva_su_volumen_aunque_el_concepto_se_ligue_despues(
    control, del_valle, muros, banqueta
):
    """El borrador cuenta solo unidades; lo que ya se emitió no cambia."""
    borrador = borradores.crear(control, del_valle)
    _a_mano(borrador, banqueta, D("120"))
    emitida = emitir(borrador)

    catalogo.ligar(banqueta, [muros["Muro PB"].clave])

    (del_concepto,) = estimaciones.de(emitida).conceptos
    assert del_concepto.de_esta == 120
    assert [r.texto for r in del_concepto.generador_a_mano] == ["Calle Pino"]


def test_al_cancelar_el_borrador_no_revive_el_volumen_de_un_concepto_ya_ligado_y_lo_dice(
    client, obra, control, del_valle, lotes, muros, banqueta, archivos_en_memoria
):
    guarnicion = a_mano(del_valle, control, clave="9.2", precio=D("80"))
    borrador = borradores.crear(control, del_valle)
    _a_mano(borrador, banqueta, D("120"))
    _a_mano(borrador, guarnicion, D("30"), donde="Calle Reforma")
    emitida = emitir(borrador)
    catalogo.ligar(banqueta, [muros["Muro PB"].clave])
    for lote in lotes[:2]:
        capturar(archivos_en_memoria, obra, control, lote, [muros["Muro PB"]])
    client.force_login(control)

    client.post(reverse("cobro:cancelar", args=[emitida.pk]), {"motivo": "Revisar la banqueta"})

    nuevo = borradores.de(del_valle)
    ligada = _fila(client, nuevo, banqueta)
    a_mano_sigue = _fila(client, nuevo, guarnicion)
    assert _celda(ligada, "Esta estimación") == "2 M2"
    assert _celda(ligada, "Importe") == "$700.00"
    assert AVISO_DE_120 in elemento(ligada, "[data-a-mano-sin-traer]")
    # El concepto que sigue a mano se precarga con su generador, y sin aviso.
    assert _celda(a_mano_sigue, "Esta estimación") == "30 M2"
    assert "de la estimación cancelada" not in a_mano_sigue
    (copia,) = VolumenAMano.objects.filter(estimacion=nuevo)
    assert copia.concepto == guarnicion
    assert [r.texto for r in copia.renglones.all()] == ["Calle Reforma"]
    # La cancelada se queda con lo que dijo.
    conceptos = {c.concepto.pk: c for c in estimaciones.de(emitida).conceptos}
    assert conceptos[banqueta.pk].de_esta == 120


def test_el_aviso_tambien_es_cierto_si_el_volumen_se_trajo_se_vacio_y_luego_se_ligo(
    client, control, del_valle, muros, banqueta
):
    borrador = borradores.crear(control, del_valle)
    _a_mano(borrador, banqueta, D("120"))
    nuevo = emision.cancelar(control, emitir(borrador), "Revisar la banqueta")
    assert VolumenAMano.objects.filter(estimacion=nuevo, concepto=banqueta).exists()  # se trajo

    borradores.a_mano(nuevo, banqueta, volumen=None, renglones=[])
    catalogo.ligar(banqueta, [muros["Muro PB"].clave])
    client.force_login(control)

    fila = _fila(client, nuevo, banqueta)
    assert AVISO_DE_120 in elemento(fila, "[data-a-mano-sin-traer]")
    assert "no se trajeron" not in fila


def test_desligado_tras_cancelar_cuenta_solo_su_volumen_y_el_que_sigue_ligado_trae_sus_precargadas(
    client, obra, control, del_valle, lotes, muros, banqueta, archivos_en_memoria
):
    """La banqueta se emitió con 2 edificios; sin posiciones, 120 a mano son 120 y $42,000, no 122
    y $42,700. El muro sigue ligado y trae los 2 aunque el segundo ya bajó."""
    catalogo.ligar(banqueta, [muros["Muro PB"].clave])
    muro = ligado(del_valle, control, "edificio", [muros["Muro N1"]])
    for lote in lotes[:2]:
        capturar(archivos_en_memoria, obra, control, lote, [muros["Muro PB"], muros["Muro N1"]])
    emitida = emitir(borradores.crear(control, del_valle))
    capturar(archivos_en_memoria, obra, control, lotes[1], [muros["Muro N1"]], 75)
    nuevo = emision.cancelar(control, emitida, "Revisar la banqueta")

    catalogo.elegir_posiciones(banqueta, [])
    _a_mano(nuevo, banqueta, D("120"))
    client.force_login(control)

    fila = _fila(client, nuevo, banqueta)
    assert _celda(fila, "Esta estimación") == "120 M2"
    assert _celda(fila, "Importe") == "$42,000.00"
    assert "Cambiar el volumen a mano" in fila
    assert "viene de la estimación cancelada" not in fila
    # Control: el que sigue ligado trae sus 2 unidades, y dice cuál ya no está terminada.
    sigue = _fila(client, nuevo, muro)
    assert _celda(sigue, "Esta estimación") == "2 EDIFICIO"
    assert _celda(sigue, "Importe") == "$2,000.00"
    assert f"{lotes[1].nombre} · " in elemento(sigue, "[data-precargada-sin-terminar]")
    assert estimaciones.de(nuevo).importe == D("44000.00")


def test_guardar_menos_posiciones_es_la_salida_de_quien_quedo_con_las_dos_cosas(
    client, control, banqueta, con_los_dos
):
    """Desligar todas no es ligar: se deja, y el volumen capturado vuelve a contar."""
    borrador, _ = con_los_dos
    client.force_login(control)

    catalogo.elegir_posiciones(banqueta, [])

    fila = _fila(client, borrador, banqueta)
    assert _ligadas(banqueta) == []
    assert _celda(fila, "Esta estimación") == "120 M2"
    assert "Cambiar el volumen a mano" in fila
