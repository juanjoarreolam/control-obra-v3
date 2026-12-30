"""Qué almacén surte a cada obra (`almacen.almacenes`, spec #210, ticket #211): toda obra nace con
el suyo, por donde se dé de alta, y nunca queda un almacén suelto ni una obra sin él."""

import datetime
from decimal import Decimal as D

import pytest
from django.db import IntegrityError, connection, transaction
from django.db.models import ProtectedError
from django.urls import reverse
from django.utils import timezone

from almacen import almacenes, libro
from almacen.models import (
    Ajuste,
    Almacen,
    Conteo,
    Existencia,
    Movimiento,
    ObraDelAlmacen,
    Sentido,
    Traspaso,
)
from almacen.tests.test_libro import _insumo
from almacen.tests.test_salidas import obra_con_almacen
from almacen.unidades import Cantidad
from obras.models import Obra
from obras.tests.utiles import crear_administrador, crear_obra, crear_usuario
from tests.almacen_compartido import comparten

pytestmark = pytest.mark.django_db

ALTA = {"nombre": "Torre Norte", "fecha_de_corte": "2026-10-01", "umbral_de_autorizacion": "50000"}


def _surten() -> dict[str, list[str]]:
    """Cada almacén que hay y las obras a las que surte."""
    return {
        almacen.nombre: [obra.nombre for obra in almacenes.obras(almacen)]
        for almacen in Almacen.objects.all()
    }


def _sin_almacen(*nombres) -> list[Obra]:
    """Obras dadas de alta sin que Django mande su señal."""
    return Obra.objects.bulk_create(
        Obra(
            nombre=nombre,
            fecha_de_corte=datetime.date(2026, 10, 1),
            umbral_de_autorizacion=D("50000"),
        )
        for nombre in nombres
    )


# --- Cómo nace -------------------------------------------------------------------------------


def test_la_obra_que_da_de_alta_el_administrador_nace_con_su_almacen(client):
    crear_obra("Los Fresnos")
    client.force_login(crear_administrador())

    respuesta = client.post(reverse("obras:nueva"), ALTA)

    assert respuesta.status_code == 302
    assert _surten() == {"Los Fresnos": ["Los Fresnos"], "Torre Norte": ["Torre Norte"]}
    assert not almacenes.comparte(Obra.objects.get(nombre="Torre Norte"))


@pytest.mark.parametrize(
    "mal", [{"nombre": ""}, {"nombre": "Los Fresnos"}, {"fecha_de_corte": "ayer"}]
)
def test_un_alta_con_un_dato_invalido_no_deja_un_almacen_suelto(client, mal):
    crear_obra("Los Fresnos")
    client.force_login(crear_administrador())

    respuesta = client.post(reverse("obras:nueva"), ALTA | mal)

    assert respuesta.status_code == 200  # la página, con su error
    assert _surten() == {"Los Fresnos": ["Los Fresnos"]}


@pytest.mark.django_db(transaction=True, serialized_rollback=True)
def test_si_el_almacen_falla_la_obra_no_queda_dada_de_alta(client, monkeypatch):
    client.force_login(crear_administrador())
    client.raise_request_exception = False

    with monkeypatch.context() as roto:

        def falla(nombre):
            raise RuntimeError("sin almacén")

        roto.setattr(almacenes, "nombre_libre", falla)
        assert client.post(reverse("obras:nueva"), ALTA).status_code == 500
    assert not Obra.objects.exists()
    assert not Almacen.objects.exists()

    # Control: con el mismo envío y el almacén sano, sí.
    assert client.post(reverse("obras:nueva"), ALTA).status_code == 302
    assert _surten() == {"Torre Norte": ["Torre Norte"]}


def test_a_las_obras_que_llegan_sin_almacen_se_les_da_y_repetirlo_no_hace_nada():
    torre_arce, los_fresnos = _sin_almacen("Torre Arce", "Los Fresnos")
    assert _surten() == {}  # control: sin la señal nacen sin él

    almacenes.dar_a([torre_arce, los_fresnos])
    una_vez = list(ObraDelAlmacen.objects.order_by("pk").values())
    almacenes.dar_a([torre_arce, los_fresnos])

    assert _surten() == {"Los Fresnos": ["Los Fresnos"], "Torre Arce": ["Torre Arce"]}
    assert list(ObraDelAlmacen.objects.order_by("pk").values()) == una_vez


