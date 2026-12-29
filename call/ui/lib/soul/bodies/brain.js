// Colin 27 folds, CerebrA regional overlay. The light paths illustrate Soulface state.
import { GLTFLoader } from 'three/addons/loaders/GLTFLoader.js';
import { createSignals, excitation } from './brain-signals.js';
import { UNIFORMS, applyFrame, makeUniforms } from './common.js';

export const meta = {
  id: 'brain',
  name: 'Brain',
  heart: 'morph',
  can: {
    breath: 'light swells in the folds',
    attention: 'turns to the hand',
    tension: 'brightens the fine branches',
    speech: 'a wave ascends from the stem',
    thinking: 'currents converge',
    reach: 'the crown lights up',
    droop: 'the forehead bows',
    squash: false,
    hush: 'still with a quiet current',
    gaze: false,
    mouth: false,
  },
};
// The surface carries two cavity samples and atlas data. On each path the four
// colour channels hold travel distance, circuit, width and junction weight.
// The 0.89 hand-off joins an interior destination to its cortical origin.
const light = /* glsl */ `
${UNIFORMS}
uniform vec2 uQuiet;
uniform vec2 uFocus;
uniform float uSpan,uCircuit;
vec3 pigment(vec3 p){
  // A cold key and a warm rim. Feelings tint the light, leaving the shadows intact.
  vec3 c=mix(vec3(.23,.67,.78),vec3(.49,.66,.92),smoothstep(-.5,.7,p.x+p.z*.36));
  c=mix(c,uColor,.075);
  c=mix(c,vec3(1.,.70,.39),.81*uLaugh);
  c=mix(c,vec3(.20,.42,.73),uSad);
  c=mix(c,vec3(.45,.52,.63),uQuiet.y);
  c=mix(c,vec3(.91,.49,.23),uQuiet.x);
  c=mix(c,vec3(.98,.24,.095),uAngry);
  c=mix(c,vec3(.20,.80,.84),uEnergized);
  c=mix(c,mix(vec3(.93,.27,.28),vec3(.99,.67,.48),smoothstep(-.4,.62,p.z+p.y)),uHeart);
  return mix(c,vec3(.67,.88,1.),.46*uSurprise);
}
// One circuit every 6–11 seconds. Separate the travel time from the silence between impulses.
float interval(float lane){
  float starts=lane*8.4+1.25*sin(lane*3.93);
  return mod(uTime+4.-starts,42.)*.81;
}
float inbound(){return clamp(uInward+uHear+uSad+.71*uQuiet.y-uSpeak,0.,1.);}
float bell(float x){return exp(-x*x);}
float tail(float d){return smoothstep(-.035,.018,d)*exp(-abs(d)*4.8);}
float sweep(float x) {return bell(5.8*(fract(x+.5)-.5));}
// A wave of warmth after the impulses meet at the crown.
float crest(){return fract(uPhase*3.0+.24);}
float mind(vec3 p){
  float level=1.-clamp(.5+p.y*.53,0.,1.);
  float r=length(p-vec3(.45,.67,0.));
  float contact=mix(.49,.13,uVariant);
  float flare=uHeart*bell((crest()-contact-.26*r)*8.);
  float listen=uHear*sweep(.59*uFlow+length(p)*.86);
  float voice=uSpeak*sweep(.78*uFlow+level*.63);
  float heat=uAngry*sweep(1.65*uPhase+mix(level,p.x*.46,uVariant));
  float bounce=uLaugh*sweep(uPhase*(3.+uVariant)+level*.42);
  float fire=uEnergized*sweep(2.42*uPhase+mix(p.x,p.y,uVariant)*.65);
  float shock=uSurprise*bell((mix(uPhase,1.-uPhase,.62*uVariant)*2.28-length(p)*.80)*6.5);
  float strain=uQuiet.x*sweep(2.48*uPhase+mix(p.x,p.z,uVariant)+sign(p.z)*.12);
  float sinking=uSad*bell(6.*(level-mix(uPhase,1.-uPhase,uVariant)));
  float tired=uQuiet.y*bell(7.*(level-uPhase*.65-.22*uVariant));
  return flare+.26*uHeart*uBeat+heat*.85+.83*bounce+fire+shock+voice+listen
         +.45*strain+.54*sinking+.24*tired
         +.24*(uWork+uInward)*sweep(.46*uFlow+length(p)*.73);
}
float hand(vec3 pos) {
  vec2 d=pos.xy*cameraPosition.z/(-pos.z)-uFocus;
  return exp(-9.*dot(d,d))*uPtr.z*(.82+.35*uAttn.z);
}`;
// The same clock drives the interior, the fan and its cortical branch.
// Crossfade light intensity at reversal so a change of direction never lights a whole path.
const deep = /* glsl */ `
${light}
float relay(float lane,float d) {
 float t=interval(lane);
 return (1.-uCircuit)*mix(bell((t-d)*9.),bell((t-1.89+d)*9.),inbound());
}`;
// Resolve the actual triangles in the same pass as the surface. Suppress
// subpixel edges on distant folds instead of letting them crawl in motion.
const wire = /* glsl */ `
varying vec3 vBary;
#ifdef VERTEX_STAGE
void triangle(){
 int i=gl_VertexID%3;
 vBary=vec3(i==0,i==1,i==2);
}
#else
uniform float uLineCoverage;
float lattice(){
 vec3 span=max(fwidth(vBary),vec3(.0001));
 vec3 d=vBary/(span*uLineCoverage);
 vec3 e=(1.-smoothstep(vec3(.0),vec3(.86),d))*smoothstep(vec3(.8),vec3(3.8),1./span);
 return max(max(e.x,e.y),e.z);
}
#endif
`;
const regionVertex = /* glsl */ `
#define VERTEX_STAGE
${wire}
${excitation}
${deep}
attribute vec4 color;
varying vec3 vN,vTint,vEye;
varying float vGlow;
void main(){
 triangle();
 excite(position);
 vec4 mv=modelViewMatrix*vec4(position,1.);
 float lane=floor(color.a*10.+.5);
 float depth=mix(.57,clamp(.57+.72*position.y,.06,.57),step(3.5,lane));
 vGlow=.57*relay(lane,depth)+.33*mind(position)+.24*hand(mv.xyz)+.08*uBreath;
 float warmth=clamp(color.r-.55*color.b,0.,1.);
 vTint=mix(mix(vec3(.37,.81,.93),vec3(1.,.74,.42),warmth),pigment(position),.3+.42*max(max(uHeart,uSad),uAngry));
 vN=normalMatrix*normal;
 vEye=mv.xyz;
 gl_Position=projectionMatrix*mv;
}`;
const regionFragment = /* glsl */ `
varying vec3 vExcitation;
${wire}
uniform float uFade;
varying vec3 vN,vTint,vEye;
varying float vGlow;
void main(){
 vec3 n=normalize(vN),v=normalize(-vEye);
 float edge=pow(1.-clamp(dot(n,v),0.,1.),1.68);
 float wire=lattice();
 float glow=.074+.22*max(0.,n.y)+1.30*edge+.40*wire+.57*vGlow;
 gl_FragColor=vec4(vTint*glow+vExcitation*(.52+.49*wire)+vec3(.008,.021,.04),uFade*(.71+.28*edge));
}`;
// Fine strands start glowing at the relay and join the outer wave at 0.89.
const fibreVertex = /* glsl */ `
${deep}
attribute vec4 color;
varying vec4 vSignal;
void main(){
 vec4 mv=modelViewMatrix*vec4(position,1.);
 float s=color.r;
 float lane=floor(color.g*10.+.5);
 // Stem fibres start lower than the paired nuclei (y = -0.375).
 float origin=mix(.57,.30,step(3.5,lane));
 float pulse=relay(lane,mix(origin,.89,s));
 float phase=fract(uTime*.115+color.a);
 float spark=mix(bell(17.*(phase-s)),bell(17.*(phase-1.+s)),inbound());
 float fan=sin(s*3.14159);
 float intensity=.18+.65*pulse+.30*spark+.19*mind(position)+.08*uInner;
 vec3 tint=mix(pigment(position),vec3(.72,.9,1.),.48);
 tint=mix(tint,vec3(1.,.74,.46),pulse)*(1.+.36*pulse+.34*spark);
 vSignal=vec4(tint,intensity*color.b*(.68+.32*fan)*uFade);
 gl_Position=projectionMatrix*mv;
}`;
const fibreFragment = /* glsl */ `
uniform float uLineCoverage;
varying vec4 vSignal;
void main(){gl_FragColor=vec4(vSignal.rgb,vSignal.a*uLineCoverage);}`;
const cortexVertex = /* glsl */ `
#define VERTEX_STAGE
${wire}
${excitation}
attribute vec4 color;
varying vec3 vN,vP,vC,vEye;
varying vec2 vOffset;
varying vec4 vLobes;
varying vec2 vBase;
void main(){
 triangle();
 excite(position);
 vN=normalMatrix*normal;
 vP=position;
 // The fourth byte identifies the region and confidence. Decode before
 // interpolation so neighbouring labels cannot invent an intermediate lobe.
 float packedId=floor(color.a*255.+.5);
 float id=floor(packedId/16.);
 vC=vec3(color.rg,mod(packedId,16.)/15.);
 vLobes=1.-step(.5,abs(vec4(1.,2.,3.,4.)-id));
 vBase=1.-step(.5,abs(vec2(5.,6.)-id));
 vec4 mv=modelViewMatrix*vec4(position,1.);
 vEye=mv.xyz;
 vec3 centre=modelViewMatrix[3].xyz;
 vOffset=(mv.xy*centre.z/mv.z-centre.xy)/length(modelViewMatrix[0].xyz);
 gl_Position=projectionMatrix*mv;
}`;
const cortexFragment = /* glsl */ `
varying vec3 vExcitation;
${light}
${wire}
varying vec3 vN,vP,vC,vEye;
varying vec2 vOffset;
varying vec4 vLobes;
varying vec2 vBase;
void main(){
 vec3 n=normalize(vN),v=normalize(-vEye),p=vP;
 float facing=clamp(dot(n,v),0.,1.);
 float rim=pow(1.-facing,2.35);
 float key=clamp(dot(n,vec3(-.39,.79,.46)),0.,1.);
 float high=pow(max(0.,dot(n,normalize(v+vec3(-.43,.82,.33)))),31.);
 float depth=dot(vC.xy,vec2(.47,.53));
 float cavity=1.-smoothstep(.22,.68,depth);
 float crown=1.-smoothstep(.125,.37,vC.r);
 float touch=hand(vEye);
 float wire=lattice();
 float lobe=max(max(vLobes.x,vLobes.y),max(vLobes.z,vLobes.w));
 float base=vBase.x;
 float edge=1.-smoothstep(.51,.95,max(lobe,max(base,vBase.y)));
 float rift=4.*base*(1.-base);
 vec3 regionTint=vLobes.x*vec3(.39,.64,1.)+vLobes.y*vec3(.38,.76,.93)
    +vLobes.z*vec3(.22,.69,.72)+vLobes.w*vec3(.53,.59,.89)
    +base*vec3(.84,.75,.62)+vBase.y*vec3(.4,.65,.72);
 float mood=max(max(max(uHeart,uAngry),max(uLaugh,uSad)),max(uEnergized,max(uQuiet.x,uQuiet.y)));
 vec3 tint=mix(pigment(p),regionTint,clamp((.52+.46*vC.z)*(1.-.60*mood)*max(lobe,max(base,vBase.y)),0.,1.));
 // The cerebellar folia run transversely, much finer than the cerebral folds.
 float leaf=205.*(p.y+.49*p.z*p.z+.39*p.x*p.x+.23*p.x
    +.013*sin(17.*p.z-8.*p.x)+.004*sin(24.*p.y+11.*p.x));
 float fan=.5+.5*cos(leaf*.44+4.*p.z);
 float folia=pow(.5+.5*cos(leaf),3.)*(1.-smoothstep(2.2,5.2,fwidth(leaf)));
 float tide=.5+.5*cos(.40*uTime-1.9);
 float glint=bell(3.2*sin(p.y*2.4+p.x*1.45+.86*p.z-.37*uTime));
 float spark=mind(p)+.42*uReach*smoothstep(.14,.8,p.y)*glint;
 float open=clamp(.48*uCircuit+.295*tide+.31*uInward+.35*uInner+.28*uHear+.91*uPtr.z,0.,1.);
 float window=1.-smoothstep(.14+.22*open,.54+.14*open,length((vOffset-vec2(.03,-.085))*vec2(.92,1.18)));
 float cut=clamp((.44+.46*open)*window+.225*touch,0.,.94)*(1.-base)*smoothstep(-.14,.14,vEye.z+cameraPosition.z);
 float shade=(.019+.095*key+.052*glint+.085*crown)*(.22+.84*cavity);
 float thread=wire*(.17+.25*glint+.12*touch+.20*spark)*(.33+.67*cavity)*(1.-.35*base);
 float contour=(1.06*rim+.13*crown+.19*high)*(.16+.87*cavity);
 float bands=base*(.021+.30*folia+.103*fan)*(.29+.71*cavity);
 float bloom=.13*touch+.24*spark+.09*uSpeak+.055*uHear;
 float silk=pow(1.-facing,1.2)*(.55+.39*glint);
 // A grazing light follows the ridge as the surface turns toward a hand.
 float graze=pow(max(0.,dot(n,vec3(.63,.76,-.15))),5.)*cavity;
 float trace=bell(6.8*sin(.5+1.32*p.x+1.08*p.y-.18*uTime+.5*p.z));
 float focus=graze*(.37+.41*trace+.37*touch);
 float vitality=wire*trace*(.07+.08*crown)+focus;
 float intensity=shade+thread+contour+bands+bloom*(.52+.64*cavity);
 intensity*=1.+.09*uBreath+.1*uPulse;
 intensity*=1.-.61*edge;
 intensity*=1.-.84*rift;
 vec3 col=vec3(.008,.021,.047)+tint*intensity;
 col+=vec3(.58,.81,.96)*(.23*rim+.11*high+.075*glint*wire+.21*silk)*cavity;
 col+=mix(vec3(.83,.90,.95),tint,.41)*vitality;
 col+=tint*(.067+.22*wire)*touch*cavity;
 if(uDark<.5){
   col=vec3(.021,.047,.091)+mix(tint,vec3(.49,.67,.83),.28)*(.094+.79*intensity)+.65*vitality;
 }
 col*=1.-cut*.28;
 col+=vExcitation*(.48+.63*wire+.4*rim);
 vec3 peak=max(col-.74,vec3(0.));
 col=min(col,vec3(.74))+.26*peak/(.26+peak);
 gl_FragColor=vec4(col,(1.-cut*(1.-.45*rim-.28*wire))*uFade);
}`;
const strandVertex = /* glsl */ `
${light}
attribute vec4 color;
varying vec4 vColor;
varying float vSpot;
void main(){
 vec3 p=position;
 vec4 mv=modelViewMatrix*vec4(p,1.);
 float s=color.r, lane=floor(color.g*10.+.5), w=color.b;
 float hot=hand(mv.xyz);
 float bridge=step(4.5,lane);
 float node=color.a;

 float close=inbound();

 // Branches inherit arrival time from their parent.

 // The projection ends where its branches begin. Reverse both paths together on intake.
 float travel=interval(lane);
 float outwards=travel-.89-s;
 float inwards=travel-1.+s;
 float spark=mix(bell(outwards*16.),bell(inwards*16.),close);
 float wake=mix(tail(outwards),tail(inwards),close);
 float crestT=crest();
 float embrace=mix(crestT*2.05-(1.-s),crestT*1.76-.23-s,uVariant);
 float pulse=mind(p);
 if(bridge>.5){
   spark=bell(embrace*18.)*uHeart;
   wake=exp(-abs(embrace)*5.5)*smoothstep(-.014,.058,embrace)*uHeart;
   w*=uHeart;
 }else{
   spark*=(1.-uCircuit)*.94*(1.-.79*uHeart);
   wake*=(1.-uCircuit)*.61*(1.-.83*uHeart);
 }
 float k=clamp(uSpan,.50,2.35);
 float breathe=.5+.5*cos(uFlow*2.57+lane*3.86-s*8.);
 float response=clamp(.08+.34*breathe+.59*pulse+.42*hot+.12*uTension,0.,1.);
 float amp=clamp(spark+.73*wake+.18*hot,0.,1.);
 vSpot=max(smoothstep(.06,.35,node),amp);
 vec3 tint=pigment(p);
 vec3 col=mix(tint,vec3(.67,.97,1.),.18+.18*node);
 vec3 fire=mix(vec3(1.,.73,.4),vec3(.72,.99,1.),max(uEnergized,uSad));
 col=mix(col,fire,clamp(amp*1.5+.06*breathe,0.,1.));
 float base=(.052+.046*breathe+.39*amp+.06*hot)*w;
 float rest=(1.-.48*uQuiet.y-.12*uSorrow)*(1.-.19*uEnergized-.20*uHush);
 float core=rest*node*(.19+.47*response+.69*amp)*w;
 if(uDark<.5) {
   col=mix(vec3(.8,.97,1.),vec3(1.,.69,.19),min(1.,amp*1.46));
   base*=1.28;
 }
 vColor=vec4(col,(base*rest+core)*uFade);
 gl_Position=projectionMatrix*mv;
 gl_Position.z-=.00004*gl_Position.w;
 gl_PointSize=(1.54+4.7*amp+node*(6.+9.*response+12.*amp))*uPixelRatio*sqrt(k);
}`;
// Follow a rising impulse from the stem to one cortical origin, or gather
// inward from there when listening. Fade the bundle on the far side.
const projectionVertex = /* glsl */ `
${light}
attribute vec4 color;
varying vec4 vColor;
varying float vSpot;
void main(){
  vec3 p=position;
  vec4 mv=modelViewMatrix*vec4(p,1.);
  float lane=floor(color.g*10.+.5);
  float toward=inbound();
  float travel=interval(lane);
  float outwards=travel-color.r*.89;
  float inwards=travel-1.-.89*(1.-color.r);
  float size=clamp(sqrt(uSpan),.70,1.55);
  float head=(1.-uCircuit)*mix(bell(10.*outwards),bell(10.*inwards),toward);
  float trail=(1.-uCircuit)*mix(tail(outwards*.66),tail(inwards*.66),toward);
  float fired=mind(p);
  float front=smoothstep(-.32,.42,(modelViewMatrix*vec4(0.,0.,sign(position.z),0.)).z);
  float contact=hand(mv.xyz);
  float crest=clamp(head+.62*trail+.36*fired+.34*contact,0.,1.);
  float appear=(.025+.19*head+.12*trail+.054*fired+.063*contact);
  float net=.67+.33*color.r;
  float gate=front*net*(1.-uHeart*.71)*(1.-.3*uQuiet.y-.28*uHush);
  vec3 hue=mix(pigment(p),vec3(.62,1.,1.),.43);
  vec3 tip=mix(vec3(1.,.79,.28),vec3(.42,.94,1.),max(uHear,uSad));
  vec3 ink=mix(hue,tip,crest);
  float node=color.a;
  float opacity=(appear+node*(.04+.64*crest))*gate*color.b;
  vColor=vec4(ink,opacity*uFade);
  vSpot=max(smoothstep(.1,.45,node),crest);
  gl_Position=projectionMatrix*mv;
  gl_PointSize=(1.68+6.*crest+node*(9.+crest*16.))*size*uPixelRatio;
}`;

