
export const ANALYZER_VERSION = "tracking-v2.6";
export const SUMMARY_MAX_BYTES = 1024 * 1024;
export const CANONICAL_MAX_BYTES = 128 * 1024 * 1024;
export const APPEND_BATCH = 500;
export const MERGE_BATCH = 500;
export const STREAM_PAGE = 1000;
export type QueryStatus = "queued" | "running" | "ready" | "failed" | "cancelled" | "expired";
export type ComponentStatus = "ready" | "loading" | "partial" | "failed" | "unsupported";
export type PayloadStatus = "complete" | "not_loaded" | "unavailable" | "truncated";
export interface ArchiveWindow {
  from: number;
  to: number;
  source: "archive" | "sls";
  generation?: string;
  revision?: string;
  fallback?: boolean;
  receivedTo?: number;
}
export interface FixedQueryScope {
  store: "file" | "sls" | "vtraces" | "hybrid";
  env?: EnvFilter;
  app?: string;
  /** 本地多来源报告的应用与通道全集；app/topic 保留为主来源展示。 */
  apps?: string[];
  topics?: string[];
  /** 报告的严格配置来源：topic 不参与业务归属，缺失 order_type 不补默认值。 */
  sourcePolicy?: "configured-node-v1" | "node-key-v2";
  nodeApps?: { name: string; platform: "pc" | "rn" }[];
  chain?: string;
  from: number;
  to: number;
  archive?: ArchiveWindow[];
  compare?: { from: number; to: number; archive?: ArchiveWindow[]; error?: { code: string; message: string } };
  orderTypes?: string[];
  orderFids?: string[];
  /** 仅服务端派生查询填写，不接受客户端直接指定结果 ID。 */
  parentResultId?: string;
}
export interface DataQuality {
  complete: boolean;
  source: "file" | "sls" | "vtraces" | "hybrid";
  coverage: { from: number; to: number; complete: boolean }[];
  warnings: string[];
  componentStatus: Record<"business" | "compare" | "pageStats" | "jsErrors", ComponentStatus>;
}
export interface TraceSummary {
  key: string;
  traceId: string;
  chainId?: string;
  outcome: TraceRecord["outcome"];
  startTime: number;
  endTime: number;
  durationMs: number;
  path: string[];
  pathCount: number;
  failCount: number;
  regressiveCount: number;
  eventCount: number;
  hasSummary: boolean;
  orderFids: (string | number)[];
  orderCount: number;
  userName?: string;
  truncatedFields?: string[];
}
export interface OrderListItem {
  key: string;
  orderType: string;
  orderFid: string;
  orderNo?: string;
  totalMs: number;
  lastActiveTs: number;
  successCount: number;
  actionCount: number;
  upstreamCount: number;
  downstreamCount: number;
  upstream: FlowEdge[];
  downstream: FlowEdge[];
}
export const SUMMARY_DIMENSIONS = ["docKpis", "flowKpis", "funnel", "docTypeStats", "regressions", "failures", "compareDocKpis", "compareFlowKpis"] as const;
export type SummaryDimension = typeof SUMMARY_DIMENSIONS[number];
export interface SummaryFacts {
  docTotal: number;
  compareEmpty: boolean;
  regressionTotal: number;
  failureTotal: number;
  enterCount: number;
  funnelMax: number;
  worstEdge: { from: string; to: string; rate: number; lost: number } | null;
  slowestEdge: { from: string; to: string; ms: number } | null;
}
export type SummaryDocKpi = DocKpiReport & { edgePage?: { total: number; shown: number }; reasonPage?: { total: number; shown: number } };
export interface SummaryDimensionPage<T = unknown> extends DetailSegment<T> {
  dimension: SummaryDimension;
  revision: string;
  offset: number;
  comparisons?: SummaryDocKpi[];
}
export interface DashboardSummary {
  eventCount: number;
  focusChainId: string;
  docKpis: SummaryDocKpi[];
  flowKpis: AnalysisResult["flowKpis"];
  funnel: AnalysisResult["funnel"];
  compare: (Omit<NonNullable<AnalysisResult["compare"]>, "docKpis"> & { docKpis: SummaryDocKpi[] }) | null;
  docTypeStats: AnalysisResult["docTypeStats"];
  nodes: Record<string, { docCount: number; success: number; total: number }>;
  traceStats: { total: number; done: number; stuck: number };
  bottlenecks: {
    stuckCount: number;
    samples: TraceSummary[];
    regressiveByStep: AnalysisResult["bottlenecks"]["regressiveByStep"];
    failByEvent: AnalysisResult["bottlenecks"]["failByEvent"];
  };
  config: AnalysisConfig;
  displayPage?: { parts: number; bytes: number };
  dimensions?: Partial<Record<SummaryDimension, { total: number; shown: number }>>;
  facts?: SummaryFacts;
}
export interface SummaryDisplayPage extends DetailSegment<string> { revision: string; offset: number }
export interface QueryView {
  queryId: string;
  status: QueryStatus;
  phase: string;
  scope: FixedQueryScope;
  revision: string;
  configVersion: string;
  analyzerVersion: string;
  generatedAt?: string;
  expiresAt: string;
  progress: { segments?: number; rows?: number; phase?: string } | null;
  summary: DashboardSummary | null;
  quality: DataQuality | null;
  error?: { code: string; message: string; retryable: boolean };
}
export interface ExportView {
  exportId: string;
  status: QueryStatus;
  phase: string;
  revision: string;
  expiresAt: string;
  rows: number;
  bytes?: number;
  sha256?: string;
  downloadUrl?: string;
  details?: {
    format: "canonical-ndjson";
    fields: string[];
    fieldPolicy: string;
    scope: Pick<FixedQueryScope, "store" | "env" | "app" | "chain" | "from" | "to">;
    configVersion: string;
    analyzerVersion: string;
    quality: Pick<DataQuality, "complete" | "warnings">;
  };
  error?: { code: string; message: string; retryable: boolean };
}
export interface PageResult<T> {
  items: T[];
  total: number;
  page: number;
  pageSize: number;
}
export interface CursorPage<T> {
  items: T[];
  nextCursor: string | null;
  hasMore: boolean;
  countStatus: "unknown" | "exact";
  total?: number;
}
export interface EventListItem {
  id: string;
  timestamp: number;
  eventCode: string;
  eventName: string;
  step: string;
  actionResult: string;
  orderType?: string;
  orderFid?: string;
  orderNo?: string;
  orderCount: number;
  traceId?: string;
  actorName?: string;
  failReason?: string;
  apiDuration?: number;
  userRef?: string;
  payloadStatus: PayloadStatus;
  truncatedFields?: string[];
}
export interface EventDetail {
  event: BaseEvent;
  payloadStatus: PayloadStatus;
  readAt: string;
  reproducible: boolean;
  warning?: string;
  truncatedFields?: string[];
}
export type OrderTimelineItem =
  | { kind: "action"; index: number; timestamp: number; value: OrderLifecycle["actions"][number] }
  | { kind: "transition"; index: number; timestamp: number; value: OrderLifecycle["transitions"][number] }
  | { kind: "lead" | "trailing"; index: number; timestamp: number; value: OrderLifecycle["leadEvents"][number] };
export interface DetailSegment<T> { items: T[]; total: number; previousOffset: number | null; nextOffset: number | null }
export interface OrderDetailPage {
  item: OrderListItem;
  lifecycle: OrderLifecycle;
  upstream: FlowEdge[];
  downstream: FlowEdge[];
  totalActions: number;
  totalTransitions: number;
  upstreamTotal: number;
  downstreamTotal: number;
  timeline: OrderTimelineItem[];
  timelineTotal: number;
  previousOffset: number | null;
  relationOffset: number;
  nextRelationOffset: number | null;
  operatorOffset: number;
  operatorTotal: number;
  previousOperatorOffset: number | null;
  nextOperatorOffset: number | null;
  nextOffset: number | null;
}
export type QueryUserDetail = UserDetail;