def test_si_otro_almacen_ya_tiene_su_nombre_toma_el_siguiente_libre():
    Almacen.objects.create(nombre="Torre Norte")
    Almacen.objects.create(nombre="Torre Norte (3)")

    primera = crear_obra("Torre Norte")
    segunda = Almacen.objects.create(nombre=almacenes.nombre_libre("Torre Norte"))

    assert almacenes.de(primera).nombre == "Torre Norte (2)"
    assert segunda.nombre == "Torre Norte (4)"
    # Control: uno que solo empieza igual no lo ocupa.
    assert almacenes.de(crear_obra("Torre")).nombre == "Torre"


def test_el_nombre_de_otro_almacen_esta_ocupado_aunque_cambien_las_mayusculas():
    Almacen.objects.create(nombre="TORRE NORTE")
    Almacen.objects.create(nombre="torre norte (2)")

    assert almacenes.de(crear_obra("Torre Norte")).nombre == "Torre Norte (3)"
    # Control: con otras letras no lo está.
    assert almacenes.de(crear_obra("Torre Sur")).nombre == "Torre Sur"


def test_el_nombre_mas_largo_de_una_obra_cabe_con_su_numero():
    largo = "T" * Obra._meta.get_field("nombre").max_length
    Almacen.objects.create(nombre=largo)

    assert almacenes.de(crear_obra(largo)).nombre == f"{largo} (2)"


def test_la_obra_sin_almacen_lo_recibe_en_su_primer_movimiento():
    (torre_arce,) = _sin_almacen("Torre Arce")
    cemento, arena = _insumo(torre_arce, unidad="bulto"), _insumo(torre_arce, "MAT-ARE", "m3")
    quien = crear_usuario("almacenista")
    assert libro.existencias(torre_arce) == {}  # leer no se lo da
    assert _surten() == {}

    with libro.unidad_de_trabajo([cemento, arena]) as trabajo:
        trabajo.entrada(
            cemento, Cantidad(D("3")), costo_unitario=D("200"), origen=torre_arce, quien=quien
        )

    assert _surten() == {"Torre Arce": ["Torre Arce"]}
    assert libro.existencias(torre_arce) == {cemento.pk: D("3")}


def test_preguntar_por_el_almacen_de_una_obra_sin_el_se_lo_da():
    (torre_arce,) = _sin_almacen("Torre Arce")

    assert almacenes.de(torre_arce).nombre == "Torre Arce"
    assert _surten() == {"Torre Arce": ["Torre Arce"]}


def test_a_donde_enviar_salen_todos_los_demas_tambien_el_de_la_obra_que_llego_sin_el():
    etapa_1, etapa_2 = crear_obra("Cumbres Etapa 1"), crear_obra("Cumbres Etapa 2")
    fresnos, arroyo = crear_obra("Los Fresnos"), crear_obra("Arroyo")
    comparten(etapa_2, con=etapa_1)
    comparten(arroyo, con=fresnos)
    _sin_almacen("Torre Arce")

    demas = {
        a.nombre: [liga.obra.nombre for liga in a.sus_ligas] for a in almacenes.los_demas(etapa_2)
    }

    assert demas == {"Los Fresnos": ["Arroyo", "Los Fresnos"], "Torre Arce": ["Torre Arce"]}
    assert list(demas) == ["Los Fresnos", "Torre Arce"]


# --- A quién surte y qué ficha representa ------------------------------------------------------


def test_un_almacen_dice_a_que_obras_surte_y_cada_obra_si_lo_comparte():
    etapa_2, etapa_1 = crear_obra("Cumbres Etapa 2"), crear_obra("Cumbres Etapa 1")
    torre_arce = crear_obra("Torre Arce")
    comparten(etapa_2, con=etapa_1)

    assert almacenes.de(etapa_1) == almacenes.de(etapa_2) != almacenes.de(torre_arce)
    assert almacenes.obras(almacenes.de(etapa_1)) == [etapa_1, etapa_2]
    assert [almacenes.comparte(o) for o in (etapa_1, etapa_2, torre_arce)] == [True, True, False]


