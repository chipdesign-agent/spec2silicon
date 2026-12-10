/**
 * 工作区图标：统一 16px 网格、1.4px 描边、圆形端点。
 *
 * 手写 SVG 而不是引入图标库：图标数量有限，且必须跟画布里的矢量符号保持
 * 同一套线条语言。所有颜色用 currentColor，深浅主题由 CSS 令牌决定。
 */
import type { ReactNode, SVGProps } from "react";

import type { ModuleKind, PortDirection } from "../../lib/rtlDesign";

export interface IconProps extends Omit<SVGProps<SVGSVGElement>, "children"> {
  size?: number;
}

function Svg({ size = 16, children, ...rest }: IconProps & { children: ReactNode }): JSX.Element {
  return (
    <svg
      width={size}
      height={size}
      viewBox="0 0 16 16"
      fill="none"
      stroke="currentColor"
      strokeWidth={1.4}
      strokeLinecap="round"
      strokeLinejoin="round"
      aria-hidden="true"
      focusable="false"
      {...rest}
    >
      {children}
    </svg>
  );
}

/* ------------------------------------------------------------------ tools */

export function SelectIcon(props: IconProps): JSX.Element {
  return (
    <Svg {...props}>
      <path d="M3 2.4 12.2 7.1 8.6 8.3 6.9 12Z" />
    </Svg>
  );
}

export function AddIcon(props: IconProps): JSX.Element {
  return (
    <Svg {...props}>
      <path d="M8 3.2v9.6M3.2 8h9.6" />
    </Svg>
  );
}

export function UndoIcon(props: IconProps): JSX.Element {
  return (
    <Svg {...props}>
      <path d="M6 4.2 3 7.1l3 2.9" />
      <path d="M3.4 7.1h5.2a4 4 0 0 1 0 8H7" />
    </Svg>
  );
}

export function RedoIcon(props: IconProps): JSX.Element {
  return (
    <Svg {...props}>
      <path d="M10 4.2l3 2.9-3 2.9" />
      <path d="M12.6 7.1H7.4a4 4 0 0 0 0 8H9" />
    </Svg>
  );
}

export function LayoutIcon(props: IconProps): JSX.Element {
  return (
    <Svg {...props}>
      <rect x="2.2" y="2.6" width="4.6" height="3.6" rx="0.8" />
      <rect x="9.2" y="2.6" width="4.6" height="3.6" rx="0.8" />
      <rect x="5.7" y="9.8" width="4.6" height="3.6" rx="0.8" />
      <path d="M4.5 6.2v2.2h7v-2.2M8 8.4v1.4" />
    </Svg>
  );
}

export function FitIcon(props: IconProps): JSX.Element {
  return (
    <Svg {...props}>
      <path d="M2.6 6V2.8H6M10 2.8h3.4V6M13.4 10v3.2H10M6 13.2H2.6V10" />
      <rect x="5.6" y="5.8" width="4.8" height="4.4" rx="0.7" />
    </Svg>
  );
}

export function ZoomInIcon(props: IconProps): JSX.Element {
  return (
    <Svg {...props}>
      <circle cx="7" cy="7" r="4.2" />
      <path d="M10.2 10.2 13.6 13.6M5.2 7h3.6M7 5.2v3.6" />
    </Svg>
  );
}

export function ZoomOutIcon(props: IconProps): JSX.Element {
  return (
    <Svg {...props}>
      <circle cx="7" cy="7" r="4.2" />
      <path d="M10.2 10.2 13.6 13.6M5.2 7h3.6" />
    </Svg>
  );
}

export function GridIcon(props: IconProps): JSX.Element {
  return (
    <Svg {...props}>
      <path d="M2.4 6h11.2M2.4 10h11.2M6 2.4v11.2M10 2.4v11.2" />
    </Svg>
  );
}

export function LabelIcon(props: IconProps): JSX.Element {
  return (
    <Svg {...props}>
      <path d="M2.4 4.4h6.1l4.9 3.6-4.9 3.6H2.4Z" />
      <path d="M8.6 8h6" />
    </Svg>
  );
}

export function TemplateIcon(props: IconProps): JSX.Element {
  return (
    <Svg {...props}>
      <rect x="2.4" y="2.6" width="11.2" height="10.8" rx="1.1" />
      <path d="M2.4 6.2h11.2M6.4 6.2v7.2" />
    </Svg>
  );
}

