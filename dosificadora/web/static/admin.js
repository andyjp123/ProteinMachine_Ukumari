"use strict";
const $ = id => document.getElementById(id);
const names = ["Chocolate", "Vainilla", "Fresa"], axes = ["X", "Y", "Z"];
const stations = ["Entrega", "Fresa", "Vainilla", "Chocolate", "Agua"];
const sensorNames = {vaso:"Vaso", hx:"HX711", ir1:"IR 1", ir2:"IR 2", ir3:"IR 3", ir4:"IR 4", ir5:"IR 5"};
const stage = ["Reposo", "Agua", "Viaje a polvo", "Dosificación", "Viaje a entrega", "Recoger", "Retorno", "Transporte manual", "Agua manual", "Dosis manual", "Fallo"];
let token = "", last = null, timer = null, running = 0, history = [], seenEvents = "";
let loginPending = false, touch = null;
let configCache = null, loadedChannel = null, agError = "", tramoCargado = false;
const agActions = ["agitador", "patron", "conjunto"];
const agFields = ["agDirection", "agPwm", "agMode", "duration", "agInterval", "agPause", "agCycles"];
const draftsMotor = new Map();
const draftsDose = new Map();
let doseCache = [null, null, null], loadedDose = null, loadedDoseSpr = null, activeTab = "general", feedbackAction = null;
const expFields = ["expMode", "expTarget", "expCut", "expTolerance", "expLimit", "expTail", "expPrime"];
const expDrafts = new Map();
let expChannel = 0, expError = "", expHistSignature = "", expTraceSignature = "";
const doseFields = ["doseMode", "doseTarget", "doseCut", "doseTolerance", "doseLimit", "doseTail", "doseSpeed", "dosePrime"];
const saveActions = ["calibrar", "guardar_carro", "guardar_tramo", "guardar_motor", "guardar_perfil", "aplicar_perfil"];
const motorFields = ["direction", "agDirection", "agPwm", "agMode", "duration",
  "agInterval", "agPause", "agCycles", "agDelay", "spr", "revs", "pps"];
// Helpers de presentación: los valores ausentes se muestran sin inventar telemetría.
function put(id, value, css="") {
  const el=$(id);
  el.textContent = value;
  el.className = css;
}
function mark(id, value, yes, no){
  put(id, value == null ? "—" : value ? yes : no, value == null ? "" : value ? "on" : "off");
}
function dir(x) {
  return x === 1 ? "+" : x === -1 ? "−" : "—";
}
function num(id){
  const s=$(id).value.trim();
  return s === "" ? null : Number(s);
}
// Enviar acciones a la API local con el token de la sesión.
async function request(path, data, keepalive=false) {
  const requestToken = token;
  const headers = {};
  if(requestToken) headers.Authorization = "Bearer " + requestToken;
  const opt = {headers, cache:"no-store", keepalive};
  if(data !== undefined){
    opt.method = "POST";
    headers["Content-Type"] = "application/json";
    opt.body = JSON.stringify(data);
  }
  const res = await fetch("/api/admin/" + path, opt);
  const json = await res.json();
  if(!res.ok){
    if(res.status === 401 && requestToken && token === requestToken) closeSession("La sesión terminó. Ingresa de nuevo.");
    throw Error(json.error || "Solicitud rechazada.");
  }
  return json;
}
// Cambiar de pestaña solo modifica visibilidad: no envía órdenes y el sondeo continúa.
function selectTab(id){
  activeTab = id;
  for (const b of document.querySelectorAll("[data-tab]"))
    b.setAttribute("aria-pressed", String(b.dataset.tab === id));
  for (const panel of document.querySelectorAll("[data-systems]"))
    panel.hidden = !panel.dataset.systems.split(" ").includes(id) ||
      (panel.id === "simulation" && last?.modo !== "virtual");
}
for (const b of document.querySelectorAll("[data-tab]"))
  b.addEventListener("click", ()=>{
    selectTab(b.dataset.tab);
    if (typeof window.scrollTo === "function") window.scrollTo(0, 0);
  });