def test_representa_la_ficha_propia_o_la_de_pk_menor_del_almacen():
    uno, dos, tres = (crear_obra(f"Cumbres Etapa {n}") for n in (1, 2, 3))
    ajena = crear_obra("Torre Arce")
    de_la_ajena = _insumo(ajena, "MAT-TAB")
    del_uno, del_dos = _insumo(uno, "MAT-TAB"), _insumo(dos, "MAT-TAB")
    comparten(dos, con=uno)
    comparten(tres, con=uno)
    solo_ajena = _insumo(ajena, "MAT-CAL")

    assert almacenes.representa(dos, del_uno) == del_dos  # la suya, aunque no es la menor
    assert almacenes.representa(tres, del_dos) == del_uno
    assert almacenes.representa(ajena, del_uno) == de_la_ajena  # la de otro almacén no cuenta
    assert almacenes.representa(tres, solo_ajena) is None


# --- La historia de una obra ------------------------------------------------------------------


def _un_movimiento(insumo, *, obra) -> None:
    """Uno con la ficha `insumo` que dice ser de `obra` (None: de ninguna)."""
    movimiento = libro.registrar_entrada(
        insumo,
        Cantidad(D("1")),
        costo_unitario=D("200"),
        origen=insumo.obra,
        quien=crear_usuario("almacenista"),
    )
    Movimiento.objects.filter(pk=movimiento.pk).update(obra=obra)


def _un_traspaso(origen, destino, **campos) -> Traspaso:
    quien = crear_usuario("envia")
    return Traspaso.objects.create(origen=origen, destino=destino, enviado_por=quien, **campos)


def _un_traspaso_que_entra_por(insumo, *, de, a) -> None:
    ajeno = _insumo(de, insumo.clave)
    _un_movimiento(ajeno, obra=None)
    _un_traspaso(de, a).renglones.create(
        insumo=ajeno, insumo_destino=insumo, enviada=D("1"), salida=Movimiento.objects.get()
    )


def _un_ajuste_rechazado(insumo) -> None:
    Ajuste.objects.create(
        insumo=insumo,
        en_mas=True,
        unidad="ton",
        cantidad=D("1"),
        cantidad_en_opus=D("1"),
        motivo="merma",
        estado="rechazado",
        solicitado_por=crear_usuario("solicita"),
    )


@pytest.mark.parametrize(
    "prepara, la_tienen",
    [
        (lambda uno, dos, otra, ficha: None, ""),
        (
            lambda uno, dos, otra, ficha: _un_movimiento(_insumo(uno, "MAT-TAB"), obra=dos),
            "uno dos",
        ),
        (lambda uno, dos, otra, ficha: _un_movimiento(ficha, obra=None), "dos"),
        (lambda uno, dos, otra, ficha: _un_traspaso(dos, otra), "dos otra"),
        (lambda uno, dos, otra, ficha: _un_traspaso(otra, dos), "dos otra"),
        (
            lambda uno, dos, otra, ficha: _un_traspaso(otra, dos, recibido_en=timezone.now()),
            "dos otra",
        ),
        (
            lambda uno, dos, otra, ficha: _un_traspaso_que_entra_por(ficha, de=otra, a=uno),
            "uno dos otra",
        ),
        (
            lambda uno, dos, otra, ficha: Conteo.objects.create(
                almacen=almacenes.de(dos),
                obra=dos,
                estado="rechazado",
                creado_por=crear_usuario("cuenta"),
            ),
            "dos",
        ),
        (lambda uno, dos, otra, ficha: _un_ajuste_rechazado(ficha), "dos"),
    ],
    ids=[
        "nada",
        "movimiento-suyo-con-ficha-ajena",
        "movimiento-de-ninguna-obra-con-su-ficha",
        "traspaso-que-envio",
        "traspaso-en-camino",
        "traspaso-recibido",
        "traspaso-que-entra-por-su-ficha",
        "conteo-rechazado",
        "ajuste-rechazado",
    ],
)
def test_la_historia_de_una_obra_es_lo_que_la_ata_a_su_almacen(prepara, la_tienen):
    obras = {
        "uno": crear_obra("Cumbres Etapa 1"),
        "dos": crear_obra("Cumbres Etapa 2"),
        "otra": crear_obra("Los Fresnos"),
    }
    comparten(obras["dos"], con=obras["uno"])
    ficha = _insumo(obras["dos"], "MAT-CEM")

    prepara(*obras.values(), ficha)

    con_historia = almacenes.con_historia(obras.values())
    assert {n for n, obra in obras.items() if obra.pk in con_historia} == set(la_tienen.split())
    # Solo contesta de las que le preguntan.
    assert almacenes.con_historia([obras["uno"]]) <= {obras["uno"].pk}


