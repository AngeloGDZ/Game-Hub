// Pide órdenes a Game Hub y las pasa a pagina.js, que es quien puede tocar el reproductor.
const client = crypto.randomUUID();
const app = matchMedia('(display-mode: standalone), (display-mode: window-controls-overlay), (display-mode: minimal-ui)').matches;
const pending = new Map();

addEventListener('mando-respuesta', event => {
  const {id, ...result} = JSON.parse(event.detail);
  pending.get(id)?.(result);
  pending.delete(id);
});

function carry(order) {
  return new Promise(done => {
    pending.set(order.id, done);
    dispatchEvent(new CustomEvent('mando-orden', {detail: JSON.stringify(order)}));
  });
}

(async () => {
  // Una página con un candado tomado no se congela al quedar oculta
  navigator.locks?.request('mando', {mode: 'shared'}, () => new Promise(() => {}));
  while (chrome.runtime?.id) {
    try {
      const order = await chrome.runtime.sendMessage({path: 'espera', body: {client, app}});
      if (order?.id) carry(order).then(result =>
        chrome.runtime.sendMessage({path: 'resultado', body: {id: order.id, client, ...result}}));
    } catch {
      await new Promise(done => setTimeout(done, 3000));
    }
  }
})();
