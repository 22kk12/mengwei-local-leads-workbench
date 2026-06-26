export interface WorkflowStep {
  title: string;
  summary: string;
  guide: string;
  backend: string;
}

export const workflowSteps: WorkflowStep[] = [
  {
    title: "账号池集结",
    summary: "接管矩阵账号，构建本地可控执行池",
    guide: "先在账号管理里完成扫码接管，至少准备 3 到 5 个可用账号，再进入后续流水线。",
    backend: "系统会通过本地隔离环境保存账号登录态，并对每个账号建立独立执行上下文，供后续调度与巡逻复用。",
  },
  {
    title: "雷达找目标",
    summary: "按城市与区域关键词建立三环地标库",
    guide: "在区域配置中输入城市和区域关键词，优先选择老板真实经营范围内的核心区域。",
    backend: "系统会先锁定区域锚点，再抓取三环高价值地标，形成可调度的同城定位池。",
  },
  {
    title: "源视频入库",
    summary: "上传一条真实素材，作为批量投放母本",
    guide: "上传一段真实到店、真实工艺或真实场景视频，时长控制在平台常见推荐区间内。",
    backend: "系统会将源视频写入本地缓存目录，并作为后续视频混淆与批量派发的统一母本素材。",
  },
  {
    title: "AI 造弹药",
    summary: "拓词、裂变、混淆，一次生成多份内容资产",
    guide: "先用智能助手拓词，再填充五维矩阵，随后执行视频指纹重写，准备批量入队。",
    backend: "同城获客大模型负责矩阵拓词与文案生成，底层 FFmpeg 引擎清除元数据并微调视频参数，生成大量防重复原创素材。",
  },
  {
    title: "盲盒分派",
    summary: "把文案、视频和地标随机派给在线账号",
    guide: "确认账号在线后，把生成结果一键同步到任务队列，系统会按三环策略自动投放。",
    backend: "调度器会按核心圈、高净值圈、游击圈权重抽取地标，并将素材、文案与定位盲盒分派给目标账号。",
  },
  {
    title: "空投轰炸与收网",
    summary: "自动发布、持续巡逻、命中高意向线索",
    guide: "保持本机运行，让系统在后台发布与巡视，重点盯住高意向弹窗提醒。",
    backend: "自动发布引擎执行隐形发帖，评论巡逻兵持续抓取意图词，一旦命中立即写入线索库并触发报警。",
  },
];

export const workflowRouteStepMap: Record<string, number> = {
  "/accounts": 0,
  "/config": 1,
  "/fission": 3,
  "/creative": 3,
  "/dispatch": 4,
  "/leads": 5,
};

export function resolveWorkflowStepIndex(path: string): number {
  return workflowRouteStepMap[path] ?? 0;
}
