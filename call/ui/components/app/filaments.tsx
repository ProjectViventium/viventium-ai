'use client';

import { useLayoutEffect, useRef } from 'react';
import { useTheme } from 'next-themes';
import { lightCanvas, useStill } from './light-canvas';

// Each point has a permanent address in a moving sheet. A few ride its
// leading edge, others drift out of focus on either side of the fold.
const FLOW = `#version 300 es
precision highp float;
precision highp int;
uniform float time, density, compact;
uniform vec2 size;
uniform vec3 hand;
out vec4 light;

float random(uint id){
  id ^= id >> 16;
  id *= 0x7feb352du;
  id ^= id >> 15;
  id *= 0x846ca68bu;
  return float(id ^ (id >> 16)) * (1. / 4294967296.);
}
float bell(float a){ return exp(-a*a); }

void main() {
  uint id=uint(gl_VertexID);
  float side=float(id&1u);
  float speed=random(id*7u+2u);
  float grain=random(id*7u+3u);
  float seed=random(id*7u+4u);
  float layer=random(id*7u+5u);
  float tilt=random(id*7u+6u);
  float t=time+side*1.83;
  float width=size.x*.5;
  float height=min(size.y, width*.74);
  float flow=mix(.047,.163,speed);
  float x=fract(random(id*7u+1u)+time*flow)*1.10-.085;
  // A travelling highlight is a sequence of samples along one current.
  // The tail follows the bend it actually passed, even under the hand.
  bool trace=id<640u;
  float tail=float((id/2u)%32u)/31.;
  float path=floor(float(id)/64.);
  if(trace){
    float lead=random(52u+id/64u);
    x=fract(lead+time*(.18+.055*random(id/64u))+side*.293)*1.1-.06-tail*.043;
    layer=.68;
    seed=mod(path,3.)*.401+.099;
    grain=.5;
  }
  // Three continuous caustics trace the folds in the sheet. The samples
  // use the very same displacement as the moving flecks above them.
  float steps=ceil(width*1.24);
  float sampleId=floor((float(id)-640.)*.5);
  bool silk=!trace && sampleId<3.*steps;
  if(silk) {
    x=mod(sampleId,steps)/steps;
    seed=.099+.401*floor(sampleId/steps);
    grain=.5;
    layer=.1;
  }
  float X=mix(x,2.-x,side)*.5;
  float u=x*clamp(width/690.,.70,1.35);

  // Two counter-rotating folds in a common current. Depth controls
  // perspective, the circle of confusion and which flank catches light.
  float a=6.65*u-t*.56+.48*sin(4.2*u+t*.51)+1.05*side;
  float b=9.3*u+t*.68+.73*sin(a*.75);
  float k=2.*seed-1.;
  float crest=step(.58,layer);
  float band=step(.92,layer);
  float edge=floor(tilt*4.99)*.401-.8;
  k=mix(k,edge+.028*k,crest);
  if(trace) k=2.*seed-1.;
  float core=1.-smoothstep(.008,.034,abs(k-edge));
  float haze=mix(.012,.214,band);
  float drift=(grain-.5)*haze;
  float angle=b+.48*k+.48*sin(a+1.2*k);
  float breadth=(.197+.042*sin(4.*u+t*.51))*(1.-x*.49);
  float z=k*sin(angle);
  float twist=breadth*k*cos(angle);
  float eddy=.032*sin(a*1.84-t*.23+2.*k);
  float center=.098*sin(a)+.051*cos(1.45*a+t*.41);
  float y=(center+twist+eddy+drift*(1.+sin(6.28*seed+t*.62)))*(1.+.14*z);
  y*=1.-.40*smoothstep(.58,1.,x);
  float level=mix(85.,110.,smoothstep(200.,510.,width));
  float centerline=mix(min(level,size.y*.45)-.14*x*height, size.y*.5,compact);
  float Y=(centerline+y*height)/size.y;
  vec2 pos=vec2(X,Y);
  vec2 delta=(pos-hand.xy)*size/vec2(139.,96.);
  float touch=exp(-dot(delta,delta)*1.22)*hand.z;
  pos.y+=touch*(.21*delta.y+.08*z+.047*sin(4.*delta.x-time*2.))*height/size.y;
  pos.x-=touch*(.14*delta.x+.24*delta.y)*height/size.x;

  // A narrow crest of light travels faster than the material. Near it
  // the smaller grains resolve, then dissolve into the wake.
  float wave=fract(.87*x-.211*t+.047*k+.018*sin(b));
  float flash=bell((wave-.52)*11.)+.44*bell((wave-.41)*5.);
  float fold=pow(abs(sin(angle+.24)),5.);
  float glint=pow(.5+.5*sin(time*(1.25+2.*grain)+tilt*137.),4.);
  float hot=step(.979,grain);
  float focus=bell((z-.14)*1.8);
  float diffuse=(1.-focus)*(.78+1.05*band);
  float lightness=(.31+.58*focus+.76*fold+1.25*flash+.24*glint+touch*.84);
  float margin=abs(.5-pos.x)*size.x;
  float clear=smoothstep(min(61.,width*.50),min(185.,width*.78),margin);
  clear*=1.-(1.-compact)*smoothstep(.6,.80,Y)*(1.-smoothstep(130.,245.,margin));
  float envelope=clear*(.27+.73*smoothstep(-.05,.32,x));
  float radius=1.24+.66*tilt+.35*focus+1.55*diffuse+hot*(1.1+1.85*glint);
  float alpha=(.151+.12*core+.54*hot)*lightness/(1.+diffuse*1.86);
  if (tilt<.13 && !trace && !silk) {
    radius=14.+9.*seed;
    alpha=(.004+.012*flash+.005*fold+.01*touch)*lightness;
  }
  if(trace) {
    float strength=sin(path*3.81+t*.84)*.38+.59;
    alpha=strength*(1.-tail)*.83;
    radius=1.98+4.3*bell(11.*tail)-tail;
    focus=1.;
    hot=1.-tail;
  }
  if(silk) {
    float catchLight=bell(1.26*sin(3.4*u-2.*k-t*.77));
    alpha=(.032+.22*catchLight+.19*flash+.15*touch)*(.68+.34*z);
    radius=2.06;
    hot=0.;
    focus=.56;
  }
  light=vec4(envelope*min(.96,alpha),focus,hot,flash);
  gl_PointSize=max(1.65,density*radius*(1.+.14*z));
  gl_Position=vec4(pos.x*2.-1.,1.-pos.y*2.,0.,1.);
}
`;
const PEARL = `#version 300 es
precision highp float;
uniform float dark;
in vec4 light;
out vec4 colour;
void main(){
  vec2 p=gl_PointCoord*2.-1.;
  float r=dot(p,p);
  float soft=exp(-r*3.6);
  float intensity=light.x*soft*(1.+light.z*(2.25*exp(-r*13.)-.48));
  vec3 silver=mix(vec3(.39,.56,.82),vec3(.85,.939,1.),min(1.,.64*light.y+.52*light.z+.34*light.w));
  vec3 ink=mix(vec3(.38,.46,.59),vec3(.16,.226,.32),light.y);
  float alpha=min(1.,intensity*mix(.71,1.23,dark));
  colour=vec4(mix(ink,silver,dark)*alpha,alpha);
}
`;

