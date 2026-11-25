import { ServiceError } from "@/lib/serviceError";
import { buildDocKpis, buildDocTypeOverview, buildFlowGraph, buildFlowKpi, buildFunnel, buildOrderLifecycles, buildTraces, docKey, findBottlenecks } from "./chainAnalyzer";
import { buildDisplayConfig, profileOfNode, topoOrderNodeIds } from "./configStore";
import { boundedResponse, displayText, eventOrders, keyOf, previewDisplayFields, previewOrderItem } from "./queryProjection";
import { CANONICAL_MAX_BYTES } from "./queryTypes";
export type FrozenTrackingConfig = Pick<TrackingConfig, "nodes" | "chains" | "global">;
export const freezeConfig = (config: TrackingConfig): FrozenTrackingConfig => ({
  nodes: config.nodes, chains: config.chains, global: config.global,
});
export function restoreConfig(config: FrozenTrackingConfig): TrackingConfig {
  return { ...config,
    nodeById: new Map(config.nodes.map((node) => [node.id, node])),
    nodeByKey: new Map(config.nodes.map((node) => [node.nodeKey, node])),
    chainByKey: new Map(config.chains.map((chain) => [chain.chainKey, chain])),
  };
}
export function scopedOrderTypes(cfg: TrackingConfig, scope: FixedQueryScope): string[] {
  const chain = scope.chain ? cfg.chainByKey.get(scope.chain) : undefined;
  if (scope.chain && !chain) throw new ServiceError("CHAIN_NOT_FOUND", "链条不存在或已删除", 404);
  return scope.orderTypes?.length ? scope.orderTypes : chain
    ? topoOrderNodeIds(chain.graph).map((id) => cfg.nodeById.get(id)?.nodeKey).filter((key): key is string => !!key)
    : cfg.nodes.filter((node) => node.tracked).map((node) => node.nodeKey);
}
export function analyzeWindow(events: BaseEvent[], cfg: TrackingConfig, scope: FixedQueryScope): AnalysisResult {
  const chain = scope.chain ? cfg.chainByKey.get(scope.chain) : undefined;
  const docTypeOrder = scopedOrderTypes(cfg, scope);
  const pairs: [string, string][] = chain
    ? chain.graph.edges.map((edge) => [cfg.nodeById.get(edge.source)?.nodeKey, cfg.nodeById.get(edge.target)?.nodeKey])
      .filter((pair): pair is [string, string] => !!pair[0] && !!pair[1])
    : docTypeOrder.slice(1).map((type, index) => [docTypeOrder[index], type]);
  const focus = docTypeOrder[0] ?? "";
  const traces = buildTraces(events, { resolveProfile: (id) => profileOfNode(id ? cfg.nodeByKey.get(id) : undefined) });
  const lifecycles = buildOrderLifecycles(events);
  const graph = buildFlowGraph(events);
  return {
    eventCount: events.length, focusChainId: focus, events, traces, lifecycles,
    funnel: buildFunnel(traces, cfg.nodeByKey.get(focus)?.stepOrder ?? []),
    flowGraph: { edges: graph.edges, upIndex: Object.fromEntries(graph.upIndex), downIndex: Object.fromEntries(graph.downIndex) },
    docKpis: buildDocKpis(lifecycles, graph, {
      resolveOrderProfile: (type) => profileOfNode(cfg.nodeByKey.get(type)),
      orderTypes: docTypeOrder, now: scope.to - 1,
    }).filter((report) => (!scope.chain && !scope.orderTypes?.length) || docTypeOrder.includes(report.orderType)),
    flowKpis: scope.orderFids?.length ? [] : pairs.filter(([from, to]) => docTypeOrder.includes(from) && docTypeOrder.includes(to)).map(([from, to]) => buildFlowKpi(lifecycles, graph, from, to)),
    compare: null, bottlenecks: findBottlenecks(traces),
    docTypeStats: buildDocTypeOverview(events, lifecycles),
    config: { ...buildDisplayConfig(cfg, { docTypeOrder, defaultChainId: focus }),
      store: scope.store, window: { from: scope.from, to: scope.to - 1 } },
  };
}
function normalizeTracePath(value: unknown): string[] {
  if (Array.isArray(value)) return value.filter((step) => step !== null && step !== undefined).map(String);
  if (typeof value !== "string") return [];
  const text = value.trim();
  if (!text) return [];
  if (text.startsWith("[")) {
    try {
      const parsed = JSON.parse(text);
      if (Array.isArray(parsed)) return parsed.filter((step) => step !== null && step !== undefined).map(String);
    } catch { /* 非 JSON 数组按分隔符文本处理 */ }
  }
  return text.split(/\s*(?:>|,|\|)\s*/).filter(Boolean);
}
export const summarizeTrace = (trace: TraceRecord): TraceSummary => {
  const path = normalizeTracePath(trace.path);
  const item = previewDisplayFields<TraceSummary>({
    key: keyOf(trace.traceId), traceId: trace.traceId, chainId: trace.chainId,
    outcome: trace.outcome, startTime: trace.startTime, endTime: trace.endTime, durationMs: trace.durationMs,
    path: path.slice(0, 30).map((step) => displayText(step, 128)), pathCount: path.length,
    failCount: trace.failEvents.length, regressiveCount: trace.regressiveEvents.length,
    eventCount: trace.events.length, orderFids: trace.orderFids.slice(0, 10), orderCount: trace.orderFids.length,
    userName: trace.userName, hasSummary: !!trace.summary,
  }, ["userName"]);
  while (Buffer.byteLength(JSON.stringify(item)) > 7 * 1024 && (item.path.length || item.orderFids.length)) {
    (item.path.length >= item.orderFids.length ? item.path : item.orderFids).pop();
  }
  const fields = [...(item.truncatedFields ?? [])];
  if (item.path.length !== path.length || item.path.some((step, i) => step !== path[i])) fields.push("path");
  if (item.orderFids.length !== trace.orderFids.length) fields.push("orderFids");
  if (fields.length) item.truncatedFields = fields;
  return boundedResponse(item, 8 * 1024);
};
export function summarizeAnalysis(analysis: AnalysisResult): { summary: DashboardSummary; orders: OrderListItem[] } {
  const stats = new Map<string, { success: number; total: number }>();
  const nodes: DashboardSummary["nodes"] = Object.create(null);
  for (const event of analysis.events) {
    const p = event.properties ?? {};
    if (p.order_type && p.action_result) {
      const n = nodes[p.order_type] ??= { docCount: 0, success: 0, total: 0 };
      n.total++;
      if (p.action_result === "success") n.success++;
    }
    if (!p.action_result) continue;
    for (const order of eventOrders(event)) {
      const key = docKey(order.type, order.fid);
      const stat = stats.get(key) ?? { success: 0, total: 0 };
      stat.total++;
      if (p.action_result === "success") stat.success++;
      stats.set(key, stat);
    }
  }
  const orders = analysis.lifecycles.map((l): OrderListItem => {
    const key = docKey(l.orderType, l.orderFid);
    const stat = stats.get(key) ?? { success: 0, total: 0 };
    (nodes[l.orderType] ??= { docCount: 0, success: 0, total: 0 }).docCount++;
    const up = analysis.flowGraph.upIndex[key] ?? [];
    const down = analysis.flowGraph.downIndex[key] ?? [];
    return previewOrderItem({ key: keyOf(l.orderType, String(l.orderFid)), orderType: l.orderType,
      orderFid: String(l.orderFid), orderNo: l.orderNo, totalMs: l.totalMs, lastActiveTs: l.lastActiveTs,
      successCount: stat.success, actionCount: stat.total, upstreamCount: up.length, downstreamCount: down.length,
      upstream: up.slice(0, 10), downstream: down.slice(0, 10) });
  });
  const summary: DashboardSummary = {
    eventCount: analysis.eventCount, focusChainId: analysis.focusChainId,
    docKpis: analysis.docKpis, flowKpis: analysis.flowKpis, funnel: analysis.funnel,
    compare: analysis.compare ?? null, docTypeStats: analysis.docTypeStats, config: analysis.config, nodes,
    traceStats: { total: analysis.traces.length, done: analysis.traces.filter((t) => t.outcome === "done").length,
      stuck: analysis.bottlenecks.stuckTraces.length },
    bottlenecks: { stuckCount: analysis.bottlenecks.stuckTraces.length,
      samples: analysis.bottlenecks.stuckTraces.slice(0, 10).map(summarizeTrace),
      regressiveByStep: analysis.bottlenecks.regressiveByStep, failByEvent: analysis.bottlenecks.failByEvent },
  };
  if (Buffer.byteLength(JSON.stringify(summary)) > CANONICAL_MAX_BYTES) {
    throw new ServiceError("METRIC_STATE_TOO_LARGE", "统计中间态超过 Worker 预算，未截断指标", 413);
  }
  return { summary, orders };
}
