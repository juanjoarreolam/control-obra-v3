# La e.firma no sale del equipo del administrador: una cuenta de Windows aparte descarga del SAT y sube sola

Las facturas que los proveedores emiten a las empresas del grupo se bajan del SAT con el servicio web de descarga masiva, que pide la e.firma de cada empresa. Esa descarga la hace un script en el equipo del administrador, en una cuenta de Windows creada solo para eso, programado de madrugada; el mismo script sube las facturas a la app con un token que solo sirve para subirlas. La e.firma, la configuración y los XML viven en el perfil de esa cuenta, y el script corre desde un clon propio que solo se actualiza a mano desde `main`. Se eligió así por dos razones. La e.firma de una persona moral firma declaraciones y sirve para pedir sellos y facturar a nombre de la empresa: es la credencial más delicada que la app podría llegar a tener, y el SAT mismo pide no guardarla en un equipo ajeno. Y en ese equipo trabajan agentes de código con la cuenta del administrador: todo lo que esa cuenta puede leer lo pueden leer ellos, así que lo estricto solo existe si los archivos pertenecen a otra identidad del sistema.

## Considered Options

- **Un cron en Render con la e.firma en sus secretos:** costaba cerca de 1 USD al mes y no dependía de ningún equipo, pero ponía la e.firma de cada empresa en un servidor de un tercero, donde el proceso la lee en claro.
- **Un intermediario (Facturapi, Fiscalapi, Syntage):** absorbe los cambios de versión del SAT, pero se queda con la e.firma o la contraseña del portal, y cuesta de unos 500 a 3 200 MXN al mes para tres empresas.
- **Entrar al portal con la contraseña simulando a un usuario:** necesita un servicio que resuelva el captcha, tiene topes bajos y falla seguido; la contraseña tampoco es inocua.
- **Una carpeta dentro del repo, ignorada por git y negada a los agentes con una regla de permiso y un hook:** fue la primera decisión. En Windows nativo Claude Code no tiene sandbox, y ni la regla ni el hook detienen a un programa que abre la carpeta sin nombrarla: impedía el acceso directo y el accidental, no uno deliberadamente indirecto.
- **Correr Claude Code en WSL2 con su sandbox:** obligaba a mudar todo el flujo de trabajo a Linux, su sandbox solo cubre comandos de terminal y cualquier sesión abierta en Windows nativo seguía sin protección.
- **Que el administrador suba los XML a mano:** conservaba a una persona en el paso, pero para subirlos su navegador tiene que leerlos, y entonces los agentes también. Subirlos desde un navegador abierto como la otra cuenta pedía su contraseña cada día. La pantalla de subir a mano se conserva para lo que no llegue por el script.

## Consequences

- En el repo no hay nada que proteger: ni carpeta, ni regla, ni hook. Las pruebas usan XML inventados y un SAT y una app simulados.
- La garantía se sostiene mientras Claude Code no corra «como administrador», no se acepte una elevación que pida una sesión, el clon del script solo se actualice a mano desde `main` y la contraseña de esa cuenta no quede donde la del administrador la lea. No cubre a un proceso elevado ni a la app en producción, donde las facturas ya subidas viven por diseño.
- La app gana una entrada sin sesión, autenticada con un token que solo sube facturas. Hay uno activo a la vez; lo genera, regenera y revoca el administrador, y de él se guarda solo su huella.
- Lo único que cruza a la cuenta del administrador es un archivo de estado sin datos sensibles (fechas, cuentas y mensajes; ningún RFC ni factura), con el que un cuadro al iniciar sesión avisa cuando algo falla o una e.firma está por vencer.
- Si el equipo está apagado o el script deja de correr, las facturas se retrasan pero no se pierden: la ventana siguiente arranca donde quedó la última descarga. La bandeja de facturas muestra la fecha de la última subida para que se note.
- No hay un cron que vigile las cancelaciones: el estatus de una factura se consulta en el SAT, sin credenciales, al subirla y con «revisar estatus». El receptor solo baja del SAT el XML de las vigentes, así que una cancelada nunca llega por el script.
- La instalación (la cuenta, sus permisos, su clon, sus credenciales y su tarea programada) la hace el administrador con un asistente paso a paso; ningún agente la hace.
- Si el equipo resulta poco confiable para correr de noche, el mismo script puede pasar a un cron de Render. Eso pondría la e.firma ahí y sería una decisión nueva, con ese riesgo aceptado de forma explícita.
