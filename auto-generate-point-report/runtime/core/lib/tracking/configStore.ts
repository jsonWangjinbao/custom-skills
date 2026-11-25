import { DEFAULT_ANALYSIS_PROFILE } from "./chainAnalyzer";
export const RESULT_NAMES: Record<string, string> = {
  success: "成功",
  fail: "失败",
  cancel: "取消",
  validate_fail: "校验失败",
};
export const OUTCOME_NAMES: Record<string, string> = {
  done: "完成",
  abort: "放弃",
  timeout: "悬置",
  unload: "关闭页面",
  unknown: "未知",
};
export const EXTERNAL_DOC_TYPE_NAMES: Record<string, string> = {
  RECEIVE: "采购收货",
  STORE_IN: "门店调入",
  WHOLESALE_RETURN: "批发退货",
  TRANSFER: "仓间调拨",
  CROSS_RECEIVE: "越库收货",
  CONSIGN_IN_ORDER: "寄售入库",
};
export function profileOfNode(
  node: DocNodeDTO | undefined,
  global?: GlobalConfig,
): ChainAnalysisProfile {
  const dp = global?.defaultProfile;
  const fallback = {
    regressiveCodes:
      dp?.regressiveCodes ?? [...DEFAULT_ANALYSIS_PROFILE.regressiveCodes],
    fulfillCodes: dp?.fulfillCodes ?? [...DEFAULT_ANALYSIS_PROFILE.fulfillCodes],
    closeCodes: dp?.closeCodes ?? [...DEFAULT_ANALYSIS_PROFILE.closeCodes],
    intentSteps: dp?.intentSteps ?? [...DEFAULT_ANALYSIS_PROFILE.intentSteps],
  };
  if (!node) {
    return {
      regressiveCodes: new Set(fallback.regressiveCodes),
      fulfillCodes: new Set(fallback.fulfillCodes),
      closeCodes: new Set(fallback.closeCodes),
      intentSteps: new Set(fallback.intentSteps),
    };
  }
  return {
    regressiveCodes: new Set(node.regressiveCodes ?? fallback.regressiveCodes),
    fulfillCodes: new Set(node.fulfillCodes ?? fallback.fulfillCodes),
    closeCodes: new Set(node.closeCodes ?? fallback.closeCodes),
    intentSteps: new Set(node.intentSteps ?? fallback.intentSteps),
  };
}
export function topoOrderNodeIds(graph: ChainGraph): string[] {
  const byX = (a: GraphNodeInstance, b: GraphNodeInstance) =>
    a.x - b.x || a.nodeId.localeCompare(b.nodeId);
  const indeg = new Map<string, number>(graph.nodes.map((n) => [n.nodeId, 0]));
  for (const e of graph.edges) {
    if (indeg.has(e.target)) indeg.set(e.target, (indeg.get(e.target) ?? 0) + 1);
  }
  const queue = graph.nodes.filter((n) => !indeg.get(n.nodeId)).sort(byX);
  const result: string[] = [];
  const placed = new Set<string>();
  const nodeById = new Map(graph.nodes.map((n) => [n.nodeId, n]));
  while (queue.length) {
    const cur = queue.shift()!;
    if (placed.has(cur.nodeId)) continue;
    placed.add(cur.nodeId);
    result.push(cur.nodeId);
    for (const e of graph.edges) {
      if (e.source !== cur.nodeId || !indeg.has(e.target)) continue;
      const d = (indeg.get(e.target) ?? 0) - 1;
      indeg.set(e.target, d);
      if (d === 0) {
        const t = nodeById.get(e.target);
        if (t) {
          queue.push(t);
          queue.sort(byX);
        }
      }
    }
  }
  for (const n of graph.nodes.filter((n) => !placed.has(n.nodeId)).sort(byX)) {
    result.push(n.nodeId);
  }
  return result;
}
export function buildDisplayConfig(
  cfg: TrackingConfig,
  opts: { docTypeOrder: string[]; defaultChainId: string },
) {
  const dp = cfg.global.defaultProfile;
  const fallback = {
    regressiveCodes:
      dp?.regressiveCodes ?? [...DEFAULT_ANALYSIS_PROFILE.regressiveCodes],
    fulfillCodes: dp?.fulfillCodes ?? [...DEFAULT_ANALYSIS_PROFILE.fulfillCodes],
    closeCodes: dp?.closeCodes ?? [...DEFAULT_ANALYSIS_PROFILE.closeCodes],
    intentSteps: dp?.intentSteps ?? [...DEFAULT_ANALYSIS_PROFILE.intentSteps],
  };
  return {
    chains: cfg.nodes.map((n) => ({
      chainId: n.nodeKey,
      orderType: n.nodeKey,
      stepOrder: n.stepOrder ?? [],
      stepNames: n.stepNames ?? {},
      stateNames: n.stateNames ?? {},
      regressiveCodes: n.regressiveCodes ?? fallback.regressiveCodes,
      fulfillCodes: n.fulfillCodes ?? fallback.fulfillCodes,
      closeCodes: n.closeCodes ?? fallback.closeCodes,
      intentSteps: n.intentSteps ?? fallback.intentSteps,
    })),
    // 节点库优先：DB 是运行时唯一事实来源，外部枚举只兜底未建节点的类型码
    orderTypeNames: {
      ...EXTERNAL_DOC_TYPE_NAMES,
      ...Object.fromEntries(cfg.nodes.map((n) => [n.nodeKey, n.name])),
    },
    docTypeOrder: opts.docTypeOrder,
    defaultChainId: opts.defaultChainId,
    resultNames: RESULT_NAMES,
    outcomeNames: OUTCOME_NAMES,
  };
}