const strandFragment = /* glsl */ `
varying vec4 vColor;
varying float vSpot;
void main(){
 vec2 d=2.*gl_PointCoord-1.;
 float r=dot(d,d);
 gl_FragColor=vec4(vColor.rgb,vColor.a*mix(exp(-r*3.),.155*exp(-r*4.4)+.33*exp(-r*23.)+1.4*exp(-r*122.),vSpot));
}`;

// Fine cortical glints share the surface positions and normals.
const dustVertex = /* glsl */ `
${light}
attribute vec4 color;
varying vec4 vColor;
varying float vSpot;
void main(){
 vec3 p=position;
 vec4 mv=modelViewMatrix*vec4(p,1.);
 vec3 n=normalMatrix*normal;
 float facing=dot(n,normalize(-mv.xyz));
 float seed=fract(dot(position,vec3(37.45,15.73,71.67)));
 float k=clamp(sqrt(uSpan),.7,1.4);
 float contact=hand(mv.xyz);
 float wake=mind(p);
 float shimmer=.5+.5*sin(seed*7.+p.y*8.+uFlow*1.35);
 float mote=smoothstep(.93,1.,seed)*shimmer;
 float rim=pow(1.-abs(facing),2.);
 float amp=(.025+seed*seed*(.38+.31*shimmer+.36*rim+.51*contact+.38*wake));
 amp*=smoothstep(-.1,.17,facing)*(1.-smoothstep(.28,.75,color.g));
 vec3 col=mix(pigment(p),vec3(.80,1.,1.),.33);
 if(uDark<.5) {col=mix(col,vec3(.9,.97,1.),.6);amp*=.68;}
 vColor=vec4(col,amp*uFade);
 vSpot=mote;
 gl_PointSize=(1.08+.83*seed+.59*contact+4.5*mote)*k*uPixelRatio;
 gl_Position=projectionMatrix*mv;
 gl_Position.z-=gl_Position.w*.00003;
}`;
// The edge shader needs three different gl_VertexID % 3 values per triangle.
// The labels are interchangeable. Prefer a permutation that reuses already
// labelled vertices, keeping the original triangle order, winding and attributes.
export function wireGeometry(THREE, geometry) {
  const triangles = geometry.index.array;
  const labels = new Int32Array(geometry.attributes.position.count * 3).fill(-1);
  const sources = new Uint32Array(labels.length);
  const indices = new Uint16Array(triangles.length);
  const next = [0, 1, 2];
  const orders = [
    [0, 1, 2],
    [0, 2, 1],
    [1, 0, 2],
    [1, 2, 0],
    [2, 0, 1],
    [2, 1, 0],
  ];
  for (let i = 0; i < triangles.length; i += 3) {
    let best,
      score = -1;
    for (const order of orders) {
      const reuse =
        Number(labels[triangles[i] * 3 + order[0]] >= 0) +
        Number(labels[triangles[i + 1] * 3 + order[1]] >= 0) +
        Number(labels[triangles[i + 2] * 3 + order[2]] >= 0);
      if (reuse > score) {
        best = order;
        score = reuse;
        if (reuse === 3) break;
      }
    }
    for (let j = 0; j < 3; j++) {
      const source = triangles[i + j],
        label = best[j];
      const key = source * 3 + label;
      if (labels[key] < 0) {
        // WebGL reserves 65535 for primitive restart. Preserve full detail on larger models.
        if (next[label] >= 65535) return geometry.toNonIndexed();
        labels[key] = next[label];
        sources[next[label]] = source;
        next[label] += 3;
      }
      indices[i + j] = labels[key];
    }
  }
  // Use Three's converter for the small set of unique rows so the packed
  // normals and positions retain the original quantised values.
  const rows = new THREE.BufferGeometry();
  for (const [name, attribute] of Object.entries(geometry.attributes))
    rows.setAttribute(name, attribute);
  rows.setIndex(new THREE.BufferAttribute(sources.subarray(0, Math.max(...next) - 2), 1));
  return rows.toNonIndexed().setIndex(new THREE.BufferAttribute(indices, 1));
}

