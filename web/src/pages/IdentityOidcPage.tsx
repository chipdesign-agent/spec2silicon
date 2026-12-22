/**
 * OIDC 身份提供方管理页：配置投影、连接测试。
 *
 * 边界：
 * - 读写走设置中心 `identity.oidc_*` 键；本模块只补连接测试；
 * - 连接测试只做 discovery + JWKS 可达性校验，不执行真实登录，不伪造认证成功；
 * - 敏感项只显示末四位，client_secret 永远不出现明文；
 * - 鉴权关闭时整页只读，写操作由服务端 403 兜底。
 */
import { IdentitySettingsPanel } from "../components/enterprise/IdentitySettingsPanel";
import "./IdentityOidcPage.css";

export function IdentityOidcPage() {
  return <IdentitySettingsPanel />;
}
