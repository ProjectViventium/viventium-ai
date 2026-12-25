'use client';

import { useEffect, useLayoutEffect, useRef, useState } from 'react';
import { lightCanvas, useStill } from './light-canvas';
import styles from './mark.module.css';

// Keep the original glass render. Its alpha and folds describe the surface
// seen by the moving studio lights. Only the reflection turns toward a hand.
const SRC = '/marks/v-glass.webp';
// Kept once it is in this window (no browser may keep it: next.config.mjs), so the next mark is lit as its page is first
// drawn. The page before Settings asks for it (call-chrome.tsx).
let glass: HTMLImageElement | undefined;
export function glassAhead() {
  if (glass) return;
  const picture = new Image();
  picture.onload = () => {
    glass = picture;
  };
  picture.src = SRC;
}

const CORNERS = `#version 300 es

out vec2 uv;
void main(){
  vec2 corner=vec2(gl_VertexID==1?3.:-1.,gl_VertexID==2?3.:-1.);
  uv=corner*vec2(.5,-.5)+.5;
  gl_Position=vec4(corner,0.,1.);
}
`;
const LIGHT = `#version 300 es
precision highp float;
uniform sampler2D u_glass;
uniform float u_time;
uniform vec2 u_ptr;      // the pointer in the picture (0..1)
uniform float u_touch;   // 0..1: how near the pointer is
uniform float u_strength;
in vec2 uv;
out vec4 colour;
float lum(vec3 c) { return dot(c, vec3(0.299, 0.587, 0.114)); }
// The surface, read from the render itself.
float height(vec2 p) {
  float body = textureLod(u_glass, p, 4.0).a;          // each piece is thick in its middle
  float bevel = textureLod(u_glass, p, 2.2).a;         // and slopes at its edge
  float folds = lum(textureLod(u_glass, p, 1.2).rgb);  // the ridges the render shows
  vec2 to = p - u_ptr;
  float finger = exp(-dot(to, to) * 90.0) * u_touch;   // pressed in under the pointer
  return body * 0.55 + bevel * 0.35 + folds * 0.22 - finger * 0.18;
}
void main() {
  float t = u_time;
  vec2 tilt = clamp(u_ptr-.5,-1.,1.) * u_touch;
  float d = 2.0 / float(textureSize(u_glass, 0).x);
  float hx = height(uv + vec2(d, 0.0)) - height(uv - vec2(d, 0.0));
  float hy = height(uv + vec2(0.0, d)) - height(uv - vec2(0.0, d));
  vec3 n = normalize(vec3(-hx, -hy, 2.0 * d * 9.0));
  float thick = textureLod(u_glass, uv, 4.0).a;

  // Refract the existing highlights inside the cut. The unshifted alpha
  // bounds the reflection, so the edges and the gap in the V stay fixed.
  vec2 at = uv - tilt*.016*thick + n.xy*.009*sin(t*.86+thick*3.);
  vec4 glass = texture(u_glass, at);
  float shape = texture(u_glass, uv).a;
  vec3 view = normalize(vec3(tilt*.56, 1.));
  vec3 r = reflect(-view, n);
  float a = t*.42;
  vec3 key = normalize(vec3(cos(a)*.9, sin(a*.84)*.76-.42,.82));
  float facing = max(dot(n,key),0.);
  float rim = pow(1.-n.z,2.);
  // Reflections in a long window and its narrow return. The reflected
  // ray breaks across the bevel instead of wiping across the silhouette.
  vec2 axis = vec2(cos(.48*sin(a)-.61),sin(.48*sin(a)-.61));
  float band = dot(r.xy,axis)+dot(uv-.5,vec2(.98,-.55))-.83*sin(t*.68+.41);
  float windowLight = exp(-band*band*15.);
  float edge = exp(-324.*(band-.19)*(band-.19));
  float glint = pow(max(dot(r,key),0.),42.);
  float returnLight = dot(r.yx,axis)+uv.y-.5+.7*cos(t*.83);
  float reflected = exp(-returnLight*returnLight*46.)*(.12+.52*rim);
  vec3 near = normalize(vec3((u_ptr-uv)*2.7,.6));
  float touch = pow(max(dot(r,near),0.),15.)*u_touch;
  float added = (windowLight*(.29+.93*rim)+edge*.50+glint*.87+reflected)*u_strength
                +.84*touch;
  vec3 warmWhite=vec3(1.,.976,.936);
  vec3 rgb=glass.rgb*(.82+.32*facing)+warmWhite*added;
  float alpha=clamp(mix(shape, glass.a,.48)+added*.96*shape,0.,1.)
              * smoothstep(.02,.20,shape);
  colour=vec4(min(rgb,vec3(1.))*alpha,alpha);
}
`;

