export const meta = {
  name: 'correccion-por-tamano',
  description:
    'Corrige una lista de hallazgos con los correctores que pida su tamaño, sin que dos toquen el mismo archivo, y los fusiona en la rama',
  whenToUse:
    'Al final de revision-por-tamano, que lo llama solo, o aparte con hallazgos de cualquier origen (un cierre, una suite roja, otra revisión). Ver docs/agents/revision-por-tamano.md',
  phases: [
    { title: 'Leer', detail: 'solo si los hallazgos llegan en archivos: los pasa a una lista', model: 'sonnet' },
    { title: 'Corregir', detail: 'un corrector por cada grupo de archivos sin choque, en Opus xhigh, y su fusión', model: 'opus' },
    { title: 'Cerrar', detail: 'una revisión de lo corregido, si arregló un grave o una mutación viva', model: 'opus' },
  ],
}

// args (chicos si lo lanzas tú: la notificación de fin los repite):
//   rama         la rama de integración, como está en origin
//   carpeta      carpeta fuera del repo donde van las notas y los informes de cada agente
//   informes     las rutas de los archivos con los hallazgos (informe.md de un revisor, o una lista que escribas tú)
//   hallazgos    la lista ya armada; así los pasa revision-por-tamano, y entonces los informes son solo el detalle
//   spec, pr     los números de la spec (o del issue) y de la PR; con uno de los dos se nombran las ramas y las bases
//   ronda        2 en la segunda corrección de la misma rama (los nombres llevan «r2»); por omisión 1
//   arbol        la ruta del worktree donde está sacada la rama; con ella, el workflow fusiona a los correctores y cierra
//   lineas       las líneas con que termina cada commit (las de la atribución)
//   fase         'plan' solo reparte y devuelve el reparto; por omisión, todo

// ---------- Lo puro: sin agentes, para probarlo aparte ----------

const MODELO_DEL_CORRECTOR = { model: 'opus', effort: 'xhigh' }
const MODELO_DEL_CIERRE = { model: 'opus', effort: 'xhigh' }
// Un corrector carga hasta 24: ocho hallazgos centrales (3 cada uno) o doce menores (2 cada uno).
const CARGA_POR_CORRECTOR = 24
const PESO_CENTRAL = 3
const PESO_MENOR = 2
const TOPE_DE_CORRECTORES = 6
const CORRECTORES_A_LA_VEZ = 4

