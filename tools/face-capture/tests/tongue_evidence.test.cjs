'use strict';
const test=require('node:test'),assert=require('node:assert/strict');
const {load}=require('./harness.cjs');
const pink=[210,65,85,255], dark=[20,15,15,255];
function image(){const data=new Uint8ClampedArray(40*32*4);for(let i=0;i<40*32;i++)data.set(dark,i*4);return data;}
function rect(data,x0,y0,x1,y1,color=pink){for(let y=y0;y<=y1;y++)for(let x=x0;x<=x1;x++)data.set(color,(y*40+x)*4);return data;}
function tongue(){return rect(image(),15,6,24,27);}

test('mouth opening, interior pink, red lips, isolated noise and detached patch do not produce tongueOut',async()=>{
  const {tongueProtrusionScore:score}=await load('tongueEvidence.ts');
  const cases={empty:image(),inside:rect(image(),10,3,29,10),lip:rect(image(),9,11,30,16),
    speckle:rect(rect(image(),14,3,25,10),20,27,20,27),detached:rect(rect(image(),14,3,25,10),14,20,25,27),
    teeth:rect(image(),14,4,25,28,[235,225,220,255]),
    diagonal:rect(image(),16,4,23,10)};
  for(let i=0;i<14;i++)rect(cases.diagonal,12+i,11+i,12+i,11+i);
  for(const [name,data] of Object.entries(cases)) assert.equal(score(data,11,16),0,name);
  const [r,g,b]=[170,130,110],skinCr=128+.5*r-.418688*g-.081312*b;
  assert.equal(score(rect(image(),14,4,25,28,[r,g,b,255]),11,16,skinCr,(r-b)/r),0,'skin matching sampled actor reference');
  // Red lipstick can have the same hue as tongue: zone/connectivity must reject it.
  const lips=rect(rect(image(),8,2,31,3),8,12,31,17);
  rect(lips,8,3,9,12);rect(lips,30,3,31,12);
  assert.equal(score(lips,11,16),0,'lip ring stays above outer-lip margin');
});

test('connected central protrusion crosses outer lip with area/width/depth; single-pixel tail cannot boost it',async()=>{
  const {tongueProtrusionScore:score}=await load('tongueEvidence.ts');
  const full=score(tongue(),11,16);assert.ok(full>.5 && full<=1);
  const shallow=rect(image(),15,6,24,20);const baseline=score(shallow,11,16);
  assert.ok(baseline>0 && baseline<full);
  rect(shallow,20,21,20,31);assert.equal(score(shallow,11,16),baseline,'thin tail has no sustained rows');
  assert.equal(score(rect(image(),20,6,21,28),11,16),0,'thin strand is not tongue area');
  assert.equal(score(rect(image(),9,18,30,28),11,16),0,'patch below lip without oral origin');
});

test('mouth normalization is invariant to roll and uniform image scaling; invalid geometry fails closed',async()=>{
  const {mouthFrame}=await load('tongueEvidence.ts');
  const points=[{x:80,y:100},{x:120,y:100},{x:100,y:94},{x:100,y:108},{x:100,y:115}];
  const base=mouthFrame(...points);assert.ok(base);
  for(const angle of [-1.2,-.4,.6,1.1])for(const scale of [.7,2]) {
    const c=Math.cos(angle),s=Math.sin(angle);
    const rotated=points.map(p=>({x:scale*(p.x*c-p.y*s)+300,y:scale*(p.x*s+p.y*c)+200}));
    const frame=mouthFrame(...rotated);assert.ok(frame);
    assert.ok(Math.abs(base.innerY-frame.innerY)<1e-9);assert.ok(Math.abs(base.outerY-frame.outerY)<1e-9);
  }
  assert.equal(mouthFrame(...points.map(()=>({x:0,y:0}))),null);
  assert.equal(mouthFrame({...points[0],x:NaN},...points.slice(1)),null);
  assert.equal(mouthFrame(points[0],points[1],points[2],{x:100,y:95},points[4]),null,'closed mouth');
});

test('finite bounded output and release; no native score bypass without visual evidence',async()=>{
  const {tongueProtrusionScore:score,updateTongueScore:update}=await load('tongueEvidence.ts');
  for(const bad of [NaN,Infinity,-Infinity]){
    assert.equal(score(tongue(),bad,16),0);assert.equal(score(tongue(),11,bad),0);
    assert.ok(Number.isFinite(update(bad,bad,bad,bad)));
  }
  assert.equal(score([],11,16),0);assert.equal(score(tongue(),16,11),0);
  assert.equal(update(0,0,1,1.5),0);
  let value=update(0,1,1,1.5);assert.ok(value>0 && value<=1);
  for(let i=0;i<8;i++)value=update(value,0,1,1.5);
  assert.equal(value,0,'release even if native estimate remains high');
  assert.equal(update(0,1,1,0),0);
});

test('actual detector releases after missing landmarks, capture failure and canvas absence',async()=>{
  let captureFails=false;
  const ctx={save(){},restore(){},setTransform(){},clearRect(){},drawImage(){if(captureFails)throw Error('frame gone');},getImageData(x,y,w,h){return {data:w===4?new Uint8ClampedArray(64).fill(128):tongue()};}};
  const document={createElement:()=>({getContext:()=>ctx})};
  const {CvTongueDetector}=await load('blendshapeEnhancer.ts',{document},{realEnhancer:true});
  const detector=new CvTongueDetector(),lm=Array(478);
  for(const [i,x,y] of [[78,80,100],[308,120,100],[13,100,94],[14,100,108],[17,100,115],[164,100,80]])lm[i]={x:x/400,y:y/300,z:0};
  const video={videoWidth:400,videoHeight:300};
  assert.ok(detector.detect(video,lm,0,1)>0);
  captureFails=true;for(let i=0;i<8;i++)detector.detect(video,lm,1,1);
  assert.equal(detector.detect(video,lm,1,1),0);
  captureFails=false;assert.ok(detector.detect(video,lm,0,1)>0);
  for(let i=0;i<8;i++)detector.detect(video,[],1,1);
  assert.equal(detector.detect(video,[],1,1),0);
  const noCanvas=await load('blendshapeEnhancer.ts',{}, {realEnhancer:true});
  assert.equal(new noCanvas.CvTongueDetector().detect(video,lm,1,1),0);
});