export function ExportIcon(props: IconProps): JSX.Element {
  return (
    <Svg {...props}>
      <path d="M8 2.4v7.2M5.3 7l2.7 2.7L10.7 7" />
      <path d="M2.8 10.6v1.9a1 1 0 0 0 1 1h8.4a1 1 0 0 0 1-1v-1.9" />
    </Svg>
  );
}

export function MoreIcon(props: IconProps): JSX.Element {
  return (
    <Svg {...props}>
      <circle cx="3.4" cy="8" r="1" fill="currentColor" stroke="none" />
      <circle cx="8" cy="8" r="1" fill="currentColor" stroke="none" />
      <circle cx="12.6" cy="8" r="1" fill="currentColor" stroke="none" />
    </Svg>
  );
}

export function SearchIcon(props: IconProps): JSX.Element {
  return (
    <Svg {...props}>
      <circle cx="7" cy="7" r="4.2" />
      <path d="M10.2 10.2 13.6 13.6" />
    </Svg>
  );
}

export function CloseIcon(props: IconProps): JSX.Element {
  return (
    <Svg {...props}>
      <path d="M4 4l8 8M12 4l-8 8" />
    </Svg>
  );
}

export function TrashIcon(props: IconProps): JSX.Element {
  return (
    <Svg {...props}>
      <path d="M3.2 4.6h9.6M6.4 4.6V3.2h3.2v1.4M4.6 4.6l.6 8.2h5.6l.6-8.2" />
    </Svg>
  );
}

export function PanelLeftIcon(props: IconProps): JSX.Element {
  return (
    <Svg {...props}>
      <rect x="2.2" y="3" width="11.6" height="10" rx="1.1" />
      <path d="M6.4 3v10" />
    </Svg>
  );
}

export function PanelRightIcon(props: IconProps): JSX.Element {
  return (
    <Svg {...props}>
      <rect x="2.2" y="3" width="11.6" height="10" rx="1.1" />
      <path d="M9.6 3v10" />
    </Svg>
  );
}

export function ChevronIcon({ open = false, ...rest }: IconProps & { open?: boolean }): JSX.Element {
  return (
    <Svg {...rest}>
      <path d={open ? "M4 6.2 8 10l4-3.8" : "M6.2 4 10 8l-3.8 4"} />
    </Svg>
  );
}

export function SparkleIcon(props: IconProps): JSX.Element {
  return (
    <Svg {...props}>
      <path d="M8 2.2l1.4 3.3L12.7 7l-3.3 1.4L8 11.7 6.6 8.4 3.3 7l3.3-1.5Z" />
      <path d="M12.4 10.8l.6 1.4 1.4.6-1.4.6-.6 1.4-.6-1.4-1.4-.6 1.4-.6Z" />
    </Svg>
  );
}

export function TerminalIcon(props: IconProps): JSX.Element {
  return (
    <Svg {...props}>
      <rect x="2.2" y="3" width="11.6" height="10" rx="1.2" />
      <path d="M4.8 6.4 6.9 8.2 4.8 10M8.4 10.4h3" />
    </Svg>
  );
}

export function CheckIcon(props: IconProps): JSX.Element {
  return (
    <Svg {...props}>
      <path d="M3.2 8.4 6.4 11.6 12.8 4.6" />
    </Svg>
  );
}

export function AlertIcon(props: IconProps): JSX.Element {
  return (
    <Svg {...props}>
      <path d="M8 2.8 14 13H2Z" />
      <path d="M8 6.6v3M8 11.4v.4" />
    </Svg>
  );
}

export function ErrorIcon(props: IconProps): JSX.Element {
  return (
    <Svg {...props}>
      <circle cx="8" cy="8" r="5.6" />
      <path d="M6.2 6.2l3.6 3.6M9.8 6.2l-3.6 3.6" />
    </Svg>
  );
}

export function InfoIcon(props: IconProps): JSX.Element {
  return (
    <Svg {...props}>
      <circle cx="8" cy="8" r="5.6" />
      <path d="M8 7.2v3.6M8 5.2v.4" />
    </Svg>
  );
}

export function PlayIcon(props: IconProps): JSX.Element {
  return (
    <Svg {...props}>
      <path d="M5.4 3.4 12.6 8l-7.2 4.6Z" />
    </Svg>
  );
}

export function WaveIcon(props: IconProps): JSX.Element {
  return (
    <Svg {...props}>
      <path d="M1.8 8h2.4V4.6h3.2v6.8h3.2V7h3.6" />
    </Svg>
  );
}

