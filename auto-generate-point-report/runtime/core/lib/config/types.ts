import { z } from "zod";
export interface DocNodeDTO {
  id: string;
  /** 节点 ID（= 埋点 order_type），创建后不可改 */
  nodeKey: string;
  name: string;
  /** 节点分类（SCM / ERP / TMS / 其他，自由文本） */
  category: string;
  desc: string | null;
  /** 是否已接入埋点 */
  tracked: boolean;
  /** 页面标识（SLS page.id，PV/UV 查询锚点） */
  pageId: string | null;
  /** 页面路由（看板节点 tooltip 展示） */
  pageRoute: string | null;
  stepOrder: string[] | null;
  stepNames: Record<string, string> | null;
  stateNames: Record<string, string> | null;
  regressiveCodes: string[] | null;
  fulfillCodes: string[] | null;
  closeCodes: string[] | null;
  intentSteps: string[] | null;
  /** 按端隔离的埋点事件清单（配置中心为事实来源；null = 未配置） */
  platforms: NodePlatforms | null;
  /** skill 实施完成回写时间 */
  lastImplAt: string | null;
  /** 被引用链条数（列表接口附加） */
  refChainCount?: number;
  createdAt: string;
  updatedAt: string;
}
export type TrackingPlatform = "pc" | "rn";
export type TrackEventType = "view" | "click" | "chain";
export type TerminalKind = "fulfill" | "close";
export interface TrackEventCfg {
  /** 机器聚合用编码，snake_case，同页面内唯一 */
  code: string;
  /** 事件名称（与清单一致，如 发货单-审核） */
  name: string;
  type: TrackEventType;
  /** 所属链条环节（选项来自通用配置 chainSteps） */
  step: string;
  /** 回退类事件（卡点强信号）→ 派生入 regressiveCodes */
  regressive?: boolean;
  /** 终态事件 */
  terminal?: boolean;
  /** 终态语义（terminal=true 时必填） */
  terminalKind?: TerminalKind;
  /** 青鸟平台登记的事件标识（未登记留空，适配层回退 code） */
  qingniaoId?: string;
  /** 备注 */
  remark?: string;
}
export interface PageTrackingCfg {
  pageCode: string;
  pageName: string;
  /** 清单口径页面路径，如 SCM供应链-业务-发货单 */
  pagePath: string;
  /** SLS page.id（PV/UV 锚点）；缺省回退节点级 pageId */
  pageId?: string | null;
  pageRoute?: string | null;
  /** 字典版本 semver：事件集合有差异时保存自动 bump minor */
  eventVer: string;
  /** 清单事件（PAGE_VIEW 由保存时自动确保存在） */
  events: TrackEventCfg[];
  /** 清单外补充事件（QUERY/DETAIL_VIEW/DOC_RELATION 等过渡节点） */
  extraEvents: TrackEventCfg[];
}
export interface PlatformProfile {
  appNames?: string[];
  pages: PageTrackingCfg[];
}
export type NodePlatforms = Partial<Record<TrackingPlatform, PlatformProfile>>;
export interface GlobalConfigApp {
  name: string;
  platform: TrackingPlatform;
  /** 展示名（可选） */
  label?: string;
}
export interface ChainStepDef {
  code: string;
  name: string;
}
export interface DefaultProfileCfg {
  regressiveCodes?: string[];
  fulfillCodes?: string[];
  closeCodes?: string[];
  intentSteps?: string[];
}
export interface LlmConfig {
  /** AES-256-GCM 密文（iv.authTag.cipher 三段 base64） */
  apiKey?: string;
  /** 模型 ID（如 qwen3.8-max） */
  model?: string;
  /** OpenAI 兼容端点 baseURL */
  baseUrl?: string;
}
export interface GlobalConfig {
  /** trace 静默超时（毫秒），惯例 30 分钟（上报侧 ChainDef.idleTimeout） */
  idleTimeoutMs: number;
  /** SLS 通道（看板读取侧消费：配置 > env > 内置默认；同时供 skill 生成 reporter 引用） */
  sls?: { topic?: string; project?: string; logstore?: string };
  /** 青鸟平台标识（同上） */
  qingniao?: { appId?: string; topic?: string };
  /** 子应用清单 */
  apps: GlobalConfigApp[];
  /** 单据快照默认取数字段（toOrderSnapshot） */
  snapshotFields: string[];
  /** 环节全集（有序） */
  chainSteps: ChainStepDef[];
  /**
   * biz 子字段投影白名单（slsStore SQL 投影清单；缺省回退 DEFAULT_BIZ_FIELDS）
   * 新增对事件 properties 字段的消费时在此追加，无需改代码发版
   */
  bizFields?: BizFieldDef[];
  /**
   * 大载荷快照字段（超 SLS 分析层 ~2048 字节上限被截断，由 slsStore 回查补齐；
   * 缺省回退 DEFAULT_PAYLOAD_FIELDS）
   */
  payloadFields?: BizFieldDef[];
  defaultProfile?: DefaultProfileCfg;
  /** AI 智能分析 LLM 配置（apiKey 存密文；仅 admin 可见可改，member/owner 在 API 层被剥离） */
  llm?: LlmConfig;
}
export interface BizFieldDef {
  /** biz 子字段名（snake_case，拼进 json_extract 路径） */
  name: string;
  /** 字段解释（展示用） */
  desc?: string;
  /** 是否启用（false = 不投影/不回查） */
  enabled: boolean;
  /** 功能分组（BIZ_FIELD_GROUPS key，仅配置中心展示维度；缺省按内置字段名回填，未命中归「自定义」组） */
  group?: string;
}
export const normalizeFieldDefs = (raw: unknown): BizFieldDef[] => {
  if (!Array.isArray(raw)) return [];
  const out: BizFieldDef[] = [];
  for (const f of raw) {
    if (typeof f === "string") {
      const name = f.trim();
      if (name) out.push({ name, enabled: true, group: DEFAULT_FIELD_GROUP.get(name) });
      continue;
    }
    if (f && typeof f === "object" && typeof f.name === "string" && f.name.trim()) {
      const name = f.name.trim();
      out.push({
        name,
        desc: typeof f.desc === "string" && f.desc.trim() ? f.desc.trim() : undefined,
        enabled: f.enabled !== false,
        // 存量配置无 group：按内置字段名回填，未命中留空（UI 归「自定义」组）
        group:
          typeof f.group === "string" && f.group.trim()
            ? f.group.trim()
            : DEFAULT_FIELD_GROUP.get(name),
      });
    }
  }
  return out;
};
export const enabledFieldNames = (defs: BizFieldDef[]): string[] =>
  defs.filter((d) => d.enabled).map((d) => d.name);
