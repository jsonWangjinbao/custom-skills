
export function summaryFacts(summary: DashboardSummary): SummaryFacts {
  let worstEdge: SummaryFacts["worstEdge"] = null;
  let slowestEdge: SummaryFacts["slowestEdge"] = null;
  for (let index = 1; index < summary.funnel.length; index++) {
    const previous = summary.funnel[index - 1]; const current = summary.funnel[index];
    const rate = previous.count ? current.count / previous.count : null;
    if (rate !== null && (!worstEdge || rate < worstEdge.rate)) worstEdge = { from: previous.step, to: current.step, rate, lost: previous.count - current.count };
    if (current.avgMsFromPrev !== null && (!slowestEdge || current.avgMsFromPrev > slowestEdge.ms)) slowestEdge = { from: previous.step, to: current.step, ms: current.avgMsFromPrev };
  }
  return { docTotal: summary.docKpis.reduce((sum, row) => sum + row.docTotal, 0),
    compareEmpty: !!summary.compare && summary.compare.docKpis.every((row) => row.docTotal === 0) && summary.compare.flowKpis.every((row) => row.sourceTotal === 0),
    regressionTotal: summary.bottlenecks.regressiveByStep.reduce((sum, row) => sum + row.count, 0),
    failureTotal: summary.bottlenecks.failByEvent.reduce((sum, row) => sum + row.count, 0), enterCount: summary.funnel[0]?.count ?? 0,
    funnelMax: summary.funnel.reduce((max, row) => Math.max(max, row.count), 1), worstEdge, slowestEdge };
}
