"""Remove unused image payloads from a simple self-contained GLB."""
from pathlib import Path
from .glb_color_patch import glb_read,glb_write

def objects(value):
    if isinstance(value,dict):
        yield value
        for k,v in value.items():
            if k!='extras':
                yield from objects(v)
    elif isinstance(value,list):
        for v in value:
            yield from objects(v)

def compact(source,destination):
    g,b=glb_read(source)
    if len(g['buffers'])!=1:
        raise ValueError('Поддерживается GLB с одним буфером.')
    # Свойства материала ссылаются на картинки так же, как основные поля, пустая пометка не ссылается ни на что: перенумерация
    # их не ломает. Сжатие сетки и картинок хранит свои номера, его пришлось бы разбирать отдельно.
    foreign=sorted({name for d in objects(g) for name,value in (d.get('extensions') or {}).items()
        if value!={} and not name.startswith(('KHR_materials_','KHR_texture_transform'))})
    if foreign:
        raise ValueError('GLB использует расширения, которые здесь не поддерживаются: '+', '.join(foreign)+'. Сохраните модель без сжатия.')
    refs=[]
    for material in g['materials']:
        for d in objects(material):
            for key,value in d.items():
                if key.endswith('Texture') and isinstance(value,dict) and 'index' in value:
                    refs.append(value)
    used_textures=sorted({r['index'] for r in refs})
    texture_ids={old:i for i,old in enumerate(used_textures)}
    textures=[g['textures'][i] for i in used_textures]
    used_images=sorted({t['source'] for t in textures})
    image_ids={old:i for i,old in enumerate(used_images)}
    for r in refs:r['index']=texture_ids[r['index']]
    for t in textures:t['source']=image_ids[t['source']]
    g['textures']=textures
    g['images']=[g['images'][i] for i in used_images]
    used_views=sorted({d['bufferView'] for d in objects(g) if 'bufferView' in d})
    view_ids={old:i for i,old in enumerate(used_views)}
    for d in objects(g):
        if 'bufferView' in d:d['bufferView']=view_ids[d['bufferView']]
    out=bytearray()
    kept=[]
    for i in used_views:
        view=dict(g['bufferViews'][i])
        start=view.get('byteOffset',0)
        data=b[start:start+view['byteLength']]
        out.extend(bytes((-len(out))%4))
        view['byteOffset']=len(out);out.extend(data);kept.append(view)
    g['bufferViews']=kept
    glb_write(destination,g,out)
