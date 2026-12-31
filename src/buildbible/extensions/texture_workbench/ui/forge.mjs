import { el } from '/static/kit/kit.mjs';

export function modelRequest(value) {
  const match = /^(product|companion):([^:\\]+\.(?:glb|gltf|obj))$/i.exec(value);
  if (!match || match[2].split('/').some(part => !part || part === '..' || part === '.')) return null;
  return { root: match[1], path: match[2] };
}

// Keep the editor mounted while switching modes: detaching its iframe discards the painting.
export function forgePage(project) {
  let frame, pending, ready = false;
  function send() {
    if (!pending || !ready) return;
    frame.contentWindow.postMessage({ type: 'bb-forge-file', file: pending }, location.origin);
    pending = null;
  }
  window.addEventListener('message', event => {
    if (!frame || event.origin !== location.origin || event.source !== frame.contentWindow) return;
    if (event.data?.type === 'bb-forge-ready') { ready = true; send(); }
  });
  return {
    get visible() { return Boolean(frame && !frame.hidden); },
    pause(hidden) { frame?.contentWindow.BBModeExchange?.pause(hidden); },
    async adapter() {
      for (let n = 0; frame?.isConnected && n < 400; ++n) {
        if (frame.contentWindow.BBModeExchange) return frame.contentWindow.BBModeExchange;
        await new Promise(resolve => setTimeout(resolve, 50));
      }
      throw Error('UV и PBR не ответил при загрузке.');
    },
    get opened() { return Boolean(frame); },
    show(visible) {
      if (visible && !frame) {
        frame = el('iframe', { title: 'UV и PBR', src: './forge/index.html' });
        frame.style.cssText = 'width:100%;height:100dvh;border:0;vertical-align:top';
        document.body.append(frame);
      }
      if (frame) { frame.hidden = !visible; frame.contentWindow.BBModeExchange?.pause(!visible); }
    },
    async open({ root, path }) {
      if (project.thing) {
        const source = await project.resourceFile('textures');
        if (!source || root !== source.root || path !== source.path) throw new Error('Проверьте модель в карточке.');
        pending = source.file;
        send();
        return;
      }
      const response = await fetch(project.url(root, path));
      if (!response.ok) throw new Error('Не удалось прочитать модель из проекта (' + response.status + ')');
      pending = new File([await response.blob()], path.split('/').pop());
      send();
    },
  };
}
