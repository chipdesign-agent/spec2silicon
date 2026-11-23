/**
 * 画布几何设计令牌。
 *
 * 渲染器、布局、命中测试与正交路由都从这里取尺寸，绘制代码里不写魔法数字。
 * 块槽位（190 x 动态高度）是布局与四叉树的事实来源，符号主体只画在槽位内部，
 * 因此"引脚"长度等于主体边缘到槽位边缘的距离。
 */
import { BLOCK_WIDTH, GRID_STEP, PORT_ROW_HEIGHT, PORT_ROW_START } from "../doc";

export interface CanvasMetrics {
  /** 块槽位宽（与模型/四叉树一致）。 */
  blockWidth: number;
  /** 标题栏高度（卡片风格）。 */
  titleHeight: number;
  /** 首行端口相对块顶的偏移。 */
  portRowStart: number;
  /** 端口行距。 */
  portRowHeight: number;
  /** 端口圆点直径（屏幕像素，固定）。 */
  portDiameter: number;
  /** 端口命中直径（屏幕像素，不随缩放变化）。 */
  portHitDiameter: number;
  /** 原理图风格：主体左右内缩量，也就是引脚长度。 */
  pinLength: number;
  /** 正交路由在两端没有水平余量时的绕行间距。 */
  routeGap: number;
  /** 平行走线错道的通道间距（世界单位）。 */
  channelStep: number;
  /** 单线网名标签的最小线长（世界单位，短线条不写名字）。 */
  netLabelMinLength: number;
  /** 单线宽。 */
  wireWidth: number;
  /** 总线线宽。 */
  busWidth: number;
  /** 选中线宽。 */
  selectedWidth: number;
  /** 悬停线宽。 */
  hoverWidth: number;
  /** 交汇实心节点半径。 */
  junctionRadius: number;
  /** 卡片圆角。 */
  cornerRadius: number;
  /** 总线斜杠标半长。 */
  busTick: number;
  /** 时钟三角标记边长。 */
  clockTriangle: number;
  /** 取反气泡半径。 */
  bubbleRadius: number;
  /** 门符号主体宽。 */
  gateWidth: number;
  /** 门符号主体相对槽位的上下留白（也是主体高度的内缩量）。 */
  gateInset: number;
  /** 多路选择器主体宽。 */
  muxWidth: number;
  fontTitle: number;
  fontBody: number;
  fontLabel: number;
  /** 网格步长（世界单位）。 */
  gridStep: number;
  /** 每几条细网格画一条主网格。 */
  gridMajorEvery: number;
  /** 细网格在屏幕上小于该像素数时合并。 */
  gridMinScreenStep: number;
}

export const CANVAS_METRICS: CanvasMetrics = {
  blockWidth: BLOCK_WIDTH,
  titleHeight: 24,
  portRowStart: PORT_ROW_START,
  portRowHeight: PORT_ROW_HEIGHT,
  portDiameter: 8,
  portHitDiameter: 20,
  pinLength: 14,
  routeGap: 28,
  channelStep: 14,
  netLabelMinLength: 260,
  wireWidth: 1.5,
  busWidth: 3,
  selectedWidth: 2.5,
  hoverWidth: 2,
  junctionRadius: 3,
  cornerRadius: 6,
  busTick: 7,
  clockTriangle: 6,
  bubbleRadius: 4,
  gateWidth: 132,
  gateInset: 12,
  muxWidth: 120,
  fontTitle: 13,
  fontBody: 12,
  fontLabel: 11,
  gridStep: GRID_STEP,
  gridMajorEvery: 5,
  gridMinScreenStep: 8,
};
