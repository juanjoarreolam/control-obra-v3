"""Traspasos a la vez que otros movimientos de los mismos insumos, con el arnés de hilos: la
operación se detiene al entrar a la unidad de trabajo del almacén, con sus existencias ya
bloqueadas."""

from decimal import Decimal as D
from types import SimpleNamespace

import pytest

from almacen import libro, traspasos
from almacen.tests.test_libro import _insumo
from almacen.unidades import Cantidad
from obras.tests.utiles import crear_obra, crear_usuario
from presupuesto import lotificacion, publicacion
from presupuesto.models import Insumo
from presupuesto.tests.utiles import (
    administrador_que_publica,
    con_tabique_en_la_explosion,
    con_unidades_de_opus,
    publicar_sintetico,
)
from tests import hilos

pytestmark = pytest.mark.django_db(transaction=True, serialized_rollback=True)


@pytest.fixture
def almacenista():
    return crear_usuario("almacenista")


@pytest.fixture
def detenida(monkeypatch):
    return hilos.detener_al_entrar(monkeypatch, libro, "unidad_de_trabajo")


def _con_existencia(insumo, quien, cantidad="10"):
    libro.registrar_entrada(
        insumo, Cantidad(D(cantidad)), costo_unitario=D("100"), origen=insumo.obra, quien=quien
    )
    return insumo


def test_el_envio_bloquea_de_entrada_la_existencia_de_la_clave_en_el_destino(almacenista, detenida):
    """Así comparte también su insumo: compara la unidad de Opus contra una fila que nadie cambia
    mientras tanto."""
    arboleda, alameda = crear_obra(), crear_obra("Alameda")
    cemento = _con_existencia(_insumo(arboleda), almacenista)
    cemento_de_alameda = _con_existencia(_insumo(alameda), almacenista)

    envio, salida_en_alameda = hilos.la_segunda_espera(
        detenida,
        lambda: traspasos.enviar(
            almacenista, arboleda, alameda, [traspasos.PorEnviar(cemento, D("1"))]
        ),
        lambda: libro.registrar_salida(
            cemento_de_alameda, Cantidad(D("1")), origen=alameda, quien=almacenista
        ),
    )

    (renglon,) = envio.resultado().renglones.all()
    salida_en_alameda.resultado()
    assert renglon.insumo_destino == cemento_de_alameda
    assert libro.existencia(cemento_de_alameda) == D("9")


def test_recibir_un_traspaso_mientras_sale_material_del_mismo_insumo_en_el_destino(
    almacenista, detenida
):
    arboleda, alameda = crear_obra(), crear_obra("Alameda")
    cemento = _con_existencia(_insumo(arboleda), almacenista)
    cemento_de_alameda = _con_existencia(_insumo(alameda), almacenista, "2")
    traspaso = traspasos.enviar(
        almacenista, arboleda, alameda, [traspasos.PorEnviar(cemento, D("3"))]
    )
    (renglon,) = traspaso.renglones.all()

    recibe, sale = hilos.la_segunda_espera(  # sale espera lo que llega: con 2 no le alcanzaría
        detenida,
        lambda: traspasos.recibir(almacenista, traspaso, {renglon: D("3")}),
        lambda: libro.registrar_salida(
            cemento_de_alameda, Cantidad(D("4")), origen=alameda, quien=almacenista
        ),
    )

    recibe.resultado()
    sale.resultado()
    assert libro.existencia(cemento_de_alameda) == D("1")


# ───── Contra publicar un cambio de unidad en el destino ─────


