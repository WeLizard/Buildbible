import test from 'node:test';
import assert from 'node:assert/strict';
import { readEffect, Steps } from '../src/buildbible/extensions/effects/ui/effect.mjs';
import { awayFrom, emptyFlow, validateFlow } from '../src/buildbible/extensions/effects/ui/flow.mjs';
import { insert, remove } from '../src/buildbible/extensions/effects/ui/node-kit.mjs';
import { particleAt } from '../src/buildbible/extensions/effects/ui/particles.mjs';

const base = readEffect({schema:'test.vfx/1.4',duration:2,layers:[{id:'p',renderMode:'mesh3d',particleLife:2, particleSpeed:0,emitterRadius:0,drag:0,gravity:0}]}).layers[0];
function make(...types) {
  const f = emptyFlow();
  for (const type of types) insert(f,type,type);
  return validateFlow(f,'mesh3d');
}
const at = (flow,t=.5) => particleAt({...base,flow},0,t);

test('node input types, dangling references and cycles are checked before evaluation',()=>{
  for (const patch of [{from:'wind'},{from:'curve'},{drive:'wind'},{drive:'nowhere'},{id:'sink'},{enabled:1},{params:{x:21,y:0,z:0}}]) {
    const f=make('wind','curve');
    Object.assign(f.nodes[0],patch);
    assert.throws(()=>validateFlow(f,'mesh3d'));
  }
  const f=make('size','curve','wave');
  f.nodes[1].drive='wave';
  f.nodes[2].drive='curve';
  assert.throws(()=>validateFlow(f,'mesh3d'));
  assert.throws(()=>validateFlow(make('size'),'trail3d'));
});

test('motion integrates from birth and gives the same answer when seeking',()=>{
  const f=make('wind','gravity');
  assert.ok(Math.abs(at(f).x-.25)<1e-8);
  assert.ok(Math.abs(at(f).y+.5)<1e-8);
  const bounce=make('gravity','floor'), first=at(bounce,.9);
  assert.ok(first.y > -1 && first.y < -.4);
  at(bounce,.1);
  assert.deepEqual(at(bounce,.9),first);
  const swirl=make('wind','vortex','turbulence');
  assert.notEqual(at(swirl).z,0);
  assert.deepEqual(at(swirl),at(structuredClone(swirl)));
});

test('cached trajectories match a fresh solve on a fractional seek, rewind and emitter edit',()=>{
  const flow = make('turbulence','vortex','floor','gravity','wind');
  for (const t of [.4,.435,.8,1.3,1,.367,.2,1.1]) {
    const l={...base, flow, particleSpeed:2, gravity:6, seed:t<1?15:16, yStart:t>.9?.4:0};
    assert.deepEqual(particleAt(l,0,t),particleAt(structuredClone(l),0,t));
  }
});

test('routing, bypass, gradient, modulation, removal and undo',()=>{
  const f=make('wind','color','size','curve','opacity'), original=at();
  const result=at(f);
  assert.ok(result.x>0 && result.alpha<original.alpha && result.size!==original.size && result.gradient);
  const steps=new Steps(f);
  const copy=structuredClone(f);
  remove(copy,'curve'); remove(copy,'color');
  assert.equal(copy.nodes[1].drive,'life');
  assert.equal(copy.nodes[1].from,'wind');
  copy.nodes[0].enabled=false;
  assert.equal(at(copy).x,0);
  steps.push(copy);
  assert.deepEqual(at(steps.back()),result);
  assert.equal(at(steps.on()).x,0);
  const bypass=make('wind'); bypass.output='source';
  assert.deepEqual(at(bypass),original);
});

test('particles never get into an obstacle, whatever it is and however it is turned, and never out of one that keeps them in',()=>{
  for (const form of ['plane','ball','pillar','box']) for (const side of ['out','in']) {
    const f=make('gravity','wind','block'), block=f.nodes[2].params;
    Object.assign(block,{form,side,x:side==='in'?0:.2,y:side==='in'?.2:-.8,z:.1,size:side==='in'?2.4:1.1,tall:side==='in'?3:1.5,turn:28,lean:form==='plane'&&side==='in'?180/2:-17,gap:.02});
    validateFlow(f,'mesh3d');
    const l={...base,flow:f,particleCount:24,emitterRadius:form==='plane'?0:.4,particleSpeed:1.5,particleSpread:180};
    let met=0;
    for (let i=0;i<24;i++) for (let t=.1;t<1.5;t+=.1) {
      const p=particleAt(l,i,t), [far]=awayFrom(block,p.x,p.y,p.z,[]);
      if (p.alive) { assert.ok(far>-1e-6,`${form} ${side}: ${far}`); met+=far<.03; }
    }
    assert.ok(met>0,`${form} ${side} is never met`);
  }
});