export const DEFAULT_CHAIN_STEPS: ChainStepDef[] = [
  { code: "enter", name: "进入任务" },
  { code: "browse", name: "浏览/查询" },
  { code: "handle", name: "单据处理" },
  { code: "reply", name: "单据批复" },
  { code: "appoint", name: "发货预约" },
  { code: "abort", name: "异常/中断" },
  { code: "leave", name: "离开" },
];
export const DEFAULT_SNAPSHOT_FIELDS: string[] = [
  "fid",
  "order_no",
  "state",
  "appoint_state",
  "supplier_id",
  "recv_store_id",
  "item_count",
  "source_type",
  "source_fid",
  "source_order_no",
];
export const BIZ_FIELD_GROUPS = [
  { key: "event", label: "事件标识 / 链路" },
  { key: "summary", label: "trace 汇总（chain_summary）" },
  { key: "result", label: "结果 / 接口 / 错误" },
  { key: "order", label: "单据" },
  { key: "user", label: "用户 / 门店" },
  { key: "env", label: "环境 / 页面 / 校验" },
] as const;
export const DEFAULT_BIZ_FIELDS: BizFieldDef[] = [
  // 事件标识/链路
  { name: "event_code", desc: "事件编码（聚合主键，如 gen_delivery_start）", enabled: true, group: "event" },
  { name: "event_name", desc: "事件名称（展示名，如 采购订单-生成发货单-入口）", enabled: true, group: "event" },
  { name: "event_id", desc: "事件唯一 ID（去重键；WMS 1.x 缺省由 trace:seq 复原）", enabled: true, group: "event" },
  { name: "trace_id", desc: "链路追踪 ID（同一次任务链串联）", enabled: true, group: "event" },
  { name: "chain_trace_id", desc: "WMS 1.x 链路 ID（归一为 trace_id）", enabled: true, group: "event" },
  { name: "chain_id", desc: "任务链标识（= 看板 chainId / order_type）", enabled: true, group: "event" },
  { name: "chain_step", desc: "链路环节（enter/handle/...，选项来自环节全集）", enabled: true, group: "event" },
  { name: "chain_seq", desc: "WMS 1.x 页内事件序号（归一为 page_event_seq）", enabled: true, group: "event" },
  { name: "page_event_seq", desc: "页内事件序号（trace 内顺序还原）", enabled: true, group: "event" },
  { name: "is_chain_end", desc: "是否链尾事件", enabled: true, group: "event" },
  // chain_summary 汇总载荷（trace 结局/耗时/路径）
  { name: "outcome", desc: "trace 结局（done/abort/timeout/unload）", enabled: true, group: "summary" },
  { name: "duration_ms", desc: "耗时（事件或 trace 全程，毫秒）", enabled: true, group: "summary" },
  { name: "start_time", desc: "trace 开始时间（chain_summary）", enabled: true, group: "summary" },
  { name: "end_time", desc: "trace 结束时间（chain_summary）", enabled: true, group: "summary" },
  { name: "path", desc: "trace 路径（chain_summary 的节点序列）", enabled: true, group: "summary" },
  // 结果/接口/错误
  { name: "action_result", desc: "操作结果（success/fail/cancel/validate_fail）", enabled: true, group: "result" },
  { name: "fail_reason", desc: "失败原因", enabled: true, group: "result" },
  { name: "api_msg", desc: "接口返回消息", enabled: true, group: "result" },
  { name: "api_url", desc: "接口地址（apiCapture 白名单内才采集）", enabled: true, group: "result" },
  { name: "api_code", desc: "接口业务码", enabled: true, group: "result" },
  { name: "api_status", desc: "接口 HTTP 状态码", enabled: true, group: "result" },
  { name: "api_duration", desc: "接口耗时（毫秒）", enabled: true, group: "result" },
  { name: "api_params", desc: "接口入参快照（大载荷，超 2048 截断需回查补齐）", enabled: true, group: "result" },
  { name: "api_response", desc: "接口返回值快照（大载荷，超 2048 截断需回查补齐）", enabled: true, group: "result" },
  { name: "error_message", desc: "错误信息", enabled: true, group: "result" },
  { name: "error_stack", desc: "错误堆栈（大载荷，需回查补齐）", enabled: true, group: "result" },
  { name: "component_stack", desc: "前端组件堆栈（大载荷，需回查补齐）", enabled: true, group: "result" },
  // 单据
  { name: "order_no", desc: "单据编号（展示用）", enabled: true, group: "order" },
  { name: "order_fid", desc: "单据主键 fid（生命周期主键）", enabled: true, group: "order" },
  { name: "order_fids", desc: "批量单据 fid 列表", enabled: true, group: "order" },
  { name: "batch_count", desc: "批量操作单据数", enabled: true, group: "order" },
  { name: "order_type", desc: "单据类型（= 看板节点 nodeKey）", enabled: true, group: "order" },
  { name: "order_state", desc: "单据状态（操作前）", enabled: true, group: "order" },
  { name: "order_state_after", desc: "单据状态（操作后）", enabled: true, group: "order" },
  { name: "source_type", desc: "上游单据类型", enabled: true, group: "order" },
  { name: "source_fid", desc: "上游单据 fid", enabled: true, group: "order" },
  { name: "source_order_no", desc: "上游单据编号", enabled: true, group: "order" },
  // 用户/门店
  { name: "user_id", desc: "用户 ID", enabled: true, group: "user" },
  { name: "user_name", desc: "用户姓名", enabled: true, group: "user" },
  { name: "phone", desc: "用户手机号", enabled: true, group: "user" },
  { name: "user_type", desc: "用户类型", enabled: true, group: "user" },
  { name: "org_ids", desc: "组织 ID 列表", enabled: true, group: "user" },
  { name: "supplier_id", desc: "供应商 ID", enabled: true, group: "user" },
  { name: "store_id", desc: "门店 ID", enabled: true, group: "user" },
  { name: "store_name", desc: "门店名称", enabled: true, group: "user" },
  { name: "company_name", desc: "公司/管理中心名称", enabled: true, group: "user" },
  // 环境/页面/校验
  { name: "client_platform", desc: "客户端平台（PC/RN）", enabled: true, group: "env" },
  { name: "page_name", desc: "页面名称", enabled: true, group: "env" },
  { name: "report_side", desc: "上报侧标识", enabled: true, group: "env" },
  { name: "validate_fail_details", desc: "校验失败明细（字段+原因）", enabled: true, group: "env" },
  { name: "validate_fail_fields", desc: "校验失败字段列表", enabled: true, group: "env" },
  // 检测报告弹窗（SCM 发货单 v1.11.1 起；report_radio 段内句式展示切换前后录入方式）
  { name: "report_from", desc: "检测报告-录入方式切换前值（report_radio）", enabled: true, group: "env" },
  { name: "report_to", desc: "检测报告-录入方式切换后值（report_radio）", enabled: true, group: "env" },
];
const DEFAULT_FIELD_GROUP = new Map(
  DEFAULT_BIZ_FIELDS.map((d) => [d.name, d.group]),
);
export const DEFAULT_PAYLOAD_FIELDS: BizFieldDef[] = [
  { name: "api_params", desc: "接口入参快照", enabled: true },
  { name: "api_response", desc: "接口返回值快照", enabled: true },
  { name: "error_stack", desc: "错误堆栈", enabled: true },
  { name: "component_stack", desc: "前端组件堆栈", enabled: true },
];
export const DEFAULT_GLOBAL_CONFIG: GlobalConfig = {
  idleTimeoutMs: 30 * 60 * 1000,
  sls: {},
  qingniao: {},
  apps: [],
  snapshotFields: DEFAULT_SNAPSHOT_FIELDS,
  chainSteps: DEFAULT_CHAIN_STEPS,
  bizFields: DEFAULT_BIZ_FIELDS,
  payloadFields: DEFAULT_PAYLOAD_FIELDS,
};
export function hasAnyTrackEvent(
  platforms: NodePlatforms | null | undefined,
): boolean {
  if (!platforms) return false;
  return (["pc", "rn"] as const).some((k) =>
    (platforms[k]?.pages ?? []).some(
      (p) => !!p && (p.events.length > 0 || p.extraEvents.length > 0),
    ),
  );
}
export function deriveCodeSets(platforms: NodePlatforms | null | undefined): {
  regressiveCodes: string[];
  fulfillCodes: string[];
  closeCodes: string[];
} {
  const regressive = new Set<string>();
  const fulfill = new Set<string>();
  const close = new Set<string>();
  if (platforms) {
    for (const k of ["pc", "rn"] as const) {
      for (const page of platforms[k]?.pages ?? []) {
        // 表单实时预览场景（Form.List add 后 watch 快照可能瞬时含未注册的 undefined 元素）
        if (!page) continue;
        for (const e of [...page.events, ...page.extraEvents]) {
          if (!e) continue;
          if (e.regressive) regressive.add(e.code);
          if (e.terminal && e.terminalKind === "fulfill") fulfill.add(e.code);
          if (e.terminal && e.terminalKind === "close") close.add(e.code);
        }
      }
    }
  }
  return {
    regressiveCodes: [...regressive],
    fulfillCodes: [...fulfill],
    closeCodes: [...close],
  };
}
const bumpMinor = (ver: string): string => {
  const m = /^(\d+)\.(\d+)\.(\d+)$/.exec(ver);
  if (!m) return "1.0.0";
  return `${m[1]}.${Number(m[2]) + 1}.0`;
};
const eventFingerprint = (e: TrackEventCfg): string =>
  [
    e.code,
    e.name,
    e.type,
    e.step,
    e.regressive ?? false,
    e.terminal ?? false,
    e.terminalKind ?? "",
    e.qingniaoId ?? "",
    e.remark ?? "",
  ].join("\u0001");