// La ruta como la usa git: con «/», sin «./» al principio y sin «:línea» al final.
function normalizarRuta(ruta) {
  return String(ruta).trim().replace(/\\/g, '/').replace(/^\.\//, '').replace(/:\d+(-\d+)?$/, '')
}

// Lo central: un grave o una mutación viva. Va primero en la lista de su corrector y pide el cierre.
function esCentral(h) {
  return h.severidad === 'grave' || h.tipo === 'mutacion-viva'
}

function cargaDe(hallazgos) {
  return hallazgos.reduce((suma, h) => suma + (esCentral(h) ? PESO_CENTRAL : PESO_MENOR), 0)
}

// Cada identificador, una sola vez: el corrector responde por identificador, y dos informes pueden repetir «S1».
function conIdUnico(hallazgos) {
  const vistos = new Set()
  return hallazgos.map((h) => {
    let id = String(h.id).trim()
    for (let n = 2; vistos.has(id); n++) id = String(h.id).trim() + '#' + n
    vistos.add(id)
    return { ...h, id }
  })
}

// Los hallazgos que comparten un archivo (el suyo o uno de sus relacionados) van juntos: dos
// correctores no deben tocar el mismo archivo a la vez.
function agruparPorArchivo(hallazgos) {
  const padre = new Map()
  const buscar = (x) => {
    while (padre.get(x) !== x) {
      padre.set(x, padre.get(padre.get(x)))
      x = padre.get(x)
    }
    return x
  }
  for (const h of hallazgos) {
    for (const f of [h.archivo, ...(h.relacionados || [])]) {
      if (!padre.has(f)) padre.set(f, f)
      padre.set(buscar(h.archivo), buscar(f))
    }
  }
  const grupos = new Map()
  for (const h of hallazgos) {
    const raiz = buscar(h.archivo)
    if (!grupos.has(raiz)) grupos.set(raiz, [])
    grupos.get(raiz).push(h)
  }
  return [...grupos.values()]
}

// Un corrector por cada CARGA_POR_CORRECTOR, con tope, sin partir un grupo. Cada grupo va al corrector
// que lleva menos, empezando por los grupos más pesados.
function planearCorrectores(hallazgos) {
  if (!hallazgos.length) return []
  const grupos = agruparPorArchivo(hallazgos).sort((x, y) => cargaDe(y) - cargaDe(x))
  const n = Math.min(TOPE_DE_CORRECTORES, Math.ceil(cargaDe(hallazgos) / CARGA_POR_CORRECTOR), grupos.length)
  const cestas = Array.from({ length: n }, () => [])
  for (const g of grupos) {
    const liviana = cestas.reduce((m, cesta) => (cargaDe(cesta) < cargaDe(m) ? cesta : m))
    liviana.push(...g)
  }
  return cestas.map((hs, i) => ({
    numero: n === 1 ? 0 : i + 1,
    hallazgos: [...hs.filter(esCentral), ...hs.filter((h) => !esCentral(h))],
  }))
}

// Corre las tareas con a lo más "n" a la vez; el resultado de cada una queda en su lugar.
async function conLimite(n, tareas) {
  const salida = new Array(tareas.length).fill(null)
  let siguiente = 0
  const trabajador = async () => {
    while (siguiente < tareas.length) {
      const i = siguiente++
      salida[i] = await tareas[i]()
    }
  }
  await Promise.all(Array.from({ length: Math.min(n, tareas.length) }, trabajador))
  return salida
}

// ---------- Lo de los agentes ----------

// El mismo esquema está en revision-por-tamano.js: si cambias uno, cambia el otro.
const HALLAZGO = {
  type: 'object',
  properties: {
    id: { type: 'string', description: 'tu identificador del hallazgo, el de tu informe: S3, P2, V1…' },
    eje: { type: 'string', enum: ['standards', 'spec'] },
    tipo: {
      type: 'string',
      enum: ['error', 'criterio', 'mutacion-viva', 'estandar', 'olor', 'documentacion', 'diagrama'],
    },
    severidad: { type: 'string', enum: ['grave', 'menor'] },
    confianza: { type: 'string', enum: ['alta', 'media', 'baja'] },
    archivo: {
      type: 'string',
      description: 'la ruta del archivo donde se arregla, con «/» y sin la línea; para una prueba que no vigila, la prueba',
    },
    linea: { type: 'integer' },
    relacionados: {
      type: 'array',
      items: { type: 'string' },
      description: 'otras rutas que el arreglo va a tocar (el código que vigila la prueba, por ejemplo)',
    },
    ticket: { type: 'string', description: 'el ticket del criterio que rompe o vigila, si lo hay' },
    resumen: { type: 'string', description: 'qué está mal, en una o dos frases' },
    regla: { type: 'string', description: 'la regla o el renglón de la spec que rompe, citado' },
  },
  required: ['id', 'eje', 'tipo', 'severidad', 'confianza', 'archivo', 'resumen'],
}

// Los hallazgos leídos de un archivo pueden no traer eje: una suite roja no es de Standards ni de Spec.
const LISTA = {
  type: 'object',
  properties: {
    hallazgos: { type: 'array', items: { ...HALLAZGO, required: HALLAZGO.required.filter((campo) => campo !== 'eje') } },
    sinLeer: { type: 'array', items: { type: 'string' }, description: 'los archivos que no existen o no se pudieron leer' },
  },
  required: ['hallazgos', 'sinLeer'],
}

const REVISION = {
  type: 'object',
  properties: {
    informe: { type: 'string', description: 'la ruta de tu informe completo (informe.md en tu carpeta)' },
    hallazgos: { type: 'array', items: HALLAZGO },
  },
  required: ['informe', 'hallazgos'],
}

const CORRECCION = {
  type: 'object',
  properties: {
    rama: { type: 'string', description: 'tu rama, la que te dio el brief' },
    commit: { type: 'string', description: 'el hash de tu último commit' },
    arreglados: {
      type: 'array',
      items: { type: 'string' },
      description: 'los identificadores arreglados, tal cual están en tu lista, con su prefijo',
    },
    descartados: {
      type: 'array',
      items: {
        type: 'object',
        properties: { id: { type: 'string' }, evidencia: { type: 'string' } },
        required: ['id', 'evidencia'],
      },
    },
    pendientes: {
      type: 'array',
      items: {
        type: 'object',
        properties: { id: { type: 'string' }, motivo: { type: 'string' } },
        required: ['id', 'motivo'],
      },
    },
    pruebas: { type: 'string', description: 'qué pruebas corriste y su resultado' },
  },
  required: ['rama', 'commit', 'arreglados', 'descartados', 'pendientes', 'pruebas'],
}

const FUSION = {
  type: 'object',
  properties: {
    ok: { type: 'boolean', description: 'true solo si el commit del corrector quedó dentro de la rama después de fusionar' },
    antes: { type: 'string', description: 'la punta de la rama antes de fusionar' },
    despues: { type: 'string', description: 'la punta después de fusionar' },
    conflictos: { type: 'array', items: { type: 'string' }, description: 'los archivos con choque que resolviste' },
    pruebas: { type: 'string', description: 'lo que corriste y su resultado' },
  },
  required: ['ok', 'antes', 'despues', 'conflictos', 'pruebas'],
}

// Corre "hacer(intento)" y, si el agente muere, una vez más: el segundo intento lleva otros nombres.
async function conReintento(hacer) {
  const primero = await hacer(1).catch(() => null)
  if (primero) return primero
  return hacer(2).catch(() => null)
}

const a = args || {}
if (!a.rama || !a.carpeta) throw new Error('Faltan args.rama y args.carpeta')
const informes = a.informes || []
if (!a.hallazgos && !informes.length) throw new Error('Falta args.informes (las rutas de los archivos con los hallazgos) o args.hallazgos')
const ronda = a.ronda || 1
const sufijo = String(a.spec || a.pr || 'x') + (ronda > 1 ? 'r' + ronda : '')
const lineas = a.lineas ? ' El mensaje de cada commit termina con estas líneas: ' + a.lineas : ''
const delIntento = (intento) => (intento > 1 ? '_i' + intento : '')
const nombreDeCorrector = (c, intento) => 'corr' + sufijo + (c.numero ? '_' + c.numero : '') + delIntento(intento)
const resultado = {}
const anotarEstado = (texto) => {
  resultado.estado = (resultado.estado ? resultado.estado + '; ' : '') + texto
}

// ---- Leer: solo si los hallazgos llegan en archivos ----
let recibidos = a.hallazgos
if (!recibidos) {
  phase('Leer')
  const leidos = await conReintento(() =>
    agent(
      'Lee completos estos archivos y pasa cada hallazgo que traen al esquema pedido, sin juzgarlos, juntarlos ni omitir ninguno:\n' +
        informes.map((ruta) => '- ' + ruta).join('\n') + '\n' +
        'El id es el que lleva en su archivo' + (informes.length > 1 ? ', con el nombre de la carpeta del informe y dos puntos antes (standards1_150:S3)' : '') + '; si no trae, numéralos H1, H2… ' +
        'La ruta va como la usa git, con «/» y sin la línea. Si un hallazgo no dice su severidad, es grave si el error llega al usuario o si una prueba está en rojo, y menor si es de forma; si no dice su confianza, es media. No cambies ningún archivo.',
      { label: 'leer los hallazgos', phase: 'Leer', model: 'sonnet', effort: 'medium', schema: LISTA },
    ),
  )
  if (!leidos) throw new Error('No se pudieron leer los hallazgos de ' + informes.join(', '))
  if (leidos.sinLeer.length) anotarEstado('INCOMPLETA: no se leyó ' + leidos.sinLeer.join(', '))
  recibidos = leidos.hallazgos
}
const hallazgos = conIdUnico(
  recibidos.map((h) => ({ ...h, archivo: normalizarRuta(h.archivo), relacionados: (h.relacionados || []).map(normalizarRuta) })),
)
const correctores = planearCorrectores(hallazgos)
resultado.reparto = correctores.map((c) => ({
  nombre: nombreDeCorrector(c, 1),
  hallazgos: c.hallazgos.map((h) => h.id),
  archivos: [...new Set(c.hallazgos.map((h) => h.archivo))].length,
}))
if (!correctores.length) {
  resultado.correccion = 'Sin hallazgos: no hay nada que corregir.'
  return resultado
}
for (const c of correctores) {
  log('Corrector ' + nombreDeCorrector(c, 1) + ': ' + c.hallazgos.length + ' hallazgos (' + c.hallazgos.filter(esCentral).length + ' graves o mutaciones vivas)')
}
if (a.fase === 'plan') return resultado

// ---- Corregir (y fusionar a cada corrector en cuanto termina) ----
phase('Corregir')
function briefDeCorrector(c, intento) {
  const nombre = nombreDeCorrector(c, intento)
  const lista = c.hallazgos
    .map((h) => '- ' + h.id + ' [' + h.severidad + ', confianza ' + h.confianza + ', ' + h.tipo + '] ' + h.archivo + (h.linea ? ':' + h.linea : '') + ' — ' + h.resumen + (h.regla ? ' (regla: ' + h.regla + ')' : ''))
    .join('\n')
  return [
    'Eres el corrector «' + nombre + '»: un implementador (tu archivo de agente) con un solo encargo, arreglar estos hallazgos en la rama ' + a.rama + '.',
    '- Tu ticket se llama «' + nombre + '»: tu rama es i' + nombre + ', tu base de pruebas co_t' + nombre + ', y parte de origin/' + a.rama + '. Las notas de la spec están en ' + a.carpeta + '; tus archivos, en ' + a.carpeta + '/i' + nombre + '/. Devuelve en «rama» la que usaste.',
    ...(informes.length ? ['- El detalle de cada hallazgo está en estos informes: ' + informes.join(', ') + '.'] : []),
    '- Tus hallazgos, por su identificador, con los graves y las mutaciones vivas primero:',
    lista,
    '- Comprueba primero cada hallazgo de confianza baja, con una prueba o una corrida, y arregla solo los que se confirmen; los que descartes van en tu informe con la evidencia.',
    '- Un hallazgo repetido (el mismo archivo y la misma falla) se arregla una vez.',
    '- Corre solo las pruebas de lo que tocan tus arreglos, sin corrida completa (esto reemplaza la corrida completa del paso 2 de «Al terminar»): la suite la corre el CI en cada push. Deja ruff format limpio, y que tus pruebas no importen ayudantes de pruebas de otra app.',
    '- Cada commit lleva solo sus archivos: git add <archivos> y luego git commit (la guarda del worktree rechaza git reset).' + lineas,
    '- Ningún otro corrector toca tus archivos. Si al fusionar la punta (paso 2 de «Al terminar») choca algo, resuélvelo ahí.',
    '- Responde con el esquema pedido: los identificadores arreglados, tal cual los lista arriba; los descartados con su evidencia y los pendientes con su motivo.',
  ].join('\n')
}

let cola = Promise.resolve()
const fusiones = []
function enCola(tarea) {
  const p = cola.then(tarea, tarea)
  cola = p.catch(() => null)
  return p
}
function fusionar(nombre, r) {
  return enCola(() =>
    agent(
      'En el árbol de trabajo ' + a.arbol + ' está sacada la rama de integración ' + a.rama + '. Un comando por llamada, siempre ahí:\n' +
        '1. Anota la punta (git rev-parse HEAD): es «antes».\n' +
        '2. git merge --no-ff ' + r.rama + ' -m "Fusiona al corrector ' + nombre + ' en ' + a.rama + '"' + (a.lineas ? ' (y ' + a.lineas + ' al final del mensaje)' : '') + '\n' +
        '3. Si choca, resuélvelo conservando lo de las dos partes y corre solo las pruebas de los archivos donde resolviste: POSTGRES_DB=co_t' + nombre + ' PYTHONDONTWRITEBYTECODE=1 uv run python -m pytest <archivos> --reuse-db -q | tail.\n' +
        '4. Corre siempre, haya o no choque: uv run python -m ruff check . ; uv run python -m ruff format --check . ; POSTGRES_DB=co_t' + nombre + ' uv run python manage.py makemigrations --check --dry-run ; POSTGRES_DB=co_t' + nombre + ' PYTHONDONTWRITEBYTECODE=1 uv run python -m pytest --collect-only -q | tail. Si alguna falla, arréglalo en un commit aparte solo si es obvio (un import movido, el formato); si no, déjalo y dilo en «pruebas».\n' +
        '5. Comprueba que el commit ' + r.commit + ' quedó dentro de la rama: git merge-base --is-ancestor ' + r.commit + ' HEAD. «ok» es true solo si lo está.\n' +
        '6. Anota la punta (git rev-parse HEAD): es «despues». No empujes nada: no hagas git push.',
      { label: 'fusionar ' + nombre, phase: 'Corregir', model: 'sonnet', effort: 'medium', schema: FUSION },
    ).then((f) => {
      if (f) fusiones.push({ nombre, ...f })
      return f
    }),
  )
}

const nombres = new Array(correctores.length).fill('')
const correcciones = await conLimite(
  CORRECTORES_A_LA_VEZ,
  correctores.map((c, i) => async () => {
    let intentoUsado = 1
    const r = await conReintento((intento) => {
      intentoUsado = intento
      return agent(briefDeCorrector(c, intento), {
        label: 'corrector ' + nombreDeCorrector(c, 1),
        phase: 'Corregir',
        agentType: 'implementador',
        ...MODELO_DEL_CORRECTOR,
        isolation: 'worktree',
        schema: CORRECCION,
      })
    })
    nombres[i] = nombreDeCorrector(c, intentoUsado)
    if (r && a.arbol) await fusionar(nombres[i], r).catch(() => null)
    return r
  }),
)
resultado.correccion = correctores.map((c, i) => ({
  nombre: nombres[i] || nombreDeCorrector(c, 1),
  hallazgos: c.hallazgos.length,
  rama: correcciones[i] ? correcciones[i].rama : null,
  commit: correcciones[i] ? correcciones[i].commit : null,
  arreglados: correcciones[i] ? correcciones[i].arreglados.length : null,
  descartados: correcciones[i] ? correcciones[i].descartados : null,
  pendientes: correcciones[i] ? correcciones[i].pendientes : null,
  pruebas: correcciones[i] ? correcciones[i].pruebas : null,
}))
resultado.sinCorregir = correctores.filter((c, i) => !correcciones[i]).map((c, i) => nombreDeCorrector(c, 1))
if (resultado.sinCorregir.length) anotarEstado('CORRECCIÓN INCOMPLETA: ' + resultado.sinCorregir.join(', ') + ' falló dos veces y sus hallazgos siguen sin arreglar')

// ---- Cerrar: lo fusionado, y una revisión de lo que arreglaron si fue grave o mutación viva ----
phase('Cerrar')
const centralesArreglados = correctores.flatMap((c, i) =>
  correcciones[i] ? c.hallazgos.filter((h) => esCentral(h) && correcciones[i].arreglados.map((x) => String(x).trim()).includes(h.id)) : [],
)
if (!a.arbol) {
  resultado.fusion = 'Sin args.arbol: fusiona tú las ramas de cada corrector (rama y commit arriba).'
  resultado.cierre = centralesArreglados.length
    ? 'PENDIENTE: arreglaron ' + centralesArreglados.length + ' hallazgos graves o mutaciones vivas; tras fusionar, lanza tú un revisor de cierre (' + MODELO_DEL_CIERRE.model + ' ' + MODELO_DEL_CIERRE.effort + ') sobre lo que cambiaron.'
    : 'No hace falta: los correctores no arreglaron graves ni mutaciones vivas.'
  return resultado
}
resultado.fusion = fusiones.map((f) => ({ nombre: f.nombre, ok: f.ok, antes: f.antes, despues: f.despues, conflictos: f.conflictos, pruebas: f.pruebas }))
const sinFusionar = fusiones.filter((f) => !f.ok).map((f) => f.nombre)
const conRama = correctores.map((c, i) => (correcciones[i] ? nombres[i] : null)).filter(Boolean)
const noFusionados = conRama.filter((n) => !fusiones.some((f) => f.nombre === n))
if (sinFusionar.length || noFusionados.length) {
  anotarEstado('FUSIÓN INCOMPLETA: ' + [...sinFusionar, ...noFusionados].join(', ') + ' no quedó dentro de la rama')
}
const buenas = fusiones.filter((f) => f.ok)
if (!centralesArreglados.length || !buenas.length) {
  resultado.cierre = 'Sin revisión de cierre: ' + (centralesArreglados.length ? 'ninguna fusión quedó bien.' : 'los correctores no arreglaron graves ni mutaciones vivas.')
  return resultado
}
const antes = buenas[0].antes
const despues = buenas[buenas.length - 1].despues
log('Revisión de cierre (' + MODELO_DEL_CIERRE.model + ' ' + MODELO_DEL_CIERRE.effort + ') sobre lo que cambiaron los correctores: ' + antes.slice(0, 8) + '...' + despues.slice(0, 8))
const nombreDelCierre = (intento) => 'cierre_' + sufijo + delIntento(intento)
const cierre = await conReintento((intento) =>
  agent(
    [
      'Eres el revisor «cierre», de los dos ejes, sobre lo que cambiaron los correctores de la rama ' + a.rama + '. Sigue tu archivo de agente (.claude/agents/revisor.md).',
      '- Lo que revisas es git diff ' + antes + '...' + despues + ' (los commits ya están en el repo: no hace falta fetch). Tu nombre es «' + nombreDelCierre(intento) + '»: tu rama de trabajo es rev-' + nombreDelCierre(intento) + ', a partir de ' + despues + '; tu base de pruebas, co_revisor_' + nombreDelCierre(intento) + '. Tu carpeta: ' + a.carpeta + '/' + nombreDelCierre(intento) + '/ (informe.md).',
      (informes.length ? '- Los hallazgos vienen de estos informes: ' + informes.join(', ') + '. Los' : '- Los informes') + ' de los correctores están en ' + a.carpeta + '/i<su nombre>/: ' + conRama.map((n) => 'i' + n).join(', ') + '.',
      '- Pregunta: ¿cada arreglo resuelve su hallazgo sin romper otra cosa? Las pruebas nuevas, ¿se ponen rojas cuando se rompe lo que vigilan? No repases lo que no cambió.',
      '- Sin tope de palabras. Responde con el esquema pedido.',
    ].join('\n'),
    { label: 'revisor cierre', phase: 'Cerrar', agentType: 'revisor', ...MODELO_DEL_CIERRE, isolation: 'worktree', schema: REVISION },
  ),
)
resultado.cierre = cierre
  ? { informe: cierre.informe, hallazgos: cierre.hallazgos.length, graves: cierre.hallazgos.filter((h) => h.severidad === 'grave').length, detalle: cierre.hallazgos.filter((h) => h.severidad === 'grave') }
  : 'La revisión de cierre falló dos veces: revisa a mano lo que cambiaron los correctores (' + antes + '...' + despues + ').'
return resultado