// Limpiar estado local y regresar al acceso cuando termina la sesión.
function closeSession(message=""){
  hideTouch(false);
  token = "";
  last = null;
  configCache = null;
  tramoCargado = false;
  loadedChannel = null;
  agError = "";
  draftsMotor.clear();
  draftsDose.clear();
  expDrafts.clear(); expError = expHistSignature = expTraceSignature = "";
  expChannel = num("channel"); resetExpFields();
  doseCache = [null, null, null];
  loadedDose = null;
  loadedDoseSpr = null;
  feedbackAction = null;
  for (const b of document.querySelectorAll("[data-action]")) delete b.dataset.feedback;
  $("armed").hidden = true;
  selectTab("general");
  history = [];
  seenEvents = "";
  running = 0;
  clearTimeout(timer);
  $("pin").value = "";
  $("dashboard").hidden = true;
  $("stop").hidden = true;
  $("logout").hidden = true;
  $("login").hidden = false;
  $("loginError").textContent = message;
  $("pin").focus();
}
// El teclado de acceso usa el input de contraseña existente; no guarda el PIN.
$("pinPad").addEventListener("click", e=>{
  const b=e.target.closest("[data-pin-key]");
  if(!b || loginPending)return;
  const input=$("pin"), key=b.dataset.pinKey;
  if(key === "clear")input.value = "";
  else if(key === "back")input.value = input.value.slice(0, -1);
  else input.value += key;
  input.focus({preventScroll:true});
});
$("loginForm").addEventListener("submit", async e=>{
  e.preventDefault();
  if(loginPending || token)return;
  loginPending = true;
  $("loginSubmit").disabled = true;
  $("loginError").textContent = "";
  try{
    const res=await request("login", {pin:$("pin").value});
    token = res.token;
    $("pin").value = "";
    $("dashboard").hidden = false;
    $("armed").hidden = false;
    selectTab("general");
    $("login").hidden = true;
    $("stop").hidden = false;
    $("logout").hidden = false;
    await poll();
  }catch(e){
    $("loginError").textContent = e.message;
  }
  finally{
    loginPending = false;
    $("loginSubmit").disabled = false;
  }
});
$("logout").addEventListener("click", async ()=>{
  try{
    await request("salir", {});
  }catch(e){}
  closeSession();
});
window.addEventListener("pagehide", ()=>{
  if(token)request("salir", {}, true).catch(()=>{});
});
document.addEventListener("visibilitychange", ()=>{
  if(document.hidden && token){
    request("salir", {}, true).catch(()=>{});
    closeSession("Sesión cerrada al abandonar el panel.");
  }
});
for(let i=1;i <= 5;i++){
  const el=document.createElement("div");
  el.className = "station";
  el.id = "ir" + i;
  el.innerHTML = '<div class="lamp"></div><b>Est. ' + i + '</b><small>' + stations[i - 1] + '</small><small>D' + (21 + 2 * i) + ' · <span id="irval' + i + '">—</span></small>';
  $("rail").append(el);
}
names.forEach((n, i)=>{
  const el=document.createElement("div");
  el.className = "act";
  el.innerHTML = '<div><strong>' + axes[i] + ' · ' + n + '</strong><small>Agitador / tornillo</small></div><div class="value"><div id="ag' + i + '">—</div><div id="step' + i + '">—</div></div>';
  $("motorRows").append(el);
});
for(const [id, name] of Object.entries(sensorNames)){
  const b=document.createElement("button");
  b.id = "sim_" + id;
  b.textContent = name;
  b.addEventListener("click", ()=>{
    if(last){
      const value=id.startsWith("ir")?last.ir?.[Number(id[2]) - 1]:last.simulacion?.[id];
      if(value != null)execute("simular", {sensor:id, valor:1 - value});
    }
  });
  $("switches").append(b);
}
// Dibujar el historial reciente de masa sin modificar las muestras.
function chart(m){
  const now=Date.now();
  history.push([now, m]);
  history = history.filter(([t])=>now - t < 30000);
  const c=$("chart"), ctx=c.getContext("2d"), w=c.width, h=c.height;
  ctx.clearRect(0, 0, w, h);
  ctx.strokeStyle = "#2c4141";
  ctx.lineWidth = 1;
  for(let i=1;i < 4;i++){
    ctx.beginPath();
    ctx.moveTo(0, h * i / 4);
    ctx.lineTo(w, h * i / 4);
    ctx.stroke();
  }
  const vals=history.filter(([, v])=>v !== null).map(([, v])=>v);
  if(!vals.length)return;
  const lo=Math.floor(Math.min(...vals) - 1), hi=Math.ceil(Math.max(...vals) + 1);
  ctx.strokeStyle = "#d9bb85";
  ctx.lineWidth = 2.5;
  ctx.beginPath();
  let pen=false;
  for(const [t, v] of history){
    if(v === null){
      pen = false;
      continue;
    }
    const x=w * (1 - (now - t) / 30000), y=h - 15 - (h - 25) * (v - lo) / (hi - lo);
    if(pen)ctx.lineTo(x, y);else ctx.moveTo(x, y);
    pen = true;
  }
  ctx.stroke();
  ctx.fillStyle = "#9fb2af";
  ctx.font = "12px system-ui";
  ctx.fillText(hi + " g", 5, 13);
  ctx.fillText(lo + " g", 5, h - 2);
}
// Las temperaturas provienen del kernel de la Raspberry, nunca del Mega.
// Un valor ausente o caducado se representa con un guion, no con cero.
function renderTemperatura(datos){
  const estados={
  esperando:"Esperando lectura", sin_bus:"Bus 1-Wire no disponible",
  sin_sensor:"Sensor no detectado", desconectado:"Desconectado",
  sin_asignar:"Asignar ROM en terminal", bus_compartido:"Revisar: mismo bus",
  error_bus_no_identificado:"Bus no identificado",
  error_lectura:"Error de lectura", error_CRC:"CRC no válido",
  error_formato:"Respuesta inválida", error_rango:"Fuera de rango",
  sin_actualizar:"Lectura caducada", error_configuracion:"Revisar ID configurado",
  deshabilitado:"Sin hardware (demo)"
  };
  put("tempSource", datos?.origen === "deshabilitado"?"Modo demostración":"Raspberry Pi · 2 buses 1-Wire");
  for(let i=1;i <= 2;i++){
    const sensor=datos?.sensores?.[i - 1];
    const ok=sensor?.estado === "ok" && Number.isFinite(sensor.temperatura_c);
    put("tempValue" + i, ok?sensor.temperatura_c.toFixed(1):"—");
    put("tempStatus" + i, ok?"Lectura disponible":(estados[sensor?.estado] || "Sin lectura"), ok?"on":"");
    put("tempId" + i, sensor?.id || "Sin asignar", "temperature-id");
  }
}
// Configuración confirmada y borradores independientes por sabor.
function motorDatos(){
  return {
    canal:num("channel"), dir_tornillo:num("direction"), dir_agitador:num("agDirection"),
    pwm:num("agPwm"), modo:num("agMode"), on_ms:Math.round(num("duration") * 1000),
    intervalo_ms:Math.round(num("agInterval") * 1000), pausa_ms:Math.round(num("agPause") * 1000),
    ciclos:num("agCycles"), retardo_ms:Math.round(num("agDelay") * 1000),
    pasos:Math.round(num("revs") * num("spr")), spr:num("spr"), pps:num("pps")
  };
}

function llenarMotor(c, cfg, restaurarBorrador=true){
  const m = cfg?.motores?.[c];
  if (!m) return;
  const valores = {
    direction:m.dir_tornillo, agDirection:m.dir_agitador, agPwm:m.pwm, agMode:m.modo,
    duration:m.on_ms / 1000, agInterval:m.intervalo_ms / 1000, agPause:m.pausa_ms / 1000,
    agCycles:m.ciclos, agDelay:m.retardo_ms / 1000, spr:m.spr, revs:m.pasos / m.spr, pps:m.pps
  };
  const borrador = restaurarBorrador && draftsMotor.get(c);
  for (const id of motorFields) $(id).value = String(borrador ? borrador[id] : valores[id]);
  loadedChannel = c;
  actualizarPatron();
}

function intervaloMinimo(m){
  return m.modo === 2 ? 2 * (m.on_ms + m.pausa_ms) :
    m.modo === 1 ? m.on_ms + m.pausa_ms : m.on_ms;
}

function actualizarPatron(){
  const m = motorDatos();
  const minimo = intervaloMinimo(m);
  const total = m.intervalo_ms * m.ciclos;
  const aviso = m.intervalo_ms < minimo ? "Intervalo mínimo: " + minimo / 1000 + " s." :
    total > 60000 ? "Máximo 60 s de agitación." :
    "Tiempo total del patrón: " + (total / 1000).toFixed(2) + " s" +
      (m.modo === 1 && m.ciclos < 2 ? " · usa al menos 2 ciclos para invertir." : "");
  put("patternHint", aviso, m.intervalo_ms < minimo || total > 60000 ? "invalid" : "");
}

