// Pruebas de interacción táctil, sondeo, STOP, sesión y temperatura.
// Prueba determinista del JS de la interfaz sin Chromium ni dependencias npm.
// El servidor HTTP real y la caducidad de sesión se prueban en test_admin_web.py;
// test_admin_touch.py verifica la integración completa con Chromium, si existe.
const assert = require("node:assert/strict");
const fs = require("node:fs");
const path = require("node:path");
const vm = require("node:vm");

const elements = new Map(), timers = [], requests = [];
function element(id) {
  if (!elements.has(id)) {
    const el = {
            id, value: "", hidden: false, disabled: false, inert: false,
            textContent: "", selectionStart: 0, selectionEnd: 0,
            dataset: {}, listeners: {}, attrs: {}, step: "", min: "", max: "",
            setAttribute(name,value){this.attrs[name]=value;},
            removeAttribute(name){delete this[name];},
            replaceChildren(...items){this.children=items;},
            getContext(){return {clearRect(){},beginPath(){},moveTo(){},lineTo(){},stroke(){},fillText(){},setLineDash(){}};},
            width:700,height:200,
            addEventListener(type, f) {
      this.listeners[type] = f;
    },
            append() {}, focus() {}, select() {
      this.setSelectionRange(0, this.value.length);
    },
            setSelectionRange(a, b) {
      this.selectionStart = a;
      this.selectionEnd = b;
    },
            closest() {
      return {childNodes:[{textContent:"Parámetro"}]};
    },
            querySelector(selector) {
      return element(selector);
    },
            cloneNode() {
      return {value:"", validity:{valid:true}};
    },
        };
    elements.set(id, el);
  }
  return elements.get(id);
}
const buttons = ["calibrar", "tara", "armar", "velocidad", "guardar_carro", "guardar_tramo", "guardar_motor", "guardar_perfil", "probar_dosis", "experimentar", "agitador", "patron", "conjunto", "tornillo", "aplicar_perfil"].map(action=>{
  const el=element(action);
  el.dataset.action = action;
  return el;
});
const factor=element("factor");
factor.step = "any";
const speed=element("speed");
speed.min = "1";
speed.max = "255";
speed.value = "135";
const travel=element("travelTime");
travel.min = "1"; travel.max = "60"; travel.step = "1"; travel.value = "15";
const tabs=["general","transporte","dosificacion","pesaje","agua","temperatura"].map(id=>{
  const e=element("tab_"+id); e.dataset.tab=id; return e;
});
const panels=tabs.map(t=>{
  const e=element("panel_"+t.dataset.tab);e.dataset.systems=t.dataset.tab;return e;
});
const simulation=element("simulation");simulation.dataset.systems="general transporte dosificacion";
panels.push(simulation);
const doseInputs=["doseTarget","doseCut","doseTolerance","doseLimit","doseTail","doseSpeed","dosePrime"].map(id=>{
  const e=element(id);e.step="any";return e;
});
const document={
    getElementById:element,
    createElement:()=>element("dynamic" + elements.size),
    querySelectorAll:selector=>selector === "[data-action]"?buttons:selector === "[data-tab]"?tabs:
      selector === "[data-systems]"?panels:[factor, speed, travel,...doseInputs],
    addEventListener(){}
};
const sandbox = vm.createContext({
    document, window:{addEventListener(){}}, console,
    setTimeout(fn){
  timers.push(fn);
  return timers.length;
}, clearTimeout(){},
    async fetch(url, options){
  requests.push({url, method:options.method, data:options.body && JSON.parse(options.body)});
  if(sandbox.expired)return {ok:false, status:401, json:async()=>({error:"Sesión no válida."})};
  return {ok:true, status:200, json:async()=>({conectado:true})};
},
});
const source=fs.readFileSync(path.join(__dirname, "../dosificadora/web/static/admin.js"), "utf8");
vm.runInContext(source, sandbox);
const run=code=>vm.runInContext(code, sandbox);
const tick=()=>new Promise(resolve=>setImmediate(resolve));

