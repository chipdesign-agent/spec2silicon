import { useEffect, useRef, useState } from "react";

// Project the original transparent mark onto the visible face of a sphere.
// Screen coordinates run downwards, so positive Z rotation is clockwise.
const VERTEX = `
attribute vec2 position;
void main() { gl_Position = vec4(position, 0.0, 1.0); }
`;
const FRAGMENT = `
precision highp float;
uniform vec2 resolution;
uniform sampler2D mark;
const float PI = 3.14159265359;
vec3 rotateX(vec3 p, float a) {
  float c = cos(a), s = sin(a);
  return vec3(p.x, c * p.y - s * p.z, s * p.y + c * p.z);
}
vec3 rotateZ(vec3 p, float a) {
  float c = cos(a), s = sin(a);
  return vec3(c * p.x - s * p.y, s * p.x + c * p.y, p.z);
}
void main() {
  vec2 pixel = vec2(gl_FragCoord.x, resolution.y - gl_FragCoord.y);
  float radius = max(resolution.x * 0.55, resolution.y * 0.85);
  vec2 p = (pixel - vec2(resolution.x * 0.5, resolution.y * 1.02)) / radius;
  vec3 ray = vec3(p / sqrt(8.0), -1.0);
  float a = dot(ray, ray);
  float discriminant = 9.0 - 8.0 * a;
  if (discriminant <= 0.0) { gl_FragColor = vec4(1.0); return; }
  float t = (3.0 - sqrt(discriminant)) / a;
  vec3 hit = vec3(t * ray.xy, 3.0 - t);
  float facing = max(0.0, dot(hit, -normalize(ray)));
  vec3 local = rotateZ(rotateX(hit, -PI / 4.0), -PI / 6.0);
  vec2 uv = vec2(atan(local.x, local.z) / 1.55 + 0.5,
                 asin(clamp(local.y, -1.0, 1.0)) / 2.58 + 0.5);
  float ink = 0.0;
  if (uv.x >= 0.0 && uv.x <= 1.0 && uv.y >= 0.0 && uv.y <= 1.0) {
    ink = texture2D(mark, uv).a;
  }
  float horizon = (1.0 - smoothstep(0.0, 0.045, facing)) * 0.045;
  float shade = ink * mix(0.08, 0.30, smoothstep(0.0, 0.8, facing));
  gl_FragColor = vec4(vec3(1.0 - max(horizon, shade)), 1.0);
}
`;

function compile(gl: WebGLRenderingContext, type: number, source: string): WebGLShader | null {
  const shader = gl.createShader(type);
  if (!shader) return null;
  gl.shaderSource(shader, source);
  gl.compileShader(shader);
  if (!gl.getShaderParameter(shader, gl.COMPILE_STATUS)) {
    gl.deleteShader(shader);
    return null;
  }
  return shader;
}

export function LoginPlanetMark() {
  const canvas = useRef<HTMLCanvasElement>(null);
  const [rendered, setRendered] = useState(false);
  useEffect(() => {
    const element = canvas.current;
    if (!element || typeof WebGLRenderingContext === "undefined") return;
    const gl = element.getContext("webgl", { alpha: false, antialias: false, preserveDrawingBuffer: true });
    if (!gl) return;
    const vertex = compile(gl, gl.VERTEX_SHADER, VERTEX);
    const fragment = compile(gl, gl.FRAGMENT_SHADER, FRAGMENT);
    const program = gl.createProgram();
    if (!vertex || !fragment || !program) {
      if (vertex) gl.deleteShader(vertex);
      if (fragment) gl.deleteShader(fragment);
      if (program) gl.deleteProgram(program);
      return;
    }
    gl.attachShader(program, vertex);
    gl.attachShader(program, fragment);
    gl.linkProgram(program);
    const buffer = gl.createBuffer();
    const texture = gl.createTexture();
    if (!gl.getProgramParameter(program, gl.LINK_STATUS) || !buffer || !texture) {
      gl.deleteShader(vertex); gl.deleteShader(fragment); gl.deleteProgram(program);
      if (buffer) gl.deleteBuffer(buffer);
      if (texture) gl.deleteTexture(texture);
      return;
    }
    gl.useProgram(program);
    gl.bindBuffer(gl.ARRAY_BUFFER, buffer);
    gl.bufferData(gl.ARRAY_BUFFER, new Float32Array([-1, -1, 1, -1, -1, 1, 1, 1]), gl.STATIC_DRAW);
    const position = gl.getAttribLocation(program, "position");
    gl.enableVertexAttribArray(position);
    gl.vertexAttribPointer(position, 2, gl.FLOAT, false, 0, 0);
    const resolution = gl.getUniformLocation(program, "resolution");
    let loaded = false;
    let disposed = false;
    const draw = () => {
      if (!loaded || disposed) return;
      const ratio = Math.min(window.devicePixelRatio || 1, 1.5);
      const width = Math.max(1, Math.round(element.clientWidth * ratio));
      const height = Math.max(1, Math.round(element.clientHeight * ratio));
      if (element.width !== width || element.height !== height) {
        element.width = width;
        element.height = height;
      }
      gl.viewport(0, 0, width, height);
      gl.uniform2f(resolution, width, height);
      gl.drawArrays(gl.TRIANGLE_STRIP, 0, 4);
      setRendered(true);
    };
    const image = new Image();
    image.onload = () => {
      if (disposed) return;
      gl.bindTexture(gl.TEXTURE_2D, texture);
      gl.pixelStorei(gl.UNPACK_PREMULTIPLY_ALPHA_WEBGL, false);
      gl.texImage2D(gl.TEXTURE_2D, 0, gl.RGBA, gl.RGBA, gl.UNSIGNED_BYTE, image);
      gl.texParameteri(gl.TEXTURE_2D, gl.TEXTURE_MIN_FILTER, gl.LINEAR);
      gl.texParameteri(gl.TEXTURE_2D, gl.TEXTURE_MAG_FILTER, gl.LINEAR);
      gl.texParameteri(gl.TEXTURE_2D, gl.TEXTURE_WRAP_S, gl.CLAMP_TO_EDGE);
      gl.texParameteri(gl.TEXTURE_2D, gl.TEXTURE_WRAP_T, gl.CLAMP_TO_EDGE);
      loaded = true;
      draw();
    };
    image.src = "/brand/chipdesign-mark.png";
    const observer = typeof ResizeObserver === "undefined" ? null : new ResizeObserver(draw);
    observer?.observe(element);
    window.addEventListener("resize", draw);
    const lost = () => setRendered(false);
    element.addEventListener("webglcontextlost", lost);
    return () => {
      disposed = true;
      image.onload = null;
      observer?.disconnect();
      window.removeEventListener("resize", draw);
      element.removeEventListener("webglcontextlost", lost);
      gl.deleteTexture(texture); gl.deleteBuffer(buffer); gl.deleteProgram(program);
      gl.deleteShader(vertex); gl.deleteShader(fragment);
    };
  }, []);
  return <div className={`auth-planet${rendered ? " is-rendered" : ""}`} aria-hidden="true">
    <div className="auth-planet-fallback"><span className="chipdesign-mark" /></div>
    <canvas ref={canvas} />
  </div>;
}
