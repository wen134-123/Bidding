import path from "node:path";
import { fileURLToPath } from "node:url";
import { FileBlob, SpreadsheetFile } from "@oai/artifact-tool";

const projectDir = path.dirname(fileURLToPath(import.meta.url));
const sourceFile = path.join(projectDir, "投标决策台账模板.xlsx");
const outputFile = path.join(projectDir, "投标决策台账_单项目.xlsx");

const wb = await SpreadsheetFile.importXlsx(await FileBlob.load(sourceFile));

function sheet(name) {
  return wb.worksheets.getItem(name);
}

function write(name, cell, value) {
  sheet(name).getRange(cell).values = [[value]];
}

// Keep the original layout and clear the public-record rows.
const ledger = sheet("投标决策台账");
ledger.getRange("A4:AR14").clear({ applyTo: "contents" });
ledger.getRange("AQ3:AQ14").clear({ applyTo: "all" });
ledger.getRange("AR3").copyTo(ledger.getRange("AQ3:AQ14"), "all");
ledger.getRange("AQ4:AQ14").clear({ applyTo: "contents" });

const project = [
  1,
  "临河城市更新项目土地增值税清算鉴证服务采购项目",
  2026,
  "土增税清算鉴证（城市更新）",
  "江苏苏州",
  "苏州临河置业有限公司",
  "公开招标",
  "2026-12-02",
  "2026-12-22",
  1200000,
  1150000,
  "三个地块土地增值税清算鉴证、凭证抽查、成本分摊复核、申报资料审核、税务沟通及底稿归档",
  "120日历天",
  "价格分满分30分；以有效投标报价算术平均值为基准价，高于基准价每1%扣0.8分，低于基准价每1%扣0.4分",
  "技术45分、商务15分、人员10分、价格30分；重点评价成本分摊方法、同类业绩、项目团队和现场服务方案",
  "税务师事务所执业资质；近三年至少3个土增税清算业绩；项目负责人须为税务师且具有5年以上相关经验；无重大执业违法记录",
  885000,
  846000,
  "含税总价，包含三个地块清算鉴证、两轮税务沟通和底稿整理；不含异地差旅费；投标成本测算672000元",
  "远舟税务师事务所有限公司",
  846000,
  "云程税务师事务所有限公司",
  902000,
  "沐阳税务师事务所有限公司",
  868000,
  35.5,
  12.0,
  25.65,
  73.15,
  2,
  null,
  "未中标",
  "第一名总分76.40分，我方落后3.25分；类似项目规模、驻场安排和成本分摊针对性不足",
  "无废标项；项目负责人现场投入不足，两个地块共同成本分摊说明不够具体，技术分低于预期",
  null,
  null,
  "评审认可专业资质和底稿质量，认为项目排期、现场人员配置及与税务机关沟通安排不够清晰",
  "补充城市更新和共同成本分摊案例；述标前锁定负责人驻场时间；报价复核后保留约2%的调整空间；评审结果归档：招投标归档/2026/临河土增税/评审结果记录.pdf",
  "招投标归档/2026/临河土增税/招标文件.pdf",
  "招投标归档/2026/临河土增税/投标文件.pdf",
  "招投标归档/2026/临河土增税/补遗第1号.pdf",
  "",
  "",
  "公司记录",
];
ledger.getRange("A3:AR3").write([project]);
ledger.getRange("AE3").formulas = [["=IF(COUNT(Q3,R3)=2,(Q3-R3)/R3,\"\")"]];
ledger.getRange("AJ3").formulas = [["=IF(COUNT(Q3,AI3)=2,Q3-AI3,\"\")"]];
ledger.getRange("AE3").format.numberFormat = "0.00%";
ledger.getRange("AJ3").format.numberFormat = "#,##0.00";
ledger.getRange("B3:AR3").format.wrapText = true;
ledger.getRange("B3:AR3").format.verticalAlignment = "top";
ledger.getRange("3:3").format.rowHeight = 96;