const eventsFingerprint = (page: PageTrackingCfg): string =>
  JSON.stringify({
    events: page.events.map(eventFingerprint),
    extraEvents: page.extraEvents.map(eventFingerprint),
  });
export function normalizePlatforms(
  next: NodePlatforms,
  prev: NodePlatforms | null | undefined,
): NodePlatforms {
  const out: NodePlatforms = {};
  for (const k of ["pc", "rn"] as const) {
    const profile = next[k];
    if (!profile) continue;
    const prevPages = new Map(
      (prev?.[k]?.pages ?? []).map((p) => [p.pageCode, p]),
    );
    out[k] = {
      ...(profile.appNames ? { appNames: profile.appNames } : {}),
      pages: profile.pages.map((page) => {
        const hasPageView = page.events.some(
          (e) => e.type === "view" && e.step === "enter",
        );
        const normalized: PageTrackingCfg = {
          ...page,
          events: hasPageView
            ? page.events
            : [
                {
                  code: "view",
                  name: page.pageName,
                  type: "view" as const,
                  step: "enter",
                },
                ...page.events,
              ],
        };
        const prevPage = prevPages.get(page.pageCode);
        if (prevPage) {
          // eventVer 以 DB 为准：指纹不变保留旧版本（防旧表单值回退版本），指纹变化以旧值为基准 bump minor
          normalized.eventVer =
            eventsFingerprint(prevPage) === eventsFingerprint(normalized)
              ? prevPage.eventVer
              : bumpMinor(prevPage.eventVer);
        }
        return normalized;
      }),
    };
  }
  return out;
}
export interface GraphNodeInstance {
  nodeId: string;
  x: number;
  y: number;
  /** 展示名覆盖（空 = 用节点库标题） */
  alias?: string;
}
export interface GraphEdge {
  id: string;
  source: string;
  target: string;
  /** 该边上发生的流转动作（连线文字展示，如 审核 / 生成发货单） */
  stage?: string;
  /** 起点锚点 id（LF 锚点，如 nodeId_1_3；空 = 渲染时自动选最近锚点） */
  sourceAnchorId?: string;
  /** 终点锚点 id（同上） */
  targetAnchorId?: string;
}
export interface ChainGraph {
  nodes: GraphNodeInstance[];
  edges: GraphEdge[];
}
export interface DocChainDTO {
  id: string;
  /** 路由标识 /tracking/[chainKey] */
  chainKey: string;
  name: string;
  desc: string | null;
  accent: string;
  accentBg: string | null;
  enabled: boolean;
  sortOrder: number;
  graph: ChainGraph;
  createdAt: string;
  updatedAt: string;
}
export interface BoardChainCard {
  chainKey: string;
  name: string;
  desc: string | null;
  accent: string;
  accentBg: string | null;
  nodeCount: number;
  /** 已接入埋点的节点数（tracked 派生徽章口径） */
  trackedCount: number;
  /** 节点预览（拓扑序前 4 个展示名） */
  previewNodes: string[];
  restCount: number;
}
export interface BoardChainNode {
  nodeId: string;
  nodeKey: string;
  /** 展示名（alias 优先，否则节点库标题） */
  name: string;
  tracked: boolean;
  category: string;
  /** 页面标识（SLS page.id；看板按它匹配 PV/UV，空 = 不展示 PV/UV 行） */
  pageId: string | null;
  /** 页面路由（看板节点 hover tooltip 展示） */
  pageRoute: string | null;
  x: number;
  y: number;
}
export interface BoardChainDetail {
  chainKey: string;
  name: string;
  desc: string | null;
  nodeCount: number;
  trackedCount: number;
  nodes: BoardChainNode[];
  edges: GraphEdge[];
  /** 事件存储类型（部署级常量）：看板页首屏即渲染时间窗/环境/清空控件，不必等分钟级查询结果 */
  store?: "file" | "sls" | "vtraces" | "hybrid";
}
export interface ChainManageCardDTO extends BoardChainCard {
  id: string;
  enabled: boolean;
  sortOrder: number;
  updatedAt: string;
}
const codeList = z.array(z.string().trim().min(1)).max(100);
const nameMap = z.record(z.string().trim().min(1), z.string().max(50));
const snakeCode = (label: string) =>
  z
    .string()
    .trim()
    .regex(
      /^[a-z][a-z0-9_]{0,63}$/,
      `${label}需为小写字母开头，仅含小写字母/数字/下划线`,
    );
