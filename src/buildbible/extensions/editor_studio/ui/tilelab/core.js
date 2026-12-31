/* WeLizard TileLab — numerical height-map tools. No runtime dependencies. */
(function(root){
'use strict';
const C={};
const clamp=(v,a=0,b=1)=>Math.max(a,Math.min(b,v));
const wrap=(v,n)=>((v%n)+n)%n;
C.clamp=clamp; C.wrap=wrap;
C.sample=function(a,w,h,u,v){
  const x=wrap(u,1)*w,y=wrap(v,1)*h,ix=Math.floor(x),iy=Math.floor(y),tx=x-ix,ty=y-iy;
  const j=(ix+1)%w,k=(iy+1)%h;
  return (a[iy*w+ix]*(1-tx)+a[iy*w+j]*tx)*(1-ty)+(a[k*w+ix]*(1-tx)+a[k*w+j]*tx)*ty;
};
C.resize=function(a,w,h,nw,nh){
 const out=new Float32Array(nw*nh);
 for(let y=0;y<nh;y++){const sy=(nh===1?0:y/(nh-1))*(h-1),iy=Math.floor(sy),ky=Math.min(h-1,iy+1),ty=sy-iy;
 for(let x=0;x<nw;x++){const sx=(nw===1?0:x/(nw-1))*(w-1),ix=Math.floor(sx),jx=Math.min(w-1,ix+1),tx=sx-ix;
 out[y*nw+x]=(a[iy*w+ix]*(1-tx)+a[iy*w+jx]*tx)*(1-ty)+(a[ky*w+ix]*(1-tx)+a[ky*w+jx]*tx)*ty;}}
 return out;
};
/* A real, periodic resample of a single height tile. Positive shift moves
   the pattern right/down. Scale=2 means larger motifs, NOT twice as many tiles.
   Read from an immutable source on every preview; never resample a preview. */
C.transformHeight=function(a,w,h,o={}){
 const sx=Number(o.scaleX??1),sy=Number(o.scaleY??sx),dx=Number(o.shiftX??0),dy=Number(o.shiftY??0);
 if(!Number.isFinite(sx)||!Number.isFinite(sy)||sx<.25||sy<.25||sx>4||sy>4||!Number.isFinite(dx)||!Number.isFinite(dy))throw Error('Неверные параметры преобразования.');
 if(a.length!==w*h)throw Error('Размеры карты не совпадают с данными.');
 const out=new Float32Array(a.length),px=dx*w,py=dy*h;
 // Integer circular translation is lossless, including 16-bit source values.
 if(sx===1&&sy===1&&Math.abs(px-Math.round(px))<1e-7&&Math.abs(py-Math.round(py))<1e-7){
  const ix=Math.round(px),iy=Math.round(py);
  for(let y=0;y<h;y++)for(let x=0;x<w;x++)out[y*w+x]=a[wrap(y-iy,h)*w+wrap(x-ix,w)];
  return out;
 }
 const nx=Math.min(4,Math.max(1,Math.ceil(1/sx))),ny=Math.min(4,Math.max(1,Math.ceil(1/sy)));
 for(let y=0;y<h;y++)for(let x=0;x<w;x++){
  let val=0;
  for(let j=0;j<ny;j++)for(let i=0;i<nx;i++){
   const u=((x+((i+.5)/nx-.5))/w-.5-dx)/sx+.5;
   const v=((y+((j+.5)/ny-.5))/h-.5-dy)/sy+.5;
   val+=C.sample(a,w,h,u,v);
  }
  out[y*w+x]=val/(nx*ny);
 }
 return out;
};
C.boxBlur=function(a,w,h,r,passes=2){
 if(r<=0)return a.slice();r=Math.max(1,Math.min(Math.ceil(r),Math.floor(Math.min(w,h)/3)));
 let src=a.slice(),tmp=new Float32Array(a.length),dst=new Float32Array(a.length);const inv=1/(2*r+1);
 for(let p=0;p<passes;p++){
  for(let y=0;y<h;y++){let s=0;for(let k=-r;k<=r;k++)s+=src[y*w+wrap(k,w)];
   for(let x=0;x<w;x++){tmp[y*w+x]=s*inv;s+=src[y*w+wrap(x+r+1,w)]-src[y*w+wrap(x-r,w)];}}
  for(let x=0;x<w;x++){let s=0;for(let k=-r;k<=r;k++)s+=tmp[wrap(k,h)*w+x];
   for(let y=0;y<h;y++){dst[y*w+x]=s*inv;s+=tmp[wrap(y+r+1,h)*w+x]-tmp[wrap(y-r,h)*w+x];}}
  [src,dst]=[dst,src];
 }
 return src;
};
C.adjust=function(a,w,h,o){
 let out=new Float32Array(a.length),low=o.low??0,high=o.high??1,gamma=Math.max(.1,o.gamma??1),range=Math.max(.001,high-low);
 for(let i=0;i<a.length;i++){let t=clamp((a[i]-low)/range);t=Math.pow(t,gamma);out[i]=o.invert?1-t:t;}
 if(o.blur>0){const r=o.blur,whole=Math.ceil(r),b=C.boxBlur(out,w,h,whole);const mix=r/whole;
 for(let i=0;i<out.length;i++)out[i]+=(b[i]-out[i])*mix;}
 return out;
};
/* Seam-aware periodic brush. Every dab edits the single source tile on a torus:
   its left/right and top/bottom neighbours are sampled with wrap-around.
   Thus any of the nine visible repeats edits the SAME pixels and crossing a
   border edits both sides of the original tile. No full-row/column warp. */
C.brushDab=function(a,w,h,cx,cy,options={},original=null){
 const mode=options.mode||'heal',radius=clamp(Number(options.radius)||10,1,Math.min(w,h)*.45);
 const strength=clamp(options.strength===undefined?.75:Number(options.strength),0,1),softness=clamp(options.softness===undefined?.7:Number(options.softness),0,1);
 if(strength<=0)return 0;
 const left=Math.floor(cx-radius),right=Math.ceil(cx+radius),top=Math.floor(cy-radius),bottom=Math.ceil(cy+radius);
 const step=Math.max(1,Math.round(radius*(mode==='heal'?.23:.11))),padding=2*step+1;
 let target=null,pw=0,px=0,py=0;
 if(mode!=='restore'||!original){
  // Two separable box passes approximate a smooth Gaussian. The halo is
  // wider than the whole filter support, so patch boundaries never leak
  // into the edited disk. Every source lookup wraps at the actual tile.
  px=left-padding;py=top-padding;pw=right-left+1+2*padding;const ph=bottom-top+1+2*padding,patch=new Float32Array(pw*ph);
  for(let y=0;y<ph;y++){const row=wrap(py+y,h)*w;for(let x=0;x<pw;x++)patch[y*pw+x]=a[row+wrap(px+x,w)];}
  target=C.boxBlur(patch,pw,ph,step,2);
 }
 const r2=radius*radius,inner=1-(.08+.89*softness);let count=0;
 for(let y=top;y<=bottom;y++)for(let x=left;x<=right;x++){
  const d2=(x-cx)*(x-cx)+(y-cy)*(y-cy);if(d2>=r2)continue;
  const t=clamp((Math.sqrt(d2)/radius-inner)/(1-inner)),weight=strength*(1-t*t*(3-2*t));
  const id=wrap(y,h)*w+wrap(x,w),old=a[id],value=target?target[(y-py)*pw+x-px]:original[id];
  a[id]=clamp(old+(value-old)*weight);count++;
 }
 return count;
};
C.metrics=function(a,w,h){
 if(w<4||h<4)throw new Error('Изображение должно быть не меньше 4×4 пикселей.');
 let sum=0,sum2=0,min=1,max=0,low=0,high=0;const histogram=new Uint32Array(256);
 let dx2=0,dy2=0,dxn=0,dyn=0;
 // Scan every pixel for histograms and local step statistics; no false zero from downsampling.
 for(let y=0;y<h;y++)for(let x=0;x<w;x++){
  const i=y*w+x,t=a[i];min=Math.min(min,t);max=Math.max(max,t);sum+=t;sum2+=t*t;histogram[Math.min(255,Math.max(0,Math.round(t*255)))]++;
  if(t<=1/255)low++;if(t>=254/255)high++;
  if(x<w-1){const d=a[i+1]-t;dx2+=d*d;dxn++;}if(y<h-1){const d=a[i+w]-t;dy2+=d*d;dyn++;}
 }
 function edge(isX){let d2=0,ad=0,mx=0,s2=0;const n=isX?h:w,deltas=new Float32Array(n);
 for(let j=0;j<n;j++){
  const first=isX?j*w:j,last=isX?j*w+w-1:(h-1)*w+j,step=isX?1:w;
  const d=a[first]-a[last],s=(a[first+step]-a[first])-(a[last]-a[last-step]);
  deltas[j]=Math.abs(d);d2+=d*d;ad+=Math.abs(d);mx=Math.max(mx,Math.abs(d));s2+=s*s;
 }
 const sorted=Array.from(deltas).sort((a,b)=>a-b),base=Math.sqrt((isX?dx2:dy2)/Math.max(1,isX?dxn:dyn)),rms=Math.sqrt(d2/n);
 return {rms,mean:ad/n,max:mx,p95:sorted[Math.floor((n-1)*.95)],slope:Math.sqrt(s2/n),baseline:base,ratio:rms/Math.max(base,1/255),deltas};}
 const n=a.length,mean=sum/n;
 return {min,max,mean,std:Math.sqrt(Math.max(0,sum2/n-mean*mean)),low:low/n,high:high/n,histogram,x:edge(true),y:edge(false)};
};
C.diffRMS=function(a,b){let s=0;for(let i=0;i<a.length;i++){const d=a[i]-b[i];s+=d*d;}return Math.sqrt(s/a.length);};
C.generateDemo=function(n=512,kind='broken'){
 const a=new Float32Array(n*n);
 for(let y=0;y<n;y++)for(let x=0;x<n;x++){
 const u=x/n,v=y/n,flow=u*8+.25*Math.sin(v*4*Math.PI)+.08*Math.sin(v*10*Math.PI);
 const ridge=.5+.5*Math.cos(2*Math.PI*flow),detail=.5+.5*Math.cos(2*Math.PI*(u*45+.4*Math.sin(v*8*Math.PI)));
 let h=.18+.6*Math.pow(ridge,1.8)+.1*detail*ridge;
 if(kind==='broken')h+=.18*u+.12*v;
 a[y*n+x]=clamp(h);
 }return a;
};
/* Geometry and projections use z-up and millimetres. */
C.normals=function(pos,idx){
 const n=new Float32Array(pos.length);
 for(let i=0;i<idx.length;i+=3){const a=idx[i]*3,b=idx[i+1]*3,c=idx[i+2]*3,ux=pos[b]-pos[a],uy=pos[b+1]-pos[a+1],uz=pos[b+2]-pos[a+2],vx=pos[c]-pos[a],vy=pos[c+1]-pos[a+1],vz=pos[c+2]-pos[a+2],nx=uy*vz-uz*vy,ny=uz*vx-ux*vz,nz=ux*vy-uy*vx;
 for(const k of [a,b,c]){n[k]+=nx;n[k+1]+=ny;n[k+2]+=nz;}}
 for(let i=0;i<n.length;i+=3){const len=Math.hypot(n[i],n[i+1],n[i+2])||1;n[i]/=len;n[i+1]/=len;n[i+2]/=len;}return n;
};
C.weld=function(pos,idx,tolerance=1e-5){
 const map=new Map(),p=[],remap=new Uint32Array(pos.length/3);
 for(let i=0;i<remap.length;i++){const x=pos[i*3],y=pos[i*3+1],z=pos[i*3+2],key=`${Math.round(x/tolerance)},${Math.round(y/tolerance)},${Math.round(z/tolerance)}`;let at=map.get(key);if(at===undefined){at=p.length/3;map.set(key,at);p.push(x,y,z);}remap[i]=at;}
 const tris=[];for(let i=0;i<idx.length;i+=3){const a=remap[idx[i]],b=remap[idx[i+1]],c=remap[idx[i+2]];if(a!==b&&b!==c&&c!==a)tris.push(a,b,c);}
 const positions=new Float32Array(p),indices=new Uint32Array(tris);return {positions,indices,normals:C.normals(positions,indices)};
};
C.normalizeMesh=function(mesh,size=60){
 const p=mesh.positions;let min=[Infinity,Infinity,Infinity],max=[-Infinity,-Infinity,-Infinity];
 for(let i=0;i<p.length;i+=3)for(let k=0;k<3;k++){min[k]=Math.min(min[k],p[i+k]);max[k]=Math.max(max[k],p[i+k]);}
 const span=Math.max(...max.map((v,k)=>v-min[k]));if(!(span>0))throw new Error('У модели нулевой размер.');
 const out=new Float32Array(p.length);for(let i=0;i<p.length;i+=3)for(let k=0;k<3;k++)out[i+k]=(p[i+k]-(min[k]+max[k])/2)*size/span;
 return {positions:out,indices:mesh.indices.slice(),normals:C.normals(out,mesh.indices),sourceBounds:{min,max},scale:size/span};
};
C.makeMesh=function(type,size=60,quality=1){
 let p=[],idx=[];
 if(type==='sphere'){
 const W=[160,320,512,720][quality],H=W/2,r=size/2;
 // One vertex per pole; no duplicate pole triangles or longitude cracks.
 p.push(0,0,r);
 for(let j=1;j<H;j++){const lat=Math.PI*j/H;for(let i=0;i<W;i++){const t=2*Math.PI*i/W;p.push(r*Math.sin(lat)*Math.cos(t),r*Math.sin(lat)*Math.sin(t),r*Math.cos(lat));}}
 const south=p.length/3;p.push(0,0,-r);
 for(let i=0;i<W;i++)idx.push(0,1+i,1+(i+1)%W);
 for(let j=0;j<H-2;j++)for(let i=0;i<W;i++){const a=1+j*W+i,b=1+j*W+(i+1)%W,c=a+W,d=b+W;idx.push(a,c,b,b,c,d);}
 const last=1+(H-2)*W;for(let i=0;i<W;i++)idx.push(last+i,south,last+(i+1)%W);
 }else if(type==='plane'){
 const N=[144,240,360,512][quality];for(let y=0;y<=N;y++)for(let x=0;x<=N;x++)p.push((x/N-.5)*size,(y/N-.5)*size,0);
 for(let y=0;y<N;y++)for(let x=0;x<N;x++){const a=y*(N+1)+x;idx.push(a,a+1,a+N+1,a+1,a+N+2,a+N+1);}
 }else{
 const N=[64,128,224,320][quality],half=size/2,r=size*.008,inner=half-r;
 // Rounded box: welded across face boundaries, displacement cannot open six separate faces.
 const frames=[[[1,0,0],[0,1,0],[0,0,1]],[[-1,0,0],[0,-1,0],[0,0,1]],[[0,1,0],[-1,0,0],[0,0,1]],[[0,-1,0],[1,0,0],[0,0,1]],[[0,0,1],[1,0,0],[0,1,0]],[[0,0,-1],[-1,0,0],[0,1,0]]];
 for(const [normal,u,v] of frames){const start=p.length/3;
  for(let y=0;y<=N;y++)for(let x=0;x<=N;x++){
   const q=normal.map((a,k)=>a*half+u[k]*(x/N-.5)*size+v[k]*(y/N-.5)*size),c=q.map(t=>clamp(t,-inner,inner)),d=q.map((t,k)=>t-c[k]),len=Math.hypot(...d)||1;p.push(...q.map((t,k)=>c[k]+r*d[k]/len));}
  for(let y=0;y<N;y++)for(let x=0;x<N;x++){const a=start+y*(N+1)+x;idx.push(a,a+1,a+N+1,a+1,a+N+2,a+N+1);}
 }
 return C.weld(new Float32Array(p),new Uint32Array(idx),size*1e-6);
 }
 const positions=new Float32Array(p),indices=new Uint32Array(idx);return {positions,indices,normals:C.normals(positions,indices)};
};
C.subdivide=function(mesh,targetFaces=200000,maxPasses=3){
 let p=mesh.positions,ind=mesh.indices;
 for(let pass=0;pass<maxPasses&&ind.length/3*4<=targetFaces;pass++){
 const points=Array.from(p),tris=new Uint32Array(ind.length*4),edges=new Map();
 function mid(a,b){const key=a<b?`${a}:${b}`:`${b}:${a}`;let r=edges.get(key);if(r===undefined){r=points.length/3;edges.set(key,r);for(let k=0;k<3;k++)points.push((p[a*3+k]+p[b*3+k])/2);}return r;}
 let t=0;for(let i=0;i<ind.length;i+=3){const a=ind[i],b=ind[i+1],c=ind[i+2],ab=mid(a,b),bc=mid(b,c),ca=mid(c,a);tris.set([a,ab,ca,ab,b,bc,ca,bc,c,ab,bc,ca],t);t+=12;}
 p=new Float32Array(points);ind=tris;
 }
 return {positions:p,indices:ind,normals:C.normals(p,ind)};
};
C.displace=function(mesh,a,w,h,o){
 const p=mesh.positions,n=mesh.normals,displaced=new Float32Array(p.length),values=new Float32Array(p.length/3),cos=Math.cos((o.rotation||0)*Math.PI/180),sin=Math.sin((o.rotation||0)*Math.PI/180),tile=Math.max(.1,o.tile||20),tileV=tile*h/w,ox=o.offsetX||0,oy=o.offsetY||0;
 const sample=(u,v)=>C.sample(a,w,h,(cos*u-sin*v)/tile+ox,(sin*u+cos*v)/tileV+oy);
 let min=Infinity,max=-Infinity;
 const radius=(o.size||60)/2;
 for(let i=0;i<p.length;i+=3){const x=p[i],y=p[i+1],z=p[i+2],nx=n[i],ny=n[i+1],nz=n[i+2];let value;
 if(o.projection==='planar')value=sample(x,-y);
 else if(o.projection==='spherical'){
  const r=Math.hypot(x,y,z)||1;value=sample(Math.atan2(y,x)*r,-Math.asin(clamp(z/r,-1,1))*r);
 }else if(o.projection==='cylindrical'){value=sample(Math.atan2(-x,y)*Math.hypot(x,y),-z);}
 else {let ax=nx**4,ay=ny**4,az=nz**4,total=ax+ay+az||1;value=(sample((nx>=0?1:-1)*y,-z)*ax+sample(-(ny>=0?1:-1)*x,-z)*ay+sample((nz>=0?1:-1)*x,-y)*az)/total;}
 const d=(value-(o.mid||0))*(o.depth||0);displaced[i]=x+nx*d;displaced[i+1]=y+ny*d;displaced[i+2]=z+nz*d;values[i/3]=value;min=Math.min(min,d);max=Math.max(max,d);
 }
 return {positions:displaced,indices:mesh.indices,normals:C.normals(displaced,mesh.indices),basePositions:p,baseNormals:n,values,min,max};
};
C.cylinder=function(radius=38,height=4,segments=128){
 const p=[],idx=[],b=Math.min(height*.24,radius*.025),rings=[[radius-b,0],[radius,b],[radius,height-b],[radius-b,height]];
 for(const [rr,z] of rings)for(let i=0;i<segments;i++){const t=i/segments*Math.PI*2;p.push(rr*Math.cos(t),rr*Math.sin(t),z);}
 for(let j=0;j<3;j++)for(let i=0;i<segments;i++){const a=j*segments+i,bb=j*segments+(i+1)%segments,c=a+segments,d=bb+segments;idx.push(a,bb,c,bb,d,c);}
 const bottom=p.length/3;p.push(0,0,0);const top=p.length/3;p.push(0,0,height);
 for(let i=0;i<segments;i++){const j=(i+1)%segments;idx.push(bottom,j,i,top,3*segments+i,3*segments+j);}
 const positions=new Float32Array(p),indices=new Uint32Array(idx);return {positions,indices,normals:C.normals(positions,indices)};
};
C.bounds=function(mesh,matrix=null){
 const min=[Infinity,Infinity,Infinity],max=[-Infinity,-Infinity,-Infinity],p=mesh.positions;
 for(let i=0;i<p.length;i+=3){let v=[p[i],p[i+1],p[i+2]];if(matrix)v=[matrix[0]*v[0]+matrix[4]*v[1]+matrix[8]*v[2]+matrix[12],matrix[1]*v[0]+matrix[5]*v[1]+matrix[9]*v[2]+matrix[13],matrix[2]*v[0]+matrix[6]*v[1]+matrix[10]*v[2]+matrix[14]];for(let k=0;k<3;k++){min[k]=Math.min(min[k],v[k]);max[k]=Math.max(max[k],v[k]);}}
 return {min,max,size:max.map((v,k)=>v-min[k])};
};
root.TLCore=C;
if(typeof module!=='undefined'&&module.exports)module.exports=C;
})(typeof self!=='undefined'?self:globalThis);
