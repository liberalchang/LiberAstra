import { createComfyError } from "./errors.js";

/** 跟随 redirect 的上限，防止无限跳转 */
export const MAX_FETCH_REDIRECTS = 3;

/**
 * 判断主机名是否为私网 / 回环 / 链路本地 / 未指定地址。
 * 仅基于字面 hostname（不做 DNS），供 allowPrivateNetwork 策略使用。
 */
export function isPrivateOrLoopbackHostname(hostname: string): boolean {
  const host = hostname.trim().toLowerCase().replace(/\.$/, "");
  if (!host) return true;
  if (host === "localhost" || host === "localhost.localdomain") return true;
  if (host === "::1" || host === "[::1]" || host === "0.0.0.0" || host === "::") return true;

  // IPv6 字面量（可带方括号）
  const v6 = host.startsWith("[") && host.endsWith("]") ? host.slice(1, -1) : host;
  if (v6.includes(":")) {
    if (v6 === "::1" || v6 === "::") return true;
    // fe80::/10 链路本地；fc00::/7 唯一本地；::ffff:x.x.x.x 映射
    if (/^fe[89ab][0-9a-f]{2}:/i.test(v6) || /^f[cd][0-9a-f]{2}:/i.test(v6)) return true;
    const mapped = /^::ffff:(\d{1,3}(?:\.\d{1,3}){3})$/i.exec(v6);
    if (mapped) return isPrivateIpv4(mapped[1]);
    return false;
  }

  if (/^\d{1,3}(?:\.\d{1,3}){3}$/.test(host)) {
    return isPrivateIpv4(host);
  }

  // 无点单标签主机名（Compose 服务名等）按私网侧信任边界处理
  if (!host.includes(".")) return true;

  return false;
}

function isPrivateIpv4(ip: string): boolean {
  const parts = ip.split(".").map((p) => Number(p));
  if (parts.length !== 4 || parts.some((n) => !Number.isInteger(n) || n < 0 || n > 255)) {
    return true;
  }
  const [a, b] = parts;
  if (a === 10) return true; // 10.0.0.0/8
  if (a === 127) return true; // 127.0.0.0/8
  if (a === 0) return true; // 0.0.0.0/8
  if (a === 169 && b === 254) return true; // 169.254.0.0/16
  if (a === 172 && b >= 16 && b <= 31) return true; // 172.16.0.0/12
  if (a === 192 && b === 168) return true; // 192.168.0.0/16
  if (a === 100 && b >= 64 && b <= 127) return true; // 100.64.0.0/10 CGNAT
  return false;
}

/** 按 allowPrivateNetwork 校验目标 URL（含 redirect 最终主机） */
export function assertUrlAllowedByPrivateNetworkPolicy(
  url: string,
  allowPrivateNetwork: boolean,
): void {
  let parsed: URL;
  try {
    parsed = new URL(url);
  } catch {
    throw createComfyError("VALIDATION_FAILED", `非法 URL: ${url}`);
  }
  if (parsed.protocol !== "http:" && parsed.protocol !== "https:") {
    throw createComfyError(
      "VALIDATION_FAILED",
      `仅允许 http/https，拒绝协议 ${parsed.protocol}`,
    );
  }
  const host = parsed.hostname;
  if (!allowPrivateNetwork && isPrivateOrLoopbackHostname(host)) {
    throw createComfyError(
      "VALIDATION_FAILED",
      `私网/回环目标被策略拒绝（allowPrivateNetwork=false）: ${host}`,
      { hostname: host, allowPrivateNetwork: false },
    );
  }
}
