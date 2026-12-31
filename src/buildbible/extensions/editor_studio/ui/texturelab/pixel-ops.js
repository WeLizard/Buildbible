/** Exact outside-mask preservation; the generator never owns original alpha. */
export function blendMasked(base, edit, mask, confidenceAlpha=false){
  if(base.length!==edit.length||base.length!==mask.length||base.length%4)throw new Error('RGBA sizes differ');
  const out=new Uint8ClampedArray(base);
  for(let i=0;i<base.length;i+=4){const a=(confidenceAlpha?Math.min(mask[i+3],edit[i+3]):mask[i+3])/255;if(!a)continue;
    for(let k=0;k<3;k++)out[i+k]=Math.round(base[i+k]*(1-a)+edit[i+k]*a);
  }return out;
}
