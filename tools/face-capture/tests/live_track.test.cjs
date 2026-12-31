'use strict';
const test=require('node:test'),assert=require('node:assert/strict');
const {load,plain}=require('./harness.cjs');
const frame=(t,v,yaw,xr)=>({timestamp:t,weights:Array(52).fill(v),rotation:[yaw,0,0],openxrWeights:xr,engine:'mediapipe'});

test('a take with uneven camera frames becomes an even track of «Лицо из видео»',async()=>{
  const {liveTrack}=await load('liveTrack.ts');
  const track=plain(liveTrack([frame(100,0,0),frame(140,.5,10),frame(166.7,1,20)],'live:test',30));
  assert.equal(track.fps,30);assert.equal(track.n,3);assert.equal(track.channels.length,52);
  assert.equal(track.data.length,3*52);assert.equal(track.head.length,3*3);assert.equal(track.face_found,1);
  assert.equal(track.data[0],0);assert.equal(track.head[0],0);
  // t = 133.3 ms lies between 100 and 140: 33.3/40 of the way
  assert.ok(Math.abs(track.data[52]-.5*33.333/40)<1e-3,String(track.data[52]));
  assert.ok(Math.abs(track.head[3]-10*33.333/40)<1e-2,String(track.head[3]));
  assert.equal(track.openxr_channels.length,68);assert.equal(track.openxr.length,3*68);
  assert.deepEqual(track.engine,['mediapipe','mediapipe','mediapipe']);
});

test('68 OpenXR values come from the frame when present and from the 52 ARKit otherwise',async()=>{
  const {liveTrack}=await load('liveTrack.ts');const {arkit52ToOpenXr68}=await load('openxrShapes.ts');
  const xr=Array.from({length:68},(_,i)=>i/100);
  const own=plain(liveTrack([frame(0,.3,0,xr)],'live:test'));
  assert.equal(own.n,1);assert.deepEqual(own.openxr,xr.map(v=>Math.round(v*1e4)/1e4));
  const derived=plain(liveTrack([frame(0,.3,0)],'live:test'));
  assert.deepEqual(derived.openxr,plain(arkit52ToOpenXr68(Array(52).fill(.3))).map(v=>Math.round(Math.min(1,Math.max(0,v))*1e4)/1e4));
  assert.throws(()=>liveTrack([],'live:test'),/нет кадров/);
});