/* -------------------------------------------------------------- kind glyphs */

export interface KindIconProps extends IconProps {
  kind: ModuleKind;
  io?: PortDirection | undefined;
}

/** 与画布符号语义一致的块类型图标（不是装饰：每类都有可辨认的电路含义）。 */
export function KindIcon({ kind, io, ...rest }: KindIconProps): JSX.Element {
  switch (kind) {
    case "io":
      return io === "output" ? <OutputGlyph {...rest} /> : <InputGlyph {...rest} />;
    case "register":
      return <RegisterGlyph {...rest} />;
    case "memory":
      return <MemoryGlyph {...rest} />;
    case "fifo":
      return <FifoGlyph {...rest} />;
    case "counter":
      return <CounterGlyph {...rest} />;
    case "mux":
      return <MuxGlyph {...rest} />;
    case "alu":
      return <AluGlyph {...rest} />;
    default:
      return <LogicGlyph {...rest} />;
  }
}

function InputGlyph(props: IconProps): JSX.Element {
  return (
    <Svg {...props}>
      <path d="M2.2 8h6.4M6.2 5.6 8.6 8l-2.4 2.4" />
      <path d="M10.6 3.2v9.6" />
    </Svg>
  );
}

function OutputGlyph(props: IconProps): JSX.Element {
  return (
    <Svg {...props}>
      <path d="M5.4 3.2v9.6" />
      <path d="M7.4 8h6.4M11.4 5.6 13.8 8l-2.4 2.4" />
    </Svg>
  );
}

function RegisterGlyph(props: IconProps): JSX.Element {
  return (
    <Svg {...props}>
      <rect x="3.6" y="3.4" width="8.8" height="9.2" rx="0.8" />
      <path d="M1.8 6.2h1.8M12.4 6.2h1.8" />
      <path d="M6.4 10.6 7.6 11.6 6.4 12.6" />
    </Svg>
  );
}

function MemoryGlyph(props: IconProps): JSX.Element {
  return (
    <Svg {...props}>
      <rect x="2.6" y="3.6" width="10.8" height="8.8" rx="0.7" />
      <path d="M2.6 6.6h10.8M6.2 6.6v5.8M9.8 6.6v5.8" />
    </Svg>
  );
}

function FifoGlyph(props: IconProps): JSX.Element {
  return (
    <Svg {...props}>
      <path d="M2.4 5h10.2M2.4 8h10.2M2.4 11h10.2" />
      <path d="M13.4 5.8v4.4M12.2 8.4l1.2 1.2 1.2-1.2" />
    </Svg>
  );
}

function CounterGlyph(props: IconProps): JSX.Element {
  return (
    <Svg {...props}>
      <path d="M2.6 12.6h10.8M3.4 10.2h2.6M3.4 7.6h4M3.4 5h5.4" />
      <path d="M11.6 4.2v6.6M10 5.8l1.6-1.6 1.6 1.6" />
    </Svg>
  );
}

function LogicGlyph(props: IconProps): JSX.Element {
  return (
    <Svg {...props}>
      <path d="M3 3.4h4.2a4.6 4.6 0 0 1 0 9.2H3Z" />
      <path d="M1.4 5.6H3M1.4 10.4H3M11.8 8h2.8" />
    </Svg>
  );
}

function MuxGlyph(props: IconProps): JSX.Element {
  return (
    <Svg {...props}>
      <path d="M3 3.4h9.6l-4 4.6 4 4.6H3Z" />
      <path d="M1.4 4.8H3M1.4 8.2H3M1.4 11.6H3" />
    </Svg>
  );
}

function AluGlyph(props: IconProps): JSX.Element {
  return (
    <Svg {...props}>
      <path d="M3 3.2 11 5.2v5.6L3 12.8Z" />
      <path d="M11 8h3.4M6 6.4v3.2M4.4 8h3.2" />
    </Svg>
  );
}

export function ClockIcon(props: IconProps): JSX.Element {
  return (
    <Svg {...props}>
      <path d="M2 8h2V4.8h2.4V11h2.4V4.8h2.4V8h2.6" />
    </Svg>
  );
}

export function ResetIcon(props: IconProps): JSX.Element {
  return (
    <Svg {...props}>
      <path d="M3 8a5 5 0 1 0 1.6-3.7" />
      <path d="M3 3v2.4h2.4" />
    </Svg>
  );
}