@pytest.fixture
def cambio_de_unidad(almacenista):
    """Arboleda con 10 bulto de cemento; Alameda con el suyo en su presupuesto, sin moverlo nunca, y
    un archivo que se lo cambia a TON (sin historia, la publicación no pregunta)."""
    arboleda, alameda = crear_obra("Arboleda"), crear_obra("Alameda")
    publicar_sintetico(alameda)
    cemento = _con_existencia(_insumo(arboleda, unidad="bulto"), almacenista)
    presupuesto = alameda.presupuestos.get()
    archivo = publicacion.subir(
        administrador_que_publica(),
        alameda,
        "alameda.presupuesto.json.gz",
        con_unidades_de_opus({"MAT-CEM": "TON"}),
    )
    envia = [traspasos.PorEnviar(cemento, D("1"))]
    return SimpleNamespace(
        cemento=cemento,
        en_alameda=Insumo.objects.get(obra=alameda, clave="MAT-CEM"),
        enviar=lambda: traspasos.enviar(almacenista, arboleda, alameda, envia),
        publicar=lambda: publicacion.publicar(archivo.subido_por, archivo, presupuesto=presupuesto),
    )


def test_el_envio_espera_a_la_publicacion_que_cambia_la_unidad_en_el_destino_y_se_rechaza(
    cambio_de_unidad, monkeypatch
):
    c = cambio_de_unidad
    # La publicación, ya con los insumos escritos y sin confirmar.
    ya_escribio = hilos.detener(monkeypatch, lotificacion, "que_vuelven")

    publica, envia = hilos.la_segunda_espera(ya_escribio, c.publicar, c.enviar)

    publica.resultado()
    with pytest.raises(traspasos.TraspasoRechazado, match="está en TON y aquí en bulto"):
        envia.resultado()
    assert libro.existencia(c.cemento) == D("10")


def test_la_publicacion_que_cambia_la_unidad_en_el_destino_espera_al_envio_y_pregunta(
    cambio_de_unidad, detenida
):
    """Lo que ya va en camino es historia del cemento de Alameda: cambiarle la unidad se decide."""
    c = cambio_de_unidad

    envia, publica = hilos.la_segunda_espera(detenida, c.enviar, c.publicar)

    (renglon,) = envia.resultado().renglones.all()
    assert renglon.insumo_destino == c.en_alameda
    with pytest.raises(publicacion.PublicacionRechazada, match="MAT-CEM"):
        publica.resultado()
    c.en_alameda.refresh_from_db()
    assert c.en_alameda.unidad == "bulto"
    assert libro.existencia(c.cemento) == D("9")


# ───── Contra publicar en el origen ─────


def test_el_envio_que_espera_a_la_publicacion_del_origen_da_de_alta_el_insumo_ya_cambiado(
    almacenista, monkeypatch
):
    """Alameda no conoce el tabique: lo da de alta como quedó en Arboleda, y no como lo leyó la
    pantalla."""
    arboleda, alameda = crear_obra("Arboleda"), crear_obra("Alameda")
    publicar_sintetico(arboleda, con_tabique_en_la_explosion())
    presupuesto = arboleda.presupuestos.get()
    tabique = Insumo.objects.get(obra=arboleda, clave="MAT-TAB")
    _con_existencia(tabique, almacenista)
    archivo = publicacion.subir(
        administrador_que_publica(),
        arboleda,
        "arboleda.presupuesto.json.gz",
        con_tabique_en_la_explosion(descripcion="Tabique nuevo", costo="9"),
    )
    ya_escribio = hilos.detener(monkeypatch, lotificacion, "que_vuelven")

    publica, envia = hilos.la_segunda_espera(
        ya_escribio,
        lambda: publicacion.publicar(
            archivo.subido_por,
            archivo,
            presupuesto=presupuesto,
            resoluciones={"MAT-TAB": publicacion.TOMAR_LA_DEL_ARCHIVO},
        ),
        lambda: traspasos.enviar(
            almacenista, arboleda, alameda, [traspasos.PorEnviar(tabique, D("1"))]
        ),
    )

    publica.resultado()
    suyo = envia.resultado().renglones.get().insumo_destino
    assert (suyo.obra, suyo.clave) == (alameda, "MAT-TAB")
    assert (suyo.descripcion, suyo.costo) == ("Tabique nuevo", D("9"))
