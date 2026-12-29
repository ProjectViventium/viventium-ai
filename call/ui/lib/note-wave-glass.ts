export const glass = `#version 300 es
precision highp float;
precision highp sampler2D;
in vec2 st;
out vec4 pixel;
uniform sampler2D lines;
uniform vec4 params,surface;
uniform bool nativeGlass;
#define night (surface.x>.5)
#define palette surface.y
#define px surface.w
#define phase params.x
#define mass params.y
#define t params.z
#define turn params.w
float sq(float x){return x*x;}
float G(float x){return exp2(-1.442695*x*x);}
float sat(float x){return clamp(x,0.,1.);}
vec4 row(float u,int r){
 float j=sat(u)*float(textureSize(lines,0).x-1);
 int i=int(j);
 return mix(texelFetch(lines,ivec2(i,r),0),texelFetch(lines,ivec2(min(i+1,textureSize(lines,0).x-1),r),0),fract(j));
}
bool ginger;
vec3 white=vec3(1.),hot,warm,cold,shade,col;
void lay(vec3 pigment,float amount){col=mix(col,pigment,sat(amount));}
// A sheet turns in perspective. Separate the volume from its grazing highlights.
vec3 film(float a,float b,float y,float x,float v,float focus,float gain){
 float d=b-a;
 float aa=abs(d), thickness=smoothstep(.015,.51,aa);
 float aspect=sqrt(1.+sq(dFdx(a)/px)),asp2=sqrt(1.+sq(dFdx(b)/px));
 float af=px*.56*aspect+focus,bf=px*.56*asp2+focus;
 float coverage=abs(smoothstep(-af,af,y-a)-smoothstep(-bf,bf,y-b));
 float s=sat((y-a)*d/(d*d+.00042));
 float angle=v+.83*x+.42*cos(phase-4.*x+v);
 float shadow=.5+.5*sin(angle+2.7*s);
 float flow=s+.081*sin(4.5*s+angle)+.13*cos(5.7*x-v+1.5*s);
 float grazing=G((flow-.32-.19*cos(angle))/.117);
 float flank=G((flow-.74-.24*sin(2.31*x-v))/.24);
 float silk=.5+.5*cos(48.*flow+v*4.);
 float flare=G((flow-.34-.2*sin(angle))/.036);
 float edge=G((y-a)/(.011*aspect+af));
 float lip=G((y-b)/(.009*asp2+bf));
 vec3 pigment=mix(cold,warm,smoothstep(.26,.74,shadow));
 if(ginger)pigment=mix(cold,warm,smoothstep(.56,.965,shadow));
 vec3 lobe=mix(shade,pigment,.36+.65*shadow+.13*grazing);
 lobe=mix(lobe,hot,(.51*grazing+.14*flank+thickness*.14*silk)*(ginger?.72:.92));
 float roll=.24+.76*sq(cos(angle+1.33*x+1.13));
 float seam=(.16*lip+.46*edge)*roll;
 lay(mix(shade,pigment,.3),gain*(G((y-a)/(.046+af))*.11+G((y-b)/(.065+bf))*.08));
 float filmA=G((s-.26-.15*sin(x*5.-v+2.*s))/.084);
 float filmB=G((s-.65+.095*cos(x*3.+v))/.165);
 float silkEdge=G((s-.21-.15*sin(x*5.-v+2.*s))/.029);
 vec3 pearl=mix(warm,hot,(ginger?.25:.61)+.23*sin(1.9*x+v+2.8*s));
 vec3 base=mix(shade,warm,.32+.18*sin(5.*x+v));
 lobe=mix(lobe,pearl,.78*filmA+.31*filmB);
 lobe=mix(lobe,base,.59*G((s-.86)/.09));
 float fibers=smoothstep(.48,1.,silk)*thickness;
 float channel=G((s-.47-.16*sin(angle+2.*s))/.095);
 lobe=mix(lobe,shade,.31*channel+.19*fibers);
 lay(lobe,coverage*gain*(.74+.27*thickness+.12*flank-.19*channel));
 lay(pigment,gain*coverage*fibers*.34);
 lay(hot,coverage*gain*silkEdge*.65*thickness);
 // Delineate the turning edge with a narrow return of light.
 if(ginger){
   float fold=G((flow-.782)/.061)*thickness;
   lay(shade,.69*gain*fold*coverage);
   lay(hot,gain*coverage*.54*G((flow-.71)/.04));
 }
 lay(mix(shade,cold,.58),gain*(.37*lip+.39*edge)*(1.-roll*.78));
 vec3 beam=mix(pigment,hot,(ginger?.27:.72)*roll);
 return gain*beam*beam*(seam+coverage*thickness*(.33*flare+.083*grazing+.039*flank));
}
void main(){
 vec2 pos=vec2((2.*st.x-1.)*surface.z,2.*st.y-1.);
 vec2 q=abs(pos)-vec2(surface.z-.68,.32);
 float depth=.68-length(max(vec2(0),q))-min(0.,max(q.x,q.y));
 vec2 normal=sign(pos)*normalize(max(vec2(.0001),q));
 float rim=1.-smoothstep(.0,.24,depth);
 vec2 glass=pos-.128*rim*normal;
 float u=(st.x-.191)/.637,x=2.*u-1.,y=glass.y;
 vec4 h=row(u,0),r=row(u,1);
 float e=h.w, rot=r.x,wake=r.w;
 float left=1.-smoothstep(t-.012,t+.012,u);
 float gate=smoothstep(0.,.068,u)*(1.-smoothstep(.932,1.,u));
 float contact=G((u-t)/.028)*gate;
 float power=sat(1.72*mass);
 float openness=smoothstep(.002,.32,e+wake);
 float a=h.x,b=h.y,c=h.z;
 float d=.33*b+.49*c-wake*(.20+.22*sin(turn+2.9*x));
 ginger=palette>.5&&palette<1.5;
 if(palette<.5){
  // Champagne, graphite, the pale edge of brushed metal.
  hot=vec3(1.,.954,.819);warm=vec3(1.,.706,.305);cold=vec3(.30,.44,.567);
  shade=night?vec3(.173,.132,.097):vec3(.373,.293,.221);
 }else if(palette<1.5){
  // Pair warm vermilion with persimmon. Adapt the pigments to the paper first.
  hot=night?vec3(1.,.53,.345):vec3(.998,.633,.436);
  warm=night?vec3(.96,.325,.175):vec3(.967,.383,.216);
  cold=night?vec3(.832,.174,.108):vec3(.882,.213,.163);
  shade=night?vec3(.488,.105,.079):vec3(.719,.249,.176);
 }else{
  hot=white;warm=vec3(.84);cold=vec3(.54);shade=vec3(night?.116:.183);
 }
 float field=sin(turn-2.95*x+.64*c);
 float sky=.5+.5*sin(3.1*x+.84*y+turn+.75*rot);
 vec3 tint=mix(cold,warm,sky);
 float pool=G((glass.x-.51)/2.08)*G((y-.36*field)/.77);
 float root=(a+c)*.5;
 float roll=.48*sin(turn+3.4*x)+.24*rot;
 float fluid=G((x+.42*sin(turn))/.78)*G((y-roll)/(.20+.52*power));
 float core=G((x-.19*field)/.65)*G((y+roll)/.46);
 float cloud=G((y-.65*root)/(.225+.55*e+.26*wake))*G(x/.86);
 float caustic=G((y-root+.12)/(.132+.31*e))*(.5+.5*sin(turn-5.*x+3.7*y));
 col=night?vec3(.062,.064,.072):vec3(.989,.989,.993);
 lay(night?vec3(.18,.19,.209):vec3(.865,.873,.88),.34*G((y-.76)/.61));
 vec3 clearGlass=col;
 lay(tint,pool*(.019+.045*power));
 lay(mix(warm,hot,.38),fluid*(.025+.063*power));
 lay(cold,core*(.022+.047*power));
 lay(mix(warm,cold,.34),G((x-.32*field)/.73)*G((y+.38*field)/.68)*power*.048);
 lay(night?tint*.83:tint,cloud*(.018+.066*power));
 lay(warm,caustic*gate*e*.12);
 lay(mix(cold,shade,.56),gate*G((y-c-.06)/(.118+.17*wake))*wake*.20);
 // Elapsed time lives on the front fold. The remaining material is frosted.
 if(ginger)col=mix(clearGlass,col,night?.394:.185);
 vec3 backdrop=col;
 float volume=gate*(.046+.954*openness);
 vec3 light=film(c,d,y,x,turn+1.9+rot,.005,volume*.78);
 float twist=turn+.93*rot;
 light+=film(a,b,y,x,twist,.0015,volume);
 float lip=G((y-a)/(.012+px*sqrt(1.+sq(dFdx(a)/px))*.72));
 float join=G((a-c)/.104)*G((y-(a+c)*.5)/.070)*volume*smoothstep(.091,.57,e+wake);
 float arc=G((y-a)/(.029+.061*r.z));
 float energy=gate*(.34+.54*left+.12*openness);
 lay(mix(shade,cold,.6),gate*arc*(.16+.29*r.z));
 float trace=G((y-a)/(.016+px*.59));
 lay(night?hot:shade,gate*trace*(.064+.36*left));
 lay(night?tint:mix(shade,cold,.23),lip*energy*(night?.6:.93));
 // Braided currents stay inside the moving sheet. A syllable draws one
 // luminous thread into the next. Its tail keeps moving after the attack.
 float amp=gate*openness*smoothstep(.025,.20,abs(a-b));
 float loop=phase*.71-5.6*x+rot;
 float pulse=sq(.5+.5*cos(loop+.9*sin(loop*.5)));
 float strand=0.,flux=0.;
 for(int i=0;i<4;i++){
  float lane=float(i);
  float f=.46+.31*sin(3.18*x-.8*turn+.29*lane+rot*.52)+.053*(lane-1.5);
  float cy=mix(a,b,f);
  float w=.0038+px*.57*sqrt(1.+sq(dFdx(cy)/px));
  float flow=G((y-cy)/w)*amp;
  // A packet is made of many small, phase-locked particles. They accelerate
  // together, draw a current through the fold and return to the material.
  float train=.5+.5*cos(93.*u+lane*.72-6.*phase+2.7*rot);
  float group=G(sin(2.7*x-phase*.56+.23*lane+rot*.18)/.394);
  flux+=flow*group*(.26+.74*sq(train));
  strand+=flow*(.16+.84*sq(.5+.5*cos(loop+.63*lane)));
 }
 lay(mix(cold,shade,.45),amp*G((y-mix(a,b,.66))/.056)*.22);
 lay(mix(warm,hot,.4),strand*.43);
 light+=hot*hot*(strand*(night?.72:.46)+flux*(night?1.2:.82));
 // Add the lights in linear space. Two rays crossing produce a small white core.
 // Concentrate the light at the intersection, leaving the flanks colored.
 vec3 crossed=(warm*warm+cold*cold)*.62+hot*hot*.49;
 light+=crossed*join*.99+mix(hot,white,.51)*sq(join)*1.09;
 vec4 lift=row(u,2);
 float height=a+lift.x,trail=a+lift.y;
 float view=lift.z*gate;
 float w0=px*sqrt(1.+sq(dFdx(height)/px)),w1=px*sqrt(1.+sq(dFdx(trail)/px));
 float run=G((y-height)/(.009+.84*w0));
 float rain=G((y-trail)/(.006+.78*w1));
 float seam2=G((y-mix(height,trail,.18))/(.005+.61*w0));
 float canopy=G((y-height)/(.055+w0))+.42*G((y-trail)/(.05+w1));
 float span=abs(smoothstep(-w0,w0,y-height)-smoothstep(-w1,w1,y-trail));
 vec3 plasma=mix(cold,warm,.34+.34*rot+.31*lift.w);
 lay(mix(plasma,shade,night?.0:.56),view*(.19*span+.32*canopy+.82*run+.53*rain));
 float track=G((y-mix(height,trail,.5+.23*sin(loop)))/(.005+.64*w0));
 float braid=(run+.61*rain+.32*seam2+.32*track)*(.56+.44*pulse);
 float foot=G((y-height)/(.05+w0))*G(lift.x/.15);
 float flash=lift.w*(run+.29*canopy);
 light+=(plasma*plasma*braid*(night?1.68:.32)+hot*hot*(.57*braid+1.1*foot)*(night?1.:.42))*view;
 light+=flash*view*(hot*1.45+white*.26);

 light+=hot*lip*energy*(night?.10+.25*left:.34*openness);
 float dy=(y-a)/sqrt(1.+sq(dFdx(a)/px));
 float front=contact*G(dy/(.052+.032*openness));
 lay(shade,contact*G(dy/.113)*.29);
 light+=mix(hot,white,.68)*front*(.34+.76*openness);
 vec3 applied=1.-(1.-col*col)*exp(-light*(night?.83:1.13));
 col=sqrt(max(vec3(0),applied));
 vec3 frosted=vec3(dot(col,vec3(.23,.64,.13)));
 // Feather the reflected light over a much wider distance than the inlaid edge.
 float fieldLeft=1.-smoothstep(t-.117,t+.117,u);
 float lit=mix(fieldLeft,left,.78*G(dy/.066));
 col=mix(col,mix(frosted,backdrop,.49),gate*(1.-lit)*(ginger?.39:.53));
 // A time-resolved seam embedded on the top lip. The heard side is inlaid.
 vec3 line=night?mix(warm,white,.88):mix(shade,cold,.07);
 float bead=G(dy/(.012+.72*px));
 lay(line,left*gate*bead*(.97-.22*openness)*(1.-.86*join));
 float spent=gate*G(dy/.063)*left;
 lay(night?hot:shade,spent*.19*(1.-join));
 // Converging highlights form a narrow welded glint on the wet edge.
 float joinX=(u-t)*5.4;
 float luster=G(joinX/.091)*G(dy/.043)*gate;
 lay(night?warm:shade,front*(night?.33:.82));
 lay(white,front*.57);
 lay(night?white:mix(shade,cold,.14),G(joinX/.081)*G(dy/.091)*gate*.87);
 lay(white,luster*1.18);
 lay(white,G(joinX/.174)*G(dy/.022)*gate);
 // Keep the lit edge and the shaded side in the same family. Paper
 // lifts shadows. On charcoal the highlights roll off before they bleach.
 if(ginger){
   float f=gate*max(smoothstep(.086,.446,col.r-col.g),sat(front+join+view*run+strand*.38+bead*left));
   float b=smoothstep(.128,.893,dot(col,vec3(.36,.53,.11)));
   vec3 dye=night?mix(vec3(.588,.127,.091),vec3(1.,.438,.297),b):mix(vec3(.762,.233,.164),vec3(1.,.629,.415),b);
   dye.r+=.066*sin(3.14159*b);
   vec3 resin=mix(col,dye,night?.55:.41);
   if(night)resin=min(resin,vec3(1.,.594,.422));
   col=mix(col,resin,.94*f);
   col=mix(col,hot,.32*sat(flux+strand*.39));
 }
 // Glass rim and soft reflected light.
 float incidence=.5+.5*(normal.y*.76-normal.x*.5);
 float softbox=sq(.5+.5*cos(pos.x*1.12+pos.y*1.8+.43*sin(turn)));
 float edgeDark=G((depth-.097)/.084);
 vec3 edge=night?vec3(.46,.47,.48):vec3(.82,.817,.821);
 lay(mix(edge,tint,.16),rim*(.05+.128*incidence));
 lay(night?vec3(.02):vec3(.741,.743,.753),edgeDark*(night?.23-.15*softbox:.064-.055*softbox));
 lay(white,G((depth-.16)/.081)*softbox*(night?.09:.56));
 lay(white,G((depth-.023)/.029)*(.087+.33*softbox+.33*incidence)*(night?.52:1.));
 lay(white,G((depth-.01)/max(.009,px*.85))*(.28+.54*softbox)*(night?.68:1.));
 lay(tint,G((depth-.083)/.067)*softbox*(ginger?.03:.102)*power);
 if(palette>1.5)col=vec3(dot(col,vec3(.25,.65,.1)));
 float grain=fract(52.982*fract(dot(gl_FragCoord.xy,vec2(.06711,.005837))))-.5;
 // Let native glass show through outside the folds, including the soft rim.
 float alpha=nativeGlass?mix(.10+.22*rim,1.,smoothstep(.025,.18,length(col-clearGlass))):1.;
 pixel=vec4((col+grain*.004)*alpha,alpha);
}
`;
