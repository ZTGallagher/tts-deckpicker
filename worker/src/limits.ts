// Kept out of index.ts: the Workers runtime treats every export of the entry
// module as a handler and refuses to start on a plain constant.

export const MAX_BODY_BYTES = 4096;

/** IPv4 as-is; IPv6 truncated to its /64 so one host can't rotate addresses. */
export function ipKey(ip: string): string {
  if (!ip.includes(":")) return ip;
  let parts = ip.toLowerCase().split("%")[0].split(":");
  const gap = parts.indexOf("");
  if (gap !== -1) {
    const head = parts.slice(0, gap).filter(Boolean);
    const tail = parts.slice(gap + 1).filter(Boolean);
    parts = [...head, ...Array(Math.max(0, 8 - head.length - tail.length)).fill("0"), ...tail];
  }
  return parts.slice(0, 4).map((p) => p.replace(/^0+(?=.)/, "")).join(":") + "::/64";
}
