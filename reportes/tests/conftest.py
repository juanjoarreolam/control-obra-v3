"""Los fixtures de las pruebas de «Por pagar a contratistas» (spec #909); lo demás que comparten
está en `utiles_por_pagar`.

- `admin`: el administrador, con el reloj quieto en `HOY`, el jueves 3 de diciembre de 2026 a
  las 10:15 en Ciudad de México.
- `cerro` y `bosques`: las obras, dadas de alta en ese orden, que no es el de su nombre.
- `director`: ve pagos y costos en todas las obras.
- `de_la_semana`: lo autorizado el lunes 30 de noviembre a las 9:00. Bosques: Ramírez (destajo),
  con su estimación 1 pagada por completo y la 2 con $6,280.00 por pagar (importe $10,000.00,
  amortización $1,500.00, retención $500.00, IVA $1,280.00, líquido $9,280.00 y $3,000.00
  pagados), y Alvarado (subcontrato), con $4,640.00; Cerro: Zúñiga (destajo), con $2,320.00.
"""

import pytest

from obras.tests.utiles import con_rol, crear_administrador, crear_obra, crear_usuario
from reportes.tests.utiles_por_pagar import HOY, autorizada, contrato, pagar


@pytest.fixture
def admin(time_machine):
    time_machine.move_to(HOY, tick=False)
    return crear_administrador()


@pytest.fixture
def cerro(admin):
    return crear_obra("Cerro")


@pytest.fixture
def bosques(admin, cerro):
    return crear_obra("Bosques")


@pytest.fixture
def director(admin):
    return con_rol(admin, crear_usuario("director"), None, "pagos.ver", "costos.ver")


@pytest.fixture
def de_la_semana(bosques, cerro, admin):
    ramirez = contrato(bosques, "Ramírez", admin)
    pagar(autorizada(ramirez, admin, 1, liquido="1000"), admin, "1000")
    segunda = autorizada(
        ramirez,
        admin,
        2,
        importe="10000",
        amortizacion="1500",
        retencion="500",
        iva="1280",
        liquido="9280",
    )
    pagar(segunda, admin, "3000")
    autorizada(contrato(bosques, "Alvarado", admin, tipo="subcontrato"), admin, 1, liquido="4640")
    autorizada(contrato(cerro, "Zúñiga", admin), admin, 1, liquido="2320")
