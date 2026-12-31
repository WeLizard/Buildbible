import test from 'node:test';
import assert from 'node:assert/strict';
import { readTrace, boneStats, mostChanged, transform } from '../src/buildbible/extensions/motion_studio/ui/bench/pose-trace.mjs';
import { contactRange, contactFile } from '../src/buildbible/extensions/motion_studio/ui/bench/pose-contacts.mjs';

const q = Math.SQRT1_2;
const at = (x=0,y=0,z=0) => [x,y,z,0,0,0,1];
const hinge = [1,0,0,0,q,0,q];
const raw = () => ({
  unity:true, fps:24, actor:'marker', schema:'unity-poses/2', parents:{Hand:'Arm'},
  frames:{0:{Hand:at(1),Arm:at()},1:{Hand:at(0,0,-1),Arm:at()}},
  samples:{
    0:{root:at(),beforeRoot:at(),time:0,before:{Hand:at(.7)},supports:{door:at()}},
    1:{root:at(1),time:.1,before:{Hand:[0,0,-1,0,-q,0,-q]},supports:{door:hinge}}}
});
const args = {name:'Hand',from:0,to:1,support:'door'};
test('actor space, shortest rotation, world root, time', () => {
  const t=readTrace(raw()), s=boneStats(t,'Hand');
  assert.equal(t.parents.get('Hand'),'Arm');
  assert.equal(t.rows[1].time,.1);
  assert.equal(mostChanged(t)[0].i,0);
  assert.ok(Math.abs(s.series[0].del-.3)<1e-6);
  assert.ok(Math.abs(s.series[1].deltaAngle-90)<1e-6);
  assert.equal(s.series[1].change,1);
  assert.ok(Math.abs(transform(hinge,transform(hinge,[1,2,3]),true)[2]-3)<1e-6);
});
test('fixed grip on a moving hinge, controlled separation and tangent drift', () => {
  const r=raw(), t=readTrace(r);
  const c=contactRange(t,args);
  assert.ok(c.frames[1].delta<1e-6);
  assert.equal(contactRange(t,{...args,support:''}).frames[1].delta,1);
  assert.equal(contactFile(t,[c]).schema,'unity-contacts/1');
  r.frames[1].Hand=at(.003,-.004,-1);
  const p=contactRange(t,args).frames[1];
  assert.ok(Math.abs(p.tangent-.003)<1e-6);
  assert.ok(Math.abs(p.normal+.004)<1e-6);
  assert.ok(Math.abs(p.delta-.005)<1e-6);
});
test('local contact offset follows bone rotation and missing supports stop evaluation', () => {
  const r=raw(); r.frames[1].Hand=[0,0,-1,0,q,0,q];
  const t=readTrace(r);
  assert.ok(contactRange(t,{...args,offset:[.09,0,0]}).frames[1].delta<1e-6);
  delete r.samples[1].supports.door;
  assert.throws(()=>contactRange(t,args),/опоры/);
  assert.throws(()=>contactRange(t,{...args,offset:[Infinity,1,1]}));
  assert.throws(()=>contactRange(t,{...args,to:0}));
});
test('legacy, gaps and missing early poses never create fake deltas', () => {
  const r=raw(), t=readTrace({unity:true,fps:24,frames:r.frames});
  assert.equal(boneStats(t,'Hand').move,-1);
  assert.equal(boneStats(t,'Hand').correction,-1);
  r.frames[2]=r.frames[1];delete r.frames[1];r.samples[2]=r.samples[1];delete r.samples[1];
  assert.equal(boneStats(readTrace(r),'Hand').move,-1);
  assert.throws(()=>contactRange(readTrace(r),args),/Пропуск/);
  delete r.samples[2];
  assert.equal(boneStats(readTrace(r),'Hand').series[1].deltaAngle,null);
});
test('invalid support or nonfinite data are rejected', () => {
  const r=raw(); r.samples[1].supports.door=[1,2,3];
  assert.throws(()=>readTrace(r),/опоры/);
  r.samples[1].supports.door=at(Infinity);
  assert.throws(()=>readTrace(r));
  assert.throws(()=>readTrace({unity:true,frames:{},fps:24}));
});