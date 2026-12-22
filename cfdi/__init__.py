"""El CFDI 4.0 de los proveedores, sin Django: el lector (`cfdi.lector`), la verificación de su
sello (`cfdi.sello`, con la guía local `python -m cfdi <carpeta>` en `cfdi.__main__`) y la
consulta de su estatus en el SAT (`cfdi.estatus`, con el servicio de verdad en `cfdi.soap`). Los
dobles de la verificación y de la consulta, para las pruebas y la guía, en `cfdi.memoria`.

Lo usan la subida de facturas de `compras` y el script local que las descarga del SAT. No es app de
Django ni capa: no conoce a Django ni a ningún otro paquete del repo (lo vigila
`tests/test_arquitectura.py`).
"""
