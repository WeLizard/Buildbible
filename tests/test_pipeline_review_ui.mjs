import test from 'node:test';
import assert from 'node:assert/strict';
import { bound, eligiblePins, readRound, newEditor, syncEditor, acceptServerDraft, reviewPacket, verdictPacket, retryPacket } from '../src/buildbible/web/pipeline-review.js';

const sha = 'a'.repeat(64), second = 'b'.repeat(64);
const job = 'j-' + '1'.repeat(24);
const pin = { job,output:'video',sha };
const take = { n:2,job,status:'review',outputs:{
  video:{file:'out/main.mp4',sha}, evidence:{file:'out/evidence.json',sha:second},
  draft:{file:'out/draft.png'}, other:{file:'out/ref.png',sha:second},
}};
const round = { n:1,text:'First note' };

test('only exact displayed outputs are opt-in targets; a supplied pin cannot switch', () => {
  assert.equal(bound(take), false);
  assert.deepEqual(eligiblePins(take), [pin,{job,output:'other',sha:second}]);
  assert.equal(readRound(take).target, null);
  const review = { revision:2,target:pin,draft:null,rounds:[round] };
  assert.deepEqual(readRound({...take,review}).target,pin);
  assert.equal(readRound({...take,job:'j-'+'2'.repeat(24),review}).target,null);
});

test('server round and verdict packets identify the exact immutable take', () => {
  const view = readRound({...take,review_required:true});
  const editor = newEditor(view);
  editor.choice = 'video';
  editor.text = 'Second note';
  assert.deepEqual(reviewPacket(editor,'draft'), {action:'draft',expected_revision:0,target:pin,text:'Second note'});
  const server = syncEditor(editor, readRound({...take,review:{
    revision:1,target:pin,draft:{text:'Second note'},rounds:[],
  }}), {acknowledged:true});
  assert.deepEqual(reviewPacket(server,'submit'), {action:'submit',expected_revision:1,target:pin});
  assert.throws(() => verdictPacket(server));
  const submitted = syncEditor(server,readRound({...take,review:{revision:2,target:pin,draft:null,rounds:[round]}}),
    {acknowledged:true});
  assert.deepEqual(verdictPacket(submitted),{review_revision:2,review_target:pin});
});

test('polling preserves unsent text and refuses to silently rebase stale drafts', () => {
  const editor = newEditor(readRound({...take,review:{revision:1,target:pin,draft:{text:'Old'},rounds:[]}}));
  editor.text = 'My unsent text';
  const remote = readRound({...take,review:{revision:2,target:pin,draft:{text:'Other tab'},rounds:[]}});
  const stale = syncEditor(editor, remote);
  assert.equal(stale.text,'My unsent text');
  assert.equal(stale.observed.draft,'Other tab');
  assert.throws(() => reviewPacket(stale,'draft'));
  const preserved = acceptServerDraft(stale,true);
  assert.deepEqual(reviewPacket(preserved,'draft'), {action:'draft',expected_revision:2,target:pin,text:'My unsent text'});
  assert.equal(acceptServerDraft(stale,false).text,'Other tab');
});

test('legacy retake remains unbound; reviewed retake specifies exact rejected source at current revision', () => {
  assert.deepEqual(retryPacket({...take,status:'rejected'},{}),{});
  assert.deepEqual(retryPacket({...take,status:'rejected',review_required:true,review:{
    revision:3,target:pin,draft:null,rounds:[round],verdict_round:1,
  }},{seed:13}),{
    source_take:2,review_revision:3,review_target:pin,edits:{seed:13},
  });
  assert.deepEqual(retryPacket({...take,status:'failed',review_required:true},{}),{source_take:2,edits:{}});
  assert.throws(() => retryPacket({...take,status:'approved',review_required:true},{}));
});