// Usar los pasos por vuelta CONFIRMADOS, no el borrador del ensayo manual.
function doseSpr(c=num("channel")){
  return configCache?.motores?.[c]?.spr || null;
}
function doseDatos(){
  const modo = num("doseMode"), spr = doseSpr();
  return {canal:num("channel"), modo_dosis:modo, objetivo_g:num("doseTarget"),
    corte_g:modo === 1 ? num("doseCut") : num("doseTarget"),
    tolerancia_g:num("doseTolerance"),
    limite_pasos:Math.round(num("doseLimit") * spr),
    cola_pasos:modo === 1 ? Math.round(num("doseTail") * spr) : 0,
    velocidad_pps:num("doseSpeed"), previos:num("dosePrime")};
}
function actualizarDosis(){
  const d = doseDatos(), spr = doseSpr();
  const giw = d.modo_dosis === 1;
  $("doseCut").disabled = !giw;
  $("doseTail").disabled = !giw;
  const invalid = !spr || !d.objetivo_g || d.tolerancia_g > d.objetivo_g ||
    (giw && (!d.corte_g || d.corte_g > d.objetivo_g)) ||
    d.limite_pasos < 1 || d.limite_pasos + d.cola_pasos > 1000000;
  const masa = giw && d.corte_g != null && d.objetivo_g != null ?
    " · residual previsto: " + Number((d.objetivo_g - d.corte_g).toFixed(3)) + " g" : "";
  put("dosePreview", !spr ? "Esperando pasos/vuelta guardados." :
    invalid ? "Define el límite calibrado y comprueba masa, corte, tolerancia y pulsos." :
    "Alimentación: " + d.limite_pasos + " pulsos · cola: " + d.cola_pasos +
      " pulsos (" + spr + " pasos/vuelta)" + masa, invalid ? "off" : "");
}
function llenarDosis(c, restaurar=true){
  const p = doseCache[c], spr = doseSpr(c);
  if (!p || !spr) return;
  const valores = {doseMode:p.modo_dosis || 1, doseTarget:p.objetivo_g,
    doseCut:p.corte_g, doseTolerance:p.tolerancia_g,
    doseLimit:p.limite_pasos ? p.limite_pasos / spr : "",
    doseTail:p.cola_pasos / spr, doseSpeed:p.velocidad_pps, dosePrime:p.previos};
  const guardado = restaurar && draftsDose.get(c);
  const borrador = guardado?.spr === spr ? guardado.valores : null;
  for(const id of doseFields) $(id).value = String(borrador ? borrador[id] : valores[id]);
  loadedDose = c;
  loadedDoseSpr = spr;
  actualizarDosis();
}
function bloqueoPerfil(d){
  const c = num("channel"), e = d.estado, w = d.peso;
  if (!d.conectado) return "Sin telemetría completa.";
  if (!d.perfiles_dosis?.[c] || !d.configuracion) return "Perfil no reportado. Carga el firmware actualizado o espera a que termine la prueba.";
  if (e?.armado || e?.etapa !== 0 || e?.banco || e?.dosis || w?.tarando)
    return "Pulsa PARAR TODO y espera DESARMADO · Reposo antes de guardar.";
  if (d.guardado?.estado === "pendiente" || running) return "Esperando confirmación.";
  return "";
}
function renderDosis(d){
  const c = num("channel"), perfiles = d.conectado ? (d.perfiles_dosis || []) : [];
  for(let i=0;i<3;i++) if(perfiles[i])doseCache[i] = perfiles[i];
  if (perfiles[c] && doseSpr(c) && (loadedDose !== c || loadedDoseSpr !== doseSpr(c))){
    llenarDosis(c);
  }
  const p = perfiles[c];
  const modo = p?.modo_dosis === 1 ? "Ganancia de peso" : "Por vueltas";
  put("profileSaved", !p ? "Perfil sin telemetría actual" :
    !p.modo_dosis ? "SIN CALIBRAR · define límites medidos antes de usar en pedidos" :
    "Guardado · " + modo + " · " + p.objetivo_g + " g" +
      (p.modo_dosis === 1 ? " · corte " + p.corte_g + " g" : "") +
      " · ±" + p.tolerancia_g + " g", p && !p.modo_dosis ? "profile-status off" : "profile-status");
  put("doseMotion", p && p.modo_dosis ? "Perfil automático: tornillo " + dir(p.dir_tornillo) +
    " · " + p.velocidad_pps + " pasos/s · agitador " + dir(p.dir_agitador) +
    " · PWM " + p.pwm + " · " + ["fijo","alternado","ambos sentidos"][p.modo] +
    " · " + p.on_ms/1000 + " s / " + p.intervalo_ms/1000 + " s" : "Patrón: al crear el perfil se usan los ajustes de motor guardados.");
  $("reloadDose").disabled = !p || !doseSpr(c);
  const bloqueo = bloqueoPerfil(d);
  const g = d.guardado?.accion === "guardar_perfil" ? d.guardado : null;
  put("doseFeedback", bloqueo || g?.mensaje || "Guarda los parámetros calibrados. No inicia ningún motor.",
    bloqueo ? "off" : g?.estado === "ok" ? "on" : g?.estado === "error" ? "off" : "");
}
$("reloadDose").addEventListener("click", ()=>{
  const c = num("channel");
  draftsDose.delete(c);
  llenarDosis(c, false);
});
for (const id of doseFields) $(id).addEventListener("change", actualizarDosis);

// El banco experimental toma el borrador de los motores, pero tiene sus
// propios límites de masa y nunca envía CFG ni altera el perfil guardado.
function resetExpFields(){
  const defaults = ["1","25","25","1","","0","1"];
  expFields.forEach((id,i)=>$(id).value=defaults[i]);
}
function experimentData(){
  const m=motorDatos(), modo=num("expMode"), target=num("expTarget");
  return {canal:m.canal, spr:m.spr, modo_dosis:modo, objetivo_g:target,
    corte_g:modo===1?num("expCut"):target, tolerancia_g:num("expTolerance"),
    limite_pasos:modo===1?Math.round(num("expLimit")*m.spr):m.pasos,
    cola_pasos:modo===1?Math.round(num("expTail")*m.spr):0,
    velocidad_pps:m.pps, previos:num("expPrime"), dir_tornillo:m.dir_tornillo,
    dir_agitador:m.dir_agitador, pwm:m.pwm, modo:m.modo, on_ms:m.on_ms,
    pausa_ms:m.pausa_ms, intervalo_ms:m.intervalo_ms};
}
function actualizarExperimento(){
  const giw=num("expMode")===1;
  for(const id of ["expCut","expLimit","expTail"]) $(id).disabled=!giw;
  const p=experimentData();
  put("expPreview", axes[p.canal] + " · " + p.spr + " pasos/vuelta · " +
    p.velocidad_pps + " pasos/s · PWM " + p.pwm + " · " +
    (p.limite_pasos>0 ? p.limite_pasos+" pulsos de alimentación" : "define el límite de alimentación") +
    (giw ? " · cola "+p.cola_pasos+" pulsos" : "") +
    " · previa "+p.previos+" ciclos");
}
for(const id of [...expFields,...motorFields]) $(id).addEventListener("input", actualizarExperimento);
for(const id of expFields) $(id).addEventListener("change", actualizarExperimento);
$("expCopy").addEventListener("click", ()=>{
  const d=doseDatos();
  const vals={expMode:d.modo_dosis, expTarget:d.objetivo_g, expCut:d.corte_g,
    expTolerance:d.tolerancia_g, expLimit:$("doseLimit").value,
    expTail:$("doseTail").value, expPrime:d.previos};
  for(const [id,v] of Object.entries(vals)) $(id).value=v==null?"":String(v);
  if(d.modo_dosis===2 && num("doseLimit")>0) $("revs").value=$("doseLimit").value;
  // El experimento usa las vueltas editadas y los pasos/vuelta del borrador.
  actualizarExperimento();
  expError="";
  put("notice","Parámetros copiados al banco experimental. No se ha guardado ni iniciado nada.");
});
$("expReuse").addEventListener("click", ()=>{
  const a=last?.experimento;
  if(!a || ["enviada","en_curso"].includes(a.estado))return;
  if(num("channel")!==a.canal){
    $("channel").value=String(a.canal);
    $("channel").dispatchEvent(new Event("change"));
  }
  const p=a.parametros;
  const campos={direction:p.dir_tornillo,agDirection:p.dir_agitador,agPwm:p.pwm,agMode:p.modo,
    duration:p.on_ms/1000,agPause:p.pausa_ms/1000,agInterval:p.intervalo_ms/1000,
    spr:p.spr,pps:p.velocidad_pps,revs:p.limite_pasos/p.spr,
    expMode:p.modo_dosis,expTarget:p.objetivo_g,expCut:p.corte_g,
    expTolerance:p.tolerancia_g,expLimit:p.limite_pasos/p.spr,
    expTail:p.cola_pasos/p.spr,expPrime:p.previos};
  for(const [id,v] of Object.entries(campos))$(id).value=String(v);
  expError="";
  actualizarPatron();actualizarExperimento();
  put("notice","Parámetros recuperados del ensayo. Puedes editarlos sin guardar ni activar motores.");
});
const expPhases=["Reposo","Referencia estable","Agitación previa","Alimentación","Cola sin agitador","Asentamiento","Finalizado","Fallo"];
const expEstados={enviada:"Esperando confirmación",en_curso:"En curso",ok:"Dentro de tolerancia",
  fuera_tolerancia:"Fuera de tolerancia",error:"Abortado",cancelado:"Cancelado"};
