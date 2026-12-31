'use strict';
const test=require('node:test'),assert=require('node:assert/strict');
const {load,plain}=require('./harness.cjs');
function matrix(yaw,pitch,roll){
  const [y,p,r]=[yaw,pitch,roll].map(x=>x*Math.PI/180),cy=Math.cos(y),sy=Math.sin(y),cp=Math.cos(p),sp=Math.sin(p),cr=Math.cos(r),sr=Math.sin(r);
  return [cr*cy,sr*cy,-sy,0,cr*sy*sp-sr*cp,sr*sy*sp+cr*cp,cy*sp,0,cr*sy*cp+sr*sp,sr*sy*cp-cr*sp,cy*cp,0,0,0,0,1];
}
function close(actual,expected){assert.equal(actual.length,expected.length);for(let i=0;i<actual.length;i++)assert.ok(Math.abs(actual[i]-expected[i])<1e-7,`index ${i}: ${actual[i]} != ${expected[i]}`);}
async function fixture(){
  const {FaceTracker}=await load('faceTracker.ts'),{FACECAP_SHAPES}=await load('arkitShapes.ts');
  const tracker=new FaceTracker();tracker.config.smoothing=0;tracker.config.adaptiveFiltering=false;
  let values=Array.from({length:52},(_,i)=>(i+1)/53),angles=[17,-23,41],found=true;
  tracker.landmarker={detectForVideo:()=>found?{faceBlendshapes:[{categories:FACECAP_SHAPES.map((x,i)=>({categoryName:x.mediapipeName,score:values[i]})).reverse()}],facialTransformationMatrixes:[{data:matrix(...angles)}]}:{faceBlendshapes:[]},close(){}};
  tracker.isLoaded=true;const video={currentTime:0,videoWidth:640,videoHeight:480};
  return {tracker,next(){video.currentTime+=1/30;return tracker.processVideoFrame(video,video.currentTime*1000);},setValues(v){values=v;},setAngles(v){angles=v;},noFace(){found=false;},shapes:FACECAP_SHAPES};
}

test('mock detector maps all 52 unordered categories and preserves yaw/pitch/roll without mirror',async()=>{
  const f=await fixture();assert.equal(f.tracker.config.mirror,false,'preview mirror must not swap anatomical channels by default');
  assert.equal(f.tracker.config.opticalMapsEnabled,false,'ordinary capture does not compute optical maps');
  assert.equal(f.tracker.config.opticalMapsFusion,false,'optical maps only change weights with explicit opt-in');
  const frame=f.next();assert.equal(frame.hasFace,true);close(frame.weights,Array.from({length:52},(_,i)=>(i+1)/53));close(frame.rotation,[17,-23,41]);
  f.noFace();assert.equal(f.next().hasFace,false);
});

test('known matrices decode each head axis; explicit output mirror swaps only paired channels and yaw/roll',async()=>{
  const f=await fixture();for(const angles of [[0,0,0],[30,0,0],[0,-20,0],[0,0,40],[-35,18,-12]]){f.setAngles(angles);close(f.next().rotation,angles);}
  const original=f.next();f.tracker.config.mirror=true;const mirrored=f.next();
  close(mirrored.rotation,[-original.rotation[0],original.rotation[1],-original.rotation[2]]);
  for(const channel of f.shapes){
    const name=channel.mediapipeName;
    const opposite=name.endsWith('Left')?name.replace(/Left$/,'Right'):name.endsWith('Right')?name.replace(/Right$/,'Left'):name;
    const index=f.shapes.find(x=>x.mediapipeName===opposite).index;
    assert.equal(mirrored.weights[channel.index],original.weights[index],channel.name);
  }
});

test('repeated neutral calibration remains zero and normalized range can still reach full expression',async()=>{
  const f=await fixture();f.setValues(Array(52).fill(.2));f.next();f.tracker.calibrateNeutralPose();
  close(f.next().weights,Array(52).fill(0));close(f.next().rotation,[0,0,0]);
  f.tracker.calibrateNeutralPose();close(f.next().weights,Array(52).fill(0));close(f.next().rotation,[0,0,0]);
  f.setValues(Array(52).fill(1));close(f.next().weights,Array(52).fill(1));
  f.tracker.resetCalibration();f.setValues(Array(52).fill(.2));close(f.next().weights,Array(52).fill(.2));close(f.next().rotation,[17,-23,41]);
});