/** The Settings header catches more light. Keep smaller secondary surfaces quiet. */
export function Mark({
  size = 132,
  busy = false,
  featured = false,
}: {
  size?: number;
  busy?: boolean;
  featured?: boolean;
}) {
  const canvas = useRef<HTMLCanvasElement>(null);
  const pace = useRef(1);
  const still = useStill();
  const [failed, setFailed] = useState(false);
  const plain = still !== false || failed;
  pace.current = busy ? 2.4 : 1;
  // Its picture did not come (the page opened in the second Viventium AI stopped): its place stays empty, never the
  // browser's broken sign, and it is asked for again until it is there. Each time at a new address: WebKit never asks
  // twice for a picture the page's head asked for and did not get.
  const [missing, setMissing] = useState(false);
  const [tries, setTries] = useState(0);
  const src = tries ? `${SRC}?${tries}` : SRC;
  useEffect(() => {
    if (!missing) return;
    const again = setTimeout(
      () => {
        setTries(tries + 1);
        setMissing(false);
      },
      Math.min(30_000, 1000 * 2 ** tries)
    );
    return () => clearTimeout(again);
  }, [missing, tries]);

  useLayoutEffect(() => {
    const el = canvas.current;
    if (!el || plain || missing) return;
    const picture = glass ?? new Image();
    let stop: (() => void) | undefined;
    const light = () => {
      glass = picture;
      stop = lightCanvas(
        el,
        CORNERS,
        LIGHT,
        (gl, at) => {
          const texture = gl.createTexture();
          gl.bindTexture(gl.TEXTURE_2D, texture);
          gl.texImage2D(gl.TEXTURE_2D, 0, gl.RGBA, gl.RGBA, gl.UNSIGNED_BYTE, picture);
          gl.generateMipmap(gl.TEXTURE_2D);
          gl.texParameteri(gl.TEXTURE_2D, gl.TEXTURE_MIN_FILTER, gl.LINEAR_MIPMAP_LINEAR);
          gl.texParameteri(gl.TEXTURE_2D, gl.TEXTURE_WRAP_S, gl.CLAMP_TO_EDGE);
          gl.texParameteri(gl.TEXTURE_2D, gl.TEXTURE_WRAP_T, gl.CLAMP_TO_EDGE);
          gl.uniform1f(at('u_strength'), featured ? 1 : 0.59);
          const time = at('u_time'),
            ptr = at('u_ptr'),
            touch = at('u_touch');
          let elapsed = 0;
          return {
            draw(dt, x, y, near) {
              elapsed += dt * pace.current * (featured ? 1 : 0.66);
              gl.uniform1f(time, elapsed);
              gl.uniform2f(ptr, x, y);
              gl.uniform1f(touch, near);
              gl.drawArrays(gl.TRIANGLES, 0, 3);
            },
            dispose() {
              gl.deleteTexture(texture);
            },
          };
        },
        { glass: true }
      );
      if (!stop) setFailed(true);
    };
    if (picture === glass) light();
    else {
      picture.onload = light;
      picture.onerror = () => setMissing(true);
      picture.src = src;
    }
    return () => {
      picture.onload = picture.onerror = null;
      stop?.();
    };
  }, [plain, featured, missing, src]);

  return (
    <span
      role="img"
      aria-label="Viventium AI"
      data-mark={plain ? 'picture' : 'liquid'}
      className={styles.mark}
      style={{ width: size, height: size }}
    >
      {missing ? null : plain ? (
        // eslint-disable-next-line @next/next/no-img-element
        <img
          ref={(img) => {
            if (img?.complete && !img.naturalWidth) setMissing(true); // (it failed before the page was awake)
          }}
          src={src}
          alt=""
          width={size}
          height={size}
          draggable={false}
          onError={() => setMissing(true)}
        />
      ) : (
        <canvas ref={canvas} style={{ width: size, height: size }} aria-hidden />
      )}
    </span>
  );
}
