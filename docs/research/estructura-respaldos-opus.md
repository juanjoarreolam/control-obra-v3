# Estructura de los respaldos de Opus 2021 ECOSTOS

Investigación del issue #2 (hijo del mapa #1). Responde cómo leer un **presupuesto** de Opus desde su respaldo `.bak`, en qué tablas vive cada cosa, qué es `ECOSTOS 2021 Sep.bak` y qué identificadores sirven para reimportar un presupuesto modificado.

Fecha: 15 oct 2026.

> **Solo estructura.** Aquí hay nombres de tablas y columnas, tipos, relaciones, conteos de filas y patrones anonimizados (dígitos → `9`, letras → `A`). No hay conceptos, precios, importes, proveedores ni clientes de los respaldos. Los respaldos se nombran con alias.

## Respuesta corta

1. **Un `.bak` es una base SQL Server 2014 completa de un proyecto de Opus** (Opus 8.0.0.x, módulo "Proyectos", ORM NHibernate). Se restaura sin cambios en SQL Server 2022 con `RESTORE ... WITH MOVE`. Los 8 respaldos tienen el mismo esquema: 67–69 tablas en `dbo`, con diferencias mínimas de tipo de columna entre versiones de Opus.
2. **El presupuesto es un árbol en `RenglonDePresupuesto`** (`RenglonPadreId` + `Indice`). Hay tres tipos de renglón: raíz técnica (3), agrupador (1) y concepto (2). Los conceptos siempre son hojas, pero pueden estar a cualquier profundidad (niveles 2 a 6).
3. **Todos los recursos (conceptos e insumos) viven en `Recurso`**, con herencia por tabla unida (`Material`, `ManoDeObra`, `Herramienta`, `Equipo`+`CostoHorario`, `Auxiliar`, `Concepto`, `Contrato`, `Flete`). El tipo lo da `Recurso.TipoRecurso`.
4. **La matriz de precio unitario está en `MatrizDeRecursos` (encabezado) y `RecursoComponente` (líneas).** La llave de la matriz es la del recurso dueño (`MatrizDeRecursosId = RecursoId`), y esta relación **no está declarada como FK**. La explosión de insumos es recursiva y **se detiene en el equipo con costo horario (tipo 5)**. Así validada, cuadra con el costo directo al ±0.0004 % en los 6 presupuestos probados.
5. **Importes:** `Total = ROUND(ROUND(Cantidad, d) × PrecioUnitario, 2)`, con `d = ProyectoPropuesta.CalculosDecimalesEnCantidadesPresupuesto`. Se cumple en el 100 % de los renglones de concepto de los 7 respaldos. En todos, `PrecioUnitario = CostoBase`: el P.U. es costo directo, sin sobrecosto aplicado. Los totales de `HojaDePresupuesto` y de los agrupadores pueden estar desfasados; la referencia confiable es Σ `Total` de los conceptos.
6. **Programa de obra:** vive en las columnas de `RenglonDePresupuesto` (fechas, duración, `EstaProgramada`, distribuciones) y en `Vinculo` (dependencias). La tabla `Actividad` está vacía. Las distribuciones son `Dictionary<DateTime, Decimal>` serializados con .NET BinaryFormatter. Solo 2 de los 5 proyectos de la constructora están programados.
7. **`ECOSTOS 2021 Sep.bak` no es una base compartida que los proyectos referencien.** Es un proyecto de Opus más (mismo esquema, módulo "Proyectos") que contiene el catálogo de referencia ECOSTOS de Ecosoft, edición sep 2021: 69,912 materiales con proveedor, 3,247 conceptos con matriz y 352 equipos con costo horario. Ningún proyecto tiene llaves hacia él y sus claves casi no coinciden con las de las obras. Para el control de obra no es necesario importarlo.
8. **Identificadores para reimportar:** `RecursoId` y `RenglonDePresupuestoId` se conservan entre respaldos del mismo archivo de Opus. Se comprobó con dos respaldos del mismo proyecto: 417/417 recursos y 1,724/1,724 renglones con el mismo ID, padre, clave y concepto; solo se agregaron 5 renglones. También se conservan al copiar un proyecto a otro archivo. Pero **no son globales**: proyectos creados por separado no comparten IDs, aunque compartan `Clave`. `Recurso.Clave` es única dentro de cada base; `ClaveDeRenglon` **no** es única, porque un mismo concepto se repite por vivienda o edificio. La ruta del renglón en el árbol sí es única.

## Fuentes y método

- **Fuente primaria:** los 8 `.bak` de la carpeta de respaldos, restaurados en un contenedor `mcr.microsoft.com/mssql/server:2022-latest` (SQL Server 2022 CU27, Linux). Se usaron `RESTORE HEADERONLY`/`FILELISTONLY` y luego `RESTORE DATABASE ... WITH MOVE`. Todo lo de este documento sale de consultas a `sys.tables`, `sys.columns`, `sys.foreign_keys` y `sys.indexes`, y de consultas de agregados (conteos y validaciones verdadero/falso) sobre las tablas.
- **Antecedente:** el spike del proyecto anterior, `docs/opus-esquema.md` del repo `juanjoarreolam/control-obra`, analizó 4 de estos respaldos. Esta investigación reproduce sus hallazgos, los extiende a los 8 respaldos y agrega lo de ECOSTOS, EJEMPLO, el dúplex y la comparación de IDs entre proyectos.
- **Documentación pública de Ecosoft:** solo se usó para identificar qué es ECOSTOS (ver la sección de ECOSTOS). Ecosoft no publica el esquema de la base.

## Respaldos analizados