const score = sheet("评分卡");
write("评分卡", "C13", project[1]);
const weights = [0.2, 0.15, 0.15, 0.3, 0.05, 0.15];
const scores = [9, 6, 7, 6, 6, 7];
const points = [
  "执业资质、纳税信用、财务状况和强制业绩是否完整",
  "近三年土增税清算数量、项目规模及城市更新经验",
  "项目负责人资格、团队分工、复核机制和现场投入",
  "成本分摊、凭证抽查、税企沟通、进度和底稿方案",
  "客户合作基础、竞争机构数量及述标表现",
  "控制价、成本底线、历史报价和价格公式下的得分预期",
];
const evidence = [
  "资格审查表Q1-Q6；执业证书第2页；信用查询记录",
  "业绩库第3-5行；合同关键页及验收报告",
  "人员资质库第3-6行；项目排期表和社保材料",
  "方案组件库第1、3、4项；投标文件第4章",
  "客户拜访记录；竞争对手报价复盘表",
  "报价成本库第2-7行；报价敏感性测算表",
];
for (let i = 0; i < 6; i++) {
  const row = 5 + i;
  score.getRange(`C${row}`).values = [[weights[i]]];
  score.getRange(`D${row}`).values = [[scores[i]]];
  score.getRange(`F${row}`).values = [[points[i]]];
  score.getRange(`G${row}`).values = [[evidence[i]]];
}
write("评分卡", "C21", "满足");
score.getRange("C5:C10").format.numberFormat = "0%";
score.getRange("C11").format.numberFormat = "0%";
score.getRange("F5:G10").format.wrapText = true;
score.getRange("5:10").format.rowHeight = 44;
score.getRange("C13").format.wrapText = true;
score.getRange("13:13").format.rowHeight = 32;

const people = sheet("人员资质库");
const peopleRows = [
  ["周明远", "项目负责人", "高级税务师", "在职", "2026-12-20至2027-01-15，投入80%", "本科", "税务师、中级经济师", "税务师职业资格", "SW20160318", "长期有效", "土地增值税清算、城市更新税务处理", "城西综合体清算项目，任项目负责人", "本公司连续缴纳社保36个月", "否", "机密", "人员证书/周明远/税务师.pdf"],
  ["林静姝", "税务经理", "项目经理", "在职", "2026-12-18至2027-01-20，投入100%", "硕士", "税务师", "税务师职业资格", "SW20191126", "长期有效", "房地产税务、成本分摊", "滨河住宅项目土增税清算，任现场负责人", "本公司连续缴纳社保28个月", "否", "机密", "人员证书/林静姝/税务师.pdf"],
  ["陈伯衡", "高级复核", "质量复核人", "在职", "2027-01-05至2027-01-20，投入40%", "本科", "注册会计师、税务师", "注册会计师证书", "CPA20140731", "长期有效", "税务鉴证质量复核、财务报表审计", "多个房地产清算项目，任独立复核人", "本公司连续缴纳社保52个月", "否", "机密", "人员证书/陈伯衡/CPA.pdf"],
  ["许知夏", "税务助理", "项目组成员", "在职", "2026-12-18至2027-01-20，投入100%", "本科", "初级会计师", "初级会计专业技术资格", "KJ20230516", "2028-05-31", "凭证抽查、底稿整理、数据核对", "城南商业项目清算，任项目助理", "本公司连续缴纳社保18个月", "否", "内部", "人员证书/许知夏/初级会计.pdf"],
];
people.getRange("A3:P6").write(peopleRows);
people.getRange("A3:P6").format.wrapText = true;
people.getRange("3:6").format.rowHeight = 48;

const performances = sheet("业绩库");
const performanceRows = [
  [1, "城西综合体土地增值税清算鉴证项目", "苏州城西置业有限公司", 1080000, "综合体项目清算鉴证、成本分摊和税务沟通", "2024-03至2024-11", "已完成并取得税务机关受理意见", "可对外展示脱敏版本", "合同库/2024/城西综合体/合同.pdf", "验收库/2024/城西综合体/验收报告.pdf", 1],
  [2, "滨河住宅项目土地增值税清算服务", "无锡滨河房地产开发有限公司", 860000, "两期住宅项目清算鉴证及申报复核", "2025-01至2025-09", "已完成", "可对外展示", "合同库/2025/滨河住宅/合同.pdf", "验收库/2025/滨河住宅/交接确认单.pdf", 1],
  [3, "城北城市更新项目税务专项审核", "苏州城北城市发展有限公司", 1260000, "拆迁补偿、共同成本分摊和清算资料专项审核", "2025-06至2026-04", "已完成", "需客户书面授权", "合同库/2025/城北更新/合同.pdf", "验收库/2026/城北更新/成果确认书.pdf", 1],
];
performances.getRange("A3:K5").write(performanceRows);
performances.getRange("D3:D5").format.numberFormat = "#,##0.00";
performances.getRange("A3:K5").format.wrapText = true;
performances.getRange("3:5").format.rowHeight = 54;

