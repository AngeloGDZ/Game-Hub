// Lleva los mensajes entre la página y Game Hub, en este mismo PC.
const GAME_HUB = 'http://127.0.0.1:47802/';
const wait = ms => new Promise(done => setTimeout(done, ms));

async function post(path, body) {
  const reply = await fetch(GAME_HUB + path, {method: 'POST', body: JSON.stringify(body),
    signal: AbortSignal.timeout(28000)});
  return reply.ok ? reply.json() : Promise.reject(reply.status);
}

chrome.runtime.onMessage.addListener(({path, body}, _, answer) => {
  // Con Game Hub cerrado se reintenta con calma. La espera va aquí porque Edge frena los relojes de una ventana oculta.
  post(path, body).catch(() => wait(4000).then(() => ({}))).then(answer);
  return true;
});
