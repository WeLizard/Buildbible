'use strict';
const fs=require('node:fs'),path=require('node:path'),vm=require('node:vm');
const esbuild=require('../node_modules/esbuild');
const root=path.resolve(__dirname,'..');
async function load(entry, overrides={}, {realEnhancer=false}={}) {
  const result=await esbuild.build({entryPoints:[path.join(root,'src/services',entry)],bundle:true,write:false,format:'cjs',platform:'node',plugins:[{name:'no-ml',setup(build){
    build.onResolve({filter:/^@mediapipe\/tasks-vision$|^\.\/blendshapeEnhancer$/},args=>realEnhancer && args.path==='./blendshapeEnhancer' ? undefined : ({path:args.path,namespace:'stub'}));
    build.onLoad({filter:/.*/,namespace:'stub'},args=>({contents:args.path.includes('blendshapeEnhancer')?'export class BlendshapeEnhancer { enhance(weights){return [...weights]} clearTongueObservation(){} reset(){} }':'export const FilesetResolver={forVisionTasks(){throw Error("Real model prohibited")}};export const FaceLandmarker={createFromOptions(){throw Error("Real model prohibited")}};'}));
  }}]});
  const module={exports:{}};
  const context={module,exports:module.exports,console,performance:{now:()=>1000},localStorage:{getItem:()=>null,setItem(){}},setInterval:()=>1,clearInterval(){},setTimeout,clearTimeout,AbortSignal,TextEncoder,...overrides};
  vm.runInNewContext(result.outputFiles[0].text,context,{filename:entry});
  return module.exports;
}
// fetch stub for the BuildBible tool route: every call is POST /api/workbench/tools/face-capture/action
// with {action, payload}; ``calls`` keeps {action, payload}.
function bridgeFixture(options={}){
  let now=1000;const calls=[],timers=new Map();let counter=0;
  return {calls,timers,advance(ms=50){now+=ms;},acts:name=>calls.filter(x=>x.action===name),overrides:{performance:{now:()=>now},setInterval:fn=>{timers.set(++counter,fn);return counter;},clearInterval:id=>timers.delete(id),fetch:async(url,init={})=>{
    if(url!=='/api/workbench/tools/face-capture/action')throw Error('unexpected request '+url);
    const {action,payload}=JSON.parse(init.body);calls.push({action,payload});
    if(options.respond){const response=await options.respond(action,payload);if(response)return response;}
    const body=action==='start'?{session:'private-session'}:{ok:true};
    return {ok:true,status:200,json:async()=>body};
  }}};
}
const refuse=detail=>({ok:false,status:400,json:async()=>({detail})});
const plain=value=>JSON.parse(JSON.stringify(value));
module.exports={load,bridgeFixture,refuse,plain,root};