| Alias | Archivo (tipo) | Opus | Recursos | Conceptos (`Concepto`) | Renglones | de ellos, conceptos | Programa |
| --- | --- | --- | --- | --- | --- | --- | --- |
| ECOSTOS | `ECOSTOS 2021 Sep.bak` (catálogo de referencia) | 8.0.0.12 | 74,149 | 3,247 | 2,743 | 2,514 | No |
| EJEMPLO | `EJEMPLO OPUS 2021.bak` (proyecto de ejemplo de Ecosoft) | 8.0.0.9 | 316 | 75 | 97 | 76 | Sí (sin vínculos) |
| DUP | prototipo dúplex (1 unidad) | 8.0.0.18 | 383 | 119 | 262 | 225 | No |
| H32 | prototipo de vivienda horizontal, 32 viviendas | 8.0.0.18 | 438 | 110 | 3,490 | 2,688 | Sí, 68 vínculos |
| H16a / H16b | prototipo de vivienda horizontal, 16 viviendas; mismo archivo respaldado el 13 ago y el 24 sep | 8.0.0.18 | 417 | 109 | 1,724 / 1,729 | 1,324 / 1,328 | Sí, 64 vínculos |
| VV | vivienda vertical, 47 edificios | 8.0.0.18 | 486 | 150 | 8,745 | 6,909 | No |
| URB | urbanización (copia del archivo de VV) | 8.0.0.18 | 925 | 347 | 518 | 436 | No |

Dos curiosidades de los zips: dos zips con nombre distinto traen el mismo proyecto, respaldado en dos fechas (H16a y H16b). Y `EJEMPLO OPUS 2021.zip` trae dentro, además, una copia del zip del dúplex.

### Conteo de filas por tabla

Todas las tablas existen en todos los respaldos. Se omiten las de presentación y configuración.

| Tabla | ECOSTOS | EJEMPLO | DUP | URB | VV | H32 | H16b |
| --- | --- | --- | --- | --- | --- | --- | --- |
| `Recurso` | 74,149 | 316 | 383 | 925 | 486 | 438 | 417 |
| `Material` | 69,912 | 149 | 177 | 412 | 238 | 238 | 235 |
| `ManoDeObra` | 101 | 37 | 56 | 71 | 61 | 52 | 47 |
| `Herramienta` | 41 | 17 | 2 | 5 | 5 | 2 | 2 |
| `Equipo` | 705 | 7 | 16 | 50 | 18 | 24 | 12 |
| `CostoHorario` | 352 | 3 | 8 | 23 | 7 | 12 | 6 |
| `Auxiliar` | 143 | 31 | 11 | 19 | 10 | 12 | 12 |
| `Concepto` | 3,247 | 75 | 119 | 347 | 150 | 110 | 109 |
| `Contrato` | 0 | 0 | 2 | 20 | 4 | 0 | 0 |
| `Flete` | 0 | 0 | 0 | 1 | 0 | 0 | 0 |
| `MatrizDeRecursos` | 3,785 | 132 | 160 | 419 | 193 | 154 | 145 |
| `RecursoComponente` | 25,385 | 645 | 871 | 2,173 | 1,138 | 918 | 939 |
| `RenglonDePresupuesto` | 2,743 | 97 | 262 | 518 | 8,745 | 3,490 | 1,729 |
| `Sobrecosto` | 27,665 | 539 | 2,486 | 4,807 | 76,010 | 29,579 | 14,619 |
| `Vinculo` | 0 | 0 | 0 | 0 | 0 | 68 | 64 |
| `HojaDePresupuesto`, `ProyectoPropuesta`, `TablaConceptos`, `Calendario`, `Cliente`, `Concursante` | 1 | 1 | 1 | 1 | 1 | 1 | 1 |
| `Actividad`, `Estimacion`, `VolumenEstimacion`, `Suministro*`, `RecursoAnalizado*`, `Escalatoria*`, `Precios` | 0 | 0 | 0 | 0 | 0 | 0 | 0 |

## Formato técnico del respaldo

| Dato | Valor |
| --- | --- |
| Formato | Respaldo nativo de SQL Server (MTF), completo, sin comprimir, un solo backup set |
| Versión de origen | `DatabaseVersion` 782 = SQL Server 2014 (12.0). `SoftwareVersionBuild` 5000/6024. Nivel de compatibilidad 100 |
| Collation | `Modern_Spanish_CI_AS` |
| Restauración | SQL Server 2022 en Linux la convierte de la versión 782 a la 957 al restaurar. Tarda 1–2 s por respaldo |
| Nombres lógicos | No coinciden con el nombre del archivo (por ejemplo, URB trae los de VV y DUP trae un prefijo de fecha). Hay que leerlos con `RESTORE FILELISTONLY` |
| Versión de Opus | `DataBaseConfig.Version` (8.0.0.9 a 8.0.0.18), `Module = 'Proyectos'` |
| ORM | NHibernate: tabla `hibernate_unique_key(next_hi)` con IDs hi/lo (bloques de 32,768), FK con nombres generados (`FK8B3DF4B6...`) |
| Diferencias de esquema | Solo de tipo y longitud: `varchar`→`nvarchar` en algunas columnas de EJEMPLO, `Precios`/`CatalogoRecursos` presentes solo en algunos, `smallint`↔`int` en `VistaReporte`. Ninguna afecta a las tablas del presupuesto |
| Compatibilidad 100 | Impide usar `STRING_AGG`/`TRANSLATE`. Las consultas de ejemplo de abajo funcionan en 100; para análisis se puede subir la copia a 160 |

## Recursos: `Recurso` y subtipos