const expParameters=["modo_dosis","objetivo_g","corte_g","tolerancia_g","limite_pasos","cola_pasos",
  "velocidad_pps","previos","dir_tornillo","dir_agitador","pwm","modo","on_ms","pausa_ms","intervalo_ms","spr"];
const fmtExp=(v,unit="")=>Number.isFinite(v)?v.toFixed(3)+unit:"—";
function dibujarExperimento(a){
  const c=$("expChart"), ctx=c.getContext("2d"), w=c.width,h=c.height;
  ctx.clearRect(0,0,w,h);
  if(!a)return;
  const p=a.parametros, samples=a.muestras||[];
  const values=[0,p.objetivo_g,p.corte_g,...samples.flatMap(s=>[s.ganancia,s.instantanea]).filter(Number.isFinite)];
  const lo=Math.min(...values)-1, hi=Math.max(...values)+1;
  const maxMs=Math.max(1000,a.duracion_ms||0,samples.at(-1)?.ms||0);
  const xx=t=>42+(w-52)*t/maxMs, yy=v=>h-25-(h-38)*(v-lo)/(hi-lo);
  ctx.lineWidth=1; ctx.font="12px system-ui"; ctx.fillStyle="#a9c0b9";
  for(let i=0;i<=4;i++){
    const v=lo+(hi-lo)*i/4, y=yy(v);
    ctx.strokeStyle="#36514b";ctx.beginPath();ctx.moveTo(42,y);ctx.lineTo(w-10,y);ctx.stroke();
    ctx.fillText(v.toFixed(1),3,y+4);
  }
  for(let i=0;i<=4;i++) ctx.fillText((maxMs*i/4000).toFixed(1)+"s",xx(maxMs*i/4)-12,h-5);
  ctx.strokeStyle="#a2c7a9";ctx.setLineDash([5,4]);
  for(const v of (p.modo_dosis===1?[p.objetivo_g,p.corte_g]:[p.objetivo_g])){
    ctx.beginPath();ctx.moveTo(42,yy(v));ctx.lineTo(w-10,yy(v));ctx.stroke();
  }
  if(a.corte){
    ctx.strokeStyle="#e1be7e";
    ctx.beginPath();ctx.moveTo(xx(a.corte.ms),12);ctx.lineTo(xx(a.corte.ms),h-25);ctx.stroke();
  }
  ctx.setLineDash([]);
  for(const [key,color,width] of [["instantanea","#83c5c2",1],["ganancia","#e1be7e",2.5]]){
    ctx.strokeStyle=color;ctx.lineWidth=width;ctx.beginPath();
    let pen=false;
    for(const s of samples){
      if(!Number.isFinite(s[key])){pen=false;continue;}
      if(pen)ctx.lineTo(xx(s.ms),yy(s[key]));else ctx.moveTo(xx(s.ms),yy(s[key]));
      pen=true;
    }
    ctx.stroke();
  }
}
function registroCsv(a){
  const p=a.parametros;
  return [a.origen,a.id,axes[a.canal],a.estado,...expParameters.map(k=>p[k]),
    a.corte?.ganancia,a.corte?.pasos,a.corte?.ms,a.masa_final,a.residual_g,a.error_g,a.pasos,
    a.pasos==null?null:a.pasos/p.spr,a.duracion_ms];
}
const expCsvCabecera=["origen","ensayo","eje","estado",...expParameters,"masa_corte_g","pulsos_corte","tiempo_corte_ms",
  "masa_final_g","masa_residual_g","error_g","pulsos_reportados","vueltas_reportadas","duracion_ms"];
function enlaceCsv(id, header, rows){
  const link=$(id);
  link.hidden=!rows.length;
  if(!rows.length){link.removeAttribute("href");return;}
  const csv=[header,...rows].map(r=>r.map(v=>'"'+String(v??"").replaceAll('"','""')+'"').join(",")).join("\r\n");
  link.href="data:text/csv;charset=utf-8,"+encodeURIComponent("\ufeff"+csv);
}
function renderExperimento(d){
  actualizarExperimento();
  const a=d.experimento, sample=a?.muestras?.at(-1);
  const activo=["enviada","en_curso"].includes(a?.estado);
  $("expReuse").disabled=!a||activo;
  $("expCopy").disabled=!d.conectado;
  const aviso=expError || (!d.conectado?"Sin telemetría actual.":
    !d.exp_cap?"Actualiza el firmware Mega para habilitar el banco experimental.":
    activo?a.mensaje:a?.mensaje || "ARM, vaso detectado, tara y estación del sabor requeridos.");
  put("expStatus",aviso,expError||!d.conectado||["error","fuera_tolerancia","cancelado"].includes(a?.estado)?"off":a?.estado==="ok"?"on":"");
  put("expTitle",a?("#"+a.id+" · "+names[a.canal]+" · "+(a.origen==="virtual"?"SIMULACIÓN":"MEGA REAL")+
    " · "+expEstados[a.estado]):"Sin ensayos registrados","profile-status");
  put("expPhase",a?((activo?expPhases[sample?.fase]||"Preparando referencia":expEstados[a.estado])+
    " · objetivo "+a.parametros.objetivo_g+" g"+(a.origen==="virtual"?" · planta ilustrativa: 0,04 g/pulso":"")):"—");
  put("expGain",fmtExp(sample?.ganancia," g"));
  put("expFinal",fmtExp(a?.masa_final," g"));
  put("expAtCut",fmtExp(a?.corte?.ganancia," g"));
  put("expResidual",fmtExp(a?.residual_g," g"));
  put("expErrorMass",fmtExp(a?.error_g," g"));
  const pasos=a?.pasos??sample?.pasos;
  put("expPulses",Number.isFinite(pasos)?pasos+" / "+fmtExp(pasos/a.parametros.spr):"—");
  put("expTime",fmtExp((a?.duracion_ms??sample?.ms??NaN)/1000," s"));
  put("expOutputs",activo&&d.conectado&&sample?"PWM "+sample.pwm+" / "+(sample.tornillo?"STEP ON":"STEP OFF"):"—");
  const traceKey=JSON.stringify([a?.id,a?.estado,a?.muestras?.length,a?.corte]);
  if(traceKey!==expTraceSignature){
    expTraceSignature=traceKey;
    dibujarExperimento(a);
    const filas=a&&!activo?(a.muestras.length?a.muestras:[{}]).map(s=>[...registroCsv(a),
      s.ms,s.fase,s.instantanea,s.ganancia,s.pasos,s.pwm,s.sentido,s.tornillo]):[];
    enlaceCsv("expDownload",[...expCsvCabecera,"muestra_ms","fase","ganancia_instantanea_g","ganancia_filtrada_g",
      "pulsos_muestra","pwm_agitador","sentido_agitador","tornillo_activo"],filas);
  }
  const hist=d.historial_experimentos||[], histKey=JSON.stringify(hist);
  if(histKey!==expHistSignature){
    expHistSignature=histKey;
    $("expHistory").replaceChildren(...hist.map(e=>{
      const tr=document.createElement("tr");
      const vals=["#"+e.id+" "+axes[e.canal],fmtExp(e.parametros.objetivo_g),
        fmtExp(e.corte?.ganancia),fmtExp(e.masa_final),fmtExp(e.error_g),
        fmtExp(e.pasos==null?null:e.pasos/e.parametros.spr),expEstados[e.estado]];
      for(const val of vals){const td=document.createElement("td");td.textContent=val;tr.append(td);}
      return tr;
    }));
    enlaceCsv("expHistoryDownload",expCsvCabecera,hist.map(registroCsv));
  }
}
$("channel").addEventListener("change", ()=>{
  if (loadedChannel !== null)
    draftsMotor.set(loadedChannel, Object.fromEntries(motorFields.map(id=>[id, $(id).value])));
  llenarMotor(num("channel"), configCache);
  if (loadedDose !== null)
    draftsDose.set(loadedDose, {spr:loadedDoseSpr, valores:Object.fromEntries(doseFields.map(id=>[id, $(id).value]))});
  loadedDose = null;
  llenarDosis(num("channel"));
  expDrafts.set(expChannel,Object.fromEntries(expFields.map(id=>[id,$(id).value])));
  expChannel=num("channel");
  resetExpFields();
  const expDraft=expDrafts.get(expChannel);
  if(expDraft)for(const id of expFields)$(id).value=expDraft[id];
  expError="";
  actualizarExperimento();
});
$("reloadMotor").addEventListener("click", ()=>{
  const c = num("channel");
  draftsMotor.delete(c);
  llenarMotor(c, configCache, false);
  put("notice", "Se cargaron los parámetros reportados. No se ha iniciado ningún motor.");
});
for (const id of motorFields) $(id).addEventListener("change", ()=>{actualizarPatron();actualizarExperimento();});
$("ajustarIntervalo").addEventListener("click", ()=>{
  const minimo = intervaloMinimo(motorDatos()) / 1000;
  if (minimo >= .1 && minimo <= 60) $("agInterval").value = String(minimo);
  actualizarPatron();
});

