"""El CFDI 4.0 de los proveedores, sin Django: el lector (`cfdi.lector`) y la consulta de su
estatus en el SAT (`cfdi.estatus`, con el servicio de verdad en `cfdi.soap` y su doble para las
pruebas en `cfdi.memoria`).

Lo usan la subida de facturas de `compras` y el script local que las descarga del SAT. No es app de
Django ni capa: no conoce a Django ni a ningún otro paquete del repo (lo vigila
`tests/test_arquitectura.py`).
"""
