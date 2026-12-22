import { useEffect, useLayoutEffect, useRef, useState, type KeyboardEvent, type PointerEvent } from "react";

import type { Point, Size, Viewport } from "../../lib/blockdiagram/types";
import { screenToWorld, wheelZoomFactor, ZOOM_STEP } from "../../lib/blockdiagram/viewport";
import { PhysicalToolIcon } from "../physical/PhysicalToolIcon";

const EMPTY_SIZE: Size = { width: 0, height: 0 };
const PADDING = 20;
const MAX_SCALE = 4;

type Camera = { center: Point; scale: number };

function centerOf(size: Size): Point {
  return { x: size.width / 2, y: size.height / 2 };
}

function fitScale(image: Size, view: Size): number {
  return Math.min(1, Math.max(1, view.width - 2 * PADDING) / image.width,
    Math.max(1, view.height - 2 * PADDING) / image.height);
}

function viewport(image: Size, view: Size, camera: Camera | null): Viewport {
  const center = camera?.center ?? centerOf(image);
  const k = camera?.scale ?? fitScale(image, view);
  return { x: view.width / 2 - center.x * k, y: view.height / 2 - center.y * k, k };
}

export function SchematicCanvas({ blob }: { blob: Blob }) {
  const [url, setUrl] = useState("");
  const [image, setImage] = useState(EMPTY_SIZE);
  const [size, setSize] = useState(EMPTY_SIZE);
  const [camera, setCamera] = useState<Camera | null>(null);
  const [dragging, setDragging] = useState(false);
  const [failed, setFailed] = useState(false);
  const [nativeFullscreen, setNativeFullscreen] = useState(false);
  const [expanded, setExpanded] = useState(false);
  const surface = useRef<HTMLDivElement>(null);
  const viewer = useRef<HTMLDivElement>(null);
  const dialog = useRef<HTMLDialogElement>(null);
  const fullscreenButton = useRef<HTMLButtonElement>(null);
  const restoreFocus = useRef(false);
  const drag = useRef<{ pointer: number; x: number; y: number } | null>(null);
  const ready = image.width > 0 && image.height > 0 && size.width > 0 && size.height > 0;

  useEffect(() => {
    const imageUrl = URL.createObjectURL(blob);
    setUrl(imageUrl);
    setImage(EMPTY_SIZE);
    setCamera(null);
    setFailed(false);
    return () => URL.revokeObjectURL(imageUrl);
  }, [blob]);

  useLayoutEffect(() => {
    const node = surface.current;
    if (!node) return;
    const measure = () => {
      const next = { width: node.clientWidth, height: node.clientHeight };
      setSize(old => old.width === next.width && old.height === next.height ? old : next);
    };
    measure();
    const observer = typeof ResizeObserver === "undefined" ? null : new ResizeObserver(measure);
    observer?.observe(node);
    if (!observer) window.addEventListener("resize", measure);
    return () => {
      observer?.disconnect();
      window.removeEventListener("resize", measure);
    };
  }, [expanded]);

  useEffect(() => {
    const sync = () => setNativeFullscreen(document.fullscreenElement === viewer.current);
    document.addEventListener("fullscreenchange", sync);
    return () => document.removeEventListener("fullscreenchange", sync);
  }, []);

  useLayoutEffect(() => {
    if (expanded) {
      if (dialog.current?.showModal) dialog.current.showModal();
      else dialog.current?.setAttribute("open", "");
      surface.current?.focus();
    } else if (restoreFocus.current) {
      restoreFocus.current = false;
      fullscreenButton.current?.focus();
    }
  }, [expanded]);

  async function toggleFullscreen() {
    if (expanded) {
      restoreFocus.current = true;
      setExpanded(false);
      return;
    }
    if (document.fullscreenElement === viewer.current && document.fullscreenElement) {
      await document.exitFullscreen();
      return;
    }
    if (document.fullscreenEnabled && viewer.current?.requestFullscreen) {
      try {
        await viewer.current.requestFullscreen();
        return;
      } catch {
        // Embedded browsers can disallow native fullscreen.
      }
    }
    setExpanded(true);
  }

  useEffect(() => {
    const node = surface.current;
    if (!node || !ready) return;
    const onWheel = (event: WheelEvent) => {
      if (!event.deltaY) return;
      event.preventDefault();
      const bounds = node.getBoundingClientRect();
      zoom(wheelZoomFactor(event.deltaY, event.deltaMode, size.height),
        { x: event.clientX - bounds.left, y: event.clientY - bounds.top });
    };
    node.addEventListener("wheel", onWheel, { passive: false });
    return () => node.removeEventListener("wheel", onWheel);
  }, [image, size, ready, expanded]);

  function zoom(factor: number, anchor = centerOf(size)) {
    if (!ready) return;
    setCamera(current => {
      const view = viewport(image, size, current);
      const scale = Math.max(fitScale(image, size) / 4, Math.min(MAX_SCALE, view.k * factor));
      const world = screenToWorld(view, anchor);
      return {
        scale, center: { x: world.x + (size.width / 2 - anchor.x) / scale,
          y: world.y + (size.height / 2 - anchor.y) / scale },
      };
    });
  }

  function pan(dx: number, dy: number) {
    setCamera(current => {
      const view = viewport(image, size, current);
      return {
        scale: view.k,
        center: screenToWorld(view, { x: size.width / 2 - dx, y: size.height / 2 - dy }),
      };
    });
  }

  function startDrag(event: PointerEvent<HTMLDivElement>) {
    if (!ready || event.button !== 0 || drag.current) return;
    drag.current = { pointer: event.pointerId, x: event.clientX, y: event.clientY };
    event.currentTarget.setPointerCapture?.(event.pointerId);
    event.currentTarget.focus({ preventScroll: true });
    setDragging(true);
  }

  function moveDrag(event: PointerEvent<HTMLDivElement>) {
    const last = drag.current;
    if (!last || last.pointer !== event.pointerId) return;
    pan(event.clientX - last.x, event.clientY - last.y);
    drag.current = { pointer: last.pointer, x: event.clientX, y: event.clientY };
  }

  function stopDrag(event: PointerEvent<HTMLDivElement>) {
    if (drag.current?.pointer !== event.pointerId) return;
    drag.current = null;
    setDragging(false);
  }

  function handleKey(event: KeyboardEvent<HTMLDivElement>) {
    if (!ready || event.ctrlKey || event.altKey || event.metaKey) return;
    switch (event.key) {
      case "=": case "+": zoom(ZOOM_STEP); break;
      case "-": zoom(1 / ZOOM_STEP); break;
      case "f": case "F": setCamera(null); break;
      case "ArrowUp": pan(0, 48); break;
      case "ArrowDown": pan(0, -48); break;
      case "ArrowLeft": pan(48, 0); break;
      case "ArrowRight": pan(-48, 0); break;
      default: return;
    }
    event.preventDefault();
  }

  const full = nativeFullscreen || expanded;
  const view = ready ? viewport(image, size, camera) : null;
  const schematic = (
    <div ref={viewer} className="rc-schematic-viewer" role="region" aria-label="Schematic preview">
      <div className="rc-schematic-toolbar">
        <span className="rc-schematic-label">Schematic</span>
        <div className="rc-schematic-controls" role="group" aria-label="Schematic view controls">
          <button type="button" className="button small" aria-label="Zoom out" title="Zoom out (−)"
            disabled={!view || view.k <= fitScale(image, size) / 4} onClick={() => zoom(1 / ZOOM_STEP)}>−</button>
          <output aria-label="Zoom level">{view ? `${Number((view.k * 100).toFixed(1))}%` : "—"}</output>
          <button type="button" className="button small" aria-label="Zoom in" title="Zoom in (+)"
            disabled={!view || view.k >= MAX_SCALE} onClick={() => zoom(ZOOM_STEP)}>+</button>
          <button type="button" className="button small" title="Fit view (F)" disabled={!ready}
            onClick={() => setCamera(null)}>Fit view</button>
          <button type="button" ref={fullscreenButton} className="button small"
            aria-label={full ? "Exit full screen" : "Full screen"} title={full ? "Exit full screen (Esc)" : "Full screen"}
            onClick={() => void toggleFullscreen()}>
            <PhysicalToolIcon tool={full ? "exitFullscreen" : "fullscreen"} />
          </button>
        </div>
      </div>
      <div ref={surface} role="region" aria-label="Schematic canvas" tabIndex={0}
        className={`rc-schematic-surface${dragging ? " is-dragging" : ""}`}
        onPointerDown={startDrag} onPointerMove={moveDrag} onPointerUp={stopDrag}
        onPointerCancel={stopDrag} onLostPointerCapture={stopDrag} onKeyDown={handleKey}
        onDoubleClick={() => setCamera(null)}>
        {url && !failed ? <img src={url} alt="Published netlist schematic" draggable={false}
          onLoad={event => setImage({ width: event.currentTarget.naturalWidth, height: event.currentTarget.naturalHeight })}
          onError={() => setFailed(true)}
          style={{ visibility: view ? "visible" : "hidden",
            transform: view ? `translate(${view.x}px, ${view.y}px) scale(${view.k})` : undefined }} /> : null}
        {failed ? <p role="alert">Could not display the published schematic.</p> : null}
      </div>
    </div>
  );

  return expanded ? <dialog ref={dialog} className="rc-schematic-fullscreen" aria-label="Full screen schematic"
    onKeyDown={event => { if (event.key === "Escape") { event.preventDefault(); void toggleFullscreen(); } }}
    onCancel={event => { event.preventDefault(); void toggleFullscreen(); }}>
    {schematic}
  </dialog> : schematic;
}
