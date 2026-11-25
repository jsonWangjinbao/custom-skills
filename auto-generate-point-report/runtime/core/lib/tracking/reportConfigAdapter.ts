import { z } from "zod";
import { DEFAULT_GLOBAL_CONFIG, nodePlatformsSchema } from "@/lib/config/types";
import { ServiceError } from "@/lib/serviceError";
const codes = z.array(z.string().min(1).max(191)).nullish();
const names = z.record(z.string().min(1).max(191), z.string().max(191)).nullish();
const dictionarySchema = z.object({
  sls: z.object({ topic: z.string().min(1).max(200), project: z.string().min(1).max(200), logstore: z.string().min(1).max(200) }),
  apps: z.array(z.object({ name: z.string().min(1).max(191), platform: z.enum(["pc", "rn"]), label: z.string().max(191).optional() })).default([]),
  bizFields: z.array(z.string().regex(/^[a-z][a-z0-9_]{0,63}$/)).min(1),
  chainSteps: z.array(z.object({ code: z.string().min(1).max(64), name: z.string().min(1).max(191) })).default([]),
  defaultProfile: z.object({ regressiveCodes: codes, fulfillCodes: codes, closeCodes: codes, intentSteps: codes }).partial().default({}),
  nodes: z.array(z.object({
    nodeKey: z.string().regex(/^[A-Za-z][A-Za-z0-9_]{0,63}$/),
    name: z.string().min(1).max(191),
    category: z.string().max(191).default(""),
    tracked: z.boolean(),
    pageId: z.string().max(191).nullish(),
    pageRoute: z.string().max(500).nullish(),
    stepOrder: codes,
    stepNames: names,
    stateNames: names,
    regressiveCodes: codes,
    fulfillCodes: codes,
    closeCodes: codes,
    intentSteps: codes,
    platforms: nodePlatformsSchema.nullish(),
  })).min(1),
  retrievedAt: z.string().max(64).optional(),
});
export type ReportDictionary = z.input<typeof dictionarySchema>;
export function assertConfiguredReportScope(raw: unknown, scope: FixedQueryScope): void {
  if (!scope.sourcePolicy) return; // 历史归档仍可离线检查；skill 会拒绝将其作为新生产任务。
  const dictionary = dictionarySchema.parse(raw);
  if (scope.sourcePolicy === "node-key-v2") {
    if (scope.orderTypes?.length !== 1 || scope.app || scope.apps?.length || scope.topics?.length || scope.nodeApps?.length) throw new ServiceError("CONFIGURED_NODE_SCOPE_REQUIRED", "节点报告仅按节点标识确定业务来源", 422);
    const node = dictionary.nodes.find((item) => item.nodeKey === scope.orderTypes![0]);
    if (!node?.tracked) throw new ServiceError("REPORT_CONFIG_SCOPE_MISMATCH", "节点未接入或不在冻结配置中", 422);
    return;
  }
  if (scope.sourcePolicy !== "configured-node-v1" || scope.orderTypes?.length !== 1 || scope.topics?.length) throw new ServiceError("CONFIGURED_NODE_SCOPE_REQUIRED", "报告必须使用单节点配置范围，topic 不能代替业务边界", 422);
  const node = dictionary.nodes.find((item) => item.nodeKey === scope.orderTypes![0]);
  const expected: NonNullable<FixedQueryScope["nodeApps"]> = [];
  for (const platform of ["pc", "rn"] as const) {
    const profile = node?.platforms?.[platform];
    if (!profile?.pages.some((page) => page.events.length || page.extraEvents.length)) continue;
    const names = [...new Set(profile.appNames ?? [])].sort();
    if (!names.length) throw new ServiceError("NODE_APP_BINDING_MISSING", `节点 ${node!.nodeKey} 的 ${platform} 缺少应用绑定`, 422);
    expected.push(...names.map((name) => ({ name, platform })));
  }
  const sort = (apps: typeof expected) => [...apps].sort((a, b) => a.name < b.name ? -1 : a.name > b.name ? 1 : a.platform < b.platform ? -1 : a.platform > b.platform ? 1 : 0);
  const same = (a: typeof expected, b: typeof expected) => JSON.stringify(sort(a)) === JSON.stringify(sort(b));
  const names = [...new Set(expected.map((app) => app.name))].sort();
  if (!expected.length || !same(expected, scope.nodeApps ?? []) || JSON.stringify(names) !== JSON.stringify([...(scope.apps ?? (scope.app ? [scope.app] : []))].sort()) || scope.app !== names[0]) throw new ServiceError("REPORT_CONFIG_SCOPE_MISMATCH", "报告应用或平台范围不符合冻结节点配置", 422);
}
const listOf = (value: string[] | null | undefined): string[] | null => (Array.isArray(value) ? value : null);
const recordOf = (value: Record<string, string> | null | undefined): Record<string, string> | null => (value && typeof value === "object" ? value : null);
const fallbackOf = (value: string[] | null | undefined): string[] | undefined => (Array.isArray(value) ? value : undefined);
export function reportConfigToTracking(raw: unknown): { config: FrozenTrackingConfig; degraded: string[] } {
  const parsed = dictionarySchema.safeParse(raw);
  if (!parsed.success) throw new ServiceError("INVALID_REPORT_DICTIONARY", "报告配置字典不合法，请重新执行 discover", 422);
  const dictionary = parsed.data;
  const degraded: string[] = [];
  const nodes: DocNodeDTO[] = dictionary.nodes.map((node) => ({
    // 白名单不含数据库主键；nodeById 只服务链条拓扑，而链条范围本地不支持。
    id: node.nodeKey,
    nodeKey: node.nodeKey,
    name: node.name,
    category: node.category,
    desc: null,
    tracked: node.tracked,
    pageId: node.pageId ?? null,
    pageRoute: node.pageRoute ?? null,
    stepOrder: listOf(node.stepOrder),
    stepNames: recordOf(node.stepNames),
    stateNames: recordOf(node.stateNames),
    regressiveCodes: listOf(node.regressiveCodes),
    fulfillCodes: listOf(node.fulfillCodes),
    closeCodes: listOf(node.closeCodes),
    intentSteps: listOf(node.intentSteps),
    platforms: node.platforms ?? null,
    lastImplAt: null,
    createdAt: dictionary.retrievedAt ?? "",
    updatedAt: dictionary.retrievedAt ?? "",
  }));
  if (nodes.some((node) => !node.stateNames)) degraded.push("配置字典未提供 stateNames，单据状态展示名降级为空");
  const global: GlobalConfig = {
    ...DEFAULT_GLOBAL_CONFIG,
    sls: { ...dictionary.sls },
    apps: dictionary.apps.map((app) => ({ name: app.name, platform: app.platform, label: app.label })),
    chainSteps: dictionary.chainSteps,
    // 字典里的 bizFields 是启用态字段名清单；还原为定义形态，禁用字段不出现在字典即不投影。
    bizFields: dictionary.bizFields.map((name) => ({ name, enabled: true })),
    defaultProfile: {
      regressiveCodes: fallbackOf(dictionary.defaultProfile.regressiveCodes),
      fulfillCodes: fallbackOf(dictionary.defaultProfile.fulfillCodes),
      closeCodes: fallbackOf(dictionary.defaultProfile.closeCodes),
      intentSteps: fallbackOf(dictionary.defaultProfile.intentSteps),
    },
  };
  return { config: { nodes, chains: [], global }, degraded };
}
export function assertLocalScopeSupported(scope: Pick<FixedQueryScope, "chain">): void {
  if (scope.chain) throw new ServiceError("LOCAL_CHAIN_SCOPE_UNSUPPORTED", "本地报告计算不支持跨节点链条范围，请改用单节点范围", 422);
}
