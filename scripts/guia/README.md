# Guía visual para dirección

Capturas reales de la app (escritorio y celular) sobre una base de demostración, armadas en una
guía interactiva por flujo y por rol. Todo se regenera con tres comandos, así que la guía no se
queda atrás cuando cambian las pantallas.

## Lo que sale

En `docs/guia/` (ignorado por git: son binarios pesados y se regeneran):

| Archivo | Qué es |
|---|---|
| `Guia_Control_de_Obra.html` | La guía interactiva: un solo archivo, sin internet, ← → para avanzar, clic en una captura para verla completa |
| `Guia_Control_de_Obra_impresion.html` | Todos los pasos en una sola página, para imprimir o exportar |
| `capturas/<flujo>/*.png` | Cada pantalla, `-escritorio` (1440 × 900 @2x) y `-celular` (390 × 844 @3x) |
| `capturas/indice.json` | Título, rol y URL de cada captura |

## Regenerarla

Con la skill del proyecto `actualizar-guia` (`.claude/skills/`) el flujo completo es un comando,
unos 6 minutos: recrea la base, siembra, toma las capturas en varios navegadores a la vez, arma la
guía y deja la pieza para el artifact en `docs/guia/artifact/`.

```bash
uv run python scripts/guia/regenerar.py                      # todo, desde cero
uv run python scripts/guia/regenerar.py --sin-sembrar --solo programa
```

Los pasos de abajo son lo que ese comando hace, uno por uno.

Necesita Postgres y el S3 local de las fotos (README principal, «Fotos»), y una base que se
llame `…demo`: el sembrado se niega a correr sobre cualquier otra o sobre una que ya tenga obras.

```bash
# 1. Base vacía para la demo (en .env: POSTGRES_DB=co_demo)
docker exec control-obra-v2-db createdb -U control_obra co_demo
uv run python manage.py migrate

# 2. Datos de demostración: 2 obras, 9 usuarios, mes y medio de movimientos
uv run python scripts/guia/sembrar_demo.py

# 3. Con la app corriendo en el día de la guía (DEBUG=1, para que sirva los estáticos)
uv run python scripts/guia/servidor.py 127.0.0.1:8000     # en otra terminal
uv run --with playwright playwright install chromium   # solo la primera vez
uv run --with playwright --with pymupdf python scripts/guia/capturas.py   # --solo compras,almacen

# 4. La guía
uv run python scripts/guia/armar_guia.py
```

Para volver a sembrar, borra la base (`dropdb co_demo`), créala y migra otra vez.

Las fotos, los planos y las firmas van al S3 local: corre el sembrado y las capturas con las
`R2_*` de `.env.example` en el entorno (en Windows, `export` en la misma terminal). El sembrado
firma cada subida con la hora real aunque la historia viaje por septiembre, porque el S3 rechaza
una firma vencida.

Usuarios demo, todos con la contraseña `demo-obra-2026`: `administrador`, `direccion`,
`control`, `residente`, `residente2`, `compras`, `almacen`, `contabilidad` y `recursoshumanos`.
Los contratistas (Albañilería Hermanos Reyes, con el destajo de muros, Instalaciones
Eléctricas Rocha, con el subcontrato eléctrico por autorizar, e Hidráulica y Gas Cumbres, con el
subcontrato hidrosanitario de Villas del Mezquital) no tienen usuario.

## Los scripts

- `sembrar_demo.py`: arma un presupuesto sintético de Opus (8 viviendas × 7 partidas) y recorre
  del 1 de septiembre al 20 de octubre de 2026 con los servicios de la app (no inserta filas a
  mano), así que todo cuadra: saldos, avisos, folios, existencias e historial. Los lotes de Los
  Fresnos van en dos manzanas y dos etapas, para que los filtros y el «Agrupar por» tengan qué
  agrupar. «Acabados» va partido: la pintura es partida de un concepto y los dos pisos (planta
  baja y alta) una de varios conceptos; en Villas del Mezquital los pisos quedan sin partida, para
  tomar la ventana de juntar. Las partidas se buscan por su nombre en la app
  («Acabados › Piso cerámico»). Al terminar llama a `sembrar_cortes.py`.
