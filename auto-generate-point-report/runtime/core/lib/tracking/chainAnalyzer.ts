
const eventKey = (e: BaseEvent): [number, number] => [
  e.timestamp || 0,
  (e.properties?.page_event_seq as number) || 0,
];
const sortEvents = (events: BaseEvent[]): BaseEvent[] =>
  [...events].sort((a, b) => {
    const [ta, sa] = eventKey(a);
    const [tb, sb] = eventKey(b);
    return ta === tb ? sa - sb : ta - tb;
  });
const isSummaryEvent = (e: BaseEvent): boolean =>
  e.properties?.event_code === "chain_summary";
const eventFids = (p: Record<string, any>): (string | number)[] => {
  const out: (string | number)[] = [];
  const push = (f: any) => {
    if (f !== undefined && f !== null && f !== "" && !out.includes(f)) {
      out.push(f);
    }
  };
  push(p?.order_fid);
  if (Array.isArray(p?.order_fids)) p.order_fids.forEach(push);
  return out;
};
export interface ChainAnalysisProfile {
  /** 回退类事件编码（与上报侧字典 regressive 标记同步） */
  regressiveCodes: Set<string>;
  /** 链 B「履约完成」判定事件码（成功才计；判定扫生命周期全量事件，见 buildDocKpis） */
  fulfillCodes: Set<string>;
  /** 链 B「终结」判定事件码（作废/删除/关单：生命周期结束但未履约） */
  closeCodes: Set<string>;
  /** 有任务意图的环节（完成率分母只算这些 trace，剔除纯浏览） */
  intentSteps: Set<string>;
}
export const DEFAULT_ANALYSIS_PROFILE: ChainAnalysisProfile = {
  regressiveCodes: new Set([
    "un_audit",
    "handle_reject",
    "batch_handle_rej",
    "reply_reject",
    "reject_back",
    "un_reply",
    "batch_reply_rej",
    "batch_reply_back",
    "appoint_revoke",
    "appoint_cancel",
  ]),
  fulfillCodes: new Set(["appoint_confirm"]),
  closeCodes: new Set(["invalid", "batch_delete"]),
  intentSteps: new Set(["handle", "reply", "appoint"]),
};
export const REGRESSIVE_CODES = DEFAULT_ANALYSIS_PROFILE.regressiveCodes;
export const ORDER_FULFILL_CODES = DEFAULT_ANALYSIS_PROFILE.fulfillCodes;
export const ORDER_CLOSE_CODES = DEFAULT_ANALYSIS_PROFILE.closeCodes;
export interface TraceRecord {
  traceId: string;
  /** 所属链条（chain_summary.chain_id ?? 首事件 properties.chain_id；按焦点链过滤用） */
  chainId?: string;
  events: BaseEvent[];
  summary?: BaseEvent;
  outcome: "done" | "abort" | "timeout" | "unload" | "unknown";
  startTime: number;
  endTime: number;
  durationMs: number;
  /** 实际经过的环节序列 */
  path: string[];
  regressiveEvents: BaseEvent[];
  failEvents: BaseEvent[];
  orderFids: (string | number)[];
  userName?: string;
  storeId?: string | number;
}
export interface BuildTracesOptions {
  /** 统一口径（缺省 DEFAULT_ANALYSIS_PROFILE） */
  profile?: ChainAnalysisProfile;
  /** 按 trace 所属链条取口径（多产线混布时推荐；缺省回退 profile） */
  resolveProfile?: (chainId: string | undefined) => ChainAnalysisProfile;
}
export const buildTraces = (
  events: BaseEvent[],
  options: BuildTracesOptions = {},
): TraceRecord[] => {
  const groups = new Map<string, BaseEvent[]>();
  for (const e of events) {
    const traceId = e.properties?.trace_id as string | undefined;
    if (!traceId) continue;
    if (!groups.has(traceId)) groups.set(traceId, []);
    groups.get(traceId)!.push(e);
  }

  const traces: TraceRecord[] = [];
  for (const [traceId, group] of groups) {
    const sorted = sortEvents(group);
    const summaryEvent = sorted.find(isSummaryEvent);
    const bizEvents = sorted.filter((e) => !isSummaryEvent(e));
    const summaryProps = summaryEvent?.properties;

    const first = bizEvents[0];
    const last = bizEvents[bizEvents.length - 1];
    const chainId =
      (summaryProps?.chain_id as string | undefined) ??
      (first?.properties?.chain_id as string | undefined);
    const profile =
      options.resolveProfile?.(chainId) ??
      options.profile ??
      DEFAULT_ANALYSIS_PROFILE;
    const orderFids: (string | number)[] = [];
    for (const e of bizEvents) {
      for (const fid of eventFids(e.properties || {})) {
        if (!orderFids.includes(fid)) orderFids.push(fid);
      }
    }

    traces.push({
      traceId,
      chainId,
      events: bizEvents,
      summary: summaryEvent,
      outcome:
        (summaryProps?.outcome as TraceRecord["outcome"]) ??
        (bizEvents.some(
          (e) =>
            e.properties?.is_chain_end &&
            e.properties?.action_result === "success",
        )
          ? "done"
          : "unknown"),
      startTime: (summaryProps?.start_time as number) ?? first?.timestamp ?? 0,
      endTime: (summaryProps?.end_time as number) ?? last?.timestamp ?? 0,
      durationMs:
        (summaryProps?.duration_ms as number) ??
        (first && last ? (last.timestamp ?? 0) - (first.timestamp ?? 0) : 0),
      path:
        (summaryProps?.path as string[]) ??
        bizEvents
          .map((e) => e.properties?.chain_step as string)
          .filter(Boolean),
      regressiveEvents: bizEvents.filter((e) =>
        Boolean(
          // 回退信号：字典 regressive 事件（action_result 不看，点了就算回退意图）
          e.properties?.event_code &&
          profile.regressiveCodes.has(e.properties.event_code as string),
        ),
      ),
      failEvents: bizEvents.filter(
        (e) =>
          e.properties?.action_result === "fail" ||
          e.properties?.action_result === "validate_fail",
      ),
      orderFids: (summaryProps?.order_fids as (string | number)[]) ?? orderFids,
      userName: first?.properties?.user_name as string | undefined,
      storeId: first?.properties?.store_id as string | number | undefined,
    });
  }
  return traces.sort((a, b) => a.startTime - b.startTime);
};
export interface FunnelStep {
  step: string;
  /** 到达该环节的 trace 数 */
  count: number;
  /** 相对上一环节的转化率（0-1），首层为 1 */
  conversion: number;
  /** 相对 enter 的整体转化率（0-1） */
  overall: number;
  /** 上一环节到本环节的平均耗时（ms），首层为 null */
  avgMsFromPrev: number | null;
}
export const buildFunnel = (
  traces: TraceRecord[],
  stepOrder: string[],
): FunnelStep[] => {
  const firstReach = (trace: TraceRecord, step: string): number | null => {
    const hit = trace.events.find((e) => e.properties?.chain_step === step);
    return hit?.timestamp ?? null;
  };

  return stepOrder
    .map((step, i) => {
      let count = 0;
      let totalGap = 0;
      let gapCount = 0;
      for (const trace of traces) {
        const t = firstReach(trace, step);
        if (t === null) continue;
        count += 1;
        if (i > 0) {
          const prevT = firstReach(trace, stepOrder[i - 1]);
          if (prevT !== null && t >= prevT) {
            totalGap += t - prevT;
            gapCount += 1;
          }
        }
      }
      return {
        step,
        count,
        conversion: 1,
        overall: 1,
        avgMsFromPrev: gapCount > 0 ? Math.round(totalGap / gapCount) : null,
      };
    })
    .map((s, i, arr) => ({
      ...s,
      conversion:
        i === 0 ? 1 : arr[i - 1].count > 0 ? s.count / arr[i - 1].count : 0,
      overall: arr[0].count > 0 ? s.count / arr[0].count : 0,
    }));
};
export const formatActorRole = (
  companyName?: string,
  storeName?: string,
): string => [companyName, storeName].filter(Boolean).join(" / ");
export interface OrderAttempt {
  truncatedFields?: string[];
  /** 不可变查询结果中的明细引用，载荷按需读取。 */
  eventRef?: string;
  userRef?: string;
  eventCode?: string;
  eventName?: string;
  operator?: string;
  /** 操作人角色（公司/组织，formatActorRole 生成） */
  role?: string;
  /** 环节归桶（段内明细展示用，§4.1 中文映射） */
  chainStep?: string;
  timestamp: number;
  result?: string;
  failReason?: string;
  apiDuration?: number;
  /** 页面名（浏览/报错类明细文案用） */
  pageName?: string;
  /** 单据号（浏览类明细文案用） */
  orderNo?: string;
  /** 接口类明细：地址/业务码/提示/入参/返回值（入参返回值自字典 v1.7 起全环境采集，更早数据仅 dev） */
  apiUrl?: string;
  apiCode?: number | string;
  apiMsg?: string;
  apiParams?: any;
  apiResponse?: any;
  /** 表单校验类明细：失败字段名 / 字段+原因（RN 端原因仅 dev 采集，PC 端全环境） */
  validateFailFields?: string[];
  validateFailDetails?: { field: string; reason: string }[];
  /** jsError 类明细：报错信息/堆栈 */
  errorMessage?: string;
  errorStack?: string;
  /** 报错位置（SDK 自动采集的 jsError 详情回查填充：filename:lineno:colno） */
  errorFilename?: string;
  errorLineno?: number;
  errorColno?: number;
  /** 单据流转关系类明细：来源单据类型/单据号/单据 ID（doc_relation 事件文案用） */
  sourceType?: string;
  sourceOrderNo?: string;
  sourceFid?: string;
  /** 客户端平台（RN 端埋点注入 client_platform='rn' → APP；web 端无该字段 → PC） */
  platform?: string;
  /** 检测报告弹窗：录入方式切换前/后值（report_radio 段内句式用，埋点 v1.11.1 起上报） */
  reportFrom?: string;
  reportTo?: string;
}
export interface OrderTransition {
  transitionIndex?: number;
  attemptCount?: number;
  userRef?: string;
  from?: string;
  to?: string;
  eventCode?: string;
  eventName?: string;
  operator?: string;
  /** 操作人角色（公司/组织，角色接力耗时用） */
  role?: string;
  storeId?: string | number;
  timestamp: number;
  /** 距上一次状态迁移的等待时长（ms），首次迁移为 null */
  waitMs: number | null;
  result?: string;
  /** 推断迁移点（v1.2 补录）：状态跳变由快照发现但链上无动作可归因（跨用户漏采/采集范围外变更） */
  inferred?: boolean;
  /** 段内操作明细（v1.2）：上一迁移点（不含）→ 本迁移点（不含）之间同单全部事件，时间序 */
  attempts: OrderAttempt[];
}
export interface OrderAction {
  actionIndex?: number;
  behaviorCount?: number;
  /** 本动作事件的明细引用（时间线去重判据：trailing/lead 观察条与主节点/段内操作同事件不重复展示） */
  eventRef?: string;
  /** 重试聚合（投影层填充）：连续同按钮同结果动作合并后的次数/末次时间/操作人数 */
  groupCount?: number;
  groupLastTs?: number;
  groupOperatorTotal?: number;
  userRef?: string;
  eventCode?: string;
  eventName?: string;
  operator?: string;
  /** 操作人角色（公司/组织，formatActorRole 生成） */
  role?: string;
  timestamp: number;
  result?: string;
  /** 客户端平台（'rn' → APP；缺省 → PC） */
  platform?: string;
  /**
   * 本动作触发的行为明细，时间序：
   * ① 自身拆解（按钮触发的接口调用/表单校验，展示「调用了什么接口」）
   * ② 至下一按钮动作前的尾随观察事件（页面浏览/jsError/流转关系上报）
   */
  behaviors: OrderAttempt[];
}
const REPORT_SESSION_BOUNDARY_CODES = new Set(["report_open", "report_close"]);
const isButtonAction = (p: Record<string, any>): boolean => {
  const code = p.event_code as string | undefined;
  if (code?.startsWith("report_")) return REPORT_SESSION_BOUNDARY_CODES.has(code);
  return (
    Boolean(p.api_url) ||
    Boolean(p.action_result) ||
    code === "detail_view" ||
    code === "detail_back"
  );
};
const hasApiInfo = (p: Record<string, any>): boolean =>
  Boolean(p.api_url) || p.api_code !== undefined || Boolean(p.api_msg);
