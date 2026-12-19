import { applyFrame, makeUniforms, rng } from './common.js';

export const meta = {
  id: 'brie',
  name: 'Brie',
  heart: 'morph',
  grounded: true,
  can: {
    breath: 'white bib rises and falls',
    attention: 'follows the hand, leans into a stroke',
    tension: 'ears draw back',
    speech: 'jaw opens on voice',
    thinking: 'tilts to one side',
    reach: 'nose lifts',
    droop: 'the chin lowers',
    squash: false,
    hush: 'wag settles',
    gaze: 'eyes lead the head',
    mouth: 'articulated jaw and tongue',
  },
};

// The coat is bound to the rest surface. Each vertex keeps the same material
// coordinates as the head turns, the ribcage expands and the wrists flex.
const vertexShader = /* glsl */ `
  uniform float smile;
  uniform vec3 oral;
  uniform mat4 joints[JOINTS];
  uniform vec2 follow;
  attribute vec2 coat;
  attribute vec4 piece;
  attribute vec2 influence;
  varying vec3 N,paint;
  varying vec2 xy,grain,fibre;
  flat varying float kind;
  varying float soft, blend;
  // Contact shadows follow the actual pose, including the hovering wrist.
  float contact(vec3 q, int slot, vec3 center, float range) {
    vec3 d=q-(joints[slot]*vec4(center,1.)).xyz;
    return 1.-smoothstep(.23,1.,dot(d,d)/(range*range));
  }
  float occlusion(vec3 q,float type){
    if(type==4. || type==0. || type==13.){
      float head=contact(q,3,vec3(0.,-.16,.18),.774);
      float leg=max(contact(q,9,vec3(0.,-.24,.06),.461),
                    contact(q,13,vec3(0.,-.24,.06),.461));
      float paw=max(contact(q,17,vec3(0.,-.69,.075),.413),
                    contact(q,18,vec3(0.,-.69,.075),.413));
      float shade=.193*head+.244*max(leg,paw);
      if(type==0. || type==13.)shade+=.315*contact(q,2,vec3(0.,-.41,.05),.743)+.073;
      return 1.-min(.47,shade);
    }
    if(type==10.)return 1.-.27*contact(q,3,vec3(0.,-.072,.28),.659);
    if(type==12.)return 1.-.23*contact(q,3,vec3(0.,-.136,.16),.693);
    return 1.;
  }
  void main() {
    mat4 pose = joints[int(piece.x)];
    if(influence.y>0.) pose+=(joints[int(influence.x)]-pose)*(influence.y/255.);
    mat4 view=modelViewMatrix*pose;
    vec3 p=position;
    // The lip, cheek and jaw share the same boundary in head coordinates.
    float u=p.x/.113;
    float span=max(0.,1.-u*u);
    float parting=pow(span,.83);
    float lift=smile*u*u*exp(-1.51*u*u);
    if(piece.y==6.){
      p.y+=(coat.x+lift)/oral.x;
      p.y-=piece.w*parting*coat.x;
      p.z-=oral.x*piece.w*parting*(.022+.237*(1.-piece.w));
    } else if(piece.y==8.){
      float hinge=(1.-parting)*(1.-smoothstep(.02,.176,-p.y));
      p.y+=.116*oral.x*hinge+lift-oral.x*parting*p.y*(1.-smoothstep(.01,.084,abs(p.y)));
      p.z+=.022*oral.x*hinge;
    } else if(piece.y==9.) {
      p.y+=lift;
    }
    if(piece.y==5.) {
      // Sweep a tapered, grooved tongue forward over the lower lip.
      // The base stays in the mouth while the tip curls up for a lick.
      float t=coat.y;
      float curl=oral.z*t*sqrt(t);
      float reach=smoothstep(.03,.49,max(oral.y,oral.z));
      float roll=sin(3.14159*oral.z);
      p.x*=(1.035-.186*oral.z)*(1.-.362*roll);
      p.x+=.044*curl;
      // Every ring advances along the tongue, even when it turns edge-on.
      // Keep thickness across the sweep so the two surfaces never fold through each other.
      p.y=1.16*p.z-.232*t*(.5+.5*t)+.372*curl;
      p.y+=.128*p.x*oral.z-.014*sin(3.14*t)*oral.z;
      p.y-=.005*exp(-17500.*p.x*p.x)*sin(3.14*t);
      // The resting tip sits behind the back of the mouth.
      p.z=mix(-.066+.032*t,(.158+.021*oral.z)*t*(1.83-.83*t),reach);
    }
    if(piece.w>0. && (piece.y==0. || piece.y==4. || piece.y==10.)){
      p.xy+=piece.w*piece.w*follow*(piece.y==10.?1.:.31);
    }
    vec3 q=(pose*vec4(p,1.)).xyz;
    soft=occlusion(q,piece.y);
    blend=1.;
    if(piece.y==12.){
      // Feather the roots of the forelegs into the breast as they tuck in.
      // When a paw comes forward it recovers its full silhouette.
      vec3 d=q-(joints[2]*vec4(0.,-.132,0.,1.)).xyz;
      float r=length(d/vec3(.673,.932,.617));
      blend=mix(1.,smoothstep(.993,1.204,r),smoothstep(-.602,-.376,p.y));
      soft*=.848+.152*smoothstep(.98,1.38,r);
    }
    if(piece.y==3.)blend=smoothstep(.066,.32,-view[1].z);
    if(piece.y==9. || piece.y==8.)blend=position.z;
    N=mat3(view)*normal;
    xy=p.xy;kind=piece.y;fibre=piece.zw;grain=coat;
    paint=vec3(.79,.402,.423);
    gl_Position=projectionMatrix*view*vec4(p,1.);
  }
`;
const fragmentShader = /* glsl */ `
  varying float soft, blend;
  varying vec3 N,paint;
  varying vec2 xy,grain,fibre;
  flat varying float kind;
  uniform float uFade,uDark,warmth,lid;
  uniform vec2 paws,look,glance;
  uniform vec3 oral;
  uniform sampler2D coatMap;
  vec4 coatAt(vec2 uv){
    return texture2D(coatMap,vec2(uv.x/1190.,1.-uv.y/1322.));
  }
  float spot(vec2 p, vec2 c, float r) {
    return 1.-smoothstep(.54*r,r,length(p-c));
  }
  vec3 cornea(vec3 n) {
    // The eyelid margins travel over a wet eye. Keep the reflection
    // tied to the light as the iris leads the head.
    float side=sign(grain.x-610.);
    vec2 center=side<0.?vec2(519.,271.):vec2(705.,277.);
    vec2 v=(grain-center)/vec2(26.,22.);
    float edge=length(v);
    float arch=sqrt(max(0.,1.-v.x*v.x));
    float line=.245+side*.13*v.x-.21*v.x*v.x;
    float top=mix(line,-1.02*arch,lid);
    float low=mix(line,.93*arch,lid);
    vec2 d=grain-vec2(look.x,-look.y)*vec2(12.,8.)*(1.-smoothstep(.45,1.,edge));
    // Turn the iris inside the fixed lid. The far eye shows a smaller
    // crescent as the muzzle turns away. The direct gaze stays unchanged.
    float amt=length(glance);
    vec2 offset=vec2(.44,-.453)*glance;
    float nearEye=side*glance.x;
    offset.x*=.945+.081*nearEye;
    offset.x-=.069*side*glance.y;
    offset.y*=1.+.12*side;
    vec2 irisUV=(v-offset)*vec2(1.022,.957);
    float radius=length(irisUV);
    float inside=(1.-smoothstep(.785,.986,edge))*smoothstep(0.,.53,amt);
    // The reflection of the sky barely moves across the curved tear film.
    // Let the dark iris roll further than its catchlight.
    vec2 pupilUV = v-offset*vec2(.655,.37);
    d=mix(d,center+vec2(22.,19.5)*pupilUV,inside);
    // Keep the fur mip level as the pupil crosses an eyelid boundary.
    vec2 texel=vec2(1./1190.,-1./1322.);
    vec2 dx=dFdx(grain)*texel,dy=dFdy(grain)*texel;
    vec3 iris=textureGrad(coatMap,vec2(0.,1.)+d*texel,dx,dy).rgb;
    // A warm, translucent sclera sits in the shadow of the lower rim.
    float rim=smoothstep(.918,1.003,radius);
    float shade=smoothstep(.02,.37,min(v.y-top,low-v.y));
    vec3 white=mix(vec3(.41,.29,.275),vec3(.863,.849,.872),.22+.78*shade);
    white*=.78+.22*smoothstep(.945,1.21,radius);
    white*=1.+.31*min(nearEye,0.);
    float limb=smoothstep(.748,.94,radius)*(1.-rim);
    iris=mix(iris,vec3(.066,.046,.043),inside*limb*.91);
    iris=mix(iris,white,inside*rim);
    vec2 skin=grain;
    float y=-1.53;
    skin.y=center.y+22.*(y+.185*(v.y-line));
    vec3 cover=textureGrad(coatMap,vec2(0.,1.)+skin*texel,dx,dy).rgb;
    cover*=.42+.58*smoothstep(.01,.24,abs(v.y-line));
    float shine=spot(v,vec2(-.19,.03)-.35*n.xy,.155);
    iris+=shine*vec3(.16,.19,.21)*(1.-.79*inside);
    float closed=(1.-smoothstep(1.03,1.4,edge))*(1.-smoothstep(.89,.998,lid));
    float pupil=smoothstep(-.08,.06,min(v.y-top,low-v.y))*smoothstep(.045,.2,lid);
    return mix(iris,cover,closed*(1.-pupil));
  }
  void main(){
    vec3 n=normalize(N);
    vec3 light=normalize(vec3(-.43,.62,.83));
    float key=dot(n,light);
    float edge=pow(1.-clamp(abs(n.z),0.,1.),3.);
    vec3 col=paint;
    float coverage=1.;
    if(kind==0. || kind==4. || kind>=8. || kind==1. || kind==2.) {
      vec4 map=coatAt(grain);
      col=map.rgb;
      coverage=map.a;
      if(kind==12.) coverage*=blend;
      if(kind==8. || kind==9.) {
        // The chin turns away from the front parting. Continue the shorter
        // auburn and cream curls along its depth instead of stretching them.
        float side=1.-smoothstep(.283,.531,blend);
        float bib=smoothstep(347.,462.,grain.y);
        float row=grain.y+295.;
        float across=sign(grain.x-612.)*(83.-147.*(blend-.34)+.26*(abs(grain.x-612.)-149.));
        vec3 inner=coatAt(vec2(614.+across,row)).rgb;
        col=mix(col,inner,side*bib);
      }
      if(kind==1.) col=cornea(n);
      if(kind==2.) col+=vec3(.042,.046,.051)*pow(max(0.,dot(n,normalize(vec3(-.18,.33,.9)))),21.);
      if(kind==12.){
        float sole=1.-smoothstep(-.854,-.824,xy.y);
        vec3 wool=coatAt(vec2(638.+xy.x*410.,699.+(fibre.x-.161)*478.)).rgb;
        col=mix(col,wool,sole*.94);
      }
      if(kind==4.)col*=.998-.174*smoothstep(.61,.957,-xy.y);
      col*=soft;
      float sheen=smoothstep(.36,.95,col.r);
      col*=.846+.181*key+.056*max(n.z,0.);
      col+=vec3(.038,.033,.027)*edge*sheen;
      if(kind==4.) {
        vec2 q=(xy-vec2(.007,.015))/.211;
        q.y-=.71*sqrt(abs(q.x));
        col=mix(col,vec3(.99,.554,.552)*(.54+.62*col.g),warmth*.66*(1.-smoothstep(.25,1.,length(q))));
      }
      if(kind==8. || kind==9.){
        float rim=1.-smoothstep(0.,.044,abs(xy.y+(kind==9.?.337:0.)));
        col*=1.-rim*(1.-smoothstep(.055,.133,abs(xy.x)))*(.07+.39*oral.x);
      }
      if(fibre.y>=0.){
        coverage*=(1.-abs(fibre.x)*.83)*(.61-.43*fibre.y);
        coverage*=1.-.85*smoothstep(.95,4.,fwidth(fibre.x));
      }
      if(coverage<.038)discard;
    } else if(kind==3.) {
      coverage=blend;
      if(coverage<.035)discard;
      float pad=coatAt(grain).g;
      col=vec3(.26,.177,.143)*(.758+.37*key+.79*(pad-.66));
      col+=vec3(.096,.078,.065)*pow(max(0.,key),3.);
    } else if(kind==5.) {
      float t=grain.y;
      float groove=exp(-92.*grain.x*grain.x)*sin(3.14*t);
      float light=smoothstep(.18,.88,t);
      col=paint*(.28+.635*light+.094*key-.103*groove-.129*abs(grain.x));
      col=mix(vec3(.112,.039,.046),col,smoothstep(.145,.66,t));
      col+=vec3(.048,.041,.042)*spot(grain,vec2(-.48,.77),.155)*light;
      col+=vec3(.16,.13,.12)*pow(max(0.,dot(n,normalize(vec3(-.39,-.29,.87)))),12.)*light;
      col+=vec3(.095,.061,.054)*light*light;
    } else if(kind==6.) {
      float x=abs(fibre.x),t=fibre.y;
      float light=sin(t*3.14159)*(1.-x*x);
      col=mix(vec3(.038,.021,.018),vec3(.148,.049,.045),light);
      col+=vec3(.079,.047,.035)*smoothstep(.71,.98,t);
      // The moustache casts a short shadow into the mouth. The lower edge
      // is occluded by the chin as the jaw closes.
      vec3 fur=coatAt(vec2(611.+xy.x*500.,445.+(t-.5)*9.)).rgb;
      float edge=.074+.012*sin(161.*xy.x);
      float inside=min(t,1.-t)*oral.x;
      float mask=smoothstep(0.,edge,inside)*(1.-smoothstep(.64,1.,x));
      col=mix(fur*.591,col,mask*smoothstep(.045,.207,oral.x));
    }
    else {

      vec2 l=(xy-vec2(-.253,-.22))*vec2(5.1,2.);
      vec2 r=(xy-vec2(.273,-.22))*vec2(5.1,2.);
      float contact=max((1.-paws.x)*exp(-dot(l,l)),(1.-paws.y)*exp(-dot(r,r)));
      vec2 hind=vec2((abs(xy.x+.019)-.349)*5.6,(xy.y-.11)*2.6);
      contact=max(contact,.74*exp(-dot(hind,hind)));
      float shadow = max(0.,1.-dot(xy,xy));
      gl_FragColor=vec4(.043,.024,.021,uFade*(.259+uDark*.327)*(.81*shadow*shadow+.65*contact));
      return;
    }
    gl_FragColor=vec4(col,uFade*coverage);
  }
`;

