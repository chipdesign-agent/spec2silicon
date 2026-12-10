/**
 * 测试夹具需要按真实字节同步计算 SHA-256，而项目没有安装 @types/node
 * （前端运行时不需要）。这里沿用 lib/node-fs-shim.d.ts 的做法，只声明夹具用到的
 * 最小 Node 能力，避免把 Node 类型带进产品代码的类型环境。
 */
declare module "node:buffer" {
  export const Blob: { new (parts?: unknown[], options?: { type?: string }): globalThis.Blob };
}

declare module "node:crypto" {
  export const webcrypto: Crypto;
  export function createHash(algorithm: string): { update(data: string): { digest(encoding: string): string } };
}
