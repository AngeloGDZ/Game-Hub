// Corre dentro de YouTube Music, con tu sesión. Usa las mismas funciones internas que la página:
// no son oficiales, así que un cambio de YouTube puede romper algo de aquí.
// La cola y los controles siguen lo que hace Pear Desktop (MIT, github.com/pear-devs/pear-desktop).
(() => {
  const $ = selector => document.querySelector(selector);
  const wait = ms => new Promise(done => setTimeout(done, ms));
  const FILTERS = { // los mismos de la página, según ytmusicapi
    canciones: 'EgWKAQIIAWoMEA4QChADEAQQCRAF', albumes: 'EgWKAQIYAWoMEA4QChADEAQQCRAF',
    artistas: 'EgWKAQIgAWoMEA4QChADEAQQCRAF', listas: 'EgeKAQQoAEABagwQDhAKEAMQBBAJEAU%3D'};

  // --- Leer respuestas ---
  const text = value => value?.simpleText ?? (value?.runs || []).map(run => run.text).join('');

  /** Recorre la respuesta en orden y entrega los nodos con ese nombre, sin entrar en ellos. */
  function* find(node, ...names) {
    if (!node || typeof node !== 'object') return;
    for (const [key, value] of Object.entries(node)) {
      if (names.includes(key)) yield [key, value];
      else yield* find(value, ...names);
    }
  }
  const first = (node, ...names) => find(node, ...names).next().value?.[1];

  function picture(node) {
    const all = first(node, 'thumbnails') || [];
    return (all.find(image => image.width >= 110) || all.at(-1))?.url || '';
  }

  const kind = id => !id ? '' : id.startsWith('MPRE') ? 'album' : id.startsWith('UC') ? 'artista'
    : /^(VL|PL|RD|OLAK)/.test(id) ? 'lista' : '';

  function row(item) {
    const column = index => text(item.flexColumns?.[index]?.musicResponsiveListItemFlexColumnRenderer?.text);
    const play = first(item.overlay, 'watchEndpoint', 'watchPlaylistEndpoint') || {};
    const video = item.playlistItemData?.videoId || play.videoId;
    const browse = item.navigationEndpoint?.browseEndpoint?.browseId;
    const type = kind(browse) || (video ? 'cancion' : '');
    if (!type || (type === 'cancion' && /GREY_OUT/.test(item.musicItemRendererDisplayPolicy))) return null;
    const time = text(item.fixedColumns?.[0]?.musicResponsiveListItemFixedColumnRenderer?.text);
    let detail = column(1);
    if (time && !detail.includes(time)) detail += (detail ? ' • ' : '') + time;
    return {type, id: type === 'cancion' ? video : browse, title: column(0), detail,
      image: picture(item.thumbnail), ...(type === 'cancion' && play.playlistId ? {list: play.playlistId} : {})};
  }

  function card(item) {
    const browse = item.navigationEndpoint?.browseEndpoint?.browseId;
    const type = kind(browse);
    return type && {type, id: browse, title: text(item.title), detail: text(item.subtitle),
      image: picture(item.thumbnailRenderer)};
  }

  function items(node) {
    const found = [];
    for (const [name, value] of find(node, 'musicResponsiveListItemRenderer', 'musicTwoRowItemRenderer')) {
      const item = name === 'musicTwoRowItemRenderer' ? card(value) : row(value);
      if (item && item.title) found.push(item);
    }
    return found;
  }

  const more = node => first(first(node, 'continuationItemRenderer'), 'token') || '';

  // --- La página ---
  function ask(path, data) {
    const app = $('ytmusic-app');
    if (!app?.networkManager) throw Error('YouTube Music todavía está cargando');
    return app.networkManager.fetch(path, data);
  }
  const player = () => $('#movie_player');
  const bar = () => $('ytmusic-player-bar');
  const queue = () => $('#queue');
  const store = () => queue()?.queue?.store?.store;
  const entry = item => item.playlistPanelVideoRenderer
    || item.playlistPanelVideoWrapperRenderer?.primaryRenderer?.playlistPanelVideoRenderer;
  const queued = () => store()?.getState().queue.items || [];
  const current = () => queued().findIndex(item => entry(item)?.selected);
  const liked = () => {
    const button = $('#like-button-renderer');
    return (button?.likeStatus ?? button?.getAttribute('like-status')) === 'LIKE';
  };
  const playing = () => player()?.getVideoData?.()?.video_id;

  async function insert(video, next) {
    const state = store()?.getState().queue;
    if (!state?.items?.length) return -1;
    const place = next ? 'INSERT_AFTER_CURRENT_VIDEO' : 'INSERT_AT_END';
    const reply = await ask('/music/get_queue',
      {queueContextParams: state.queueContextParams, queueInsertPosition: place, videoIds: [video]});
    const added = (reply?.queueDatas || []).map(data => data?.content).filter(Boolean);
    if (!added.length) return -1;
    const index = next ? current() + 1 || queued().length : queued().length;
    queue().dispatch({type: 'ADD_ITEMS', payload: {nextQueueItemId: store().getState().queue.nextQueueItemId,
      index, items: added, shuffleEnabled: false, shouldAssignIds: true}});
    return index;
  }

  let leaving = false;
  // Con música puesta, la página pregunta si de verdad quieres salir: nadie vería esa pregunta
  addEventListener('beforeunload', event => { if (leaving) event.stopImmediatePropagation(); }, true);
  function visit(video, list) {
    const query = new URLSearchParams();
    if (video) query.set('v', video);
    if (list) query.set('list', list);
    leaving = true;
    try { sessionStorage.setItem('mando-tocar', Date.now()); } catch { /* solo es un seguro */ }
    setTimeout(() => location.assign('/watch?' + query), 400);
    return {leaves: true};
  }

  const firstOf = async list => items(await ask('/browse', {browseId: 'VL' + list})).find(item => item.type === 'cancion');

  const ORDERS = {
    async buscar({text: query, filter}) {
      const reply = await ask('/search', {query, ...(FILTERS[filter] ? {params: FILTERS[filter]} : {})});
      return {items: items(reply?.contents ?? reply)};
    },
    async listas() {
      const reply = await ask('/browse', {browseId: 'FEmusic_liked_playlists'});
      return {items: items(reply?.contents ?? reply).filter(item => item.type === 'lista')};
    },
    async abrir({id, next}) {
      const reply = await ask('/browse', next ? {continuation: next} : {browseId: id});
      const shelf = first(reply, 'musicPlaylistShelfRenderer', 'musicShelfRenderer');
      const body = kind(id) === 'artista' || !shelf ? reply?.onResponseReceivedActions ?? reply?.contents ?? reply : shelf;
      const header = first(reply, 'musicResponsiveHeaderRenderer', 'musicDetailHeaderRenderer',
        'musicImmersiveHeaderRenderer', 'musicVisualHeaderRenderer');
      const all = items(body);
      // En un álbum las canciones no repiten carátula ni artista
      const image = picture(header?.thumbnail), artist = kind(id) === 'album' ? text(header?.straplineTextOne) : '';
      for (const item of all) {
        item.image ||= image;
        if (artist && item.type === 'cancion' && !item.detail.includes(artist)) item.detail = artist + (item.detail ? ' • ' + item.detail : '');
      }
      const list = kind(id) === 'lista' ? id.replace(/^VL/, '') : kind(id) === 'album' ? all.find(item => item.list)?.list : '';
      return {title: text(header?.title), image, list: list || '', items: all, next: more(body)};
    },
    async tocar({video, list}) {
      if (list) return visit(video || (await firstOf(list))?.id, list);
      const index = await insert(video, true).catch(() => -1);
      if (index >= 0) {
        queue().dispatch({type: 'SET_INDEX', payload: index});
        for (let i = 0; i < 12; i++) {
          await wait(250);
          if (playing() === video) { player().playVideo?.(); return {}; }
        }
      }
      return visit(video, 'RDAMVM' + video); // con su radio, como al tocarla en la página
    },
    async agregar({video, next}) {
      if (await insert(video, next) < 0) throw Error('Primero pon una canción: la cola está vacía');
      return {};
    },
    cola() {
      const all = queued(), from = Math.max(0, current() - 1);
      return {current: current(), items: all.slice(from, from + 100).map((item, i) => {
        const song = entry(item) || {};
        return {type: 'cancion', index: from + i, id: song.videoId, title: text(song.title),
          detail: text(song.shortBylineText) || text(song.longBylineText), image: picture(song.thumbnail)};
      }).filter(song => song.id)};
    },
    saltar({index, id}) {
      if (entry(queued()[index] || {})?.videoId !== id) throw Error('La cola cambió: ábrela de nuevo');
      queue().dispatch({type: 'SET_INDEX', payload: index});
      return {};
    },
    detalle() {
      return {liked: liked(),
        shuffled: !!bar()?.hasAttribute('shuffle-on'), video: playing() || ''};
    },
    async gusta({on}) {
      const button = $('#like-button-renderer');
      if (!button?.updateLikeStatus) throw Error('No hay una canción puesta');
      button.updateLikeStatus(on ? 'LIKE' : 'INDIFFERENT');
      await wait(300);
      return ORDERS.detalle();
    },
    async azar() {
      if (!bar()?.queue?.shuffle) throw Error('No hay una cola que mezclar');
      bar().queue.shuffle();
      await wait(300);
      return ORDERS.detalle();
    },
    avanzar({seconds}) {
      if (!player()?.seekTo) throw Error('No hay una canción puesta');
      player().seekTo(seconds);
      return {};
    },
  };

  addEventListener('mando-orden', async event => {
    const {id, what, data} = JSON.parse(event.detail);
    let result;
    try {
      if (!Object.hasOwn(ORDERS, what)) throw Error('Actualiza la extensión de YouTube Music');
      result = {value: await ORDERS[what](data || {})};
    } catch (error) {
      result = {error: error instanceof TypeError ? 'YouTube Music cambió algo y la extensión no lo entiende'
        : String(error?.message || 'YouTube Music no pudo hacerlo')};
    }
    dispatchEvent(new CustomEvent('mando-respuesta', {detail: JSON.stringify({id, ...result})}));
  });

  // Si la página cargó para tocar algo y quedó en pausa, le da a reproducir
  addEventListener('load', async () => {
    let asked = 0;
    try {
      asked = +sessionStorage.getItem('mando-tocar');
      sessionStorage.removeItem('mando-tocar');
    } catch { /* sin almacenamiento */ }
    for (let i = 0; Date.now() - asked < 20000 && i < 10; i++) {
      await wait(1500);
      const state = player()?.getPlayerState?.();
      if (state === 1) return;
      if (state === 2 || state === 5 || state === -1) player().playVideo?.();
    }
  });
})();
