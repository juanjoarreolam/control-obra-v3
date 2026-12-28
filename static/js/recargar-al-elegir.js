// Formularios con data-recargar-al-elegir (spec #654). Lo carga templates/base.html en todas las
// páginas; lo marcan el Cuadre de los pedidos (compras/cuadre_de_los_pedidos.html), los filtros de
// Pagos (pagos/_filtros.html), el Cumplimiento semanal
// (programa/_semana_del_cumplimiento.html), el filtro de lotes (templates/_filtro_de_lotes.html, en
// las 16 pantallas que lo incluyen), Existencias (almacen/existencias.html), Programa de suministros
// (programa/suministros.html), el Reporte de costo por partida (reportes/_encabezado.html) y
// Publicar presupuesto (presupuesto/revisar.html). Un selector que solo cambia lo que la pantalla
// muestra (un filtro, una semana, un lote, «Agrupar por») envía su formulario al cambiar, como si se
// pulsara su botón: viaja lo mismo que hoy manda el botón, con los campos ocultos, a la dirección
// del formulario o a la del botón. Solo un <select> envía; una fecha, un texto, una casilla o un
// radio esperan al botón.
//
// El botón se oculta solo si todo lo que el formulario muestra son selectores: con un texto o una
// fecha se queda a la vista, para enviarlos. Al volver a la página con «Atrás», el navegador puede
// devolver el selector en lo que se eligió después: se regresa a lo que trajo la página.
//
// Los selectores pueden ser del formulario por el atributo `form` sin estar dentro: en Existencias
// (almacen/existencias.html) un solo formulario, vacío y oculto, tiene el selector y el «Ver» de
// cada renglón. Cada selector envía con el botón más cercano a él, el de su renglón, cuyo
// `formaction` regresa la página a ese renglón; viajan los selectores de todos.
//
// Cambiar un selector no borra lo capturado (ticket #659). Antes de enviar, el script anota los
// campos de los demás formularios de la página cuyo valor no es el que pintó el servidor (su
// `defaultValue`, `defaultChecked` o `defaultSelected`), también si lo cambió un botón; nunca
// los ocultos, los archivos, las contraseñas ni el token. Lo anota en `sessionStorage`: por
// pestaña y con la ruta de la página, sin la consulta. En la carga que sigue a ese envío, y solo en
// ella, vuelve a poner cada valor en el campo del mismo nombre (en casillas y radios, nombre y
// valor; sin nombre, el del mismo id; si dos formularios repiten el nombre, en el del mismo lugar)
// y avisa con `input` y `change`, para que los scripts de la pantalla rehagan lo suyo. Lo que la
// página nueva no muestra se queda anotado mientras sigan los cambios de selector, también tras un
// rechazo (abajo); cualquier otra carga lo olvida: al guardar, al salir de la pantalla, al
// recargarla, al volver con «Atrás».
//
// Una captura que volvió con su error (ticket #700) trae lo que se mandó, no lo guardado: su
// formulario lleva data-trae-lo-mandado, y de él se anota todo, cambiado o no, como lo que la
// persona cambió a mano (sin los ocultos, los archivos, las contraseñas ni el token). La página que
// llega tras el cambio ya no lleva la marca, y ahí vale la regla de arriba. La pone la pantalla solo
// cuando pinta el error (programa/en_masa.html, «Programar en varios lotes»; presupuesto/revisar.html,
// el formulario de publicar tras un rechazo, ticket #701; pagos/gastos_indirectos.html, la captura
// del gasto indirecto, que la pide a templates/_formulario.html con `trae_lo_mandado`).
//
// Lo conservado sigue tras un rechazo (ticket #741): la carga que trae una captura con la marca y
// llega por un envío no olvida lo anotado, ni lo pone, porque la página ya trae lo que se mandó. El
// siguiente cambio de selector anota encima todo lo de esa captura: lo que el último envío llevó
// gana, y lo que no llevó (lo que esa página no muestra) sigue del envío anterior, tras cualquier
// número de rechazos. La que trae la marca por recargar o por «Atrás» olvida, como cualquier otra.
//
// Un formulario con data-no-recordar se queda fuera y llega como lo pinta el servidor: las casillas
// de compras/_pedido_elegido.html, porque son del pedido que la página muestra y la página nueva
// puede mostrar otro, y la búsqueda por folio de compras/facturas.html, porque lo escrito sin
// buscar no es lo que la lista trae.
//
// Un formulario con data-preguntar-al-elegir (ticket #661; presupuesto/partidas.html) no recuerda:
// con cambios sin guardar en los demás formularios, su selector pregunta antes en la emergente
// cuyo id lleva la marca (sección del final).
//
// Es mejora progresiva: sin JavaScript el botón se ve y hace lo mismo. Una pantalla nueva sigue la
// regla con solo marcar su formulario, y su captura con un error, con solo marcarla con
// data-trae-lo-mandado (DESIGN.md, «Selectores que recargan»).
//
// Al recargar, el foco regresa al selector que envió, sin mover la página: con el teclado, cada
// flecha avanza una opción.
//
// Una liga con data-conserva-lo-capturado, dentro de un formulario, lleva a otra pantalla que
// regresa a esta («Dar de alta otro proveedor», compras/_encabezado_de_cotizacion.html). Al pulsarla
// se anota todo lo capturado en ese formulario, cambiado o no, con las mismas excepciones de
// arriba, y al regresar se pone como si lo hubiera pintado el servidor, antes de que los scripts de
// la pantalla lo lean: sin avisar con `input` ni `change`, que convertirían otra vez un precio al
// reponer su unidad. Lo que la dirección de regreso cambia (el proveedor nuevo) gana. Sirve para un
// solo regreso: pasar por otra pantalla, recargar o «Atrás» lo olvidan.
//
// Archivo estático y sin nada en línea: lo exige la CSP (config/settings.py).
(function () {
  "use strict";

  var formularios = document.querySelectorAll("form[data-recargar-al-elegir]");

  // Los campos del formulario, también los que son suyos por el atributo `form`.
  function campos(formulario) {
    return Array.prototype.slice.call(formulario.elements);
  }

  function esBoton(campo) {
    return ["submit", "image", "button", "reset"].indexOf(campo.type) !== -1;
  }

  // Lo que el formulario muestra para capturar o elegir: ni los campos ocultos ni los botones.
  function controles(formulario) {
    return campos(formulario).filter(function (campo) {
      if (campo.tagName === "SELECT" || campo.tagName === "TEXTAREA") {
        return true;
      }
      return campo.tagName === "INPUT" && campo.type !== "hidden" && !esBoton(campo);
    });
  }

  function soloSelectores(formulario) {
    var suyos = controles(formulario);
    return suyos.length > 0 && suyos.every(function (campo) {
      return campo.tagName === "SELECT";
    });
  }

  // El botón con que se envía hoy: el primero que envía el formulario.
  function suBoton(formulario) {
    return campos(formulario).filter(function (campo) {
      return campo.type === "submit" || campo.type === "image";
    })[0] || null;
  }

  // El botón con que se envía el selector: el del formulario más cercano a él (el de su renglón,
  // en Existencias); si no hay ninguno alrededor, el primero.
  function botonDe(formulario, selector) {
    for (var lugar = selector.parentElement; lugar; lugar = lugar.parentElement) {
      var alrededor = Array.prototype.filter.call(
        lugar.querySelectorAll("button, input"),
        function (campo) {
          return campo.form === formulario && (campo.type === "submit" || campo.type === "image");
        }
      );
      if (alrededor.length) {
        return alrededor[0];
      }
    }
    return suBoton(formulario);
  }

  // Envía el formulario de `selector` como si se pulsara `boton`; sin él, como con Enter.
  function someter(formulario, boton, selector) {
    anotarElFoco(selector);
    if (boton) {
      formulario.requestSubmit(boton);
    } else {
      formulario.requestSubmit();
    }
  }

  // Al cambiar cada selector del formulario, `alElegir` recibe el botón con que se envía y el
  // selector. Ese botón se oculta si todo lo que el formulario muestra son selectores.
  function cablear(formulario, alElegir) {
    var ocultar = soloSelectores(formulario);
    controles(formulario).forEach(function (campo) {
      if (campo.tagName !== "SELECT") {
        return;
      }
      var boton = botonDe(formulario, campo);
      if (boton && ocultar) {
        boton.hidden = true;
      }
      campo.addEventListener("change", function () {
        alElegir(boton, campo);
      });
    });
  }

  formularios.forEach(function (formulario) {
    cablear(formulario, function (boton, selector) {
      anotar(formulario);
      someter(formulario, boton, selector);
    });
  });

  // Con la caché de atrás y adelante o sin ella: al cargar, el navegador ya restauró lo que se
  // había elegido después; reset() regresa cada campo al valor con que lo pintó el servidor.
  window.addEventListener("pageshow", function () {
    formularios.forEach(function (formulario) {
      formulario.reset();
    });
  });

  // ───────────── Lo capturado en los demás formularios (ticket #659) ─────────────

  var LLAVE = "recargar-al-elegir";
  // Lo que nunca se recuerda: lo oculto (también el token del formulario, que `{% csrf_token %}`
  // pinta como campo oculto), los archivos, las contraseñas y los botones.
  var NUNCA = ["hidden", "file", "password", "submit", "image", "button", "reset"];

  // Lo anotado para esta ruta: {ruta, pendiente, campos}, con `pendiente` mientras el envío del
  // script no llega. Sin almacenamiento (el navegador lo bloquea o está lleno), nada se recuerda.
  function leer() {
    try {
      var anotado = JSON.parse(window.sessionStorage.getItem(LLAVE));
      return anotado && anotado.ruta === location.pathname ? anotado : null;
    } catch (error) {
      return null;
    }
  }

  function guardar(campos, pendiente) {
    try {
      window.sessionStorage.setItem(
        LLAVE,
        JSON.stringify({ ruta: location.pathname, pendiente: pendiente, campos: campos })
      );
    } catch (error) {
      // Sin almacenamiento: la recarga llega como sin JavaScript.
    }
  }

  function olvidar() {
    try {
      window.sessionStorage.removeItem(LLAVE);
    } catch (error) {
      // Sin almacenamiento no hay nada que olvidar.
    }
  }

  function marcable(campo) {
    return campo.type === "checkbox" || campo.type === "radio";
  }

  // Lo que la persona escribe o elige. Tampoco el selector de un formulario marcado: cambiarlo
  // envía el suyo.
  function recordable(campo) {
    if (campo.tagName === "SELECT") {
      return !campo.form.hasAttribute("data-recargar-al-elegir");
    }
    return (
      campo.tagName === "TEXTAREA" ||
      (campo.tagName === "INPUT" && NUNCA.indexOf(campo.type) === -1)
    );
  }

  // Los campos que se pueden recordar, de los formularios sin data-no-recordar, cada uno con su
  // llave: su nombre (o, sin él, su id); en cuál de los formularios que traen ese nombre está (el
  // primero es el 0), por si dos lo repiten; y en casillas y radios su valor, en los demás cuál de
  // los de ese nombre es en su formulario.
  function recordables() {
    var antes = {}; // nombre → cuántos formularios anteriores lo traen
    var hallados = [];
    Array.prototype.forEach.call(document.forms, function (formulario) {
      if (formulario.hasAttribute("data-no-recordar")) {
        return;
      }
      var enEste = {}; // nombre → cuántos campos no marcables de ese nombre van en este
      campos(formulario)
        .filter(recordable)
        .forEach(function (campo) {
          var nombre = campo.name || (campo.id && "#" + campo.id);
          if (!nombre) {
            return;
          }
          if (!Object.prototype.hasOwnProperty.call(enEste, nombre)) {
            enEste[nombre] = 0;
          }
          var cual = marcable(campo) ? campo.value : enEste[nombre]++;
          hallados.push({
            campo: campo,
            llave: JSON.stringify([nombre, antes[nombre] || 0, cual]),
          });
        });
      Object.keys(enEste).forEach(function (nombre) {
        antes[nombre] = (antes[nombre] || 0) + 1;
      });
    });
    return hallados;
  }

  // Las opciones elegidas de un selector, ahora o de origen. De origen, el de una sola opción a la
  // vista está en la última que trae `selected` o, sin ninguna, en la primera que se puede elegir.
  function elegidas(selector, deOrigen) {
    var opciones = Array.prototype.slice.call(selector.options);
    var suyas = opciones.filter(function (opcion) {
      return deOrigen ? opcion.defaultSelected : opcion.selected;
    });
    if (deOrigen && !selector.multiple && selector.size <= 1) {
      var primera = opciones.filter(function (opcion) {
        return !opcion.disabled;
      })[0];
      suyas = suyas.length ? suyas.slice(-1) : primera ? [primera] : [];
    }
    return suyas.map(function (opcion) {
      return opcion.value;
    });
  }

  // Lo que dice el campo ahora o, con `deOrigen`, lo que pintó el servidor.
  function valor(campo, deOrigen) {
    if (marcable(campo)) {
      return deOrigen ? campo.defaultChecked : campo.checked;
    }
    if (campo.tagName === "SELECT") {
      return elegidas(campo, deOrigen);
    }
    return deOrigen ? campo.defaultValue : campo.value;
  }

  // Contra su valor de origen, no contra eventos: cuenta lo que cambió un botón («Marcar los 3
  // lotes»), y lo que se tocó y volvió a como llegó cuenta como no tocado.
  function cambiado(campo) {
    return JSON.stringify(valor(campo, false)) !== JSON.stringify(valor(campo, true));
  }

  function poner(campo, recordado) {
    if (marcable(campo)) {
      campo.checked = recordado;
    } else if (campo.tagName !== "SELECT") {
      campo.value = recordado;
    } else if (campo.multiple) {
      Array.prototype.forEach.call(campo.options, function (opcion) {
        opcion.selected = recordado.indexOf(opcion.value) !== -1;
      });
    } else if (
      Array.prototype.some.call(campo.options, function (opcion) {
        return opcion.value === recordado[0];
      })
    ) {
      campo.value = recordado[0];
    }
  }

  // La captura que volvió con su error (ticket #700): su formulario lleva la marca y lo que trae
  // es lo que se mandó, no lo guardado. La marca se lee al anotar y no se guarda: la página que
  // llega tras el cambio no la trae, y ahí lo conservado cuenta como cambiado contra lo que pinta.
  function traeLoMandado(campo) {
    return campo.form.hasAttribute("data-trae-lo-mandado");
  }

  // Antes de que el script envíe `enviado`: lo cambiado en los demás formularios (en la captura
  // que volvió con su error, todo lo suyo, cambiado o no), sobre lo que ya traía la cadena de
  // cambios. Lo que la página no muestra se queda como estaba.
  function anotar(enviado) {
    var anterior = leer();
    var anotados = anterior ? anterior.campos : {};
    recordables().forEach(function (hallado) {
      if (hallado.campo.form === enviado) {
        return;
      }
      if (traeLoMandado(hallado.campo) || cambiado(hallado.campo)) {
        anotados[hallado.llave] = valor(hallado.campo, false);
      } else {
        delete anotados[hallado.llave];
      }
    });
    guardar(anotados, true);
  }

  function tipoDeCarga() {
    var carga = window.performance.getEntriesByType("navigation")[0];
    return carga ? carga.type : "navigate";
  }

  // Esta carga: si es la que sigue a un envío del script, lo anotado se pone (abajo) y se queda
  // para el siguiente cambio de selector. Si trae una captura que volvió con su error y llega por
  // un envío (ticket #741), lo anotado se queda y no se pone: la página ya trae lo que se mandó, y
  // el siguiente cambio de selector anota encima todo lo de esa captura. Cualquier otra carga lo
  // olvida, también la que trae la captura con su error por recargar o por «Atrás».
  var porPoner = null;
  var anotado = leer();
  var porUnEnvio = tipoDeCarga() === "navigate";
  // Lo anotado que llega con la captura que volvió con su error sigue como estaba, para el
  // siguiente cambio de selector.
  var traeLoMandadoPorUnEnvio =
    porUnEnvio && !!document.querySelector("form[data-trae-lo-mandado]");
  if (anotado && anotado.pendiente && porUnEnvio) {
    porPoner = anotado.campos;
    guardar(anotado.campos, false);
  } else if (!(anotado && traeLoMandadoPorUnEnvio)) {
    olvidar();
  }

  // Después de que los formularios marcados regresan a lo que trae la página (arriba) y cuando
  // los scripts de la pantalla ya escuchan. Primero se pone todo y luego se avisa; un radio que
  // queda sin marcar no avisa, como no avisa el navegador.
  window.addEventListener("pageshow", function (evento) {
    var recordados = porPoner;
    porPoner = null;
    if (!recordados || evento.persisted) {
      return;
    }
    var puestos = recordables().filter(function (hallado) {
      if (!Object.prototype.hasOwnProperty.call(recordados, hallado.llave)) {
        return false;
      }
      var antes = JSON.stringify(valor(hallado.campo, false));
      poner(hallado.campo, recordados[hallado.llave]);
      return JSON.stringify(valor(hallado.campo, false)) !== antes;
    });
    puestos.forEach(function (hallado) {
      if (hallado.campo.type === "radio" && !hallado.campo.checked) {
        return;
      }
      ["input", "change"].forEach(function (tipo) {
        hallado.campo.dispatchEvent(new Event(tipo, { bubbles: true }));
      });
    });
  });

  // ───────────── Lo capturado, al salir por una liga que regresa ─────────────

  var LLAVE_DE_LA_SALIDA = "recargar-al-elegir:salida";

  // Lo anotado al salir: {ruta, consulta, por, paso, campos}. `por` es la ruta de la pantalla a la
  // que lleva la liga, y `paso`, que ya se cargó: sin pasar por ella no hay regreso.
  function leerLaSalida() {
    try {
      return JSON.parse(window.sessionStorage.getItem(LLAVE_DE_LA_SALIDA));
    } catch (error) {
      return null;
    }
  }

  function guardarLaSalida(salida) {
    try {
      if (salida) {
        window.sessionStorage.setItem(LLAVE_DE_LA_SALIDA, JSON.stringify(salida));
      } else {
        window.sessionStorage.removeItem(LLAVE_DE_LA_SALIDA);
      }
    } catch (error) {
      // Sin almacenamiento: el regreso llega como sin JavaScript.
    }
  }

  document.addEventListener("click", function (evento) {
    var liga = evento.target.closest && evento.target.closest("a[data-conserva-lo-capturado]");
    var formulario = liga && liga.closest("form");
    if (!formulario || evento.ctrlKey || evento.metaKey || evento.shiftKey) {
      return; // con esas teclas abre en otra pestaña, y esta se queda
    }
    var campos = {};
    recordables().forEach(function (hallado) {
      if (hallado.campo.form === formulario) {
        campos[hallado.llave] = valor(hallado.campo, false);
      }
    });
    guardarLaSalida({
      ruta: location.pathname,
      consulta: location.search,
      por: liga.pathname,
      paso: false,
      campos: campos,
    });
  });

  function reponerLaSalida(salida) {
    var antes = new URLSearchParams(salida.consulta);
    var ahora = new URLSearchParams(location.search);
    recordables().forEach(function (hallado) {
      var campo = hallado.campo;
      if (
        !Object.prototype.hasOwnProperty.call(salida.campos, hallado.llave) ||
        (ahora.has(campo.name) && ahora.get(campo.name) !== antes.get(campo.name))
      ) {
        return;
      }
      poner(campo, salida.campos[hallado.llave]);
      // Lo que la persona cambió queda a la vista, aunque su captura llegue plegada.
      var plegable = cambiado(campo) && campo.closest("details");
      if (plegable) {
        plegable.open = true;
      }
    });
  }

  (function alLlegar() {
    var salida = leerLaSalida();
    if (!salida) {
      return;
    }
    if (location.pathname === salida.por) {
      salida.paso = true;
      guardarLaSalida(salida);
      return;
    }
    guardarLaSalida(null);
    if (salida.paso && salida.ruta === location.pathname && porUnEnvio) {
      reponerLaSalida(salida);
    }
  })();

  // La página que vuelve de la caché de atrás y adelante ya trae lo suyo.
  window.addEventListener("pageshow", function (evento) {
    if (evento.persisted) {
      guardarLaSalida(null);
    }
  });

  // ───────────── El foco, de regreso en el selector que envió ─────────────

  var LLAVE_DEL_FOCO = "recargar-al-elegir:foco";

  function anotarElFoco(selector) {
    try {
      window.sessionStorage.setItem(
        LLAVE_DEL_FOCO,
        JSON.stringify({ id: selector.id, nombre: selector.name })
      );
    } catch (error) {
      // Sin almacenamiento, el foco se queda al inicio de la página.
    }
  }

  // Lo anotado sirve para una sola carga, la que sigue al envío: recargar o «Atrás» lo olvidan.
  (function devolverElFoco() {
    var enviado = null;
    try {
      enviado = JSON.parse(window.sessionStorage.getItem(LLAVE_DEL_FOCO));
      window.sessionStorage.removeItem(LLAVE_DEL_FOCO);
    } catch (error) {
      return;
    }
    if (!enviado || !porUnEnvio) {
      return;
    }
    var selector = Array.prototype.filter.call(
      document.querySelectorAll("select"),
      function (campo) {
        return campo.id === enviado.id && campo.name === enviado.nombre;
      }
    )[0];
    if (selector) {
      selector.focus({ preventScroll: true });
    }
  })();

  // ───────────── Los selectores que preguntan antes (ticket #661) ─────────────
  //
  // Formularios con data-preguntar-al-elegir="<id de una emergente>" (presupuesto/partidas.html,
  // el «Lote»): lo que la página muestra en otra opción es otro árbol, y lo no guardado no se
  // puede llevar. Su selector no recuerda nada: se envía al cambiar, como los de arriba y con su
  // botón oculto, salvo que haya cambios sin guardar en los demás formularios de la página (la
  // misma comparación contra el valor de origen, `cambiado`). Entonces abre la emergente: su
  // botón [data-confirmar] envía; cerrarla de otro modo («Volver», Esc, fuera de ella) regresa
  // el selector a lo que trae la página, y nada se pierde. No anota: envía con `someter()`.

  document.querySelectorAll("form[data-preguntar-al-elegir]").forEach(function (formulario) {
    var emergente = document.getElementById(formulario.getAttribute("data-preguntar-al-elegir"));
    var confirmar = emergente && emergente.querySelector("[data-confirmar]");
    var puedePreguntar = Boolean(confirmar && typeof emergente.showPopover === "function");
    var porEnviar = null; // Lo que se envía si la emergente lo confirma: {boton, selector}.

    // Lo cambiado y sin guardar en los demás formularios; su propio selector no cuenta.
    function sinGuardar() {
      return recordables().some(function (hallado) {
        return hallado.campo.form !== formulario && cambiado(hallado.campo);
      });
    }

    cablear(formulario, function (boton, selector) {
      if (puedePreguntar && sinGuardar()) {
        porEnviar = { boton: boton, selector: selector };
        emergente.showPopover();
      } else {
        someter(formulario, boton, selector);
      }
    });

    // Como arriba, con «Atrás»: el selector regresa a lo que trae la página y la emergente que se
    // dejó abierta al enviar se cierra.
    window.addEventListener("pageshow", function () {
      formulario.reset();
      if (puedePreguntar && emergente.matches(":popover-open")) {
        emergente.hidePopover();
      }
    });

    if (!puedePreguntar) {
      return;
    }
    confirmar.addEventListener("click", function () {
      // La emergente se queda abierta mientras llega la página nueva: si la carga se detiene, sigue
      // ahí y cerrarla regresa el selector, como antes de confirmar.
      someter(formulario, porEnviar.boton, porEnviar.selector);
    });
    // Cerrarla de cualquier modo regresa el selector: también tras un envío que no llegó (la carga
    // se detuvo, o la página volvió de la caché de atrás y adelante).
    emergente.addEventListener("toggle", function (evento) {
      if (evento.newState === "closed") {
        porEnviar = null;
        formulario.reset();
      }
    });
  });
})();