const components = sheet("方案组件库");
const componentRows = [
  ["C001", "清算流程", "土地增值税清算资料清单与审核流程", "房地产", "置业及城市更新客户", "V2.3", "税务鉴证部", "审核通过", "内部", "覆盖资料收集、凭证抽查、底稿编制、三级复核和申报沟通", "知识库/土增税/清算审核流程.docx", "城西综合体清算项目", "第3章第1节", 8.8],
  ["C002", "成本分摊", "共同成本与城市更新拆迁补偿分摊方法", "城市更新", "房地产及城市更新客户", "V1.8", "技术标准部", "审核通过", "机密", "包含占地面积、建筑面积、预算成本等分摊口径及差异分析", "知识库/土增税/共同成本分摊.docx", "城北城市更新项目", "第5章第2节", 9.1],
  ["C003", "质量控制", "税务鉴证三级复核与底稿留痕要求", "税务鉴证", "全部客户", "V3.1", "质量控制部", "审核通过", "内部", "明确项目组、部门经理和独立复核人的检查清单及签字要求", "知识库/质量控制/三级复核.docx", "年度质量检查修订", "全文", 9.0],
  ["C004", "现场服务", "驻场排期、资料交接和周报机制", "税务鉴证", "大中型房地产项目", "V1.4", "项目管理部", "审核通过", "内部", "按周列示人员、工作量、待补资料和税务沟通事项", "知识库/项目管理/驻场服务方案.docx", "滨河住宅项目", "第6章", 8.4],
  ["C005", "税务沟通", "清算疑点说明与税企沟通材料模板", "土地增值税", "房地产项目", "V2.0", "税务鉴证部", "审核通过", "机密", "针对成本扣除、分摊方法和凭证瑕疵形成事实、依据和处理建议", "知识库/土增税/税务沟通模板.docx", "城西综合体清算项目", "第7章", 8.6],
];
components.getRange("A3:N7").write(componentRows);
components.getRange("A3:N7").format.wrapText = true;
components.getRange("3:7").format.rowHeight = 50;

const costs = sheet("报价成本库");
const costRows = [
  ["人月单价", "项目经理（税务师）", 42000, "元/人月", "基本工资、社保公积金、奖金及管理分摊", "2026年项目成本测算", "2026-12-01"],
  ["人月单价", "税务经理", 28000, "元/人月", "现场负责人及复核工作", "2026年项目成本测算", "2026-12-01"],
  ["人月单价", "税务助理", 16000, "元/人月", "凭证抽查、数据整理和底稿编制", "2026年项目成本测算", "2026-12-01"],
  ["地区系数", "江苏地区系数", 0.95, "系数", "以公司基准地区为1.0", "地区人力成本校准", "2026-12-01"],
  ["差旅费用", "差旅及现场交通", 650, "元/人天", "异地住宿、交通和市内交通", "近三个项目报销均值", "2026-12-01"],
  ["质量复核", "独立质量复核", 12000, "元/项目", "项目负责人之外的独立复核及报告签发", "质量复核工时测算", "2026-12-01"],
];
costs.getRange("A3:G8").write(costRows);

const company = sheet("公司公开信息");
const companyRows = [
  ["公司名称", "澄明税务师事务所有限公司", "内部登记信息"],
  ["统一社会信用代码", "91310115MA1K4X7Q2L", "内部登记信息"],
  ["注册地址", "上海市浦东新区世纪大道1188号16层", "内部登记信息"],
  ["法定代表人", "沈知远", "内部登记信息"],
  ["成立日期", "2016-05-18", "内部登记信息"],
  ["注册资本 / 实缴资本", "1000 万元 / 1000 万元", "内部登记信息"],
  ["参保人数", "86 人", "2026年11月内部统计"],
  ["股东结构", "澄明财税咨询集团有限公司 90%；沈知远 10%", "内部登记信息"],
  ["纳税信用", "A 级纳税人（2025年度）", "纳税信用查询记录"],
  ["专业资质", "税务师事务所执业资质；证券服务业务备案", "执业证书及备案文件"],
  ["服务网络", "上海、苏州、无锡、杭州 4 个服务团队", "内部组织架构"],
  ["历史投标记录", "近三年累计投标 42 项，其中土地增值税相关项目 16 项", "投标决策台账及项目归档"],
];
company.getRange("B4:D15").write(companyRows);
write("公司公开信息", "B1", "公司公开信息速查");
write("公司公开信息", "B2", "用于标书资格文件核对；资质证书、人员经历和业绩材料以归档扫描件为准。");