export interface OrderLifecycle {
  orderFid: string | number;
  /** 单据类型（v1.2，跨类型串联联合键；历史事件缺省 delivery_note） */
  orderType: string;
  orderNo?: string;
  transitions: OrderTransition[];
  /** 按钮动作流（操作流口径）：所有点击按钮事件都上主节点，成败不限；触发行为挂 behaviors */
  actions: OrderAction[];
  /** 首个按钮动作之前的观察事件（兜底，正常为空） */
  leadEvents: OrderAttempt[];
  /** 末次迁移点之后的事件（v1.2：履约/终结后的查看等），挂生命周期尾部 */
  trailingEvents: OrderAttempt[];
  /** 首次出现到最后一次迁移的总时长 */
  totalMs: number;
  /** 等待最久的一段（卡点候选） */
  longestWait: OrderTransition | null;
  /** 参与过的操作人（跨用户拼接证据） */
  operators: string[];
  /** 最后一次事件发生时间（悬置判定用） */
  lastActiveTs: number;
}
const toAttempt = (e: BaseEvent): OrderAttempt => {
  const p = e.properties || {};
  return {
    eventRef: e.detailRef,
    userRef: p.query_user_ref,
    eventCode: p.event_code,
    eventName: p.event_name,
    operator: p.user_name,
    role: formatActorRole(p.company_name, p.store_name),
    chainStep: p.chain_step,
    timestamp: e.timestamp ?? 0,
    result: p.action_result,
    failReason: p.fail_reason || p.api_msg,
    apiDuration: p.api_duration,
    pageName: p.page_name,
    orderNo: p.order_no,
    apiUrl: p.api_url,
    apiCode: p.api_code,
    apiMsg: p.api_msg,
    apiParams: p.api_params,
    apiResponse: p.api_response,
    validateFailFields: p.validate_fail_fields,
    validateFailDetails: p.validate_fail_details,
    errorMessage: p.error_message,
    errorStack: p.error_stack,
    sourceType: p.source_type,
    sourceOrderNo: p.source_order_no,
    sourceFid: p.source_fid,
    platform: p.client_platform,
    reportFrom: p.report_from,
    reportTo: p.report_to,
  };
};
export const buildOrderLifecycles = (events: BaseEvent[]): OrderLifecycle[] => {
  /**
   * 分组键 = 类型+fid 联合键（与 docKey 同口径）：v1.2 多类型下同 fid 跨类型是不同单据
   * （实证：ERP/SCM 采购订单共用 PO 单号，纯 fid 分组会被合并、orderType 遭首事件抢占，
   *  后到类型的节点单据数恒 0）；事件缺省 order_type 回退 delivery_note（与 orderType 缺省一致）
   */
  const groups = new Map<
    string,
    { orderFid: string | number; events: BaseEvent[] }
  >();
  for (const e of events) {
    if (isSummaryEvent(e)) continue;
    const p = e.properties || {};
    const type = (p.order_type as string | undefined) ?? "delivery_note";
    for (const fid of eventFids(p)) {
      const key = `${type}:${fid}`;
      if (!groups.has(key)) groups.set(key, { orderFid: fid, events: [] });
      groups.get(key)!.events.push(e);
    }
  }

  const lifecycles: OrderLifecycle[] = [];
  for (const { orderFid, events: group } of groups.values()) {
    const sorted = sortEvents(group);
    const transitions: OrderTransition[] = [];
    const operators: string[] = [];
    /** 按钮动作流与首动作前观察事件（操作流口径，展示层主时间线骨架） */
    const actions: OrderAction[] = [];
    const leadEvents: OrderAttempt[] = [];
    let prevTo: string | undefined;
    let prevTs: number | null = null;
    /** 段内暂存（v1.2 事件零丢弃，§6.5.1）：无状态事件挂到下一迁移点 */
    let pending: OrderAttempt[] = [];

    /** 最后一个「动作迁移点」下标（快照校准回填目标；-1 = 链上还没有动作点） */
    let lastActionIdx = -1;

    for (const e of sorted) {
      const p = e.properties || {};
      if (p.user_name && !operators.includes(p.user_name)) {
        operators.push(p.user_name);
      }
      const ts = e.timestamp ?? 0;

      // ── 操作流口径（actions）：按钮点击全量上主节点；自身触发的接口/校验
      // 拆解为 behaviors 首条，后续观察事件尾随至下一按钮动作（事件零丢弃）──
      if (isButtonAction(p)) {
        const selfAttempt = toAttempt(e);
        actions.push({
          userRef: p.query_user_ref,
          eventCode: p.event_code,
          eventName: p.event_name,
          operator: p.user_name,
          role: formatActorRole(p.company_name, p.store_name),
          timestamp: ts,
          result: p.action_result,
          platform: p.client_platform,
          eventRef: selfAttempt.eventRef,
          behaviors:
            hasApiInfo(p) || p.action_result === "validate_fail"
              ? [selfAttempt]
              : [],
        });
      } else if (actions.length) {
        actions[actions.length - 1].behaviors.push(toAttempt(e));
      } else {
        leadEvents.push(toAttempt(e));
      }

      // ── 状态机口径（transitions）：KPI/等待分析用，原逻辑不动 ──
      // stateAfter = 成功动作的状态变更声明（tracker 保证仅 success 回填）；
      // snapshot = 事件时刻观察到的单据状态（观察事实，与事件成败无关）
      const stateAfter = p.order_state_after as string | undefined;
      const snapshot = p.order_state as string | undefined;

      // ① 动作成功且声明了变更后状态 → 迁移点（状态变更只归因到导致它的动作）
      if (stateAfter) {
        // 自迁移降级：声明状态与当前一致（状态未真变）→ 段内明细
        if (stateAfter === prevTo) {
          pending.push(toAttempt(e));
          continue;
        }
        transitions.push({
          from: prevTo,
          to: stateAfter,
          eventCode: p.event_code,
          eventName: p.event_name,
          operator: p.user_name,
          role: formatActorRole(p.company_name, p.store_name),
          storeId: p.store_id,
          timestamp: ts,
          waitMs: prevTs === null ? null : ts - prevTs,
          result: p.action_result,
          attempts: pending,
        });
        pending = [];
        prevTo = stateAfter;
        prevTs = ts;
        lastActionIdx = transitions.length - 1;
        continue;
      }

      // ② 携带状态快照的观察类/失败动作事件（观察事实，永不当迁移点）
      if (snapshot && snapshot !== prevTo) {
        if (prevTo === undefined) {
          // 起点锚定：首次观察到单据状态，标记生命周期起点
          transitions.push({
            from: undefined,
            to: snapshot,
            eventCode: p.event_code,
            eventName: p.event_name,
            operator: p.user_name,
            role: formatActorRole(p.company_name, p.store_name),
            storeId: p.store_id,
            timestamp: ts,
            waitMs: null,
            result: p.action_result,
            attempts: pending,
          });
          pending = [];
          prevTo = snapshot;
          prevTs = ts;
          continue;
        }
        if (lastActionIdx >= 0) {
          // 校准回填：观察事实 ≠ 动作声明（埋点假设状态错/跨用户漏采）→
          // 修正最后动作迁移点的 to，变更仍归因到动作而非观察事件
          transitions[lastActionIdx].to = snapshot;
          prevTo = snapshot;
        } else {
          // 链上无动作可归因（变更发生在采集范围外）→ 推断迁移点，视图层标注「推断」
          transitions.push({
            from: prevTo,
            to: snapshot,
            eventCode: p.event_code,
            eventName: p.event_name,
            operator: p.user_name,
            role: formatActorRole(p.company_name, p.store_name),
            storeId: p.store_id,
            timestamp: ts,
            waitMs: prevTs === null ? null : ts - prevTs,
            inferred: true,
            attempts: pending,
          });
          pending = [];
          prevTo = snapshot;
          prevTs = ts;
        }
        // 观察事件本身仍进段内明细（真实用户行为证据，事件零丢弃）
        pending.push(toAttempt(e));
        continue;
      }

      // ③ 无状态事件 / 快照与当前一致 / 失败动作 → 段内明细（v1.2 事件零丢弃）
      pending.push(toAttempt(e));
    }

    const first = sorted[0];
    const last = sorted[sorted.length - 1];
    lifecycles.push({
      orderFid,
      orderType:
        (first?.properties?.order_type as string | undefined) ??
        "delivery_note",
      orderNo: first?.properties?.order_no,
      transitions,
      actions,
      leadEvents,
      // 末次迁移之后的残余事件挂生命周期尾部
      trailingEvents: pending,
      totalMs:
        first && last ? (last.timestamp ?? 0) - (first.timestamp ?? 0) : 0,
      longestWait: transitions.reduce<OrderTransition | null>(
        (max, t) =>
          t.waitMs !== null && (max?.waitMs ?? -1) < t.waitMs ? t : max,
        null,
      ),
      operators,
      lastActiveTs: last?.timestamp ?? 0,
    });
  }
  return lifecycles.sort((a, b) => b.totalMs - a.totalMs);
};
export interface FlowEdge {
  /** 上游单据类型/标识 */
  sourceType: string;
  sourceFid: string | number;
  sourceOrderNo?: string;
  /** 下游单据（本单）类型/标识 */
  orderType: string;
  orderFid: string | number;
  orderNo?: string;
  /** 关系发现时间（下游补报）/ 生成操作时间（上游直采） */
  relationTs: number;
  /** 采集侧：derived 下游补报 / source 上游直采（同键合并时 source 优先） */
  reportSide: "source" | "derived";
}
export interface FlowGraph {
  edges: FlowEdge[];
  /** 上游索引：本单 docKey → 边列表（通常 0/1 条，合并生成可多条） */
  upIndex: Map<string, FlowEdge[]>;
  /** 下游索引：来源单 docKey → 边列表（可多条：缺货发货单/服务委托单…） */
  downIndex: Map<string, FlowEdge[]>;
}
export const docKey = (type: string, fid: string | number): string =>
  `${type}:${fid}`;