function errorAgitacion(mensaje){
  agError = mensaje;
  put("agFeedback", mensaje, "off");
  put("notice", mensaje);
}

function renderPruebaAgitacion(d){
  const prueba = d.prueba_agitacion, a = d.act;
  const c = num("channel");
  const activo = d.conectado && a?.ag_canal === c && a.ag_pwm > 0;
  const salida = !d.conectado || !a ? "Sin telemetría del Mega" :
    activo ? "PWM " + a.ag_pwm + " · sentido " + dir(a.ag_dir) : "OFF";
  put("agSalida", "Salida reportada: " + (axes[c] || "—") + " · " + salida,
    activo ? "on" : "");
  if (agError) put("agFeedback", agError, "off");
  else if (prueba) put("agFeedback", axes[prueba.canal] + " · " + prueba.mensaje,
    prueba.estado === "error" ? "off" : prueba.estado === "aceptada" ? "on" : "");
  else put("agFeedback", "Selecciona ARM y una prueba. PWM/sentido no miden el giro físico.");
}

// La edición de un borrador es local; solamente guardar requiere STOP.
function bloqueoGuardarTramo(d){
  if (!d.conectado || !d.estado || !d.peso)
    return "Sin telemetría completa. Revisa la conexión del Mega.";
  if (!d.tramo)
    return "El dispositivo no reporta TRAVELCFG. Verifica que cargaste UkumariMega.ino actualizado y reinicia el servidor.";
  if (d.guardado?.estado === "pendiente" || d.prueba_agitacion?.estado === "enviada" || running)
    return "Espera la confirmación de la operación anterior.";
  if (d.estado.etapa !== 0 || d.estado.banco || d.estado.dosis || d.peso.tarando)
    return "Pulsa PARAR TODO y espera a que indique DESARMADO · Reposo.";
  if (d.estado.armado)
    return "Puedes editar el valor. Pulsa PARAR TODO antes de guardarlo.";
  return "";
}

function renderTramo(d){
  const tramo = d.tramo;
  if (d.conectado && tramo){
    if (!tramoCargado){
      $("travelTime").value = String(tramo.limite_s);
      tramoCargado = true;
    }
    put("travelSaved", tramo.valido ? "Reportado: " + tramo.limite_s + " s por tramo" :
      "Memoria del plazo inválida: guarda un tiempo antes de ARM.", tramo.valido ? "" : "off");
  }else{
    put("travelSaved", "Tiempo confirmado: —");
  }
  // Editar el borrador no transmite órdenes ni altera la configuración actual.
  // Mantenerlo editable (también durante ARM) evita confundir edición y guardado.
  $("travelTime").disabled = false;
  const bloqueo = bloqueoGuardarTramo(d);
  put("travelHint", bloqueo || "Edita el tiempo (1–60 s), pulsa Guardar tiempo y confirma.",
      bloqueo ? "off" : "");
}

function renderAjustes(d){
  renderTramo(d);
  const c = d.configuracion;
  const resultado = d.guardado;
  put("saveResult", resultado?.mensaje || "",
    resultado?.estado === "ok" ? "save-result on" : resultado?.estado === "error" ? "save-result off" : "save-result");
  if (!c){
    const enPrueba = d.estado && (d.estado.etapa !== 0 || d.estado.banco || d.estado.dosis);
    put("configStatus", d.conectado ? (enPrueba ?
      "Configuración no disponible durante la prueba." :
      "El Mega no reporta ajustes nuevos. Carga UkumariMega.ino para habilitar patrones y guardado; el giro directo V2 sigue disponible.") :
      "Esperando configuración del dispositivo.");
    $("reloadMotor").disabled = true;
    return;
  }
  if (!configCache){
    $("factor").value = c.factor ? String(c.factor) : "";
    $("speed").value = String(c.pwm);
    $("carInvert").value = String(c.invertir);
    llenarMotor(num("channel"), c, false);
  }
  configCache = c;
  $("reloadMotor").disabled = false;
  put("factorSaved", "Factor reportado: " + (c.factor ? c.factor + " cuentas/g" : "sin calibrar"));
  put("carSaved", "Reportado: PWM " + c.pwm + " · hacia E1 " + (c.invertir ? "IN2 HIGH" : "IN1 HIGH"));
  const m = c.motores[num("channel")];
  const modos = ["fijo", "alternado", "ambos sentidos"];
  if (m) put("motorSaved", "Reportado: tornillo " + dir(m.dir_tornillo) + " · agitador " +
    dir(m.dir_agitador) + " · " + modos[m.modo] + " · PWM " + m.pwm +
    " · " + m.on_ms / 1000 + " s / " + m.intervalo_ms / 1000 + " s");
  put("configStatus", d.modo === "virtual" ? "Configuración virtual separada del hardware." :
    "Configuración leída del Mega. Los cambios se guardan en EEPROM.");
}