function sculpt(THREE) {
  const { abs, min, max, sin, cos, exp, PI } = Math;
  const rig = [],
    root = new THREE.Object3D(),
    random = rng(831);
  const clamp = (x) => min(1, max(0, x));
  const ease = (x) => clamp(x) ** 2 * (3 - 2 * clamp(x));
  const part = (name, parent, x = 0, y = 0, z = 0) => {
    const joint = new THREE.Object3D();
    joint.name = name;
    joint.position.set(x, y, z);
    parent.add(joint);
    joint.slot = rig.length;
    rig.push(joint);
    return joint;
  };
  const shadow = part('Contact', root, 0, -1.352, -0.1);
  shadow.scale.y = 0.178;
  const pup = part('Brie', root);
  const torso = part('Chest', pup, 0.02, -0.296, -0.15);
  const head = part('Head', pup, 0.025, 0.611, 0.126);
  head.scale.setScalar(1.093);
  const tail = part('Tail', pup, -0.56, -0.932, -0.44);
  const jaw = part('Jaw', head, 0, -0.337);
  const mouth = part('Mouth', head, 0, -0.337);
  const tongue = part('Tongue', head);
  const sides = [-1, 1].map((s) => ({
    s,
    ear: part('Ear', head, s * 0.346, 0.163, 0.131),
    leg: part('Foreleg', pup, 0.02 + s * 0.242, -0.422, 0.189),
    eye: part('Eye', head, s * 0.185, 0, 0.423),
    brow: part('Brow', head, 0.227 * s, 0.098, 0.4),
  }));
  const nose = part('Nose', head, 0.012, -0.236, 0.617);
  // Give Three the fixed centers. Its final matrix update applies the pivot
  // after the rotation has been blended, keeping the wrist attached on Stop.
  for (const joint of [nose, ...sides.flatMap(({ eye, brow }) => [eye, brow])]) {
    joint.pivot = joint.position.clone();
    joint.position.set(0, 0, 0);
  }
  const flex = (name, parent, pivot) => {
    const joint = part(name, parent);
    joint.pivot = new THREE.Vector3(...pivot);
    parent.flex = joint;
    return (x, y, z) => joint.rotation.set(x, y, z);
  };
  for (const side of sides) side.bend = flex('Wrist', side.leg, [0, -0.465, 0.071]);
  const plume = flex('TailTip', tail, [-0.314, 0.111, 0]);
  for (const side of sides) {
    side.hip = 0.335 * side.s - 0.018;
    side.haunch = part('Haunch', pup);
    side.haunch.pivot = new THREE.Vector3(side.hip, -0.867, -0.296);
  }

  // Cross sections describe the bone, muscle and outer volume of each part.
  // Use a closed ring for each section so a tilted head still has depth.
  // Reserve directly in the GPU upload format. This avoids building and
  // copying several large arrays of boxed numbers on the first frame.
  const stride = 12;
  let count = 0,
    cursor = 0;
  let vertices = new Float32Array(stride * 104448);
  let weights = new Uint8Array(2 * 104448);
  let indices = new Uint32Array(3 * 131072);
  function grow(array) {
    const larger = new array.constructor(array.length * 2);
    larger.set(array);
    return larger;
  }
  function vertex(
    bone,
    type,
    x,
    y,
    z,
    nx,
    ny,
    nz,
    u,
    v,
    flank = 0,
    tip = -1,
    other = null,
    weight = 0
  ) {
    if (count * stride === vertices.length) {
      vertices = grow(vertices);
      weights = grow(weights);
    }
    let i = count * stride;
    vertices[i++] = x;
    vertices[i++] = y;
    vertices[i++] = z;
    vertices[i++] = nx;
    vertices[i++] = ny;
    vertices[i++] = nz;
    vertices[i++] = bone.slot;
    vertices[i++] = type;
    vertices[i++] = flank;
    vertices[i++] = tip;
    vertices[i++] = u;
    vertices[i] = v;
    weights[count * 2] = other?.slot ?? 0;
    weights[count * 2 + 1] = Math.round(255 * clamp(weight));
    count++;
  }
  function quad(a, b, c, d) {
    if (cursor + 6 > indices.length) indices = grow(indices);
    indices[cursor++] = a;
    indices[cursor++] = b;
    indices[cursor++] = c;
    indices[cursor++] = b;
    indices[cursor++] = d;
    indices[cursor++] = c;
  }
  function grid(cols, rows, point, wrap = true) {
    const width = cols + (wrap ? 0 : 1);
    for (let j = 0; j <= rows; j++) {
      const start = count;
      for (let i = 0; i < width; i++) {
        const a = (i / cols) * 2 * PI;
        point(j / rows, sin(a), cos(a), i / cols, j);
        if (j < rows && i < cols) {
          const k = start + i,
            l = start + ((i + 1) % width);
          quad(k, k + width, l, l + width);
        }
      }
    }
  }
  // Cardinal splines keep adjacent rings tangent at the brow, chest, and hocks.
  function loft(profile, cols, steps, point) {
    const last = profile.length - 1,
      ring = [];
    grid(cols, last * steps, (t, x, z, u, j) => {
      if (u === 0) {
        const i = min(last - 1, Math.floor(j / steps)),
          f = j / steps - i;
        for (let k = 0; k < profile[0].length; k++) {
          const a = profile[max(0, i - 1)][k],
            b = profile[i][k],
            c = profile[i + 1][k],
            d = profile[min(last, i + 2)][k];
          ring[k] =
            b + 0.5 * f * (c - a + f * (2 * a - 5 * b + 4 * c - d + f * (3 * (b - c) + d - a)));
        }
      }
      point(ring, x, z, t);
    });
  }
  const seam = (x) =>
    0.008 * exp(-1530 * (x - 0.01) ** 2) - 0.008 * exp(-410 * (abs(x) - 0.061) ** 2);
  const snout = (x) => 0.582 - 0.92 * x * x;
  // Cranium and cheek sections in coat texels. The muzzle has its own forward
  // volume. A smooth recess holds each eye below the upper brow.
  const crown = [
    [8, 601, 6, 0.03, 0.06],
    [19, 606, 62, 0.032, 0.19],
    [44, 600, 120, 0.046, 0.247],
    [78, 597, 174, 0.046, 0.303],
    [120, 600, 211, 0.038, 0.37],
    [174, 604, 238, 0.025, 0.423],
    [230, 608, 246, 0.018, 0.437],
    [276, 610, 242, 0.01, 0.44],
    [329, 611, 224, 0.008, 0.438],
    [375, 612, 203, 0.003, 0.431],
    [410, 613, 186, 0.002, 0.41],
    [445, 613, 167, 0, 0.373],
  ];
  const chin = [
    [445, 613, 167, 0, 0.373],
    [470, 612, 145, 0.03, 0.347],
    [500, 613, 110, 0.042, 0.332],
    [520, 612, 72, 0.061, 0.274],
    [533, 612, 32, 0.089, 0.19],
    [537, 612, 3, 0.118, 0.073],
  ];
  function face(lower) {
    loft(lower ? chin : crown, 208, 6, ([v, c, r, mid, depth], x, z) => {
      const u = c + x * r,
        px = (u - 611) * 0.002;
      const rim = seam(px);
      let py = (445 - v) * 0.002 + rim * ease((v - 377) / 68);
      let pz = mid + z * depth;
      const bone = lower ? jaw : head;
      let type = lower ? 8 : 9;
      if (z > 0) {
        const noseU = (u - 618) / 36,
          noseV = (v - 393) / 31;
        const bridge = exp(-((px - 0.011) ** 2 * 23 + (v - 392) ** 2 * 0.000115));
        const cheeks = exp(-((abs(px) - 0.098) ** 2 * 31 + (v - 405) ** 2 * 0.000087));
        const brow = exp(-((abs(px) - 0.207) ** 2 * 43 + (v - 214) ** 2 * 0.00034));
        const side = u < 610 ? -1 : 1;
        const dx = (u - (side < 0 ? 519 : 705)) / 26,
          dy = (v - (side < 0 ? 271 : 277)) / 22;
        const radius = dx * dx + dy * dy;
        pz += 0.045 * brow - 0.056 * exp(-radius * 0.22) + 0.041 * exp(-radius * 1.04);
        pz +=
          0.093 * bridge + 0.112 * cheeks + 0.051 * exp(-0.86 * (noseU * noseU + noseV * noseV));
        const reach =
          ease((v - 370) / 75) * ease(z / 0.68) * (1 - 0.68 * ease((abs(px) - 0.139) / 0.154));
        pz += (snout(px) - pz) * reach * (lower ? 1 - ease((v - 445) / 108) : 1);
        if (radius < 3.6) type = 1;
        if (noseU * noseU + noseV * noseV < 1.76) type = 2;
      }
      // Anchor the wet nose and brows to the same skin as the cheeks.
      const side = sides[u < 610 ? 0 : 1];
      const nasal = type === 2;
      const socket = type === 1;
      const anchor = nasal ? nose : socket ? side.eye : side.brow;
      const w = nasal
        ? 0.91
        : socket
          ? 0.42
          : z > 0 && v < 250
            ? 0.28 * exp(-((abs(px) - 0.207) ** 2 * 44 + (v - 214) ** 2 * 0.00047))
            : 0;
      vertex(
        bone,
        type,
        px,
        py - (lower ? 0 : 0.337),
        pz,
        x,
        (250 - v) / 320,
        z,
        u,
        v,
        pz,
        -1,
        anchor,
        w
      );
    });
  }
  face(false);
  face(true);
  grid(
    24,
    8,
    (t, x, z, u) => {
      const px = 0.004 + 0.334 * sin(((u - 0.5) * 24 * 2 * PI) / 208),
        h = px / 0.113;
      vertex(
        mouth,
        6,
        px,
        -0.116 * max(0, 1 - h * h) ** 0.83 * t,
        snout(px),
        h,
        0,
        1,
        seam(px),
        0,
        h,
        t
      );
    },
    false
  );
  grid(32, 16, (t, x, z) => {
    const v = cos(t * PI),
      a = sin(t * PI);
    vertex(
      tongue,
      5,
      0.067 * x * a,
      0.102 * v,
      0.023 * z * a,
      x * a,
      v,
      z * a,
      x * a,
      0.5 - 0.5 * v
    );
  });
  // Broad rib cage under a loose bib. Width and depth vary separately so the
  // neck can meet the head in a bow while the sternum follows each breath.
  loft(
    [
      [0.74, 0.085, 0.04, 425],
      [0.63, 0.423, 0.392, 482],
      [0.467, 0.526, 0.531, 529],
      [0.287, 0.597, 0.566, 584],
      [0.068, 0.634, 0.577, 662],
      [-0.101, 0.654, 0.587, 721],
      [-0.334, 0.638, 0.562, 813],
      [-0.528, 0.56, 0.479, 887],
      [-0.733, 0.488, 0.41, 961],
      [-0.856, 0.409, 0.315, 1005],
      [-0.97, 0.093, 0.083, 1051],
    ],
    72,
    4,
    ([y, r, d, v], x, z, t) => {
      const px = x * r;
      vertex(
        torso,
        4,
        px,
        y,
        d * z,
        x,
        0.68 - 1.42 * t,
        z,
        612 + px * (428 - 98 * ease((-y - 0.211) / 0.51)),
        v
      );
    }
  );
  for (const { s, ear, leg, haunch, hip } of sides) {
    // Dropped ears hinge at their roots. Their inner edge disappears below
    // the longer curls of the temple as the head tips to either side.
    loft(
      [
        [0.056, 0.031, 0.027],
        [0.013, 0.1, 0.089],
        [-0.096, 0.145, 0.151],
        [-0.196, 0.158, 0.189],
        [-0.326, 0.173, 0.194],
        [-0.437, 0.161, 0.18],
        [-0.53, 0.13, 0.147],
        [-0.594, 0.088, 0.103],
        [-0.629, 0.016, 0.039],
      ],
      44,
      4,
      ([y, r, d], x, z, t) => {
        const lateral = 0.039 + 0.092 * sin(t * 2.72) + 0.008 * sin(y * 28);
        const u = 353 - s * x * min(65, r * 399);
        vertex(
          ear,
          10,
          s * lateral + x * r,
          y,
          d * z - 0.004,
          x,
          0.69 - 1.3 * t,
          z,
          s < 0 ? u : 1190 - u,
          255 + t * 224 + (s > 0 ? 4 : 0)
        );
      }
    );

    // One contour continues from shoulder into a soft toe box. Wrist weights
    // go to one above the pads so the entire sole rolls with its supporting leg.
    loft(
      [
        [0.213, 0.04, 0.038, 0.012, 695],
        [0.146, 0.158, 0.158, 0.021, 744],
        [0.026, 0.206, 0.204, 0.021, 788],
        [-0.158, 0.208, 0.217, 0.026, 868],
        [-0.342, 0.191, 0.205, 0.049, 961],
        [-0.501, 0.173, 0.193, 0.068, 1111],
        [-0.624, 0.174, 0.198, 0.083, 1175],
        [-0.702, 0.201, 0.223, 0.125, 1221],
        [-0.772, 0.203, 0.236, 0.131, 1262],
        [-0.83, 0.174, 0.207, 0.127, 1281],
        [-0.855, 0.126, 0.168, 0.119, 1290],
        [-0.855, 0.011, 0.015, 0.11, 1297],
      ],
      52,
      4,
      ([y, r, d, h, v], x, z, t) => {
        const toe = ease((-y - 0.616) / 0.188);
        const wrinkle = toe * (0.009 * cos(4 * PI * x) + 0.003 * cos(8 * PI * x));
        const px = x * r + s * 0.026 * (1 - t);
        vertex(
          leg,
          12,
          px,
          y + toe * (0.042 * x * x + 0.43 * wrinkle) * max(0, z),
          h + z * (d - wrinkle) - 0.062 * ease((y + 0.554) / 0.476),
          x,
          0.71 - 1.35 * t,
          z,
          (s < 0 ? 462 : 744) + x * r * 395,
          v + z * 12,
          h + z * d,
          -1,
          leg.flex,
          ease((-y - 0.301) / 0.352)
        );
      }
    );
    const pad = (a, b, rx, rz) => {
      grid(30, 13, (t, x, z) => {
        const f = sin(PI * t),
          y = cos(PI * t);
        vertex(
          leg,
          3,
          a + x * rx * f * (1 - 0.285 * z) - a * z * 0.087,
          -0.846 + y * 0.023,
          b + z * rz * f - (a === 0 ? f * 0.019 * exp(-17 * x * x) : 0),
          x * f,
          y,
          z * f,
          546 + x * f * 28,
          367 + z * f * 36,
          0,
          -1,
          leg.flex,
          1
        );
      });
    };
    pad(0, 0.098, 0.079, 0.066);
    for (const a of [-1.5, -0.5, 0.5, 1.5]) pad(a * 0.066, 0.223 - 0.018 * a * a, 0.026, 0.035);

    // Foot and haunch share one surface. Only the thigh turns with the hips.
    loft(
      [
        [-0.39, 0.042, 0.08, -0.275, 780],
        [-0.509, 0.188, 0.255, -0.31, 854],
        [-0.696, 0.378, 0.338, -0.28, 924],
        [-0.869, 0.356, 0.377, -0.267, 1011],
        [-1.01, 0.254, 0.308, -0.224, 1095],
        [-1.135, 0.181, 0.231, -0.116, 1156],
        [-1.221, 0.186, 0.251, -0.045, 1208],
        [-1.321, 0.186, 0.202, -0.036, 1249],
        [-1.352, 0.123, 0.154, -0.038, 1260],
        [-1.352, 0.025, 0.026, -0.04, 1266],
      ],
      48,
      4,
      ([y, r, d, h, v], x, z, t) => {
        const heel = ease((-y - 0.794) / 0.385);
        const px = hip + x * r + 0.008 * s * heel - 0.035 * s * (1 - heel);
        const inner = 0.5 + 0.5 * s * x;
        const u = 544 - 156 * inner;
        vertex(
          pup,
          0,
          px,
          y,
          h + z * d,
          x,
          0.71 - 1.43 * t,
          z,
          s < 0 ? u : 1208 - u,
          v + 31 * heel,
          0,
          -1,
          haunch,
          ease((y + 1.205) / 0.574)
        );
      }
    );
  }
  grid(40, 52, (t, x, z) => {
    const a = 1.75 * t,
      r = 0.139 * sin(t * PI) ** 0.54,
      d = 0.5 + r * x;
    const px = -d * sin(a),
      y = 0.49 - d * cos(a);
    vertex(
      tail,
      13,
      px,
      y,
      z * r,
      -x * sin(a),
      -x * cos(a),
      z,
      473 + x * 66,
      855 + 439 * t,
      0,
      -1,
      tail.flex,
      ease((-px + 0.9 * y - 0.236) / 0.34)
    );
  });
  grid(48, 1, (t, x, z) => vertex(shadow, 7, t * x, t * z, 0, 0, 0, 1, 0, 0));

  // Lift small groups of filaments off the coat. They inherit both joint
  // weights from the root. Only the ends drift behind faster movements.
  const base = count;
  for (let i = 0; i < base; i++) {
    const k = i * stride;
    const type = vertices[k + 7];
    if (type !== 0 && type !== 4 && type < 8) continue;
    const j = rig[vertices[k + 6]],
      x = vertices[k],
      y = vertices[k + 1],
      z = vertices[k + 2];
    const nx = vertices[k + 3],
      ny = vertices[k + 4],
      nz = vertices[k + 5];
    const u = vertices[k + 10],
      v = vertices[k + 11];
    const headCoat = type === 9 || type === 8;
    const front = type === 12;
    const sole = (front && y < -0.77) || (type === 0 && y < -1.269);
    const lip = headCoat && abs(x) < 0.212 && v > 381 && v < 487;
    const fringe =
      (type === 4 && (v > 815 || v < 660)) || (type === 9 && v < 348 && abs(x) > 0.345);
    const orbital = headCoat && abs(v - 274) < 60 && abs(abs(u - 610) - 93) < 66;
    if (sole || lip || orbital || nz < -0.46) continue;
    const contour = clamp((0.79 - abs(nz)) * 1.51 + max(0, abs(ny) - 0.39) * 0.76);
    const curl = sin(u * 0.071 + sin(v * 0.11) * 0.85) + 0.68 * cos(v * 0.128 - 0.012 * u);
    const volume = (headCoat ? 0.007 : 0.011) * curl * contour;
    vertices[k] += volume * nx;
    vertices[k + 1] += volume * ny;
    vertices[k + 2] += volume * nz;
    if (random() > (fringe ? 0.53 : headCoat ? 0.105 : 0.224) * (0.31 + contour) * 1.45) continue;
    const drop = type === 13 ? 0.43 : type === 9 && v < 224 ? 0.22 : -0.66;
    const flow = headCoat ? Math.sign(x) * 0.55 : 0.346 * curl;
    const factor =
      (headCoat ? 0.038 : type === 10 ? 0.064 : 0.06) *
      (0.57 + 0.74 * random()) *
      (type === 13 ? 1.11 : fringe ? 1.62 : 1);
    const side = nx < 0 ? -1 : 1;
    const dx = flow * 0.67 + 0.31 * nx,
      dy = drop + 0.36 * ny;
    const width = 0.003 + 0.0046 * random();
    const seed = random() * PI * 2;
    const w = weights[2 * i + 1] / 255,
      other = rig[weights[2 * i]];
    const start = count;
    for (let n = 0; n <= 4; n++) {
      const t = n * 0.25;
      const lift = factor * (-0.065 + 0.295 * sin(t * 2.52) + 0.178 * t);
      const wave = factor * 0.154 * (sin(5.7 * t + seed) - sin(seed));
      const s = width * (1 - t * t);
      for (const a of [-1, 1]) {
        const bend = wave + a * s;
        vertex(
          j,
          type,
          x + factor * dx * t + lift * nx - bend * dy,
          y + factor * dy * t + lift * ny + bend * dx,
          z + lift * nz + factor * t * 0.099 + a * s * side * nz,
          nx,
          ny,
          nz,
          u + factor * dx * t * 136 + a * 1.8,
          v - factor * dy * t * 142,
          a,
          t,
          other,
          w
        );
      }
      if (n < 4) {
        const a = start + 2 * n;
        quad(a, a + 2, a + 1, a + 3);
      }
    }
  }
  const geometry = new THREE.BufferGeometry();
  const stream = new THREE.InterleavedBuffer(vertices.subarray(0, count * stride), stride);
  for (const [name, size, offset] of [
    ['position', 3, 0],
    ['normal', 3, 3],
    ['piece', 4, 6],
    ['coat', 2, 10],
  ]) {
    geometry.setAttribute(name, new THREE.InterleavedBufferAttribute(stream, size, offset));
  }
  geometry.setAttribute('influence', new THREE.BufferAttribute(weights.subarray(0, count * 2), 2));
  geometry.setIndex(new THREE.BufferAttribute(indices.subarray(0, cursor), 1));
  return { geometry, root, rig, head, torso, nose, tail, plume, jaw, mouth, tongue, sides };
}

