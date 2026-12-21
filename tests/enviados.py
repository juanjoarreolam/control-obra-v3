"""Lo que el navegador puede mandar donde va un pk y no es uno, para las pruebas de las pantallas
que lo leen con `cuentas.enviados` (tarjeta 10 de la revisión de arquitectura del 9 dic 2026):
cada una contesta con eso lo mismo que con un pk que no existe, nunca un error 500. Y lo que no es
una fecha ni una cifra que se guarde, con el mismo fin.

    NO_SE_LEEN, IDS        # «²», «abc» y 4,301 cifras, con sus nombres en pytest
    NO_SON_PK, IDS_CON_NO_EXISTE  # los mismos y un pk que no existe
    FECHAS_FUERA           # fechas del calendario que no van de 2000 a 2100
    NO_SON_CIFRAS          # lo que `Decimal` lee y no es una cantidad que quepa en su columna
"""

MUY_LARGO = "1" * 4301  # más cifras de las que `int` lee: le daba ValueError
NO_EXISTE = "999999999"  # se lee, pero ningún registro lo tiene
NO_SE_LEEN = ["²", "abc", MUY_LARGO]  # «²» pasa `isdigit` e `int` no lo lee
IDS = ["superindice", "texto", "4301-cifras"]
NO_SON_PK = [*NO_SE_LEEN, NO_EXISTE]
IDS_CON_NO_EXISTE = [*IDS, "no-existe"]
# El primer y el último día que `datetime.date` representa, y los dos junto al rango.
FECHAS_FUERA = ["0001-01-01", "1999-12-31", "2101-01-01", "9999-12-31"]
NO_SON_CIFRAS = ["NaN", "sNaN", "Infinity", "-Infinity", "1e20", "1e50"]