const guide = sheet("填写说明");
write("填写说明", "B1", "投标决策台账 · 填写说明");
write("填写说明", "B2", "按项目维护资格、评分、报价、人员、业绩和复盘信息，文件路径指向内网归档位置。");
const guideRows = [
  "1. 本工作簿共 9 个工作表：填写说明、投标决策台账、评分卡、人员资质库、业绩库、方案组件库、报价成本库、公司公开信息、落地步骤。先维护投标决策台账，再逐步补充其余资料库。",
  "2. 投标决策台账以每个投标项目为一行，第 3 行已填写一个完整项目。带 * 号的列为必填：项目名称、招标年份、我方报价、是否中标；无固定金额的项目可在报价说明中写明计价方式。",
  "3. 新增项目时，在台账下一空白行继续填写，序号保持唯一。评分卡一次评估当前项目，替换评估项目名称、六项权重、得分和证据位置即可。",
  "4. 对手报价与得分按评审结果公示、开标记录或内部复盘录入；未掌握的信息留空，不要用推测值替代。",
  "5. 开标后回填是否中标、技术分、商务分、价格分、排名、未中标原因、实际成本、最终毛利和复盘结论。",
  "6. 报价相对中标价偏差为公式列，仅在我方报价和中标价均为数字时计算；负数表示我方报价低于中标价。最终毛利为我方报价减实际成本。",
  "7. 下拉列按采购方式、是否中标、在职状态、审核状态等口径选择，便于后续筛选和统计。",
  "8. 评分卡每项得分旁须填写证据位置（文件和页码）；没有证据的得分只能作为待核实判断。",
  "9. 人员资质库记录证书、有效期、社保关系和占用情况；业绩库通过关联台账序号与项目对应。",
  "10. 文件路径列填写内网主机相对路径或归档位置，不要在本表内粘贴文件正文。",
  "11. 本表包含公司保密信息，仅保存在公司设备或受控内网，不要上传公共网盘或公共 AI 工具。",
  "12. 公示链接只填写 http(s) 开头的网上公告网址；本地评审结果等归档路径填入关联文件列或复盘结论。数据来源只能选择公开公告或公司记录。",
  "13. 实际成本只在中标并实际发生成本后回填；未中标项目的预计成本可写入报价说明或复盘结论。决定不投的标讯保留评分卡和弃投原因，不计入正式投标数量。",
];
for (let i = 0; i < guideRows.length; i++) {
  if (i === 12) guide.getRange("B14").copyTo(guide.getRange("B15"), "all");
  guide.getRange(`B${3 + i}`).values = [[guideRows[i]]];
}

const steps = sheet("落地步骤");
write("落地步骤", "C4", "第3行项目的名称、金额、报价、得分和复盘结论核对完毕，归档路径可访问");
write("落地步骤", "B5", "第 2 天");
write("落地步骤", "C5", "补齐其他投标项目，先录入项目名称和结果，再查邮件、投标文件副本和缴费凭证");
write("落地步骤", "C8", "当前跟踪项目均完成评分，每项得分有证据位置，资格判断已填写");

await wb.recalculate();

const allText = [];
for (const ws of wb.worksheets.items) {
  const used = ws.getUsedRange(true);
  const values = used.values;
  for (const row of values) {
    for (const value of row) {
      if (typeof value === "string") allText.push(`${ws.name}: ${value}`);
    }
  }
}
const forbidden = allText.filter((text) => text.includes("模拟") || text.includes("示例"));
if (forbidden.length) throw new Error(`Found forbidden labels:\n${forbidden.join("\n")}`);

const errors = await wb.inspect({
  kind: "match",
  searchTerm: "#REF!|#DIV/0!|#VALUE!|#NAME\\?|#N/A|#NUM!|#NULL!|#SPILL!|#CALC!",
  options: { useRegex: true, maxResults: 50 },
  summary: "single project formula error scan",
});
if (!errors.ndjson.includes("matched 0 entries")) throw new Error(errors.ndjson);

const output = await SpreadsheetFile.exportXlsx(wb);
await output.save(outputFile);
console.log(`Saved ${outputFile}`);
