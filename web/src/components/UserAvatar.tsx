/** 账户首字母头像：顶部、设置与成员目录共用，不依赖远程图片。 */
import "./UserAvatar.css";

export function userInitial(name: string): string {
  const label = name.trim().replace(/^(?:user|service):/i, "").trim();
  return Array.from(label)[0]?.toLocaleUpperCase() || "?";
}

export function UserAvatar({ name, size = "default" }: { name: string; size?: "default" | "large" }) {
  return <span className={`user-avatar${size === "large" ? " user-avatar-large" : ""}`} aria-hidden="true">
    {userInitial(name)}
  </span>;
}
