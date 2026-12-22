export const meta = {
  name: 'revision-por-tamano',
  description:
    'Revisa una rama de integración con los revisores que pidan su tamaño y su riesgo, y corrige lo que hallen con correccion-por-tamano',
  whenToUse:
    'Paso 7 de /implement-spec y toda revisión de dos ejes (Standards y Spec) de una rama o una PR. Ver docs/agents/revision-por-tamano.md',
  phases: [
    { title: 'Medir', detail: 'scripts/medir_diff.py: la carga, los riesgos y el reparto de los revisores', model: 'sonnet' },
    { title: 'Revisar', detail: 'tantos revisores como pida el plan, en Opus xhigh', model: 'opus' },
  ],
}

// args (chicos: la notificación de fin los repite):
//   rama         la rama de integración, como está en origin (p. ej. spec/150-ligar-desde-general-facturas)
//   carpeta      carpeta fuera del repo donde van el reparto, los informes y las notas de cada agente
//   base         con qué se compara; por omisión main
//   spec, pr     los números de la spec (o del issue) y de la PR; con uno de los dos se nombran las ramas y las bases
//   tickets      los números de los tickets de la spec, en su orden; sin ellos, el issue de la spec es el único ticket
//   ronda        2 en la segunda revisión de la misma rama (los nombres llevan «r2»); por omisión 1
//   arbol        la ruta del worktree donde está sacada la rama; con ella, los correctores se fusionan ahí y hay cierre
//   lineas       las líneas con que termina cada commit (las de la atribución)
//   fase         'plan' solo mide y devuelve el plan; 'revisar' no corrige; por omisión, todo
//
// Los hallazgos los corrige otro workflow, correccion-por-tamano, que este llama al final.

// ---------- Lo puro: sin agentes, para probarlo aparte ----------

const REVISORES_A_LA_VEZ = 6
const MODELO_DEL_REVISOR = { model: 'opus', effort: 'xhigh' }

// La ruta como la usa git: con «/», sin «./» al principio y sin «:línea» al final.
function normalizarRuta(ruta) {
  return String(ruta).trim().replace(/\\/g, '/').replace(/^\.\//, '').replace(/:\d+(-\d+)?$/, '')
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

// El mismo esquema está en correccion-por-tamano.js: si cambias uno, cambia el otro.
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
      description: 'otras rutas que el arreglo tiene que cambiar, además de «archivo»; no las que solo leíste o mutaste para comprobarlo',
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
const textoDeLaSpec = a.spec
  ? 'la spec es el issue #' + a.spec + ' (gh issue view ' + a.spec + ' --comments)'
  : tickets.length
    ? 'no hay issue de spec; los tickets sí existen (gh issue view <n> --comments)'
    : 'no hay spec ni tickets: el eje Spec no aplica'
const delIntento = (intento) => (intento > 1 ? '_i' + intento : '')
const nombreDeRevisor = (r, intento) => r.id + '_' + sufijo + delIntento(intento)

// ---- Medir ----
phase('Medir')
// La sesión puede estar en una carpeta que no es la raíz del repo: las rutas van completas.
const raiz = a.arbol || '<raíz>'
const pedirMedida = () =>
  agent(
    'Corre un comando por llamada y sin cambiar nada:\n' +
      (a.arbol ? '' : 'Primero, git rev-parse --show-toplevel: lo que imprime es la <raíz> de los siguientes.\n') +
      '1. git -C "' + raiz + '" fetch origin\n' +
      '2. python -I "' + raiz + '/scripts/medir_diff.py" origin/' + base + ' origin/' + a.rama + ' --raiz "' + raiz + '"' +
      (tickets.length ? ' --tickets ' + tickets.join(',') : '') +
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
    '- Responde con el esquema pedido: un hallazgo por entrada, con la ruta (con «/», sin la línea) del archivo donde se arregla. En «relacionados» van solo los otros archivos que el arreglo tiene que cambiar, no los que leíste o mutaste para comprobarlo.',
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
        ...MODELO_DEL_REVISOR,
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
const centrales = hallazgos.filter((h) => h.severidad === 'grave' || h.tipo === 'mutacion-viva').length
log('Hallazgos: ' + hallazgos.length + ' (' + centrales + ' graves o mutaciones vivas)')

const resultado = { plan: resumenDelPlan, revision: { porRevisor, faltan, informes } }
if (faltan.length) {
  resultado.estado = 'INCOMPLETA: sin informe de ' + faltan.join(', ') + '; su parte del diff no se revisó'
}
if (a.fase === 'revisar') {
  resultado.correccion = 'No se pidió corregir (fase revisar).'
  resultado.hallazgos = hallazgos
  return resultado
}
if (!hallazgos.length) {
  resultado.correccion =
    'Sin hallazgos' + (faltan.length ? ' de los revisores que entregaron; faltan los de ' + faltan.join(', ') : ': no hay nada que corregir') + '.'
  return resultado
}

// ---- Corregir: otro workflow, con los hallazgos ya en la mano ----
const correccion = await workflow('correccion-por-tamano', {
  rama: a.rama,
  carpeta: a.carpeta,
  spec: a.spec,
  pr: a.pr,
  ronda,
  arbol: a.arbol,
  lineas: a.lineas,
  hallazgos,
  informes,
}).catch((e) => ({
  estado: 'CORRECCIÓN INCOMPLETA: ' + String((e && e.message) || e) + '. Los hallazgos están en los informes: lanza correccion-por-tamano con args.informes',
}))
const estados = [resultado.estado, correccion.estado].filter(Boolean)
Object.assign(resultado, correccion)
if (estados.length) resultado.estado = estados.join('; ')
return resultado
