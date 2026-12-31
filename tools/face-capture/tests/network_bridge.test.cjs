'use strict';
const test=require('node:test'),assert=require('node:assert/strict'),fs=require('node:fs'),path=require('node:path');
const {load,bridgeFixture,refuse,plain,root}=require('./harness.cjs');
const weights=Array.from({length:52},(_,i)=>(i+1)/53),rotation=[17,-23,41],openxr=Array.from({length:68},(_,i)=>i/68);
const tick=()=>new Promise(resolve=>setImmediate(resolve));

test('Face Cap indices and MediaPipe names match the 52 channels BuildBible sends to Faceit',async()=>{
  const {FACECAP_SHAPES,MEDIAPIPE_TO_FACECAP_MAP}=await load('arkitShapes.ts');
  const source=fs.readFileSync(path.join(root,'../../src/buildbible/extensions/workbench/face_capture.py'),'utf8');
  const canonical=JSON.parse(source.match(/FACECAP_ORDER\s*=\s*(\[[\s\S]*?\])/)[1].replace(/'/g,'"').replace(/,\s*]/g,']'));
  assert.equal(canonical.length,52);assert.equal(FACECAP_SHAPES.length,52);
  assert.deepEqual(plain(FACECAP_SHAPES.map(x=>x.mediapipeName)),canonical);
  for(let i=0;i<52;i++){assert.equal(FACECAP_SHAPES[i].index,i);assert.equal(MEDIAPIPE_TO_FACECAP_MAP.get(canonical[i]),i);}
});

test('constructor is inert; a take is recorded on the page and sends nothing while not streaming',async()=>{
  const f=bridgeFixture(),{NetworkBridge}=await load('networkBridge.ts',f.overrides),bridge=new NetworkBridge();
  assert.equal(f.calls.length,0);assert.equal(f.timers.size,0);
  await bridge.startRecording();assert.equal(bridge.isRecording,true);
  f.advance();await bridge.sendFrame(weights,rotation,openxr,'glr-v4');
  assert.equal(f.calls.length,0,'recording alone opens no bridge session');
  const frame=bridge.recordedFrames[0];
  assert.deepEqual(plain(frame.weights),weights);assert.deepEqual(plain(frame.rotation),rotation);
  assert.deepEqual(plain(frame.openxrWeights),openxr);assert.equal(frame.engine,'glr-v4');
  const frames=await bridge.stopRecording();assert.equal(frames.length,1);assert.equal(bridge.isRecording,false);
  f.advance();await bridge.sendFrame(weights,rotation);assert.equal(bridge.recordedFrames.length,1);
});

test('streaming opens one session, sends 52 ARKit by default and 68 OpenXR only when chosen, closes on stop',async()=>{
  const f=bridgeFixture(),{NetworkBridge}=await load('networkBridge.ts',f.overrides),bridge=new NetworkBridge();
  await bridge.startStreaming();
  assert.deepEqual(plain(f.acts('start')[0].payload),{transmit:false});
  assert.deepEqual(plain(f.acts('output')[0].payload),{session:'private-session',enabled:true});
  assert.equal(f.timers.size,1,'heartbeat keeps the session');
  f.advance();await bridge.sendFrame(weights,rotation,openxr);
  let sent=f.acts('frame')[0].payload;
  assert.equal(sent.session,'private-session');assert.equal(sent.format,'arkit52');
  assert.deepEqual(plain(sent.frame.weights),weights);assert.deepEqual(plain(sent.frame.rotation),rotation);assert.equal(sent.frame.openxr,undefined);
  bridge.saveSettings({outputFormat:'both'});
  f.advance();await bridge.sendFrame(weights,rotation,openxr);
  sent=f.acts('frame')[1].payload;assert.equal(sent.format,'both');assert.deepEqual(plain(sent.frame.openxr),openxr);
  assert.equal(bridge.settings.targetHost,'127.0.0.1','the page cannot choose another address');
  await bridge.stopStreaming();
  assert.deepEqual(plain(f.acts('output')[1].payload),{session:'private-session',enabled:false});
  assert.equal(f.acts('stop').length,1);assert.equal(f.timers.size,0);
  const count=f.calls.length;f.advance();await bridge.sendFrame(weights,rotation);assert.equal(f.calls.length,count);
});

test('only one frame request is in flight; a second frame meanwhile is counted as dropped',async()=>{
  let release;const pending=new Promise(resolve=>{release=resolve;});
  const f=bridgeFixture({respond:async action=>{if(action==='frame')await pending;}});
  const {NetworkBridge}=await load('networkBridge.ts',f.overrides),bridge=new NetworkBridge();
  await bridge.startStreaming();
  f.advance();const first=bridge.sendFrame(weights,rotation);await tick();
  f.advance();await bridge.sendFrame(weights,rotation);
  assert.equal(f.acts('frame').length,1);assert.equal(bridge.stats.packetsDropped,1);
  release();await first;assert.equal(bridge.stats.packetsSent,1);
  await bridge.pause();assert.equal(f.timers.size,0);
});

test('refusals of BuildBible surface in stats and release the session',async()=>{
  const f=bridgeFixture({respond:async action=>action==='output'?refuse('Faceit недоступен'):null});
  const {NetworkBridge}=await load('networkBridge.ts',f.overrides),bridge=new NetworkBridge();
  await assert.rejects(bridge.startStreaming(),/Faceit недоступен/);
  assert.equal(bridge.stats.status,'error');assert.match(bridge.stats.errorMessage,/Faceit недоступен/);
  assert.equal(f.timers.size,0,'failed start must release the idle session');assert.equal(f.acts('stop').length,1);
  const g=bridgeFixture({respond:async action=>action==='frame'?refuse('Кадр отклонён'):null});
  const fresh=await load('networkBridge.ts',g.overrides),b=new fresh.NetworkBridge();
  await b.startStreaming();g.advance();await b.sendFrame(weights,rotation);
  assert.equal(b.stats.status,'error');assert.match(b.stats.errorMessage,/Кадр отклонён/);
});

test('pause racing a pending session start cannot leave streaming active',async()=>{
  let release;const pending=new Promise(resolve=>{release=resolve;});
  const f=bridgeFixture({respond:async action=>{if(action==='start')await pending;}});
  const {NetworkBridge}=await load('networkBridge.ts',f.overrides),bridge=new NetworkBridge();
  const start=bridge.startStreaming();await tick();const pause=bridge.pause();release();await Promise.allSettled([start,pause]);
  f.advance();await bridge.sendFrame(weights,rotation);
  assert.equal(f.acts('frame').length,0);assert.equal(f.timers.size,0);assert.equal(f.acts('stop').length,1);
});
