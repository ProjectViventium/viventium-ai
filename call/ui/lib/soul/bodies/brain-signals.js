// Illustrative groupings on this model, not a tractogram or a reading of neural activity.
// Coordinates use the model axes (anterior, superior, right). Each seed is paired.
const sites = {
  stem: ['Brainstem', -0.172, -0.396, 0.021],
  thalamus: ['Thalamus', 0.047, 0.01, 0.188],
  caudate: ['Caudate', 0.286, 0, 0.146],
  putamen: ['Putamen', 0.161, -0.042, 0.25],
  amygdala: ['Amygdala', 0.151, -0.24, 0.24],
  insula: ['Insula', 0.339, -0.021, 0.365],
  cingulate: ['Cingulate', 0.516, 0.052, 0.073],
  frontal: ['Frontal lobe', 0.724, 0.208, 0.365],
  orbital: ['Frontal lobe', 0.526, -0.25, 0.406],
  motor: ['Frontal lobe', 0.068, 0.49, 0.531],
  parietal: ['Parietal lobe', -0.474, 0.344, 0.563],
  temporal: ['Temporal lobe', 0.005, -0.094, 0.729],
  cerebellum: ['Cerebellum', -0.578, -0.667, 0.313],
};

// Each beat follows the same expression clock as the pose. The order is choreography.
export const circuits = {
  love: [sites.stem, sites.caudate, sites.cingulate],
  laugh: [sites.temporal, sites.cingulate, sites.stem],
  surprise: [sites.thalamus, sites.insula, sites.parietal],
  energized: [sites.cerebellum, sites.putamen, sites.motor],
  sad: [sites.frontal, sites.cingulate, sites.insula],
  angry: [sites.amygdala, sites.insula, sites.orbital],
  stressed: [sites.insula, sites.cingulate, sites.frontal],
  tired: [sites.thalamus, sites.parietal, sites.frontal],
};

// At each arrival the surrounding triangles light in a widening, fading ripple.
// Calculate in model space so the contact stays attached through a turn.
export const excitation = /* glsl */ `
uniform float progress, strength, held;
uniform vec3 anchors[3],tone;
varying vec3 vExcitation;
void excite(vec3 p) {
  vExcitation=vec3(0.);
  if(strength<=0.)return;
  float total=0.;
  for(int i=0;i<3;i++){
    float d=distance(vec3(p.xy,abs(p.z)),anchors[i]);
    float age=mix(progress-float(i)-1.45*d,.14,held);
    total+=exp(-32.*d*d)*(exp(-17.*age*age)+.45*exp(-4.*age*age));
  }
  vExcitation=tone*strength*total;
}
`;
const vertexShader = /* glsl */ `
attribute vec4 color;
uniform float progress, pixels, strength, held;
varying vec3 vLight;
void main(){
 vec4 eye=modelViewMatrix*vec4(position,1.);
 gl_Position=projectionMatrix*eye;
 float depth=(eye.z-modelViewMatrix[3].z)/length(modelViewMatrix[0].xyz);
 float nearSide=.34+.66*smoothstep(-.32,.09,depth);
 // Each fork takes the arrival time of its parent. An afterimage stays in the tissue.
 float age=mix(progress-color.x,.176,held);
 float head=exp(-age*age*115.);
 float tail=smoothstep(-.09,.04,age)*exp(-max(0.,age)*2.9);
 float trace=smoothstep(-.20,-.03,age);
 float energy=1.78*head+1.14*tail+.46*trace;
 float node=color.z;
 float size=mix(3.45+1.55*head,17.+17.*head,node);
 gl_PointSize=size*pixels;
 vLight=vec3(strength*nearSide*energy*color.y,node,head);
}`;

const fragmentShader = /* glsl */ `
uniform vec3 tone;
varying vec3 vLight;
void main(){
 vec2 p=gl_PointCoord*2.-1.;
 float d=dot(p,p);
 float halo=.17*exp(-4.5*d)+.46*exp(-22.*d)+1.25*exp(-108.*d);
 float core=mix(exp(-d*5.),halo,vLight.y);
 vec3 light=mix(tone,vec3(1.,.99,.94),vLight.z*.53*exp(-13.*d));
 gl_FragColor=vec4(light,vLight.x*core);
}`;

