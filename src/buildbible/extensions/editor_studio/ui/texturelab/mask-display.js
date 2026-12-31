/** Display-only sRGB colours. Never used as input to generation or GLB export. */
export function maskDisplayRGB(r,g,b,mode='contrast',color='#00e5ff'){
  if(mode==='fixed'){
    if(!/^#[0-9a-f]{6}$/i.test(color))throw new Error('Invalid mask colour');
    return [parseInt(color.slice(1,3),16),parseInt(color.slice(3,5),16),parseInt(color.slice(5,7),16)];
  }
  const inverse=[255-r,255-g,255-b];
  if(mode==='inverse')return inverse;
  if(mode!=='contrast')throw new Error('Invalid mask display mode');
  // Inverting medium grey yields medium grey: use a luminance fallback there.
  const difference=Math.max(Math.abs(inverse[0]-r),Math.abs(inverse[1]-g),Math.abs(inverse[2]-b));
  if(difference>=76.5)return inverse;
  const v=.2126*r+.7152*g+.0722*b>=127.5?0:255;
  return [v,v,v];
}
export function maskDisplayRGBA(base,mode='contrast',color='#00e5ff'){
  if(base.length%4)throw new Error('Invalid RGBA pixels');
  if(!['contrast','inverse','fixed'].includes(mode))throw new Error('Invalid mask display mode');
  const fixed=mode==='fixed'?maskDisplayRGB(0,0,0,'fixed',color):null;
  const out=new Uint8ClampedArray(base.length);
  // No per-pixel arrays/closures: the full-resolution colour field is cached.
  for(let i=0;i<base.length;i+=4){
    const r=base[i],g=base[i+1],b=base[i+2];let x=255-r,y=255-g,z=255-b;
    if(fixed){x=fixed[0];y=fixed[1];z=fixed[2];}
    else if(mode==='contrast'&&Math.max(Math.abs(x-r),Math.abs(y-g),Math.abs(z-b))<76.5)
      x=y=z=.2126*r+.7152*g+.0722*b>=127.5?0:255;
    out[i]=x;out[i+1]=y;out[i+2]=z;out[i+3]=255;
  }
  return out;
}

/** MeshBasic overlay shader: retain skin/morph/UV plumbing from Three r173.
 * Mask is data (NoColorSpace); the base map is linear-decoded by WebGL.
 * Output inversion is calculated in display/sRGB space, after colours conversion.
 */
export function patchMaskDisplayShader(shader,uniforms){
  Object.assign(shader.uniforms,uniforms);
  shader.fragmentShader='uniform sampler2D tlBase; uniform float tlMode; uniform vec3 tlFixed;\n'+shader.fragmentShader;
  shader.fragmentShader=shader.fragmentShader.replace('#include <colorspace_fragment>',`#include <colorspace_fragment>
    vec3 tlRGB=linearToOutputTexel(vec4(texture2D(tlBase,vMapUv).rgb,1.0)).rgb;
    vec3 tlInverse=vec3(1.0)-tlRGB;
    vec3 tlColor=tlInverse;
    if(tlMode<0.5){
      vec3 tlDelta=abs(tlInverse-tlRGB);
      if(max(max(tlDelta.r,tlDelta.g),tlDelta.b)<0.3)
        tlColor=vec3(dot(tlRGB,vec3(0.2126,0.7152,0.0722))>=0.5?0.0:1.0);
    } else if(tlMode>1.5) tlColor=tlFixed;
    gl_FragColor.rgb=tlColor;
  `);
}
