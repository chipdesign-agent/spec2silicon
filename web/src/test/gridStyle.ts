/**
 * 布局字符串断言的小工具。
 *
 * jsdom 在序列化内联样式时会把 `minmax(0, 1fr)` 规范化成 `minmax(0px, 1fr)`，
 * 直接比对源码写法必然失败。这里只把「开头那个 0」还原回去，测试就能比对
 * 组件里真实写出的轨道定义，而不是被迫去断言一些含糊的间接特征。
 */
export function gridTracks(el: HTMLElement): string {
  return el.style.gridTemplateColumns.replace(/\(\s*0px\b/g, "(0");
}
