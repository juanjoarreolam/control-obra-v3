"""Las obras que dio de alta la versión anterior a los almacenes (ADR 0038), para las pruebas de las
migraciones y de lo que hacen hasta que reciben el suyo."""

import datetime
from decimal import Decimal as D

from obras.models import Obra


def nacen_sin_almacen(*nombres: str) -> None:
    """Da de alta una obra con cada nombre sin la señal con que hoy nacen con su almacén."""
    Obra.objects.bulk_create(
        [
            Obra(
                nombre=nombre,
                fecha_de_corte=datetime.date(2026, 10, 1),
                umbral_de_autorizacion=D("50000"),
            )
            for nombre in nombres
        ]
    )
