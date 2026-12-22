"use strict";
const $ = id => document.getElementById(id);
const names = ["Chocolate", "Vainilla", "Leche"], axes = ["X","Y","Z"];
const stations = ["Entrega","Leche","Vainilla","Chocolate","Agua"];
const sensorNames = {carga:"Puerta de carga", entrega:"Puerta de entrega", vaso:"Vaso", hx:"HX711", ir1:"IR 1",ir2:"IR 2",ir3:"IR 3",ir4:"IR 4",ir5:"IR 5"};
const stage = ["Reposo","Agua","Viaje a polvo","Dosificación","Viaje a entrega","Recoger","Retorno","Transporte manual","Agua manual","Dosis manual","Fallo"];
let token = "", last = null, timer = null, running = false, history = [], seenEvents = "";
function put(id, value, css="") { const el=$(id); el.textContent=value; el.className=css; }
function mark(id, value, yes, no){put(id, value == null ? "—" : value ? yes : no, value == null ? "" : value ? "on" : "off");}
function dir(x) { return x === 1 ? "+" : x === -1 ? "−" : "—"; }
function num(id){ const s=$(id).value.trim(); return s === "" ? null : Number(s); }
async function request(path, data, keepalive=false) {
 const headers = {}; if(token) headers.Authorization="Bearer "+token;
 const opt = {headers, cache:"no-store", keepalive};
 if(data !== undefined){opt.method="POST";headers["Content-Type"]="application/json";opt.body=JSON.stringify(data);}
 const res = await fetch("/api/admin/"+path,opt);
 const json = await res.json();
 if(!res.ok){if(res.status === 401 && token) closeSession("La sesión terminó. Ingresa de nuevo.");throw Error(json.error || "Solicitud rechazada.");}
 return json;
}
function closeSession(message=""){
 token="";last=null;history=[];clearTimeout(timer);
 $("dashboard").hidden=true;$("stop").hidden=true;$("logout").hidden=true;$("login").hidden=false;
 $("loginError").textContent=message;$("pin").focus();
}
$("loginForm").addEventListener("submit", async e=>{
 e.preventDefault();$("loginError").textContent="";
 try{ const res=await request("login",{pin:$("pin").value});token=res.token;$("pin").value="";
 $("dashboard").hidden=false;$("login").hidden=true;$("stop").hidden=false;$("logout").hidden=false;await poll();
 }catch(e){$("loginError").textContent=e.message;}
});
$("logout").addEventListener("click", async ()=>{try{await request("salir",{});}catch(e){}closeSession();});
window.addEventListener("pagehide",()=>{if(token)request("salir",{},true).catch(()=>{});});
document.addEventListener("visibilitychange",()=>{if(document.hidden && token){request("salir",{},true).catch(()=>{});closeSession("Sesión cerrada al abandonar el panel.");}});
for(let i=1;i<=5;i++){
 const el=document.createElement("div");el.className="station";el.id="ir"+i;
 el.innerHTML='<div class="lamp"></div><b>Est. '+i+'</b><small>'+stations[i-1]+'</small><small>D'+(21+2*i)+' · <span id="irval'+i+'">—</span></small>';
 $("rail").append(el);
}
names.forEach((n,i)=>{
 const el=document.createElement("div");el.className="act";
 el.innerHTML='<div><strong>'+axes[i]+' · '+n+'</strong><small>Agitador / tornillo</small></div><div class="value"><div id="ag'+i+'">—</div><div id="step'+i+'">—</div></div>';
 $("motorRows").append(el);
});
for(const [id,name] of Object.entries(sensorNames)){
 const b=document.createElement("button");b.id="sim_"+id;b.textContent=name;
 b.addEventListener("click",()=>{if(last){const value=id.startsWith("ir")?last.ir?.[Number(id[2])-1]:last.simulacion?.[id];if(value!=null)execute("simular",{sensor:id,valor:1-value});}});
 $("switches").append(b);
}
function chart(m){
 const now=Date.now();history.push([now, m]);history=history.filter(([t])=>now-t<30000);
 const c=$("chart"),ctx=c.getContext("2d"),w=c.width,h=c.height;
 ctx.clearRect(0,0,w,h);ctx.strokeStyle="#2c4141";ctx.lineWidth=1;
 for(let i=1;i<4;i++){ctx.beginPath();ctx.moveTo(0,h*i/4);ctx.lineTo(w,h*i/4);ctx.stroke();}
 const vals=history.filter(([,v])=>v!==null).map(([,v])=>v);
 if(!vals.length)return;
 const lo=Math.floor(Math.min(...vals)-1),hi=Math.ceil(Math.max(...vals)+1);
 ctx.strokeStyle="#d9bb85";ctx.lineWidth=2.5;ctx.beginPath();let pen=false;
 for(const [t,v] of history){if(v===null){pen=false;continue;}const x=w*(1-(now-t)/30000),y=h-15-(h-25)*(v-lo)/(hi-lo);if(pen)ctx.lineTo(x,y);else ctx.moveTo(x,y);pen=true;}
 ctx.stroke();ctx.fillStyle="#9fb2af";ctx.font="12px system-ui";ctx.fillText(hi+" g",5,13);ctx.fillText(lo+" g",5,h-2);
}
function render(d){
 last=d;const a=d.act,s=d.seguridad,e=d.estado,ir=d.ir,w=d.peso,live=d.conectado;
 put("source",d.modo==="mega"?"MEGA REAL":"SIMULACIÓN");
 put("connection", live ? (d.modo==="mega"?"Mega conectado · 115200 baudios":"Arduino virtual · datos simulados") : "Telemetría incompleta / sin conexión", live?"on":"off");
 put("armed",e?(e.armado?"ARMADO":"DESARMADO")+" · "+stage[e.etapa]:"Sin datos","status "+(e?.armado?"on":""));
 for(let i=0;i<5;i++){ $("ir"+(i+1)).classList.toggle("detected",ir?.[i]===1);put("irval"+(i+1),ir?ir[i]?"LOW":"HIGH":"—");}
 mark("carga",s?.carga,"Cerrada","Abierta");mark("entrega",s?.entrega,"Cerrada","Abierta");mark("vaso",s?.hx?s.vaso:null,"Detectado","No detectado");mark("hx",s?.hx,"Lectura disponible","Sin lectura");
 put("mass",d.masa?d.masa.instantanea.toFixed(2):"—");put("average",d.masa?d.masa.promedio.toFixed(2):"—");mark("tare",e?.tara,"Realizada","Pendiente");chart(d.masa?.instantanea??null);put("raw",w?.raw_valido?w.raw:"—");mark("calibrated",w?.calibrado,"Configurada","Pendiente");
 put("carriage",a?(a.carro_pwm?"PWM "+a.carro_pwm+" · sentido "+dir(a.carro_dir):"Detenido"):"—",a?.carro_pwm?"value on":"value");
 put("pump",a?(a.bomba?"Relé HIGH · ON":"Relé LOW · OFF"):"—",a?.bomba?"value on":"value");
 for(let i=0;i<3;i++){
 const ag=a?.ag_canal===i&&a.ag_pwm,st=a?.eje_canal===i&&a.eje_activo;
 put("ag"+i,a?(ag?"Agitador · PWM "+a.ag_pwm+" · "+dir(a.ag_dir):"Agitador · OFF"):"Agitador · —",ag?"on":"");
 put("step"+i,a?(st?"Tornillo · ON · "+dir(a.eje_dir):"Tornillo · OFF"):"Tornillo · —",st?"on":"");
 }
 put("steps",a&&a.eje_canal>=0?axes[a.eje_canal]+" · "+a.pasos+" / "+a.objetivo:"—");
 put("turns",a&&a.eje_canal>=0?(a.pasos/a.spr).toFixed(3):"—");
 put("frequency",a?a.pps+" pasos/s":"—");
 const safe=live&&a?.verificado&&s?.carga&&s?.entrega&&ir.reduce((x,y)=>x+y,0)<=1;
 const idle=live&&e?.etapa===0&&!e.banco&&!e.dosis;
 const armed=safe&&idle&&e.armado&&d.autorizado;
 put("interlock",!live?"Sin telemetría completa.":!a.verificado?"Pinout no verificado: solo diagnóstico.":!safe?"Puertas abiertas o conflicto de sensores.":!idle?"Prueba en curso o fallo. Usa STOP.":e.armado?(d.autorizado?"Habilitado. Selecciona una prueba.":"Armado fuera de esta sesión. Usa STOP antes de ARM."):"Comprueba que la zona esté despejada antes de ARM.");
 for(const b of document.querySelectorAll("[data-action]")){
 const action=b.dataset.action;
 b.disabled=running||!live||(action==="armar"?!(safe&&!e.armado&&(idle||e.etapa===10)):["tara","calibrar"].includes(action)?!(idle&&!e.armado&&w.raw_valido&&!w.tarando&&!s.vaso&&(action!=="tara"||w.calibrado)):["velocidad","cero"].includes(action)?!idle:action==="bomba"?!(armed&&s.hx&&s.vaso&&ir[4]&&e.tara):!armed);
 }
 $("simulation").hidden=d.modo!=="virtual";
 for(const id of Object.keys(sensorNames)){const v=id.startsWith("ir")?ir?.[Number(id[2])-1]:d.simulacion?.[id];const b=$("sim_"+id);b.textContent=sensorNames[id]+" · "+(v==null?"—":v?"Activo":"Inactivo");b.classList.toggle("active",v===1);b.disabled=running||v==null;}
 const signature=JSON.stringify(d.eventos);
 if(signature!==seenEvents){seenEvents=signature;$("events").replaceChildren(...d.eventos.map(v=>{const el=document.createElement("div");el.textContent=v;return el;}));$("events").scrollTop=$("events").scrollHeight;}
}
async function poll(){
 if(!token)return;
 try{const d=await request("estado");if(token)render(d);}
 catch(e){if(token){render({modo:last?.modo,conectado:false,ir:null,seguridad:null,estado:null,act:null,peso:null,masa:null,eventos:last?.eventos||[]});put("connection","Conexión interrumpida","off");}}
 finally{if(token)timer=setTimeout(poll,400);}
}
async function execute(action, data={}){
 if(!token || (running&&action!=="stop"))return;
 running=true;
 try{
 await request("accion",{accion:action,...data});put("notice","Comando "+(action==="stop"?"STOP solicitado":"enviado")+". Consulta los eventos y las salidas reportadas.");
 }catch(e){put("notice",e.message);}
 finally{running=false;}
}
$("stop").addEventListener("click",()=>execute("stop"));
document.querySelectorAll("[data-action]").forEach(b=>b.addEventListener("click",()=>{
 const action=b.dataset.action;let d={};
 if(action==="armar"&&!confirm("¿Zona de movimiento despejada y puertas cerradas?"))return;
 if(action==="tara"){if(!confirm("Confirma que la plataforma está completamente vacía."))return;d.confirmar=true;}
 if(action==="calibrar"){if(!confirm("¿Factor obtenido mediante calibración física? Se invalidará la tara anterior."))return;d.factor=num("factor");d.confirmar=true;}
 if(action==="velocidad")d.pwm=num("speed");
 if(action==="agitador"||action==="tornillo"){
 d.canal=num("channel");d.sentido=num("direction");
 if(action==="agitador"){d.pwm=num("agPwm");d.ms=Math.round(num("duration")*1000);}
 else {d.spr=num("spr");d.pasos=Math.round(num("revs")*d.spr);d.pps=num("pps");}
 }
 execute(action,d);
}));
