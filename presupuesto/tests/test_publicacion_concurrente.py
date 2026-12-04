"""Dos publicaciones simultáneas del mismo presupuesto se forman en fila y quedan como versiones
consecutivas, sin error (#55).

La primera publicación se detiene dentro de su transacción (al lotificar, ya creada su versión)
mientras la segunda corre en otro hilo con su propia conexión.
"""

import threading

import pytest
from django.db import connection

from obras.tests.utiles import crear_administrador, crear_obra, crear_usuario
from presupuesto import lotificacion, partidas, versiones, vigente
from presupuesto.publicacion import publicar, subir
from presupuesto.tests.utiles import (
    archivo_sintetico,
    edificio_4_en_lugar_del_3,
    modificado_en_opus,
    publicar_sintetico,
    renglon_de_opus,
)
from tests import hilos

pytestmark = pytest.mark.django_db(transaction=True, serialized_rollback=True)


def _en_otro_hilo(funcion) -> tuple[threading.Thread, list]:
    resultado = []

    def correr():
        try:
            resultado.append(funcion())
        except Exception as error:
            resultado.append(error)
        finally:
            connection.close()

    hilo = threading.Thread(target=correr)
    hilo.start()
    return hilo, resultado


def _detener_la_primera(monkeypatch) -> tuple[threading.Event, threading.Event]:
    """Desde ahora, `lotificar` de la primera publicación espera hasta que la prueba la suelte.
    Devuelve (llegó, soltar)."""
    llego, soltar = threading.Event(), threading.Event()
    lotificar = lotificacion.lotificar

    def detenido(*args, **kwargs):
        if not llego.is_set():
            llego.set()
            soltar.wait(timeout=10)
        return lotificar(*args, **kwargs)

    monkeypatch.setattr(lotificacion, "lotificar", detenido)
    return llego, soltar


def test_dos_publicaciones_simultaneas_quedan_como_versiones_consecutivas(monkeypatch):
    obra = crear_obra()
    admin = crear_administrador("admin-presupuestos")
    presupuesto = publicar_sintetico(obra, quien=admin).presupuesto
    una = subir(admin, obra, "arboleda.presupuesto.json.gz", modificado_en_opus())
    otra = subir(admin, obra, "arboleda.presupuesto.json.gz", archivo_sintetico())

    llego, soltar = _detener_la_primera(monkeypatch)
    primera, resultado_primera = _en_otro_hilo(lambda: publicar(admin, una))
    assert llego.wait(timeout=10)
    segunda, resultado_segunda = _en_otro_hilo(lambda: publicar(admin, otra))
    segunda.join(timeout=1)
    soltar.set()
    primera.join()
    segunda.join()

    resultados = [*resultado_primera, *resultado_segunda]
    assert not [r for r in resultados if isinstance(r, Exception)]
    assert [r.version.numero for r in resultados] == [2, 3]
    assert [v.archivo for v in presupuesto.versiones.order_by("numero")][1:] == [una, otra]
    presupuesto.refresh_from_db()
    assert presupuesto.vigente.archivo == otra


def test_lo_que_control_de_obra_elige_mientras_se_revisa_se_replica_en_los_lotes_nuevos(
    monkeypatch,
):
    # Control de obra elige las primeras partidas (y con ellas la rama modelo) después de que la
    # publicación revisó el archivo y antes de que bloquee el presupuesto: el lote nuevo las
    # recibe igual, porque la publicación replica con la rama modelo de la base.
    obra = crear_obra()
    admin = crear_administrador("admin-presupuestos")
    presupuesto = publicar_sintetico(obra, quien=admin, nivel_de_lotificacion=2).presupuesto
    archivo = subir(admin, obra, "arboleda.presupuesto.json.gz", edificio_4_en_lugar_del_3())
    # El árbol del archivo: lo último que la revisión de la publicación le pide a otro module (lo
    # que avisa de las partidas no lo calcula, `revisar(con_avisos=False)`).
    revisado = hilos.detener(monkeypatch, versiones, "arbol_del_archivo")

    publicacion = hilos.en_otro_hilo(lambda: publicar(admin, archivo))
    revisado.esperar()
    partidas.elegir(crear_usuario("control"), presupuesto, [renglon_de_opus(presupuesto, 21)])
    revisado.soltar()
    publicacion.resultado()

    assert [(p.lote.nombre, p.renglon.opus_id) for p in vigente.partidas(presupuesto)] == [
        ("Entrega de Edificio 1", 21),
        ("Entrega de Edificio 2", 11),
        ("Entrega de Edificio 4", 51),
    ]
