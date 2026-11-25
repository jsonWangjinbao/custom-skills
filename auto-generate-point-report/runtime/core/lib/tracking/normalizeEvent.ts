
const splitFids = (raw: string): string[] =>
  raw
    .split(",")
    .map((s) => s.trim())
    .filter(Boolean);
const CANONICAL_CODE_SUFFIXES = [
  "chain_summary",
  "doc_relation",
  "detail_view",
  "detail_back",
  "js_error",
  "query",
  "leave",
  "view",
] as const;
const canonicalEventCode = (code: unknown): string | undefined => {
  if (typeof code !== "string" || !code.startsWith("wms_")) return undefined;
  // 带 `_` 前置匹配，保证命中完整词段（wms_x_preview 不会被 view 命中）
  return CANONICAL_CODE_SUFFIXES.find((s) => code.endsWith(`_${s}`));
};
export const normalizeEvent = (event: BaseEvent): BaseEvent => {
  const props = event.properties;
  if (!props) return event;

  const user = event.user ?? {};
  const app = (event.app ?? {}) as Record<string, any>;
  const patch: Record<string, any> = {};

  // ── 事件码组：WMS code 带模块前缀，看板语义判定按裸 code 硬编码，
  //    不改写则该事件的分类/句式/主节点判定全部落空（原值留 event_code_raw）──
  const canonicalCode = canonicalEventCode(props.event_code);
  if (canonicalCode) {
    patch.event_code = canonicalCode;
    patch.event_code_raw = props.event_code;
  }

  // ── 链路组：WMS 命名 chain_trace_id / chain_seq（缺 trace_id 则链 A 整体归零）──
  if (props.trace_id === undefined && props.chain_trace_id !== undefined) {
    patch.trace_id = props.chain_trace_id;
  }
  if (props.page_event_seq === undefined && props.chain_seq !== undefined) {
    patch.page_event_seq = props.chain_seq;
  }

  // ── 单据组：批量事件 fid 列表统一为数组 ──
  if (typeof props.order_fids === "string") {
    patch.order_fids = splitFids(props.order_fids);
  }

  // ── 用户组：user_id/store_id 类型归一为字符串（prod 实证同一 event_id 的重复上报字符串/数字混用：
  //    biz 直带与顶层 user 补缺两条进入路径都要归一，否则两形态并存触发 EVENT_ID_CONFLICT，
  //    userKey 哈希口径也随之分裂）──
  if (typeof props.user_id === "number") {
    patch.user_id = String(props.user_id);
  }
  if (typeof props.store_id === "number") {
    patch.store_id = String(props.store_id);
  }
  // ── 用户组：WMS 只在协议顶层 user 里带操作人/门店，链 B 的操作人与角色取自 properties ──
  if (props.user_id === undefined && user.user_id !== undefined) {
    patch.user_id = typeof user.user_id === "number" ? String(user.user_id) : user.user_id;
  }
  if (props.user_name === undefined && user.name !== undefined) {
    patch.user_name = user.name;
  }
  if (props.store_id === undefined && user.store_id !== undefined) {
    patch.store_id = typeof user.store_id === "number" ? String(user.store_id) : user.store_id;
  }
  if (props.store_name === undefined && user.store_name !== undefined) {
    patch.store_name = user.store_name;
  }
  if (props.company_name === undefined && user.company_name !== undefined) {
    patch.company_name = user.company_name;
  }

  // ── 环境组：WMS 端标识只在协议顶层 app.platform（1.x SDK 落 'web'、2.0.0 配置传 'pc'，
  //    两者都非 'rn' → 标签口径同为 PC），SCM 走 biz.client_platform ──
  if (props.client_platform === undefined && app.platform !== undefined) {
    patch.client_platform = app.platform;
  }

  // ── 去重键：SLS 至少一次投递可能重复，slsStore 按 event_id 去重。
  //    WMS 1.x 的 event_id 只在协议顶层（值为 event_code，不唯一），
  //    这里用 trace + 序号复原唯一键（同 trace 内序号单调递增）；
  //    2.0.0 起 biz 自带 event_id（genId('evt')），本分支自然跳过 ──
  const traceId = props.trace_id ?? patch.trace_id;
  const seq = props.page_event_seq ?? patch.page_event_seq;
  if (!props.event_id && traceId && seq !== undefined) {
    patch.event_id = `${traceId}:${seq}`;
  }

  if (!Object.keys(patch).length) return event;
  return { ...event, properties: { ...props, ...patch } };
};
