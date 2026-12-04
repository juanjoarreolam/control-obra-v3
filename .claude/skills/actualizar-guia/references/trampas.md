# Trampas del entorno (Windows + Docker + artifact)

Cada una costó tiempo la primera vez. `regenerar.py` ya resuelve las de ejecución; las demás son
para quien escribe código o comandos a mano.

- **Comandos largos.** Un comando de Bash de más de ~8 000 caracteres llega truncado en este
  Windows y falla con «unexpected EOF». Un bloque grande de código va a un archivo (herramienta
  Write) y se aplica con un script corto.
- **Rutas.** Python de Windows no entiende `/c/Users/...` de Git Bash: usa `cygpath -w` o la ruta
  de Windows. Los scripts de la guía usan siempre `Path`.
- **Codificación.** Todo texto de la guía se lee y escribe con `encoding="utf-8"`; sin él, Windows
  guarda en cp1252 y los acentos se rompen en el índice y en el HTML. La consola puede mostrar
  `�` aunque el archivo esté bien: abre el archivo, no te fíes de la terminal.
- **Estáticos.** `runserver` solo sirve CSS y JS con `DEBUG=1`; sin él, las capturas salen sin
  estilos y con iconos gigantes. `regenerar.py` lo pone.
- **Fotos y S3.** El sembrado sube fotos, planos y firmas al S3 local con URL firmadas. Con el
  reloj viajando a septiembre la firma sale vencida y el S3 responde 403 o «no se pudo conectar»:
  `sembrar_demo.py` envuelve el almacenamiento para firmar con la hora real. Si añades un servicio
  que habla con el bucket, pásalo por `archivos` (no por `boto3` directo) para que lo cubra.
- **Fuente de las fotos de ejemplo.** `sembrar_demo.FUENTE` busca DejaVu (Linux) y Segoe UI o Arial
  (Windows). En otra máquina, añade la ruta ahí.
- **PDF a imagen.** `capturas.py` usa PyMuPDF (`--with pymupdf`) y, si no está, `pdftoppm`.
- **Bases.** El sembrado se niega a correr si la base no termina en «demo» o ya tiene obras.
  `co_diseno_demo` es de otro trabajo de diseño: no la toques. La de la guía es `co_guia_demo`.
- **Límite del artifact: 16 MB.** Las capturas van como JPEG en base64 dentro del HTML. Con ~90
  pantallas la guía ronda los 15 MB a calidad 70; `regenerar.py` baja la calidad si se pasa. Si ya
  no cabe ni a calidad 52, quita versiones de celular de las pantallas que se parecen a su
  escritorio en lugar de comprimir más (se pierde legibilidad).
- **Fragmento del artifact.** La herramienta pone `<html>`, `<head>` y `<body>`: el archivo a
  publicar es el fragmento de `docs/guia/artifact/`, no `Guia_Control_de_Obra.html` (que tiene
  los tres). El título debe seguir siendo «Guía Control de Obra» para que la galería no cambie.
- **Una suite a la vez.** Si corres pruebas de pytest en el mismo repo mientras regeneras,
  corre solo las relevantes y de una en una: varias suites completas juntas se cortan por
  memoria.
- **Pedir los pk a la base, no a mano.** Las `toma(...)` toman sus pk de la base sembrada; si
  cambias el orden del sembrado cambian los pk y las URL fijas se rompen en silencio. Busca
  siempre por nombre o por número (`Obra.objects.get(nombre=...)`, `numero=2`).
- **Página entera que sale cortada o en blanco.** En el escritorio una `.tabla` larga se queda en
  80 % de la ventana y se desplaza por dentro, y los croquis y fotos son `loading="lazy"`: la
  captura de página entera ve la tabla cortada y las imágenes vacías aunque hayan cargado.
  `capturas.py` ya lo resuelve en las tomas `completa` (quita el tope de la tabla, pide las
  imágenes, espera a que tengan ancho y las decodifica). Si una pantalla nueva desplaza otra caja
  por dentro, agrégala ahí.
- **El servidor de las capturas corre en `HOY`, no en el día real.** `servidor.py` fija el reloj
  en el 4 nov 2026: la semana en curso del programa, los suministros (que no aceptan una semana
  pasada), los semáforos y los «hace 3 días» salen de ese día en cada actualización. Si un corte
  nuevo necesita otra semana en curso, mueve `HOY` y revisa los pies del programa, de la nómina
  y de los pendientes. Las tomas de reportes fijan además su fecha en la URL
  (`?al={CORTE_DE_REPORTES}`).
- **Publicar el artifact pide la herramienta Artifact**, que no está en toda sesión (en la CLI de
  Windows no salió el 3 nov 2026). Sin ella, deja el fragmento listo y avisa al usuario.
- **Los revisores también ven defectos de la app.** Anótalos para el usuario y no los arregles
  desde la guía: la guía muestra la app como es.