const pageCodeSchema = () =>
  z
    .string()
    .trim()
    .regex(
      /^[a-z][a-zA-Z0-9_]{0,63}$/,
      "pageCode需为小写字母开头，仅含字母/数字/下划线（与上报侧 PageDef.pageCode 一致，如 deliveryNote）",
    );
export const trackEventCfgSchema = z
  .object({
    code: snakeCode("事件码"),
    name: z.string().trim().min(1, "事件名称必填").max(100),
    type: z.enum(["view", "click", "chain"]),
    step: z.string().trim().min(1, "环节必填").max(30),
    regressive: z.boolean().optional(),
    terminal: z.boolean().optional(),
    terminalKind: z.enum(["fulfill", "close"]).optional(),
    qingniaoId: z.string().trim().max(100).optional(),
    remark: z.string().trim().max(200).optional(),
  })
  .refine((e) => !e.terminal || e.terminalKind, {
    message: "终态事件需指定终态语义（履约完成/终结未履约）",
    path: ["terminalKind"],
  });
export const pageTrackingCfgSchema = z.object({
  pageCode: pageCodeSchema(),
  pageName: z.string().trim().min(1, "页面名称必填").max(50),
  pagePath: z.string().trim().min(1, "页面路径必填").max(100),
  pageId: z.string().trim().max(100).nullish(),
  pageRoute: z.string().trim().max(100).nullish(),
  eventVer: z
    .string()
    .trim()
    .regex(/^\d+\.\d+\.\d+$/, "eventVer 需为 semver（如 1.0.0）"),
  events: z.array(trackEventCfgSchema).max(200),
  extraEvents: z.array(trackEventCfgSchema).max(50),
});
export const platformProfileSchema = z.object({
  appNames: z.array(z.string().trim().min(1).max(100)).max(100).optional(),
  pages: z.array(pageTrackingCfgSchema).max(20),
});
export const nodePlatformsSchema = z
  .object({
    pc: platformProfileSchema.optional(),
    rn: platformProfileSchema.optional(),
  })
  .superRefine((p, ctx) => {
    for (const platform of ["pc", "rn"] as const) {
      const pages = p[platform]?.pages ?? [];
      const seen = new Set<string>();
      pages.forEach((page, i) => {
        if (seen.has(page.pageCode)) {
          ctx.addIssue({
            code: "custom",
            message: `${platform === "pc" ? "PC" : "RN"} 端 pageCode 重复：${page.pageCode}`,
            path: [platform, "pages", i, "pageCode"],
          });
        }
        seen.add(page.pageCode);
        const codes = new Set<string>();
        for (const e of [...page.events, ...page.extraEvents]) {
          if (codes.has(e.code)) {
            ctx.addIssue({
              code: "custom",
              message: `页面 ${page.pageCode} 内事件码重复：${e.code}`,
              path: [platform, "pages", i],
            });
          }
          codes.add(e.code);
        }
      });
    }
  });
