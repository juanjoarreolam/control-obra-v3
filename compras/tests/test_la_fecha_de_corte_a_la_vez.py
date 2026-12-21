"""Cambiar la fecha de corte de la obra mientras se captura una compra previa en pantalla (#291,
ADR 0010): las dos toman la obra, así que la segunda espera a la primera y decide con lo que dejó.
Una compra previa nunca queda con fecha del día de corte o posterior. Tampoco con la carga por
plantilla, que lee su archivo antes de tomar la obra y la revisa con la fecha que tiene ya tomada.
La captura toma la obra sin hacer esperar a quien solo la liga (`FOR NO KEY UPDATE`).

La compra previa es del 14 de agosto de 2026 y la obra corta el día que dice `arboleda`; el cambio
la pasa al 1 de agosto, antes de la compra."""

import datetime

import pytest
from django.core.files.uploadedfile import SimpleUploadedFile
from django.urls import reverse

from almacen import unidades
from compras import libro_de_previas, previas, requisiciones
from compras.models import CompraPrevia
from compras.tests.libros import llenar
from compras.tests.utiles import arboleda
from cuentas import historial
from cuentas.models import Cambio
from obras import parametros
from obras.models import Obra
from obras.tests.utiles import crear_administrador
from tests import hilos
from tests.elementos import elemento, elementos
from tests.envio import envio_al_abrir

pytestmark = pytest.mark.django_db(transaction=True, serialized_rollback=True)

ANTES_DE_LA_COMPRA = datetime.date(2026, 8, 1)
DEL_CASO = {"cantidad": ["3"], "unidad": [""], "precio": ["215"], "fecha": ["2026-08-14"]}


@pytest.fixture
def g():
    return arboleda()


@pytest.fixture
def admin():
    return crear_administrador("admin-de-obras")


def _nueva(g) -> str:
    return f"{reverse('compras:nueva_compra_previa', args=[g.obra.pk])}?clave=MAT-CEM"


def _editar(cliente, g):
    datos = {
        "nombre": g.obra.nombre,
        "fecha_de_corte": ANTES_DE_LA_COMPRA.isoformat(),
        "umbral_de_autorizacion": str(g.obra.umbral_de_autorizacion),
    }
    return cliente.post(reverse("obras:editar", args=[g.obra.pk]), datos)


def test_el_cambio_espera_a_la_compra_previa_que_se_captura_y_ya_no_cambia_la_fecha(
    monkeypatch, g, admin
):
    (compras, _), (de_obras, _) = hilos.dos_clientes(g.compras), hilos.dos_clientes(admin)
    envio = {**envio_al_abrir(compras, _nueva(g)), **DEL_CASO}
    capturada = hilos.detener(monkeypatch, unidades, "anotar")  # ya guardada, sin confirmar

    captura, cambio = hilos.la_segunda_espera(
        capturada, lambda: compras.post(_nueva(g), envio), lambda: _editar(de_obras, g)
    )

    assert captura.resultado().status_code == 302
    rechazo = cambio.resultado()
    assert rechazo.status_code == 200
    assert "No se cambia: la obra ya tiene compras previas." in elemento(
        rechazo.text, "#id_fecha_de_corte_error"
    )
    assert Obra.objects.get(pk=g.obra.pk).fecha_de_corte == g.obra.fecha_de_corte
    assert CompraPrevia.objects.get().fecha == datetime.date(2026, 8, 14)
    assert not Cambio.objects.filter(quien=admin).exists()


def test_la_compra_previa_espera_al_cambio_de_la_fecha_y_se_revisa_con_la_nueva(
    monkeypatch, g, admin
):
    (compras, _), (de_obras, _) = hilos.dos_clientes(g.compras), hilos.dos_clientes(admin)
    envio = {**envio_al_abrir(compras, _nueva(g)), **DEL_CASO}
    cambiada = hilos.detener(monkeypatch, historial, "registrar_cambio")

    cambio, captura = hilos.la_segunda_espera(
        cambiada, lambda: _editar(de_obras, g), lambda: compras.post(_nueva(g), envio)
    )

    assert cambio.resultado().status_code == 302
    assert Obra.objects.get(pk=g.obra.pk).fecha_de_corte == ANTES_DE_LA_COMPRA
    rechazo = captura.resultado()
    assert rechazo.status_code == 200
    assert (
        "La fecha 2026-08-14 no es anterior a la fecha de corte de la obra (2026-08-01)."
        in elemento(rechazo.text, "#contenido")
    )
    assert not CompraPrevia.objects.exists()


