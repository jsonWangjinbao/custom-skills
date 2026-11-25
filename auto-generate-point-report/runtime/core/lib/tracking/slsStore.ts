import { DEFAULT_BIZ_FIELDS, enabledFieldNames, normalizeFieldDefs } from "@/lib/config/types";
import { ServiceError } from "@/lib/serviceError";
import { normalizeEvent } from "./normalizeEvent";
const TYPE_MAP: Record<string, BaseEvent["type"]> = {
  CLICK: "click",
  PAGE_VIEW: "page_view",
  PAGE_LEAVE: "page_leave",
};
const parseJsonField = (raw: unknown): Record<string, any> | null => {
  if (raw && typeof raw === "object" && !Array.isArray(raw)) {
    return raw as Record<string, any>;
  }
  if (typeof raw !== "string" || !raw.trim()) return {};
  try {
    const parsed = JSON.parse(raw);
    return parsed && typeof parsed === "object" && !Array.isArray(parsed)
      ? (parsed as Record<string, any>)
      : {};
  } catch {
    return null;
  }
};
const parseProjectedValue = (raw: unknown): unknown => {
  if (typeof raw !== "string" || raw === "" || raw === "null") return undefined;
  try {
    return JSON.parse(raw);
  } catch {
    // 非 JSON 文本兜底为字符串（json_extract 对标量返回 JSON 文本，理论不会走到）
    return raw;
  }
};
export const mapRowToEvent = (
  row: Record<string, unknown>,
  bizFields: readonly string[],
): BaseEvent | null => {
  const biz: Record<string, any> = {};
  for (const f of bizFields) {
    const v = parseProjectedValue(row[`b_${f}`]);
    if (v !== undefined) biz[f] = v;
  }
  if (!biz.event_code) return null;
  const timestamp = Number(row.time);
  return normalizeEvent({
    type: TYPE_MAP[String(row.event_type)] ?? "view",
    name: (biz.event_name as string) || String(row.top_event_id ?? ""),
    timestamp:
      Number.isFinite(timestamp) && timestamp > 0 ? timestamp : undefined,
    properties: biz,
    user: parseJsonField(row.user) ?? {},
    app: parseJsonField(row.app) ?? {},
  });
};
export function mapSlsRecord(row: Record<string, unknown>, config?: TrackingConfig): BaseEvent | null {
  const biz = parseJsonField(row.biz);
  const user = parseJsonField(row.user);
  const app = parseJsonField(row.app);
  if (!biz || !user || !app) throw new ServiceError("INVALID_SOURCE_JSON", "原始日志 JSON 无法解析，未跳过记录", 422);
  const enabled = config ? enabledFieldNames(normalizeFieldDefs(config.global.bizFields).length ? normalizeFieldDefs(config.global.bizFields) : DEFAULT_BIZ_FIELDS) : Object.keys(biz);
  const properties = Object.fromEntries(Object.entries(biz).filter(([field]) => enabled.includes(field)));
  if (!properties.event_code) return null;
  const timestamp = Number(row.time);
  if (!Number.isSafeInteger(timestamp) || timestamp <= 0) throw new ServiceError("INVALID_SOURCE_TIME", "原始日志缺少合法业务时间", 422);
  return normalizeEvent({ type: TYPE_MAP[String(row.event_type)] ?? "view", name: String(properties.event_name || row.event_id || ""), timestamp, properties, user, app });
}
