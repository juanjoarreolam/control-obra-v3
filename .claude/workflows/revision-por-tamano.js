export const meta = {
  name: 'revision-por-tamano',
  description:
    'Revisa y corrige una rama de integración con los revisores y los correctores que pidan su tamaño y su riesgo',
  whenToUse:
    'Paso 7 de /implement-spec y toda revisión de dos ejes (Standards y Spec) de una rama o una PR. Ver docs/agents/revision-por-tamano.md',
  phases: [
    { title: 'Medir', detail: 'scripts/medir_diff.py: la carga, los riesgos y el reparto de los revisores', model: 'sonnet' },
    { title: 'Revisar', detail: 'tantos revisores como pida el plan, en Fable high', model: 'fable' },
    { title: 'Corregir', detail: 'correctores por grupos de archivos sin choque; el modelo lo pide cada grupo' },
    { title: 'Cerrar', detail: 'fusión de las pasadas y una revisión de lo corregido', model: 'sonnet' },
  ],
}

// args (chicos: la notificación de fin los repite):
//   rama         la rama de integración, como está en origin (p. ej. spec/150-ligar-desde-general-facturas)
//   carpeta      carpeta fuera del repo donde van el reparto, los informes y las notas de cada agente
//   base         con qué se compara; por omisión main
//   spec, pr     los números de la spec (o del issue) y de la PR; con uno de los dos se nombran las ramas y las bases
//   tickets      los números de los tickets de la spec, en su orden; sin ellos, el issue de la spec es el único ticket
//   esfuerzoAlto true si algún ticket lleva esfuerzo:opus-xhigh o más (cuenta como riesgo si el diff trae código)
//   ronda        2 en la segunda revisión de la misma rama (los nombres llevan «r2»); por omisión 1
//   arbol        la ruta del worktree donde está sacada la rama; con ella, el workflow fusiona las pasadas y cierra
//   lineas       las líneas con que termina cada commit (las de la atribución)
//   fase         'plan' solo mide y devuelve el plan; 'revisar' no corrige; por omisión, todo

// ---------- Lo puro: sin agentes, para probarlo aparte ----------

const HALLAZGOS_POR_CORRECTOR = { A: 8, B: 12 }
const TOPE_DE_CORRECTORES = { A: 3, B: 3 }
const HALLAZGOS_DE_UN_SOLO_CORRECTOR = 4
const REVISORES_A_LA_VEZ = 6
const CORRECTORES_A_LA_VEZ = 4

function esDePrueba(ruta) {
  return /(^|\/)tests?\//.test(ruta) || /(^|\/)test_[^/]*\.py$/.test(ruta) || /conftest\.py$/.test(ruta)
}

function esDeDocumento(ruta) {
  return /^docs\//.test(ruta) || /\.md$/.test(ruta)
}

function esDeProduccion(ruta) {
  return !esDePrueba(ruta) && !esDeDocumento(ruta)
}

