'use strict';
const screen = document.getElementById('screen');
const steps = document.getElementById('steps');
const notice = document.getElementById('notice');
const connection = document.getElementById('connection');
const connLabel = document.getElementById('connection-label');
const modeLabel = document.getElementById('mode-label');
const modeFooter = document.getElementById('mode-footer');
const testPump = document.getElementById('test-pump');
const homeBtn = document.getElementById('home-btn');
let state = null, localStep = 'bienvenida', flavor = null;
let viewKey = '', busy = false, noticeTimer, latestFetch = 0, lastAvisoSeq = 0;
const cash = cents => '$' + (cents / 100).toFixed(2);
const asset = name => '/static/assets/' + name + '.webp';
const btn = (label, action, classes='primary', disabled=false) => '<button type="button" class="' + classes + '" data-action="' + action + '" ' + (disabled?'disabled':'') + '>' + label + '</button>';
const showError = message => {
  notice.textContent = message;
  notice.hidden = false;
  clearTimeout(noticeTimer);
  noticeTimer = setTimeout(()=>notice.hidden = true, 5200);
};
const flags = (label, active) => '<span class="sensor ' + (active?'active':'') + '"><span class="dot"></span>' + label + '</span>';
const safeText = text => String(text).replace(/[&<>"']/g, ch=>({'&':'&amp;', '<':'&lt;', '>':'&gt;', '"':'&quot;', "'":'&#39;'}[ch]));
const sensors = () => '<div class="sensors">' + flags(state.vaso?'Vaso detectado':'Sin vaso', state.vaso) + '</div>';
const megaSensors = () => {
  const seg=state.mega_seguridad || {};
  return '<div class="sensors">'
    + flags(seg.vaso?'Vaso detectado (HX711)':'Sin vaso', !!seg.vaso)
    + flags(seg.hx?'HX711 OK':'HX711 sin señal', !!seg.hx)
    + flags(state.mega_verificado?'Verificaciones OK':'Verificaciones pendientes', !!state.mega_verificado)
    + flags(state.mega_ir_conflicto?'Conflicto IR':(state.estacion !== null?'Estación ' + state.estacion:'Entre estaciones'), !state.mega_ir_conflicto && state.estacion === 5)
    + '</div>';
};
const megaCheckList = items => items.length
  ? '<div class="panel" style="margin-top:12px;font-size:.9rem"><p class="eyebrow">REQUISITOS PENDIENTES</p><ul style="margin:6px 0 0 18px;padding:0;line-height:1.5">'
    + items.map(t=>'<li>' + safeText(t) + '</li>').join('')
    + '</ul></div>'
  : '';
const stageLabels = ['Elige', 'Paga', 'Coloca', 'Prepara', 'Recoge'];
const stageMap = {bienvenida:-1, seleccion:0, pago:1, vaso:2, armando:2, preparando:3, recoger:4, retorno:4, error:3};
const productImage = id => asset(({chocolate:'chocolate', vainilla:'vanilla', fresa:'strawberry'})[id] || 'chocolate');
// Elegir la pantalla local o la etapa publicada por el servidor.
function page() {
  return state.paso === 'inicio'?localStep:state.paso
}
function updateSteps(p) {
  const n=stageMap[p];
  steps.innerHTML = stageLabels.map((label, i)=>'<span class="step ' + (i === n?'current':i < n?'done':'') + '"><i>' + (i < n?'✓':i + 1) + '</i><span>' + label + '</span></span>').join('');
}
function welcome() {
  return '<section class="welcome view"><div class="hero-copy"><p class="eyebrow">ESTACIÓN DE PROTEÍNA</p><h1>Tu batido.<br><em>Tu momento.</em></h1><p class="lede">Elige tu sabor y disfruta un batido preparado al instante.</p>' + btn('Pulsa para continuar <span>→</span>', 'continuar', 'primary hero-button') + '</div><div class="hero-art"><div class="halo"></div><img src="' + asset('bear') + '" alt="Emblema de oso UKUMARI"><div class="art-caption">UKUMARI</div><div class="art-sub">BEAR AND PROUD</div></div></section>';
}
// Mostrar los sabores y las opciones habilitadas por el ciclo.
function selection(){
  const items=Object.entries(state.sabores).map(([id, p])=>'<button type="button" class="product ' + id + ' ' + (flavor === id?'chosen':'') + '" data-action="sabor:' + id + '" aria-pressed="' + (flavor === id) + '"><div class="photo"><img src="' + productImage(id) + '" alt="Batido de ' + p.nombre.toLowerCase() + '"><span class="choice">' + (flavor === id?'✓':'') + '</span></div><div class="product-info"><strong>' + p.nombre + '</strong><span>' + cash(p.centavos) + '</span></div></button>').join('');
  const price=flavor?cash(state.sabores[flavor].centavos):'—';
  const totalLabel=state.stripe?(state.stripe_modo === 'real'?'Total':'Total (prueba Stripe)'):'Total de prueba';
  let bloqueado=false;
  let extraMega='';
  let faltanPedido=[];
  if(state.mega){
    faltanPedido = [...(state.mega_faltan || [])];
    if(flavor){
      const est=String(state.sabores[flavor].estacion);
      if(!state.mega_perfiles?.[est])faltanPedido.push('Perfil de ' + state.sabores[flavor].nombre + ' (est. ' + est + ') sin calibrar en RAM.');
    }
    if(!state.conectado || state.bomba_activa || faltanPedido.length)bloqueado = true;
    extraMega = megaCheckList(faltanPedido);
  }
  const btnText=state.mega && faltanPedido.length?'Máquina no lista':(state.mega && !state.conectado)?'Esperando Mega…':state.bomba_activa?'Bomba en curso…':'Continuar al pago <span>→</span>';
  return '<section class="view selection"><div class="section-head"><div><h1>Elige tu batido</h1><p>Todos los sabores se preparan con agua.</p></div>' + btn('← Inicio', 'inicio', 'secondary compact') + '</div><div class="products">' + items + '</div>' + extraMega + '<div class="checkout-bar"><div class="selection-total"><span>' + totalLabel + '</span><strong>' + price + '</strong></div>' + btn(btnText, 'pedido', 'primary', !flavor || bloqueado) + '</div></section>';
}
function orderSummary() {
  const p=state.pedido;
  return '<div class="order-line"><img src="' + productImage(p.sabor) + '" alt=""><div><strong>' + p.nombre + '</strong><small>Con agua</small></div><b>' + cash(p.centavos) + '</b></div>';
}
// Mostrar el QR y el estado de pago del pedido vigente.
function payment(){
  if(state.stripe){
    const real=state.stripe_modo === 'real';
    const badge=real?'PAGO CON STRIPE':'STRIPE · MODO PRUEBA';
    const desc=real?'Usa la cámara de tu teléfono para completar el pago con tarjeta.':'Usa la cámara de tu teléfono para abrir Stripe Checkout en modo prueba (sin cargo real).';
    const nota=real?'El ciclo inicia al confirmarse el pago.':'Modo prueba: usa una tarjeta de prueba de Stripe.';
    const enlacePrueba=(!real && state.qr_listo)?'<a class="small-link" href="/abrir-pago?token=' + encodeURIComponent(state.pedido.token) + '" target="_blank" rel="noopener">Abrir Stripe de prueba aquí</a>':'';
    return '<section class="view payment"><div class="payment-copy"><p class="eyebrow">TU PEDIDO</p><h1>Escanea y paga</h1><p class="lede">' + desc + '</p><div class="panel receipt">' + orderSummary() + '<div class="total"><span>Total</span><strong>' + cash(state.pedido.centavos) + '</strong></div></div><div class="wait"><span class="pulse-dot"></span> ' + (state.qr_listo?'Esperando confirmación de Stripe…':'Creando sesión de pago en Stripe…') + '</div>' + btn('← Cambiar pedido', 'cancelar', 'secondary compact') + '</div><aside class="panel qr-panel"><span class="pill">' + badge + '</span><div class="qr-square" id="qr-box"></div><p>' + nota + '</p>' + enlacePrueba + '</aside></section>';
  }
  return '<section class="view payment"><div class="payment-copy"><p class="eyebrow">TU PEDIDO</p><h1>Escanea y paga</h1><p class="lede">Usa la cámara de tu teléfono para abrir el enlace de pago de prueba.</p><div class="panel receipt">' + orderSummary() + '<div class="total"><span>Total</span><strong>' + cash(state.pedido.centavos) + '</strong></div></div><div class="wait"><span class="pulse-dot"></span> Esperando confirmación de pago…</div>' + btn('← Cambiar pedido', 'cancelar', 'secondary compact') + '</div><aside class="panel qr-panel"><span class="pill">PAGO DE PRUEBA</span><div class="qr-square"><canvas id="qr" role="img" aria-label="Código QR de pago de demostración"></canvas></div><p>No se cobrará dinero.</p>' + btn('Simular pago confirmado <span>→</span>', 'pagar', 'primary') + '<a id="pay-link" class="small-link" target="_blank" rel="noopener">Abrir enlace de prueba</a></aside></section>';
}
function machineArt(kind){
  const liquid = ({chocolate:'choco', vainilla:'vanilla', fresa:'strawberry'})[state.pedido?.sabor] || 'choco';
  if(kind === 'recoger')return '<div class="machine pickup"><div class="machine-head"><span></span><span></span><span></span></div><div class="chamber"><div class="cupgroup ' + (!state.vaso?'empty':'') + '"><div class="shaker"><div class="liquid ' + liquid + '"></div><div class="cup-rim"></div></div><div class="platform"></div></div></div><div class="machine-base"></div><span class="machine-label">ESTACIÓN DE RECOLECCIÓN</span></div>';
  return '<div class="machine placing"><div class="machine-head"><span></span><span></span><span></span></div><div class="chamber"><div class="cupgroup ' + (state.vaso?'detected':'ghost') + '"><div class="down-arrow">↓</div><div class="shaker"><div class="cup-rim"></div></div><div class="platform"></div></div></div><div class="machine-base"></div><span class="machine-label">CARRO TRANSPORTADOR</span></div>';
}
// Indicar la colocación del vaso antes de la preparación.
function cup(){
  if(state.mega){
    const faltan=state.mega_iniciar_faltan || [];
    const listo=faltan.length === 0;
    const title=listo?'Todo listo para iniciar':'Coloca tu vaso';
    const desc=listo?'El vaso está confirmado por el HX711 y la máquina cumple las condiciones. Pulsa para armar e iniciar el ciclo.':'Coloca el vaso sobre el carro transportador (celda HX711) y asegúrate de que quede centrado.';
    return '<section class="view action-view"><div class="instruction"><span class="pill ok">✓ PAGO CONFIRMADO</span><h1>' + title + '</h1><p class="lede">' + desc + '</p>' + megaSensors() + megaCheckList(faltan) + '<div class="panel controls"><p class="eyebrow">SENSORES REALES UKUMARIMEGA V2</p>' + btn('Armar e iniciar máquina <span>→</span>', 'iniciar_mega', 'primary', !listo) + btn('Detener (STOP)', 'stop', 'secondary compact') + '</div></div><div class="machine-zone">' + machineArt('vaso') + '</div></section>';
  }
  return '<section class="view action-view"><div class="instruction"><span class="pill ok">✓ PAGO DE PRUEBA CONFIRMADO</span><h1>Coloca tu vaso</h1><p class="lede">Coloca el vaso sobre el carro transportador y asegúrate de que quede centrado. La preparación empieza cuando se detecte.</p>' + sensors() + '<div class="panel controls"><p class="eyebrow">CONTROL DE SIMULACIÓN</p>' + btn('Simular vaso colocado <span>→</span>', 'colocar') + '</div></div><div class="machine-zone">' + machineArt('vaso') + '</div></section>';
}
function arming(){
  return '<section class="view centered"><div class="indeterminate"><i></i></div><h1>Armando UkumariMega…</h1><p class="lede">Esperando confirmación <code>ARM OK</code> antes de iniciar el ciclo.</p>' + btn('Cancelar / STOP', 'stop', 'secondary compact') + '</section>';
}
const stageDetails={
  liquido:['Preparando tu base líquida', 'Dispensando el agua de tu batido.', 'LIQUIDO'],
  hacia_polvo:['Transportando tu vaso', 'El carro se desplaza a la estación del sabor.', 'TRANSPORTE'],
  polvo:['Dosificando tu polvo', 'Simulando el suministro de proteína.', 'POLVO'],
  hacia_entrega:['Transportando a recolección', 'Tu bebida se acerca a la zona de entrega.', 'TRANSPORTE'],
  entrega:['Finalizando tu pedido', 'Comprobando la llegada a la estación de recolección.', 'ENTREGA']
};
function preparation(){
  const pillText=state.mega?'✓ PREPARANDO EN MÁQUINA':'✓ PEDIDO EN PREPARACIÓN';
  const abortAction=state.mega?'stop':'retirar';
  const abortText=state.mega?'Detener ciclo (STOP)':'Simular pérdida del vaso (prueba de fallo)';
  return '<section class="view preparing"><div class="prep-copy"><div class="pill ok">' + pillText + '</div><h1 id="prep-title"></h1><p id="prep-desc" class="lede"></p><div class="prep-track" id="prep-track"></div><div class="warning"><span>!</span> No retires el vaso hasta que termine.</div><button type="button" class="small-link danger" data-action="' + abortAction + '">' + abortText + '</button></div><div class="progress-zone"><div class="progress-ring" id="ring"><div class="ring-inner"><div class="liquid-wave"></div><div class="shaker mini"><div class="cup-rim"></div></div><strong id="percent">0%</strong><small id="ring-stage">PREPARANDO</small></div></div><div class="transport"><div class="rail"></div><div class="station-dots"><span>5</span><span>4</span><span>3</span><span>2</span><span>1</span></div><div class="carriage" id="carriage"><i></i></div></div><p id="rail-label" class="rail-label">Carro transportador</p></div></section>';
}
// Actualizar el progreso visual con las etapas recibidas del servidor.
function updatePreparation(){
  const d=stageDetails[state.etapa] || stageDetails.liquido;
  let title=d[0], desc=d[1];
  if(state.mega && state.etapa === 'polvo'){
    desc = 'Suministrando proteína en la estación del sabor.';
  }
  document.getElementById('prep-title').textContent = title;
  document.getElementById('prep-desc').textContent = desc;
  document.getElementById('ring').style.setProperty('--pct', state.avance + '%');
  document.getElementById('percent').textContent = state.avance + '%';
  document.getElementById('ring-stage').textContent = d[2];
  const current=['liquido', 'hacia_polvo', 'polvo', 'hacia_entrega', 'entrega'].indexOf(state.etapa);
  const active=current < 2?0:current === 2?1:2;
  document.getElementById('prep-track').innerHTML = ['Base líquida', 'Proteína', 'Recolección'].map((t, i)=>'<div class="prep-item ' + (i < active?'done':i === active?'active':'') + '"><i>' + (i < active?'✓':i + 1) + '</i><span>' + t + '</span></div>').join('');
  const pos=state.estacion;
  const target=state.etapa === 'hacia_polvo'?state.pedido.estacion:state.etapa === 'hacia_entrega' || state.etapa === 'entrega'?1:state.etapa === 'polvo'?state.pedido.estacion:5;
  const indicator=pos !== null?pos:target;
  document.getElementById('carriage').style.left = (5 - indicator) / 4 * 100 + '%';
  let extra='';
  if(state.bomba_activa)extra += ' · Bomba activa';
  if(state.mega && state.mega_masa && typeof state.mega_masa.promedio === 'number')extra += ' · ' + state.mega_masa.promedio.toFixed(1) + ' g';
  document.getElementById('rail-label').textContent = state.mega
    ?((pos === null?'Carro en movimiento':'Carro en estación ' + pos) + extra)
    :(pos === null?'Carro en movimiento · simulación':'Carro en estación ' + pos + ' · simulación');
}
// Indicar la llegada a la estación de recogida.
function pickup(){
  if(state.mega){
    const seg=state.mega_seguridad || {};
    const esperandoHome=!!state.mega_esperando_home;
    const puedeHome=esperandoHome && state.conectado && !!state.mega_verificado && !state.mega_ir_conflicto && !seg.vaso;
    const title=esperandoHome?'¡Gracias por elegir UKUMARI!':'¡Tu batido está listo!';
    const desc=esperandoHome
      ?'Retorno automático deshabilitado. Retira el vaso y envía el carro a la estación 5 (HOME).'
      :'Retira tu vaso de la estación de recolección. Una vez retirado, el carro regresará a su posición inicial.';
    const controles=esperandoHome
      ?btn('Enviar carro a estación 5 (HOME)', 'home_mega', 'primary', !puedeHome) + btn('Volver al inicio', 'cerrar_pedido', 'secondary compact')
      :btn('Detener (STOP)', 'stop', 'secondary compact');
    return '<section class="view action-view"><div class="instruction"><span class="pill ok">✓ PREPARACIÓN FINALIZADA</span><h1>' + title + '</h1><p class="lede">' + desc + '</p>' + orderSummary() + megaSensors() + '<div class="panel controls"><p class="eyebrow">ENTREGA REAL (SENSORES)</p>' + controles + '</div></div><div class="machine-zone">' + machineArt('recoger') + '</div></section>';
  }
  return '<section class="view action-view"><div class="instruction"><span class="pill ok">✓ PREPARACIÓN FINALIZADA</span><h1>¡Tu batido está listo!</h1><p class="lede">Retira tu vaso de la estación de recolección. Una vez retirado, el carro regresará a su posición inicial.</p>' + orderSummary() + sensors() + '<div class="panel controls"><p class="eyebrow">CONTROL DE SIMULACIÓN</p>' + btn('Simular vaso retirado <span>→</span>', 'retirar') + '</div></div><div class="machine-zone">' + machineArt('recoger') + '</div></section>';
}
function returning(){
  return '<section class="view centered"><div class="success-orb">✓</div><h1>¡Disfruta tu batido!</h1><p class="lede">El carro está regresando a su posición inicial.</p><div class="indeterminate"><i></i></div><p>La pantalla volverá al inicio automáticamente.</p></section>'
}
function failure(){
  if(state.mega){
    const nota=state.mega_reset
      ?'El Mega se reinició; reinicia el servidor después de revisar la máquina.'
      :'Verifica que la cámara y el riel estén despejados antes de volver a operar.';
    return '<section class="view centered"><div class="success-orb error-orb">!</div><h1>Ciclo detenido</h1><p class="lede">' + safeText(state.error) + '</p><p>' + nota + '</p>' + btn('Volver al inicio', 'reiniciar') + '</section>';
  }
  return '<section class="view centered"><div class="success-orb error-orb">!</div><h1>Ciclo detenido</h1><p class="lede">' + safeText(state.error) + '</p><p>Esta prueba no representa un cobro ni una parada física.</p>' + btn('Reiniciar demostración', 'reiniciar') + '</section>';
}
const views={bienvenida:welcome, seleccion:selection, pago:payment, vaso:cup, armando:arming, preparando:preparation, recoger:pickup, retorno:returning, error:failure};
// Mantener la pantalla sincronizada con el paso actual del ciclo.
function render(force=false){
  if(!state)return;
  const p=page();
  const megaSig=state.mega
    ?[
      state.conectado, state.estacion, state.mega_etapa, state.mega_esperando_home,
      state.mega_verificado, state.mega_ir_conflicto,
      JSON.stringify(state.mega_seguridad || {}),
      JSON.stringify(state.mega_perfiles || {}),
      (state.mega_faltan || []).join(';'),
      (state.mega_iniciar_faltan || []).join(';')
    ].join(':')
    :'';
  const key=[
    p, flavor, state.pedido?.token,
    p === 'pago'?state.qr_listo:'',
    p === 'seleccion'?state.bomba_activa:'',
    megaSig,
    state.paso === 'vaso' || state.paso === 'recoger'?state.vaso:''
  ].join('|');
  if(key !== viewKey || force){
    viewKey = key;
    updateSteps(p);
    screen.innerHTML = views[p]();
    if(p === 'pago'){
      if(state.stripe){
        const box=document.getElementById('qr-box');
        if(box){
          if(state.qr_listo){
            box.innerHTML = '<img src="/api/qr?token=' + encodeURIComponent(state.pedido.token) + '" alt="Código QR de pago Stripe" style="width:100%;height:100%;object-fit:contain;display:block">';
          } else {
            box.innerHTML = '<span style="color:#102421;font-size:.85rem;text-align:center;padding:12px">Generando QR de Stripe…</span>';
          }
        }
      } else {
        const url=new URL('/demo-pago', location.origin);
        url.searchParams.set('token', state.pedido.token);
        document.getElementById('pay-link').href = url.href;
        try {
          drawQR(document.getElementById('qr'), url.href)
        } catch(e){
          showError('No se pudo generar el QR. Usa el enlace de prueba.')
        }
      }
    }
  }
  if(p === 'preparando')updatePreparation();
}
// Aplicar la instantánea recibida y actualizar el estado local.
function setState(data){
  const prev=state?.paso;
  state = data;
  if(data.paso === 'inicio' && prev && prev !== 'inicio'){
    if(prev === 'pago'){
      localStep = 'seleccion'
    }else{
      localStep = 'bienvenida';
      flavor = null
    }
  }
  if(data.aviso && data.aviso_seq && data.aviso_seq !== lastAvisoSeq){
    lastAvisoSeq = data.aviso_seq;
    showError(data.aviso);
  }
  if(data.mega){
    connection.classList.toggle('offline', !data.conectado);
    connLabel.textContent = data.conectado?('UkumariMega V2 conectado' + (data.bomba_activa?' · Bomba activa':'')):('UkumariMega V2: ' + (data.conexion_estado || 'Conectando'));
    if(modeLabel)modeLabel.textContent = data.stripe_modo === 'real'?'MEGA V2 EN LÍNEA':'MEGA V2 · PRUEBA';
    if(modeFooter)modeFooter.textContent = (data.stripe_modo === 'real'?'Cobros reales Stripe':'Stripe modo prueba') + ' · UkumariMega V2 (/admin real)';
  } else {
    connection.classList.remove('offline');
    connLabel.textContent = 'Máquina virtual conectada';
    if(modeLabel)modeLabel.textContent = 'DEMOSTRACIÓN';
    if(modeFooter)modeFooter.textContent = 'Sin cargos reales · Sin Arduino físico';
  }
  if(testPump)testPump.hidden = true;
  if(homeBtn)homeBtn.hidden = true;
  render();
}
function disconnected(){
  connection.classList.add('offline');
  connLabel.textContent = 'Sin conexión con el servidor'
}
// Consultar periódicamente el ciclo sin iniciar acciones de hardware.
async function poll(){
  if(busy)return;
  const requested=++latestFetch;
  try {
    const res=await fetch('/api/estado', {cache:'no-store'});
    if(!res.ok)throw new Error();
    const data=await res.json();
    if(!busy && requested === latestFetch)setState(data)
  }
  catch(e){
    disconnected()
  }
}
// Solicitar una transición del pedido a través de la API.
async function act(action, data={}){
  if(busy)return;
  busy = true;
  ++latestFetch;
  try{
    const response=await fetch('/api/accion', {method:'POST', headers:{'Content-Type':'application/json'}, body:JSON.stringify({accion:action, ...data})});
    const result=await response.json();
    if(!response.ok)throw new Error(result.error || 'No se pudo ejecutar la acción.');
    setState(result);
  }catch(e){
    showError(e.message)
  }finally{
    busy = false
  }
}
screen.addEventListener('click', e=>{
  const el=e.target.closest('[data-action]');
  if(!el || el.disabled || busy || !state)return;
  const a=el.dataset.action;
  if(a === 'continuar'){
    localStep = 'seleccion';
    render()
  }
  else if(a === 'inicio'){
    localStep = 'bienvenida';
    render()
  }
  else if(a.startsWith('sabor:')){
    flavor = a.split(':')[1];
    render()
  }
  else if(a === 'pedido')act('pedido', {sabor:flavor});
  else if(a === 'pagar' && !state.stripe)act('pagar', {token:state.pedido.token});
  else if(a === 'iniciar_mega')act('iniciar_mega');
  else if(a === 'home_mega')act('home_mega');
  else if(a === 'cerrar_pedido')act('cerrar_pedido');
  else if(a === 'stop')act('stop');
  else if(a === 'colocar' || a === 'retirar')act('vaso', {presente:a === 'colocar'});
  else if(a === 'cancelar')act('cancelar');
  else if(a === 'reiniciar')act('reiniciar');
});
document.getElementById('full').addEventListener('click', ()=>{
  if(document.fullscreenElement)document.exitFullscreen();else document.documentElement.requestFullscreen?.().catch(()=>showError('La pantalla completa no está disponible. Usa F11.'))
});
poll();
setInterval(poll, 400);
