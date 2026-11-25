import { ServiceError } from "@/lib/serviceError";
import { analyzeWindow, summarizeAnalysis } from "./queryAnalysis";
import { summaryFacts } from "./querySummary";
import { matchesAnalysisTarget } from "./queryProjection";
import { canonicalEqual, identityOf } from "./queryRepository";
import { CANONICAL_MAX_BYTES } from "./queryTypes";
export function canonicalJson(value: unknown): string {
  if (value === null || typeof value !== "object") return JSON.stringify(value) ?? "null";
  if (Array.isArray(value)) return `[${value.map(canonicalJson).join(",")}]`;
  const record = value as Record<string, unknown>;
  return `{${Object.keys(record).sort().map((key) => `${JSON.stringify(key)}:${canonicalJson(record[key])}`).join(",")}}`;
}
export function createDedupe(generation: string): Dedupe {
  const unique = new Map<string, BaseEvent>();
  let duplicates = 0;
  return {
    absorb(event: BaseEvent) {
      const key = identityOf(event, generation);
      const previous = unique.get(key);
      if (!previous) { unique.set(key, event); return false; }
      if (!canonicalEqual(previous, event)) throw new ServiceError("EVENT_ID_CONFLICT", "相同事件标识的数据不一致，未产出结果", 422);
      duplicates++;
      return true;
    },
    events() {
      // 时间序 + 物理引用兜底排序：结果与到达顺序无关，可复现。
      return [...unique.values()].sort((left, right) =>
        (left.timestamp ?? 0) - (right.timestamp ?? 0) || String(left.sourceRef?.key ?? "").localeCompare(String(right.sourceRef?.key ?? "")));
    },
    get size() { return unique.size; },
    get duplicates() { return duplicates; },
  };
}
export function analyzeEvents(events: BaseEvent[], config: TrackingConfig, scope: FixedQueryScope): { summary: DashboardSummary; bytes: number; traceOutcomes: Record<string, number> } {
  if (scope.sourcePolicy && events.some((event) => !matchesAnalysisTarget(event, scope))) throw new ServiceError("REPORT_SOURCE_SCOPE_MISMATCH", "事件不符合节点配置范围，拒绝聚合", 422);
  if (!events.length) throw new ServiceError("COMPUTE_NO_EVENTS", "固定范围内没有命中任何事件；这是零结果，不代表采集正常或业务正常", 422);
  const analysis = analyzeWindow(events, config, scope);
  const { summary } = summarizeAnalysis(analysis);
  const facts = summaryFacts(summary);
  const bytes = Buffer.byteLength(JSON.stringify(summary));
  if (bytes > CANONICAL_MAX_BYTES) throw new ServiceError("SUMMARY_TOO_LARGE", `核心指标快照 ${bytes} 字节超出预算，未截断产出`, 413);
  // 任务链结局完整分布：summary.traceStats 只有 total/done/stuck，报告需要 abort/timeout/unload/unknown 的分项。
  const traceOutcomes: Record<string, number> = {};
  for (const trace of analysis.traces) traceOutcomes[trace.outcome] = (traceOutcomes[trace.outcome] ?? 0) + 1;
  return { summary: { ...summary, facts }, bytes, traceOutcomes };
}