# --- El candado -------------------------------------------------------------------------------


@pytest.mark.django_db(transaction=True, serialized_rollback=True)
def test_fijar_fuera_de_una_transaccion_truena():
    cemento = _insumo(crear_obra("Torre Arce"))

    with pytest.raises(RuntimeError, match="transacción"):
        almacenes.fijar([cemento])

    with transaction.atomic():  # control
        fijados = almacenes.fijar([cemento, None])
    assert fijados == {cemento.pk: (almacenes.de(cemento.obra).pk, "MAT-CEM")}


# --- Lo que la base no deja -------------------------------------------------------------------


def _no_deja(restriccion: str, operacion) -> None:
    with pytest.raises(IntegrityError, match=restriccion), transaction.atomic():
        operacion()
        with connection.cursor() as cursor:  # las llaves se revisan al confirmar
            cursor.execute("SET CONSTRAINTS ALL IMMEDIATE")


def test_dos_almacenes_no_llevan_el_mismo_nombre_ni_uno_va_sin_el():
    Almacen.objects.create(nombre="Cumbres")

    _no_deja("un_almacen_por_nombre", lambda: Almacen.objects.create(nombre="Cumbres"))
    _no_deja("almacen_con_nombre", lambda: Almacen.objects.create(nombre=""))
    Almacen.objects.create(nombre="Cumbres 2")  # control


def test_una_obra_no_tiene_dos_almacenes_pero_un_almacen_si_dos_obras():
    torre_arce, los_fresnos = _sin_almacen("Torre Arce", "Los Fresnos")
    uno, otro = Almacen.objects.create(nombre="Uno"), Almacen.objects.create(nombre="Otro")
    ObraDelAlmacen.objects.create(obra=torre_arce, almacen=uno)

    _no_deja("obra_id", lambda: ObraDelAlmacen.objects.create(obra=torre_arce, almacen=otro))
    ObraDelAlmacen.objects.create(obra=los_fresnos, almacen=uno)  # control


def test_una_clave_esta_una_vez_en_cada_almacen():
    uno, otro = Almacen.objects.create(nombre="Uno"), Almacen.objects.create(nombre="Otro")
    Existencia.objects.create(almacen=uno, clave="MAT-CEM")

    _no_deja(
        "una_existencia_por_almacen_y_clave",
        lambda: Existencia.objects.create(almacen=uno, clave="MAT-CEM"),
    )
    Existencia.objects.create(almacen=otro, clave="MAT-CEM")  # controles
    Existencia.objects.create(almacen=uno, clave="mat-cem")  # se comparan exactas


def test_el_movimiento_lleva_existencia_y_el_que_lleva_partida_su_obra():
    g = obra_con_almacen("Torre Arce")
    g.entra("MAT-CEM", "10")
    movimiento = Movimiento.objects.get()
    con_partida = {"partida": g.muros(1), "lote": g.muros(1).lote, "sentido": Sentido.SALIDA}

    def otro(**cambios):
        movimiento.pk = None
        for campo, valor in cambios.items():
            setattr(movimiento, campo, valor)
        movimiento.save(force_insert=True)

    _no_deja("existencia_id", lambda: otro(existencia=None))
    suya = Existencia.objects.get()
    _no_deja(
        "movimiento_con_partida_es_de_una_obra",
        lambda: otro(existencia=suya, obra=None, **con_partida),
    )
    otro(existencia=suya, obra=g.obra, **con_partida)  # controles
    otro(existencia=suya, obra=None, partida=None, lote=None)


def test_no_se_borra_un_almacen_que_surte_ni_una_existencia_con_movimientos():
    g = obra_con_almacen("Torre Arce")
    g.entra("MAT-CEM", "10")

    with pytest.raises(ProtectedError):
        almacenes.de(g.obra).delete()
    with pytest.raises(ProtectedError):
        Existencia.objects.get().delete()
