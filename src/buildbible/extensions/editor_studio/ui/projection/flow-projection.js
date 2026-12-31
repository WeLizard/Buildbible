const interpolate = (a,b,c,d,t) => b + .5*t*(c-a+t*(2*a-5*b+4*c-d+t*(3*(b-c)+d-a)));

export function validateFlowGuide(guide) {
  if (!Array.isArray(guide) || guide.length<2 || guide.length>48 ||
      guide.some(point => !point || !Array.isArray(point.at) || point.at.length!==2 ||
        !point.at.every(v=>Number.isFinite(v)&&v>=0&&v<=1) ||
        !Number.isFinite(point.halfWidth) || point.halfWidth<.002 || point.halfWidth>.20))
    throw new Error('Для продольной проекции нужны 2–48 точек и полуширина от 0,002 до 0,20.');
  for (let i=1;i<guide.length;i++) {
    const [a,b]=[guide[i-1].at,guide[i].at];
    if (Math.hypot(a[0]-b[0],a[1]-b[1])<.002)
      throw new Error('Соседние точки продольной проекции слишком близко.');
  }
}

export function flowSegments(guide,size) {
  validateFlowGuide(guide);
  const nodes=[];
  for(let i=0;i<guide.length-1;i++){
    const a=guide[Math.max(0,i-1)].at,b=guide[i].at,c=guide[i+1].at,d=guide[Math.min(guide.length-1,i+2)].at;
    const divisions=Math.max(2,Math.ceil(Math.hypot(c[0]-b[0],c[1]-b[1])*size/7));
    for(let k=0;k<divisions;k++){
      const t=k/divisions;
      nodes.push({
        x:interpolate(a[0],b[0],c[0],d[0],t)*size,
        y:interpolate(a[1],b[1],c[1],d[1],t)*size,
        width:(guide[i].halfWidth*(1-t)+guide[i+1].halfWidth*t)*size,
      });
    }
  }
  const end=guide.at(-1);
  nodes.push({x:end.at[0]*size,y:end.at[1]*size,width:end.halfWidth*size});
  let arc=0;
  const segments=[];
  for(let i=1;i<nodes.length;i++){
    const a=nodes[i-1],b=nodes[i],dx=b.x-a.x,dy=b.y-a.y,length=Math.hypot(dx,dy);
    if(length<1e-6)continue;
    segments.push({a,b,dx,dy,length,arc,first:segments.length===0,last:false});
    arc+=length;
  }
  segments.at(-1).last=true;
  const tile=32, count=Math.ceil(size/tile);
  const buckets=Array.from({length:count*count},()=>[]);
  let entries=0;
  for(const segment of segments){
    const {a,b}=segment, pad=Math.max(a.width,b.width)+1;
    const x0=Math.max(0,Math.floor((Math.min(a.x,b.x)-pad)/tile));
    const x1=Math.min(count-1,Math.floor((Math.max(a.x,b.x)+pad)/tile));
    const y0=Math.max(0,Math.floor((Math.min(a.y,b.y)-pad)/tile));
    const y1=Math.min(count-1,Math.floor((Math.max(a.y,b.y)+pad)/tile));
    for(let y=y0;y<=y1;y++)for(let x=x0;x<=x1;x++){
      if(++entries*tile*tile>6e7)throw new Error('Направляющая слишком сложная для этого размера кадра. Разбейте проекцию.');
      buckets[y*count+x].push(segment);
    }
  }
  return {nodes,arc,tile,count,buckets,size};
}

export function flowCoordinates(path,x,y) {
  let nearest=null, nearestDistance=Infinity;
  const {arc,tile,count,buckets,size}=path;
  if(x<0||y<0||x>=size||y>=size)return null;
  const candidates=buckets[Math.floor(y/tile)*count+Math.floor(x/tile)];
  for(const {a,b,dx,dy,length,arc:start,first,last} of candidates){
    const ox=x-a.x,oy=y-a.y;
    const line=(ox*dx+oy*dy)/(length*length);
    if ((first&&line<0)||(last&&line>1))continue;
    const t=Math.min(1,Math.max(0,line));
    const distance=(ox-dx*t)**2+(oy-dy*t)**2;
    const width=a.width+(b.width-a.width)*t;
    if(distance>=(width+.5)**2||distance>=nearestDistance)continue;
    const cross=(dx*oy-dy*ox)/length;
    nearestDistance=distance;
    const edge=Math.min(1,.5+width-Math.sqrt(distance));
    nearest=[Math.max(0,Math.min(1,.5+cross/(2*width))),(start+length*t)/arc,edge];
  }
  return nearest;
}

export function drawFlowTexture(bitmap,context,size,guide) {
  const path=flowSegments(guide,size);
  const input=document.createElement('canvas');
  input.width=bitmap.width;
  input.height=bitmap.height;
  const reader=input.getContext('2d',{willReadFrequently:true});
  reader.drawImage(bitmap,0,0);
  const src=reader.getImageData(0,0,input.width,input.height).data;
  const frame=context.createImageData(size,size);
  const minX=Math.max(0,Math.floor(Math.min(...path.nodes.map(p=>p.x-p.width))));
  const maxX=Math.min(size,Math.ceil(Math.max(...path.nodes.map(p=>p.x+p.width))));
  const minY=Math.max(0,Math.floor(Math.min(...path.nodes.map(p=>p.y-p.width))));
  const maxY=Math.min(size,Math.ceil(Math.max(...path.nodes.map(p=>p.y+p.width))));
  for(let y=minY;y<maxY;y++)for(let x=minX;x<maxX;x++){
    const uv=flowCoordinates(path,x+.5,y+.5);
    if(!uv)continue;
    const sx=uv[0]*(input.width-1),sy=uv[1]*(input.height-1);
    const x0=Math.floor(sx),y0=Math.floor(sy),x1=Math.min(input.width-1,x0+1),y1=Math.min(input.height-1,y0+1);
    const tx=sx-x0,ty=sy-y0;
    const a=(y0*input.width+x0)*4,b=(y0*input.width+x1)*4;
    const c=(y1*input.width+x0)*4,d=(y1*input.width+x1)*4;
    const wa=src[a+3]*(1-tx)*(1-ty),wb=src[b+3]*tx*(1-ty);
    const wc=src[c+3]*(1-tx)*ty,wd=src[d+3]*tx*ty;
    const alpha=wa+wb+wc+wd;
    if(!alpha)continue;
    const dst=(y*size+x)*4;
    for(let ch=0;ch<3;ch++)
      frame.data[dst+ch]=(src[a+ch]*wa+src[b+ch]*wb+src[c+ch]*wc+src[d+ch]*wd)/alpha;
    frame.data[dst+3]=alpha*uv[2];
  }
  context.putImageData(frame,0,0);
}