// Actualizar el panel a partir de la última telemetría publicada.
function render(d){
  last = d;
  const a=d.act, s=d.seguridad, e=d.estado, ir=d.ir, w=d.peso, live=d.conectado;
  renderTemperatura(d.temperaturas);
  renderAjustes(d);
  renderDosis(d);
  renderPruebaAgitacion(d);
  renderExperimento(d);
  put("source", d.modo === "mega"?"MEGA REAL":"SIMULACIÓN");
  put("connection", live ? (d.modo === "mega"?"Mega conectado · 115200 baudios":"Arduino virtual · datos simulados") : "Telemetría incompleta / sin conexión", live?"on":"off");
  put("armed", e?(e.armado?"ARMADO":"DESARMADO") + " · " + stage[e.etapa]:"Sin datos", "status " + (e?.armado?"on":""));
  for(let i=0;i < 5;i++){
    $("ir" + (i + 1)).classList.toggle("detected", ir?.[i] === 1);
    put("irval" + (i + 1), ir?ir[i]?"LOW":"HIGH":"—");
  }
  mark("vaso", s?.hx?s.vaso:null, "Detectado", "No detectado");
  mark("hx", s?.hx, "Lectura disponible", "Sin lectura");
  put("mass", d.masa?d.masa.instantanea.toFixed(2):"—");
  put("average", d.masa?d.masa.promedio.toFixed(2):"—");
  mark("tare", e?.tara, "Realizada", "Pendiente");
  chart(d.masa?.instantanea ?? null);
  put("raw", w?.raw_valido?w.raw:"—");
  mark("calibrated", w?.calibrado, "Configurada", "Pendiente");
  put("carriage", a?(a.carro_pwm?"PWM " + a.carro_pwm + " · sentido " + dir(a.carro_dir):"Detenido"):"—", a?.carro_pwm?"value on":"value");
  put("pump", a?(a.bomba?"Relé HIGH · ON":"Relé LOW · OFF"):"—", a?.bomba?"value on":"value");
  for(let i=0;i < 3;i++){
    const ag=a?.ag_canal === i && a.ag_pwm, st=a?.eje_canal === i && a.eje_activo;
    put("ag" + i, a?(ag?"Agitador · PWM " + a.ag_pwm + " · " + dir(a.ag_dir):"Agitador · OFF"):"Agitador · —", ag?"on":"");
    put("step" + i, a?(st?"Tornillo · ON · " + dir(a.eje_dir):"Tornillo · OFF"):"Tornillo · —", st?"on":"");
  }
  put("steps", a && a.eje_canal >= 0?axes[a.eje_canal] + " · " + a.pasos + " / " + a.objetivo:"—");
  put("turns", a && a.eje_canal >= 0?(a.pasos / a.spr).toFixed(3):"—");
  put("frequency", a?a.pps + " pasos/s":"—");
  const safe=live && d.pruebas_habilitadas && a?.verificado && ir.reduce((x, y)=>x + y, 0) <= 1;
  const idle=live && e?.etapa === 0 && !e.banco && !e.dosis;
  const armed=safe && idle && e.armado && d.autorizado;
  put("interlock", !live?"Sin telemetría completa.":!d.pruebas_habilitadas?"Solo diagnóstico: revisa pinout, protecciones y configuración de transporte.":!a.verificado?"Habilitación física pendiente: solo diagnóstico.":!safe?"Conflicto de sensores IR.":!idle?"Prueba en curso o fallo. Usa STOP.":e.armado?(d.autorizado?"Habilitado. Selecciona una prueba.":"Armado fuera de esta sesión. Usa STOP antes de ARM."):"Comprueba que la zona esté despejada antes de ARM.");
  for(const b of document.querySelectorAll("[data-action]")){
    const action=b.dataset.action;
    const cfg = d.configuracion;
    let enabled = armed;
    if (action === "armar") enabled = safe && !e.armado && (idle || e.etapa === 10);
    else if (["tara", "calibrar"].includes(action))
      enabled = idle && !e.armado && w.raw_valido && !w.tarando && !s.vaso &&
        (action === "tara" ? w.calibrado : !!cfg);
    else if (["velocidad", "cero"].includes(action)) enabled = idle;
    else if (action === "guardar_tramo")
      enabled = !bloqueoGuardarTramo(d);
    else if (action === "guardar_perfil")
      enabled = !bloqueoPerfil(d);
    else if (action === "experimentar")
      enabled = armed && !!d.exp_cap && !!ir[3-num("channel")] && s.hx && s.vaso && e.tara && w.calibrado;
    else if (action === "probar_dosis")
      enabled = armed && !!d.perfiles_dosis?.[num("channel")]?.modo_dosis &&
        !!ir[3-num("channel")] && s.hx && s.vaso && e.tara;
    else if (["guardar_carro", "guardar_motor", "aplicar_perfil"].includes(action))
      enabled = idle && !e.armado && !w.tarando && !!cfg &&
        (action !== "aplicar_perfil" || !!cfg?.perfiles?.[num("channel")]);
    else if (["patron", "conjunto"].includes(action)) enabled = armed && !!cfg;
    else if (action === "bomba") enabled = armed && s.hx && s.vaso && ir[4] && e.tara;
    b.disabled = running || !live || ["enviada","en_curso"].includes(d.experimento?.estado) || d.guardado?.estado === "pendiente" || d.prueba_agitacion?.estado === "enviada" || !enabled;
  }
  selectTab(activeTab);
  pintarFeedback(d);
  for(const id of Object.keys(sensorNames)){
    const v=id.startsWith("ir")?ir?.[Number(id[2]) - 1]:d.simulacion?.[id];
    const b=$("sim_" + id);
    b.textContent = sensorNames[id] + " · " + (v == null?"—":v?"Activo":"Inactivo");
    b.classList.toggle("active", v === 1);
    b.disabled = running || v == null;
  }
  // La confirmación solo se puede aceptar mientras la operación siga habilitada.
  if(touch && !live)hideTouch(false);
  else if(touch?.kind === "confirm")$("confirmAccept").disabled = touch.opener.disabled;
  const signature=JSON.stringify(d.eventos);
  if(signature !== seenEvents){
    seenEvents = signature;
    $("events").replaceChildren(...d.eventos.map(v=>{
      const el=document.createElement("div");
      el.textContent = v;
      return el;
    }));
    $("events").scrollTop = $("events").scrollHeight;
  }
}
// Se consulta el estado incluso mientras el diálogo o el teclado están abiertos.
async function poll(){
  const session=token;
  if(!session)return;
  try{
    const d=await request("estado");
    if(token === session)render(d);
  }
  catch(e){
    if(token === session){
      render({modo:last?.modo, conectado:false, ir:null, seguridad:null, estado:null, act:null, peso:null, masa:null, eventos:last?.eventos || []});
      put("connection", "Conexión interrumpida", "off");
    }
  }
  finally{
    if(token === session)timer = setTimeout(poll, 400);
  }
}
// Retroalimentación visual de la orden: solicitud, telemetría y confirmación.
function pintarFeedback(d=last){
  const f = feedbackAction;
  let estado = f?.estado;
  if (f && d && estado !== "error" && estado !== "ok" && estado !== "pending"){
    if (!d.conectado && estado === "active"){
      estado = "error";
    }else if (f.action==="experimentar" && d.experimento && d.experimento.id!==f.prevExp){
      estado=({enviada:"sent",en_curso:"active",ok:"ok",fuera_tolerancia:"error",error:"error",cancelado:"error"})[d.experimento.estado]||estado;
    }else if (saveActions.includes(f.action) && d.guardado?.accion === f.action && d.guardado.id !== f.prevSave){
      estado = ({pendiente:"sent", ok:"ok", error:"error"})[d.guardado.estado] || estado;
    }else if (agActions.includes(f.action) && d.prueba_agitacion?.accion === f.action && d.prueba_agitacion.id !== f.prevAg){
      estado = ({enviada:"sent", aceptada:"active", finalizada:"ok", error:"error", detenida:"sent"})[d.prueba_agitacion.estado] || estado;
    }else if (d.conectado && d.act && d.estado){
      const e=d.estado, a=d.act;
      const activo = f.action === "armar" ? e.armado && d.autorizado :
        ["inicio","avance","retorno"].includes(f.action) ? e.etapa === 7 && a.carro_pwm :
        f.action === "bomba" ? a.bomba :
        f.action === "tornillo" ? a.eje_activo && a.eje_canal === f.canal :
        f.action === "probar_dosis" ? e.etapa === 9 && e.dosis : false;
      if (activo) estado = "active";
      else if (estado === "active")
        estado = e.etapa === 10 ? "error" : "sent";
    }
    if (estado !== f.estado){ f.estado=estado; f.t=Date.now(); }
  }
  // Pendiente y activo se mantienen; los avisos breves se limpian sin inventar éxito.
  if (f && !["active","pending"].includes(estado) && Date.now()-f.t > 3500)
    feedbackAction = null;
  for(const b of document.querySelectorAll("[data-action]")){
    if (feedbackAction && b.dataset.action === feedbackAction.action)
      b.dataset.feedback = feedbackAction.estado;
    else delete b.dataset.feedback;
  }
}

