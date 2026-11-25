/**
 * 项目未安装 @types/node（前端运行时不需要），但样式核对测试要直接读源文件。
 * 这里只声明用到的最小接口，避免把整个 Node 类型引入浏览器代码的类型环境。
 */
declare module "node:fs" {
  export function readFileSync(path: string, encoding: "utf8"): string;
}