test('measured tip follows translated wide blob; thin distal noise does not move it',async()=>{
  const {observeTonguePatch:observe}=await load('tongueEvidence.ts');
  const base=observe(rect(image(),14,5,23,25),11,16);
  const shifted=observe(rect(image(),17,6,26,26),11,16);
  assert.equal(base.visible,true);assert.equal(shifted.visible,true);
  assert.ok(Math.abs(shifted.tip.x-base.tip.x-3/40)<1e-9);
  assert.ok(Math.abs(shifted.tip.y-base.tip.y-1/32)<1e-9);
  const noise=rect(rect(image(),14,5,23,25),19,26,19,31);
  assert.deepEqual(JSON.parse(JSON.stringify(observe(noise,11,16).tip)),JSON.parse(JSON.stringify(base.tip)));
  const absent=observe(image(),11,16);assert.equal(absent.visible,false);assert.equal(absent.tip,null);
});

test('crop inverse preserves roll and aspect; preview mirror is applied exactly once',async()=>{
  const {mouthFrame,tongueObservationToCamera:convert,tonguePreviewPoint:preview}=await load('tongueEvidence.ts');
  const frame=mouthFrame({x:80,y:100},{x:120,y:120},{x:103,y:104},{x:97,y:116},{x:94,y:122});
  assert.ok(frame);
  const observation={visible:true,tip:{x:.6,y:.7},evidenceQuality:.5};
  const converted=convert(observation,frame,640,480),tip=converted.tip;assert.ok(tip);
  const x=tip.x*640-frame.center.x,y=tip.y*480-frame.center.y;
  assert.ok(Math.abs(.5+(x*frame.tangent.x+y*frame.tangent.y)/(frame.width*1.24)-.6)<1e-9);
  assert.ok(Math.abs((x*frame.normal.x+y*frame.normal.y-frame.top)/frame.height-.7)<1e-9);
  assert.equal(preview(converted,false).x,tip.x);assert.equal(preview(converted,true).x,1-tip.x);
  assert.equal(preview(converted,true).y,tip.y);
  assert.equal(preview(undefined,true),null);assert.equal(preview({visible:false,tip,evidenceQuality:.5},false),null);
  assert.equal(preview({visible:true,tip:{x:NaN,y:.2},evidenceQuality:1},false),null);
});

test('tracker passes current observation independently of gain/lock; loss, disabled and capture failure clear it',async()=>{
  let pixels=tongue(),found=true,landmarks=true,broken=false;
  const ctx={save(){},restore(){},setTransform(){},clearRect(){},drawImage(){if(broken)throw Error('capture');},getImageData(x,y,w){return {data:w===4?new Uint8ClampedArray(64).fill(128):pixels};}};
  const document={createElement:()=>({getContext:()=>ctx})};
  const {FaceTracker}=await load('faceTracker.ts',{document},{realEnhancer:true});
  const {FACECAP_SHAPES}=await load('arkitShapes.ts');const tracker=new FaceTracker();
  tracker.config.adaptiveFiltering=false;tracker.config.smoothing=0;
  const lm=Array(478);
  for(const [i,x,y] of [[78,80,100],[308,120,100],[13,100,94],[14,100,108],[17,100,115],[164,100,80]])lm[i]={x:x/400,y:y/300,z:0};
  tracker.landmarker={detectForVideo:()=>found?{faceBlendshapes:[{categories:FACECAP_SHAPES.map(s=>({categoryName:s.mediapipeName,score:0}))}],faceLandmarks:landmarks?[lm]:[]}: {faceBlendshapes:[]}};
  tracker.isLoaded=true;const video={currentTime:0,videoWidth:400,videoHeight:300};
  const next=()=>{video.currentTime+=.04;return tracker.processVideoFrame(video,video.currentTime*1000);};
  assert.equal(next().tongueObservation.visible,true);
  tracker.lockPose();tracker.config.amplitude.overall=0;
  const locked=next();assert.equal(locked.isLocked,true);assert.equal(locked.tongueScore,0);assert.equal(locked.tongueObservation.visible,true);
  pixels=image();const gone=next();assert.equal(gone.tongueObservation.visible,false);assert.equal(gone.tongueObservation.tip,null);
  pixels=tongue();assert.equal(next().tongueObservation.visible,true);
  tracker.config.tongueDetection=false;assert.equal(next().tongueObservation.visible,false);
  tracker.config.tongueDetection=true;assert.equal(next().tongueObservation.visible,true);
  broken=true;assert.equal(next().tongueObservation.visible,false);broken=false;
  assert.equal(next().tongueObservation.visible,true);landmarks=false;assert.equal(next().tongueObservation.visible,false);landmarks=true;
  assert.equal(next().tongueObservation.visible,true);found=false;const lost=next();assert.equal(lost.hasFace,false);assert.equal(lost.tongueObservation.tip,null);
  found=true;pixels=image();assert.equal(next().tongueObservation.visible,false);
});