// Enviar una acción validada y actualizar el estado de la interfaz.
async function execute(action, data={}){
  const session=token;
  if(!session || (running && action !== "stop"))return;
  running++;
  feedbackAction = {action, canal:data.canal, estado:"pending", t:Date.now(),
    prevSave:last?.guardado?.id, prevAg:last?.prueba_agitacion?.id, prevExp:last?.experimento?.id};
  pintarFeedback(null);
  if (agActions.includes(action)){
    agError = "";
    put("agFeedback", "Enviando prueba al dispositivo…");
  }
  if (action === "stop") agError = expError = "";
  if (action === "experimentar") expError = "";
  try{
    await request("accion", {accion:action, ...data});
    if(token === session){
      const guardar = saveActions.includes(action);
      if (feedbackAction?.action === action){
        feedbackAction.estado = "sent";
        feedbackAction.t = Date.now();
        pintarFeedback(null);
      }
      put("notice", guardar ?
        "Solicitud de guardado enviada. Comprueba los valores reportados y la confirmación en Eventos." :
        "Comando " + (action === "stop"?"STOP solicitado":"enviado") + ". Consulta los eventos y las salidas reportadas.");
    }
  }catch(e){
    if(token === session){
      if (feedbackAction?.action === action){
        feedbackAction.estado = "error";
        feedbackAction.t = Date.now();
        pintarFeedback(null);
      }
      if (agActions.includes(action)) errorAgitacion(e.message);
      else {
        put("notice", e.message);
        if(action === "guardar_perfil" || action === "probar_dosis") put("doseFeedback", e.message, "off");
        if(action === "experimentar"){expError=e.message;put("expStatus",e.message,"off");}
      }
    }
  }
  finally{
    if(token === session)running--;
  }
}

// Ventana propia, no utiliza confirm() ni bloquea el sondeo de 400 ms.
// El fondo del panel se desactiva, pero PARAR TODO y Salir quedan accesibles.
function showTouch(kind, opener, data={}){
  if(!token || touch)return false;
  touch = {kind, opener, session:token, ...data};
  $("dashboard").inert = true;
  $("confirmPanel").hidden = kind !== "confirm";
  $("numberPanel").hidden = kind !== "number";
  $("touchOverlay").hidden = false;
  return true;
}
function hideTouch(restoreFocus=true){
  if(!touch)return;
  const {opener}=touch;
  touch = null;
  $("touchOverlay").hidden = true;
  $("confirmPanel").hidden = true;
  $("numberPanel").hidden = true;
  $("dashboard").inert = false;
  $("numberDraft").value = "";
  $("numberError").textContent = "";
  if(restoreFocus && token && opener && !opener.disabled)opener.focus({preventScroll:true});
}

// Capturamos una copia de los parámetros al abrir la confirmación y volvemos
// a comprobar la sesión y los interbloqueos antes de enviar una sola orden.
function confirmAction(action, data, opener){
  const messages={
  armar:["Habilitar actuadores (ARM)", "Confirma la inspección de las protecciones fijas y que la zona de movimiento está despejada."],
  tara:["Tarar carro vacío", "Confirma que la plataforma está completamente vacía y estable."],
  calibrar:["Confirmar calibración", "Confirma que el factor se obtuvo mediante calibración física. Se guardará y se invalidará la tara anterior."],
  guardar_carro:["Guardar transporte", "Confirma la polaridad del motor. No iniciará un movimiento. Comprueba la dirección física con las protecciones instaladas antes de preparar pedidos."],
  guardar_tramo:["Guardar tiempo entre sensores", "El nuevo límite será de " + data.tiempo_tramo_s + " s por tramo. Se aplica al próximo viaje; verifica el tiempo real de recorrido y las protecciones."],
  guardar_perfil:["Guardar perfil automático", "Confirma que el objetivo, corte, tolerancia y límites proceden de pruebas calibradas. Se guardarán para el sabor seleccionado; un perfil nuevo usará los giros/patrón de ensayo guardados. No inicia motores."],
  experimentar:["Iniciar ensayo experimental", "Usa los parámetros editados del tornillo, agitador y banco (no los guardados). Comprueba el vaso, estación, tara y protecciones. No modifica las recetas. Usa PARAR TODO para cancelar."],
  probar_dosis:["Probar dosis guardada", "Confirma la estación, el vaso y las protecciones. El Mega ejecutará el perfil guardado, no los valores sin guardar. Usa PARAR TODO para cancelar."],
  guardar_motor:["Guardar conjunto", "Guarda los ajustes de ensayo de este sabor sin energizar motores. El perfil automático no cambia."],
  aplicar_perfil:["Actualizar perfil automático", "Se copiarán los ajustes ya guardados de giro y agitación al perfil calibrado del sabor. Verifica la dosificación física antes de realizar pedidos."]
  };
  if(!showTouch("confirm", opener, {action, data}))return;
  const [title, message]=messages[action];
  $("confirmTitle").textContent = title;
  $("confirmMessage").textContent = message;
  $("confirmDetail").hidden = action !== "calibrar";
  $("confirmDetail").textContent = action === "calibrar"?data.factor + " cuentas/g":"";
  $("confirmAccept").disabled = opener.disabled;
  $("confirmCancel").focus({preventScroll:true});
}
$("confirmCancel").addEventListener("click", ()=>hideTouch());
$("confirmAccept").addEventListener("click", ()=>{
  if(touch?.kind !== "confirm")return;
  const pending=touch;
  if(token !== pending.session || !last?.conectado || running || pending.opener.disabled){
    hideTouch(false);
    put("notice", "Operación cancelada: comprueba el estado y vuelve a intentarlo.");
    return;
  }
  hideTouch();
  execute(pending.action, pending.data);
});

