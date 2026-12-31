// Stage lighting and linear post pass shared by preview and master. Adapted from the local dance renderer.
import * as T from '/vendor/three/three.module.js';

export function lighting(r, scene, cam, clothMeshes, p, w, h) {
    const master = p.quality === 'master', V = (...xyz) => new T.Vector3(...xyz);
    const lights = new T.Scene();
    lights.background = new T.Color(0x9ca1b0);
    function softbox(w,h,p,color,intensity) {
        const material = new T.MeshBasicMaterial({color:new T.Color(color).multiplyScalar(intensity)});
        const plane = new T.Mesh(new T.PlaneGeometry(w,h),material);
        plane.position.set(...p);
        plane.lookAt(0,1,0);
        lights.add(plane);
    }
    softbox(4,3,[-3,4,-4],0xe8edff,3);
    softbox(1.3,4,[3,1.8,-1],0xffe6f4,2.1);
    softbox(4,1,[0,4,3],0xffdfd2,2.5);
    const pmrem = new T.PMREMGenerator(r);
    scene.environment = pmrem.fromScene(lights,.055,.1,30).texture;
    scene.environmentIntensity = .68;
    pmrem.dispose();
    for (const plane of lights.children) { plane.geometry.dispose(); plane.material.dispose(); }

    const t = { value:0 }, beat={value:0};
    const stage = (geo, fragment) => {
        const mat = new T.ShaderMaterial({
            uniforms:{seconds:t,pulse:beat},side:T.DoubleSide,
            vertexShader:'varying vec3 wp; void main(){ vec4 w=modelMatrix*vec4(position,1.); wp=w.xyz; gl_Position=projectionMatrix*viewMatrix*w; }',
            fragmentShader:`
    varying vec3 wp;
    uniform float seconds,pulse;
    float band(float a,float width){return exp(-abs(a)/width);}
    vec3 tube(float d, vec3 c, float strength) {
        return strength * (c*(.13*band(d,.23)+.42*band(d,.054)+.80*band(d,.014))
               +vec3(.54,.44,.53)*band(d,.006));
    }
    void main() {
        vec3 rose = vec3(.90,.045,.27), blue=vec3(.035,.49,.79);
        vec3 col=vec3(.019,.017,.028);
        ${fragment}
        gl_FragColor=vec4(col,1.);
        #include <tonemapping_fragment>
        #include <colorspace_fragment>
    }`
        });
        const o=new T.Mesh(geo,mat);
        scene.add(o);
        return o;
    };
    if (p.stage === 'neon') {
        const back=stage(new T.CylinderGeometry(5.4,5.4,24,96,1,true),`
            float x=atan(wp.x,wp.z)*(17./3.14159265), y=wp.y;
            float sector=mod(x+4.25,8.5)-4.25;
            vec3 hue=mix(blue,rose,.5+.42*sin(x*.55439870+seconds*.24));
            col+=hue*.087*band(y-.8,1.6)+vec3(.027,.027,.039)*band(sector,1.9);
            float radius=length(vec2(sector,y-1.42));
            col+=tube(radius-1.95,hue,.69+.38*pulse)+tube(radius-2.03,vec3(.70,.40,.65),.15);
            col+=tube(radius-2.30,hue,.13)*smoothstep(.2,.25,fract(atan(y-1.42,sector)*20.+seconds*.18));
            col+=tube(abs(mod(abs(sector)+.33,.52)-.26),hue,.24)
                 *smoothstep(2.42,2.52,abs(sector))*(1.-smoothstep(2.2,3.8,y));
            col+=tube(y-.11,hue,.45)+tube(y-.17,vec3(.32,.23,.55),.20);
        `);
        back.position.z=0;
        back.material.side=T.BackSide;
        const floor=stage(new T.PlaneGeometry(32,32),`
            vec2 p=wp.xz;float d=length(p);
            vec3 hue=mix(rose,blue,.5+.44*cos(.8*wp.x+.15*seconds-1.3));
            col+=vec3(.035,.032,.047)*(1.-smoothstep(0.,4.,d));
            col+=hue*.21*(band(abs(wp.x)-1.44,.32)+.28*band(abs(wp.x)-2.5,.4));
            if(pulse>0.){
                float reflection=band(abs(wp.x)-1.63,.40)*band(p.y-1.,2.8);
                col+=hue*reflection*(.055+.19*pulse);
            }
            col+=tube(d-2.43,hue,.47+.28*pulse)+tube(d-3.75,blue,.14);
            col*=1.-.14*band(abs(fract(p.y*.95)-.5),.004);
        `);
        floor.rotation.x=-Math.PI/2;
        floor.material.side=T.FrontSide;
        floor.position.y=-.018;
    } else {
        const dark = p.stage === 'dark';
        scene.background = new T.Color(dark ? 0x121323 : 0xb7bfcd);
        const floor = new T.Mesh(new T.PlaneGeometry(50,50), new T.MeshStandardMaterial({
            color: dark ? 0x151626 : 0x9ca6b7, roughness: .8, metalness: 0
        }));
        floor.rotation.x = -Math.PI / 2;
        floor.position.y = -.018;
        scene.add(floor);
        scene.fog = new T.FogExp2(scene.background, .047);
    }
    const shadow=new T.Mesh(new T.PlaneGeometry(25,25),new T.ShadowMaterial({opacity:.32,color:0x101324}));
    shadow.rotation.x=-Math.PI/2;
    shadow.position.y=-.004;
    shadow.receiveShadow=true;
    scene.add(shadow);

    scene.add(new T.HemisphereLight(0xfffaff,0xe1e0f0,1.45));
    function lamp(x,y,z,c,intensity) {
        const l=new T.DirectionalLight(c,intensity);
        l.position.set(x,y,z);
        scene.add(l);
        return l;
    }
    lamp(-3,4,-3,0xe1eaff,1.64);
    lamp(2.7,2.4,-1.7,0xffd2e6,.74);
    lamp(-2,1.2,1.7,0xc2dcff,.54);
    const keylight=lamp(2.6,6,-3.9,0xffeee0,1.02);
    keylight.target.position.set(.1,.45,-1.1);
    scene.add(keylight.target);
    keylight.castShadow=true;
    Object.assign(keylight.shadow.camera,{left:-4,right:4,top:4,bottom:-4,near:.1,far:16});
    keylight.shadow.camera.updateProjectionMatrix();
    const mapSize=master ? 3072 : p.quality === 'hd' ? 1536 : 1024;
    keylight.shadow.mapSize.set(mapSize,mapSize);
    const rimPink=lamp(2.4,1.9,3.8,0xff3d91,.56);
    const rimBlue=lamp(-2.6,2.,3.3,0x49cfff,.57);
    if(master)for(const m of clothMeshes)for(const map of ['map','normalMap','roughnessMap','metalnessMap']){
        const tex=m.material[map];
        if(tex)tex.anisotropy=Math.min(8,r.capabilities.getMaxAnisotropy());
    }
    keylight.shadow.bias=-.0002;
    keylight.shadow.normalBias=.003;
    keylight.shadow.radius=3;
    // Keep the eye pass independent of the stage glow. Find the real skinned eye domes in screen space
    // and threshold red emission within them. Closed lids occlude the light naturally.
    const domes=clothMeshes.filter(m=>m.material.name==='FS_Demon_Red');
    if (p.eyes && domes.length !== 2) throw Error('Для свечения нужны два глаза с материалом FS_Demon_Red. Снимите отметку или выберите другой GLB.');
    const target=new T.WebGLRenderTarget(1,1,{type:T.HalfFloatType,samples:4});
    const post=new T.Scene(), flat=new T.OrthographicCamera(-1,1,1,-1,0,1);
    const fx={source:{value:target.texture},phase:{value:0},awake:{value:0},
        ratio:{value:1},eyeL:{value:new T.Vector2()},eyeR:{value:new T.Vector2()}};
    // Filter the linear scene before tone mapping. The small render target
    // collects only bright, saturated pixels so the face keeps its contrast.
    const soft=new T.WebGLRenderTarget(1,1,{type:T.HalfFloatType,depthBuffer:false});
    const blur=new T.WebGLRenderTarget(1,1,{type:T.HalfFloatType,depthBuffer:false});
    const pass=new T.Scene();
    const glow=new T.ShaderMaterial({
        uniforms:{source:{value:target.texture},dx:{value:new T.Vector2()},cut:{value:true}},
        depthWrite:false,depthTest:false,
        vertexShader:'varying vec2 st; void main(){st=uv; gl_Position=vec4(position.xy,0.,1.);}',
        fragmentShader:`
        varying vec2 st;
        uniform sampler2D source;
        uniform vec2 dx;
        uniform bool cut;
        void main(){
            vec3 sum=vec3(0.);
            float total=0.;
            for(int i=-8;i<=8;i++){
                float s=float(i), w=exp(-.060*s*s);
                vec3 c=texture2D(source,st+dx*s).rgb;
                float high=max(max(c.r,c.g),c.b);
                float low=min(min(c.r,c.g),c.b);
                if(cut)c*=smoothstep(.36,1.08,high)*smoothstep(.13,.74,high-low);
                sum+=w*min(c,vec3(2.5));total+=w;
            }
            gl_FragColor=vec4(sum/total,1.);
        }`
    });
    pass.add(new T.Mesh(new T.PlaneGeometry(2,2),glow));
    fx.halo={value:soft.texture};
    fx.polish={value:p.glow};
    const screen=new T.ShaderMaterial({
        uniforms:fx,depthTest:false,depthWrite:false,
        vertexShader:`varying vec2 st;
        void main(){st=uv; gl_Position=vec4(position.xy,0.,1.);}`,
        fragmentShader:`
        varying vec2 st;
        uniform sampler2D source;
        uniform float phase,awake,ratio,polish;
        uniform sampler2D halo;
        uniform vec2 eyeL,eyeR;
        float ruby(vec3 c){
            return smoothstep(.32,1.15,c.r-2.6*c.g-1.6*c.b);
        }
        void main(){
            vec3 c=texture2D(source,st).rgb;
            vec2 scale=vec2(ratio,1.);
            float d=min(length((st-eyeL)*scale),length((st-eyeR)*scale));
            float support=(1.-smoothstep(.021,.034,d))*awake;
            vec3 light=vec3(0.);
            if(support>0.){
                float bloom=0.;
                for(int i=0;i<8;i++){
                    float a=float(i)*.785398;
                    vec2 offset=vec2(cos(a),sin(a))/scale;
                    bloom+=ruby(texture2D(source,st+offset*.0027).rgb)*.037;
                    bloom+=ruby(texture2D(source,st+offset*.0066).rgb)*.016;
                    bloom+=ruby(texture2D(source,st+offset*.0125).rgb)*.009;
                }
                light=support*(ruby(c)*vec3(min(1.45,c.r*1.12),.009,.019)+vec3(1.,.003,.009)*bloom);
            }
            if(polish>0.){
                vec3 glow=texture2D(halo,st).rgb;
                c+=glow*.30*polish*(1.-phase);
                c*=1.-.115*smoothstep(.35,.76,length((st-.5)*vec2(1.,.92)));
            }
            gl_FragColor=vec4(c*(1.-phase)+light*phase,1.);
            #include <tonemapping_fragment>
            #include <colorspace_fragment>
        }`
    });
    post.add(new T.Mesh(new T.PlaneGeometry(2,2),screen));
    return function film(time, pulse, phase) {
        t.value = time;
        beat.value = pulse;
        const colored = p.stage === 'studio' ? .25 : 1;
        rimPink.intensity = (.36 + .47 * pulse) * colored;
        rimBlue.intensity = (.42 + .42 * pulse) * colored;
        target.setSize(w, h);
        fx.ratio.value = w / h;
        fx.phase.value = phase;
        fx.awake.value = p.eyes ? 1 : 0;
        if (p.eyes && phase > 0) domes.forEach((m,i)=>{
            const center=V();
            const p=V();
            const count=m.geometry.attributes.position.count;
            for(let j=0;j<count;j++)center.add(m.getVertexPosition(j,p));
            center.divideScalar(count).applyMatrix4(m.matrixWorld).project(cam);
            (i?fx.eyeR:fx.eyeL).value.set(.5+.5*center.x,.5+.5*center.y);
        });
        r.setRenderTarget(target);r.render(scene,cam);
        if (p.glow > 0) {
            const w = Math.ceil(target.width / 4), h = Math.ceil(target.height / 4);
            soft.setSize(w,h); blur.setSize(w,h);
            const filter=glow.uniforms;
            filter.cut.value=true;filter.source.value=target.texture;filter.dx.value.set(1/w,0);
            r.setRenderTarget(blur);r.render(pass,flat);
            filter.cut.value=false;filter.source.value=blur.texture;filter.dx.value.set(0,1/h);
            r.setRenderTarget(soft);r.render(pass,flat);
        }
        r.setRenderTarget(null);
        r.render(post,flat);
    };
}