Conceptos e insumos comparten la tabla `Recurso` (herencia por tabla unida con PK compartida `RecursoId`). `NaturalezaDeRecurso.Alias` da el nombre de cada tipo.

| `TipoRecurso` | Naturaleza | Subtabla | `Composicion` | ¿Tiene matriz? | En la explosión |
| --- | --- | --- | --- | --- | --- |
| 1 | Materiales | `Material` | 1 simple | No | Hoja |
| 2 | Mano de Obra | `ManoDeObra` | 1 categoría / 2 **cuadrilla** | Solo cuadrillas | Se explota (cuadrilla) |
| 3 | Herramienta | `Herramienta` | 1 / 2 (raro) | Raro | Hoja; suele ir en unidad `(%)mo` |
| 4 | Equipo | `Equipo` | 1 | No | Hoja |
| 5 | Equipo con costo horario | `Equipo` + `CostoHorario` | 1 | A veces (operador, consumos) | **Hoja** (ver explosión) |
| 6 | Auxiliares | `Auxiliar` | 2 | Sí | Se explota |
| 7 | Matrices (conceptos de P.U.) | `Concepto` | 2 | Sí | Se explota |
| 8 | Trabajos (precio alzado) | `Contrato` (`TipoDeContrato`=1) | 1 | No | Hoja; equivale a **subcontrato** |
| 10 | Fletes | `Flete` | 1 | No | Hoja |

Columnas útiles de `Recurso`:

| Columna | Tipo | Notas |
| --- | --- | --- |
| `RecursoId` | int, PK | ID hi/lo de NHibernate |
| `Clave` | nvarchar(50), NOT NULL, **UNIQUE** | Clave visible. Formatos libres (`9999-99`, `AAAA-999`, `999999`…), a veces con espacios |
| `ClaveUsuario` | nvarchar(50) | Clave alterna, a menudo vacía |
| `ClaveUnica` | nvarchar(50) | Siempre `NULL` en los 8 respaldos |
| `Descripcion`, `Comentarios` | nvarchar(max) | Texto libre |
| `UnidadMedida` | nvarchar(50) | No normalizada (`PZA`/`pieza`, `M2`/`m2`, `JOR`, `Hora`/`hr`, `(%)mo`) |
| `Familia`, `Subfamilia` | nvarchar(400) | Texto, no FK. Las tablas `Familia`/`Subfamilia` solo tienen nombres (`UQ` en `Nombre`) |
| `CostoUnitario`, `CostoUnitarioMn`, `CostoUnitarioMe`, `CostoBase` | decimal(19,6) | Costo vigente. En conceptos es el P.U.; en compuestos, la suma de su matriz |
| `TipoRecurso`, `Composicion`, `NaturalezaDeRecursoId` | | Ver tabla anterior |
| `UltimaActualizacion` | datetime | Fecha de la última edición del recurso |

Subtablas con datos propios: `Material` (`Marca`, `Proveedor`, `TipoMaterial`, `Origen`), `ManoDeObra` (salario base, FSR, cuotas IMSS e Infonavit por categoría), `Equipo` (marca, modelo, propietario) y `CostoHorario` (unas 200 columnas de cargos fijos, consumos y operación). `Concepto`, `Auxiliar`, `Flete` y `Contrato` solo tienen la llave (y `TipoDeContrato`).

**El catálogo trae recursos que el presupuesto no usa.** Por ejemplo, URB tiene 925 recursos porque se copió del archivo de VV. Hay que importar solo lo alcanzable desde el árbol.

## Matrices de precio unitario: `MatrizDeRecursos` + `RecursoComponente`

- `MatrizDeRecursos`: encabezado con `TipoDeMatriz = 'MATRIZ_DE_RECURSOS'` y subtotales por tipo (`TotalDeMaterial`, `TotalDeManoDeObra`, …, `MaterialExplotado`, …). **`MatrizDeRecursosId` = `RecursoId` del dueño** en el 100 % de los casos, pero sin FK declarada. Los dueños son cuadrillas (2), equipos con costo horario (5), auxiliares (6), conceptos (7) y, en algún caso, herramienta (3).
- `RecursoComponente`: una línea por componente. FK `MatrizDeRecursosId → MatrizDeRecursos`. `RecursoId` es el componente (sin FK declarada) y nunca es `NULL`; `TipoDeComponente` siempre vale `'COMPONENTE'`.

| Columna | Significado verificado |
| --- | --- |
| `Cantidad` decimal(19,6) | Cantidad del componente por unidad del dueño. En casi todas las líneas es `1/Rendimiento` |
| `Rendimiento` | Rendimiento (presentación) |
| `ExpresionCantidad` | Texto de la fórmula; casi siempre un número (`9.999999`, `.99`, `9/99`) |
| `Costo` | Costo unitario del componente. Coincide con `Recurso.CostoUnitario`, salvo en la herramienta `(%)mo`, donde es el subtotal de mano de obra de la matriz |
| `Total` | `ROUND(Cantidad × Costo, 2)` (100 % en H32, H16, VV y URB; 95–97 % en DUP, ECOSTOS y EJEMPLO) |
| `Indice` | Orden de la línea |
| `ExcluirDelCalculoDePorcentajes`, `DefineRendimientoActividad` | Banderas de cálculo |

Σ `Total` de la matriz = `Recurso.CostoUnitario` del dueño en el 100 % de cuadrillas, auxiliares y conceptos de todos los respaldos. **No se cumple en el equipo tipo 5:** su costo es la suma de los totales de `CostoHorario` (cargo fijo + consumos + operación), y la matriz solo trae parte de ellos (o ninguno). Además, un concepto puede tener otro concepto como componente.