- `sembrar_cortes.py`: lo que entró después, con el mismo criterio. El programa semanal (cada
  actividad se programa en la semana en que era editable, así que el cumplimiento y la
  reprogramación sugerida salen de lo que pasó) y la requisición propuesta. El destajo de
  Hermanos Reyes con sus cambios, avance reportado, estimaciones y pagos, el subcontrato
  eléctrico por autorizar y, en Villas del Mezquital, un subcontrato autorizado con la segunda
  exhibición de su anticipo y su estimación 1 por pagar. Cada contrato lleva empresa y días de
  crédito, y las cotizaciones de los pedidos por pagar, los suyos: al día de la guía, Pagos tiene
  facturas pagadas, vencidas y por vencer, lo por facturar de un pedido emitido, un anticipo y
  estimaciones vencidas y por vencer, de cada color. Sus fechas son fijas, como las de toda la
  demo: no dependen del día en que se siembra. El contrato con el cliente con su catálogo, una estimación emitida y
  un borrador, y el programa de entregas: siguen sembrados aunque el cobro al cliente esté
  apagado (#487), porque protegen partidas que la guía muestra, pero sus pantallas ya no se
  capturan. La nómina de dos maistros. Las unidades de compra compartidas por clave (una dada de
  alta desde la otra obra, un nombre nuevo y una corrección de factor por autorizar), lo
  comprado contra la bolsa de la obra (un pedido a Ferretería en dos entregas y un artículo
  cancelado) y la versión 2 de Los Fresnos subida y sin publicar, para la revisión antes de
  publicar. Al final llama a `sembrar_facturas.py`. Se puede correr sola sobre una base ya
  sembrada.
- `sembrar_facturas.py`: 14 CFDI 4.0 inventados de cuatro proveedores (y de dos emisores sin
  registrar) que suben el administrador a mano y el script con su token, y que compras liga,
  marca o deja por ligar; quedan tres pedidos con diferencias en su cuadre. La consulta al SAT es
  el doble `cfdi.memoria.SatEnMemoria` mientras siembra: nada sale a la red. Por eso ninguna
  toma pulsa «Revisar estatus», «Subir» ni el token: el servidor de las capturas sí consultaría
  al SAT de verdad.
- `capturas.py`: entra con cada usuario y toma cada pantalla. Para agregar una, añade una
  `toma(...)` en `tomas()`; `clics=` recorre los pasos de un asistente (un texto, o un selector
  con `css=` para marcar una casilla), `escribir=` llena campos después de los clics y
  `enfocar=` baja a una sección. Con `completa=`, las tablas largas se extienden (en la app se
  desplazan dentro de su caja) y las imágenes diferidas se cargan antes de la captura.
- `regenerar.py`: el orquestador de arriba; `--servir` deja el servidor con la base demo para
  revisar, y `--solo-base` solo siembra.
- `servidor.py`: el servidor de las capturas con el reloj fijo en `HOY` (4 nov 2026), la semana
  que la demo dejó programada. Sin él, la semana en curso, los suministros y los semáforos salen
  del día real y, a las dos semanas, el programa de la demo sale vacío. Las fotos se firman con la
  hora real.
- `cambios.py`: qué tocó pantallas desde la última actualización (`ULTIMA_ACTUALIZACION`).
- `cobertura.py`: qué pantallas de la app no tienen captura en la guía.
- `textos.py`: el texto visible de cada pantalla, para escribir y revisar los textos de la guía.
- `armar_guia.py`: compone las imágenes (marco de navegador y de teléfono), escribe los textos de
  cada paso y el diagrama del ciclo, y construye las dos versiones de la guía.
- `construir_guia.py`: el constructor de la skill *interactive-docs*, con la interfaz en español.

Para PDF o Word, exporta la versión de impresión. Con la skill:
`python3 <skill>/scripts/export_doc.py docs/guia/Guia_Control_de_Obra_impresion.html --both`.
Sin ella, ábrela en Chrome e imprime a PDF.
