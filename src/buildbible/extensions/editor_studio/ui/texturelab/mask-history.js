/** Bounded alpha-only tile history. One commit is one completed user action.
 * Does not know the renderer, generation preview, texture history or the DOM.
 */
export class MaskHistory {
  constructor({limitBytes=64*1024*1024,maxEntries=128,tileSize=32}={}) {
    if(!Number.isSafeInteger(limitBytes)||limitBytes<1||!Number.isInteger(maxEntries)||maxEntries<1||!Number.isInteger(tileSize)||tileSize<1)throw new Error('Invalid history limits');
    this.limitBytes=limitBytes;this.maxEntries=maxEntries;this.tileSize=tileSize;this.reset();
  }
  reset(){this.entries=[];this.cursor=0;this.pending=null;this.bytes=0;this.dropped=0;this.serial=0;}
  begin(record,width,height,before,meta={}) {
    if(this.pending)throw new Error('Finish the active stroke before starting another');
    if(!(before instanceof Uint8Array)||before.length!==width*height||width<1||height<1)throw new Error('Invalid mask snapshot');
    this.pending={record,width,height,before:new Uint8Array(before),meta:{...meta}};
  }
  commit(after) {
    const p=this.pending;if(!p)return null;
    if(!(after instanceof Uint8Array)||after.length!==p.before.length)throw new Error('Mask dimensions changed during stroke');
    this.pending=null;const tiles=[];let bytes=0;
    for(let y=0;y<p.height;y+=this.tileSize)for(let x=0;x<p.width;x+=this.tileSize){
      const w=Math.min(this.tileSize,p.width-x),h=Math.min(this.tileSize,p.height-y);let changed=false;
      for(let yy=0;yy<h&&!changed;yy++)for(let xx=0;xx<w;xx++){
        const i=(y+yy)*p.width+x+xx;if(p.before[i]!==after[i]){changed=true;break;}
      }
      if(!changed)continue;
      const old=new Uint8Array(w*h),next=new Uint8Array(w*h);
      for(let yy=0;yy<h;yy++){
        const i=(y+yy)*p.width+x;old.set(p.before.subarray(i,i+w),yy*w);next.set(after.subarray(i,i+w),yy*w);
      }
      tiles.push({x,y,w,h,before:old,after:next});bytes+=old.byteLength+next.byteLength;
    }
    // A miss/eraser over empty pixels does not consume history or destroy redo.
    if(!tiles.length)return null;
    for(const old of this.entries.splice(this.cursor))this.bytes-=old.bytes;
    const entry={id:++this.serial,record:p.record,width:p.width,height:p.height,meta:p.meta,tiles,bytes};
    this.entries.push(entry);this.bytes+=bytes;this.cursor=this.entries.length;
    while(this.entries.length>this.maxEntries||this.bytes>this.limitBytes){
      const first=this.entries.shift();this.bytes-=first.bytes;this.cursor--;this.dropped++;
    }
    return entry;
  }
  cancel(){this.pending=null;}
  get canUndo(){return this.cursor>0;}
  get canRedo(){return this.cursor<this.entries.length;}
  moveTo(index,apply) {
    if(this.pending)throw new Error('Finish the stroke before moving through history');
    if(!Number.isInteger(index)||index<0||index>this.entries.length)throw new Error('Invalid history position');
    const touched=[];
    while(this.cursor>index){const entry=this.entries[this.cursor-1];apply(entry,false);this.cursor--;touched.push(entry.record);}
    while(this.cursor<index){const entry=this.entries[this.cursor];apply(entry,true);this.cursor++;touched.push(entry.record);}
    return touched;
  }
}

export function alphaFromRGBA(rgba){
  if(rgba.length%4)throw new Error('Invalid RGBA snapshot');
  const result=new Uint8Array(rgba.length/4);
  for(let i=0;i<result.length;i++)result[i]=rgba[i*4+3];
  return result;
}

/** Mutates a caller-owned RGBA buffer. The mask owns alpha only; RGB is white. */
export function applyMaskDelta(rgba,width,height,entry,forward){
  if(width!==entry.width||height!==entry.height||rgba.length!==width*height*4)throw new Error('History belongs to different mask dimensions');
  for(const tile of entry.tiles){const a=forward?tile.after:tile.before;
    for(let y=0;y<tile.h;y++)for(let x=0;x<tile.w;x++){
      const index=((tile.y+y)*width+tile.x+x)*4,alpha=a[y*tile.w+x];
      rgba[index]=rgba[index+1]=rgba[index+2]=alpha?255:0;rgba[index+3]=alpha;
    }
  }
  return rgba;
}
