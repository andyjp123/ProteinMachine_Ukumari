'use strict';
const screen = document.getElementById('screen');
const steps = document.getElementById('steps');
const notice = document.getElementById('notice');
const connection = document.getElementById('connection');
const connLabel = document.getElementById('connection-label');
const icons = {
  arrow:'→', back:'←', check:'✓', cup:'', lock:'', milk:'', qr:''
};
let state = null, localStep = 'bienvenida', flavor = null, milk = null;
let viewKey = '', busy = false, noticeTimer, latestFetch = 0;
const cash = cents => '$' + (cents / 100).toFixed(2);
const prettyMilk = value => value ? 'Con leche' : 'Sin leche';
const asset = name => '/static/assets/' + name + '.webp';
const btn = (label, action, classes='primary', disabled=false) => '<button type="button" class="'+classes+'" data-action="'+action+'" '+(disabled?'disabled':'')+'>'+label+'</button>';
const showError = message => { notice.textContent=message; notice.hidden=false; clearTimeout(noticeTimer); noticeTimer=setTimeout(()=>notice.hidden=true,5200); };
const flags = (label, active) => '<span class="sensor '+(active?'active':'')+'"><span class="dot"></span>'+label+'</span>';
const safeText = text => String(text).replace(/[&<>"']/g, ch=>({'&':'&amp;','<':'&lt;','>':'&gt;','"':'&quot;',"'":'&#39;'}[ch]));
const sensors = () => '<div class="sensors">'+flags(state.vaso?'Vaso detectado':'Sin vaso',state.vaso)+flags(state.puerta_cerrada?'Puerta cerrada':'Puerta abierta',state.puerta_cerrada)+'</div>';
const pill = (label, active) => '<span class="pill '+(active?'ok':'')+'">'+(active?'✓ ':'')+label+'</span>';
const stageLabels = ['Elige','Paga','Coloca','Prepara','Recoge'];
const stageMap = {bienvenida:-1,seleccion:0,pago:1,vaso:2,preparando:3,recoger:4,retorno:4,error:3};
const productImage = id => asset(id==='chocolate'?'chocolate':'vanilla');
function page() {return state.paso==='inicio'?localStep:state.paso}
function updateSteps(p) {
  const n=stageMap[p];
  steps.innerHTML=stageLabels.map((label,i)=>'<span class="step '+(i===n?'current':i<n?'done':'')+'"><i>'+(i<n?'✓':i+1)+'</i><span>'+label+'</span></span>').join('');
}
function welcome() {
  return '<section class="welcome view"><div class="hero-copy"><p class="eyebrow">ESTACIÓN DE PROTEÍNA</p><h1>Tu batido.<br><em>Tu momento.</em></h1><p class="lede">Elige tu sabor y disfruta un batido preparado al instante.</p>'+btn('Pulsa para continuar <span>→</span>','continuar','primary hero-button')+'</div><div class="hero-art"><div class="halo"></div><img src="'+asset('bear')+'" alt="Emblema de oso UKUMARI"><div class="art-caption">UKUMARI</div><div class="art-sub">BEAR AND PROUD</div></div></section>';
}
function selection(){
  const items=Object.entries(state.sabores).map(([id,p])=>'<button type="button" class="product '+id+' '+(flavor===id?'chosen':'')+'" data-action="sabor:'+id+'" aria-pressed="'+(flavor===id)+'"><div class="photo"><img src="'+productImage(id)+'" alt="Batido de '+p.nombre.toLowerCase()+'"><span class="choice">'+(flavor===id?'✓':'')+'</span></div><div class="product-info"><strong>'+p.nombre+'</strong><span>'+cash(p.centavos)+'</span></div></button>').join('');
  const price=flavor?cash(state.sabores[flavor].centavos):'—';
  return '<section class="view selection"><div class="selection-left"><div class="section-head"><div><p class="eyebrow">A TU GUSTO</p><h1>Elige tu batido</h1></div>'+btn('← Inicio','inicio','secondary compact')+'</div><div class="products">'+items+'</div></div><aside class="panel order-panel"><div><p class="eyebrow">PERSONALIZA</p><h2>¿Con leche?</h2><p>Elige la base de tu bebida.</p></div><div class="milk-options">'+btn('<span class="milk-mark water"></span><span>Sin leche<small>Con agua</small></span><i>'+(milk===false?'✓':'')+'</i>','leche:no','option '+(milk===false?'chosen':''))+btn('<span class="milk-mark milk"></span><span>Con leche<small>Base con leche</small></span><i>'+(milk===true?'✓':'')+'</i>','leche:si','option '+(milk===true?'chosen':''))+'</div><div class="total"><span>Total de prueba</span><strong>'+price+'</strong></div>'+btn('Continuar al pago <span>→</span>','pedido','primary',!flavor||milk===null)+'</aside></section>';
}
function orderSummary() {
  const p=state.pedido;
  return '<div class="order-line"><img src="'+productImage(p.sabor)+'" alt=""><div><strong>'+p.nombre+'</strong><small>'+prettyMilk(p.leche)+'</small></div><b>'+cash(p.centavos)+'</b></div>';
}
function payment(){
  return '<section class="view payment"><div class="payment-copy"><p class="eyebrow">TU PEDIDO</p><h1>Escanea y paga</h1><p class="lede">Usa la cámara de tu teléfono para abrir el enlace de pago de prueba.</p><div class="panel receipt">'+orderSummary()+'<div class="total"><span>Total</span><strong>'+cash(state.pedido.centavos)+'</strong></div></div><div class="wait"><span class="pulse-dot"></span> Esperando confirmación de pago…</div>'+btn('← Cambiar pedido','cancelar','secondary compact')+'</div><aside class="panel qr-panel"><span class="pill">PAGO DE PRUEBA</span><div class="qr-square"><canvas id="qr" role="img" aria-label="Código QR de pago de demostración"></canvas></div><p>No se cobrará dinero.</p>'+btn('Simular pago confirmado <span>→</span>','pagar','primary')+'<a id="pay-link" class="small-link" target="_blank" rel="noopener">Abrir enlace de prueba</a></aside></section>';
}
function machineArt(kind){
  if(kind==='recoger')return '<div class="machine pickup"><div class="machine-head"><span></span><span></span><span></span></div><div class="chamber '+(state.puerta_cerrada?'closed':'open')+'"><div class="door"><i></i></div><div class="cupgroup '+(!state.vaso?'empty':'')+'"><div class="shaker"><div class="liquid '+(state.pedido?.sabor==='vainilla'?'vanilla':'choco')+'"></div><div class="cup-rim"></div></div><div class="platform"></div></div></div><div class="machine-base"></div><span class="machine-label">ESTACIÓN DE RECOLECCIÓN</span></div>';
  return '<div class="machine placing"><div class="machine-head"><span></span><span></span><span></span></div><div class="chamber '+(state.puerta_cerrada?'closed':'open')+'"><div class="door"><i></i></div><div class="cupgroup '+(state.vaso?'detected':'ghost')+'"><div class="down-arrow">↓</div><div class="shaker"><div class="cup-rim"></div></div><div class="platform"></div></div></div><div class="machine-base"></div><span class="machine-label">CARRO TRANSPORTADOR</span></div>';
}
function cup(){
  const closed=state.puerta_cerrada, hasCup=state.vaso;
  const title=hasCup?'Cierra la puerta':closed?'Abre la puerta':'Coloca tu vaso';
  const desc=hasCup?'El vaso ha sido detectado. Cierra la puerta para iniciar la preparación.':closed?'Abre la puerta de carga para acceder al carro transportador.':'Coloca el vaso sobre el carro. Asegúrate de que quede centrado.';
  return '<section class="view action-view"><div class="instruction"><span class="pill ok">✓ PAGO DE PRUEBA CONFIRMADO</span><h1>'+title+'</h1><p class="lede">'+desc+'</p>'+sensors()+'<div class="panel controls"><p class="eyebrow">CONTROLES DE SIMULACIÓN</p>'+(closed?btn('Simular apertura de puerta <span>→</span>','abrir'):hasCup?btn('Simular cierre e iniciar <span>→</span>','cerrar'):btn('Simular vaso colocado <span>→</span>','colocar'))+(!closed&&hasCup?btn('Simular retirar vaso','retirar','secondary compact'):'')+'</div></div><div class="machine-zone">'+machineArt('vaso')+'</div></section>';
}
const stageDetails={
  liquido:['Preparando tu base líquida','Dispensando el agua de tu batido.','LIQUIDO'],
  hacia_polvo:['Transportando tu vaso','El carro se desplaza a la estación del sabor.','TRANSPORTE'],
  polvo:['Dosificando tu polvo','Simulando el suministro de proteína.','POLVO'],
  hacia_entrega:['Transportando a recolección','Tu bebida se acerca a la zona de entrega.','TRANSPORTE'],
  entrega:['Finalizando tu pedido','Comprobando la llegada a la estación de recolección.','ENTREGA']
};
function preparation(){
  return '<section class="view preparing"><div class="prep-copy"><div class="pill ok">✓ PEDIDO EN PREPARACIÓN</div><h1 id="prep-title"></h1><p id="prep-desc" class="lede"></p><div class="prep-track" id="prep-track"></div><div class="warning"><span>!</span> Mantén la puerta cerrada hasta que termine.</div><button type="button" class="small-link danger" data-action="abrir">Simular apertura durante el ciclo (prueba de fallo)</button></div><div class="progress-zone"><div class="progress-ring" id="ring"><div class="ring-inner"><div class="liquid-wave"></div><div class="shaker mini"><div class="cup-rim"></div></div><strong id="percent">0%</strong><small id="ring-stage">PREPARANDO</small></div></div><div class="transport"><div class="rail"></div><div class="station-dots"><span>5</span><span>4</span><span>3</span><span>2</span><span>1</span></div><div class="carriage" id="carriage"><i></i></div></div><p id="rail-label" class="rail-label">Carro transportador virtual</p></div></section>';
}
function updatePreparation(){
  const d=stageDetails[state.etapa]||stageDetails.liquido;
  let title=d[0],desc=d[1];
  if(state.etapa==='liquido'&&state.pedido.leche){title='Preparando tu base con leche';desc='Simulación de la base líquida; leche aún no integrada.'}
  document.getElementById('prep-title').textContent=title;
  document.getElementById('prep-desc').textContent=desc;
  document.getElementById('ring').style.setProperty('--pct',state.avance+'%');
  document.getElementById('percent').textContent=state.avance+'%';
  document.getElementById('ring-stage').textContent=d[2];
  const current = ['liquido','hacia_polvo','polvo','hacia_entrega','entrega'].indexOf(state.etapa);
  const active = current<2?0:current===2?1:2;
  document.getElementById('prep-track').innerHTML=['Base líquida','Proteína','Recolección'].map((t,i)=>'<div class="prep-item '+(i<active?'done':i===active?'active':'')+'"><i>'+(i<active?'✓':i+1)+'</i><span>'+t+'</span></div>').join('');
  const pos=state.estacion;
  const target=state.etapa==='hacia_polvo'?state.pedido.estacion:state.etapa==='hacia_entrega'||state.etapa==='entrega'?1:state.etapa==='polvo'?state.pedido.estacion:5;
  let indicator = pos!==null?pos:target;
  document.getElementById('carriage').style.left=(5-indicator)/4*100+'%';
  document.getElementById('rail-label').textContent=pos===null?'Carro en movimiento · simulación':'Carro en estación '+pos+' · simulación';
}
function pickup(){
  const hasCup=state.vaso,closed=state.puerta_cerrada;
  let title=hasCup?'¡Tu batido está listo!':'¡Gracias por elegir UKUMARI!';
  let desc=hasCup?(closed?'Abre la puerta de recolección para retirar tu bebida.':'Retira tu vaso del carro transportador.'):'Cierra la puerta para que el carro regrese al inicio.';
  return '<section class="view action-view"><div class="instruction"><span class="pill ok">✓ PREPARACIÓN FINALIZADA</span><h1>'+title+'</h1><p class="lede">'+desc+'</p>'+orderSummary()+sensors()+'<div class="panel controls"><p class="eyebrow">CONTROLES DE SIMULACIÓN</p>'+(closed?btn('Simular apertura de puerta <span>→</span>','abrir'):hasCup?btn('Simular vaso retirado <span>→</span>','retirar'):btn('Simular cierre de puerta <span>→</span>','cerrar'))+'</div></div><div class="machine-zone">'+machineArt('recoger')+'</div></section>';
}
function returning(){return '<section class="view centered"><div class="success-orb">✓</div><h1>¡Disfruta tu batido!</h1><p class="lede">El carro está regresando a su posición inicial.</p><div class="indeterminate"><i></i></div><p>La pantalla volverá al inicio automáticamente.</p></section>'}
function failure(){return '<section class="view centered"><div class="success-orb error-orb">!</div><h1>Ciclo detenido</h1><p class="lede">'+safeText(state.error)+'</p><p>Esta prueba no representa un cobro ni una parada física.</p>'+btn('Reiniciar demostración','reiniciar')+'</section>'}
const views={bienvenida:welcome,seleccion:selection,pago:payment,vaso:cup,preparando:preparation,recoger:pickup,retorno:returning,error:failure};
function render(force=false){
  if(!state)return;
  const p=page();
  const key=[p,flavor,milk,state.pedido?.token,state.paso==='vaso'||state.paso==='recoger'?state.vaso+'-'+state.puerta_cerrada:''].join('|');
  if(key!==viewKey||force){
    viewKey=key;
    updateSteps(p);
    screen.innerHTML=views[p]();
    if(p==='pago'){
      const url=new URL('/demo-pago',location.origin);url.searchParams.set('token',state.pedido.token);
      document.getElementById('pay-link').href=url.href;
      try {drawQR(document.getElementById('qr'),url.href)} catch(e){showError('No se pudo generar el QR. Usa el enlace de prueba.')}
    }
  }
  if(p==='preparando')updatePreparation();
}
function setState(data){
  const prev=state?.paso;
  state=data;
  if(data.paso==='inicio'&&prev&&prev!=='inicio'){
    if(prev==='pago'){localStep='seleccion'}else{localStep='bienvenida';flavor=null;milk=null}
  }
  connection.classList.remove('offline');connLabel.textContent='Máquina virtual conectada';
  render();
}
function disconnected(){connection.classList.add('offline');connLabel.textContent='Sin conexión con el servidor'}
async function poll(){
  if(busy)return;
  const requested=++latestFetch;
  try {const res=await fetch('/api/estado',{cache:'no-store'});if(!res.ok)throw new Error();const data=await res.json();if(!busy&&requested===latestFetch)setState(data)}
  catch(e){disconnected()}
}
async function act(action,data={}){
  if(busy)return;
  busy=true;++latestFetch;
  try{
    const response=await fetch('/api/accion',{method:'POST',headers:{'Content-Type':'application/json'},body:JSON.stringify({accion:action,...data})});
    const result=await response.json();
    if(!response.ok)throw new Error(result.error||'No se pudo ejecutar la acción.');
    setState(result);
  }catch(e){showError(e.message)}finally{busy=false}
}
screen.addEventListener('click', e=>{
  const el=e.target.closest('[data-action]');if(!el||el.disabled||busy||!state)return;
  const a=el.dataset.action;
  if(a==='continuar'){localStep='seleccion';render()}
  else if(a==='inicio'){localStep='bienvenida';render()}
  else if(a.startsWith('sabor:')){flavor=a.split(':')[1];render()}
  else if(a.startsWith('leche:')){milk=a.endsWith('si');render()}
  else if(a==='pedido')act('pedido',{sabor:flavor,leche:milk});
  else if(a==='pagar')act('pagar',{token:state.pedido.token});
  else if(a==='abrir'||a==='cerrar')act('puerta',{cerrada:a==='cerrar'});
  else if(a==='colocar'||a==='retirar')act('vaso',{presente:a==='colocar'});
  else if(a==='cancelar')act('cancelar');
  else if(a==='reiniciar')act('reiniciar');
});
document.getElementById('full').addEventListener('click',()=>{if(document.fullscreenElement)document.exitFullscreen();else document.documentElement.requestFullscreen?.().catch(()=>showError('La pantalla completa no está disponible. Usa F11.'))});
poll();setInterval(poll,400);
