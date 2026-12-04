"""El script local que baja del SAT las facturas que reciben las empresas del grupo y las sube a
la app (ADR 0025).

Corre en una cuenta de Windows aparte, desde un clon propio que solo se actualiza a mano desde
`main`. No es app de Django ni importa Django o las apps, solo el lector de `cfdi` (lo vigila
`tests/test_arquitectura.py`): su núcleo (`sat.corrida`, que une `sat.descarga`, `sat.subida` y
`sat.aviso`) recibe el SAT, la e.firma con su contraseña, la app y el reloj por interfaces, para
probarlo con dobles; las implementaciones de verdad, con `satcfdi`, `requests` y el Administrador
de credenciales de Windows, están en `sat.servicios`, y la entrada por línea de comandos en
`sat.__main__`. Cada archivo que deja en su carpeta, y el estado para el aviso, se escribe entero
o no se escribe (`sat.en_disco`). Lo único que cruza a la cuenta del administrador es el estado
para el aviso, que «recordar» lee en su sesión. Sus dependencias van en el grupo `sat`, que el
despliegue omite.
"""
