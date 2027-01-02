// The programs the video card draws with. To build one takes it up to a second, and everything on the screen stands still meanwhile: what has been
// built once is kept, so that the same look is never built again.

const lookOf = m => [m.type, m.side, m.blending, m.transparent, m.forceSinglePass, m.vertexColors, Boolean(m.map), JSON.stringify(m.defines || 0), m.vertexShader, m.fragmentShader].join('\n');

/** ``most`` — how many looks a renderer remembers; the ones asked for longest ago go first. */
export class Programs {
  constructor(THREE, renderer, most = 96) { Object.assign(this, { THREE, renderer, most, twins: new Map(), shape: new THREE.BufferGeometry() }); }

  /** A material that is never drawn holds the program of the one that is, after that one is gone. */
  #keep(scene) {
    const fresh = new this.THREE.Group(), { twins } = this;
    scene.traverse(node => {
      for (const m of [node.material || []].flat()) {
        if (!m.isShaderMaterial) continue;
        const look = lookOf(m), known = twins.get(look);
        if (known) { twins.delete(look); twins.set(look, known); continue; }
        const { uniforms } = m; m.uniforms = {}; const twin = m.clone(); m.uniforms = uniforms;
        twins.set(look, twin); fresh.add(new this.THREE.Mesh(this.shape, twin));
      }
    });
    for (const [look, twin] of twins) { if (twins.size <= this.most) break; twins.delete(look); twin.dispose(); }
    return fresh;
  }

  /** Builds what the scene is to be drawn with into ``target`` (null — the canvas); the answer comes when the card is ready. ``wanted`` — somebody still waits for it,
   *  ``air`` — what bends the air is drawn into a picture of its own. */
  async build(scene, camera, target, wanted = () => true, air = null) {
    const { renderer } = this, was = renderer.getRenderTarget(), fresh = this.#keep(scene);
    renderer.setRenderTarget(target); renderer.compile(scene, camera); if (fresh.children.length) renderer.compile(fresh, camera, scene); 
    if (air && !target) { const own = []; scene.traverse(n => { if (n.userData.look === 'bend') own.push(n); }); renderer.setRenderTarget(air.into()); for (const one of own) renderer.compile(one, camera, scene); }
    renderer.setRenderTarget(was);
    while (wanted() && (renderer.info.programs || []).some(one => !one.isReady())) await new Promise(done => { setTimeout(done, 12); });
  }

  dispose() { for (const twin of this.twins.values()) twin.dispose(); this.twins.clear(); this.shape.dispose(); }
}
