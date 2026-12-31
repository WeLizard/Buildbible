/* Browser image IO subset from TileLab: PNG import and 8/16-bit PNG export. */
(function(root){
'use strict';
const IO={},C=root.TLCore,utf8=new TextDecoder();
async function streamBytes(bytes,kind,compress=false){
 const Klass=compress?CompressionStream:DecompressionStream;
 if(typeof Klass==='undefined')throw new Error('Нужен современный Chrome или Edge: браузер не поддерживает встроенное сжатие.');
 const stream=new Blob([bytes]).stream().pipeThrough(new Klass(kind));return new Uint8Array(await new Response(stream).arrayBuffer());
}
function ascii(a,i,n){return String.fromCharCode(...a.subarray(i,i+n));}
IO.decodePNG=async function(bytes){
 const a=new Uint8Array(bytes),dv=new DataView(a.buffer,a.byteOffset,a.byteLength);
 if(a.length<33||a[0]!==137||ascii(a,1,3)!=='PNG')throw new Error('Некорректный PNG.');
 let w=0,h=0,bit=0,color=0,interlace=0,idat=[],palette=null,trns=null;
 for(let p=8;p+12<=a.length;){const len=dv.getUint32(p),tag=ascii(a,p+4,4);if(len>268435456||p+len+12>a.length)throw new Error('PNG повреждён.');const data=a.subarray(p+8,p+8+len);
 if(tag==='IHDR'){w=dv.getUint32(p+8);h=dv.getUint32(p+12);bit=data[8];color=data[9];interlace=data[12];}
 if(tag==='IDAT')idat.push(data);if(tag==='PLTE')palette=data;if(tag==='tRNS')trns=data;p+=len+12;if(tag==='IEND')break;}
 if(w<4||h<4||w>4096||h>4096||w*h>16777216)throw new Error('Поддерживаются карты от 4×4 до 4096×4096 пикселей.');
 if(interlace)throw new Error('PNG с чересстрочной развёрткой: используется декодер браузера (8 бит).');
 const channels={0:1,2:3,3:1,4:2,6:4}[color];if(!channels)throw new Error('Неподдерживаемый тип PNG.');
 const rowBytes=Math.ceil(w*channels*bit/8),bpp=Math.max(1,Math.ceil(channels*bit/8));
 let total=idat.reduce((s,b)=>s+b.length,0),packed=new Uint8Array(total),o=0;for(const b of idat){packed.set(b,o);o+=b.length;}
 const raw=await streamBytes(packed,'deflate');if(raw.length!==(rowBytes+1)*h)throw new Error('Некорректная длина данных PNG.');
 const pixels=new Uint8Array(rowBytes*h);let p=0;
 const paeth=(a,b,c)=>{const v=a+b-c,da=Math.abs(v-a),db=Math.abs(v-b),dc=Math.abs(v-c);return da<=db&&da<=dc?a:db<=dc?b:c;};
 for(let y=0;y<h;y++){const filter=raw[p++];if(filter>4)throw new Error('Некорректный фильтр PNG.');for(let x=0;x<rowBytes;x++){
 const i=y*rowBytes+x,left=x>=bpp?pixels[i-bpp]:0,up=y?pixels[i-rowBytes]:0,ul=y&&x>=bpp?pixels[i-rowBytes-bpp]:0;
 pixels[i]=(raw[p++]+(filter===1?left:filter===2?up:filter===3?Math.floor((left+up)/2):filter===4?paeth(left,up,ul):0))&255;
 }}
 const data=new Float32Array(w*h),max=2**bit-1;let transparent=false;
 function read(y,sample){const start=y*rowBytes;if(bit===16)return (pixels[start+sample*2]*256+pixels[start+sample*2+1]);if(bit===8)return pixels[start+sample];const shift=8-bit-(sample*bit)%8;return (pixels[start+(sample*bit>>3)]>>shift)&max;}
 for(let y=0;y<h;y++)for(let x=0;x<w;x++){
 let v,alpha=1,s=x*channels;
 if(color===0){const rawv=read(y,s);v=rawv/max;if(trns&&rawv===(trns[0]*256+trns[1]))alpha=0;}
 else if(color===3){const ix=read(y,x);if(!palette||ix*3+2>=palette.length)throw new Error('Палитра PNG повреждена.');v=(.299*palette[ix*3]+.587*palette[ix*3+1]+.114*palette[ix*3+2])/255;alpha=trns&&ix<trns.length?trns[ix]/255:1;}
 else if(color===4){v=read(y,s)/max;alpha=read(y,s+1)/max;}
 else {const rr=read(y,s),gg=read(y,s+1),bb=read(y,s+2);v=(.299*rr+.587*gg+.114*bb)/max;if(color===6)alpha=read(y,s+3)/max;
 if(color===2&&trns&&rr===trns[0]*256+trns[1]&&gg===trns[2]*256+trns[3]&&bb===trns[4]*256+trns[5])alpha=0;}
 if(alpha<1)transparent=true;data[y*w+x]=v*alpha;
 }
 return {data,width:w,height:h,bitDepth:bit,transparent,source:'PNG'};
};
IO.loadImage=async function(file){
 if(file.size>128*1024*1024)throw new Error('Файл больше 128 МБ.');
 if(file.name.toLowerCase().endsWith('.png')){
  const bytes=await file.arrayBuffer();
  try{return {...await IO.decodePNG(bytes),name:file.name};}
  catch(err){if(!/чересстроч/.test(err.message))throw err;}
 }
 const url=URL.createObjectURL(file);
 try {
  const image=new Image();image.src=url;await image.decode();const w=image.naturalWidth,h=image.naturalHeight;
  if(w<4||h<4||w>4096||h>4096||w*h>16777216)throw new Error('Поддерживаются карты от 4×4 до 4096×4096 пикселей.');
  const canvas=document.createElement('canvas');canvas.width=w;canvas.height=h;const ctx=canvas.getContext('2d',{willReadFrequently:true});ctx.drawImage(image,0,0);const px=ctx.getImageData(0,0,w,h).data,data=new Float32Array(w*h);let transparent=false;
  for(let i=0;i<data.length;i++){const k=i*4,alpha=px[k+3]/255;if(alpha<1)transparent=true;data[i]=(.299*px[k]+.587*px[k+1]+.114*px[k+2])/255*alpha;}
  return {data,width:w,height:h,bitDepth:8,transparent,name:file.name,source:/\.png$/i.test(file.name)?'PNG (браузер, 8 бит)':file.name.split('.').pop().toUpperCase()};
 }finally{URL.revokeObjectURL(url);}
};
let crcTable;
function crc32(a){if(!crcTable){crcTable=new Uint32Array(256);for(let i=0;i<256;i++){let c=i;for(let j=0;j<8;j++)c=(c&1)?0xedb88320^(c>>>1):c>>>1;crcTable[i]=c>>>0;}}let c=0xffffffff;for(const b of a)c=crcTable[(c^b)&255]^(c>>>8);return (c^0xffffffff)>>>0;}
function chunk(type,data){const a=new Uint8Array(12+data.length),d=new DataView(a.buffer);d.setUint32(0,data.length);for(let i=0;i<4;i++)a[4+i]=type.charCodeAt(i);a.set(data,8);d.setUint32(8+data.length,crc32(a.subarray(4,8+data.length)));return a;}
IO.encodePNG=async function(data,w,h,bit=8){
 if(![8,16].includes(bit))throw new Error('PNG: неверная битность.');const bpp=bit/8,row=w*bpp+1,raw=new Uint8Array(row*h),max=bit===16?65535:255;
 for(let y=0;y<h;y++){const p=y*row;raw[p]=0;for(let x=0;x<w;x++){const v=Math.round(C.clamp(data[y*w+x])*max);if(bit===8)raw[p+1+x]=v;else {raw[p+1+x*2]=v>>8;raw[p+2+x*2]=v&255;}}}
 const header=new Uint8Array(13),d=new DataView(header.buffer);d.setUint32(0,w);d.setUint32(4,h);header[8]=bit;header[9]=0;
 const packed=await streamBytes(raw,'deflate',true);return new Blob([new Uint8Array([137,80,78,71,13,10,26,10]),chunk('IHDR',header),chunk('IDAT',packed),chunk('IEND',new Uint8Array())],{type:'image/png'});
};
IO.download=function(blob,name){const url=URL.createObjectURL(blob),a=document.createElement('a');a.href=url;a.download=name;a.hidden=true;document.body.appendChild(a);a.click();a.remove();setTimeout(()=>URL.revokeObjectURL(url),10000);};
root.TLBrushIO=IO;
})(typeof self!=='undefined'?self:globalThis);
