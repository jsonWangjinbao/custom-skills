import { isDeepStrictEqual } from "node:util";
import { ServiceError } from "@/lib/serviceError";
import { jsonValue, keyOf, projectEvent } from "./queryProjection";
import { mapSlsRecord } from "./slsStore";
import { mapVtRecord } from "./vtStore";
import { DEFAULT_BIZ_FIELDS, enabledFieldNames, normalizeFieldDefs } from "@/lib/config/types";
export function identityOf(event: BaseEvent, generation: string): string {
  const p = event.properties ?? {};
  const source = [event.app?.env, event.app?.name];
  if (p.event_id) return keyOf(...source, "event", String(p.event_id));
  if (p.trace_id && Number.isSafeInteger(p.page_event_seq)) {
    return keyOf(...source, "sequence", String(p.trace_id), p.page_id, p.page_event_seq);
  }
  if (!event.sourceRef?.key) throw new ServiceError("SOURCE_ID_MISSING", "数据源缺少稳定物理引用，未合并事件", 422);
  return keyOf(generation, event.sourceRef.key);
}
export function canonicalEqual(left: BaseEvent, right: BaseEvent, config?: TrackingConfig): boolean {
  const fields = config ? enabledFieldNames(normalizeFieldDefs(config.global.bizFields).length ? normalizeFieldDefs(config.global.bizFields) : DEFAULT_BIZ_FIELDS) : [];
  const projected = right.sourceRecord && config ? right.sourceRef?.kind === "vtraces" ? mapVtRecord(right.sourceRecord, fields) : mapSlsRecord(right.sourceRecord, config) : right;
  return !!projected && isDeepStrictEqual(comparable(projectEvent(left, "metrics")), comparable(projectEvent(projected, "metrics")));
}
function comparable(event: BaseEvent): unknown {
  // 顶层 user 是上报时刻的协议快照，不参与判等：同一 event_id 重复上报可来自不同 SDK 版本
  // （实证 prod：user_id 字符串/数字混用、name 空格差异、ext 增减），不属于业务载荷漂移；
  // 用户维度已由 properties 归一字段（user_id/user_name/store_*）与行级 userKey 承载。
  const { sourceRef, detailRef, user, ...value } = event;
  void sourceRef; void detailRef; void user;
  const { query_user_ref, ...properties } = value.properties ?? {};
  void query_user_ref;
  // prod 实证：同一 SDK 事件跨宿主/子应用 topic 投递时，仅 edition 有/无不同。
  // edition 不参与分析语义；仅在判等视图排除，原始事件仍保留该字段。
  // app 的身份、平台及其他字段继续严格比较，不得整体忽略应用快照。
  let app = value.app;
  if (app) {
    const { edition, ...semanticApp } = app;
    void edition;
    app = semanticApp;
  }
  return jsonValue({ ...value, ...(app === undefined ? {} : { app }), properties });
}
