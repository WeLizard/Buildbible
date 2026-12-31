'use strict';
const test=require('node:test'),assert=require('node:assert/strict');
const {load,plain,bridgeFixture}=require('./harness.cjs');
const near=(a,b)=>assert.ok(Math.abs(a-b)<1e-9,`${a} != ${b}`);
function storage(values={}) { return {getItem:key=>values[key]??null,setItem:(key,value)=>{values[key]=value;},values}; }

test('amplitude 0/.5/1/2 applies once; region and channel multiply in unchanged 52 order',async()=>{
  const a=await load('amplitude.ts');
  for(const gain of [0,.5,1,2]) {
    const output=a.applyAmplitude(Array(52).fill(.25),{...a.defaultAmplitude(),overall:gain});
    assert.equal(output.length,52);output.forEach(value=>near(value,.25*gain));
  }
  const out=a.applyAmplitude(Array(52).fill(.4),{...a.defaultAmplitude(),overall:2,regions:{jaw:.5,mouth:0,tongue:2},channels:{jawOpen:.5,tongueOut:.25}});
  near(out[24],.2);near(out[25],.4);near(out[28],0);near(out[51],.4);near(out[0],.8);
  const clipped=a.applyAmplitude(Array(52).fill(.8),{...a.defaultAmplitude(),overall:3});
  assert.ok(clipped.every(x=>x===1));
});

test('finite limits, persisted zero, legacy migration, invalid storage and reset',async()=>{
  const a=await load('amplitude.ts');
  for(const bad of [NaN,Infinity,-Infinity,null,undefined,'2']) assert.equal(a.clampGain(bad),1);
  assert.equal(a.clampGain(-1),0);assert.equal(a.clampGain(99),3);
  const s=storage({'faceit_tracker_boost':'0'});assert.equal(a.loadAmplitude(s).overall,0);
  for(const [input,expected] of [['2',2],['-8',0],['9',3],['NaN',1],['',1],['Infinity',1]]) assert.equal(a.loadAmplitude(storage({'faceit_tracker_boost':input})).overall,expected);
  const settings={overall:0,regions:{jaw:0,eyes:9,unknown:2},channels:{jawOpen:0,bogus:2},geometry:false,curves:true};
  assert.equal(a.saveAmplitude(s,settings),true);const loaded=a.loadAmplitude(s);
  assert.equal(loaded.overall,0);assert.equal(loaded.regions.jaw,0);assert.equal(loaded.regions.eyes,3);assert.equal(loaded.channels.jawOpen,0);assert.ok(!('bogus' in loaded.channels));
  for(const invalid of ['{','null','[]','"bad"']) assert.equal(a.loadAmplitude(storage({[a.AMPLITUDE_KEY]:invalid})).overall,1);
  assert.equal(a.saveAmplitude({setItem(){throw Error('blocked');}},settings),false);
  assert.equal(a.loadAmplitude({getItem(){throw Error('blocked');}}).overall,1);
  assert.deepEqual(plain(a.amplitudePreset('natural')),plain(a.defaultAmplitude()));
  assert.equal(a.amplitudePreset('restrained').overall,.65);assert.equal(a.amplitudePreset('cartoon').overall,1.5);
});

async function trackerFixture() {
  const store=storage();
  const {FaceTracker}=await load('faceTracker.ts',{localStorage:store},{realEnhancer:true});
  const {FACECAP_SHAPES}=await load('arkitShapes.ts');
  const tracker=new FaceTracker();tracker.config.adaptiveFiltering=false;tracker.config.smoothing=0;tracker.config.tongueDetection=false;
  let raw=Array(52).fill(.2),landmarks;
  tracker.landmarker={detectForVideo:()=>({faceBlendshapes:[{categories:FACECAP_SHAPES.map(s=>({categoryName:s.mediapipeName,score:raw[s.index]}))}],faceLandmarks:landmarks?[landmarks]:[]})};
  tracker.isLoaded=true;const video={currentTime:0,videoWidth:640,videoHeight:480};
  return {tracker,store,setRaw:x=>{raw=x;},setLandmarks:x=>{landmarks=x;},next(){video.currentTime+=1/30;return tracker.processVideoFrame(video,video.currentTime*1000);}};
}

test('real enhancer linear mode has no implicit gain; calibration precedes gains and curves',async()=>{
  const f=await trackerFixture();
  f.next().weights.forEach(x=>near(x,.2));
  f.tracker.calibrateNeutralPose();
  for(const gain of [0,.5,1,2]) {
    f.tracker.setAmplitude({...f.tracker.config.amplitude,overall:gain});
    f.next().weights.forEach(x=>near(x,0));
  }
  f.tracker.setAmplitude({...f.tracker.config.amplitude,curves:true});
  f.next().weights.forEach(x=>near(x,0));
  f.tracker.setAmplitude({...f.tracker.config.amplitude,curves:false});
  f.setRaw(Array(52).fill(.4));
  for(const gain of [0,.5,1,2]) {
    f.tracker.setAmplitude({...f.tracker.config.amplitude,overall:gain});
    f.next().weights.forEach(x=>near(x,.25*gain));
  }
  // A locked pose remains a pre-gain signal; muting also works while locked.
  f.tracker.lockPose();f.tracker.setAmplitude({...f.tracker.config.amplitude,overall:0});
  assert.equal(f.next().isLocked,true);f.next().weights.forEach(x=>near(x,0));
});

test('geometry jaw max and curve amplification are explicit opt-ins',async()=>{
  const f=await trackerFixture();const lm=Array.from({length:478},()=>({x:0,y:0,z:0}));
  const {FACE_LM}=await load('blendshapeEnhancer.ts',{}, {realEnhancer:true});
  lm[FACE_LM.upperLipBottom]={x:0,y:.4};lm[FACE_LM.lowerLipTop]={x:0,y:.42};
  lm[FACE_LM.chin]={x:0,y:.8};lm[FACE_LM.glabella]={x:0,y:.3};
  f.setRaw(Array(52).fill(.02));f.setLandmarks(lm);
  near(f.next().weights[24],.02);
  f.tracker.setAmplitude({...f.tracker.config.amplitude,geometry:true});
  const geometry=f.next().weights[24];assert.ok(geometry>.1);
  f.tracker.setAmplitude({...f.tracker.config.amplitude,curves:true});
  assert.ok(f.next().weights[24]>geometry);
});

test('gain-adjusted tracker frame is identical in UI contract, transport and recorded data',async()=>{
  const f=await trackerFixture();f.tracker.setAmplitude({...f.tracker.config.amplitude,overall:2,regions:{jaw:.5},channels:{jawOpen:.5}});
  const frame=f.next();near(frame.weights[24],.1);near(frame.weights[0],.4);
  const fixture=bridgeFixture(),{NetworkBridge}=await load('networkBridge.ts',fixture.overrides),bridge=new NetworkBridge();
  await bridge.startStreaming();await bridge.startRecording();fixture.advance();await bridge.sendFrame(frame.weights,frame.rotation);
  const sent=fixture.acts('frame')[0].payload.frame;
  assert.deepEqual(sent.weights,plain(frame.weights));
  assert.deepEqual(plain(bridge.recordedFrames[0].weights),plain(frame.weights));
  await bridge.pause();
});