export async function create(THREE) {
  const silk = await new THREE.TextureLoader().loadAsync(
    new URL('./brie-coat.webp', import.meta.url).href
  );
  silk.anisotropy = 4;

  const { geometry, root, rig, head, torso, nose, tail, plume, jaw, mouth, tongue, sides } =
    sculpt(THREE);
  const uniforms = makeUniforms(THREE);
  uniforms.coatMap = { value: silk };
  uniforms.joints = { value: rig.map((j) => j.matrixWorld) };
  uniforms.look = { value: new THREE.Vector2() };
  uniforms.glance = { value: new THREE.Vector2() };
  uniforms.follow = { value: new THREE.Vector2() };
  uniforms.oral = { value: new THREE.Vector3(0.026, 0, 0) };
  uniforms.lid = { value: 1 };
  uniforms.smile = { value: 0 };
  uniforms.paws = { value: new THREE.Vector2() };
  uniforms.warmth = { value: 0 };
  const material = new THREE.ShaderMaterial({
    defines: { JOINTS: rig.length },
    uniforms,
    vertexShader,
    fragmentShader,
    side: THREE.DoubleSide,
    transparent: true,
  });
  material.forceSinglePass = true;
  const object = new THREE.Mesh(geometry, material);
  object.frustumCulled = false;
  const { sin, cos, max, min, abs, PI, exp } = Math;
  const sat = (x) => max(0, min(1, x));
  const ease = (x) => sat(x) ** 2 * (3 - 2 * sat(x));
  // Save the displayed pose only on an interrupted take. A replay can land
  // midway through a previous blend. Never reset the animation clock or queue gestures.
  const moving = rig.filter((j) => j !== mouth && j !== tongue && j !== jaw);
  const held = moving.map(() => ({
    position: new THREE.Vector3(),
    quaternion: new THREE.Quaternion(),
    scale: new THREE.Vector3(),
  }));
  const vectors = [uniforms.look, uniforms.glance, uniforms.follow, uniforms.paws];
  const saved = vectors.map((u) => u.value.clone());
  let previous,
    variant,
    phase = 0,
    accent = 0,
    release = 0,
    smile = 0,
    lid = 1,
    warmth = 0;
  let open = 0,
    heldOpen = 0,
    lick = 0,
    tip = 0;
  let pet = 0,
    turn = 0,
    listen = 0,
    earLag = 0,
    tilt = 0;
  // Count phrases, not syllables. First she looks up from under her brows,
  // then back over one cheek. Leave room for a plain listening tilt too.
  const takes = ['up', 'right', 'plain'];
  let heard = 0,
    gap = 0,
    glanceAge = 0,
    dip = 0,
    take;
  // One performance follows the host clock, including a held still pose.
  function update(f, env) {
    applyFrame(uniforms, f, env);
    const still = env.reduced;
    const dt = still ? 0 : min(0.1, env.dt ?? 0);
    const t = still ? 0 : f.t,
      p = f.phase,
      alt = f.variant;
    if (still) release = 0;
    else if (
      (accent > 0.012 || release > 0) &&
      (previous !== f.expression || alt !== variant || p < phase)
    ) {
      for (let i = 0; i < moving.length; i++) {
        held[i].position.copy(moving[i].position);
        held[i].quaternion.copy(moving[i].quaternion);
        held[i].scale.copy(moving[i].scale);
      }
      for (let i = 0; i < vectors.length; i++) saved[i].copy(vectors[i].value);
      heldOpen = open;
      smile = uniforms.smile.value;
      lid = uniforms.lid.value;
      warmth = uniforms.warmth.value;
      release = 1;
    }
    previous = f.expression;
    phase = p;
    variant = alt;
    accent = still ? 0 : f.accent;
    const active = (level) => (f.expression === level ? f.accent : 0);
    const love = active('love'),
      sad = active('sad'),
      anger = active('angry');
    const laugh = active('laugh'),
      surprise = active('surprise'),
      excite = active('energized');
    const stress = active('stressed'),
      tired = active('tired');
    const h = env.hand;
    const atHead = h && abs(h.x) < 0.94 && h.y > 0.44 && h.y < 1.46;
    const stroke = !still && atHead ? h.presence * sat(0.51 * h.speed + 0.38 * h.still) : 0;
    pet = still ? 0 : pet + (stroke - pet) * (1 - exp(-dt / (stroke > pet ? 0.095 : 0.54)));
    // The ears hear the onset. The head holds its tilt between syllables.
    const hearing = sat(f.hear * 3.5);
    listen = still
      ? hearing
      : listen + (hearing - listen) * (1 - exp(-dt / (hearing > listen ? 0.11 : 0.86)));
    const idle = 1 - sat(f.accent + pet);
    // The call meter holds a low tail between words. Let that bridge a
    // pause without counting the tail itself as sound after a short tap.
    const listening = env.state?.activity === 'listening' && env.state.audio?.in > 0.075;
    gap = listening ? 0 : min(1, gap + dt);
    if (still || gap > 0.56 || f.speak > 0.05) {
      heard = glanceAge = 0;
      take = undefined;
    } else if (listening) {
      if (heard < 0.18 && heard + dt >= 0.18) {
        if (!takes.length) {
          const side = Math.random() < 0.5 ? 'left' : 'right';
          takes.push(...(Math.random() < 0.5 ? ['up', side, 'plain'] : [side, 'up', 'plain']));
        }
        take = takes.shift();
      }
      heard += dt;
    }
    if (take) glanceAge += dt;
    // Follow the speaker back with the eyes. Let the head catch up a
    // beat later. Short breaths, a blink or a new syllable keep one take.
    const glance = uniforms.glance.value;
    const direction = take === 'right' ? 1 : take === 'left' ? -1 : 0;
    const hold = idle * (1 - ease((glanceAge - 1.31) / 0.49)) * (1 - ease((gap - 0.24) / 0.32));
    const aim = hold * ease((glanceAge - 0.105) / 0.185);
    const glide = still ? 1 : 1 - exp(-dt / (take ? 0.054 : 0.091));
    glance.x += (direction * 0.98 * aim - glance.x) * glide;
    glance.y += ((take === 'up' ? 1 : abs(direction) * 0.245) * aim - glance.y) * glide;
    if (glance.lengthSq() < 1e-8) glance.set(0, 0);
    const intent = max(glance.y, abs(glance.x));
    const poiseScale = 1 - 0.69 * f.hush;
    const sideways = glance.x * poiseScale;
    dip = still ? 0 : dip + (glance.y * poiseScale - dip) * (1 - exp(-dt / 0.112));
    const rest = f.rest * idle * (1 - listen);
    const awake = still ? 0 : (1 - 0.79 * f.hush) * (1 - 0.82 * rest);
    const quiet = 1 - ease((f.hush - 0.35) / 0.54);
    const gaze = f.attnX * min(1, 0.7 + f.attnStrength);
    const curious = listen + 0.48 * f.inward;
    const nuzzle = love * (0.58 - 0.42 * cos(PI * p * 4));
    const giggle = laugh * sin((alt ? 13 : 9) * PI * p);
    const check = stress * Math.tanh(sin(PI * p * (alt ? 7 : 5)) * 2.2);
    const stamp = anger * max(0, sin(PI * p * (alt ? 4 : 6) - 0.7));
    // Short looks, a much slower head turn, then the feathering catches up.
    const peek =
      awake * idle * 0.095 * Math.tanh(3 * sin(0.87 * t)) * ease(2 * cos(t * 1.52) - 0.9);
    const lookX = gaze * 0.39 + peek + 0.32 * check + 0.14 * (alt ? -1 : 1) * surprise;
    const lookY = f.attnY * 0.31 - 0.28 * sad + 0.18 * f.inward + 0.18 * surprise;
    uniforms.look.value.set(lookX, lookY);
    const target =
      0.74 * lookX * (1 - intent) -
      0.41 * sideways +
      0.117 * dip +
      0.038 * awake * sin(t * 0.73) +
      0.11 * pet * (h?.x || 0) +
      0.14 * love * (alt ? -1 : 1);
    turn = still ? target : turn + (target - turn) * (1 - exp(-dt / 0.124));
    const poise = (-0.098 + 0.052 * awake * sin(t * 1.23) + 0.052 * awake * sin(t * 0.52)) * idle;
    const roll =
      poise -
      0.17 * gaze -
      0.225 * curious * (1 - intent * poiseScale) +
      0.233 * sideways -
      0.249 * pet +
      0.105 * giggle +
      (alt ? -0.186 : 0.079) * laugh +
      (alt ? 1 : -1) * (0.32 * love + 0.329 * sad + 0.25 * surprise + 0.18 * tired) +
      check * 0.06;
    tilt = still ? roll : tilt + (roll - tilt) * (1 - exp(-dt / 0.083));
    earLag = still ? tilt : earLag + (tilt - earLag) * (1 - exp(-dt / 0.152));

    // The second take rocks back, rises out of the hocks and
    // paddles the front paws before a soft two-beat landing.
    const spring = excite * (alt ? 1 : 0.35);
    const leap = sin(PI * p * 4);
    const stand = alt ? excite * ease((p - 0.113) / 0.18) * (1 - ease((p - 0.677) / 0.166)) : 0;
    const balance = stand * sin(PI * (p - 0.254) * 7);
    // Lead with one paw. The other keeps its soft curl until she comes down.
    const hello = stand * ease(1 - abs(p - 0.444) * 6.7);
    const hop = alt ? 0 : spring * max(0, leap) ** 1.39;
    const load = alt
      ? excite * (ease(1 - abs(p - 0.116) * 9.1) + 0.84 * ease(1 - abs(p - 0.864) * 11.3))
      : spring * max(0, -leap);
    const offer = alt ? 1 : -1;
    const raise = love * (alt ? 0.46 : 0.98) * ease(sin(PI * p) * 1.7);
    const weight = -0.114 * offer * raise + 0.032 * turn + 0.012 * awake * sin(t * 1.27);
    const bow = excite * (alt ? 0 : 0.9) * (0.68 + 0.32 * cos(PI * p * 4));
    const droop = sat(0.36 * rest + 0.54 * f.sorrow + 0.86 * sad + 0.59 * tired + 0.19 * f.hush);
    const sleep = tired * (alt ? 1 : 0.5 - 0.5 * cos(2 * PI * p));
    const wag = 0.6 + 0.31 * sin(t * 1.8) + 0.09 * sin(t * 2.57);
    const happy = sat(0.47 * f.joy + love + excite + laugh + 0.88 * pet);
    const pant = still ? 0.48 : ease(0.28 - 0.64 * sin(1.21 * t) + 0.31 * sin(2.39 * t));
    const close = still ? 0 : ease(1 - abs(((t + 0.27 * sin(t * 0.71)) % 3.74) - 3.32) * 7.3);
    const blink = sat(
      max(
        close,
        0.97 * sleep,
        pet * 1.25,
        love * (alt ? 0.22 : ease(0.06 + 1.17 * nuzzle)),
        laugh * (0.91 + 0.1 * giggle),
        0.29 * anger,
        0.36 * rest,
        0.135 * stress,
        0.13 * droop
      )
    );
    uniforms.lid.value = 1 - blink;
    uniforms.warmth.value = love * (0.71 + 0.19 * cos(15 * PI * p));
    const breath = still ? 0 : f.breath;
    const huff = 1.4 * stamp + 0.27 * anger;
    const pulse = awake * (0.016 * sin(t * 3.4) + 0.009 * sin(t * 4.47));
    const yawn = tired * (alt ? 0.06 : 1) * ease(sin(PI * p) * 1.4 - 0.39);
    // Silent participation suppresses panting and licking. In Wing, real
    // voice output still leads the jaw, even while the head is resting.
    const spontaneous =
      0.002 +
      0.34 * ease((pant - 0.926) * 14) * (1 - droop) * idle * (1 - intent) +
      0.037 * happy +
      0.053 * pet +
      laugh * (0.62 + 0.22 * giggle) +
      0.278 * surprise +
      0.158 * stress +
      0.368 * excite +
      yawn +
      0.174 * stamp;
    const voice = sat(1.86 * f.speak);
    release = max(0, release - dt / 0.243);
    const amount = ease(release);
    open = quiet * (1 - rest) * sat(spontaneous);
    open += (heldOpen - open) * amount;
    // Release the gesture under live voice, never attenuate a short syllable.
    const mouthOpen = voice + (1 - voice) * open;
    // The wag travels from the hips into the shoulders. The head counters
    // just enough to keep eye contact, even as the paws paddle.
    const beat = 9 * f.flow;
    const joy = awake * happy * happy * (1 - 0.79 * droop);
    const swivel = joy * sin(beat);
    const shoulders = joy * sin(beat - 0.87);
    const reachUp = stand * (0.303 + 0.019 * sin(PI * 12 * p));
    const push = 0.085 * hop - 0.062 * load - 0.049 * bow + 0.011 * check - 0.018 * huff;
    const lean = 0.069 * (f.toward ?? 0) + 0.053 * bow + 0.036 * pet - 0.079 * surprise;
    torso.position.set(
      0.003 + weight - 0.024 * stand + 0.036 * balance + 0.047 * shoulders,
      -0.296 + push + reachUp + 0.036 * surprise - 0.025 * droop,
      -0.152 + lean - 0.017 * stand
    );
    torso.rotation.set(
      0.06 * bow - 0.043 * hop - 0.084 * stand,
      0.031 + 0.075 * turn - 0.079 * shoulders,
      -0.58 * weight - 0.068 * shoulders - 0.059 * balance
    );
    uniforms.follow.value.set(
      0.033 * (earLag - tilt) - 0.019 * weight - 0.014 * swivel,
      0.003 * awake * sin(t * 3.4) - 0.021 * hop + 0.01 * load + 0.005 * giggle
    );
    torso.scale.set(
      1 + 0.033 * breath - 0.148 * stand,
      1 + 0.042 * breath - 0.018 * stand + 0.062 * abs(giggle) - 0.11 * bow,
      1 + 0.026 * breath - 0.154 * stand
    );
    head.position.set(
      0.025 +
        0.032 * check -
        0.058 * tilt +
        weight +
        0.046 * turn -
        0.047 * stand +
        0.095 * balance +
        0.024 * shoulders +
        0.056 * hello,
      0.611 +
        1.84 * push +
        reachUp +
        breath * 0.047 +
        0.036 * f.lift +
        0.08 * surprise +
        0.055 * abs(giggle) -
        0.105 * droop -
        0.059 * sleep -
        0.106 * bow -
        0.061 * anger -
        0.052 * pet -
        0.058 * dip,
      0.126 + lean - 0.174 * stand + 0.126 * nuzzle + 0.163 * bow + 0.059 * pet + 0.022 * huff
    );
    head.rotation.set(
      0.212 * dip +
        0.031 * abs(sideways) -
        0.138 * f.attnY * (1 - intent) -
        0.042 * stand -
        0.041 * hello +
        0.229 * droop +
        0.123 * bow -
        0.091 * nuzzle -
        0.023 -
        0.102 * sleep * (1 + 2 * yawn) -
        0.062 * f.reach +
        0.1 * anger +
        0.016 * check -
        0.056 * pet +
        0.021 * breath -
        0.024 * f.speak -
        0.078 * surprise -
        0.04 * abs(giggle),
      turn,
      tilt - 0.039 * shoulders + 0.103 * balance - 0.081 * stand + 0.186 * hello,
      'YXZ'
    );
    nose.scale.setScalar(1 + pulse + 0.054 * huff + 0.052 * nuzzle + 0.043 * hearing);
    uniforms.smile.value = 0.013 * happy - 0.014 * sad - 0.012 * anger;
    // The white tip follows the root by a fraction of a beat, even on a slow wag.
    const sweep = awake * (1 - 0.79 * droop) * (wag * 0.23 + 0.43 * happy + 0.16 * listen);
    tail.position.set(
      -0.416 + 0.035 * stand + 0.076 * swivel,
      -0.966 + 0.239 * stand + 0.025 * abs(swivel),
      -0.44
    );
    // Reset all axes. A blended quaternion can leave a residual roll.
    tail.rotation.set(
      0,
      (0.22 * awake + 0.57 * sweep) * sin(beat * 0.63),
      0.16 + 0.45 * droop + 0.24 * stress + sweep * (sin(beat) + 0.13 * sin(t * 17.2))
    );
    plume(
      0.17 * sweep * cos(beat - 0.9),
      0.52 * sweep * sin(beat * 0.63 - 0.41),
      0.31 * droop + 0.75 * sweep * sin(beat - 1.02)
    );
    for (const { s, eye, brow, leg, ear, bend, haunch } of sides) {
      const paddle = stand * sin(PI * 10 * p + 1.21 * s);
      const reach = s < 0 ? hello : 0;
      haunch.position.set(
        0.052 * swivel - 0.049 * s * stand,
        0.224 * stand + 0.014 * s * swivel,
        0.126 * stand
      );
      haunch.scale.set(1 - 0.479 * stand, 1 - 0.044 * stand, 1 - 0.24 * stand);
      haunch.rotation.z = 0.093 * swivel - 0.039 * s * stand;
      const lift = s === offer ? raise : 0;
      const tap = s === offer ? stamp : 0;
      const wave = lift * sin(p * PI * 4);
      leg.position.set(
        0.02 +
          0.242 * s +
          weight * 0.3 * lift -
          0.046 * stand +
          0.028 * s * stand +
          0.078 * balance +
          0.049 * shoulders * stand -
          0.032 * reach,
        -0.422 +
          0.113 * hop +
          0.108 * lift +
          0.161 * tap +
          reachUp +
          0.137 * stand +
          0.038 * paddle,
        0.189 + 0.049 * lift - 0.09 * stand
      );
      leg.rotation.set(
        -0.97 * lift - 0.43 * hop - 1.254 * stand - 0.163 * paddle - 0.46 * reach,
        s * 0.14 - 0.082 + 0.076 * stand - 0.139 * s * stand + 0.215 * s * reach,
        s * (0.012 + 0.174 * lift + 0.034 * wave - 0.082 * stand + 0.043 * paddle)
      );
      bend(
        -0.54 * lift +
          0.49 * hop -
          0.066 * wave +
          0.248 * tap +
          1.276 * stand +
          0.16 * paddle -
          1.11 * reach,
        0.21 * s * lift,
        s * (0.14 * wave - 0.061 * lift - 0.18 * stand + 0.11 * reach)
      );
      uniforms.paws.value.setComponent(s < 0 ? 0 : 1, sat(3.68 * (lift + hop + tap + stand)));
      const perk =
        0.51 * surprise * (0.91 + 0.31 * sin(2 * PI * p)) +
        0.146 * listen +
        0.071 * hearing +
        0.08 * f.inward +
        0.142 * excite +
        0.063 * hello;
      ear.position.y = 0.163 + 0.052 * perk - 0.026 * droop;
      ear.rotation.set(
        0.068 * breath +
          0.34 * f.tension +
          (alt ? 0.39 : 0.255) * stress +
          0.093 * s * check +
          0.235 * anger +
          0.15 * pet +
          0.209 * hello,
        -0.105 * turn + 0.089 * s * perk,
        0.85 * (earLag - tilt) -
          tilt * 0.29 +
          s *
            (-0.015 +
              0.49 * perk -
              0.11 * droop +
              giggle * 0.138 -
              0.128 * anger +
              0.073 * spring * sin(PI * p * (alt ? 6 : 4) - 0.62) +
              0.055 * swivel * s +
              0.197 * pet +
              0.018 * awake * sin(t * 2.4 + s))
      );
      brow.position.y =
        0.03 * surprise +
        0.011 * droop +
        0.016 * stress +
        0.014 * listen +
        0.042 * glance.y +
        0.027 * s * sideways -
        0.009 * anger -
        0.023 * blink;
      brow.rotation.z =
        s *
        (-0.264 - 0.182 * droop + 0.61 * anger - 0.42 * stress + 0.092 * check + 0.041 * f.attnY);
      eye.scale.set(
        1 + 0.103 * surprise + 0.098 * intent,
        1 + 0.22 * intent + 0.12 * surprise - 0.031 * droop - 0.177 * anger,
        1
      );
      eye.rotation.z = s * (0.13 + 0.22 * anger - 0.18 * sad);
    }
    if (release > 0) {
      for (let i = 0; i < moving.length; i++) {
        const j = moving[i],
          from = held[i];
        j.position.lerp(from.position, amount);
        j.quaternion.slerp(from.quaternion, amount);
        j.scale.lerp(from.scale, amount);
      }
      for (let i = 0; i < vectors.length; i++) vectors[i].value.lerp(saved[i], amount);
      uniforms.smile.value += (smile - uniforms.smile.value) * amount;
      uniforms.warmth.value += (warmth - uniforms.warmth.value) * amount;
      uniforms.lid.value += (lid - uniforms.lid.value) * amount;
    }
    const lickTarget = alt ? quiet * (1 - voice) * love * ease(1 - abs(p - 0.45) * 9.7) : 0;
    // Limit the speed of the curl when a stroke or syllable interrupts a lick.
    const pace = dt * 4.2;
    lick = still ? lickTarget : lick + max(-pace, min(pace, lickTarget - lick));
    const pantTarget =
      quiet *
      (1 - rest) *
      sat(
        (mouthOpen - 0.24) * 1.56 +
          0.142 * happy -
          1.01 * f.speak -
          0.48 * surprise -
          0.401 * yawn -
          0.76 * anger
      );
    tip = still ? pantTarget : tip + (pantTarget - tip) * (1 - exp(-dt / 0.056));
    const gape = 0.004 + 0.996 * max(mouthOpen, 0.35 * ease(lick * 2.82));
    mouth.scale.y = gape;
    jaw.position.set(0, -0.337 - 0.116 * gape, -0.022 * gape);
    const panting = min(tip, ease((gape - 0.042) / 0.523));
    const extension = max(panting, lick);
    uniforms.oral.value.set(gape, panting, lick);
    // Slide through the lip before draping the tip over it. On release the
    // same curve lifts it clear of the chin before it retreats into the mouth.
    tongue.scale.set(
      0.64 + 0.29 * extension,
      0.024 + ease((extension - 0.18) / 0.21) * (0.683 * panting * (1 - lick) + 0.761 * lick),
      1
    );
    tongue.position.set(0, -0.337 - gape * (0.058 - 0.018 * lick), 0.528 - 0.014 * gape);
    tongue.rotation.z = tip * (0.11 + 0.079 * awake * sin(8.4 * t)) - 0.12 * tilt;
    root.updateMatrixWorld();
  }
  return {
    meta,
    object,
    uniforms,
    update,
    retainWhileVisible: true,
    dispose() {
      silk.dispose();
      material.dispose();
      geometry.dispose();
    },
  };
}
