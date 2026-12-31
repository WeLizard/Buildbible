'use strict';
importScripts('./core.js');
const C=self.TLCore;
let current=null,original=null,width=0,height=0,changed=false;
function preview(reason){
  if(!current)return;
  const scale=Math.min(1,384/Math.max(width,height));
  const w=Math.max(1,Math.round(width*scale)),h=Math.max(1,Math.round(height*scale));
  const rgba=new Uint8ClampedArray(w*h*4);
  for(let y=0;y<h;y++)for(let x=0;x<w;x++){
    const sx=Math.min(width-1,Math.floor(x*width/w));
    const sy=Math.min(height-1,Math.floor(y*height/h));
    const value=Math.round(C.clamp(current[sy*width+sx])*255);
    const at=(y*w+x)*4;rgba[at]=rgba[at+1]=rgba[at+2]=value;rgba[at+3]=255;
  }
  self.postMessage({type:'preview',reason,width:w,height:h,rgba,changed},[rgba.buffer]);
}
self.onmessage=function(event){
  const message=event.data||{};
  try{
    if(message.type==='load'){
      width=message.width;height=message.height;
      current=new Float32Array(message.data);original=current.slice();changed=false;preview('load');
      return;
    }
    if(message.type==='current'){
      width=message.width;height=message.height;current=new Float32Array(message.data);changed=false;preview('current');
      return;
    }
    if(message.type==='dabs'){
      if(!current)throw new Error('Сначала загрузите карту.');
      for(const dab of message.dabs){
        changed=C.brushDab(current,width,height,dab.x,dab.y,message.options,original)>0||changed;
      }
      preview();return;
    }
    if(message.type==='finish'){
      if(!current)throw new Error('Нет карты для сохранения правки.');
      const copy=current.slice();
      self.postMessage({type:'finish',width,height,data:copy.buffer,changed},[copy.buffer]);
      changed=false;return;
    }
    throw new Error('Неизвестная команда кисти.');
  }catch(error){self.postMessage({type:'error',message:error?.message||String(error)});}
};
