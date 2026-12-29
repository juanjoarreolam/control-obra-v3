"""Cada traspaso que ya existía queda entre los almacenes que surten a sus dos obras, con lo
enviado, lo recibido y sus fechas como estaban, y la base lo deshace (spec #210)."""

import datetime
from decimal import Decimal as D
from types import SimpleNamespace

import pytest
from django.db import DatabaseError

from almacen import almacenes, traspasos
from almacen.models import Almacen, Traspaso
from almacen.tests.almacen_comun import compartir
from almacen.tests.test_salidas import obra_con_almacen
from obras.models import Obra
from obras.tests.utiles import crear_obra
from tests.migraciones import como_antes

pytestmark = pytest.mark.django_db(transaction=True, serialized_rollback=True)

ANTES = ("almacen", "0028_cada_inventario_inicial_con_sus_obras")
A_MEDIAS = ("almacen", "0029_almacenes_del_traspaso")


@pytest.fixture
def e():
    """Los Fresnos le mandó a Torre Arce 8 bulto, en tránsito, y Torre Arce a Los Fresnos 10, de
    los que llegaron 9. Ningún almacén lleva el número de su obra."""
    Almacen.objects.create(nombre="Torre Sur").delete()
    fresnos, arce = obra_con_almacen("Los Fresnos"), obra_con_almacen("Torre Arce")
    fresnos.entra("MAT-CEM", "15", costo="190")
    arce.entra("MAT-CEM", "40", costo="210")
    en_camino = _envia(fresnos, arce, "8")
    recibido = _envia(arce, fresnos, "10")
    (renglon,) = recibido.renglones.all()
    traspasos.recibir(fresnos.almacenista, recibido, {renglon: D("9")}, nota="Uno roto")
    return SimpleNamespace(fresnos=fresnos, arce=arce, en_camino=en_camino, recibido=recibido)


def _envia(de, a, cantidad):
    renglon = traspasos.PorEnviar(de.insumo("MAT-CEM"), D(cantidad))
    return traspasos.enviar(de.almacenista, de.obra, a.obra, [renglon])


def _escritos():
    return list(
        Traspaso.objects.order_by("pk").values_list(
            "pk",
            "enviado_por",
            "enviado_en",
            "recibido_por",
            "recibido_en",
            "nota_de_recepcion",
            "renglones__enviada",
            "renglones__recibida",
            "renglones__insumo",
            "renglones__insumo_destino",
            "renglones__salida__costo_unitario",
            "renglones__entrada__cantidad",
        )
    )


def _lados():
    return dict(
        (pk, (origen, destino))
        for pk, origen, destino in Traspaso.objects.values_list("pk", "origen", "destino")
    )


def test_cada_traspaso_queda_entre_los_almacenes_de_sus_dos_obras(e):
    antes = _escritos()
    fresnos, arce = e.fresnos.obra, e.arce.obra

    with como_antes(ANTES) as entonces:
        viejos = entonces.get_model("almacen", "Traspaso").objects
        assert dict((t.pk, (t.origen_id, t.destino_id)) for t in viejos.all()) == {
            e.en_camino.pk: (fresnos.pk, arce.pk),
            e.recibido.pk: (arce.pk, fresnos.pk),
        }

    assert _escritos() == antes
    de_fresnos, de_arce = almacenes.de(fresnos).pk, almacenes.de(arce).pk
    assert _lados() == {
        e.en_camino.pk: (de_fresnos, de_arce),
        e.recibido.pk: (de_arce, de_fresnos),
    }
    # Y el que estaba en camino se recibe.
    (renglon,) = e.en_camino.renglones.all()
    traspasos.recibir(e.arce.almacenista, e.en_camino, {renglon: D("8")})
    assert not traspasos.en_transito(arce).exists()