// Fill once per take. One points pass for both sides, no frame-by-frame tessellation.
export function createSignals(THREE) {
  const geometry = new THREE.BufferGeometry();
  const position = new THREE.BufferAttribute(new Float32Array(2200 * 3), 3);
  const color = new THREE.BufferAttribute(new Float32Array(2200 * 4), 4);
  geometry.setAttribute('position', position);
  geometry.setAttribute('color', color);
  const u = {
    held: { value: 0 },
    anchors: { value: Array.from({ length: 3 }, () => new THREE.Vector3()) },
    progress: { value: 0 },
    strength: { value: 0 },
    pixels: { value: 1 },
    tone: { value: new THREE.Vector3() },
  };
  const points = new THREE.Points(
    geometry,
    new THREE.ShaderMaterial({
      uniforms: u,
      vertexShader,
      fragmentShader,
      transparent: true,
      depthWrite: false,
      depthTest: false,
      blending: THREE.AdditiveBlending,
    })
  );
  points.name = 'Expression';
  points.renderOrder = 4;
  points.frustumCulled = false;
  points.visible = false;
  let previous, variant;
  function trace(route, alternate) {
    let i = 0;
    function emit(p, at, light, node = 0) {
      position.setXYZ(i, p.x, p.y, p.z);
      color.setXYZW(i++, at, light, node, 1);
    }
    const p = new THREE.Vector3();
    function arc(a, b, bend, start, span, steps, brightness) {
      for (let j = 0; j < steps; j++) {
        const t = j / steps;
        p.lerpVectors(a, b, t).addScaledVector(bend, 4 * t * (1 - t));
        emit(p, start + t * span, brightness);
      }
    }
    for (const side of [-1, 1]) {
      let last;
      for (const [k, [, x, y, z]] of route.entries()) {
        const centre = new THREE.Vector3(x, y, side * z).multiplyScalar(0.985);
        u.anchors.value[k].set(x, y, z);
        const at = k + (side < 0 ? 0.08 : 0);
        if (last) {
          const bend = new THREE.Vector3(alternate ? -0.08 : 0.08, 0.07 + 0.08 * k, side * 0.05)
            .addScaledVector(centre, -0.08)
            .addScaledVector(last, -0.08);
          arc(last, centre, bend, at - 1, 1, 112, 0.4);
        }
        emit(centre, at, 1.2, 1);
        // Short, tapering dendrites. Draw the fork from the same curve as its stem.
        for (let j = 0; j < 8; j++) {
          const angle = j * 2.4 + k * 0.96 + alternate * 0.74;
          const size = (0.071 + 0.048 * (j % 3)) * (1 - 0.53 * centre.lengthSq());
          const tip = centre
            .clone()
            .multiplyScalar(0.84)
            .add(
              new THREE.Vector3(
                Math.cos(angle) * size,
                Math.sin(angle) * size,
                side * Math.sin(1.6 * j) * 0.061
              )
            );
          const bend = new THREE.Vector3(0.026 * Math.sin(angle), -0.033 * Math.cos(angle), 0);
          const span = 0.19 + 0.11 * (j % 3);
          arc(centre, tip, bend, at, span, 18, 0.198);
          emit(tip, at + span, 0.66, 0.48);
          const fork = centre.clone().lerp(tip, 0.5).add(bend);
          const end = tip.clone().addScaledVector(bend, 2.1);
          arc(fork, end, bend.multiplyScalar(-0.38), at + 0.5 * span, 0.58 * span, 12, 0.108);
          emit(end, at + 1.08 * span, 0.48, 0.34);
        }
        last = centre;
      }
    }
    geometry.setDrawRange(0, i);
    position.needsUpdate = color.needsUpdate = true;
  }
  function update({ expression, phase, variant: alt, reduced }, pixels, fade = 1) {
    const route = Object.hasOwn(circuits, expression) && circuits[expression];
    points.visible = !!route && phase < 1;
    if (!points.visible) {
      u.strength.value = 0;
      return;
    }
    if (previous !== route || variant !== alt) {
      trace(route, alt);
      // Contrast the grounds with gold or ice. Keep Anger incandescent through the full route.
      if (expression === 'angry') u.tone.value.set(1, 0.19, 0.035);
      else if (['sad', 'tired', 'energized', 'surprise'].includes(expression))
        u.tone.value.set(1, 0.71, 0.32);
      else u.tone.value.set(0.43, 0.91, 1);
      previous = route;
      variant = alt;
    }
    u.held.value = reduced ? 1 : 0;
    u.pixels.value = pixels;
    u.progress.value = phase * 2.94 + 0.085 * Math.sin(phase * Math.PI * 2) * (alt ? 1 : -1);
    const dim = expression === 'tired' ? 0.58 : expression === 'sad' ? 0.82 : 1;
    u.strength.value =
      fade * dim * (reduced ? 0.72 : 1) * Math.min(1, 0.32 + phase * 14, (1 - phase) * 5.2);
  }
  return { points, update, uniforms: u };
}
