"""Apply a before/after Projection Studio albedo bake to an existing packed GLB."""
import hashlib
import io
import json
from pathlib import Path
import struct

import numpy as np
from PIL import Image

def glb_read(path):
    raw=path.read_bytes()
    magic,v,length,jsize,jtype=struct.unpack_from('<4s4I',raw)
    if (magic,v,length,jtype)!=(b'glTF',2,len(raw),0x4e4f534a):
        raise ValueError('Ожидается GLB 2.0.')
    bsize,btype=struct.unpack_from('<2I',raw,20+jsize)
    if btype!=0x004e4942 or 28+jsize+bsize!=len(raw):
        raise ValueError('Ожидается один встроенный BIN-блок.')
    return json.loads(raw[20:20+jsize]),bytearray(raw[28+jsize:])

def glb_write(path,doc,binary):
    binary.extend(bytes((-len(binary))%4))
    doc['buffers'][0]['byteLength']=len(binary)
    j=json.dumps(doc,ensure_ascii=False,separators=(',',':')).encode('utf-8')
    j+=b' '*((-len(j))%4)
    with path.open('xb') as f:
        f.write(struct.pack('<4s4I',b'glTF',2,28+len(j)+len(binary),len(j),0x4e4f534a))
        f.write(j)
        f.write(struct.pack('<2I',len(binary),0x004e4942))
        f.write(binary)

SLOT_COMPONENTS={
    'baseColorTexture': (0,1,2),
    'metallicRoughnessTexture': (1,2),
    'emissiveTexture': (0,1,2),
}

def material_slot(material, slot):
    if slot not in SLOT_COMPONENTS:
        raise ValueError(f'Unsupported paintover texture slot: {slot}')
    if slot=='emissiveTexture':
        return material[slot]
    return material['pbrMetallicRoughness'][slot]

def read_atlas(doc,binary,ref):
    texture=doc['textures'][ref['index']]
    if ref.get('extensions') or ref.get('texCoord',0)!=0 or 'extensions' in texture:
        raise ValueError('Поддерживается встроенная карта на UV0 без трансформации.')
    image=doc['images'][texture['source']]
    view=doc['bufferViews'][image['bufferView']]
    offset=view.get('byteOffset',0)
    with Image.open(io.BytesIO(binary[offset:offset+view['byteLength']])) as img:
        return np.array(img.convert('RGBA'))

def patch(source,before,after,output,material_index=0,flip_y=False,limit=.12,slot='baseColorTexture',
          allowed_atlas_mask=None):
    doc,binary=glb_read(source)
    if len(doc['buffers'])!=1 or 'uri' in doc['buffers'][0]:
        raise ValueError('Нужны данные GLB в одном встроенном буфере.')
    ref=material_slot(doc['materials'][material_index],slot)
    texture=doc['textures'][ref['index']]
    original=read_atlas(doc,binary,ref)
    a,b=[np.asarray(Image.open(p).convert('RGB')) for p in (before,after)]
    if flip_y:a,b=a[::-1],b[::-1]
    if a.shape!=b.shape or a.shape!=original.shape[:2]+(3,):
        raise ValueError('Оригинал и обе карты должны быть в родном размере.')
    components=SLOT_COMPONENTS[slot]
    changed=np.any(a[:,:,components]!=b[:,:,components],axis=2)
    if allowed_atlas_mask is not None:
        with Image.open(allowed_atlas_mask) as mask:
            if mask.format != 'PNG' or mask.mode not in ('1','L') or mask.size != (changed.shape[1],changed.shape[0]):
                raise ValueError('Atlas write mask must be a one-channel PNG at the original UV size.')
            allowed = np.asarray(mask.convert('L'))
        if np.any((allowed != 0) & (allowed != 255)):
            raise ValueError('Atlas write mask must contain only 0 and 255.')
        outside = int(np.count_nonzero(changed & (allowed == 0)))
        if outside:
            raise ValueError(f'Projection exceeds the authorized UV mask by {outside} texels.')
        scope = allowed == 255
        # The renderer fills unused padding for display. The write scope must
        # match the original bytes exactly, while all padding stays unchanged.
        if not np.array_equal(a[scope], original[scope, :3]):
            raise ValueError(f'Atlas baseline differs from source {slot} inside the authorized UV mask.')
        mae = 0.0
    else:
        mae=float(np.abs(original[::13,::13,:3].astype('int16')-a[::13,::13]).mean())
        if mae>2:
            raise ValueError(f'Атлас до запекания не совпадает со слотом {slot} (MAE={mae:.3f}).')
    count=int(changed.sum())
    fraction=count/changed.size
    if not 0<fraction<=limit:
        raise ValueError(f'Изменено {fraction:.2%} карты. Ожидалась локальная правка до {limit:.0%}.')
    result=original.copy()
    for component in components:
        result[:,:,component][changed]=b[:,:,component][changed]
    assert np.array_equal(result[~changed],original[~changed])
    assert np.array_equal(result[:,:,3],original[:,:,3])
    binary.extend(bytes((-len(binary))%4))
    stream=io.BytesIO()
    Image.fromarray(result).save(stream,format='PNG')
    data=stream.getvalue()
    doc['bufferViews'].append(dict(buffer=0,byteOffset=len(binary),byteLength=len(data)))
    binary.extend(data)
    doc['images'].append(dict(name=f'Projection Studio · {slot}',mimeType='image/png',bufferView=len(doc['bufferViews'])-1))
    doc['textures'].append({**texture,'source':len(doc['images'])-1})
    ref['index']=len(doc['textures'])-1
    glb_write(output,doc,binary)
    return {'texels':count,'fraction':fraction,'baseline_mae':mae,'sha256':hashlib.sha256(output.read_bytes()).hexdigest()}
