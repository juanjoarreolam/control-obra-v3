"""Lo que el navegador puede mandar donde va un pk y no es uno, para las pruebas de las pantallas
que lo leen con `cuentas.enviados` (tarjeta 10 de la revisión de arquitectura del 9 dic 2026):
cada una contesta con eso lo mismo que con un pk que no existe, nunca un error 500.

    NO_SE_LEEN, IDS        # «²», «abc» y 4,301 cifras, con sus nombres en pytest
    NO_SON_PK, IDS_CON_NO_EXISTE  # los mismos y un pk que no existe
"""

MUY_LARGO = "1" * 4301  # más cifras de las que `int` lee: le daba ValueError
NO_EXISTE = "999999999"  # se lee, pero ningún registro lo tiene
NO_SE_LEEN = ["²", "abc", MUY_LARGO]  # «²» pasa `isdigit` e `int` no lo lee
IDS = ["superindice", "texto", "4301-cifras"]
NO_SON_PK = [*NO_SE_LEEN, NO_EXISTE]
IDS_CON_NO_EXISTE = [*IDS, "no-existe"]