const bizFieldDefSchema = (label: string) =>
  z.object({
    name: snakeCode(`${label}名`),
    desc: z.string().trim().max(200).optional(),
    enabled: z.boolean(),
    group: z.string().trim().max(20).optional(),
  });
export const globalConfigSchema = z.object({
  idleTimeoutMs: z
    .number()
    .int()
    .min(60_000, "超时不能小于 1 分钟")
    .max(24 * 3600_000, "超时不能超过 24 小时"),
  sls: z
    .object({
      topic: z.string().trim().max(100).optional(),
      project: z.string().trim().max(100).optional(),
      logstore: z.string().trim().max(100).optional(),
    })
    .optional(),
  qingniao: z
    .object({
      appId: z.string().trim().max(100).optional(),
      topic: z.string().trim().max(100).optional(),
    })
    .optional(),
  apps: z
    .array(
      z.object({
        name: z.string().trim().min(1, "应用标识必填").max(50),
        platform: z.enum(["pc", "rn"]),
        label: z.string().trim().max(50).optional(),
      }),
    )
    .max(50),
  snapshotFields: z.array(z.string().trim().min(1).max(50)).max(50),
  // 字段名拼进 SQL（json_extract(biz,'$.${f}')），严格 snake_code 防注入
  bizFields: z.array(bizFieldDefSchema("投影字段")).max(200).optional(),
  payloadFields: z.array(bizFieldDefSchema("载荷字段")).max(50).optional(),
  chainSteps: z
    .array(
      z.object({
        code: snakeCode("环节码"),
        name: z.string().trim().min(1, "环节名必填").max(20),
      }),
    )
    .min(1, "至少一个环节")
    .max(30),
  defaultProfile: z
    .object({
      regressiveCodes: codeList.optional(),
      fulfillCodes: codeList.optional(),
      closeCodes: codeList.optional(),
      intentSteps: codeList.optional(),
    })
    .optional(),
  llm: z
    .object({
      // 存储层为密文；admin 表单提交时 "******" = 保留原值，"" = 清除，其他 = 新明文（服务端加密入库）
      "apiKey": z.string().trim().max(500).optional(),
      model: z.string().trim().max(100).optional(),
      baseUrl: z.string().trim().url("baseURL 需为合法 URL").max(200).optional(),
    })
    .optional(),
});
export const nodeCreateSchema = z.object({
  nodeKey: z
    .string()
    .trim()
    .regex(
      /^[A-Za-z][A-Za-z0-9_]{0,63}$/,
      "节点 ID 需为字母开头，仅含字母/数字/下划线（与埋点 order_type 一致）",
    ),
  name: z.string().trim().min(1, "节点标题必填").max(50),
  category: z.string().trim().min(1, "节点分类必填").max(20),
  desc: z.string().trim().max(200).nullish(),
  tracked: z.boolean().default(false),
  pageId: z.string().trim().max(100).nullish(),
  pageRoute: z.string().trim().max(100).nullish(),
  stepOrder: codeList.nullish(),
  stepNames: nameMap.nullish(),
  stateNames: nameMap.nullish(),
  regressiveCodes: codeList.nullish(),
  fulfillCodes: codeList.nullish(),
  closeCodes: codeList.nullish(),
  intentSteps: codeList.nullish(),
  /** 按端隔离的埋点事件清单；null = 清空，undefined = 不动 */
  platforms: nodePlatformsSchema.nullish(),
  /** skill 实施完成回写时间（ISO 8601；通常由回写接口传，UI 不传） */
  lastImplAt: z.iso.datetime().nullish(),
});
export const nodeUpdateSchema = nodeCreateSchema.omit({ nodeKey: true }).partial();
export const chainGraphSchema = z.object({
  nodes: z
    .array(
      z.object({
        nodeId: z.string().min(1),
        x: z.number(),
        y: z.number(),
        alias: z.string().trim().max(50).optional(),
      }),
    )
    .max(100),
  edges: z
    .array(
      z.object({
        id: z.string().min(1),
        source: z.string().min(1),
        target: z.string().min(1),
        stage: z.string().trim().max(50).optional(),
        sourceAnchorId: z.string().max(200).optional(),
        targetAnchorId: z.string().max(200).optional(),
      }),
    )
    .max(200),
});
export const chainCreateSchema = z.object({
  chainKey: z
    .string()
    .trim()
    .regex(
      /^[a-z][a-z0-9-]{0,63}$/,
      "链路标识需为小写字母开头，仅含小写字母/数字/中划线",
    ),
  name: z.string().trim().min(1, "链条名称必填").max(50),
  desc: z.string().trim().max(200).nullish(),
  accent: z.string().trim().max(30).default("#0071e3"),
  accentBg: z.string().trim().max(100).nullish(),
  enabled: z.boolean().default(true),
  sortOrder: z.number().int().min(0).max(9999).default(0),
});
export const chainUpdateSchema = chainCreateSchema
  .omit({ chainKey: true })
  .partial()
  .extend({ graph: chainGraphSchema.optional() });
