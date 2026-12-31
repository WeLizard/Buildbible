import test from 'node:test';
import assert from 'node:assert/strict';
import { createHash } from 'node:crypto';
import { jobsFor,freshScene } from '../src/buildbible/extensions/sound_studio/ui/voice-jobs.mjs';
import { validScene,current,weights,setKey,resize,bake,playable,localTime,rotation } from '../src/buildbible/extensions/sound_studio/ui/speech.mjs';

const channels=['jawOpen','eyeBlinkLeft'];
const voice={n:2,fps:10,channels,data:[0,0,1,.1]};
const camera={...voice,data:[.1,.2,.1,.9],head:[0,0,0,30,10,-10]};
function take(){
  return {id:'speech',voice,camera,at:1,len:1,duration:1,from:0,gain:1,keys:{},coart:0,blend:{mouth:0,upper:1},audio:'data:audio/wav;base64,AQ=='};
}
test('camera brows and lids, voice jaw, head rotation, hand key and baked playback agree',()=>{
  const t=take();
  assert.deepEqual(weights(t,.1,channels),{jawOpen:1,eyeBlinkLeft:.9});
  assert.deepEqual(rotation(t,.05),[15,5,-5]);
  t.coart=.1;
  assert.ok(weights(t,.1,channels).jawOpen<1);
  setKey(t,'jawOpen',.1,.75);
  const baked=bake(t,channels);
  assert.equal(baked.data[12],.75);
  assert.equal(baked.head[18],30);
  setKey(t,'jawOpen',.1,null);
  assert.deepEqual(t.keys,{});
});
test('scene is scoped to project and preserves alternate takes, trim and solo',()=>{
  const scene=freshScene('one'),l=scene.lines[0],t=take();
  l.takes.push(t,{...take(),id:'other'});l.selected=t.id;
  scene.beds.push({...take(),id:'background',solo:true});
  assert.equal(current(l),t);
  resize(t,1,.4,5);
  assert.equal(t.len,.6);assert.equal(localTime(t,1),.4);
  assert.deepEqual(playable(scene),scene.beds);
  assert.ok(validScene(JSON.parse(JSON.stringify(scene)),'one'));
  assert.ok(!validScene(scene,'two'));
  t.keys=JSON.parse('{"__proto__":[]}');assert.ok(!validScene(scene,'one'));
  t.keys={};t.camera={...camera,head:[0]};assert.ok(!validScene(scene,'one'));
});
test('exact synthesis result is next input, rejects changed bytes and ends uncertain jobs',async t=>{
  const data={take1:'test',track:JSON.stringify(voice)};
  const calls=[];
  const project={url:(_,p)=>p,start:async args=>{
    calls.push(args);
    const file=calls.length===1?'take1':'track';
    const sha=createHash('sha256').update(data[file]).digest('hex');
    return {id:'j-1',status:'preview',outputs:{[file]:{sha,file}}};
  }};
  t.mock.method(globalThis,'fetch',async p=>new Response(data[p.split('/').pop()]));
  const jobs=jobsFor(project,()=>{}),selected={};
  await jobs.synth({takes:1},async(file,ref)=>{assert.equal(await file.text(),'test');selected.ref=ref;});
  await jobs.track(selected);
  assert.equal(calls[0].operation,'sound-fx-drama');
  assert.equal(calls[1].operation,'face-voice');
  assert.equal(calls[1].inputs.sound,selected.ref);
  assert.deepEqual(selected.voice.data,voice.data);
  globalThis.fetch.mock.mockImplementation(async()=>new Response('changed'));
  await assert.rejects(jobs.track(selected),/изменилась/);
  project.start=async()=>({status:'uncertain'});
  await assert.rejects(jobs.track(selected),/остановлено/);
});
