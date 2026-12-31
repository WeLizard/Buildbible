import { drawFlowTexture } from './flow-projection.js';
import { matchesSurface, snapshotSurface, sourcePrimitiveScope, sourceSurfaceAddress } from './surface-address.js';
import { sameDepth, selectionColor, uvSelectionPreview } from './selection-preview.js';
import { shapePiece } from './shape-piece.js';

// Frozen camera and alpha-limited projection for external paintovers.
const MAX_SURFACE_TRIANGLES = 256;
const pixelPoint = p => Array.isArray(p) && p.length === 2 && p.every(v => Number.isFinite(v) && v >= 0 && v <= 1);
const depthAxes = [[1,0],[0,1],[1,1],[1,-1]];

function paletteMatcher(palette) {
  if (!palette) return null;
  const { colors, distance = .12, minChroma = .14 } = palette;
  if (!Array.isArray(colors) || colors.length < 1 || colors.length > 16 || colors.some(c => typeof c !== 'string' || !/^#[\da-f]{6}$/i.test(c)) ||
      !Number.isFinite(distance) || distance <= 0 || distance > .30 ||
      !Number.isFinite(minChroma) || minChroma <= 0 || minChroma >= 1)
    throw new Error('Ограничение палитры требует 1–16 RGB-образцов и конечные допустимые пороги.');
  const target = colors.map(c => {
    const rgb = [1,3,5].map(i => parseInt(c.slice(i,i+2),16));
    const total = rgb.reduce((sum,v)=>sum+v,0);
    if (!total) throw new Error('Чёрный цвет нельзя использовать как образец цветности.');
    return rgb.map(v=>v/total);
  });
  const maxDistance=distance**2;
  return (rgb,i)=>{
    const r=rgb[i],g=rgb[i+1],b=rgb[i+2];
    if(Math.max(r,g,b)-Math.min(r,g,b) < minChroma*255) return false;
    const total=r+g+b, x=r/total,y=g/total,z=b/total;
    return target.some(([a,b,c])=>(x-a)**2+(y-b)**2+(z-c)**2<=maxDistance);
  };
}

const hiddenBySurface = (depth, front) => !!front && depth - front > Math.max(.00015, depth * .00012);

export function behindDepthEdge(depth, size, x, y, stride, gap) {
  const center = depth[y*size+x];
  for (const [dx,dy] of depthAxes) {
    const sx=dx*stride, sy=dy*stride;
    if (x-sx<0 || x+sx>=size || y-sy<0 || y-sy>=size || y+sy<0 || y+sy>=size) continue;
    const a=depth[(y-sy)*size+x-sx], b=depth[(y+sy)*size+x+sx];
    // A smooth sloped surface has similar opposed increments. A nearer neighbour
    // with a disproportionate jump is the foreground edge of a different surface.
    if (a>0 && center-a>gap && (b<=0 || (center-a) - Math.max(0,b-center)>gap)) return true;
    if (b>0 && center-b>gap && (a<=0 || (center-b) - Math.max(0,a-center)>gap)) return true;
  }
  return false;
}

function insidePolygon(polygon, x, y) {
  let inside = false;
  for (let i = 0, j = polygon.length - 1; i < polygon.length; j = i++) {
    const [ax, ay] = polygon[i], [bx, by] = polygon[j];
    if ((ay > y) !== (by > y) && x < ax + (y - ay) * (bx - ax) / (by - ay)) inside = !inside;
  }
  return inside;
}

function polygonBounds(polygon) {
  if (!Array.isArray(polygon) || polygon.length<3 || polygon.length>128 || !polygon.every(pixelPoint))
    throw new Error('Контур должен содержать от трёх до 32 точек внутри кадра.');
  const xs=polygon.map(point=>point[0]), ys=polygon.map(point=>point[1]);
  return [Math.min(...xs),Math.min(...ys),Math.max(...xs),Math.max(...ys)];
}

export function registrationMatrix(points, width, height, size, minScale = .60) {
  if (!Array.isArray(points) || ![2, 3].includes(points.length) ||
      !points.every(p => pixelPoint(p?.source) && pixelPoint(p?.target)))
    throw new Error('Для совмещения нужны две или три пары точек внутри кадра.');
  if (!Number.isFinite(minScale) || minScale < .20 || minScale > .60)
    throw new Error('Минимальный масштаб совмещения задаётся от 0,20 до 0,60.');
  const [a, b, p] = points;
  const x = (b.source[0] - a.source[0]) * width, y = (b.source[1] - a.source[1]) * height;
  const tx = (b.target[0] - a.target[0]) * size, ty = (b.target[1] - a.target[1]) * size;
  let c, s, r, u;
  if (p) {
    const px = (p.source[0] - a.source[0]) * width, py = (p.source[1] - a.source[1]) * height;
    const qx = (p.target[0] - a.target[0]) * size, qy = (p.target[1] - a.target[1]) * size;
    const det = x * py - y * px;
    if (Math.abs(det) < size ** 2 * .000025) throw new Error('Метки источника лежат почти на одной линии.');
    c = (tx * py - qx * y) / det; r = (qx * x - tx * px) / det;
    s = (ty * py - qy * y) / det; u = (qy * x - ty * px) / det;
  } else {
    const d = x * x + y * y;
    if (d < size ** 2 * 1e-8) throw new Error('Две исходные метки почти совпадают.');
    c = u = (tx * x + ty * y) / d;
    s = (ty * x - tx * y) / d; r = -s;
  }
  const area = c * u - s * r;
  const sumSquares = c*c + s*s + r*r + u*u;
  const spread = Math.sqrt(Math.max(0, sumSquares*sumSquares - 4*area*area));
  const stretch = Math.sqrt((sumSquares + spread) / 2);
  const shrink = area / stretch;
  if (!(shrink >= minScale && stretch <= 1.58 && stretch / shrink <= 1.58 / .60)) throw new Error('Метки дают отражение или слишком сильное растяжение.');
  const ax = a.source[0] * width, ay = a.source[1] * height;
  return [c, s, r, u, a.target[0]*size - c*ax - r*ay, a.target[1]*size - s*ax - u*ay];
}

export function createPaintover(ctx) {
  const { THREE, state, meshes, renderer } = ctx;
  let active = null;
  let inspection = null;
  let donor = null;
  let captureSequence = 0;
  const currentRevision=()=>ctx.revision();
  const geometryMatches=state=>meshes.length===state.length && meshes.every((mesh,i)=>matchesSurface(mesh.geometry,state[i]));
  function check(id) {
    const record=active?.id===id ? active : inspection?.id===id ? inspection : null;
    if (!record) throw new Error('Захват не найден. Снимите кадр заново.');
    if (currentRevision() !== record.revision || !geometryMatches(record.geometry))
      throw new Error('Проект изменился после съёмки. Снимите кадр заново.');
    return record;
  }
  function rasterVisibleTriangles(scope, view, camera, depth, size, visit, rect=[0,0,1,1], scanAll=false) {
    if (!camera.isOrthographicCamera) throw new Error('Выбор треугольников требует ортографической камеры.');
    const {part, triangles} = scope;
    const mesh = meshes.find(item => item.userData.partKey === part);
    if (!mesh || view.hidden?.includes(part)) throw new Error('Выбранная часть отсутствует в кадре.');
    const {index, attributes: {position}} = mesh.geometry;
    const triangleCount = Math.floor((index?.count ?? position.count) / 3);
    if (!scanAll && (!Array.isArray(triangles) || !triangles.length || triangles.length > MAX_SURFACE_TRIANGLES ||
        triangles.some(id => !Number.isSafeInteger(id) || id < 0 || id >= triangleCount)))
      throw new Error('Укажите от 1 до 256 номеров треугольников выбранной части.');
    const cameraFromObject = new THREE.Matrix4().multiplyMatrices(camera.matrixWorldInverse, mesh.matrixWorld);
    const point = new THREE.Vector3();
    const minX=Math.max(0,Math.ceil(rect[0]*size-.5));
    const maxX=Math.min(size-1,Math.ceil(rect[2]*size-.5)-1);
    // Apply [top, bottom) to pixel centers before converting to bottom-up depth rows.
    const top=Math.ceil(rect[1]*size-.5), bottom=Math.ceil(rect[3]*size-.5);
    const minY=Math.max(0,size-bottom), maxY=Math.min(size-1,size-1-top);
    const candidates=scanAll ? new Array(triangleCount).keys() : new Set(triangles);
    for (const triangle of candidates) {
      const [a,b,c] = [0,1,2].map(corner => {
        const vertex = triangle * 3 + corner;
        point.fromBufferAttribute(position, index ? index.getX(vertex) : vertex).applyMatrix4(cameraFromObject);
        const z = -point.z;
        point.applyMatrix4(camera.projectionMatrix);
        return {x:(point.x * .5 + .5) * size, y:(point.y * .5 + .5) * size, z};
      });
      const det = (b.y-c.y)*(a.x-c.x) + (c.x-b.x)*(a.y-c.y);
      if (Math.abs(det) < 1e-8) continue;
      const x0=Math.max(minX,Math.floor(Math.min(a.x,b.x,c.x)));
      const x1=Math.min(maxX,Math.ceil(Math.max(a.x,b.x,c.x)));
      const y0=Math.max(minY,Math.floor(Math.min(a.y,b.y,c.y)));
      const y1=Math.min(maxY,Math.ceil(Math.max(a.y,b.y,c.y)));
      pixels: for (let y=y0; y<=y1; y++) for (let x=x0; x<=x1; x++) {
        const dx=x+.5-c.x, dy=y+.5-c.y;
        const u=((b.y-c.y)*dx+(c.x-b.x)*dy)/det;
        const v=((c.y-a.y)*dx+(a.x-c.x)*dy)/det;
        const w=1-u-v;
        if (Math.min(u,v,w)<0) continue;
        const i=y*size+x, z=u*a.z+v*b.z+w*c.z;
        // Compare with the depth of the nearest visible fragment of the entire scene.
        if (depth[i] && Math.abs(depth[i]-z)<Math.max(2e-6,Math.abs(z)*2e-6) && visit(triangle,i))
          break pixels;
      }
    }
  }
  function visibleTriangles(scope,view,camera,depth,size) {
    const visible=new Uint8Array(size*size);
    rasterVisibleTriangles(scope,view,camera,depth,size,(_triangle,i)=>{ visible[i]=1; });
    return visible;
  }
  function visibleTriangleIds(scope,view,rect,size,occluderHidden) {
    if (view.hidden?.includes(scope.part)) return [];
    const depthView=occluderHidden === undefined ? view : {...view,hidden:occluderHidden};
    const depth=ctx.depth(depthView,size), camera=ctx.camera(view);
    const ids=[];
    rasterVisibleTriangles(scope,view,camera,depth,size,triangle=>{ ids.push(triangle); return true; },rect);
    return ids;
  }
  function discoverVisibleTriangleIds(part,view,polygon,size,occluderHidden) {
    const rect=polygonBounds(polygon);
    const depthView=occluderHidden === undefined ? view : {...view,hidden:occluderHidden};
    const depth=ctx.depth(depthView,size), camera=ctx.camera(view);
    const ids=[];
    rasterVisibleTriangles({part},view,camera,depth,size,(triangle,i)=>{
      const x=(i%size+.5)/size, y=1-(Math.floor(i/size)+.5)/size;
      if (!insidePolygon(polygon,x,y)) return false;
      if (ids.length===MAX_SURFACE_TRIANGLES) throw new Error('Контур содержит больше 256 граней. Уменьшите область или разбейте слой.');
      ids.push(triangle);
      return true;
    },rect,true);
    return ids;
  }
  async function capture({ size = 2048, rect, polygon, depthFence, palette, protectPalette, surface, occluderHidden, allowEmptyMask = false, targetAlpha, fromViewport = false, activate = true, inspectionOnly = false } = {}) {
    if (![512, 1024, 1536, 2048, 4096].includes(size)) throw new Error('Неподдерживаемый размер кадра.');
    if (size > renderer.capabilities.maxTextureSize || !meshes.length) throw new Error('Нет модели или видеокарта не поддерживает размер кадра.');
    const selected = fromViewport ? null : state.layers[state.sel];
    const src = selected || ctx.draft();
    const view = {...src,m:src.m.slice(),hidden:src.hidden?.slice(),clip:structuredClone(src.clip),target:src.target?.clone(),
      zone:src.zone&&{...src.zone,point:src.zone.point.clone()}};
    if (view.proj === 'cyl') throw new Error('Для этого захвата выберите обычную камеру.');
    if (rect && (rect.length !== 4 || !rect.every(v => Number.isFinite(v) && v >= 0 && v <= 1) || rect[0] >= rect[2] || rect[1] >= rect[3]))
      throw new Error('Границы выделения должны лежать внутри кадра.');
    if (polygon) {
      const bounds=polygonBounds(polygon);
      rect ||= bounds;
    }
    if (depthFence && (!(depthFence.radius > 0 && depthFence.radius <= .04) ||
        !(Number.isFinite(depthFence.gap) && depthFence.gap > 0)))
      throw new Error('Защита по глубине: radius до 0,04 доли кадра, gap больше нуля в единицах модели.');
    if (!rect && !view.zone?.use) throw new Error('Выделите область инструментом «Зона» и сохраните ракурс.');
    const sequence=++captureSequence, revision = currentRevision(), geometry = meshes.map(m => snapshotSurface(m.geometry));
    const camera = ctx.camera(view);
    const matches = paletteMatcher(palette);
    const protectedColor = paletteMatcher(protectPalette);
    const depth = ctx.depth(view,size), flat=ctx.color(view,size), mask = new Uint8Array(size*size*4);
    const fullDepth = occluderHidden === undefined ? null : ctx.depth({...view,hidden:occluderHidden},size);
    const selectedSurface = surface ? visibleTriangles(surface, view, camera, depth, size) : null;
    const zone = view.zone;
    let pixels = 0, rejectedDepth = 0, rejectedPalette = 0, rejectedProtectedColor = 0, rejectedOcclusion = 0;
    const stride = depthFence ? Math.max(1,Math.round(size*depthFence.radius)) : 0;
    const direction = new THREE.Vector3().setFromMatrixColumn(camera.matrixWorld, 2);
    const position = new THREE.Vector3(), offset = new THREE.Vector3(), projected = new THREE.Vector3();
    for (let row=0;row<size;row++) for (let col=0;col<size;col++) {
      const i=row*size+col, x=(col+.5)/size, y=1-(row+.5)/size;
      mask[i*4+3]=255;
      if (!depth[i] || (rect && (x<rect[0] || y<rect[1] || x>rect[2] || y>rect[3]))) continue;
      if (polygon && !insidePolygon(polygon,x,y)) continue;
      if (selectedSurface && !selectedSurface[i]) continue;
      if (fullDepth && hiddenBySurface(depth[i], fullDepth[i])) {
        rejectedOcclusion++;
        continue;
      }
      if (!rect && zone?.use) {
        // Unproject at the actual camera-axis distance; cylindrical zones ignore depth along the viewing axis.
        projected.set(x*2-1, (1-y)*2-1, .5).unproject(camera);
        position.copy(projected).sub(camera.position);
        if (view.ortho) position.addScaledVector(direction, -position.dot(direction)-depth[i]);
        else position.multiplyScalar(depth[i]/-position.dot(direction));
        position.add(camera.position);
        offset.copy(position).sub(zone.point);
        if (zone.cyl !== false) offset.addScaledVector(direction,-offset.dot(direction));
        if (offset.lengthSq()>zone.rOut**2) continue;
      }
      if (stride && behindDepthEdge(depth,size,col,row,stride,depthFence.gap)) { rejectedDepth++; continue; }
      if (matches && !matches(flat,i*4)) { rejectedPalette++; continue; }
      if (protectedColor && protectedColor(flat,i*4)) { rejectedProtectedColor++; continue; }
      mask[i*4]=mask[i*4+1]=mask[i*4+2]=255; pixels++;
    }
    if (!pixels && !allowEmptyMask) throw new Error('В маске нет видимой поверхности.');
    const normal=ctx.normal(view,size), geometryView=ctx.clay(view,size);
    const depthImage=new Uint8Array(size*size*4);
    let near=Infinity,far=0;
    for (const d of depth) if (d>0) { near=Math.min(near,d);far=Math.max(far,d); }
    const packedDepth=new ArrayBuffer(depth.length*4), packedView=new DataView(packedDepth);
    for (let row=0;row<size;row++) for (let col=0;col<size;col++) {
      const i=row*size+col, d=depth[i], v=d ? 255-Math.round(225*(d-near)/Math.max(far-near,1e-6)) : 0;
      depthImage.fill(v,i*4,i*4+3);depthImage[i*4+3]=255;
      packedView.setFloat32(((size-1-row)*size+col)*4,d,true);
    }
    const id=crypto.randomUUID(), meta={id,revision,size,pixels,depthFence:depthFence||null,rejectedDepth,palette:palette||null,rejectedPalette,depthNear:near,depthFar:far,depthFormat:'float32 LE, верхняя строка первая, 0 = фон', camera:view.m,ortho:view.ortho,scale:view.scale,fov:view.fov,hidden:view.hidden,rect:rect||null,polygon:polygon||null};
    const entries = [['01_albedo.png',flat],['02_clay.png',geometryView],['03_normal.png',normal],['04_depth.png',depthImage],['05_mask.png',mask]];
    if(targetAlpha !== undefined){
      if(targetAlpha !== 'geometry' && targetAlpha !== 'scope') throw new Error('Режим альфы кадра: geometry или scope.');
      const rgba = flat.slice();
      for(let sample=0;sample<depth.length;sample++){
        const at=sample*4;
        if(!(targetAlpha === 'geometry' ? depth[sample] : mask[at])) rgba.fill(0,at,at+4);
        else rgba[at+3]=255;
      }
      entries.push(['06_target.png',rgba]);
    }
    const files = Object.fromEntries(await Promise.all(entries.map(async ([key,value])=>[key,await ctx.png(value,size,true,key==='06_target.png')])));
    if (sequence!==captureSequence || currentRevision()!==revision || !geometryMatches(geometry))
      throw new Error('Проект изменился во время съёмки.');
    files['depth.f32']=new Blob([packedDepth]);
    const manifest={...meta,target:view.target?.toArray(),project:state.subject.name,viewName:src.name||'Текущий вид',parts: meshes.map(m=>({part:m.userData.partKey,triangles:m.userData.tris}))};
    if(surface)manifest.surface=surface;
    if(targetAlpha)manifest.targetAlpha=targetAlpha;
    if(fullDepth)manifest.rejectedOcclusion=rejectedOcclusion;
    if(protectPalette)Object.assign(manifest,{protectPalette,rejectedProtectedColor});
    files['capture.json']=new Blob([JSON.stringify(manifest,null,2)],{type:'application/json'});
    if(activate){
      const record={id,meta:manifest,revision,geometry,view,mask,depth,fullDepth,flat,protectedColor,inspectionOnly};
      if(inspectionOnly) inspection=record;
      else active=record;
    }
    return {id,meta:manifest,files};
  }
  async function previewPart(id, part, polygon, shape) {
    const record=check(id);
    const candidates=meshes.filter(candidate=>candidate.userData.partKey===part);
    if (candidates.length!==1 || record.view.hidden?.includes(part)) throw new Error('Деталь отсутствует или неоднозначна на этом ракурсе.');
    const [mesh]=candidates;
    if (meshes.some(m=>m.isSkinnedMesh || m.isInstancedMesh || m.morphTargetInfluences?.length))
      throw new Error('Для выделения нужно сначала зафиксировать положение и форму подвижных деталей.');
    const camera=ctx.camera(record.view);
    if (!camera.isOrthographicCamera) throw new Error('Для выделения детали нужен ортографический ракурс.');
    if (polygon !== undefined) polygonBounds(polygon);
    // Hiding a drawable parent would also hide its children in the isolated pass.
    const drawables=new Set(meshes);
    for (const drawable of drawables)
      for (let parent=drawable.parent; parent; parent=parent.parent)
        if ((drawable===mesh || parent===mesh) && drawables.has(parent)) throw new Error('Изоляция вложенной детали пока недоступна.');
    const size=512;
    const front=ctx.depth(record.view,size);
    const target=ctx.depth({...record.view,hidden:meshes.filter(other=>other!==mesh).map(other=>other.userData.partKey)},size);
    const other=ctx.depth({...record.view,hidden:[part]},size);
    const image=new Uint8Array(ctx.clay(record.view,size));
    const colored=new Uint8Array(ctx.color(record.view,size));
    const mask=new Uint8Array(size*size);
    // With shape, the selection is the piece of surface that sharp edges enclose around one triangle.
    const piece=shape ? shapePiece(mesh.geometry.getAttribute('position'),mesh.geometry.index,shape.triangle,shape.angle) : null;
    const onPiece=piece && coveredPixels(mesh,camera,piece,target,size);
    let visiblePixels=0;
    for(let i=0;i<mask.length;i++){
      if (!sameDepth(front[i],target[i]) || (other[i]>0 && (other[i]<target[i] || sameDepth(other[i],target[i])))) continue;
      if (onPiece && !onPiece[i]) continue;
      if (polygon && !insidePolygon(polygon,(i%size+.5)/size,1-(Math.floor(i/size)+.5)/size)) continue;
      mask[i]=1;
      visiblePixels++;
      const offset=i*4;
      for(let c=0;c<3;c++)image[offset+c]=Math.round(.38*image[offset+c]+.62*selectionColor[c]);
      // On the color frame the selection stays readable: outside it the picture is dimmed.
      colored[offset+3]=254;
    }
    const uv=uvSelectionPreview(THREE,mesh,camera,target,mask,size,size);
    // Main colours of the selection, so the caller does not have to read a hex off the picture.
    const bins=new Map();
    for(let i=0;i<mask.length;i++){
      if(!mask[i])continue;
      const offset=i*4, r=colored[offset], g=colored[offset+1], b=colored[offset+2];
      const high=Math.max(r,g,b), low=Math.min(r,g,b);
      let key;
      if(high-low<36)key=high>170?'pale':high<70?'dark':'grey';
      else{
        const hue=high===r?((g-b)/(high-low)+6)%6:high===g?(b-r)/(high-low)+2:(r-g)/(high-low)+4;
        key='hue'+Math.round(hue*2)%12;
      }
      const bin=bins.get(key)||bins.set(key,[0,0,0,0]).get(key);
      bin[0]+=r;bin[1]+=g;bin[2]+=b;bin[3]++;
    }
    const palette=[...bins].sort((a,b)=>b[1][3]-a[1][3]).slice(0,5).filter(([,bin])=>bin[3]>=visiblePixels*.02)
      .map(([key,[r,g,b,count]])=>({
        hex:'#'+[r,g,b].map(sum=>Math.round(sum/count).toString(16).padStart(2,'0')).join(''),
        share:Math.round(count/visiblePixels*100)/100,kind:key.startsWith('hue')?'colour':key}));
    for(let i=0;i<mask.length;i++){
      const offset=i*4;
      if(colored[offset+3]===254){colored[offset+3]=255;continue;}
      for(let c=0;c<3;c++)colored[offset+c]=Math.round(colored[offset+c]*.3);
    }
    const files={'selection_view.png':await ctx.png(image,size,true),'selection_albedo.png':await ctx.png(colored,size,true)};
    // Atlas UV is drawn with v increasing down, consistent with the UV department.
    if(uv.available)files['selection_uv.png']=await ctx.png(uv.rgba,size,false,true);
    const scope=sourcePrimitiveScope(mesh);
    // A piece is taken whole, also where this camera does not see it; an outline keeps what it shows inside the line.
    const pieceFaces=piece ? Array.from(piece.keys()).filter(triangle=>piece[triangle]) : null;
    const local=!scope ? [] : piece&&!polygon ? pieceFaces
      : visibleFaces(mesh,record.view,camera,polygon).filter(triangle=>!piece||piece[triangle]);
    check(id);
    const region=scope&&local.length ? {assetSha256:scope.assetSha256,node:scope.node,mesh:scope.mesh,primitive:scope.primitive,
      part,triangles:local.map(triangle=>scope.triangles[triangle]).sort((a,b)=>a-b)} : null;
    if(region){
      // The camera of this frame in world units: a rebuild cuts along the drawn outline with it,
      // and puts a picture made for this frame back onto the surface.
      camera.updateMatrixWorld();
      const e=camera.matrixWorld.elements;
      region.camera={origin:[e[12],e[13],e[14]],right:[e[0],e[1],e[2]],up:[e[4],e[5],e[6]],
        width:(camera.right-camera.left)/camera.zoom,height:(camera.top-camera.bottom)/camera.zoom};
      if(polygon)region.outline={polygon,...region.camera};
    }
    return {
      selection:{part,captureId:id,revision:record.revision,mode:piece?'shape_piece':'visible_part',polygon:polygon??null,
        ...(piece?{creaseAngle:shape.angle,pieceTriangles:pieceFaces.length,
          ...(scope&&pieceFaces.length>.15*scope.triangles.length?{hint:'The piece is a large share of the part: the shape has no sharp edge all the way round it. Next step: lower creaseAngle, or add a polygon along the border that is only painted.'}:{})}:{}),
        size,visiblePixels,uvPixels:uv.pixels,hasUv:uv.available,outsideAtlasTriangles:uv.outsideAtlasTriangles,
        triangleCount:region?region.triangles.length:0,partTriangles:scope?scope.triangles.length:null,palette,
        ...(region?{}:{regionUnavailable:scope?'no face of the part is visible inside the outline'
          :'this part has no confirmed source address (moving, instanced or re-unwrapped geometry)'})},
      region,files,
    };
  }
  // Pixels of a frame that show one of the flagged triangles of a part.
  function coveredPixels(mesh,camera,flags,depth,size) {
    const {index,attributes:{position}}=mesh.geometry;
    const cameraFromObject=new THREE.Matrix4().multiplyMatrices(camera.matrixWorldInverse,mesh.matrixWorld);
    const point=new THREE.Vector3(), covered=new Uint8Array(size*size);
    for(let triangle=0;triangle<flags.length;triangle++){
      if(!flags[triangle])continue;
      const [a,b,c]=[0,1,2].map(corner=>{
        const vertex=triangle*3+corner;
        point.fromBufferAttribute(position,index?index.getX(vertex):vertex).applyMatrix4(cameraFromObject);
        const z=-point.z;
        point.applyMatrix4(camera.projectionMatrix);
        return {x:(point.x*.5+.5)*size,y:(point.y*.5+.5)*size,z};
      });
      const det=(b.y-c.y)*(a.x-c.x)+(c.x-b.x)*(a.y-c.y);
      if(Math.abs(det)<1e-12)continue;
      const x0=Math.max(0,Math.floor(Math.min(a.x,b.x,c.x))), x1=Math.min(size-1,Math.ceil(Math.max(a.x,b.x,c.x)));
      const y0=Math.max(0,Math.floor(Math.min(a.y,b.y,c.y))), y1=Math.min(size-1,Math.ceil(Math.max(a.y,b.y,c.y)));
      for(let y=y0;y<=y1;y++)for(let x=x0;x<=x1;x++){
        const u=((b.y-c.y)*(x+.5-c.x)+(c.x-b.x)*(y+.5-c.y))/det, v=((c.y-a.y)*(x+.5-c.x)+(a.x-c.x)*(y+.5-c.y))/det;
        // A little slack at the rim, so neighbouring triangles of the piece leave no pinholes between them.
        if(Math.min(u,v,1-u-v)<-.02)continue;
        const i=y*size+x;
        if(depth[i]>0&&sameDepth(depth[i],u*a.z+v*b.z+(1-u-v)*c.z))covered[i]=1;
      }
    }
    return covered;
  }
  // Faces of one part that the camera sees inside the outline, as local triangle numbers.
  // A face counts when a pixel centre shows it, or, for a face smaller than a few pixels,
  // when the surface at its centre is the nearest one within one pixel of slope.
  function visibleFaces(mesh,view,camera,polygon) {
    const size=1024, part=mesh.userData.partKey;
    const front=ctx.depth(view,size);
    const other=ctx.depth({...view,hidden:[...(view.hidden||[]),part]},size);
    const {index,attributes:{position}}=mesh.geometry;
    const count=Math.floor((index?.count??position.count)/3);
    const cameraFromObject=new THREE.Matrix4().multiplyMatrices(camera.matrixWorldInverse,mesh.matrixWorld);
    const point=new THREE.Vector3(), faces=[];
    const exact=z=>Math.max(2e-6,Math.abs(z)*2e-6);
    const shows=(i,z,tolerance)=>front[i]>0 && Math.abs(front[i]-z)<=tolerance &&
      !(other[i]>0 && other[i]<=z+exact(z)) &&
      (!polygon || insidePolygon(polygon,(i%size+.5)/size,1-(Math.floor(i/size)+.5)/size));
    for(let triangle=0;triangle<count;triangle++){
      const [a,b,c]=[0,1,2].map(corner=>{
        const vertex=triangle*3+corner;
        point.fromBufferAttribute(position,index?index.getX(vertex):vertex).applyMatrix4(cameraFromObject);
        const z=-point.z;
        point.applyMatrix4(camera.projectionMatrix);
        return {x:(point.x*.5+.5)*size,y:(point.y*.5+.5)*size,z};
      });
      const det=(b.y-c.y)*(a.x-c.x)+(c.x-b.x)*(a.y-c.y);
      if(Math.abs(det)<1e-12)continue;
      const depthAt=(x,y)=>{
        const u=((b.y-c.y)*(x-c.x)+(c.x-b.x)*(y-c.y))/det, v=((c.y-a.y)*(x-c.x)+(a.x-c.x)*(y-c.y))/det;
        return [u,v,1-u-v,u*a.z+v*b.z+(1-u-v)*c.z];
      };
      const x0=Math.max(0,Math.floor(Math.min(a.x,b.x,c.x))), x1=Math.min(size-1,Math.ceil(Math.max(a.x,b.x,c.x)));
      const y0=Math.max(0,Math.floor(Math.min(a.y,b.y,c.y))), y1=Math.min(size-1,Math.ceil(Math.max(a.y,b.y,c.y)));
      let seen=false, centres=0;
      search: for(let y=y0;y<=y1;y++)for(let x=x0;x<=x1;x++){
        const [u,v,w,z]=depthAt(x+.5,y+.5);
        if(Math.min(u,v,w)<0)continue;
        centres++;
        if(shows(y*size+x,z,exact(z))){seen=true;break search;}
      }
      if(!seen&&centres<4){
        const x=Math.floor((a.x+b.x+c.x)/3), y=Math.floor((a.y+b.y+c.y)/3);
        if(x>=0&&x<size&&y>=0&&y<size){
          const z=depthAt(x+.5,y+.5)[3];
          const slope=Math.abs(depthAt(x+1.5,y+.5)[3]-z)+Math.abs(depthAt(x+.5,y+1.5)[3]-z);
          seen=shows(y*size+x,z,exact(z)+slope);
        }
      }
      if(seen)faces.push(triangle);
    }
    return faces;
  }
  function pick(id,x,y,behind=0) {
    const record=check(id), size=record.meta.size;
    if (![x,y].every(v=>Number.isInteger(v)&&v>=0&&v<size)) throw new Error('Укажите целый пиксель внутри кадра.');
    if (!Number.isInteger(behind) || behind<0 || behind>8) throw new Error('Проверьте от 0 до 8 граней в глубину.');
    const pixel=(size-1-y)*size+x;
    const expected=record.depth[pixel];
    if (!expected || hiddenBySurface(expected, record.fullDepth?.[pixel])) return null;
    const cam=ctx.camera(record.view), ray=new THREE.Raycaster();
    ray.setFromCamera(new THREE.Vector2((x+.5)/size*2-1,1-(y+.5)/size*2),cam);
    const hidden=new Set(record.view.hidden||[]);
    const clip=record.view.clip;
    const clipNormal=clip&&new THREE.Vector3().fromArray(clip.n);
    const hits=ray.intersectObjects(meshes.filter(m=>!hidden.has(m.userData.partKey)),false);
    const cameraDepth=hit=>-hit.point.clone().applyMatrix4(cam.matrixWorldInverse).z;
    const inCapture=hit=>{
      const depth=cameraDepth(hit);
      return depth>=cam.near&&depth<=cam.far&&(!clip||clipNormal.dot(hit.point)+clip.c>=0);
    };
    const eligible=behind ? hits.filter(inCapture) : hits;
    const nearExpected=hit=>Math.abs(cameraDepth(hit)-expected)<Math.max(.00015,expected*.00012);
    const match=behind ? eligible[0] : eligible.find(nearExpected);
    if (!match || (behind && !nearExpected(match))) return null;
    const front=intersectionAddress(match,ray);
    front.depth=expected;
    front.capturedRgba=Array.from(record.flat.subarray(pixel*4,pixel*4+4));
    if (behind) {
      front.rayDepth=cameraDepth(match);
      front.behind=[];
      let previousDepth=front.rayDepth;
      for (const hit of eligible.slice(1)) {
        const depth=cameraDepth(hit);
        if (depth-previousDepth<=Math.max(1,Math.abs(depth))*1e-7) continue;
        front.behind.push({...intersectionAddress(hit,ray),depth,depthDelta:depth-front.rayDepth});
        previousDepth=depth;
        if (front.behind.length===behind) break;
      }
    }
    return front;
  }
  function intersectionAddress(hit,ray) {
    const attrs=hit.object.geometry.attributes;
    const onMesh=hit.object.worldToLocal(hit.point.clone());
    const vertices=['a','b','c'].map(k=>new THREE.Vector3().fromBufferAttribute(attrs.position,hit.face[k]));
    const barycentric=THREE.Triangle.getBarycoord(onMesh,...vertices,new THREE.Vector3())?.toArray();
    const sourceAddress=sourceSurfaceAddress(hit.object,hit.faceIndex,barycentric);
    const normalMatrix = new THREE.Matrix3().getNormalMatrix(hit.object.matrixWorld);
    const faceNormal = hit.face.normal.clone().applyNormalMatrix(normalMatrix);
    const facing = THREE.MathUtils.clamp(-faceNormal.dot(ray.ray.direction), -1, 1);
    return {
      part: hit.object.userData.partKey,
      triangle: hit.faceIndex,
      position: hit.point.toArray(),
      uv: hit.uv?.toArray(),
      barycentric,
      ...(sourceAddress ? {sourceAddress} : {}),
      faceNormalWorld: faceNormal.toArray(),
      viewFacing: facing,
    };
  }
  function edgeWeights(mask, size, feather) {
    const distances = new Float32Array(size * size);
    const extent = feather * size;
    const diagonal = Math.SQRT2;
    for (let y = 0; y < size; y++) {
      for (let x = 0; x < size; x++) {
        const i = y * size + x;
        if (!mask[i * 4]) continue;
        let d = x === 0 || y === 0 || x === size - 1 || y === size - 1 ? 1 : extent + 1;
        if (x > 0) d = Math.min(d, distances[i - 1] + 1);
        if (y > 0) {
          d = Math.min(d, distances[i - size] + 1);
          if (x > 0) d = Math.min(d, distances[i - size - 1] + diagonal);
          if (x + 1 < size) d = Math.min(d, distances[i - size + 1] + diagonal);
        }
        distances[i] = d;
      }
    }
    for (let y = size - 1; y >= 0; y--) {
      for (let x = size - 1; x >= 0; x--) {
        const i = y * size + x;
        if (!distances[i]) continue;
        let d = distances[i];
        if (x + 1 < size) d = Math.min(d, distances[i + 1] + 1);
        if (y + 1 < size) {
          d = Math.min(d, distances[i + size] + 1);
          if (x > 0) d = Math.min(d, distances[i + size - 1] + diagonal);
          if (x + 1 < size) d = Math.min(d, distances[i + size + 1] + diagonal);
        }
        distances[i] = d;
      }
    }
    for (let i = 0; i < distances.length; i++) {
      const t = Math.max(0, Math.min(1, (distances[i] - 1) / extent));
      distances[i] = t * t * (3 - 2 * t);
    }
    return distances;
  }
  async function importImage(id,file,{name='Проекция из генератора',points,checkpoints,registrationTolerance=4,minRegistrationScale,allowRectangularSource=false,flowGuide,feather=.026,angleLimit=80,mode='color',includePreparedFrame=false,previewOnly=false,mirrorSource=false,minSourceCoverage}={}) {
    const rec=check(id), {size}=rec.meta;
    if(rec.inspectionOnly) throw new Error('Этот захват предназначен для просмотра. Для проекции снимите кадр для правки.');
    if(!Number.isFinite(feather)||feather<=0||feather>.18) throw new Error('Мягкость края задаётся долей кадра до 0,18.');
    if(!Number.isFinite(angleLimit)||angleLimit<45||angleLimit>85) throw new Error('Угол проекции должен быть от 45° до 85°.');
    if(!['color','detail'].includes(mode)) throw new Error('Режим проекции: color или detail.');
    if(minSourceCoverage!==undefined&&(!Number.isFinite(minSourceCoverage)||minSourceCoverage<=0||minSourceCoverage>1))
      throw new Error('Минимальное покрытие кадра задаётся долей от 0 до 1 без нуля.');
    const bm=await createImageBitmap(file);
    try {
      if(flowGuide!==undefined&&(points||checkpoints||mirrorSource||allowRectangularSource||minRegistrationScale!==undefined))
        throw new Error('Продольная проекция задаёт совмещение самостоятельно.');
      if (allowRectangularSource && !points) throw new Error('Для прямоугольного источника нужны опорные точки.');
      if (Math.min(bm.width,bm.height)<512 || (!allowRectangularSource && !flowGuide && Math.abs(bm.width/bm.height-1)>.06))
        throw new Error('Кадр должен быть близок к квадрату и иметь не менее 512 px по каждой стороне.');
      const n=Math.max(size,Math.min(Math.max(bm.width,bm.height),renderer.capabilities.maxTextureSize,4096));
      const canvas=document.createElement('canvas');canvas.width=canvas.height=n;
      const g=canvas.getContext('2d',{willReadFrequently:true});
      const k=n/Math.max(bm.width,bm.height), dw=bm.width*k, dh=bm.height*k;
      const matrix=points ? registrationMatrix(points,dw,dh,n,minRegistrationScale) : [1,0,0,1,(n-dw)/2,(n-dh)/2];
      let registration;
      if(!Number.isFinite(registrationTolerance)||registrationTolerance<=0||registrationTolerance>32)
        throw new Error('Допуск совмещения должен быть больше нуля и не больше 32 пикселей кадра.');
      if(checkpoints!==undefined){
        if(!Array.isArray(checkpoints)||!checkpoints.length||checkpoints.length>16||
           !checkpoints.every(p=>pixelPoint(p?.source)&&pixelPoint(p?.target)))
          throw new Error('Проверка совмещения требует от 1 до 16 пар.');
        if(points?.some(fit=>checkpoints.some(check=>
          check.source[0]===fit.source[0]&&check.source[1]===fit.source[1])))
          throw new Error('Укажите контрольные точки, которые не участвовали в совмещении.');
        const [a,b,c,d,tx,ty]=matrix;
        const errors=checkpoints.map(({source,target})=>{
          const x=source[0]*dw,y=source[1]*dh;
          return Math.hypot((a*x+c*y+tx)/n-target[0],(b*x+d*y+ty)/n-target[1])*size;
        });
        const maxError=Math.max(...errors);
        if(maxError>registrationTolerance)
          throw new Error(`Совмещение отклонено: контрольная точка ${errors.indexOf(maxError)+1} смещена на ${maxError.toFixed(2)} px (допуск ${registrationTolerance} px).`);
        registration={tolerancePixels:registrationTolerance,errorPixels:errors,maxErrorPixels:maxError};
      }
      if(flowGuide) drawFlowTexture(bm,g,n,flowGuide);
      else {
        g.setTransform(...matrix);
        if(mirrorSource){
          g.translate(dw,0);
          g.scale(-1,1);
        }
        g.drawImage(bm,0,0,dw,dh);
      }
      const pixels=g.getImageData(0,0,n,n), data=pixels.data;
      let low=null;
      if(mode==='detail'){
        const blur=document.createElement('canvas');blur.width=blur.height=n;
        const bg=blur.getContext('2d',{willReadFrequently:true});
        bg.filter='blur('+Math.max(2,n*.006)+'px)';
        bg.drawImage(canvas,0,0);
        low=bg.getImageData(0,0,n,n).data;
      }
      let kept=0,rejectedGeneratedColor=0,targetPixels=0,coveredPixels=0;
      const weights = edgeWeights(rec.mask, size, feather);
      for(let row=0;row<n;row++) for(let col=0;col<n;col++){
        const u=Math.floor(col*size/n),v=size-1-Math.floor(row*size/n), i=(row*n+col)*4;
        const target=v*size+u;
        if(rec.mask[target*4]){
          targetPixels++;
          if(data[i+3]>=128)coveredPixels++;
        }
        const weight = weights[target];
        if(!weight || !data[i+3]) { data[i+3]=0;continue; }
        if(rec.protectedColor?.(data,i)){data[i+3]=0;rejectedGeneratedColor++;continue;}
        // Blend into the captured albedo before the stacked baker selects this view.
        const strength=weight*data[i+3]/255, flatAt=(v*size+u)*4;
        for(let k=0;k<3;k++){
          const source=rec.flat[flatAt+k];
          const changed=low ? source+.19*(low[i+k]-source)+1.1*(data[i+k]-low[i+k]) : data[i+k];
          data[i+k]=Math.round(source+(changed-source)*strength);
        }
        data[i+3]=255;
        kept++;
      }
      const coverage=targetPixels?coveredPixels/targetPixels:0;
      if(minSourceCoverage!==undefined&&coverage<minSourceCoverage)
        throw new Error(`Кадр покрывает ${(coverage*100).toFixed(1)}% маски, требуется ${(minSourceCoverage*100).toFixed(1)}%.`);
      if(!kept) throw new Error('В пределах маски нет непрозрачных пикселей.');
      g.putImageData(pixels,0,0);
      const blob=await new Promise(resolve=>canvas.toBlob(resolve,'image/png'));
      if(!blob) throw new Error('Не удалось подготовить PNG слоя.');
      const result={width:n,pixels:kept,rejectedGeneratedColor,sourceCoverage:{coverage,targetPixels,coveredPixels}};
      if(minSourceCoverage!==undefined)result.sourceCoverage.minimum=minSourceCoverage;
      if(minRegistrationScale!==undefined)result.minRegistrationScale=minRegistrationScale;
      if(registration)result.registration=registration;
      if(flowGuide)result.flowGuidePoints=flowGuide.length;
      if(mirrorSource)result.mirrorSource=true;
      if(includePreparedFrame||previewOnly)result.preparedFrame=blob;
      if(previewOnly) {
        check(id);
        return result;
      }
      const loaded=await ctx.prepare(new File([blob],'paintover.png',{type:'image/png'}));
      try { check(id); } catch (err) { loaded.image.dispose(); throw err; }
      // The studio baker consumes transparent pixels as no contribution and retains the original camera occlusion test.
      const {m,ortho,scale,fov,target,dist,clip,hidden,zone}=rec.view;
      const layer=ctx.commit({m:m.slice(),ortho,scale,fov,target:target?.clone(),dist,clip,hidden: hidden?.slice(),zone},name);
      Object.assign(layer,loaded,{paintoverAlpha:true,angleLimit});ctx.changed();
      return {id:layer.id,...result};
    } finally {bm.close();}
  }
  function currentDonor() {
    if(donor&&(donor.material!==state.activeMaterial||donor.geometry.length!==meshes.length||
       meshes.some((mesh,i)=>mesh.geometry!==donor.geometry[i])))donor=null;
    return donor?.meta;
  }
  async function rememberDonor(size) {
    const material=state.activeMaterial, geometry=meshes.map(mesh=>mesh.geometry);
    const {meta,files}=await capture({size,targetAlpha:'scope',fromViewport:true,activate:false});
    donor={meta,material,geometry,file:new File([files['06_target.png']],'donor.png',{type:'image/png'})};
    return currentDonor();
  }
  async function transferDonor(mirrorSource) {
    if(!currentDonor())throw new Error('Снимите донор для текущей модели и материала.');
    const source=donor;
    const {id}=await capture({size:source.meta.size,fromViewport:true});
    if(donor!==source||!currentDonor())throw new Error('Донор изменился во время съёмки. Повторите перенос.');
    return importImage(id,source.file,{name:'Перенос альбедо',mirrorSource});
  }
  return {capture,pick,previewPart,visibleTriangleIds,discoverVisibleTriangleIds,importImage,current:()=>active?.meta,rememberDonor,transferDonor,currentDonor};
}