export function Filaments({
  dark: override,
  compact = false,
  phase = 0,
}: {
  dark?: boolean;
  compact?: boolean;
  phase?: number;
}) {
  const { resolvedTheme } = useTheme();
  const dark = override ?? resolvedTheme === 'dark';
  const canvas = useRef<HTMLCanvasElement>(null);
  const still = useStill();
  const elapsed = useRef(0);
  useLayoutEffect(() => {
    const c = canvas.current;
    if (!c || still === undefined) return;
    return lightCanvas(
      c,
      FLOW,
      PEARL,
      (gl, at) => {
        const size = at('size'),
          density = at('density'),
          hand = at('hand'),
          time = at('time');
        gl.enable(gl.BLEND);
        gl.blendFunc(gl.ONE, gl.ONE_MINUS_SRC_ALPHA);
        gl.uniform1f(at('dark'), Number(dark));
        gl.uniform1f(at('compact'), Number(compact));
        let count = 0;
        return {
          resize(w, h) {
            count = Math.min(52000, w * (compact ? 11 : 21));
            gl.uniform2f(size, w, h);
            gl.uniform1f(density, c.width / w);
          },
          draw(dt, x, y, near) {
            elapsed.current += dt * (compact ? 0.67 : 1);
            gl.clear(gl.COLOR_BUFFER_BIT);
            gl.uniform3f(hand, x, y, near);
            gl.uniform1f(time, (still ? 1.8 : elapsed.current) + phase);
            gl.drawArrays(gl.POINTS, 0, count);
          },
        };
      },
      { still, compact }
    );
  }, [dark, phase, compact, still]);
  return <canvas className="flux" ref={canvas} aria-hidden="true" />;
}
