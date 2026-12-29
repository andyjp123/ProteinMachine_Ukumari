'use strict';

// Lee el identificador del pedido incluido en el enlace QR de demostración.
const token = new URLSearchParams(location.search).get('token');
const button = document.getElementById('confirm');
const result = document.getElementById('pay-result');
const detail = document.getElementById('pay-detail');

// Verifica que el pedido sigue disponible y pendiente del pago simulado.
(async() => {
  try {
    const response = await fetch('/api/estado');
    const state = await response.json();
    if (!state.pedido || state.pedido.token !== token) throw new Error('El pedido ya no está disponible.');
    detail.textContent = state.pedido.nombre + ' · ' + 'Con agua' + ' · $' + (state.pedido.centavos / 100).toFixed(2);
    if (state.pedido.pagado) {
      result.textContent = 'El pago de prueba ya fue confirmado. Vuelve a la máquina.';
      return;
    }
    button.disabled = state.paso !== 'pago';
  } catch (e) {
    result.textContent = e.message;
  }
})();

// Confirma el pago de prueba en el servidor; no se conecta a Stripe.
button.addEventListener('click', async() => {
  button.disabled = true;
  try {
    const response = await fetch('/api/accion',{method: 'POST', headers:{'Content-Type': 'application/json'}, body: JSON.stringify({accion: 'pagar', token})});
    const data = await response.json();
    if (!response.ok) throw new Error(data.error);
    result.textContent = '✓ Pago de prueba confirmado. Continúa en la pantalla de UKUMARI.';
    button.textContent = 'Pago confirmado';
  } catch (e) {
    result.textContent = e.message;
    button.disabled = false;
  }
});
