/**
 * Light travelling over the Field. Six broken families of fine threads share one draw call.
 * A sample of sound leaves the centre as a wave. Input moves the other way.
 * The history holds levels only, never microphone samples or words.
 */
import { HAND, UNIFORMS, applyFrame, makeUniforms, rng } from './bodies/common.js';

export function createCorona(THREE) {
  const random = rng(418);
  const seeds = [];
  const positions = [];
  for (let group = 0; group < 6; group++) {
    for (let strand = 0; strand < 5; strand++) {
      const length = 87 + Math.floor(random() * 64);
      const offset = random() * 0.8;
      for (let i = 0; i < length; i++) {
        const u = i / (length - 1);
        seeds.push(group, strand, u, random());
        positions.push(offset, (random() - 0.5) * 0.016, random());
      }
    }
  }
  const geometry = new THREE.BufferGeometry();
  geometry.setAttribute('position', new THREE.Float32BufferAttribute(positions, 3));
  geometry.setAttribute('aSeed', new THREE.Float32BufferAttribute(seeds, 4));
  const uniforms = makeUniforms(THREE);
  const waves = new Float32Array(24);
  uniforms.uWaves = { value: waves };
  const material = new THREE.ShaderMaterial({
    uniforms,
    transparent: true,
    depthWrite: false,
    vertexShader: /* glsl */ `
      ${UNIFORMS}
      ${HAND}
      uniform float uWaves[24];
      attribute vec4 aSeed;
      varying float intensity;
      varying float front;
      varying float ring;
      void main() {
        float family = aSeed.x;
        float strand = aSeed.y;
        float u = aSeed.z;
        float flow = uFlow * 0.22;
        float turn = uSpin * 0.83;
        float a = u*4.7 + family*2.4 + position.x + strand*0.024;
        float taper = sin(u*3.1415926);
        float twist = 0.58*sin(2.0*a + flow*0.5 + family) + 0.018*strand;
        float r = 0.965 + 0.067*sin(a*3.0+family*6.23+flow)+0.01*strand+position.y;
        r += 0.065*uBreath + uPulse*0.25 + uBurst*(0.17+position.z*0.9);
        r *= 1.0 + (uOpenness-0.55)*0.29 - uInward*(0.32+0.31*sin(a*2.0+uTime*1.4));
        vec3 p = vec3(cos(a)*cos(twist),sin(a)*cos(twist),sin(twist));
        float angle = 0.44+family*1.49+turn;
        mat2 rot=mat2(cos(angle),sin(angle),-sin(angle),cos(angle));
        p.xz = rot*p.xz;
        angle = family*0.73+0.28*sin(flow);
        p.xy = mat2(cos(angle),sin(angle),-sin(angle),cos(angle))*p.xy;
        p *= r;
        float delay = clamp(length(p.xy)*19.0,0.0,22.99);
        int sampleId = int(delay);
        ring = mix(uWaves[sampleId], uWaves[sampleId+1], fract(delay));
        p += normalize(p)*ring*0.105;
        p.xy += uAttn.xy*uAttn.z*0.09;
        p.y += uLift*0.16;
        p += handForce(p,0.75);
        front = smoothstep(-0.8,1.0,p.z);
        float gleam = pow(0.5+0.5*cos(2.4*a-1.59*uTime+family*3.77),26.0);
        float star = step(0.987,aSeed.w);
        intensity = taper*(0.21+0.15*position.z+0.32*gleam+0.28*star+0.38*ring)*(0.34+0.66*front);
        intensity *= (1.0-uHeart*0.86)*(1.0-uRest*0.44)*uFade;
        // the ring stays round and in its place: it steps back while the ball hops, sinks or hangs
        intensity *= 1.0-0.86*min(1.0,1.7*max(uLaugh,max(uEnergized,uSad)));
        vec4 v = modelViewMatrix*vec4(p,1.0);
        gl_Position = projectionMatrix*v;
        gl_PointSize = uPixelRatio*(1.18+0.58*front+gleam*0.8+star*(1.6+gleam*3.0)+ring*1.2);
      }`,
    fragmentShader: /* glsl */ `
      ${UNIFORMS}
      varying float intensity;
      varying float front;
      varying float ring;
      void main(){
        float r=length(gl_PointCoord-0.5)*2.0;
        if(r>=1.0) discard;
        vec3 c=mix(uColor2,uColor,front);
        c=uDark>0.5 ? mix(c,vec3(0.9,0.98,1.0),0.29+front*0.37+ring*0.23) : c*0.76;
        gl_FragColor=vec4(c,(1.0-smoothstep(0.03,1.0,r))*intensity);
      }`,
  });
  const object = new THREE.Points(geometry, material);
  object.frustumCulled = false;
  let step = 0;
  return {
    object,
    update(frame, env, fade) {
      if (env.reduced || (!env.state.audio.out && !frame.speak)) waves.fill(0);
      step += env.dt;
      while (step >= 0.029) {
        step -= 0.029;
        waves.copyWithin(1, 0, 23);
        waves[0] = env.reduced ? 0 : Math.min(1, frame.speak * 1.7);
      }
      applyFrame(uniforms, frame, env);
      uniforms.uFade.value = fade;
      material.blending = env.dark ? THREE.AdditiveBlending : THREE.NormalBlending;
    },
    dispose() {
      geometry.dispose();
      material.dispose();
    },
  };
}
