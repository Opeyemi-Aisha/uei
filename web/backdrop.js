// The moving field of soft colour behind the page, drawn like the contour bands of a simulation.
const SHADER = `precision highp float;uniform vec2 size;uniform float time;
float hash(vec2 p){p=fract(p*vec2(123.34,456.21));p+=dot(p,p+45.32);return fract(p.x*p.y);}
float noise(vec2 p){vec2 i=floor(p),f=fract(p);f=f*f*f*(f*(f*6.-15.)+10.);return mix(mix(hash(i),hash(i+vec2(1,0)),f.x),mix(hash(i+vec2(0,1)),hash(i+vec2(1,1)),f.x),f.y);}
float land(vec2 p){return .62*noise(p)+.28*noise(p*2.03+7.)+.1*noise(p*4.1+19.);}
vec3 band(float k){if(k<1.)return vec3(.80,.89,1.);if(k<2.)return vec3(.79,.95,.93);if(k<3.)return vec3(.77,.95,.82);if(k<4.)return vec3(.86,.97,.79);if(k<5.)return vec3(.99,.96,.75);if(k<6.)return vec3(1.,.88,.76);return vec3(1.,.81,.80);}
void main(){vec2 p=gl_FragCoord.xy/max(size.y,640.)*2.1;vec2 q=vec2(land(p+time*.035),land(p+vec2(5.2,1.3)-time*.028));
float h=land(p+1.5*q+vec2(time*.018,0.));float v=clamp((h-.24)/.52,0.,.999)*7.;float w=max(fwidth(v)*1.1,.0001);float k=floor(v),f=v-k;
vec3 c=mix(band(k),band(min(k+1.,6.)),smoothstep(1.-w,1.,f));float edge=1.-smoothstep(0.,w*1.3,k>5.?f:min(f,1.-f));gl_FragColor=vec4(mix(c,vec3(1.),edge*.75),1.);}`;

/** Start it on a canvas. Returns a function that sets how fast it moves. */
export function backdrop(canvas) {
  const gl = canvas.getContext("webgl", { antialias: false, alpha: false });
  if (!gl || !gl.getExtension("OES_standard_derivatives")) return () => {};
  const program = gl.createProgram();
  for (const [kind, source] of [[gl.VERTEX_SHADER, "attribute vec2 p;void main(){gl_Position=vec4(p,0,1);}"], [gl.FRAGMENT_SHADER, `#extension GL_OES_standard_derivatives:enable\n${SHADER}`]]) {
    const shader = gl.createShader(kind);
    gl.shaderSource(shader, source);
    gl.compileShader(shader);
    gl.attachShader(program, shader);
  }
  gl.linkProgram(program);
  if (!gl.getProgramParameter(program, gl.LINK_STATUS)) return () => {};
  gl.useProgram(program);
  gl.bindBuffer(gl.ARRAY_BUFFER, gl.createBuffer());
  gl.bufferData(gl.ARRAY_BUFFER, new Float32Array([-1, -1, 3, -1, -1, 3]), gl.STATIC_DRAW);
  gl.enableVertexAttribArray(0);
  gl.bindAttribLocation(program, 0, "p");
  gl.vertexAttribPointer(gl.getAttribLocation(program, "p"), 2, gl.FLOAT, false, 0, 0);
  const size = gl.getUniformLocation(program, "size"), clock = gl.getUniformLocation(program, "time"), calm = matchMedia("(prefers-reduced-motion: reduce)");
  let time = 12, last = 0, speed = 1, pace = 1;
  function draw(now) {
    const step = Math.min(0.1, (now - last) / 1000);
    if (step > 0.03 || !last) { // About 30 pictures a second is plenty for something this slow.
      last = now;
      pace += (speed - pace) * 0.05;
      time += step * pace;
      const w = Math.round(canvas.clientWidth), h = Math.round(canvas.clientHeight);
      if (w && h) {
        if (canvas.width !== w || canvas.height !== h) { canvas.width = w; canvas.height = h; gl.viewport(0, 0, w, h); }
        gl.uniform2f(size, w, h);
        gl.uniform1f(clock, time);
        gl.drawArrays(gl.TRIANGLES, 0, 3);
      }
    }
    if (!calm.matches) requestAnimationFrame(draw);
  }
  requestAnimationFrame(draw);
  if (calm.matches) addEventListener("resize", () => { last = 0; requestAnimationFrame(draw); });
  return (value) => { speed = value; };
}