def test_la_carga_revisa_sus_filas_con_la_fecha_de_corte_que_la_obra_tiene_ya_tomada(
    client, monkeypatch, g, admin
):
    """El archivo se lee antes de tomar la obra: si la fecha de corte cambia mientras se lee, la
    carga revisa cada fila con la nueva."""
    leer = libro_de_previas.leer

    def mientras_cambia_la_fecha(archivo):
        filas = leer(archivo)
        parametros.cambiar(
            admin,
            Obra.objects.get(pk=g.obra.pk),
            nombre=g.obra.nombre,
            fecha_de_corte=ANTES_DE_LA_COMPRA,
            umbral_de_autorizacion=g.obra.umbral_de_autorizacion,
        )
        return filas

    monkeypatch.setattr(libro_de_previas, "leer", mientras_cambia_la_fecha)
    del_14_de_agosto = {
        "clave": "MAT-CEM",
        "cantidad": 3,
        "unidad": "bulto",
        "precio": 215,
        "fecha": datetime.date(2026, 8, 14),
    }
    libro = llenar(previas.plantilla(g.obra), del_14_de_agosto)
    client.force_login(g.compras)

    respuesta = client.post(
        reverse("compras:previas", args=[g.obra.pk]),
        {"archivo": SimpleUploadedFile("previas.xlsx", libro)},
    )

    assert Obra.objects.get(pk=g.obra.pk).fecha_de_corte == ANTES_DE_LA_COMPRA  # sí cambió
    (error,) = elementos(respuesta.text, "[data-error]")
    assert (
        "La fecha 2026-08-14 no es anterior a la fecha de corte de la obra (2026-08-01)." in error
    )
    # La página dice la misma fecha de corte que el error: la que la obra tiene ahora.
    encabezado = elemento(respuesta.text, "[data-fecha-de-corte]")
    assert "(1 Ago 2026)" in encabezado
    assert "Oct 2026" not in encabezado
    assert not CompraPrevia.objects.exists()


def test_la_captura_no_hace_esperar_a_la_requisicion_nueva_que_solo_liga_la_obra(monkeypatch, g):
    """La captura toma la obra con `FOR NO KEY UPDATE`: espera a quien la bloquea, pero un alta
    con llave a la obra (un borrador de requisición) no la espera a ella."""
    compras, _ = hilos.dos_clientes(g.compras)
    envio = {**envio_al_abrir(compras, _nueva(g)), **DEL_CASO}
    capturada = hilos.detener(monkeypatch, unidades, "anotar")  # ya guardada, sin confirmar
    captura = hilos.en_otro_hilo(lambda: compras.post(_nueva(g), envio))
    capturada.esperar()
    try:
        alta = hilos.en_otro_hilo(lambda: requisiciones.crear(g.residente, g.obra))
        assert alta.termina_en(hilos.PAUSA / 2)
    finally:
        capturada.soltar()

    assert alta.resultado().obra_id == g.obra.pk
    assert captura.resultado().status_code == 302
    assert CompraPrevia.objects.get().fecha == datetime.date(2026, 8, 14)


def test_corregir_una_compra_previa_no_toma_la_obra(monkeypatch, g, admin):
    """La obra que ya tiene una compra previa no cambia su fecha de corte: corregirla toma solo su
    fila, y quien tiene tomada la obra no la hace esperar."""
    datos = {
        "clave": "MAT-CEM",
        "cantidad": 3,
        "unidad": "bulto",
        "precio": 215,
        "fecha": datetime.date(2026, 8, 14),
    }
    compra = previas.guardar(g.compras, g.obra, datos)
    cambiada = hilos.detener(monkeypatch, historial, "registrar_cambio")
    cambio = hilos.en_otro_hilo(
        lambda: parametros.cambiar(
            admin,
            Obra.objects.get(pk=g.obra.pk),
            nombre="Arboleda II",
            fecha_de_corte=g.obra.fecha_de_corte,
            umbral_de_autorizacion=g.obra.umbral_de_autorizacion,
        )
    )
    cambiada.esperar()
    try:
        correccion = hilos.en_otro_hilo(
            lambda: previas.guardar(g.compras, g.obra, {**datos, "cantidad": 7}, compra)
        )
        assert correccion.termina_en(hilos.PAUSA / 2)
    finally:
        cambiada.soltar()
    correccion.resultado()
    cambio.resultado()

    assert CompraPrevia.objects.get().cantidad == 7
    assert Obra.objects.get(pk=g.obra.pk).nombre == "Arboleda II"
