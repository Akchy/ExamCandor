"use strict";
// The public first page: the owl, the dial and the four steps. The exam, the students and the screens on it are made up.
{
const $ = (s, r = document) => r.querySelector(s), $$ = (s, r = document) => [...r.querySelectorAll(s)];
const still = matchMedia("(prefers-reduced-motion:reduce)").matches, clamp = (x, a = 0, b = 1) => Math.min(b, Math.max(a, x)), mix = (a, b, k) => a + (b - a) * k, ease = x => { x = clamp(x); return x * x * (3 - 2 * x); };
const clock = s => `${Math.floor(s / 3600)}:${String(Math.floor(s / 60) % 60).padStart(2, "0")}:${String(Math.floor(s) % 60).padStart(2, "0")}`;

/* The mouse, smoothed. When nobody moves it, it wanders by itself, so that phones show the same thing */
const M = { x: innerWidth * .6, y: innerHeight * .4, tx: innerWidth * .6, ty: innerHeight * .4, vx: 0, vy: 0, last: -1e9, press: 0, idle: true };
const frames = []; let was = 0, asked = false;
function each(el, fn) { const f = { fn, on: true }; new IntersectionObserver(es => f.on = es.at(-1).isIntersecting).observe(el); frames.push(f); }
function frame(now) {
  asked = false; const dt = Math.min(.05, Math.max(.001, (now - was) / 1000)), t = still ? 1 : now / 1000; was = now;
  M.idle = now - M.last > 5000;
  if (M.idle && !still) { M.tx = innerWidth * (.5 + .3 * Math.sin(t * .6)); M.ty = innerHeight * (.45 + .22 * Math.sin(t * .85 + 1)); }
  const k = still ? 1 : 1 - Math.exp(-dt * 9), ox = M.x, oy = M.y; M.x += (M.tx - M.x) * k; M.y += (M.ty - M.y) * k; M.vx = (M.x - ox) / dt; M.vy = (M.y - oy) / dt; M.press *= Math.exp(-dt * 4);
  for (const f of frames) if (f.on) f.fn(t, dt);
  if (!still) next();
}
function next() { if (!asked) { asked = true; requestAnimationFrame(frame); } }
for (const e of ["pointermove", "pointerdown"]) addEventListener(e, ev => { M.tx = ev.clientX; M.ty = ev.clientY; M.last = performance.now(); if (e === "pointerdown" && !still) M.press = 1; next(); }, { passive: true });
for (const e of ["scroll", "resize"]) addEventListener(e, next, { passive: true }); addEventListener("load", next);
/* How far a tall section with a fixed screen in it has been scrolled, 0 to 1 */
const through = el => { const r = el.getBoundingClientRect(); return clamp(-r.top / Math.max(1, r.height - innerHeight)); };

/* Buttons lean towards the mouse. Not the one in the header: it would cover "Log in" */
const leaning = $$(".part .btn").map(el => ({ el, x: 0, y: 0 }));
each(document.body, () => { if (still || M.idle) return; for (const b of leaning) { const r = b.el.getBoundingClientRect(); if (r.bottom < -99 || r.top > innerHeight + 99) continue; const dx = M.x - (r.left + r.width / 2 - b.x), dy = M.y - (r.top + r.height / 2 - b.y), near = Math.abs(dx) < r.width / 2 + 50 && Math.abs(dy) < r.height / 2 + 50; b.x += ((near ? dx * .28 : 0) - b.x) * .18; b.y += ((near ? dy * .35 : 0) - b.y) * .18; b.el.style.transform = `translate(${b.x.toFixed(1)}px,${b.y.toFixed(1)}px)`; } });

/* A picture made by the graphics card. It gets coarser by itself on a slow computer. heavy: even the coarsest is slow */
let heavy = false;
function shader(cv, frag) {
  const g = cv.getContext("webgl", { alpha: true, antialias: false }); if (!g) return null;
  const p = g.createProgram(); for (const [k, s] of [[g.VERTEX_SHADER, "attribute vec2 a;void main(){gl_Position=vec4(a,0.,1.);}"], [g.FRAGMENT_SHADER, "precision highp float;uniform vec2 r;uniform float t;" + frag]]) { const o = g.createShader(k); g.shaderSource(o, s); g.compileShader(o); if (!g.getShaderParameter(o, g.COMPILE_STATUS)) console.error(g.getShaderInfoLog(o)); g.attachShader(p, o); }
  g.linkProgram(p); g.useProgram(p); g.bindBuffer(g.ARRAY_BUFFER, g.createBuffer()); g.bufferData(g.ARRAY_BUFFER, new Float32Array([-1, -1, 3, -1, -1, 3]), g.STATIC_DRAW); g.enableVertexAttribArray(0); g.bindAttribLocation(p, 0, "a"); g.vertexAttribPointer(g.getAttribLocation(p, "a"), 2, g.FLOAT, false, 0, 0);
  const at = {}; let scale = Math.min(devicePixelRatio, innerWidth > 860 ? 1.5 : 2), slow = 16, last = 0;
  return values => {
    const now = performance.now(); if (last && now - last < 400) slow = slow * .92 + (now - last) * .08; last = now; if (slow > 26 && scale > .45) { scale *= .8; slow = 16; } heavy = scale <= .45 && slow > 34;
    const w = Math.round(cv.clientWidth * scale), h = Math.round(cv.clientHeight * scale); if (cv.width !== w || cv.height !== h) { cv.width = w; cv.height = h; g.viewport(0, 0, w, h); }
    for (const [n, v] of Object.entries({ r: [w, h], ...values })) { const l = at[n] ??= g.getUniformLocation(p, n), a = [].concat(v); g[`uniform${a.length}f`](l, ...a); } g.drawArrays(g.TRIANGLES, 0, 3);
  };
}

/* The owl's face, flat, with eyes that follow the mouse */
const owlEyes = (fill = "#fff", pupil = "#14213d") => [21.5, 42.5].map(x => `<circle cx="${x}" cy="30" r="10" fill="${fill}"/><circle class="pupil" cx="${x}" cy="30" r="4.8" fill="${pupil}"/>`).join("");
function stare(svg, x = M.x, y = M.y) { const r = svg.getBoundingClientRect(), v = svg.viewBox.baseVal, u = r.width / v.width; $$(".pupil", svg).forEach((p, i) => { const ex = i ? 42.5 : 21.5, dx = x - (r.left + (ex - v.x) * u), dy = y - (r.top + (30 - v.y) * u), d = Math.hypot(dx, dy) || 1, f = Math.min(4.4, d / u); p.setAttribute("cx", (ex + dx / d * f).toFixed(2)); p.setAttribute("cy", (30 + dy / d * f).toFixed(2)); }); }

const T = (x, y, s, size = 17, more = "") => `<text x="${x}" y="${y}" font-size="${size}" fill="#20242c" ${more}>${s}</text>`;
const R = (x, y, w, h, fill, r = 0, more = "") => `<rect x="${x}" y="${y}" width="${w}" height="${h}" rx="${r}" fill="${fill}" ${more}/>`;
const L = (x, y, ws, fill = "#d5d9e0", gap = 21) => ws.map((w, i) => R(x, y + i * gap, w, 9, fill, 4.5)).join("");
const browser = (tabs, on, url, page) => R(0, 0, 800, 450, "#fff") + R(0, 0, 800, 40, "#d9dde5") + tabs.map((t, i) => R(10 + i * 168, 8, 162, i === on ? 40 : 28, i === on ? "#fff" : "#c8cdd8", 7) + T(22 + i * 168, 28, t, 14)).join("")
  + R(0, 40, 800, 38, "#fff") + R(14, 45, 772, 28, "#eef0f4", 14) + T(30, 64, url, 14, 'fill-opacity=".7"') + R(0, 78, 800, 1, "#dfe2e8") + page;
const bold = 'font-weight="600"', white = 'class="pale"', quiet = 'fill-opacity=".65"';
const quiz = R(0, 79, 200, 371, "#f3f4f7") + [1, 2, 3, 4, 5, 6].map((n, i) => R(20, 98 + i * 46, 160, 36, n === 4 ? "#2c5cab" : "#fff", 7) + T(34, 122 + i * 46, "Question " + n, 15, n === 4 ? white : "")).join("")
  + T(232, 126, "Question 4", 26, bold) + T(232, 162, "Which hosts can reach the server at 10.0.4.20?") + T(232, 187, "Explain your answer.") + R(232, 212, 530, 140, "#fff", 8, 'stroke="#c3c9d4"') + T(248, 242, "The hosts in 10.0.4.0/26, because", 16) + L(248, 260, [420, 310]) + R(232, 372, 120, 42, "#2c5cab", 8) + T(262, 399, "Submit", 16, white);
const paper = (name, x = 0) => R(x, 79, 800 - x, 371, "#5c626d") + R(180 + x / 2, 98, 440, 352, "#fff") + T(212 + x / 2, 142, name, 23, bold) + L(212 + x / 2, 166, [370, 350, 376, 240]) + R(212 + x / 2, 262, 376, 92, "#eef0f4", 6) + L(212 + x / 2, 374, [360, 376, 300]);
const found = [["Subnet masks explained", 330], ["Practice: divide a network", 290], ["IP address calculator", 340]];
const results = (y, n) => found.slice(0, n).map(([t, w], i) => T(60, y + i * 84, t, 19, 'class="blue-text"') + L(60, y + 14 + i * 84, [w + 200, w + 80])).join("");
const search = R(60, 94, 520, 36, "#fff", 18, 'stroke="#c3c9d4"') + T(80, 118, "how many hosts in a /26 network", 16);
const S = {
  quiz: () => browser(["Exam", "Lecture notes.pdf"], 0, "exam.example/networks-final", quiz),
  notes: () => browser(["Exam", "Lecture notes.pdf"], 1, "file:///Documents/Lecture notes.pdf", paper("Lecture 7: Addressing")),
  shell: () => R(0, 0, 800, 450, "#171c27") + R(0, 0, 800, 34, "#2b3242") + [18, 38, 58].map(x => `<circle cx="${x}" cy="17" r="6" fill="#59637a"/>`).join("") + ["$ ping -c 3 10.0.4.20", "64 bytes from 10.0.4.20: time=0.41 ms", "64 bytes from 10.0.4.20: time=0.38 ms", "64 bytes from 10.0.4.20: time=0.40 ms", "3 packets sent, 3 received", "", "$ ip route", "10.0.4.0/26 dev eth0", "default via 10.0.4.1", "", "$ _"].map((s, i) => `<text x="26" y="${70 + i * 32}" font-size="18" font-family="ui-monospace,monospace" fill="${s[0] === "$" ? "#fff" : "#a9d8b8"}">${s}</text>`).join(""),
  bot: () => browser(["Exam", "Lecture notes.pdf", "ChatGPT"], 2, "chatgpt.com", R(0, 79, 170, 371, "#f3f4f7") + L(20, 106, [120, 100, 130, 90], "#d5d9e0", 28) + R(380, 104, 380, 46, "#dfe9f8", 22) + T(402, 133, "Which hosts can reach 10.0.4.20?") + T(210, 196, "The server is in the network 10.0.4.0/26.") + T(210, 224, "It can be reached by 10.0.4.1 to 10.0.4.62.") + L(210, 250, [510, 470, 500, 330]) + R(210, 380, 550, 46, "#eef0f4", 23) + T(234, 409, "Ask anything", 16, quiet)),
  mail: () => browser(["Exam", "Lecture notes.pdf", "Inbox"], 2, "mail.example/inbox", R(0, 79, 236, 371, "#f3f4f7") + ["Exam office", "Library", "Sports club", "Course news"].map((s, i) => R(0, 79 + i * 74, 236, 73, i ? "#f3f4f7" : "#dfe9f8") + T(20, 109 + i * 74, s, 16, bold) + L(20, 124 + i * 74, [170 - i * 14])).join("") + T(270, 126, "Correction to question 4", 24, bold) + T(270, 156, "From: Exam office. To: everyone in the exam", 15, quiet) + T(270, 206, "Please read 10.0.4.20 instead of 10.0.4.200.") + T(270, 234, "You do not need to reply.") + L(270, 262, [430, 300])),
  over: () => browser(["Exam", "how many hosts…"], 1, "search.example/?q=how+many+hosts+in+a+/26+network", search + R(60, 146, 680, 160, "#e9effb", 12) + T(82, 178, "AI Overview", 18, bold) + T(82, 212, "A /26 network has 64 addresses. Two are reserved,") + T(82, 238, "so 62 hosts can use it.") + L(82, 256, [560, 420]) + results(342, 2)),
  chatTab: () => browser(["Exam", "WhatsApp"], 0, "exam.example/networks-final", quiz),
  chat: () => browser(["Exam", "WhatsApp"], 1, "web.whatsapp.com", R(0, 79, 236, 371, "#f3f4f7") + ["Sam", "Study group", "Family"].map((s, i) => R(0, 79 + i * 74, 236, 73, i ? "#f3f4f7" : "#dcefe2") + `<circle cx="36" cy="${115 + i * 74}" r="19" fill="#c3cad6"/>` + T(68, 121 + i * 74, s, 16, bold)).join("") + R(236, 79, 564, 371, "#efeae2") + R(262, 112, 330, 46, "#fff", 12) + T(280, 141, "what did you get for question 4?") + R(500, 178, 270, 46, "#d5f2cd", 12) + T(518, 207, "62 hosts, network /26") + R(262, 244, 130, 46, "#fff", 12) + T(280, 273, "thanks!!") + R(262, 388, 510, 44, "#fff", 22) + T(284, 416, "Type a message", 16, quiet)),
};
const draw = name => `<svg viewBox="0 0 800 450" font-family="Inter,sans-serif">${S[name]()}</svg>`;



for (const w of $$(".wipe")) {
  w.innerHTML = `${draw("chatTab")}<div class="after">${draw("chat")}</div><i></i><input type="range" min="4" max="96" value="55" aria-label="Compare the two screens">`;
  const input = $("input", w), cut = v => { v = clamp(v, 4, 96); w.style.setProperty("--cut", v + "%"); input.value = v; };
  w.addEventListener("pointermove", e => { const r = w.getBoundingClientRect(); cut((e.clientX - r.left) / r.width * 100); }); input.addEventListener("input", () => cut(Number(input.value)));
}
const paint = shader($("#owl canvas"), `
uniform vec2 m,o; uniform vec3 bg; const vec3 ow=vec3(.16,.34,.78),ir=vec3(1.,.70,.10),bk=vec3(1.,.62,.10); uniform float s,b,q,y0;
mat2 R(float a){float c=cos(a),d=sin(a);return mat2(c,-d,d,c);}
float sm(float a,float b,float k){float h=clamp(.5+.5*(b-a)/k,0.,1.);return mix(b,a,h)-k*h*(1.-h);}
float el(vec3 p,vec3 r){float a=length(p/r),c=length(p/(r*r));return a*(a-1.)/c;}
float cap(vec3 p,vec3 a,vec3 b,float r1,float r2){vec3 pa=p-a,ba=b-a;float h=clamp(dot(pa,ba)/dot(ba,ba),0.,1.);return length(pa-ba*h)-mix(r1,r2,h);}
vec3 hd(vec3 p){p.y-=.35;p.yz=R(m.y*.42)*p.yz;p.xz=R(-m.x*.85-y0)*p.xz;p.xy=R(m.x*.10)*p.xy;return p;}
vec2 un(vec2 a,vec2 b){return a.x<b.x?a:b;}
vec2 map(vec3 p){
  p.y/=1.-q*.10; vec3 w=p; w.xz=R(-m.x*.22-y0*.6)*w.xz; float ax=abs(w.x);
  float body=el(w-vec3(0,-1.35,0),vec3(.98,1.25,.88)); vec3 a=vec3(ax,w.yz)-vec3(.93,-1.30,-.02); a.xy=R(-.16)*a.xy; float wing=el(a,vec3(.24,.92,.58));
  vec2 d=vec2(sm(body,wing,.06),wing<body?2.:1.); d=un(d,vec2(el(w-vec3(0,-1.28,.22),vec3(.70,.98,.76)),3.));
  vec3 h=hd(p); vec3 u=vec3(abs(h.x),h.yz);
  float head=el(h,vec3(1.06,.84,.84)); head=sm(head,cap(u,vec3(.60,.42,.05),vec3(1.0,1.02,-.06),.26,.03),.20);
  d=vec2(sm(d.x,head,.10),head<d.x?1.:d.y);
  float disc=el(u-vec3(.43,.02,.52),vec3(.50,.50,.37)); d=un(d,vec2(disc,4.));
  d=un(d,vec2(length(u-vec3(.43,.04,.66))-.335,5.));
  vec3 k=h-vec3(0,-.26,.96); k.yz=R(-.35)*k.yz; d=un(d,vec2(el(k,vec3(.125,.25,.15)),6.));
  vec3 f=vec3(ax,w.yz)-vec3(.38,-2.42,.72); f.x=abs(f.x)-.0; d=un(d,vec2(cap(vec3(abs(abs(f.x)-.09),f.yz),vec3(.0,0.,0.),vec3(.03,-.06,.26),.095,.07),6.));
  return d;
}
vec3 env(vec3 d){float a=smoothstep(.72,.80,d.y+.25*d.x);vec3 c=mix(bg*.75+.02,vec3(1.),smoothstep(-.3,1.,d.y)*.45);float box=smoothstep(.34,.30,abs(d.x+.42))*smoothstep(.24,.20,abs(d.y-.52));return c*.55+vec3(1.15)*box*step(0.,d.z)+a*.25;}
void main(){
  vec2 p=((2.*gl_FragCoord.xy-r)/r.y-o)/s; vec3 ro=vec3(0,0,7.),rd=normalize(vec3(p,-3.4)); float z=4.8,px=2./(r.y*s*3.4),mn=9.; vec2 hit=vec2(0.); vec3 best=ro+rd*7.; bool ok=false;
  if(abs(p.x)<1.9&&p.y<1.95){for(int i=0;i<72;i++){vec3 x=ro+rd*z;hit=map(x);float e=hit.x/(z*px);if(e<mn){mn=e;best=x;}if(hit.x<.0016){ok=true;best=x;break;}z+=hit.x*.86;if(z>9.5)break;}}
  float al=ok?1.:clamp(1.-mn,0.,1.); if(al<=0.){gl_FragColor=vec4(0.);return;}
  vec3 x=best; float id=map(x).y; vec2 e=vec2(.0012,-.0012); vec3 N=normalize(e.xyy*map(x+e.xyy).x+e.yyx*map(x+e.yyx).x+e.yxy*map(x+e.yxy).x+e.xxx*map(x+e.xxx).x);
  vec3 L=normalize(vec3(-.55,.85,.75)); float df=clamp(dot(N,L),0.,1.),fr=pow(1.-clamp(dot(N,-rd),0.,1.),3.2);
  float sh=1.; {float d=.05; for(int i=0;i<10;i++){float g=map(x+N*.02+L*d).x; sh=min(sh,9.*g/d); d+=clamp(g,.04,.25);} sh=clamp(sh,.25,1.);}
  float ao=clamp(map(x+N*.16).x/.16,.25,1.);
  vec3 c=(ow*.72); float gl=.35;
  if(id<1.5){vec3 h=hd(x); if(x.y>-.42){float v=sin(h.y*26.+cos(h.x*15.)*1.4);c=mix(c,(ow*1.13),.35+.25*v);}}
  else if(id<2.5){float v=sin((x.y+abs(x.x)*.3)*17.);c=mix((ow*.40),(ow*.88),smoothstep(-.2,.5,v));}
  else if(id<3.5){vec3 w=x;w.xz=R(-m.x*.22-y0*.6)*w.xz;float row=floor(w.y*6.5),cx=fract(w.x*5.+.5*mod(row,2.))-.5,cy=fract(w.y*6.5);float sc=smoothstep(.03,.0,abs(length(vec2(cx,cy*.8-.55))-.46)-.02)*step(cy,.75);c=mix(vec3(.93,.90,.82),(ow*.88),sc*.85);gl=.12;}
  else if(id<4.5){vec3 h=hd(x);vec2 u=vec2(abs(h.x)-.43,h.y-.02);float ray=sin(atan(u.y,u.x)*30.);c=mix(vec3(.96,.93,.86),vec3(.80,.83,.88),.5+.5*ray);c=mix(c,(ow*1.2),smoothstep(.43,.49,length(u)));gl=.1;}
  else if(id<5.5){vec3 h=hd(x);vec3 v=normalize(vec3((h.x<0.?h.x+.43:h.x-.43),h.y-.04,h.z-.66));vec3 g=normalize(vec3(m.x*.42,m.y*.40,1.));float a=acos(clamp(dot(v,g),-1.,1.));
    c=mix(ir,ir*vec3(.88,.50,.35),smoothstep(.42,.92,a));c*=.86+.14*sin(atan(v.y-g.y,v.x-g.x)*40.);c=mix(c,vec3(.98),smoothstep(.96,1.0,a));c=mix(vec3(.01,.015,.035),c,smoothstep(.50+.03*sin(t*1.4),.53+.03*sin(t*1.4),a));gl=mix(.22,.8,smoothstep(.45,.6,a));
    c+=vec3(1.)*smoothstep(.12,.09,length(v-normalize(g+vec3(-.32,.34,0.))))*.95; float lid=mix(1.2,-1.1,b); if(v.y>lid){c=(ow*1.);gl=.2;} sh=max(sh,.75);}
  else {c=bk;gl=.5;}
  c*=c; vec3 k=c*(.42*ao*(vec3(.72)+bg*.6)+1.55*df*sh)+env(reflect(rd,N))*(gl*.35*ao+fr*.55*gl)+(bg*.8+.22)*fr*.4;
  k=k/(1.+k*.22); gl_FragColor=vec4(pow(k,vec3(.4545)),1.)*al;
}`);
/* Where the owl cannot be drawn, or makes the page slow, a picture of it takes its place. Only then is the picture loaded */
let photo = null, crawl = 0, before = performance.now();
function freeze() { if (photo) return; photo = new Image(); photo.alt = ""; photo.src = "/static/owl.webp"; photo.decode().then(() => { $("#owl canvas").style.display = "none"; $("#owl").append(photo); next(); }, () => {}); }
function put({ o, s }) { const w = owl.clientWidth, h = owl.clientHeight, z = 1.5 * s * h; photo.style.width = `${z.toFixed(1)}px`; photo.style.transform = `translate(${(w / 2 + o[0] * h / 2 - z / 2).toFixed(1)}px,${(h / 2 - o[1] * h / 2 - z / 2).toFixed(1)}px)`; }
if (!paint) freeze();
/* On a computer: where the owl is in each part of the page: x, y, size, turned, and the colour behind it */
const parts = $$(".part"), dark = [12, 18, 38], deep = [24, 36, 79], night = [7, 10, 21];
const spots = [[0, -.27, .66, 0, dark], [-1.12, -.50, .46, .1, deep], [.92, -.02, .56, -.12, dark], [-.92, -.02, .56, .12, deep], [1.08, -.12, .60, -.12, dark], [-.92, -.02, .56, .12, deep], [1.08, -.12, .60, -.12, dark], [1.08, -3.2, .60, 0, night]];
/* Each line of the title is as wide as fits, and grows towards the mouse */
const lines = $$("h1 span"), fits = [100, 100];
function fit() { lines.forEach((l, j) => { l.style.display = "inline-block"; const room = l.parentNode.clientWidth; let a = 50, b = 150; for (let n = 0; n < 9; n++) { const c = (a + b) / 2; l.style.setProperty("--s", c + "%"); if (l.offsetWidth > room) b = c; else a = c; } fits[j] = a; l.style.display = ""; }); }
document.fonts.ready.then(() => { fit(); addEventListener("resize", fit); });
/* On a phone the owl stays with the page: large under the first text, then looking over the edge of a picture.
   Its canvas is only as big as that place, so it scrolls with the page and the picture's edge cuts it off */
const owl = $("#owl"), places = [{ el: $(".first .low"), size: .64, x: .5, turn: 0 }, { el: $(".wipe"), size: .46, x: .66, turn: -.1, over: true }, { el: $("#scene"), size: .46, x: .34, turn: .1, over: true }];
let place = 0, up = 0;
function perch(t, dt) {
  const mid = p => { const r = p.el.getBoundingClientRect(); return Math.abs((p.over ? r.top : r.bottom + innerWidth * .6) - innerHeight / 2); }, best = places.reduce((b, p, i) => mid(p) < mid(places[b]) ? i : b, 0);
  let r = owl.getBoundingClientRect(); const away = r.bottom < 0 || r.top > innerHeight;
  if (best !== place && (away || still || (places[place].over && up < .02))) { place = best; up = 0; }
  const p = places[place], z = innerWidth * p.size, box = p.el.getBoundingClientRect(), h = z * (p.over ? .98 : 2.25), top = p.over ? box.top - h : box.bottom + 14;
  owl.style.cssText = `position:absolute;inset:auto;left:0;top:${Math.round(top + scrollY)}px;height:${Math.round(h)}px`;
  r = owl.getBoundingClientRect(); const show = best === place && r.top < innerHeight * .8 && r.bottom > 60; up = still ? 1 : up + ((show || !p.over ? 1 : 0) - up) * (1 - Math.exp(-dt * 7));
  const cx = innerWidth * p.x, cy = z * (.76 + (p.over ? 1 - up : 0)) + (still ? 0 : Math.sin(t * 1.1) * 3);
  Object.assign(at, { x: (2 * cx - innerWidth) / h, y: 1 - 2 * cy / h, s: 2 * z / h, t: p.turn }); return { seen: r.bottom > 0 && r.top < innerHeight, cx, cy: r.top + cy - z * .18 };
}
const at = { x: 0, y: -2, s: .5, t: 0 }; let shut = 0, sq = 0, gx = 0, gy = 0;
each(document.body, (t, dt) => {
  const big = innerWidth > 860;
  /* which part is in the middle of the screen, and how far on the way to the next */
  let i = 0, k = 0; const mids = parts.map(p => { const r = p.getBoundingClientRect(); return [r.top, r.bottom]; }); for (let j = 0; j < mids.length; j++) if (mids[j][0] < innerHeight * .75) i = j;
  k = ease((innerHeight * .75 - mids[i][0]) / (innerHeight * .6)); const from = spots[Math.max(0, i - 1)], to = spots[i]; if (!i) k = 1;
  const go = still ? 1 : 1 - Math.exp(-dt * 5), wide = innerWidth / innerHeight, X = v => v * Math.min(1, wide / 1.75);
  let spot = null; if (big) { if (owl.style.cssText) owl.style.cssText = ""; at.x += (mix(X(from[0]), X(to[0]), k) - at.x) * go; at.y += (mix(from[1], to[1], k) + (still ? 0 : Math.sin(t * 1.1) * .012) - at.y) * go; at.s += (mix(from[2], to[2], k) - at.s) * go; at.t += (mix(from[3], to[3], k) - at.t) * go; } else spot = perch(t, dt);
  const rgb = from[4].map((c, j) => Math.round(mix(c, to[4][j], k))).join(","); document.body.style.backgroundColor = `rgb(${rgb})`;
  const hx = spot ? spot.cx : at.x * innerHeight / 2 + innerWidth / 2, hy = spot ? spot.cy : innerHeight * (.5 - (at.y + .35 * at.s) / 2); gx += (clamp((M.x - hx) / innerWidth * 1.7, -1, 1) - gx) * go * 1.3; gy += (clamp((hy - M.y) / innerHeight * 1.5, -.9, .8) - gy) * go * 1.3;
  const blink = M.press > .35 || (!still && t % 5.3 < .13) ? 1 : 0; shut += (blink - shut) * Math.min(1, dt * 28); sq += (M.press - sq) * .3;
  const since = performance.now(); crawl = !still && since - before > 120 ? crawl + 1 : 0; before = since; if (crawl >= 5 || heavy) freeze();
  const show = photo?.isConnected ? put : paint; if (show && (!spot || spot.seen)) show({ t, m: [gx, gy], o: [at.x, at.y], s: at.s, b: shut < .01 ? 0 : shut, q: sq, y0: at.t, bg: rgb.split(",").map(c => (c / 255) ** 1.6) });
  lines.forEach((l, j) => { const near = 1 - Math.min(1, Math.abs(M.y - (l.getBoundingClientRect().top + l.offsetHeight / 2)) / (innerHeight * .45)); l.style.setProperty("--s", (still ? fits[j] : mix(Math.max(50, fits[j] * .74), fits[j], ease(near))).toFixed(1) + "%"); });
});
const TAU = Math.PI * 2, scenes = [[0, "quiz"], [420, "notes"], [900, "shell"], [1500, "bot"], [1760, "quiz"], [2350, "shell"], [3250, "mail"], [3500, "quiz"], [4150, "notes"], [4750, "shell"], [5290, "over"], [5560, "quiz"], [6400, "shell"]];
const flags = [{ at: 1608, name: "AI chat is open" }, { at: 3372, name: "An email is open" }, { at: 5415, name: "Answer written by AI" }], calm = { quiz: "The exam", notes: "Own notes", shell: "Terminal" };
function canvas(cv) { const c = cv.getContext("2d"), d = Math.min(devicePixelRatio, 2), w = Math.round(cv.clientWidth * d); if (cv.width !== w) cv.width = cv.height = w; c.setTransform(1, 0, 0, 1, 0, 0); c.clearRect(0, 0, w, w); c.translate(w / 2, w / 2); c.scale(w / 1000, w / 1000); return c; }
/* A ring of ticks that rise where the mouse is */
function ring(c, count, r, at, pull, tick) { for (let i = 0; i < count; i++) { const a = i / count * TAU, near = Math.exp(-((Math.atan2(Math.sin(a - at), Math.cos(a - at)) * 7) ** 2)) * pull, [len, wide, col] = tick(i, near), s = Math.sin(a), k = -Math.cos(a); c.strokeStyle = col; c.lineWidth = wide; c.beginPath(); c.moveTo(s * (r - len), k * (r - len)); c.lineTo(s * (r + near * 26), k * (r + near * 26)); c.stroke(); } }
const dial = $("#dial"), cv = $("canvas", dial); let used = false, now = 1608, aim = now, held = 0, shown = "", spoke = null, pull = 0, tour = 0;
function hold(t) { t = ((t % 7200) + 7200) % 7200; const f = flags.find(f => Math.abs(f.at - t) < 95); return f ? f.at : t; }
for (const kind of ["pointermove", "pointerdown"]) dial.addEventListener(kind, e => { const r = dial.getBoundingClientRect(), x = e.clientX - r.left - r.width / 2, y = e.clientY - r.top - r.height / 2, d = Math.hypot(x, y) / r.width; if (d > .335 && d < .56) { aim = hold((Math.atan2(x, -y) / TAU + 1) % 1 * 7200); held = performance.now(); used = true; } });
$("#turn").addEventListener("input", e => { aim = hold(Number(e.target.value)); held = performance.now(); used = true; next(); });
$("#ask").addEventListener("click", e => { const b = e.target.closest("button"); if (!b) return; held = performance.now(); if (b.dataset.a) { spoke.says = b.dataset.a; const n = flags.find(f => !f.says); if (n) setTimeout(() => { aim = n.at; next(); }, still ? 0 : 450); } else flags.forEach(f => delete f.says); shown = ""; next(); });
function face() {
  const f = flags.find(f => Math.abs(f.at - now) < 60), n = scenes.findLast(s => s[0] <= now)[1], key = n + (f ? f.at + (f.says || "") : "") + flags.every(f => f.says); $("#time").textContent = clock(now); if (key === shown) return; const focus = $("#ask").contains(document.activeElement); shown = key; spoke = f;
  $("#pic").innerHTML = draw(n); $("#pic").classList.toggle("hit", !!f); const all = flags.every(f => f.says); $("#say").textContent = f ? f.says ? `${f.says}. ${all ? "All three answered. The professor decides." : ""}` : f.name : calm[n] ? `Fine: ${calm[n].toLowerCase()}` : "";
  $("#ask").innerHTML = f ? ["Confirmed", "Dismissed", "Not sure"].map((a, i) => `<button type="button" data-a="${a}" aria-pressed="${f.says === a}">${["Confirm", "Dismiss", "Not sure"][i]}</button>`).join("") : all ? '<button type="button">Start again</button>' : ""; if (focus) $("#ask button")?.focus({ preventScroll: true });
}
each(dial, (t, dt) => {
  held ||= performance.now();
  const free = performance.now() - held > 9000 && !$("#ask").matches(":hover") && !dial.contains(document.activeElement); if (free && !still) { tour += dt; if (tour > 3.2) { tour = 0; aim = (flags.find(f => f.at > now + 100) || flags[0]).at; } }
  let d = aim - now; if (d > 3600) d -= 7200; if (d < -3600) d += 7200; now = Math.abs(d) < 3 ? aim : ((now + d * (still ? 1 : 1 - Math.exp(-dt * (free ? 3 : 12)))) + 7200) % 7200; $("#turn").value = now; face();
  const r = dial.getBoundingClientRect(), mx = M.x - r.left - r.width / 2, my = M.y - r.top - r.height / 2, md = Math.hypot(mx, my) / r.width; pull += ((md < .62 && !M.idle ? 1 : .35) - pull) * .1; const c = canvas(cv), at = now / 7200 * TAU, near = M.idle ? at : Math.atan2(mx, -my);
  c.fillStyle = "#121b3c"; c.beginPath(); c.arc(0, 0, 384, 0, TAU); c.fill(); c.lineCap = "round";
  ring(c, 240, 452, near, pull, (i, n) => { const big = i % 60 === 0; return [(big ? 34 : i % 10 === 0 ? 24 : 15) + n * 30, big ? 4.5 : 2.6, i * 30 <= now ? "#fff" : "#80879e"]; });
  for (const f of flags) { const a = f.at / 7200 * TAU, live = spoke === f, w = live ? 15 : 10 + (f.says ? 0 : Math.sin(t * 3 + f.at) * 1.6); c.strokeStyle = f.says ? "#fff" : "#ffb636"; c.lineWidth = w; c.beginPath(); c.moveTo(Math.sin(a) * 398, -Math.cos(a) * 398); c.lineTo(Math.sin(a) * (live ? 484 : 464), -Math.cos(a) * (live ? 484 : 464)); c.stroke(); }
  c.fillStyle = "#fff"; c.beginPath(); c.arc(Math.sin(at) * 384, -Math.cos(at) * 384, 22, 0, TAU); c.fill(); if (!used) { const z = still ? .5 : t * .7 % 1; c.strokeStyle = `rgba(255,255,255,${.8 * (1 - z)})`; c.lineWidth = 5; c.beginPath(); c.arc(Math.sin(at) * 384, -Math.cos(at) * 384, 22 + z * 34, 0, TAU); c.stroke(); } c.strokeStyle = "#fff"; c.lineWidth = 5; c.beginPath(); c.arc(0, 0, 384, -TAU / 4, at - TAU / 4); c.stroke();
});
/* The four steps: point at one, or wait and they go by themselves */
const words = ["Copy in the recordings and say what is allowed. Every exam has its own rules.", "The AI goes through every student’s videos and marks the moments that may break your rules.", "People watch each marked moment and answer it, because the AI can be wrong.", "The professor sees what was confirmed, plays the recording and has the last word."], tabs = $$("#steps button"), panes = $$("#scene > div"), hot = [17, 40, 57];
$("#wall").innerHTML = "<i></i>".repeat(72) + '<span id="beam"></span>'; $("#shot").innerHTML = draw("bot"); const cells = $$("#wall i"); hot.forEach(i => cells[i].classList.add("hot"));
let step = 0, rest = 0, beam = 0;
function show(i) { step = i; rest = 0; beam = 0; tabs.forEach((b, j) => { b.setAttribute("aria-selected", i === j); b.tabIndex = i === j ? 0 : -1; }); panes.forEach((d, j) => d.classList.toggle("on", i === j)); $("#track").style.transform = `translateX(${i * 100}%)`; $("#tell").textContent = words[i]; }
tabs.forEach((b, i) => { for (const e of ["pointerenter", "focus", "click"]) b.addEventListener(e, () => { if (step !== i) show(i); next(); }); b.addEventListener("keydown", e => { const d = { ArrowRight: 1, ArrowLeft: 3 }[e.key]; if (d) tabs[(i + d) % 4].focus(); }); }); show(0);
each($("#how"), (t, dt) => {
  const over = $("#how > div").matches(":hover") || $("#steps").contains(document.activeElement); rest = over || still ? 0 : rest + dt; if (rest > 3.6) show((step + 1) % 4);
  if (step !== 1) return; const r = $("#scene").getBoundingClientRect(), on = $("#scene").matches(":hover"); beam = still ? 1 : on ? beam + (clamp((M.x - r.left) / r.width) - beam) * .25 : Math.min(1, beam + dt * .42);
  $("#beam").style.transform = `translateX(${beam * r.width}px)`; cells.forEach((c, i) => c.classList.toggle("seen", (i % 12 + .5) / 12 < beam));
});
$("#crowd").innerHTML = Array.from({ length: innerWidth > 860 ? 40 : 21 }, (_, i) => `<svg viewBox="7 7 50 52"><path d="M8 8c9 0 15 5 24 5s15-5 24-5v26a24 24 0 0 1-48 0z" fill="${["#3f69cd", "#2855c3", "#6485d3", "#1d3d8c"][i * 7 % 4]}"/><g class="lid">${owlEyes(i % 9 === 4 ? "#ffcf6b" : "#fff")}</g><path d="M32 37l5 6-5 7-5-7z" fill="#ffb636"/></svg>`).join("");
const birds = $$("#crowd svg"); each($("#end"), t => birds.forEach((b, i) => { stare(b); b.classList.toggle("shut", !still && (t + i * 1.7) % 7 < .14); }));
/* How long a check takes. The numbers come from the server: see checking.public */
const took = JSON.parse($("#long").dataset.hours), sizes = Object.keys(took), paces = Object.keys(took[sizes[0]]), many = $("#many"), pace = $("#pace");
function stops(box, input, words) { box.replaceChildren(...words.map((w, i) => { const b = document.createElement("button"); b.type = "button"; b.tabIndex = -1; b.textContent = w; b.style.left = `${100 * i / (words.length - 1)}%`; b.classList.toggle("on", i === Number(input.value)); b.addEventListener("click", () => { input.value = i; tell(); }); return b; })); }
function tell() {
  const n = sizes[many.value], s = paces[pace.value]; $("#hours").textContent = took[n][s]; $("#people").textContent = $("#manyis").textContent = n; $("#paceis").textContent = `${s} seconds`;
  many.setAttribute("aria-valuetext", `${n} students, about ${took[n][s]} hours`); pace.setAttribute("aria-valuetext", `${s} seconds, about ${took[n][s]} hours`);
  $("#cost").textContent = pace.value === "0" ? "The most thorough choice." : "Faster, but short moments are missed more often."; stops($("#manystops"), many, sizes); stops($("#pacestops"), pace, paces.map(x => `${x} s`));
}
for (const i of [many, pace]) i.addEventListener("input", tell); tell();
/* The header comes along once the first button has gone */
new IntersectionObserver(es => { const e = es.at(-1); $(".nav").classList.toggle("along", !e.isIntersecting && e.boundingClientRect.top < 0); }).observe($(".first .btn"));
$("#copy")?.addEventListener("click", async () => { try { await navigator.clipboard.writeText($("#mail").textContent); $("#copied").textContent = "Copied"; } catch { getSelection().selectAllChildren($("#mail")); $("#copied").textContent = "Selected. Now copy it."; } setTimeout(() => $("#copied").textContent = "", 2500); });
next();
}
