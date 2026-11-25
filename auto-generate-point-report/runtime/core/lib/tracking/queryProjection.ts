import { createHash } from "node:crypto";
import { ServiceError } from "@/lib/serviceError";
import { SUMMARY_MAX_BYTES } from "./queryTypes";
export const keyOf = (...parts: unknown[]): string =>
  createHash("sha256").update(JSON.stringify(parts)).digest("hex");
export const jsonValue = (value: unknown): Prisma.InputJsonValue => JSON.parse(JSON.stringify(value));
export function displayText(value: string, maxBytes = 512): string {
  if (Buffer.byteLength(JSON.stringify(value)) <= maxBytes) return value;
  const suffix = "…[已截断]";
  let low = 0; let high = value.length;
  while (low < high) {
    const middle = Math.ceil((low + high) / 2);
    if (Buffer.byteLength(JSON.stringify(value.slice(0, middle) + suffix)) <= maxBytes) low = middle;
    else high = middle - 1;
  }
  if (low && /[\uD800-\uDBFF]/.test(value[low - 1])) low--;
  return value.slice(0, low) + suffix;
}
export function previewDisplayFields<T extends object>(source: T, fields: readonly (keyof T)[], maxBytes = 512): T & { truncatedFields?: string[] } {
  const result = { ...source };
  const truncatedFields: string[] = [];
  for (const key of fields) {
    const value = source[key];
    if (typeof value !== "string") continue;
    const preview = displayText(value, maxBytes);
    if (preview !== value) { Object.assign(result, { [key]: preview }); truncatedFields.push(String(key)); }
  }
  return truncatedFields.length ? { ...result, truncatedFields } : result;
}
export function boundedResponse<T>(value: T, maxBytes = SUMMARY_MAX_BYTES): T {
  if (Buffer.byteLength(JSON.stringify(value)) > maxBytes) throw new ServiceError("DETAIL_RESPONSE_BUDGET", "响应超过字节预算，请减小分页范围", 413);
  return value;
}
export function previewAttempt(source: OrderAttempt): OrderAttempt {
  const item = previewDisplayFields(source, ["eventName", "operator", "role", "failReason", "pageName", "orderNo", "apiUrl", "apiCode", "apiMsg", "errorMessage", "errorFilename", "sourceOrderNo"]);
  const fields = source.validateFailFields?.slice(0, 20).map((field) => displayText(field, 256));
  const truncatedFields = [...(item.truncatedFields ?? [])];
  if (JSON.stringify(fields) !== JSON.stringify(source.validateFailFields)) truncatedFields.push("validateFailFields");
  for (const name of ["apiParams", "apiResponse", "validateFailDetails", "errorStack"] as const) {
    if (source[name] !== undefined) truncatedFields.push(name);
  }
  return boundedResponse({ ...item, validateFailFields: fields, apiParams: undefined, apiResponse: undefined,
    validateFailDetails: undefined, errorStack: undefined, truncatedFields: truncatedFields.length ? truncatedFields : undefined }, 32 * 1024);
}
export function previewOrderItem(source: OrderListItem): OrderListItem {
  const item = { ...source, orderNo: source.orderNo === undefined ? undefined : displayText(source.orderNo),
    upstream: source.upstream.slice(0, 10), downstream: source.downstream.slice(0, 10) };
  while (Buffer.byteLength(JSON.stringify(item)) > 8 * 1024 && (item.upstream.length || item.downstream.length)) {
    (item.upstream.length >= item.downstream.length ? item.upstream : item.downstream).pop();
  }
  return boundedResponse(item, 8 * 1024);
}
export const HEAVY_FIELDS = new Set([
  "api_params", "api_response", "error_stack", "validate_fail_details", "biz",
]);
export const DEFAULT_ORDER_TYPE = "delivery_note";
export function eventOrders(event: BaseEvent): { type: string; fid: string }[] {
  const p = event.properties ?? {};
  if (p.event_code === "chain_summary") return [];
  const values = [p.order_fid, ...(Array.isArray(p.order_fids) ? p.order_fids : [])];
  return [...new Set(values.filter((v) => v !== undefined && v !== null && v !== "").map(String))]
    .map((fid) => ({ type: String(p.order_type ?? DEFAULT_ORDER_TYPE), fid }));
}
export function matchesConfiguredSource(event: BaseEvent, apps: NonNullable<FixedQueryScope["nodeApps"]>): boolean {
  const clean = (value: unknown) => typeof value === "string" && value.trim().toLowerCase() !== "null" ? value.trim().toLowerCase() : "";
  const raw = clean(event.properties?.client_platform) || clean(event.app?.platform);
  const platform = ["web", "pc"].includes(raw) ? "pc" : ["rn", "app"].includes(raw) ? "rn" : null;
  return apps.some((app) => app.name === event.app?.name && app.platform === platform);
}
export function matchesAnalysisTarget(event: BaseEvent, scope: Pick<FixedQueryScope, "orderTypes" | "orderFids" | "sourcePolicy" | "nodeApps">): boolean {
  if (scope.sourcePolicy === "node-key-v2" && (typeof event.properties?.order_type !== "string" || !scope.orderTypes?.includes(event.properties.order_type))) return false;
  if (scope.sourcePolicy === "configured-node-v1") {
    if (!matchesConfiguredSource(event, scope.nodeApps ?? [])) return false;
    if (typeof event.properties?.order_type !== "string" || !scope.orderTypes?.includes(event.properties.order_type)) return false;
  }
  if (!scope.orderTypes?.length && !scope.orderFids?.length) return true;
  const p = event.properties ?? {};
  if (p.event_code === "chain_summary") return false;
  if (scope.orderTypes?.length && !scope.orderTypes.includes(String(p.order_type ?? DEFAULT_ORDER_TYPE))) return false;
  return !scope.orderFids?.length || eventOrders(event).some((order) => scope.orderFids!.includes(`${order.type}:${order.fid}`));
}
export function matchesEvent(event: BaseEvent, query: EventQuery): boolean {
  const p = event.properties ?? {};
  if (query.from !== undefined && (event.timestamp ?? 0) < query.from) return false;
  if (query.to !== undefined && (event.timestamp ?? 0) > query.to) return false;
  if (query.env && event.app?.env !== query.env) return false;
  if (query.apps?.length ? !query.apps.includes(String(event.app?.name ?? "")) : query.app && event.app?.name !== query.app) return false;
  if (query.traceId && String(p.trace_id ?? "") !== query.traceId) return false;
  if (query.eventId && String(p.event_id ?? "") !== query.eventId) return false;
  if (query.result && p.action_result !== query.result) return false;
  if (query.step && p.chain_step !== query.step) return false;
  if (query.orderType || query.orderFid) {
    if (!eventOrders(event).some((o) => (!query.orderType || o.type === query.orderType)
      && (!query.orderFid || o.fid === query.orderFid))) return false;
  }
  return true;
}
export function projectEvent(event: BaseEvent, projection: EventQuery["projection"]): BaseEvent {
  if (!projection || projection === "detail") return event;
  const properties = Object.fromEntries(Object.entries(event.properties ?? {})
    .filter(([name]) => !HEAVY_FIELDS.has(name)));
  const { sourceRecord, ...light } = event;
  void sourceRecord;
  const projected = { ...light, properties };
  if (Buffer.byteLength(JSON.stringify(projected)) > 256 * 1024) {
    throw new ServiceError("EVENT_TOO_LARGE", "单条事件的分析字段超出预算，未截断参与统计", 422);
  }
  return projected;
}
export function toEventListItem(event: BaseEvent, id: string, status: PayloadStatus = "not_loaded"): EventListItem {
  const p = event.properties ?? {};
  const orders = eventOrders(event);
  return previewDisplayFields({
    id, timestamp: event.timestamp ?? 0,
    eventCode: String(p.event_code ?? ""), eventName: String(p.event_name ?? event.name),
    step: String(p.chain_step ?? ""), actionResult: String(p.action_result ?? ""),
    orderType: orders[0]?.type, orderFid: orders[0]?.fid, orderNo: p.order_no,
    orderCount: Math.max(orders.length, Number(p.batch_count) || 0), traceId: p.trace_id,
    actorName: p.user_name ?? event.user?.name,
    failReason: p.fail_reason || p.api_msg,
    apiDuration: p.api_duration,
    userRef: keyOf(p.user_id ?? event.user?.id ?? p.user_name ?? event.user?.name ?? ""),
    payloadStatus: status,
  }, ["eventName", "actorName", "failReason", "orderNo"]);
}
export function scopeEventsToOrder(events: BaseEvent[], orderType: string, orderFid: string): BaseEvent[] {
  return events.map((event) => ({ ...event, properties: { ...event.properties, order_type: orderType, order_fid: orderFid, order_fids: [],
    order_no: String(event.properties?.order_fid ?? "") === orderFid ? event.properties?.order_no : undefined } }));
}
export function projectLifecycle(lifecycle: OrderLifecycle) {
  const { actions, transitions, leadEvents, trailingEvents, operators, ...metadata } = lifecycle;
  // 去重：同一事件在操作流（主节点/behaviors）与状态机（attempts/pending 残余）双口径各存一份，
  // 时间线只保留骨架与未被折叠的观察条，避免重试风暴单据观察条与段内操作重复展示。
  const foldedRefs = new Set<string>();
  for (const action of actions) {
    if (action.eventRef) foldedRefs.add(action.eventRef);
    for (const b of action.behaviors) if (b.eventRef) foldedRefs.add(b.eventRef);
  }
  for (const transition of transitions) {
    for (const a of transition.attempts) if (a.eventRef) foldedRefs.add(a.eventRef);
  }
  const visibleLead = leadEvents.filter((v) => !v.eventRef || !foldedRefs.has(v.eventRef));
  for (const v of visibleLead) if (v.eventRef) foldedRefs.add(v.eventRef);
  const visibleTrailing = trailingEvents.filter((v) => !v.eventRef || !foldedRefs.has(v.eventRef));
  // 重试聚合：连续同按钮同结果动作（≥3 次）合并为单条，首动作承载组信息；
  // behaviors 数组仍按原始 actionIndex 寻址，段内明细入口不受影响。
  type GroupedAction = OrderLifecycle["actions"][number] & { actionIndex: number; groupCount: number; groupOperators: string[] };
  const groupedActions: GroupedAction[] = [];
  for (let i = 0; i < actions.length; i++) {
    const action = actions[i];
    const head = groupedActions[groupedActions.length - 1];
    if (
      head &&
      head.eventCode === action.eventCode &&
      head.result === action.result &&
      action.eventCode !== undefined
    ) {
      head.groupCount++;
      head.groupLastTs = action.timestamp;
      if (action.operator && !head.groupOperators.includes(action.operator)) head.groupOperators.push(action.operator);
      continue;
    }
    groupedActions.push({ ...action, actionIndex: i, groupCount: 1, groupOperators: action.operator ? [action.operator] : [] });
  }
  const mergedActions: (OrderLifecycle["actions"][number] & { actionIndex: number })[] = groupedActions.map((action) => {
    const { groupOperators, ...rest } = action;
    if (action.groupCount < 3) return { ...rest, groupCount: undefined };
    return { ...rest, groupOperatorTotal: groupOperators.length };
  });
  const timeline: OrderTimelineItem[] = [
    ...mergedActions.map((action) => ({ kind: "action" as const, index: action.actionIndex, timestamp: action.timestamp,
      value: previewDisplayFields({ ...action, behaviors: [], behaviorCount: action.behaviors.length, actionIndex: action.actionIndex }, ["operator", "role", "eventName"]) })),
    ...transitions.map((transition, index) => ({ kind: "transition" as const, index, timestamp: transition.timestamp,
      value: previewDisplayFields({ ...transition, attempts: [], attemptCount: transition.attempts.length, transitionIndex: index }, ["operator", "role", "eventName"]) })),
    ...visibleLead.map((value, index) => ({ kind: "lead" as const, index, timestamp: value.timestamp, value: previewAttempt(value) })),
    ...visibleTrailing.map((value, index) => ({ kind: "trailing" as const, index, timestamp: value.timestamp, value: previewAttempt(value) })),
  ];
  const rank = { lead: 0, action: 1, transition: 2, trailing: 3 };
  timeline.sort((a, b) => a.timestamp - b.timestamp || rank[a.kind] - rank[b.kind] || a.index - b.index);
  return {
    metadata: { ...previewDisplayFields(metadata, ["orderNo"]), operators: [] as string[], operatorTotal: operators.length,
      longestWait: metadata.longestWait ? previewDisplayFields({ ...metadata.longestWait, attempts: [] }, ["operator", "role", "eventName"]) : null,
      totalActions: actions.length, totalTransitions: transitions.length,
      leadCount: leadEvents.length, trailingCount: trailingEvents.length },
    timeline,
    operators: operators.map((name) => displayText(name)),
    behaviors: actions.map((action) => action.behaviors.map(previewAttempt)),
    attempts: transitions.map((transition) => transition.attempts.map(previewAttempt)),
  };
}