(async()=>{
  run('token="test-session";last={conectado:true};render=d=>{last=d;};');
  element("tab_dosificacion").listeners.click();
  assert.equal(element("panel_dosificacion").hidden,false);
  assert.equal(element("panel_transporte").hidden,true);
  assert.equal(element("tab_dosificacion").attrs["aria-pressed"],"true");
  assert.equal(requests.length,0);
  element("factor").value = "224";
  // Abrir la confirmación sin ninguna petición de acción.
  element("calibrar").listeners.click();
  assert.equal(element("confirmPanel").hidden, false);
  assert.equal(element("dashboard").inert, true);
  assert.equal(requests.length, 0);

  // El sondeo sigue avanzando mientras la confirmación está abierta.
  await run("poll()");
  for(let i=0;i < 30;i++)await timers.shift()();
  assert.equal(requests.filter(r=>r.url.endsWith("/estado")).length, 31);
  assert.equal(requests.filter(r=>r.url.endsWith("/accion")).length, 0);
  assert.equal(element("confirmPanel").hidden, false);

  element("confirmAccept").listeners.click();
  await tick();
  assert.deepEqual(requests.at(-1).data, {accion:"calibrar", factor:224, confirmar:true});
  assert.equal(element("touchOverlay").hidden, true);
  // Doble pulsación sobre una confirmación ya cerrada no repite la orden.
  const count=requests.length;
  element("confirmAccept").listeners.click();
  assert.equal(requests.length, count);

  element("tara").listeners.click();
  element("confirmCancel").listeners.click();
  assert.equal(requests.length, count);
  assert.equal(element("dashboard").inert, false);

  // El teclado acepta decimales y signo sin enviar operación alguna.
  factor.listeners.click();
  for(const key of ["clear", "2", "2", "4", "decimal", "5", "sign"])
        run("keyDraft(" + JSON.stringify(key) + ")");
  assert.equal(element("numberDraft").value, "-224.5");
  assert.equal(factor.value, "224");
  element("numberAccept").listeners.click();
  assert.equal(factor.value, "-224.5");
  assert.equal(requests.length, count);

  speed.listeners.click();
  assert.equal(element('[data-number-key="decimal"]').disabled, true);
  assert.equal(element('[data-number-key="sign"]').disabled, true);
  run('keyDraft("clear");keyDraft("2");keyDraft("0");keyDraft("5");');
  element("numberCancel").listeners.click();
  assert.equal(speed.value, "135");

  travel.value = "25";
  element("guardar_tramo").listeners.click();
  assert.equal(element("confirmPanel").hidden, false);
  element("confirmAccept").listeners.click();
  await tick();
  assert.deepEqual(requests.at(-1).data, {accion:"guardar_tramo", tiempo_tramo_s:25, confirmar:true});

  // STOP sigue operativo y descarta la operación pendiente.
  element("armar").listeners.click();
  element("stop").listeners.click();
  await tick();
  assert.equal(element("confirmPanel").hidden, true);
  assert.deepEqual(requests.at(-1).data, {accion:"stop"});

  // El PIN permanece en su campo y los botones de borrado funcionan.
  const pin=element("pin");
  const key=k=>element("pinPad").listeners.click({target:{closest:()=>({dataset:{pinKey:k}})}});
  for(const k of ["1", "2", "3", "back", "4"])key(k);
  assert.equal(pin.value, "124");
  key("clear");
  assert.equal(pin.value, "");

  // Si el servidor invalida la sesión, se cierra la ventana sin ejecutar ARM.
  element("armar").listeners.click();
  sandbox.expired = true;
  await run("poll()");
  assert.equal(element("confirmPanel").hidden, true);
  assert.equal(element("login").hidden, false);
  assert.equal(run("token"), "");
  assert.equal(requests.filter(r=>r.data?.accion === "armar").length, 0);
  // La temperatura real incluso puede ser cero; los errores no son cero.
  run('renderTemperatura({origen:"raspberry",sensores:[{estado:"ok",temperatura_c:0,id:"28-000000000001"},{estado:"sin_actualizar",temperatura_c:25}]})');
  assert.equal(element("tempValue1").textContent, "0.0");
  assert.equal(element("tempValue2").textContent, "—");
  assert.equal(element("tempStatus2").textContent, "Lectura caducada");
  run('renderTemperatura(null)');
  assert.equal(element("tempValue1").textContent, "—");
  // Editar no energiza ni guarda; un Mega ARMADO obliga a hacer STOP.
  const viaje={conectado:true, tramo:{limite_s:15, valido:true},
    estado:{etapa:0, armado:1, banco:0, dosis:0}, peso:{tarando:0}};
  run('tramoCargado=false; renderTramo(' + JSON.stringify(viaje) + ')');
  assert.equal(element("travelTime").disabled, false);
  assert.match(element("travelHint").textContent, /PARAR TODO/);
  assert.match(run('bloqueoGuardarTramo(' + JSON.stringify(viaje) + ')'), /PARAR TODO/);
  element("travelTime").value = "24";
  element("travelTime").listeners.input();
  viaje.estado.armado = 0;
  run('renderTramo(' + JSON.stringify(viaje) + ')');
  assert.equal(element("travelTime").value, "24");
  assert.equal(run('bloqueoGuardarTramo(' + JSON.stringify(viaje) + ')'), "");
  viaje.estado.etapa = 10;
  assert.match(run('bloqueoGuardarTramo(' + JSON.stringify(viaje) + ')'), /PARAR TODO/);
  viaje.estado.etapa = 0;
  viaje.tramo = null;
  run('renderTramo(' + JSON.stringify(viaje) + ')');
  assert.equal(element("travelTime").disabled, false);
  assert.match(element("travelHint").textContent, /TRAVELCFG/);
  assert.equal(element("travelSaved").textContent, "Tiempo confirmado: —");
  // Cargar configuración real y comprobar los borradores independientes.
  sandbox.expired = false;
  run('token="motor-session"; last={conectado:true};');
  element("channel").value = "0";
  const baseMotor = {dir_tornillo:1, dir_agitador:-1, pwm:120, modo:2,
    on_ms:300, intervalo_ms:1000, pausa_ms:200, ciclos:2, retardo_ms:100,
    pasos:400, spr:200, pps:200};
  const config = {factor:225, pwm:155, invertir:0,
    motores:[baseMotor, {...baseMotor, pwm:160, dir_tornillo:-1}, baseMotor], perfiles:[1,0,0]};
  run('renderAjustes(' + JSON.stringify({conectado:true, modo:"mega", configuracion:config}) + ')');
  assert.equal(element("factor").value, "225");
  assert.equal(element("speed").value, "155");
  assert.equal(element("carInvert").value, "0");
  assert.equal(element("direction").value, "1");
  assert.equal(element("agDirection").value, "-1");
  element("speed").value = "145";
  element("carInvert").value = "1";
  element("guardar_carro").listeners.click();
  assert.equal(element("confirmPanel").hidden, false);
  element("confirmAccept").listeners.click();
  await tick();
  assert.deepEqual(requests.at(-1).data, {accion:"guardar_carro", pwm:145, invertir:1, confirmar:true});
  element("agPwm").value = "125";
  element("channel").value = "1";
  element("channel").listeners.change();
  assert.equal(element("agPwm").value, "160");
  assert.equal(element("direction").value, "-1");
  element("channel").value = "0";
  element("channel").listeners.change();
  assert.equal(element("agPwm").value, "125"); // borrador no se pierde al cambiar de sabor
  element("guardar_motor").listeners.click();
  element("confirmAccept").listeners.click();
  await tick();
  assert.deepEqual(requests.at(-1).data,
    {accion:"guardar_motor", canal:0, ...baseMotor, pwm:125, confirmar:true});
  // Recuperar los perfiles confirmados; independiente del borrador de cada sabor.
  const perfil={modo_dosis:1, objetivo_g:25, corte_g:22, tolerancia_g:1, limite_pasos:600,
    cola_pasos:100, velocidad_pps:200, previos:0, dir_tornillo:1, pwm:125, modo:0,
    dir_agitador:1, on_ms:3000, pausa_ms:500, intervalo_ms:3500};
  const d={modo:"mega", conectado:true, configuracion:config,
    perfiles_dosis:[perfil,{...perfil,corte_g:19},{...perfil,modo_dosis:0,limite_pasos:0}],
    estado:{etapa:0,armado:0,banco:0,dosis:0},peso:{tarando:0}};
  run('renderDosis(' + JSON.stringify(d) + ')');
  assert.equal(element("doseCut").value,"22");
  assert.equal(element("doseLimit").value,"3");
  assert.equal(element("doseTail").value,"0.5");
  element("doseCut").value="21";
  element("channel").value="1";
  element("channel").listeners.change();
  assert.equal(element("doseCut").value,"19");
  element("channel").value="0";
  element("channel").listeners.change();
  assert.equal(element("doseCut").value,"21");
  element("reloadDose").listeners.click();
  assert.equal(element("doseCut").value,"22");
  element("doseCut").value="21.5";
  element("guardar_perfil").listeners.click();
  assert.equal(element("confirmPanel").hidden,false);
  element("confirmAccept").listeners.click();
  assert.equal(element("guardar_perfil").dataset.feedback,"pending");
  await tick();
  assert.deepEqual(requests.at(-1).data,{accion:"guardar_perfil",canal:0,modo_dosis:1,
    objetivo_g:25,corte_g:21.5,tolerancia_g:1,limite_pasos:600,cola_pasos:100,
    velocidad_pps:200,previos:0,confirmar:true});
  assert.equal(element("guardar_perfil").dataset.feedback,"sent");
  run('pintarFeedback({conectado:true,guardado:{accion:"guardar_perfil",id:42,estado:"ok"}})');
  assert.equal(element("guardar_perfil").dataset.feedback,"ok");
  // El giro directo y el patrón aislado no envían el borrador del tornillo.
  element("revs").value = "99999";
  element("agitador").listeners.click();
  await tick();
  assert.deepEqual(requests.at(-1).data, {accion:"agitador", canal:0, sentido:-1, pwm:125, ms:2000});
  element("patron").listeners.click();
  await tick();
  assert.equal(requests.at(-1).data.accion, "patron");
  assert.equal(requests.at(-1).data.dir_agitador, -1);
  assert.equal(requests.at(-1).data.pasos, undefined);
  assert.equal(requests.at(-1).data.retardo_ms, undefined);
  element("revs").value = "2";
  element("conjunto").listeners.click();
  await tick();
  assert.equal(requests.at(-1).data.accion, "conjunto");
  assert.equal(requests.at(-1).data.retardo_ms, 100);
  run('renderPruebaAgitacion({conectado:true,act:{ag_canal:0,ag_pwm:125,ag_dir:-1},prueba_agitacion:{estado:"aceptada",canal:0,mensaje:"Mega aceptó la prueba."}})');
  assert.match(element("agSalida").textContent, /PWM 125/);
  assert.match(element("agFeedback").textContent, /Mega aceptó/);
  run('renderPruebaAgitacion({conectado:true,act:{ag_canal:-1,ag_pwm:0},prueba_agitacion:{estado:"error",canal:0,mensaje:"Mega: ERROR: TEST_PATRON_RECHAZADO"}})');
  assert.match(element("agFeedback").textContent, /TEST_PATRON_RECHAZADO/);
  // Ensayo combinado usa el borrador de los motores, no la EEPROM ni el perfil.
  element("expCopy").listeners.click();
  assert.equal(element("expCut").value,"21.5");
  element("expCut").value="20";
  element("expLimit").value="4";
  element("spr").value="400";
  element("pps").value="300";
  element("experimentar").listeners.click();
  assert.equal(element("confirmPanel").hidden,false);
  element("confirmAccept").listeners.click();
  await tick();
  const exp=requests.at(-1).data;
  assert.equal(exp.accion,"experimentar");
  assert.equal(exp.corte_g,20);
  assert.equal(exp.limite_pasos,1600);
  assert.equal(exp.cola_pasos,200);
  assert.equal(exp.velocidad_pps,300);
  assert.equal(exp.pwm,125);
  assert.equal(exp.dir_agitador,-1);
  assert.equal(exp.spr,400);
  assert.equal(exp.confirmar,true);
  const resultado={id:71,canal:0,origen:"mega",estado:"fuera_tolerancia",mensaje:"Masa final fuera de tolerancia",
    parametros:exp,masa_final:23,error_g:-2,residual_g:3,pasos:700,duracion_ms:4500,
    corte:{ganancia:20,pasos:600,ms:3000},
    muestras:[{ms:3000,fase:4,ganancia:20,instantanea:20.1,pasos:600,pwm:0,sentido:0,tornillo:1}]};
  run('last={conectado:true,exp_cap:true,experimento:'+JSON.stringify(resultado)+',historial_experimentos:['+JSON.stringify(resultado)+']}; renderExperimento(last); pintarFeedback(last);');
  assert.equal(element("expFinal").textContent,"23.000 g");
  assert.equal(element("expResidual").textContent,"3.000 g");
  assert.equal(element("expErrorMass").textContent,"-2.000 g");
  assert.equal(element("experimentar").dataset.feedback,"error");
  assert.match(decodeURIComponent(element("expDownload").href),/ganancia_filtrada_g/);
  assert.match(decodeURIComponent(element("expHistoryDownload").href),/masa_final_g/);
  element("expCut").value="19";
  element("expReuse").listeners.click();
  assert.equal(element("expCut").value,"20");
  assert.equal(element("spr").value,"400");
  // El modo por vueltas usa las vueltas editadas, sin cola.
  element("expMode").value="2";
  element("expMode").listeners.change();
  element("revs").value="1.5";
  assert.equal(run("experimentData().limite_pasos"),600);
  assert.equal(run("experimentData().cola_pasos"),0);
  assert.equal(element("expCut").disabled,true);
  console.log("OK: sondeo, confirmaciones, teclado, STOP, sesión, temperaturas, configuración y banco experimental");
})().catch(error=>{
  console.error(error);
  process.exitCode = 1;
});