// La ruta como la usa git: con «/», sin «./» al principio y sin «:línea» al final.
function normalizarRuta(ruta) {
  return String(ruta).trim().replace(/\\/g, '/').replace(/^\.\//, '').replace(/:\d+(-\d+)?$/, '')
}

// Pasada A: lo grave y las mutaciones vivas. Pasada B: lo demás (menores, olores, documentación).
function claseDe(h) {
  return h.severidad === 'grave' || h.tipo === 'mutacion-viva' ? 'A' : 'B'
}

function hayGraveEnProduccion(hallazgos) {
  return hallazgos.some((h) => h.severidad === 'grave' && esDeProduccion(h.archivo))
}

// Los hallazgos que comparten un archivo (el suyo o uno de sus relacionados), sean de la pasada que
// sean, van juntos: dos correctores no deben tocar el mismo archivo a la vez.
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

// Reparte grupos de hallazgos en a lo más "tope" cestas, de a "porCorrector" cada una, sin partir un grupo.
function repartirEnCestas(grupos, porCorrector, tope) {
  if (!grupos.length) return []
  const total = grupos.reduce((suma, g) => suma + g.length, 0)
  const ordenados = [...grupos].sort((a, b) => b.length - a.length)
  const n = Math.max(1, Math.min(tope, Math.ceil(total / porCorrector), ordenados.length))
  const cestas = Array.from({ length: n }, () => [])
  for (const g of ordenados) {
    const liviana = cestas.reduce((m, c) => (c.length < m.length ? c : m))
    liviana.push(...g)
  }
  return cestas
}

function modeloDeA(hallazgos) {
  return hayGraveEnProduccion(hallazgos)
    ? { model: 'fable', effort: 'high' }
    : { model: 'opus', effort: 'xhigh' }
}

function modeloDeB(hallazgos) {
  const soloDocumentos = hallazgos.every((h) => h.tipo === 'documentacion' || h.tipo === 'diagrama')
  return { model: 'opus', effort: soloDocumentos ? 'high' : 'xhigh' }
}

// Los correctores que piden estos hallazgos: ninguno si no hay; uno solo («u») si son pocos; si no,
// los de la pasada A («a») y los de la B («b»), con el modelo que pide cada cesta. Un archivo con
// hallazgos de las dos pasadas va con la A, que lleva también sus menores.
function planearCorrectores(hallazgos) {
  if (!hallazgos.length) return []
  if (hallazgos.length <= HALLAZGOS_DE_UN_SOLO_CORRECTOR) {
    return [{ clase: 'u', numero: 0, hallazgos, ...modeloDeA(hallazgos) }]
  }
  const grupos = agruparPorArchivo(hallazgos)
  const deLaA = grupos.filter((g) => g.some((h) => claseDe(h) === 'A'))
  const deLaB = grupos.filter((g) => !g.some((h) => claseDe(h) === 'A'))
  const planear = (clase, deLaClase, modelo) => {
    const cestas = repartirEnCestas(deLaClase, HALLAZGOS_POR_CORRECTOR[clase], TOPE_DE_CORRECTORES[clase])
    return cestas.map((hs, i) => ({
      clase: clase.toLowerCase(),
      numero: cestas.length === 1 ? 0 : i + 1,
      hallazgos: hs,
      ...modelo(hs),
    }))
  }
  return [...planear('A', deLaA, modeloDeA), ...planear('B', deLaB, modeloDeB)]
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

// El JSON que imprimió el script, aunque el agente lo haya envuelto en un cerco o le haya puesto texto.
function leerJson(texto) {
  const limpio = String(texto).replace(/```(json)?/g, '')
  const desde = limpio.indexOf('{')
  const hasta = limpio.lastIndexOf('}')
  return JSON.parse(limpio.slice(desde, hasta + 1))
}

// ---------- Lo de los agentes ----------

const MEDIDA = {
  type: 'object',
  properties: {
    json: { type: 'string', description: 'la salida impresa del script, tal cual, sin cambiarle nada' },
  },
  required: ['json'],
}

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
const base = a.base || 'main'
const tickets = a.tickets && a.tickets.length ? a.tickets : a.spec ? [a.spec] : []
const ronda = a.ronda || 1
const sufijo = String(a.spec || a.pr || 'x') + (ronda > 1 ? 'r' + ronda : '')
const lineas = a.lineas ? ' El mensaje de cada commit termina con estas líneas: ' + a.lineas : ''
const textoDeLaSpec = a.spec
  ? 'la spec es el issue #' + a.spec + ' (gh issue view ' + a.spec + ' --comments)'
  : tickets.length
    ? 'no hay issue de spec; los tickets sí existen (gh issue view <n> --comments)'
    : 'no hay spec ni tickets: el eje Spec no aplica'
const delIntento = (intento) => (intento > 1 ? '_i' + intento : '')
const nombreDeRevisor = (r, intento) => r.id + '_' + sufijo + delIntento(intento)
const nombreDeCorrector = (c, intento) => 'rev' + c.clase + sufijo + (c.numero ? '_' + c.numero : '') + delIntento(intento)

// ---- Medir ----
phase('Medir')
const pedirMedida = () =>
  agent(
    'Corre en tu directorio de trabajo, un comando por llamada y sin cambiar nada:\n' +
      '1. git fetch origin\n' +
      '2. python -I scripts/medir_diff.py origin/' + base + ' origin/' + a.rama + ' --raiz .' +
      (tickets.length ? ' --tickets ' + tickets.join(',') : '') +
      (a.esfuerzoAlto ? ' --esfuerzo-alto' : '') +
      ' --salida "' + a.carpeta + '"\n' +
      'Devuelve en el campo json lo que imprimió el segundo comando, tal cual: una sola línea, sin comentarios. ' +
      'Si falla, devuelve en json el mensaje de error completo.',
    { label: 'medir el diff', phase: 'Medir', model: 'sonnet', effort: 'low', schema: MEDIDA },
  )
let medido = null
for (let intento = 0; intento < 2 && !medido; intento++) {
  const r = await pedirMedida().catch(() => null)
  try {
    const j = leerJson(r.json)
    if (j && j.plan && Array.isArray(j.plan.revisores)) medido = j
  } catch (e) {
    log('La medida no llegó como JSON (intento ' + (intento + 1) + '): ' + String(r && r.json).slice(0, 300))
  }
}
if (!medido) throw new Error('No se pudo medir el diff: revisa scripts/medir_diff.py y la rama origin/' + a.rama)

const plan = medido.plan
log('Carga ' + medido.carga + ' (' + medido.archivos + ' archivos), riesgos: ' + (plan.riesgos.join(', ') || 'ninguno') + '. ' + plan.motivo)
log('Revisores: ' + (plan.revisores.map((r) => r.id).join(', ') || 'ninguno'))
const resumenDelPlan = {
  carga: medido.carga,
  archivos: medido.archivos,
  riesgos: plan.riesgos,
  motivo: plan.motivo,
  revisores: plan.revisores.map((r) => r.id + (r.tickets && r.tickets.length ? ' (tickets ' + r.tickets.join(', ') + ')' : '') + (r.archivos ? ' (' + r.archivos + ' archivos)' : '')),
  porciones: a.carpeta + '/porciones.json',
  nombres: 'sufijo «' + sufijo + '»',
}
if (a.fase === 'plan') return { plan: resumenDelPlan }
if (!plan.revisores.length) {
  return { plan: resumenDelPlan, resultado: 'Sin revisor: el diff no trae código por revisar. Lo cubre el CI.' }
}

// ---- Revisar ----
phase('Revisar')
const ejeTexto = {
  standards: 'Standards (las reglas del repo y la línea base de olores)',
  spec: 'Spec (lo que pedían la spec y sus tickets)',
  ambos: 'Standards y Spec, los dos ejes en una sola pasada',
}
// Quien cubre lo que el diff hace sin que nadie lo pidiera: el único revisor de Spec o el primero.
const cubreLoNoPedido = (r) => r.eje === 'ambos' || r.id === 'spec' || r.id === 'spec1'
function briefDeRevisor(r, intento) {
  const nombre = nombreDeRevisor(r, intento)
  const partes = [
    'Eres el revisor «' + r.id + '», del eje ' + ejeTexto[r.eje] + '. Sigue tu archivo de agente (.claude/agents/revisor.md).',
    '- Tu nombre es «' + nombre + '»: tu rama de trabajo es rev-' + nombre + ' y tu base de pruebas, co_revisor_' + nombre + '.',
    '- La rama que revisas es origin/' + a.rama + ', contra origin/' + base + ' (git diff ' + medido.merge_base + '...' + medido.punta_sha + '). Su punta al medir: ' + medido.punta_sha + '.',
    '- Tu carpeta: ' + a.carpeta + '/' + nombre + '/. Escribe ahí tu informe completo, informe.md, y tus scripts.',
    '- ' + textoDeLaSpec + '.' + (tickets.length ? ' Tickets: ' + tickets.map((t) => '#' + t).join(', ') + '.' : ''),
    '- Sin tope de palabras: reporta todos los hallazgos, breve cada uno.',
  ]
  if (r.archivos) {
    partes.push(
      '- Tu porción de Standards son ' + r.archivos + ' archivos: la lista está en ' + a.carpeta + '/porciones.json, en la entrada con id «' + r.id + '». Tus hallazgos se anclan en ellos; el resto del diff solo lo lees para entenderlos. Las pruebas de tu porción vigilan a veces código de otra: puedes mutarlo para probarlas (y revertirlo), pero no reportas lo que no sea de tu porción.',
    )
  }
  if (r.tickets && r.tickets.length && r.eje === 'spec') {
    partes.push(
      '- Tu porción de Spec son los tickets ' + r.tickets.map((t) => '#' + t).join(', ') + ': recorre sus criterios y sus casos, y las decisiones de la spec que tocan.' +
        (cubreLoNoPedido(r)
          ? ' Además eres quien reporta lo que el diff hace sin que nadie lo pidiera, en todo el diff.'
          : ' Lo que el diff hace sin que nadie lo pidiera lo reporta el revisor spec1: tú no.'),
    )
  }
  if (r.eje !== 'spec') {
    partes.push(
      '- La lista de olores de la línea base está en el SKILL.md de la skill code-review del plugin mattpocock-skills (sección «Identify the standards sources»): búscalo con Glob «**/mattpocock-skills/**/code-review/SKILL.md» bajo ~/.claude/plugins y aplícalo como juicio, nunca como violación dura.',
    )
  }
  partes.push(
    '- Responde con el esquema pedido: un hallazgo por entrada, con la ruta (con «/», sin la línea) del archivo donde se arregla. Si un hallazgo se arregla en un archivo y lo vigila otro, pon el segundo en «relacionados».',
  )
  return partes.join('\n')
}

const revisiones = await conLimite(
  REVISORES_A_LA_VEZ,
  plan.revisores.map((r) => () =>
    conReintento((intento) =>
      agent(briefDeRevisor(r, intento), {
        label: 'revisor ' + r.id,
        phase: 'Revisar',
        agentType: 'revisor',
        model: 'fable',
        effort: 'high',
        isolation: 'worktree',
        schema: REVISION,
      }),
    ),
  ),
)
const faltan = plan.revisores.filter((r, i) => !revisiones[i]).map((r) => r.id)
if (faltan.length === plan.revisores.length) {
  throw new Error('Ningún revisor entregó informe (' + faltan.join(', ') + '): no hay nada que corregir ni que dar por revisado.')
}
if (faltan.length) log('Sin informe de: ' + faltan.join(', ') + ' (fallaron dos veces). Esa parte del diff quedó sin revisar.')
const hallazgos = plan.revisores.flatMap((r, i) =>
  revisiones[i]
    ? revisiones[i].hallazgos.map((h) => ({
        ...h,
        id: r.id + ':' + h.id,
        archivo: normalizarRuta(h.archivo),
        relacionados: (h.relacionados || []).map(normalizarRuta),
      }))
    : [],
)
const informes = plan.revisores.map((r, i) => (revisiones[i] ? revisiones[i].informe : null)).filter(Boolean)
const porRevisor = plan.revisores.map((r, i) => ({
  id: r.id,
  hallazgos: revisiones[i] ? revisiones[i].hallazgos.length : null,
  graves: revisiones[i] ? revisiones[i].hallazgos.filter((h) => h.severidad === 'grave').length : null,
  vivas: revisiones[i] ? revisiones[i].hallazgos.filter((h) => h.tipo === 'mutacion-viva').length : null,
  informe: revisiones[i] ? revisiones[i].informe : null,
}))
log('Hallazgos: ' + hallazgos.length + ' (' + hallazgos.filter((h) => claseDe(h) === 'A').length + ' de la pasada A, ' + hallazgos.filter((h) => claseDe(h) === 'B').length + ' de la B)')

const correctores = a.fase === 'revisar' ? [] : planearCorrectores(hallazgos)
const resultado = { plan: resumenDelPlan, revision: { porRevisor, faltan, informes } }
if (faltan.length) {
  resultado.estado = 'INCOMPLETA: sin informe de ' + faltan.join(', ') + '; su parte del diff no se revisó'
}
if (!correctores.length) {
  resultado.correccion =
    a.fase === 'revisar'
      ? 'No se pidió corregir (fase revisar).'
      : 'Sin hallazgos' + (faltan.length ? ' de los revisores que entregaron; faltan los de ' + faltan.join(', ') : ': no hay nada que corregir') + '.'
  resultado.hallazgos = a.fase === 'revisar' ? hallazgos : []
  return resultado
}

// ---- Corregir (y fusionar cada pasada en cuanto termina) ----
phase('Corregir')
for (const c of correctores) {
  log('Corrector ' + nombreDeCorrector(c, 1) + ': ' + c.hallazgos.length + ' hallazgos, ' + c.model + ' ' + c.effort)
}
function briefDeCorrector(c, intento) {
  const nombre = nombreDeCorrector(c, intento)
  const lista = c.hallazgos
    .map((h) => '- ' + h.id + ' [' + h.severidad + ', confianza ' + h.confianza + ', ' + h.tipo + '] ' + h.archivo + (h.linea ? ':' + h.linea : '') + ' — ' + h.resumen + (h.regla ? ' (regla: ' + h.regla + ')' : ''))
    .join('\n')
  return [
    'Eres el corrector «' + nombre + '»: un implementador (tu archivo de agente) con un solo encargo, arreglar estos hallazgos de la revisión de la rama ' + a.rama + '.',
    '- Tu ticket se llama «' + nombre + '»: tu rama es i' + nombre + ', tu base de pruebas co_t' + nombre + ', y parte de origin/' + a.rama + '. Las notas de la spec están en ' + a.carpeta + '; tus archivos, en ' + a.carpeta + '/i' + nombre + '/. Devuelve en «rama» la que usaste.',
    '- Los informes de los revisores: ' + informes.join(', ') + '.',
    '- Tus hallazgos, por su identificador (el prefijo es el id del revisor que lo halló: el detalle está en su informe):',
    lista,
    '- Comprueba primero cada hallazgo de confianza baja, con una prueba o una corrida, y arregla solo los que se confirmen; los que descartes van en tu informe con la evidencia.',
    '- Un hallazgo repetido entre ejes (el mismo archivo y la misma falla) se arregla una vez.',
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
        '2. git merge --no-ff ' + r.rama + ' -m "Fusiona la pasada ' + nombre + ' en ' + a.rama + '"' + (a.lineas ? ' (y ' + a.lineas + ' al final del mensaje)' : '') + '\n' +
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
        model: c.model,
        effort: c.effort,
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
  modelo: c.model + ' ' + c.effort,
  hallazgos: c.hallazgos.length,
  rama: correcciones[i] ? correcciones[i].rama : null,
  commit: correcciones[i] ? correcciones[i].commit : null,
  arreglados: correcciones[i] ? correcciones[i].arreglados.length : null,
  descartados: correcciones[i] ? correcciones[i].descartados : null,
  pendientes: correcciones[i] ? correcciones[i].pendientes : null,
  pruebas: correcciones[i] ? correcciones[i].pruebas : null,
}))
resultado.sinCorregir = correctores.filter((c, i) => !correcciones[i]).map((c, i) => nombreDeCorrector(c, 1))

// ---- Cerrar: lo fusionado, y una revisión de lo que arreglaron si fue grave o mutación viva ----
phase('Cerrar')
const arregladosDeLaA = correctores.flatMap((c, i) =>
  correcciones[i] ? c.hallazgos.filter((h) => claseDe(h) === 'A' && correcciones[i].arreglados.map((x) => String(x).trim()).includes(h.id)) : [],
)
const conGraveEnProduccion = hayGraveEnProduccion(arregladosDeLaA)
if (!a.arbol) {
  resultado.fusion = 'Sin args.arbol: fusiona tú las ramas de cada corrector (rama y commit arriba).'
  resultado.cierre = arregladosDeLaA.length
    ? 'PENDIENTE: arreglaron ' + arregladosDeLaA.length + ' hallazgos graves o mutaciones vivas; tras fusionar, lanza tú un revisor de cierre (' + (conGraveEnProduccion ? 'fable high' : 'opus xhigh') + ') sobre lo que cambiaron.'
    : 'No hace falta: los correctores no arreglaron graves ni mutaciones vivas.'
  return resultado
}
resultado.fusion = fusiones.map((f) => ({ nombre: f.nombre, ok: f.ok, antes: f.antes, despues: f.despues, conflictos: f.conflictos, pruebas: f.pruebas }))
const sinFusionar = fusiones.filter((f) => !f.ok).map((f) => f.nombre)
const conRama = correctores.map((c, i) => (correcciones[i] ? nombres[i] : null)).filter(Boolean)
const noFusionados = conRama.filter((n) => !fusiones.some((f) => f.nombre === n))
if (sinFusionar.length || noFusionados.length) {
  resultado.estado = (resultado.estado ? resultado.estado + '; ' : '') + 'FUSIÓN INCOMPLETA: ' + [...sinFusionar, ...noFusionados].join(', ') + ' no quedó dentro de la rama'
}
const buenas = fusiones.filter((f) => f.ok)
if (!arregladosDeLaA.length || !buenas.length) {
  resultado.cierre = 'Sin revisión de cierre: ' + (arregladosDeLaA.length ? 'ninguna fusión quedó bien.' : 'los correctores no arreglaron graves ni mutaciones vivas.')
  return resultado
}
const antes = buenas[0].antes
const despues = buenas[buenas.length - 1].despues
const modeloDelCierre = conGraveEnProduccion ? { model: 'fable', effort: 'high' } : { model: 'opus', effort: 'xhigh' }
log('Revisión de cierre (' + modeloDelCierre.model + ' ' + modeloDelCierre.effort + ') sobre lo que cambiaron los correctores: ' + antes.slice(0, 8) + '...' + despues.slice(0, 8))
const nombreDelCierre = (intento) => 'cierre_' + sufijo + delIntento(intento)
const cierre = await conReintento((intento) =>
  agent(
    [
      'Eres el revisor «cierre», de los dos ejes, sobre lo que cambiaron los correctores de la rama ' + a.rama + '. Sigue tu archivo de agente (.claude/agents/revisor.md).',
      '- Lo que revisas es git diff ' + antes + '...' + despues + ' (los commits ya están en el repo: no hace falta fetch). Tu nombre es «' + nombreDelCierre(intento) + '»: tu rama de trabajo es rev-' + nombreDelCierre(intento) + ', a partir de ' + despues + '; tu base de pruebas, co_revisor_' + nombreDelCierre(intento) + '. Tu carpeta: ' + a.carpeta + '/' + nombreDelCierre(intento) + '/ (informe.md).',
      '- Los informes de los revisores: ' + informes.join(', ') + '. Los de los correctores están en ' + a.carpeta + '/i<su nombre>/: ' + conRama.map((n) => 'i' + n).join(', ') + '.',
      '- Pregunta: ¿cada arreglo resuelve su hallazgo sin romper otra cosa? Las pruebas nuevas, ¿se ponen rojas cuando se rompe lo que vigilan? No repases lo que no cambió.',
      '- Sin tope de palabras. Responde con el esquema pedido.',
    ].join('\n'),
    { label: 'revisor cierre', phase: 'Cerrar', agentType: 'revisor', ...modeloDelCierre, isolation: 'worktree', schema: REVISION },
  ),
)
resultado.cierre = cierre
  ? { informe: cierre.informe, hallazgos: cierre.hallazgos.length, graves: cierre.hallazgos.filter((h) => h.severidad === 'grave').length, detalle: cierre.hallazgos.filter((h) => h.severidad === 'grave') }
  : 'La revisión de cierre falló dos veces: revisa a mano lo que cambiaron los correctores (' + antes + '...' + despues + ').'
return resultado
