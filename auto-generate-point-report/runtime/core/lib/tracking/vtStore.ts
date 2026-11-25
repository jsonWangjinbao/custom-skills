import { ServiceError } from "@/lib/serviceError";
import { normalizeEvent } from "./normalizeEvent";
import { keyOf } from "./queryProjection";
const TYPE_MAP: Record<string, BaseEvent["type"]> = { CLICK: "click", PAGE_VIEW: "page_view", PAGE_LEAVE: "page_leave" };
const NUMBER_FIELDS = new Set(["chain_seq", "page_event_seq", "duration_ms", "start_time", "end_time", "api_status", "api_duration", "batch_count", "item_count", "step_count", "regressive_count", "validate_fail_count", "memory_size"]);
const BOOLEAN_FIELDS = new Set(["is_chain_start", "is_chain_end", "is_wujie", "memory_over_threshold", "white_screen"]);
const JSON_FIELDS = new Set(["path", "order_fids", "org_ids", "validate_fail_details", "validate_fail_fields", "api_params", "api_response", "regressive_steps", "source_fids"]);
const USER_FIELDS = ["user_id", "id", "name", "account", "email", "company_id", "company_name", "store_id", "store_name", "user_type"];
const fromVtEnvironment = (env: unknown): string | undefined => env === "staging" ? "stage" : typeof env === "string" ? env : undefined;
function restoreBizValue(name: string, raw: unknown): unknown {
  if (raw === undefined || raw === null || raw === "") return undefined;
  if (typeof raw !== "string") return raw;
  if (NUMBER_FIELDS.has(name)) {
    const value = Number(raw);
    if (!Number.isFinite(value)) throw new ServiceError("VT_FIELD_INVALID", `VictoriaTraces 数值字段 ${name} 无法解析`, 422);
    return value;
  }
  if (BOOLEAN_FIELDS.has(name)) {
    if (raw === "true") return true;
    if (raw === "false") return false;
    throw new ServiceError("VT_FIELD_INVALID", `VictoriaTraces 布尔字段 ${name} 无法解析`, 422);
  }
  if (JSON_FIELDS.has(name) && (raw.startsWith("[") || raw.startsWith("{"))) {
    try { return JSON.parse(raw); }
    catch {
      // 部分采集器把步骤数组输出为 [enter, leave]；仅接受完整、无引号的步骤 token 列表。
      if (["path", "order_fids", "validate_fail_fields", "regressive_steps"].includes(name) && /^\[\s*[a-zA-Z0-9_-]+(?:\s*,\s*[a-zA-Z0-9_-]+)*\s*\]$/.test(raw)) {
        return raw.slice(1, -1).split(",").map((value) => value.trim());
      }
      throw new ServiceError("VT_FIELD_INVALID", `VictoriaTraces JSON 字段 ${name} 无法解析`, 422);
    }
  }
  return raw;
}
export function mapVtRecord(row: VtRow, bizFields?: readonly string[]): BaseEvent | null {
  const names = bizFields ?? Object.keys(row).filter((name) => name.startsWith("span_attr:biz.")).map((name) => name.slice("span_attr:biz.".length));
  const properties: Record<string, any> = {};
  for (const name of names) {
    const value = restoreBizValue(name, row[`span_attr:biz.${name}`]);
    if (value !== undefined) properties[name] = value;
  }
  if (!properties.event_code) return null;
  const timestamp = Date.parse(String(row._time ?? ""));
  if (!Number.isSafeInteger(timestamp) || timestamp <= 0) throw new ServiceError("VT_FIELD_INVALID", "VictoriaTraces 记录缺少合法业务时间", 422);
  const user: Record<string, any> = {};
  for (const name of USER_FIELDS) if (row[`span_attr:user.${name}`] !== undefined) user[name] = row[`span_attr:user.${name}`];
  const nativeTraceId = String(row.trace_id ?? ""); const spanId = String(row.span_id ?? "");
  if (!nativeTraceId || !spanId) throw new ServiceError("VT_SOURCE_ID_MISSING", "VictoriaTraces 记录缺少稳定源标识", 422);
  const event = normalizeEvent({
    type: TYPE_MAP[String(row["span_attr:event.type"])] ?? "view",
    name: String(properties.event_name ?? row["span_attr:event.id"] ?? ""), timestamp, properties, user,
    app: { name: String(row["resource_attr:service.description"] ?? ""), env: fromVtEnvironment(row["resource_attr:deployment.environment"]) },
    sourceRef: { kind: "vtraces", key: keyOf(nativeTraceId, spanId), eventId: properties.event_id === undefined ? undefined : String(properties.event_id),
      traceId: properties.trace_id, otelTraceId: nativeTraceId, spanId },
  });
  return event;
}