export async function create(THREE) {
  // Next fingerprints the local model. It only loads on selection.
  const response = await fetch(new URL('./colin27.glb', import.meta.url));
  if (!response.ok) throw new Error('Brain surface unavailable');
  const model = await new GLTFLoader().parseAsync(await response.arrayBuffer(), '');
  const object = model.scene;
  const cortex = object.getObjectByName('Cortex');
  const paths = object.getObjectByName('Activity');
  const regions = object.getObjectByName('Regions');
  const fibres = object.getObjectByName('Fibres');
  const projection = object.getObjectByName('Projection');
  const uniforms = makeUniforms(THREE);
  const signals = createSignals(THREE);
  object.add(signals.points);
  Object.assign(uniforms, signals.uniforms);
  uniforms.uCircuit = { value: 0 };
  uniforms.uSpan = { value: 1 };
  uniforms.uQuiet = { value: new THREE.Vector2() };
  uniforms.uFocus = { value: new THREE.Vector2() };
  const hit = new THREE.Vector3();
  const parts = [cortex, paths, projection, regions, fibres];
  for (const material of new Set(parts.map((part) => part.material))) material.dispose();
  // Draw the far wall before the deep structures. Sharing the cortex buffer
  // keeps light mode legible without a second surface allocation.
  const lining = new THREE.Mesh(
    cortex.geometry,
    new THREE.MeshBasicMaterial({
      color: new THREE.Color(0.048, 0.059, 0.136),
      side: THREE.BackSide,
      transparent: true,
      depthWrite: false,
    })
  );
  lining.renderOrder = -3;
  object.add(lining);
  regions.material = new THREE.ShaderMaterial({
    vertexShader: regionVertex,
    fragmentShader: regionFragment,
    uniforms,
    transparent: true,
  });
  regions.renderOrder = -2;
  fibres.material = new THREE.ShaderMaterial({
    vertexShader: fibreVertex,
    fragmentShader: fibreFragment,
    uniforms,
    transparent: true,
    depthWrite: false,
    blending: THREE.AdditiveBlending,
  });
  fibres.renderOrder = -1;
  projection.material = new THREE.ShaderMaterial({
    vertexShader: projectionVertex,
    fragmentShader: strandFragment,
    uniforms,
    transparent: true,
    depthWrite: false,
    depthTest: false,
    blending: THREE.AdditiveBlending,
  });
  projection.renderOrder = 1;
  cortex.material = new THREE.ShaderMaterial({
    vertexShader: cortexVertex,
    fragmentShader: cortexFragment,
    uniforms,
    transparent: true,
    depthWrite: true,
  });
  paths.material = new THREE.ShaderMaterial({
    vertexShader: strandVertex,
    fragmentShader: strandFragment,
    uniforms,
    transparent: true,
    depthWrite: false,
  });
  const dust = new THREE.Points(
    new THREE.BufferGeometry(),
    new THREE.ShaderMaterial({
      vertexShader: dustVertex,
      fragmentShader: strandFragment,
      uniforms,
      transparent: true,
      depthWrite: false,
      blending: THREE.AdditiveBlending,
    })
  );
  for (const k of ['position', 'normal', 'color'])
    dust.geometry.setAttribute(k, cortex.geometry.attributes[k]);
  dust.renderOrder = 1;
  parts.push(dust, signals.points);
  object.add(dust);
  // Keep indexed points for the glints. One triangle stream per surface
  // gives the shader exact, antialiased edges without a second wire pass.
  for (const part of [cortex, regions]) {
    const indexed = part.geometry;
    part.geometry = wireGeometry(THREE, indexed);
    indexed.dispose();
  }
  lining.geometry = cortex.geometry;
  paths.renderOrder = 2;
  return {
    meta,
    retainWhileVisible: true,
    object,
    uniforms,
    update(frame, env) {
      applyFrame(uniforms, frame, env);
      const ratio = uniforms.uPixelRatio.value;
      uniforms.uSpan.value = env.viewH / (325 * ratio);
      signals.update(
        frame,
        ratio * Math.sqrt(Math.min(2.5, Math.max(0.38, uniforms.uSpan.value))),
        uniforms.uFade.value
      );
      uniforms.uCircuit.value = signals.points.visible
        ? Math.min(1, 0.4 + frame.phase * 40, (1 - frame.phase) * 5.2)
        : 0;
      const stress = frame.expression === 'stressed' ? frame.accent : 0;
      const sleep = frame.expression === 'tired' ? frame.accent : 0;
      uniforms.uQuiet.value.set(stress, sleep);
      const look = frame.attnStrength * (1 - frame.hush);
      if (env.hand?.presence && object.parent) {
        object.parent.localToWorld(hit.set(env.hand.x, env.hand.y, 0));
        const z = env.camera.position.z;
        uniforms.uFocus.value.set(hit.x, hit.y).multiplyScalar(z / (z - hit.z));
      }
      const turn = Math.sin(frame.spin * 1.43 - 0.52);
      const love = frame.heart;
      const strength = frame.accent;
      const second = frame.variant;
      const phase = frame.phase;
      const rise = Math.sin(Math.PI * phase);
      const pitch = 0.013 + 0.105 * Math.sin(frame.spin * 1.62 - 0.46) - frame.attnY * look * 0.28;
      const yaw = -0.32 - 0.33 * turn + frame.attnX * look * 0.48;
      const tilt = -0.029 + 0.055 * Math.sin(frame.spin * 2.1);
      let bow = 0,
        aim = 0,
        roll = 0;
      switch (frame.expression) {
        case 'sad':
          bow = second ? 0.17 : 0.085;
          roll = second ? -0.17 : -0.24;
          aim = 0.12;
          break;
        case 'angry':
          aim = second ? -0.49 : -0.28;
          bow = 0.28;
          roll = -0.08;
          break;
        case 'laugh':
          roll = 0.1 * rise;
          bow = 0.09 * Math.sin(phase * Math.PI * (second ? 8 : 6));
          break;
        case 'surprise':
          aim = second ? -0.22 : 0.23;
          roll = 0.13 * rise;
          bow = -0.12;
          break;
        case 'tired':
          roll = -0.23 - 0.05 * rise;
          bow = 0.15;
          aim = second ? 0.23 : -0.12;
          break;
        case 'stressed':
          roll = -0.08;
          aim = 0.105 * Math.sin(phase * Math.PI * (second ? 5 : 3));
          break;
        case 'energized':
          aim = second ? 0.21 : -0.31;
          bow = 0.25 * rise;
          roll = 0.1;
          break;
      }
      const nod = frame.speak * 0.04 + frame.hear * 0.08;
      const weight = env.reduced ? 0.52 : 1;
      object.rotation.set(
        pitch + weight * (strength * bow + love * (second ? 0.32 : 0.48) - nod),
        yaw + weight * (strength * aim + (-1.54 - yaw) * love * (second ? 0.64 : 0.86)),
        tilt + weight * (strength * roll + love * 0.092 * rise)
      );
      object.position.y =
        weight * (0.084 * frame.lift + 0.044 * frame.breath + 0.018 * frame.pulse);
      object.scale.setScalar(
        1.485 * (1 + weight * (0.019 * frame.breath + 0.013 * frame.pulse + 0.009 * frame.speak))
      );
      lining.visible = !env.dark;
      lining.material.opacity = uniforms.uFade.value;
      paths.material.blending = env.dark ? THREE.AdditiveBlending : THREE.NormalBlending;
    },
    dispose() {
      lining.material.dispose();
      for (const part of parts) {
        part.geometry.dispose();
        part.material.dispose();
      }
    },
  };
}