// Teclado común para todos los parámetros numéricos. El borrador solo se
// aplica al campo al aceptar: nunca dispara comandos de motores ni pesaje.
function openNumber(input){
  if(!showTouch("number", input, {input}))return;
  const label=input.closest("label");
  $("numberTitle").textContent = label?.childNodes[0]?.textContent.trim() || "Editar parámetro";
  const draft=$("numberDraft");
  draft.value = input.value;
  $("numberError").textContent = "";
  const allowDecimal=input.step === "any" || (input.step !== "" && !Number.isInteger(Number(input.step)));
  const allowSign=input.id === "factor";
  touch.allowDecimal = allowDecimal;
  touch.allowSign = allowSign;
  $("numberPad").querySelector('[data-number-key="decimal"]').disabled = !allowDecimal;
  $("numberPad").querySelector('[data-number-key="sign"]').disabled = !allowSign;
  draft.focus({preventScroll:true});
  draft.select();
}
document.querySelectorAll("#dashboard input[type=number]").forEach(input=>{
  input.addEventListener("click", ()=>openNumber(input));
});
$("travelTime").addEventListener("input", ()=>{tramoCargado = true;});
function keyDraft(key){
  if(touch?.kind !== "number")return;
  const draft=$("numberDraft");
  const current=draft.value, start=draft.selectionStart ?? current.length, end=draft.selectionEnd ?? start;
  let next=current, caret=start;
  if(key === "clear"){
    next = "";
    caret = 0;
  }
  else if(key === "back"){
    const from=start === end?Math.max(0, start - 1):start;
    next = current.slice(0, from) + current.slice(end);
    caret = from;
  }else if(key === "sign"){
    if(!touch.allowSign)return;
    next = current.startsWith("-")?current.slice(1):"-" + current;
    caret = next.length;
  }else{
    if(key === "decimal"){
      if(!touch.allowDecimal)return;
      key = ".";
    }
    next = current.slice(0, start) + key + current.slice(end);
    caret = start + key.length;
  }
  const pattern=touch.allowDecimal?/^-?\d*(?:\.\d*)?$/:/^-?\d*$/;
  if(!pattern.test(next) || (!touch.allowSign && next.startsWith("-")))return;
  draft.value = next;
  draft.focus({preventScroll:true});
  draft.setSelectionRange(caret, caret);
  $("numberError").textContent = "";
}
$("numberPad").addEventListener("pointerdown", e=>{
  if(e.target.closest("button"))e.preventDefault(); // conserva el cursor del campo
});
$("numberPad").addEventListener("click", e=>{
  const b=e.target.closest("[data-number-key]");
  if(b && !b.disabled)keyDraft(b.dataset.numberKey);
});
// Validar el borrador antes de escribirlo en el campo de la prueba.
function numberError(input, value){
  if(value === "")return "Introduce un valor numérico.";
  const n=Number(value);
  if(!Number.isFinite(n))return "Introduce un número válido.";
  if(input.id === "factor" && (Math.abs(n) < .01 || Math.abs(n) > 1000000))
  return "El factor debe tener una magnitud entre 0,01 y 1.000.000.";
  const probe=input.cloneNode();
  probe.value = value;
  if(probe.value === "" || !probe.validity.valid){
    if(probe.validity.rangeUnderflow || probe.validity.rangeOverflow)
    return "Valor permitido: " + input.min + " a " + input.max + ".";
    return "Respeta el incremento permitido (" + (input.step || "1") + ").";
  }
  return "";
}
function applyNumber(){
  if(touch?.kind !== "number")return;
  if(token !== touch.session){
    hideTouch(false);
    return;
  }
  const input=touch.input, value=$("numberDraft").value.trim().replace(",", ".");
  const error=numberError(input, value);
  if(error){
    $("numberError").textContent = error;
    return;
  }
  input.value = value;
  if(input.id === "travelTime")tramoCargado = true;
  if(motorFields.includes(input.id))actualizarPatron();
  if(doseFields.includes(input.id))actualizarDosis();
  hideTouch();
}
$("numberCancel").addEventListener("click", ()=>hideTouch());
$("numberAccept").addEventListener("click", applyNumber);
$("numberDraft").addEventListener("keydown", e=>{
  if(e.key === "Enter"){
    e.preventDefault();
    applyNumber();
  }
});
document.addEventListener("keydown", e=>{
  if(e.key === "Escape" && touch){
    e.preventDefault();
    hideTouch();
  }
});

$("stop").addEventListener("click", ()=>{
  hideTouch(false); // STOP cancela inmediatamente las operaciones pendientes.
  execute("stop");
});
document.querySelectorAll("[data-action]").forEach(b=>b.addEventListener("click", ()=>{
  if(!token || touch || running || b.disabled)return;
  const action=b.dataset.action;
  let d={};
  if(action === "calibrar"){
    const error=numberError($("factor"), $("factor").value);
    if(error){ put("notice", error); return; }
    d.factor = num("factor");
  }else if(action === "guardar_carro"){
    const error=numberError($("speed"), $("speed").value);
    if(error){ put("notice", error); return; }
    d = {pwm:num("speed"), invertir:num("carInvert")};
  }else if(action === "guardar_tramo"){
    const error=numberError($("travelTime"), $("travelTime").value);
    if(error){ put("notice", error); return; }
    d.tiempo_tramo_s = num("travelTime");
  }else if(action === "agitador"){
    const error=numberError($("agPwm"), $("agPwm").value);
    if(error){ errorAgitacion(error); return; }
    // Ensayo corto independiente, usa el comando TESTDC disponible en V2.
    d = {canal:num("channel"), sentido:num("agDirection"), pwm:num("agPwm"), ms:2000};
  }else if(["guardar_motor", "patron", "conjunto"].includes(action)){
    const campos = action === "patron" ? agFields : motorFields;
    for(const id of campos){
      if(["direction", "agDirection", "agMode"].includes(id))continue;
      const error=numberError($(id), $(id).value);
      if(error){
        if (agActions.includes(action)) errorAgitacion(error);
        else put("notice", error);
        return;
      }
    }
    d = motorDatos();
    if (action === "patron"){
      // No enviar campos del tornillo o del retardo de la prueba conjunta.
      for (const k of ["dir_tornillo", "pasos", "spr", "pps", "retardo_ms"]) delete d[k];
    }
  }else if(action === "experimentar"){
    const campos=["spr","pps","agPwm","duration","agPause","agInterval", "expTarget","expTolerance","expPrime",
      ...(num("expMode")===1?["expCut","expLimit","expTail"]:["revs"])];
    for(const id of campos){
      const error=numberError($(id),$(id).value);
      if(error){expError=error;put("expStatus",error,"off");return;}
    }
    d=experimentData();
    if(d.limite_pasos<1 || d.corte_g>d.objetivo_g || d.tolerancia_g>d.objetivo_g ||
       d.limite_pasos+d.cola_pasos>1000000 || d.intervalo_ms<intervaloMinimo(d)){
      expError="Comprueba límites, objetivo, corte, tolerancia y tiempos del patrón.";
      put("expStatus",expError,"off");return;
    }
  }else if(action === "guardar_perfil"){
    for(const id of doseFields){
      if(id === "doseMode" || $(id).disabled)continue;
      const error=numberError($(id), $(id).value);
      if(error){ put("doseFeedback", error, "off"); return; }
    }
    d = doseDatos();
    if(!doseSpr() || loadedDoseSpr !== doseSpr() || d.limite_pasos < 1 || d.limite_pasos+d.cola_pasos > 1000000 ||
       d.corte_g > d.objetivo_g || d.tolerancia_g > d.objetivo_g){
      put("doseFeedback", "Comprueba el objetivo, corte, tolerancia y límites de pulsos.", "off"); return;
    }
  }else if(["aplicar_perfil","probar_dosis"].includes(action)){
    d.canal = num("channel");
  }else if(action === "velocidad"){
    d.pwm = num("speed");
  }else if(action === "tornillo"){
    for(const id of ["spr", "revs", "pps"]){
      const error=numberError($(id), $(id).value);
      if(error){ put("notice", error); return; }
    }
    d = {canal:num("channel"), sentido:num("direction"), spr:num("spr"),
         pasos:Math.round(num("revs") * num("spr")), pps:num("pps")};
  }
  if (["armar", "tara", "probar_dosis", "experimentar", ...saveActions].includes(action)){
    if(action !== "armar")d.confirmar = true;
    confirmAction(action, d, b);
    return;
  }
  execute(action, d);
}));