## Árbol del presupuesto: `RenglonDePresupuesto`

`ProyectoPropuesta.HojaDePresupuestoId → HojaDePresupuesto.RenglonRaizId → RenglonDePresupuesto` (raíz). Cada renglón apunta a su padre con `RenglonPadreId` (FK a sí misma) y se ordena entre hermanos por `Indice` (`UNIQUE (RenglonPadreId, Indice)`).

| `TipoRenglonPresupuesto` | Qué es | `Nivel` | `RecursoConceptoId` |
| --- | --- | --- | --- |
| 3 | Raíz técnica (una por hoja) | -1 | `NULL` |
| 1 | Agrupador (partida, subpartida, vivienda, edificio, área…) | 0 a 5 | `NULL` |
| 2 | Concepto | 2 a 6 | FK → `Concepto.RecursoId` |

- Un renglón de concepto puede venir sin `RecursoConceptoId`: es un renglón que quedó en blanco en Opus, con clave, descripción y unidad en `NULL` y cantidad, precio y total en 0 (dos de 87 en el zip del prototipo de demostración, 1era etapa 2, #527). El importador no lo lleva al archivo.
- Los conceptos **nunca tienen hijos**. Los agrupadores pueden mezclar hijos agrupadores y conceptos.
- `Nivel` = nivel del padre + 1 en el 100 % de los casos.
- `LeftIndex`/`RightIndex` (nested set) **no son confiables**: en unos respaldos son `NULL` y en otros están desfasados (3,329 de 3,489 hijos de H32 caen dentro del intervalo de su padre). Hay que usar `RenglonPadreId` + `Indice`.
- `ClaveDeRenglon` es la numeración visible. En los conceptos casi siempre es igual a `Recurso.Clave` (2,656 de 2,688 en H32). En algunos agrupadores viene `NULL`. **No es única**: H32 tiene 3,490 renglones y solo 103 claves distintas.
- `Clave` y `UnidadMedida` del renglón vienen en `NULL`; hay que tomarlas de `Recurso`. `Descripcion` suele copiar la del recurso, pero puede diferir.
- `Origen` siempre es 0. `IdEnPropuesta` tiene el mismo valor en todos los renglones, así que no sirve como llave.

### Cantidades e importes del renglón

| Columna | Significado verificado |
| --- | --- |
| `Cantidad` | Volumen. Se guarda con más decimales de los que usa el cálculo |
| `ExpresionCantidad` | Fórmula del volumen (por ejemplo `99.99-9.9`, `9.9*9.99`); generador sencillo |
| `Alto`, `Largo`, `Ancho`, `Piezas`, `Referencia` | Datos del generador (casi siempre vacíos) |
| `CostoBase` | Costo directo unitario = `Recurso.CostoUnitario` del concepto (100 %) |
| `PrecioUnitario` | P.U.; **igual a `CostoBase` en el 100 % de los renglones de los 7 respaldos** |
| `Total` | `ROUND(ROUND(Cantidad, d) × PrecioUnitario, 2)`, con `d = ProyectoPropuesta.CalculosDecimalesEnCantidadesPresupuesto` (2 en todos). Se cumple en el 100 % |
| `TotalCostoDirecto` | Σ de `TotalDeMaterial … TotalDeContratos` |
| `TotalDeMaterial`, `TotalDeManoDeObra`, `TotalDeHerramienta`, `TotalDeEquipo`, `TotalDeAuxiliares`, `TotalDeMatrices`, `TotalDeFletes`, `TotalDeContratos` | Importe **total** del renglón por tipo de componente directo, sin explotar |
| `MaterialExplotado`, `ManoDeObraSalarioBase`… | Valores **unitarios** copiados de la matriz |
| `*Mn` / `*Me` | Moneda nacional / extranjera |
| `*Texto` | Representación formateada; se ignora |

En los agrupadores, `Total` = Σ `Total` de los hijos (100 %). **No conviene confiar en `HojaDePresupuesto.CostoDirectoTotal` ni en `TotalCostoDirecto` de agrupadores o raíz:** en URB, `HojaDePresupuesto.ImporteTotal / CostoDirectoTotal = 0.9079` aunque todos los renglones tienen P.U. = costo directo, y `RequiereRecalculo = 0`. La raíz trae `Total = 0`. El total confiable es Σ `Total` de los conceptos, que coincide con `HojaDePresupuesto.ImporteTotal` en los 7.

### Sobrecostos

`Sobrecosto` (FK a `RenglonDePresupuesto` y a `HojaDePresupuesto`) tiene 11 filas por renglón de concepto, más 11 de la hoja. Son el "pie de precios": `IO` (indirectos de oficina), `IC` (indirectos de campo), `FN` (financiamiento), `UT` (utilidad), `CA` (cargos adicionales), `OT` (otros), los subtotales `SUB1…SUB4` y `TOTAL`, con `Expresion` y `Resultado*`. Como en todos los respaldos P.U. = costo directo, hoy no aportan nada. Si algún día un presupuesto trae sobrecosto, la diferencia `PrecioUnitario − CostoBase` estará aquí, y los porcentajes en `ProyectoPropuesta` (`IndirectoOficina`, `Utilidad`, `Aplicar*`).

## Explosión de insumos

`RecursoAnalizadoExplotado`/`SuministroExplotado` (lo que Opus llena al generar sus reportes) están vacías en los 8 respaldos, así que la explosión hay que calcularla.

Reglas (verificadas):

1. Para cada renglón de concepto, se parte de su `RecursoConceptoId` con factor = `Cantidad` del renglón.
2. Se baja por `RecursoComponente` (`MatrizDeRecursosId` = recurso actual) y se multiplica `Cantidad`.
3. Se sigue bajando mientras el componente tenga matriz **y no sea tipo 5**: concepto (7), auxiliar (6), cuadrilla (2) y herramienta compuesta (3). La profundidad máxima observada es 5.
4. **El equipo tipo 5 es hoja**, porque `ProyectoPropuesta.ExplosionExplotarCostosHorarios = 0` en todos los proyectos de la constructora (solo EJEMPLO la trae en 1). Si se explota, la suma pierde entre 0.8 % (H32) y 21 % (URB) del costo directo, porque el costo horario no está en la matriz.
5. En las líneas de herramienta `(%)mo`, `Cantidad` es un porcentaje: aportan importe, no cantidad física.

Validación: Σ (factor × `Total` de la línea) contra Σ `TotalCostoDirecto` de los conceptos da 100.0003 % (H32), 100.0003 % (VV), 100.0004 % (URB), 99.9990 % (DUP), 99.9999 % (ECOSTOS) y 100.0002 % (H16b). Las diferencias vienen del redondeo a 2 decimales de cada línea. **La explosión sirve para cantidades de insumo; los importes oficiales son los `Total` de Opus.**

## Programa de obra

| Dónde | Qué |
| --- | --- |
| `RenglonDePresupuesto.EstaProgramada` | 1 si el renglón está programado. H32, H16 y EJEMPLO: todos en 1. VV, URB, DUP y ECOSTOS: todos en 0, con una sola fecha por omisión |
| `FechaInicio`, `FechaFin`, `FechaInicioOriginal`, `DiasCalendario`, `DiasTrabajables`, `Esfuerzo` | Fechas y duración por renglón (agrupadores incluidos) |
| `CantidadProgramada`, `CantidadProgramadaAnterior`, `Remanente`, `TotalProgramado`, `UEjecutoras`, `ProgramaSegunRendimiento` | Cantidad programada y modo |
| `CantidadesPorDia`, `DistribucionSemanal`, `DistribucionQuincenal`, `DistribucionMensual`, `Interrupciones`, `InterrupcionesFechas` | `varbinary(max)` con `System.Collections.Generic.Dictionary<DateTime, Decimal>` serializado con .NET BinaryFormatter (MS-NRBF). Sin programa ocupan 611 bytes (diccionario vacío) |
| `DistribucionesEditadas`, `CantidadesDistribuidas` | Si la distribución se editó a mano o solo se repartió |
| `TiempoInicioMasTemprano` … `Holgura`, `HolguraCalculada` | Ruta crítica |
| `Vinculo(RenglonInicioId, RenglonFinId, TipoVinculo, Aplazamiento, CadenaAplazamiento)` | Dependencias entre renglones de concepto. `TipoVinculo` 0/1/2; el mapeo a FC/CC/FF no está confirmado. Sin aplazamientos |
| `ProyectoPropuesta.FechaInicioProgramaDeObra`, `FechaFinProgramaDeObra`, `FechaInicioProyecto`, `FechaFinProyecto` | Encabezado |
| `Calendario`, `UnidadDeTrabajo` (`TipoUnidad = 'Dia'`, 7 filas) | Calendario laboral |
| `Actividad` | Existe (árbol propio con `ActividadPadreId`), pero está **vacía** en los 8 respaldos |
| `Suministro*`, `RecursoAnalizado*` | Programa de suministros de Opus: vacías |

Cuando no se quiere decodificar MS-NRBF, una alternativa es repartir `Cantidad` linealmente entre `FechaInicio` y `FechaFin`. No reproduce a Opus si `DistribucionesEditadas = 1`.

`ProyectoPropuesta.ObraControl` y `ConnStringControl` (vacíos) indican que Opus tiene su propio enlace con un módulo de control. No se usa.

## Qué es `ECOSTOS 2021 Sep.bak`

- Es una **base de proyecto de Opus como cualquier otra** (`DataBaseConfig.Module = 'Proyectos'`, versión 8.0.0.12, mismo esquema). La creó otra instalación de Opus en 2018 y la actualizó hasta el 17 sep 2021, según `UltimaActualizacion` de sus recursos.
- Contenido: 69,912 materiales (99.7 % con `Proveedor` capturado), 101 categorías y cuadrillas de mano de obra, 705 equipos (352 con costo horario), 143 auxiliares y 3,247 conceptos con matriz. Su presupuesto está organizado como catálogo: 18 capítulos, 181 subcapítulos y 2,514 conceptos sin repetición, sin programa ni cantidades de obra reales. El 97 % de los materiales no se usa en ninguna matriz: es una lista de precios de proveedores.
- Esto coincide con cómo Ecosoft describe ECOSTOS: el catálogo de insumos y matrices de análisis que acompaña a Opus (en la versión 24, más de 70,000 insumos y más de 6,000 matrices; ver Fuentes).
- **No hay vínculo con los proyectos:** ninguna base tiene FK, connection string ni IDs que apunten a ECOSTOS. De las claves de los proyectos de la constructora, solo entre 2 % y 10 % existen en ECOSTOS, y casi nunca con la misma descripción. La excepción es EJEMPLO (el proyecto de muestra de Ecosoft): 149 de 149 materiales están en ECOSTOS. Los presupuestadores copiaron precios o matrices puntuales; no hay referencia viva.
- **Conclusión:** para la importación del control de obra, ECOSTOS no es necesario. Solo serviría como catálogo de consulta, y es material licenciado de Ecosoft.

## Identificadores estables y reimportación

| Identificador | ¿Único? | ¿Estable entre respaldos del mismo archivo? | ¿Entre proyectos? |
| --- | --- | --- | --- |
| `Recurso.RecursoId` | Sí (PK) | **Sí**: H16a→H16b, 417/417 con la misma clave, descripción y costo | Solo si un archivo se copió de otro: URB↔VV comparten 485/485 IDs con la misma clave; H32↔H16 comparten 402. Los proyectos creados por separado comparten 0 |
| `Recurso.Clave` | Sí, dentro de la base (`UNIQUE`) | Sí | Se reutiliza entre proyectos (catálogo de la empresa), pero con descripción y costo que pueden diferir: DUP↔H32 comparten 200 claves, con 171 descripciones y 56 costos iguales |
| `RenglonDePresupuesto.RenglonDePresupuestoId` | Sí (PK) | **Sí**: 1,724/1,724 conservan ID, padre, `ClaveDeRenglon` y concepto; 5 renglones nuevos con IDs nuevos | No aplica |
| `ClaveDeRenglon` | **No** (se repite por vivienda, edificio o lote) | Sí | No |
| Ruta de claves o índices desde la raíz | Sí (1,729/1,729 en H16b) | Sí, mientras no se reordene ni se renumere | No |
| `MatrizDeRecursosId` | = `RecursoId` del dueño | Igual que `RecursoId` | |
| `RecursoComponente.RecursoComponenteId` | Sí | Probablemente; no se comparó | |

Como los IDs son hi/lo de NHibernate (`next_hi` × 32,768 + lo), un archivo de Opus nunca reutiliza un ID. Lo nuevo recibe IDs nuevos y lo borrado desaparece.

**Recomendación para reimportar un presupuesto modificado:** la llave principal debe ser (archivo de Opus de origen, `RenglonDePresupuestoId`) para renglones y (archivo, `RecursoId`) para recursos. Como llave de respaldo, `Recurso.Clave` y la ruta del renglón en el árbol. Si se reimporta desde una copia o un proyecto rehecho, los IDs pueden coincidir (copia) o no (proyecto nuevo); el importador debe detectar el caso comparando claves y advertir, en vez de suponer.

## Diferencias entre respaldos

El esquema es el mismo; cambia **la forma del árbol**:

| Respaldo | Forma del árbol |
| --- | --- |
| H32 / H16 (prototipo horizontal) | Nivel 0 obra → nivel 1 **una por vivienda** (32 o 16, sin clave) → nivel 2 las mismas 17 partidas en cada vivienda → subpartidas y conceptos en los niveles 3–5. El presupuesto del prototipo **se replica por vivienda**: cada concepto aparece unas 33 veces (máximo 64) |
| VV (vivienda vertical) | Nivel 1 un agrupador → nivel 2 **47 edificios** → 6 partidas por edificio → agrupadores por elemento y nivel → conceptos en los niveles 4–6. Un mismo concepto se repite por edificio y dentro del edificio |
| URB (urbanización) | Árbol heterogéneo: 3 capítulos → 19 áreas → subáreas; conceptos en los niveles 3–6, casi sin repetición. Tiene 20 trabajos (tipo 8) y 1 flete |
| DUP (dúplex) | Un solo prototipo, sin replicar: 1 → 5 → 29 agrupadores, 225 conceptos |
| ECOSTOS | Catálogo de referencia (capítulos y subcapítulos), sin repetición |
| EJEMPLO | Proyecto de muestra de Ecosoft, 2 niveles |

No hay un nivel fijo que signifique "vivienda", "edificio" o "área". La app no puede deducirlo del esquema: al importar, alguien tiene que indicarlo. Los trabajos tipo 8 (`Contrato`) aparecen en DUP, VV y URB y corresponden a lo que en el dominio es un **subcontrato** a precio alzado, no a material de almacén.

## Relaciones

Las líneas punteadas (`..`) son relaciones **no declaradas** como FK en la base.

```mermaid
erDiagram
    ProyectoPropuesta ||--|| HojaDePresupuesto : HojaDePresupuestoId
    ProyectoPropuesta ||--o{ NaturalezaDeRecurso : ProyectoPropuestaId
    HojaDePresupuesto ||--|| RenglonDePresupuesto : RenglonRaizId
    RenglonDePresupuesto ||--o{ RenglonDePresupuesto : RenglonPadreId
    RenglonDePresupuesto }o--o| Concepto : RecursoConceptoId
    RenglonDePresupuesto ||--o{ Vinculo : "RenglonInicioId / RenglonFinId"
    RenglonDePresupuesto ||--o{ Sobrecosto : RenglonDePresupuestoId
    Recurso }o--|| NaturalezaDeRecurso : NaturalezaDeRecursoId
    Recurso ||--o| Material : RecursoId
    Recurso ||--o| ManoDeObra : RecursoId
    Recurso ||--o| Herramienta : RecursoId
    Recurso ||--o| Equipo : RecursoId
    Equipo ||--o| CostoHorario : RecursoId
    Recurso ||--o| Auxiliar : RecursoId
    Recurso ||--o| Concepto : RecursoId
    Recurso ||--o| Contrato : RecursoId
    Recurso ||--o| Flete : RecursoId
    Recurso ||..o| MatrizDeRecursos : "RecursoId = MatrizDeRecursosId"
    MatrizDeRecursos ||--o{ RecursoComponente : MatrizDeRecursosId
    RecursoComponente }o..|| Recurso : "RecursoId (componente)"
```

## Consultas SQL de ejemplo

Todas funcionan con el nivel de compatibilidad original (100). Restauración:

```sql
RESTORE FILELISTONLY FROM DISK = N'/bak/obra.bak';   -- leer nombres lógicos
RESTORE DATABASE opus_obra FROM DISK = N'/bak/obra.bak'
  WITH MOVE N'<logico_data>' TO N'/var/opt/mssql/data/opus_obra.mdf',
       MOVE N'<logico_log>'  TO N'/var/opt/mssql/data/opus_obra.ldf';
```

### 1. Encabezado y control de totales

```sql
SELECT p.ProyectoPropuestaId, p.Nombre, p.FechaInicioProgramaDeObra, p.FechaFinProgramaDeObra,
       p.CalculosDecimalesEnCantidadesPresupuesto AS DecimalesCantidad,
       p.ExplosionExplotarCostosHorarios,
       h.ImporteTotal,
       (SELECT SUM(Total) FROM RenglonDePresupuesto WHERE TipoRenglonPresupuesto = 2) AS SumaConceptos,
       c.Version AS VersionOpus
FROM ProyectoPropuesta p
JOIN HojaDePresupuesto h ON h.HojaDePresupuestoId = p.HojaDePresupuestoId
CROSS JOIN DataBaseConfig c;
```

### 2. Árbol del presupuesto completo, en orden

```sql
WITH arbol AS (
  SELECT r.RenglonDePresupuestoId, r.RenglonPadreId, r.Nivel, r.TipoRenglonPresupuesto,
         CAST(RIGHT('00000' + CAST(ISNULL(r.Indice, 0) AS varchar(10)), 5) AS varchar(900)) AS Orden
  FROM RenglonDePresupuesto r
  JOIN HojaDePresupuesto h ON h.RenglonRaizId = r.RenglonDePresupuestoId
  UNION ALL
  SELECT r.RenglonDePresupuestoId, r.RenglonPadreId, r.Nivel, r.TipoRenglonPresupuesto,
         CAST(a.Orden + '.' + RIGHT('00000' + CAST(ISNULL(r.Indice, 0) AS varchar(10)), 5) AS varchar(900))
  FROM RenglonDePresupuesto r
  JOIN arbol a ON r.RenglonPadreId = a.RenglonDePresupuestoId
)
SELECT a.RenglonDePresupuestoId, a.RenglonPadreId, a.Nivel,
       CASE a.TipoRenglonPresupuesto WHEN 1 THEN 'agrupador' WHEN 2 THEN 'concepto' ELSE 'raiz' END AS Tipo,
       r.ClaveDeRenglon, COALESCE(c.Clave, r.ClaveDeRenglon) AS Clave,
       COALESCE(CAST(r.Descripcion AS nvarchar(max)), CAST(c.Descripcion AS nvarchar(max))) AS Descripcion,
       c.UnidadMedida, r.RecursoConceptoId, r.Cantidad, r.ExpresionCantidad,
       r.PrecioUnitario, r.Total
FROM arbol a
JOIN RenglonDePresupuesto r ON r.RenglonDePresupuestoId = a.RenglonDePresupuestoId
LEFT JOIN Recurso c ON c.RecursoId = r.RecursoConceptoId
WHERE a.TipoRenglonPresupuesto <> 3
ORDER BY a.Orden
OPTION (MAXRECURSION 100);
```

### 3. Catálogo de recursos usados (solo los alcanzables desde el árbol)

```sql
WITH usados AS (
  SELECT DISTINCT RecursoConceptoId AS RecursoId FROM RenglonDePresupuesto WHERE TipoRenglonPresupuesto = 2
  UNION ALL
  SELECT rc.RecursoId
  FROM usados u JOIN RecursoComponente rc ON rc.MatrizDeRecursosId = u.RecursoId
)
SELECT DISTINCT r.RecursoId, r.Clave, r.TipoRecurso, n.Alias AS Naturaleza, r.Composicion,
       CAST(r.Descripcion AS nvarchar(max)) AS Descripcion, r.UnidadMedida, r.Familia, r.CostoUnitario
FROM usados u
JOIN Recurso r ON r.RecursoId = u.RecursoId
JOIN NaturalezaDeRecurso n ON n.NaturalezaDeRecursoId = r.NaturalezaDeRecursoId
OPTION (MAXRECURSION 20);
```

### 4. Matrices (líneas de P.U.) de los recursos compuestos

```sql
SELECT rc.MatrizDeRecursosId AS DuenoId, d.Clave AS DuenoClave, d.TipoRecurso AS DuenoTipo,
       rc.Indice, rc.RecursoId AS ComponenteId, k.Clave AS ComponenteClave, k.TipoRecurso AS ComponenteTipo,
       rc.Cantidad, rc.Rendimiento, rc.ExpresionCantidad, rc.Costo, rc.Total
FROM RecursoComponente rc
JOIN Recurso d ON d.RecursoId = rc.MatrizDeRecursosId
JOIN Recurso k ON k.RecursoId = rc.RecursoId
ORDER BY rc.MatrizDeRecursosId, rc.Indice;
```

### 5. Explosión de insumos por renglón (equipo tipo 5 como hoja)

```sql
WITH arbol AS (
  -- nivel 1: componentes directos del concepto de cada renglón
  SELECT rp.RenglonDePresupuestoId, rc.RecursoId,
         CAST(rp.Cantidad * rc.Cantidad AS decimal(38, 12)) AS CantidadInsumo,
         CAST(rp.Cantidad * rc.Total    AS decimal(38, 12)) AS Importe,
         1 AS Prof
  FROM RenglonDePresupuesto rp
  JOIN RecursoComponente rc ON rc.MatrizDeRecursosId = rp.RecursoConceptoId
  WHERE rp.TipoRenglonPresupuesto = 2
  UNION ALL
  -- bajar por recursos compuestos, salvo equipo con costo horario (tipo 5)
  SELECT a.RenglonDePresupuestoId, rc.RecursoId,
         CAST(a.CantidadInsumo * rc.Cantidad AS decimal(38, 12)),
         CAST(a.CantidadInsumo * rc.Total    AS decimal(38, 12)),
         a.Prof + 1
  FROM arbol a
  JOIN Recurso ra ON ra.RecursoId = a.RecursoId AND ra.TipoRecurso <> 5
  JOIN RecursoComponente rc ON rc.MatrizDeRecursosId = a.RecursoId
  WHERE a.Prof < 10
)
SELECT a.RenglonDePresupuestoId, r.RecursoId, r.Clave, r.TipoRecurso, r.UnidadMedida,
       SUM(a.CantidadInsumo) AS Cantidad,  -- en (%)mo no es cantidad física
       SUM(a.Importe) AS Importe
FROM arbol a
JOIN Recurso r ON r.RecursoId = a.RecursoId
WHERE r.TipoRecurso = 5
   OR NOT EXISTS (SELECT 1 FROM RecursoComponente x WHERE x.MatrizDeRecursosId = a.RecursoId)
GROUP BY a.RenglonDePresupuestoId, r.RecursoId, r.Clave, r.TipoRecurso, r.UnidadMedida;
```

Para la explosión de toda la obra por insumo, se quita `RenglonDePresupuestoId` del `SELECT` y del `GROUP BY`.

### 6. Programa de obra

```sql
SELECT r.RenglonDePresupuestoId, r.EstaProgramada, r.FechaInicio, r.FechaFin,
       r.DiasCalendario, r.DiasTrabajables, r.CantidadProgramada, r.DistribucionesEditadas,
       r.DistribucionSemanal   -- varbinary: Dictionary<DateTime, Decimal> en MS-NRBF
FROM RenglonDePresupuesto r
WHERE r.TipoRenglonPresupuesto IN (1, 2);

SELECT v.RenglonInicioId, v.RenglonFinId, v.TipoVinculo, v.Aplazamiento FROM Vinculo v;
```

## Implicaciones para el modelo de obra y la importación

1. **Un `.bak` = un presupuesto** (un proyecto de Opus, una `HojaDePresupuesto`). Una **obra** agrupa varios: por el nombre de los archivos, VV y URB son dos presupuestos de la misma obra (vivienda y urbanización). Nada en la base lo dice; la asignación de un presupuesto a una obra la tiene que hacer quien importa.
2. **El prototipo no viene "una vez":** en H32 y H16 el árbol trae el prototipo replicado por vivienda, y en VV por edificio. El presupuesto que importa la app es ese árbol completo; el nivel que representa la unidad repetida (vivienda, edificio, área) no está en los datos y hay que configurarlo al importar.
3. **Importar desde el árbol:** renglones (`RenglonDePresupuesto`), catálogo usado (`Recurso` + subtipo), matrices (`RecursoComponente`) y, opcionalmente, la explosión precalculada. No hace falta ECOSTOS.
4. **Guardar los importes de Opus tal como vienen** (`Cantidad`, `PrecioUnitario`, `Total`) y validar contra Σ `Total` de los conceptos = `HojaDePresupuesto.ImporteTotal`. No validar contra `CostoDirectoTotal`.
5. **Reimportación:** llave principal (archivo de origen, ID de Opus); llave de respaldo `Recurso.Clave` y la ruta en el árbol. Advertir cuando no coincidan.
6. **Trabajos (tipo 8) → subcontratos**, no requisiciones de almacén.
7. **Programa opcional:** solo 2 de 5 proyectos lo traen. Si se importa, hace falta un decodificador MS-NRBF acotado a `Dictionary<DateTime, Decimal>`.

## Preguntas abiertas

- ¿La app debe tomar el programa de obra de Opus o capturarlo aparte? En el proyecto anterior se decidió no importarlo.
- ¿Cómo se indica, al importar, qué nivel del árbol es la unidad repetida (vivienda, edificio, área)? ¿Se guarda por presupuesto?
- Significado exacto de `TipoVinculo` 0/1/2 (FC/CC/FF/CF): no confirmado.
- Falta confirmar la explosión por insumo contra el reporte "Explosión de insumos" que imprime Opus.
- Si algún presupuesto llega con sobrecosto (P.U. > costo directo), hay que decidir si la app usa el P.U. o el costo directo.

## Fuentes

- Los 8 respaldos `.bak` (fuente primaria), consultados con SQL Server 2022 CU27 en Docker. Catálogo de sistema: `sys.tables`, `sys.columns`, `sys.foreign_keys`, `sys.indexes`, `RESTORE HEADERONLY`/`FILELISTONLY`.
- `docs/opus-esquema.md` del repo `juanjoarreolam/control-obra` (spike anterior sobre 4 de estos respaldos; sus reglas se reprodujeron aquí).
- Ecosoft, *OPUS v24* (folleto): ECOSTOS con más de 70,000 insumos y más de 6,000 matrices — https://www.ecosoft.com.mx/opusv24.pdf (hoy devuelve 404; citado según el resultado del buscador).
- Ecosoft, *Novedades OPUS 27*: análisis de conceptos contra ECOSTOS — https://ecosoft.com.mx/documents/Novedades_OPUS_27.pdf
- Microsoft, formato MS-NRBF (.NET Remoting Binary Format), para decodificar las distribuciones del programa: https://learn.microsoft.com/openspecs/windows_protocols/ms-nrbf/