def test_el_de_un_almacen_comun_regresa_a_la_obra_de_su_insumo(e):
    """Lo que envió Etapa 2 no tiene por qué volver a la primera de las dos."""
    etapa_1, etapa_2 = obra_con_almacen("Cumbres Etapa 1"), obra_con_almacen("Cumbres Etapa 2")
    comun = compartir(etapa_1.obra, etapa_2.obra)
    etapa_2.entra("MAT-CEM", "20")
    suyo = _envia(etapa_2, e.arce, "3")

    with como_antes(ANTES) as entonces:
        viejo = entonces.get_model("almacen", "Traspaso").objects.get(pk=suyo.pk)
        assert (viejo.origen_id, viejo.destino_id) == (etapa_2.obra.pk, e.arce.obra.pk)

    assert _lados()[suyo.pk] == (comun.pk, almacenes.de(e.arce.obra).pk)


@pytest.mark.parametrize("desde", [ANTES, A_MEDIAS])
def test_el_que_registro_la_version_anterior_durante_el_despliegue_tambien_queda(e, desde):
    """También en una obra que esa versión dio de alta sin almacén, con el nombre ya tomado."""
    crear_obra("Alameda")

    with como_antes(desde) as entonces:
        Almacen.objects.filter(nombre="Alameda").update(nombre="Torre Norte")
        # Sin la señal con que hoy nacen con su almacén.
        Obra.objects.bulk_create(
            [
                Obra(
                    nombre="Torre Norte",
                    fecha_de_corte=datetime.date(2026, 10, 1),
                    umbral_de_autorizacion=D("50000"),
                )
            ]
        )
        norte = Obra.objects.get(nombre="Torre Norte")
        viejo = entonces.get_model("almacen", "Traspaso").objects.create(
            origen_id=e.fresnos.obra.pk,
            destino_id=norte.pk,
            enviado_por_id=e.fresnos.almacenista.pk,
        )

    suyo = almacenes.de(norte)
    assert suyo.nombre == "Torre Norte (2)"
    assert _lados()[viejo.pk] == (almacenes.de(e.fresnos.obra).pk, suyo.pk)


def test_la_version_anterior_sigue_leyendo_los_traspasos_despues_de_migrar(e):
    """El menú de cada una de sus páginas cuenta los que están por recibir en una obra."""
    with como_antes(ANTES) as entonces:
        viejo = entonces.get_model("almacen", "Traspaso")

    por_recibir = viejo.objects.filter(destino=e.arce.obra.pk, recibido_en=None)
    assert [t.pk for t in por_recibir] == [e.en_camino.pk]
    assert {t.pk: (t.origen_id, t.destino_id) for t in viejo.objects.all()} == {
        e.en_camino.pk: (e.fresnos.obra.pk, e.arce.obra.pk),
        e.recibido.pk: (e.arce.obra.pk, e.fresnos.obra.pk),
    }
    # Los que manda la nueva no la hacen fallar: les falta la obra de destino.
    nuevo = _envia(e.fresnos, e.arce, "2")
    assert viejo.objects.get(pk=nuevo.pk).destino_id is None


def test_los_que_ya_habia_dicen_desde_que_obra_se_enviaron(e):
    with como_antes(ANTES):
        pass

    assert dict(Traspaso.objects.values_list("pk", "enviado_desde")) == {
        e.en_camino.pk: e.fresnos.obra.pk,
        e.recibido.pk: e.arce.obra.pk,
    }


def test_la_version_anterior_no_puede_dejar_una_obra_donde_va_un_almacen(e):
    """La que siguiera corriendo después de la migración falla, y no guarda el traspaso entre dos
    almacenes ajenos."""
    with como_antes(A_MEDIAS) as entonces:
        viejo = entonces.get_model("almacen", "Traspaso")

    with pytest.raises(DatabaseError):
        viejo.objects.create(
            origen_id=e.fresnos.obra.pk,
            destino_id=e.arce.obra.pk,
            enviado_por_id=e.fresnos.almacenista.pk,
        )
    assert Traspaso.objects.count() == 2
