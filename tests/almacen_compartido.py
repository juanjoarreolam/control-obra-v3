"""Dos obras surtidas por el mismo almacén, para las pruebas de cualquier app (spec #210)."""


def comparten(obra, *, con) -> None:
    """Pasa `obra` al almacén de la obra `con`, cambiando la liga a mano, y borra el que tenía, que
    no puede tener movimientos."""
    from almacen import almacenes
    from almacen.models import ObraDelAlmacen

    anterior = almacenes.de(obra)
    ObraDelAlmacen.objects.filter(obra=obra).update(almacen=almacenes.de(con))
    anterior.existencias.all().delete()
    anterior.delete()