export const buildFlowGraph = (events: BaseEvent[]): FlowGraph => {
  const edgeMap = new Map<string, FlowEdge>();
  for (const e of events) {
    const p = e.properties || {};
    const sourceFid = p.source_fid as string | number | undefined;
    if (sourceFid === undefined || sourceFid === null || sourceFid === "") {
      continue;
    }
    // 关系提取只挂 order_fid 单值（批量事件各行上游不同，展开会错配）
    const orderFid = p.order_fid as string | number | undefined;
    if (orderFid === undefined || orderFid === null || orderFid === "") {
      continue;
    }
    // 历史事件无 order_type/source_type 时按 MVP 口径兜底
    const orderType = (p.order_type as string | undefined) ?? "delivery_note";
    const sourceType =
      (p.source_type as string | undefined) ?? "purchase_order";
    const side =
      (p.report_side as FlowEdge["reportSide"] | undefined) ?? "derived";
    const key = `${docKey(sourceType, sourceFid)}->${docKey(orderType, orderFid)}`;
    const existing = edgeMap.get(key);
    // 同键合并：source 直采优先；同为补报则保留最早发现时间
    if (existing && (existing.reportSide === "source" || side === "derived")) {
      continue;
    }
    edgeMap.set(key, {
      sourceType,
      sourceFid,
      sourceOrderNo: p.source_order_no,
      orderType,
      orderFid,
      orderNo: p.order_no,
      relationTs: e.timestamp ?? 0,
      reportSide: side,
    });
  }

  const edges = [...edgeMap.values()];
  const upIndex = new Map<string, FlowEdge[]>();
  const downIndex = new Map<string, FlowEdge[]>();
  for (const edge of edges) {
    const upKey = docKey(edge.orderType, edge.orderFid);
    if (!upIndex.has(upKey)) upIndex.set(upKey, []);
    upIndex.get(upKey)!.push(edge);
    const downKey = docKey(edge.sourceType, edge.sourceFid);
    if (!downIndex.has(downKey)) downIndex.set(downKey, []);
    downIndex.get(downKey)!.push(edge);
  }
  return { edges, upIndex, downIndex };
};
export interface DocTypeStat {
  orderType: string;
  /** 该类型单据被埋点收集到的事件总条数（chain_summary 无 order_type 自然排除） */
  eventCount: number;
  /** 有埋点生命周期的单据数 */
  docCount: number;
}
export const buildDocTypeOverview = (
  events: BaseEvent[],
  lifecycles: OrderLifecycle[],
): DocTypeStat[] => {
  const countMap = new Map<string, number>();
  for (const e of events) {
    const t = e.properties?.order_type as string | undefined;
    if (!t) continue;
    countMap.set(t, (countMap.get(t) || 0) + 1);
  }
  const docMap = new Map<string, number>();
  for (const l of lifecycles) {
    docMap.set(l.orderType, (docMap.get(l.orderType) || 0) + 1);
  }
  return [...countMap.keys()].map((orderType) => ({
    orderType,
    eventCount: countMap.get(orderType) || 0,
    docCount: docMap.get(orderType) || 0,
  }));
};
export interface BottleneckReport {
  /** 悬置任务（abort/timeout/unknown 结局） */
  stuckTraces: TraceRecord[];
  /** 回退事件分布（按环节聚合） */
  regressiveByStep: { step: string; count: number }[];
  /** 失败事件分布（按事件聚合） */
  failByEvent: { event: string; count: number }[];
}
export const findBottlenecks = (traces: TraceRecord[]): BottleneckReport => {
  const regressiveByStep = new Map<string, number>();
  const failByEvent = new Map<string, number>();

  for (const trace of traces) {
    for (const e of trace.regressiveEvents) {
      const step = (e.properties?.chain_step as string) || "unknown";
      regressiveByStep.set(step, (regressiveByStep.get(step) || 0) + 1);
    }
    for (const e of trace.failEvents) {
      const name = (e.properties?.event_name as string) || "unknown";
      failByEvent.set(name, (failByEvent.get(name) || 0) + 1);
    }
  }

  const toSortedArray = (m: Map<string, number>, key: string) =>
    [...m.entries()]
      .map(([k, count]) => ({ [key]: k, count }))
      .sort((a, b) => b.count - a.count);

  return {
    stuckTraces: traces.filter(
      (t) =>
        t.outcome === "abort" ||
        t.outcome === "timeout" ||
        t.outcome === "unknown",
    ),
    regressiveByStep: toSortedArray(
      regressiveByStep,
      "step",
    ) as BottleneckReport["regressiveByStep"],
    failByEvent: toSortedArray(
      failByEvent,
      "event",
    ) as BottleneckReport["failByEvent"],
  };
};
export const percentileIndex = (length: number, p: number) => Math.min(length - 1, Math.max(0, Math.ceil((p / 100) * length) - 1));
const percentile = (values: number[], p: number): number | null => {
  if (!values.length) return null;
  const sorted = [...values].sort((a, b) => a - b);
  const idx = percentileIndex(sorted.length, p);
  return sorted[idx];
};
export interface DocKpiEdge {
  /** 起点状态码（空串 = 生命周期起点；展示经 stateNames 中文化） */
  from: string;
  /** 到达状态码；跨单据边时为下游单据类型码 */
  to: string;
  /** 跨单据边：true 时 to 为下游单据类型（如 审核→发货单 = 末次状态迁移 → 首张下游单生成） */
  crossDoc?: boolean;
  /** 样本数（经过该边的迁移次数） */
  count: number;
  avgMs: number | null;
  p50: number | null;
}
export interface DocKpiReport {
  orderType: string;
  /** 期内活跃单数（有埋点生命周期的单） */
  docTotal: number;
  /** 闭环单数 */
  closedCount: number;
  /** 闭环率 = 闭环单 / 总单 */
  closeRate: number | null;
  /** 平均总时长（闭环单：首事件 → 闭环点）；未闭环单不入均值 */
  fullMsAvg: number | null;
  fullMsP50: number | null;
  fullMsP90: number | null;
  /** 环节平均时长（迁移边 waitMs 分组，按 avgMs 降序——最耗时环节在最上） */
  edges: DocKpiEdge[];
  /** 操作成功率：带结果的按钮动作中 success 占比 */
  actionTotal: number;
  actionSuccess: number;
  actionSuccessRate: number | null;
  /** 一次通过率 = 闭环且无成功回退动作的单 / 闭环单 */
  firstPassRate: number | null;
  /** 单均返工 = 成功回退动作总数 / 总单数（失败尝试未造成真实回退，不计） */
  avgRework: number | null;
  /** 停滞单数：未闭环且最近事件距今 > stuckMs */
  stuckCount: number;
  /** 失败原因 Top3（fail_reason 优先，兜底动作名） */
  topFailReasons: { reason: string; count: number }[];
}
export interface FlowKpi {
  sourceType: string;
  targetType: string;
  /** 产生了目标类型下游单的上游单数 */
  convertedSources: number;
  /** 上游单总数 */
  sourceTotal: number;
  convertRate: number | null;
  /** 平均转化时长：上游单首事件 → 最早目标类型流转边关系时间 */
  convertMsAvg: number | null;
}
export interface DocKpiState {
  orderType: string;
  docTotal: number;
  fullList: number[];
  edgeMap: Map<string, { waits: number[]; crossDoc: boolean }>;
  failReasons: Map<string, number>;
  closedCount: number;
  firstPassCount: number;
  reworkTotal: number;
  stuckCount: number;
  actionTotal: number;
  actionSuccess: number;
}
export const buildDocKpis = (
  lifecycles: OrderLifecycle[],
  flowGraph: FlowGraph,
  options: {
    /** 按单据类型取分析口径（缺省回退 DEFAULT_ANALYSIS_PROFILE） */
    resolveOrderProfile?: (orderType: string) => ChainAnalysisProfile;
    /** 期望输出的单据类型全集（registry.docTypeOrder）：无数据类型也输出 docTotal=0 空报告（看板空态卡片） */
    orderTypes?: string[];
    now?: number;
    stuckMs?: number;
    collect?: (state: DocKpiState) => void;
  } = {},
): DocKpiReport[] => {
  const {
    resolveOrderProfile,
    orderTypes,
    now = Date.now(),
    stuckMs = 24 * 3600 * 1000,
  } = options;
  const profileOf = (t: string): ChainAnalysisProfile =>
    resolveOrderProfile?.(t) ?? DEFAULT_ANALYSIS_PROFILE;

  /** 单据闭环点时间戳：min(履约成功, 关闭成功, 最早下游流转边关系时间)；无 → null */
  const closedTsOf = (l: OrderLifecycle): number | null => {
    const p = profileOf(l.orderType);
    let ts: number | null = null;
    const hit = (t: number) => {
      if (ts === null || t < ts) ts = t;
    };
    for (const a of l.actions) {
      if (a.result !== "success") continue;
      if (
        p.fulfillCodes.has(a.eventCode || "") ||
        p.closeCodes.has(a.eventCode || "")
      ) {
        hit(a.timestamp);
      }
    }
    for (const e of
      flowGraph.downIndex.get(docKey(l.orderType, l.orderFid)) ?? []) {
      hit(e.relationTs);
    }
    return ts;
  };

  // 按单据类型分组
  const byType = new Map<string, OrderLifecycle[]>();
  for (const l of lifecycles) {
    if (!byType.has(l.orderType)) byType.set(l.orderType, []);
    byType.get(l.orderType)!.push(l);
  }

  // 输出顺序：注册的 docTypeOrder 优先（无数据类型补 docTotal=0 空报告），其后是数据中出现但未注册的类型
  const outputOrder: string[] = [...(orderTypes ?? [])];
  for (const t of byType.keys()) {
    if (!outputOrder.includes(t)) outputOrder.push(t);
  }

  return outputOrder.map((orderType) => {
    const docs = byType.get(orderType) ?? [];
    const p = profileOf(orderType);
    const fullList: number[] = [];
    // 迁移边分组：key=`from→to`；crossDoc 边 to 为下游单据类型码（与状态码不冲突）
    const edgeMap = new Map<string, { waits: number[]; crossDoc: boolean }>();
    const failReasons = new Map<string, number>();
    let closedCount = 0;
    let firstPassCount = 0;
    let reworkTotal = 0;
    let stuckCount = 0;
    let actionTotal = 0;
    let actionSuccess = 0;

    for (const l of docs) {
      const closedTs = closedTsOf(l);
      // 首事件时间：lifecycle 仅存 totalMs/lastActiveTs，恒等式回推
      const firstTs = l.lastActiveTs - l.totalMs;
      let reworked = false;

      for (const a of l.actions) {
        if (a.result) {
          actionTotal += 1;
          if (a.result === "success") {
            actionSuccess += 1;
          } else if (a.result !== "cancel") {
            // 失败原因：动作自身触发的接口/校验明细取 fail_reason，兜底动作名
            const reason =
              a.behaviors.find((b) => b.failReason)?.failReason ||
              a.eventName ||
              "unknown";
            failReasons.set(reason, (failReasons.get(reason) || 0) + 1);
          }
        }
        if (a.result === "success" && p.regressiveCodes.has(a.eventCode || "")) {
          reworkTotal += 1;
          reworked = true;
        }
      }

      if (closedTs !== null) {
        closedCount += 1;
        fullList.push(Math.max(0, closedTs - firstTs));
        if (!reworked) firstPassCount += 1;
      } else if (now - l.lastActiveTs > stuckMs) {
        stuckCount += 1;
      }

      for (const t of l.transitions) {
        if (t.waitMs === null) continue;
        const key = `${t.from ?? ""}→${t.to ?? ""}`;
        if (!edgeMap.has(key)) edgeMap.set(key, { waits: [], crossDoc: false });
        edgeMap.get(key)!.waits.push(t.waitMs);
      }

      // 跨单据环节边：最后一次状态迁移（无迁移用首事件）→ 各目标类型首张下游单，如 审核 → 发货单
      const downEdges =
        flowGraph.downIndex.get(docKey(l.orderType, l.orderFid)) ?? [];
      if (downEdges.length) {
        const lastT = l.transitions[l.transitions.length - 1];
        const fromState = lastT?.to ?? "";
        const fromTs = lastT?.timestamp ?? firstTs;
        // 同目标类型多下游单取最早（首次转化）
        const firstByTarget = new Map<string, number>();
        for (const e of downEdges) {
          const cur = firstByTarget.get(e.orderType);
          if (cur === undefined || e.relationTs < cur)
            firstByTarget.set(e.orderType, e.relationTs);
        }
        for (const [target, relTs] of firstByTarget) {
          const wait = relTs - fromTs;
          if (wait < 0) continue; // 关系时间早于迁移时间（数据乱序），不计
          const key = `${fromState}→${target}`;
          if (!edgeMap.has(key)) edgeMap.set(key, { waits: [], crossDoc: true });
          edgeMap.get(key)!.waits.push(wait);
        }
      }
    }

    const state: DocKpiState = {
      orderType, docTotal: docs.length, fullList, edgeMap, failReasons,
      closedCount, firstPassCount, reworkTotal, stuckCount, actionTotal, actionSuccess,
    };
    options.collect?.(state);
    return finishDocKpi(state);
  });
};
export function finishDocKpi(state: DocKpiState): DocKpiReport {
  const { orderType, docTotal, fullList, edgeMap, failReasons, closedCount,
    firstPassCount, reworkTotal, stuckCount, actionTotal, actionSuccess } = state;
  return {
      orderType,
      docTotal,
      closedCount,
      closeRate: docTotal ? closedCount / docTotal : null,
      fullMsAvg: fullList.length
        ? Math.round(fullList.reduce((s, v) => s + v, 0) / fullList.length)
        : null,
      fullMsP50: percentile(fullList, 50),
      fullMsP90: percentile(fullList, 90),
      edges: [...edgeMap.entries()]
        .map(([key, { waits, crossDoc }]) => {
          const [from, to] = key.split("→");
          return {
            from,
            to,
            crossDoc,
            count: waits.length,
            avgMs: Math.round(waits.reduce((s, v) => s + v, 0) / waits.length),
            p50: percentile(waits, 50),
          };
        })
        .sort((a, b) => (b.avgMs ?? 0) - (a.avgMs ?? 0)),
      actionTotal,
      actionSuccess,
      actionSuccessRate: actionTotal ? actionSuccess / actionTotal : null,
      firstPassRate: closedCount ? firstPassCount / closedCount : null,
      avgRework: docTotal ? reworkTotal / docTotal : null,
      stuckCount,
      topFailReasons: [...failReasons.entries()]
        .map(([reason, count]) => ({ reason, count }))
        .sort((a, b) => b.count - a.count)
        .slice(0, 3),
    };
}
export const buildFlowKpi = (
  lifecycles: OrderLifecycle[],
  flowGraph: FlowGraph,
  sourceType: string,
  targetType: string,
): FlowKpi => {
  const sources = lifecycles.filter((l) => l.orderType === sourceType);
  let converted = 0;
  const costList: number[] = [];
  for (const l of sources) {
    const edges = (
      flowGraph.downIndex.get(docKey(l.orderType, l.orderFid)) ?? []
    ).filter((e) => e.orderType === targetType);
    if (!edges.length) continue;
    converted += 1;
    const firstTs = l.lastActiveTs - l.totalMs;
    costList.push(
      Math.max(0, Math.min(...edges.map((e) => e.relationTs)) - firstTs),
    );
  }
  return {
    sourceType,
    targetType,
    convertedSources: converted,
    sourceTotal: sources.length,
    convertRate: sources.length ? converted / sources.length : null,
    convertMsAvg: costList.length
      ? Math.round(costList.reduce((s, v) => s + v, 0) / costList.length)
      : null,
  };
};
