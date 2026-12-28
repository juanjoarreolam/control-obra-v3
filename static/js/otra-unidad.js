// La ventana «Otra unidad…» de las capturas: buscar la unidad en el catálogo mientras se escribe
// y darla de alta sin salir de la pantalla ni perder lo escrito.
//
// Cada selector de unidad va en un [data-selector-de-unidad="<pk del insumo>"]
// (almacen/_selector_de_unidad.html) con su enlace a[data-otra-unidad]: data-catalogo,
// data-equivalencia y data-alta son las rutas JSON del almacén (almacen/views_unidades.py);
// data-descripcion y data-de-opus, el insumo. La página trae una sola ventana,
// dialog[data-ventana-de-unidad] (almacen/_ventana_de_unidad.html), con su formulario y su CSRF:
//
//   [data-ventana-insumo]     el insumo
//   [data-ventana-nombre]     el nombre: busca en el catálogo mientras se escribe
//   [data-ventana-catalogo]   lo encontrado, un [data-nombre] por nombre: si el insumo ya tiene
//                             la unidad, con su equivalencia y «Elegir»; si no, tocarlo lo usa
//   [data-ventana-sentido]    cómo se escribe la equivalencia: «1 <nueva> en <Opus>» o, al revés
//                             (al_reves), «1 <Opus> en <nueva>»
//   [data-ventana-nueva]      el nombre de la nueva en el sentido; [data-ventana-opus], la de Opus
//   [data-ventana-de], [data-ventana-en]   la equivalencia que se escribe: «1 <de> equivale a
//                             (en <en>)»
//   [data-ventana-factor]     cuánto de <en> es una de <de>
//   [data-ventana-lectura]    la equivalencia leída al revés ([data-ventana-otra-lectura]): la
//                             calcula el servidor mientras se escribe
//   [data-ventana-aviso]      el error; que ya existe, con «Elegirla»; o los parecidos
//                             [data-ventana-parecidos], con [data-ventana-de-todos-modos]
//   [data-ventana-agregar]    da de alta
//   [data-ventana-cancelar]   cierra sin cambiar nada (también Esc), ni con un alta en camino: si
//                             el servidor la guarda, el insumo ya tiene la unidad, sin elegirla
//
// Si el selector va en una emergente ([popover]), la ventana se abre dentro de ella: un popover se
// cierra al abrir encima un <dialog> modal que no lleva dentro, o al tocar fuera de él. Así la
// emergente sigue abierta con lo escrito.
//
// Al dar de alta (o elegir una que el insumo ya tiene) agrega la opción a todos los selectores
// de ese insumo en la página, la elige solo en el de origen y avisa con un «change»: la
// conversión de lo escrito y de sus cifras la pide static/js/capturas.js (en «Editar cantidades»
// de la requisición, static/js/unidad-al-editar.js; en la salida por partida y lote,
// static/js/salida-por-concepto.js). Nada más del formulario cambia. No convierte ni redondea:
// eso solo lo hace el servidor.
//
// Mejora progresiva: sin JavaScript, o sin <dialog>, el enlace lleva a la página de unidades y
// de ahí regresa a la captura.
//
// Archivo estático y sin nada en línea: lo exige la CSP (config/settings.py).
(function () {
  "use strict";

  var ventana = document.querySelector("dialog[data-ventana-de-unidad]");
  if (!ventana || typeof ventana.showModal !== "function") {
    return;
  }
  var casa = ventana.parentNode; // donde la puso la página
  var formulario = ventana.querySelector("form");
  var nombre = ventana.querySelector("[data-ventana-nombre]");
  var factor = ventana.querySelector("[data-ventana-factor]");
  var catalogo = ventana.querySelector("[data-ventana-catalogo]");
  var aviso = ventana.querySelector("[data-ventana-aviso]");
  var lectura = ventana.querySelector("[data-ventana-lectura]");
  var agregar = ventana.querySelector("[data-ventana-agregar]");
  var abierta = null; // { enlace, pk, selector }: desde dónde se abrió; cerrada, null
  var busqueda = 0; // la última búsqueda: una respuesta vieja no pisa a la nueva
  var leida = 0; // la última lectura de la equivalencia, igual
  var espera = null;
  var esperaDeLectura = null;

  function boton(texto, alTocar, clase) {
    var elemento = document.createElement("button");
    elemento.type = "button";
    elemento.className = clase || "boton boton--secundario";
    elemento.textContent = texto;
    elemento.addEventListener("click", alTocar);
    return elemento;
  }

  function limpiarAviso() {
    aviso.textContent = "";
    aviso.hidden = true;
  }

  function avisar(texto) {
    limpiarAviso();
    var parrafo = document.createElement("p");
    parrafo.textContent = texto;
    aviso.appendChild(parrafo);
    aviso.hidden = false;
  }

  function escrito() {
    return nombre.value.trim();
  }

  function alReves() {
    var elegido = ventana.querySelector("[data-ventana-sentido]:checked");
    return elegido !== null && elegido.value === "al_reves";
  }

  function nombrar() {
    var laNueva = escrito() || "unidad";
    var deOpus = abierta ? abierta.enlace.dataset.deOpus : "";
    var nombres = {
      "[data-ventana-nueva]": laNueva,
      "[data-ventana-opus]": deOpus,
      "[data-ventana-de]": alReves() ? deOpus : laNueva,
      "[data-ventana-en]": alReves() ? laNueva : deOpus,
    };
    Object.keys(nombres).forEach(function (marca) {
      ventana.querySelectorAll(marca).forEach(function (elemento) {
        elemento.textContent = nombres[marca];
      });
    });
  }

  // La equivalencia leída al revés, como la calcula el servidor; sin lectura, se oculta.
  function leer() {
    var esta = (leida += 1);
    lectura.hidden = true;
    if (!abierta || escrito() === "" || factor.value.trim() === "") {
      return;
    }
    var direccion = new URL(abierta.enlace.dataset.equivalencia, window.location.href);
    direccion.searchParams.set("nombre", escrito());
    direccion.searchParams.set("factor", factor.value.trim());
    direccion.searchParams.set("sentido", alReves() ? "al_reves" : "");
    fetch(direccion, { credentials: "same-origin", headers: { Accept: "application/json" } })
      .then(function (respuesta) {
        if (!respuesta.ok) {
          throw new Error(String(respuesta.status));
        }
        return respuesta.json();
      })
      .then(function (datos) {
        if (esta === leida && datos.lectura) {
          lectura.querySelector("[data-ventana-otra-lectura]").textContent = datos.lectura;
          lectura.hidden = false;
        }
      })
      .catch(function () {
        // Sin la lectura aún se puede agregar.
      });
  }

  function leerAlRato() {
    lectura.hidden = true;
    window.clearTimeout(esperaDeLectura);
    esperaDeLectura = window.setTimeout(leer, 200);
  }

  function abrir(enlace) {
    var contenedor = enlace.closest("[data-selector-de-unidad]");
    abierta = {
      enlace: enlace,
      pk: contenedor.dataset.selectorDeUnidad,
      selector: contenedor.querySelector("select"),
    };
    // Desde una emergente, dentro de ella (fuera de su formulario); si no, en su lugar.
    var lugar = enlace.closest("[popover]") || casa;
    if (ventana.parentNode !== lugar) {
      lugar.appendChild(ventana);
    }
    formulario.reset();
    agregar.disabled = false; // un alta que se canceló en camino la dejó apagada
    busqueda += 1;
    leida += 1;
    catalogo.textContent = "";
    catalogo.hidden = true;
    lectura.hidden = true;
    limpiarAviso();
    nombrar();
    ventana.querySelector("[data-ventana-insumo]").textContent = enlace.dataset.descripcion;
    ventana.showModal();
    nombre.focus();
  }

  // La opción en todos los selectores del insumo; elegida solo en el de origen.
  function elegir(opcion) {
    var origen = abierta.selector;
    var selectores = document.querySelectorAll(
      '[data-selector-de-unidad="' + abierta.pk + '"] select'
    );
    selectores.forEach(function (selector) {
      var ya = Array.prototype.some.call(selector.options, function (o) {
        return o.value === opcion.valor;
      });
      if (!ya) {
        selector.add(new Option(opcion.etiqueta, opcion.valor));
      }
    });
    ventana.close();
    origen.value = opcion.valor;
    origen.dispatchEvent(new Event("change", { bubbles: true }));
    origen.focus();
  }

  function usar(texto) {
    nombre.value = texto;
    nombrar();
    limpiarAviso();
    buscar();
    leerAlRato();
    factor.focus();
  }

  function mostrarCatalogo(encontrados) {
    catalogo.textContent = "";
    encontrados.forEach(function (encontrado) {
      var renglon = document.createElement("li");
      renglon.dataset.nombre = encontrado.nombre;
      var tiene = encontrado.ya_la_tiene;
      if (tiene) {
        var cual = document.createElement("span");
        cual.textContent = "Ya la tiene: " + tiene.etiqueta;
        renglon.appendChild(cual);
        renglon.appendChild(
          boton("Elegir", function () {
            elegir(tiene);
          })
        );
      } else {
        renglon.appendChild(
          boton(
            encontrado.nombre,
            function () {
              usar(encontrado.nombre);
            },
            "ventana-de-unidad__usar"
          )
        );
      }
      catalogo.appendChild(renglon);
    });
    catalogo.hidden = encontrados.length === 0;
  }

  function buscar() {
    var esta = (busqueda += 1);
    var texto = escrito();
    if (!abierta || texto === "") {
      catalogo.textContent = "";
      catalogo.hidden = true;
      return;
    }
    var direccion = new URL(abierta.enlace.dataset.catalogo, window.location.href);
    direccion.searchParams.set("q", texto);
    fetch(direccion, { credentials: "same-origin", headers: { Accept: "application/json" } })
      .then(function (respuesta) {
        if (!respuesta.ok) {
          throw new Error(String(respuesta.status));
        }
        return respuesta.json();
      })
      .then(function (datos) {
        if (esta === busqueda) {
          mostrarCatalogo(datos.unidades);
        }
      })
      .catch(function () {
        if (esta === busqueda) {
          catalogo.hidden = true; // Sin catálogo aún se puede agregar.
        }
      });
  }

  function yaExiste(datos) {
    avisar(datos.mensaje);
    aviso.appendChild(
      boton("Elegirla", function () {
        elegir(datos.ya_existe);
      })
    );
  }

  function parecidos(nombres) {
    avisar("«" + escrito() + "» es nuevo en el catálogo y se parece a:");
    var lista = document.createElement("ul");
    lista.className = "ventana-de-unidad__parecidos";
    lista.dataset.ventanaParecidos = "";
    nombres.forEach(function (parecido) {
      var renglon = document.createElement("li");
      renglon.dataset.nombre = parecido;
      renglon.appendChild(
        boton(
          parecido,
          function () {
            usar(parecido);
          },
          "ventana-de-unidad__usar"
        )
      );
      lista.appendChild(renglon);
    });
    var deTodosModos = boton("Agregar «" + escrito() + "» de todos modos", function () {
      darDeAlta(true);
    });
    deTodosModos.dataset.ventanaDeTodosModos = "";
    aviso.appendChild(lista);
    aviso.appendChild(deTodosModos);
  }

  function darDeAlta(confirmado) {
    if (!abierta) {
      return;
    }
    var pedida = abierta; // cancelada, o abierta otra vez, la respuesta ya no es de esta ventana
    var datos = new FormData(formulario);
    if (confirmado) {
      datos.set("confirmar", "1");
    }
    agregar.disabled = true;
    fetch(abierta.enlace.dataset.alta, {
      method: "POST",
      body: datos,
      credentials: "same-origin",
      headers: { Accept: "application/json" },
    })
      .then(function (respuesta) {
        return respuesta
          .json()
          .catch(function () {
            return {};
          })
          .then(function (cuerpo) {
            return { estado: respuesta.status, cuerpo: cuerpo };
          });
      })
      .then(function (r) {
        if (abierta !== pedida) {
          return;
        }
        if (r.cuerpo.unidad) {
          elegir(r.cuerpo.unidad);
        } else if (r.cuerpo.ya_existe) {
          yaExiste(r.cuerpo);
        } else if (r.cuerpo.parecidos) {
          parecidos(r.cuerpo.parecidos);
        } else if (r.cuerpo.error) {
          avisar(r.cuerpo.error);
        } else if (r.estado === 403) {
          avisar("No puedes dar de alta unidades en esta obra.");
        } else {
          avisar("No se pudo dar de alta la unidad. Intenta de nuevo.");
        }
      })
      .catch(function () {
        if (abierta === pedida) {
          avisar("No se pudo dar de alta la unidad. Revisa la conexión e intenta de nuevo.");
        }
      })
      .finally(function () {
        if (abierta === pedida) {
          agregar.disabled = false;
        }
      });
  }

  // Desde el documento: también los enlaces que llegan después (la edición de la requisición
  // que static/js/editar-cantidades.js abre sin recargar).
  document.addEventListener("click", function (evento) {
    var enlace = evento.target.closest && evento.target.closest("a[data-otra-unidad]");
    if (!enlace) {
      return;
    }
    if (evento.ctrlKey || evento.metaKey || evento.shiftKey || evento.button !== 0) {
      return; // En otra pestaña, la página de unidades.
    }
    evento.preventDefault();
    abrir(enlace);
  });

  nombre.addEventListener("input", function () {
    nombrar();
    limpiarAviso();
    window.clearTimeout(espera);
    espera = window.setTimeout(buscar, 200);
    leerAlRato();
  });

  factor.addEventListener("input", function () {
    limpiarAviso();
    leerAlRato();
  });

  ventana.querySelectorAll("[data-ventana-sentido]").forEach(function (sentido) {
    sentido.addEventListener("change", function () {
      nombrar();
      limpiarAviso();
      leerAlRato();
    });
  });

  formulario.addEventListener("submit", function (evento) {
    evento.preventDefault();
    darDeAlta(false);
  });

  ventana.querySelector("[data-ventana-cancelar]").addEventListener("click", function () {
    ventana.close();
  });

  ventana.addEventListener("close", function () {
    window.clearTimeout(espera);
    window.clearTimeout(esperaDeLectura);
    busqueda += 1;
    leida += 1;
    abierta = null;
  });
})();
