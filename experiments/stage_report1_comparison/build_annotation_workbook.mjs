import fs from "node:fs/promises";
import os from "node:os";
import path from "node:path";
import { FileBlob, SpreadsheetFile, Workbook } from "@oai/artifact-tool";


const [outputArg, cleanedArg] = process.argv.slice(2);
if (!outputArg || !cleanedArg) {
  throw new Error("Usage: build_annotation_workbook.mjs <output-directory> <cleaned-jsonl>");
}

const outputDirectory = path.resolve(outputArg);
const cleanedPath = path.resolve(cleanedArg);
const manifest = JSON.parse(
  await fs.readFile(path.join(outputDirectory, "sample_manifest.json"), "utf8"),
);
const readJsonl = async (filePath) =>
  (await fs.readFile(filePath, "utf8"))
    .split(/\r?\n/)
    .filter((line) => line.trim())
    .map((line) => JSON.parse(line));
const traditional = await readJsonl(path.join(outputDirectory, "traditional_results.jsonl"));
const ai = await readJsonl(path.join(outputDirectory, "ai_results.jsonl"));
const cleaned = await readJsonl(cleanedPath);
const cleanedById = new Map(cleaned.map((row) => [String(row.job_id), row]));
const traditionalById = new Map(traditional.map((row) => [String(row.job_id), row]));
const aiById = new Map(ai.map((row) => [String(row.job_id), row]));

const compactSuggestion = (row) => [
  `学历：${row.education ?? "未标注"}`,
  `经验：${row.experience ?? "未标注"}`,
  `专业技能：${(row.professional_skills ?? []).join("；") || "无"}`,
  `软技能：${(row.soft_skills ?? []).join("；") || "无"}`,
].join("\n");

const annotationRows = manifest.samples.map((sample) => {
  const jobId = String(sample.job_id);
  const source = cleanedById.get(jobId);
  const traditionalRow = traditionalById.get(jobId);
  const aiRow = aiById.get(jobId);
  if (!source || !traditionalRow || !aiRow) {
    throw new Error(`Missing workbook input for job_id=${jobId}`);
  }
  const jd = String(source.cleaned_jd ?? "");
  return [
    Number(sample.sample_order),
    jobId,
    String(sample.occupation_category),
    jd.startsWith("=") ? `'${jd}` : jd,
    compactSuggestion(traditionalRow),
    compactSuggestion(aiRow),
    "",
    "",
    "",
    "",
    "",
    "待复核",
  ];
});

const fontFamily = "Arial";
const navy = "#1F4E78";
const blue = "#D9EAF7";
const sourceFill = "#F2F2F2";
const inputFill = "#FFF2CC";
const lightBorder = "#D9E2F3";

const workbook = Workbook.create();
const annotation = workbook.worksheets.add("标注表");
const instructions = workbook.worksheets.add("填写说明");
const samples = workbook.worksheets.add("样本清单");

for (const sheet of [annotation, instructions, samples]) {
  sheet.showGridLines = false;
  sheet.getRange("A1:Z100").format.font = { name: fontFamily, size: 10, color: "#1F1F1F" };
}

annotation.getRange("A2:L2").merge();
annotation.getRange("A2").values = [["JobInsight 传统方法 vs DeepSeek：Ground Truth 人工标注"]];
annotation.getRange("A2").format.font = { name: fontFamily, size: 14, bold: true, color: navy };
annotation.getRange("A3:L3").merge();
annotation.getRange("A3").values = [[
  "黄色列由人工填写。两种方法建议只用于辅助核对，不得直接复制为标准答案。输入文本为 F1 cleaned_jd。",
]];
annotation.getRange("A3").format.font = { name: fontFamily, size: 10, italic: true, color: "#595959" };
annotation.getRange("A4:L4").values = [[
  "序号",
  "job_id",
  "职业类别",
  "JD 原文（cleaned_jd）",
  "传统方法提取建议",
  "DeepSeek 提取建议",
  "人工确认学历",
  "人工确认经验",
  "人工确认专业技能",
  "人工确认软技能",
  "人工复核备注",
  "review_status",
]];
annotation.getRange(`A5:L${4 + annotationRows.length}`).values = annotationRows;
annotation.getRange("A4:L4").format = {
  fill: navy,
  font: { name: fontFamily, size: 10, bold: true, color: "#FFFFFF" },
  horizontalAlignment: "center",
  verticalAlignment: "center",
  wrapText: true,
  borders: { preset: "inside", style: "thin", color: "#FFFFFF" },
};
annotation.getRange(`A5:L${4 + annotationRows.length}`).format.verticalAlignment = "top";
annotation.getRange(`A5:C${4 + annotationRows.length}`).format.wrapText = false;
annotation.getRange(`D5:F${4 + annotationRows.length}`).format.wrapText = true;
annotation.getRange(`G5:L${4 + annotationRows.length}`).format.wrapText = true;
annotation.getRange(`D5:D${4 + annotationRows.length}`).format.fill = sourceFill;
annotation.getRange(`E5:F${4 + annotationRows.length}`).format.fill = blue;
annotation.getRange(`G5:L${4 + annotationRows.length}`).format.fill = inputFill;
annotation.getRange(`A4:L${4 + annotationRows.length}`).format.borders = {
  insideHorizontal: { style: "thin", color: lightBorder },
  bottom: { style: "thin", color: lightBorder },
};
annotation.getRange(`A5:A${4 + annotationRows.length}`).format.horizontalAlignment = "center";
annotation.getRange(`B5:C${4 + annotationRows.length}`).format.verticalAlignment = "center";
annotation.getRange("A:A").format.columnWidth = 7;
annotation.getRange("B:B").format.columnWidth = 21;
annotation.getRange("C:C").format.columnWidth = 14;
annotation.getRange("D:D").format.columnWidth = 72;
annotation.getRange("E:F").format.columnWidth = 46;
annotation.getRange("G:H").format.columnWidth = 16;
annotation.getRange("I:J").format.columnWidth = 34;
annotation.getRange("K:K").format.columnWidth = 28;
annotation.getRange("L:L").format.columnWidth = 14;
annotation.getRange("2:2").format.rowHeight = 24;
annotation.getRange("3:3").format.rowHeight = 28;
annotation.getRange("4:4").format.rowHeight = 34;
for (let row = 5; row <= 4 + annotationRows.length; row += 1) {
  annotation.getRange(`${row}:${row}`).format.rowHeight = 156;
}
annotation.freezePanes.freezeRows(4);
annotation.freezePanes.freezeColumns(3);
annotation.getRange(`G5:G${4 + annotationRows.length}`).dataValidation = {
  rule: { type: "list", values: ["学历不限", "大专", "本科", "硕士", "博士", "其他", "未标注", "uncertain"] },
};
annotation.getRange(`H5:H${4 + annotationRows.length}`).dataValidation = {
  rule: { type: "list", values: ["经验不限", "应届生", "在校/实习", "1年以内", "1-3年", "3-5年", "5-10年", "10年以上", "未标注", "uncertain"] },
};
annotation.getRange(`L5:L${4 + annotationRows.length}`).dataValidation = {
  rule: { type: "list", values: ["待复核", "已确认", "不确定"] },
};
annotation.getRange(`L5:L${4 + annotationRows.length}`).conditionalFormats.add(
  "containsText",
  { text: "待复核", format: { fill: "#FFF2CC", font: { color: "#9C6500", bold: true } } },
);
annotation.getRange(`L5:L${4 + annotationRows.length}`).conditionalFormats.add(
  "containsText",
  { text: "已确认", format: { fill: "#E2F0D9", font: { color: "#006100", bold: true } } },
);
annotation.getRange(`L5:L${4 + annotationRows.length}`).conditionalFormats.add(
  "containsText",
  { text: "不确定", format: { fill: "#FCE4D6", font: { color: "#9C0006", bold: true } } },
);

instructions.getRange("A2:F2").merge();
instructions.getRange("A2").values = [["Ground Truth 填写说明"]];
instructions.getRange("A2").format.font = { name: fontFamily, size: 14, bold: true, color: navy };
const instructionRows = [
  ["项目", "填写规则"],
  ["共同输入", "两种方法均以同一条 cleaned_jd 为业务文本。标注时只依据 JD 原文，不使用岗位常识补全。"],
  ["人工确认学历", "从 学历不限、大专、本科、硕士、博士、其他、未标注 中选择；无法确认可填 uncertain。"],
  ["人工确认经验", "从 经验不限、应届生、在校/实习、1年以内、1-3年、3-5年、5-10年、10年以上、未标注 中选择；无法确认可填 uncertain。"],
  ["专业技能", "填写 JD 明确要求的技术、工具、软件、方法、行业知识或业务专业能力。多个技能用中文分号“；”分隔。"],
  ["软技能", "只填写 JD 明确体现的沟通、协作、协调、学习、问题解决等职业能力。普通性格和态度不自动算软技能。"],
  ["技能标准化", "优先采用 F3 标准名和别名映射。同一技能只填一次；不确定的技能在备注说明，不要猜测。"],
  ["方法建议", "传统方法和 DeepSeek 建议均可能漏提或误提，仅用于帮助定位差异，不能直接作为 Ground Truth。"],
  ["review_status", "完成四个确认字段后选择“已确认”；无法可靠确认时选择“不确定”并填写备注。"],
  ["后续计算", "只有 24 行全部完成人工复核后，才计算 Accuracy、Precision、Recall、F1、完全匹配率和 PPT 图表。"],
  ["来源", "F1 cleaned_jds.jsonl；SQLite stage_e2_import_test.db 中的 stage_f2_real_v2 与 stage_f3_rules_v1。"],
];
instructions.getRange(`A4:B${3 + instructionRows.length}`).values = instructionRows;
instructions.getRange("A4:B4").format = {
  fill: navy,
  font: { name: fontFamily, size: 10, bold: true, color: "#FFFFFF" },
  horizontalAlignment: "center",
  verticalAlignment: "center",
};
instructions.getRange(`A5:A${3 + instructionRows.length}`).format.font = { name: fontFamily, size: 10, bold: true, color: navy };
instructions.getRange(`A5:B${3 + instructionRows.length}`).format.wrapText = true;
instructions.getRange(`A4:B${3 + instructionRows.length}`).format.borders = {
  insideHorizontal: { style: "thin", color: lightBorder },
  bottom: { style: "thin", color: lightBorder },
};
instructions.getRange("A:A").format.columnWidth = 22;
instructions.getRange("B:B").format.columnWidth = 92;
instructions.getRange(`4:${3 + instructionRows.length}`).format.autofitRows();
instructions.freezePanes.freezeRows(4);

samples.getRange("A2:H2").merge();
samples.getRange("A2").values = [["固定分层样本清单"]];
samples.getRange("A2").format.font = { name: fontFamily, size: 14, bold: true, color: navy };
samples.getRange("A3:H3").merge();
samples.getRange("A3").values = [[
  `随机种子 ${manifest.random_seed}；8 个职业各 3 条；无放回；共同输入为 cleaned_jd。`,
]];
samples.getRange("A3").format.font = { name: fontFamily, size: 10, italic: true, color: "#595959" };
samples.getRange("A4:H4").values = [[
  "序号",
  "职业类别",
  "job_id",
  "JD 长度",
  "F2 状态",
  "请求模型",
  "响应模型",
  "AI 结果来源",
]];
samples.getRange(`A5:H${4 + manifest.samples.length}`).values = manifest.samples.map((row) => [
  Number(row.sample_order),
  String(row.occupation_category),
  String(row.job_id),
  Number(row.jd_length),
  String(row.f2_status),
  String(row.f2_model_requested),
  String(row.f2_model_response),
  row.ai_result_reused ? "复用既有 F2 v2" : "补充调用",
]);
samples.getRange("A4:H4").format = {
  fill: navy,
  font: { name: fontFamily, size: 10, bold: true, color: "#FFFFFF" },
  horizontalAlignment: "center",
  verticalAlignment: "center",
};
samples.getRange(`A4:H${4 + manifest.samples.length}`).format.borders = {
  insideHorizontal: { style: "thin", color: lightBorder },
  bottom: { style: "thin", color: lightBorder },
};
samples.getRange(`A5:A${4 + manifest.samples.length}`).format.horizontalAlignment = "center";
samples.getRange(`D5:D${4 + manifest.samples.length}`).format.numberFormat = "0";
samples.getRange("A:A").format.columnWidth = 7;
samples.getRange("B:B").format.columnWidth = 15;
samples.getRange("C:C").format.columnWidth = 22;
samples.getRange("D:D").format.columnWidth = 12;
samples.getRange("E:H").format.columnWidth = 18;
samples.freezePanes.freezeRows(4);

annotation.tabColor = navy;
instructions.tabColor = "#70AD47";
samples.tabColor = "#5B9BD5";

workbook.recalculate();

const annotationCheck = await workbook.inspect({
  kind: "table",
  range: "标注表!A2:L7",
  include: "values,formulas",
  tableMaxRows: 8,
  tableMaxCols: 12,
  maxChars: 6000,
});
const instructionCheck = await workbook.inspect({
  kind: "table",
  range: "填写说明!A2:B14",
  include: "values,formulas",
  tableMaxRows: 14,
  tableMaxCols: 2,
  maxChars: 4000,
});
const sampleCheck = await workbook.inspect({
  kind: "table",
  range: "样本清单!A2:H28",
  include: "values,formulas",
  tableMaxRows: 28,
  tableMaxCols: 8,
  maxChars: 8000,
});
const errors = await workbook.inspect({
  kind: "match",
  searchTerm: "#REF!|#DIV/0!|#VALUE!|#NAME\\?|#N/A|#NUM!|#NULL!|#SPILL!|#CALC!",
  options: { useRegex: true, maxResults: 100 },
  summary: "final formula error scan",
});
console.log(annotationCheck.ndjson);
console.log(instructionCheck.ndjson);
console.log(sampleCheck.ndjson);
console.log(errors.ndjson);

const previewDirectory = await fs.mkdtemp(path.join(os.tmpdir(), "jobinsight-stage-report1-preview-"));
for (const [sheetName, range] of [
  ["标注表", "A2:L7"],
  ["填写说明", "A2:B14"],
  ["样本清单", "A2:H28"],
]) {
  const preview = await workbook.render({ sheetName, range, scale: 1, format: "png" });
  await fs.writeFile(
    path.join(previewDirectory, `${sheetName}.png`),
    new Uint8Array(await preview.arrayBuffer()),
  );
}

await fs.mkdir(outputDirectory, { recursive: true });
const outputPath = path.join(outputDirectory, "ground_truth_annotation.xlsx");
const blob = await SpreadsheetFile.exportXlsx(workbook);
await blob.save(outputPath);

const saved = await SpreadsheetFile.importXlsx(await FileBlob.load(outputPath));
const savedCheck = await saved.inspect({
  kind: "sheet",
  include: "id,name",
  maxChars: 2000,
});
console.log(savedCheck.ndjson);
await fs.rm(`${outputPath}.inspect.ndjson`, { force: true });
console.log(JSON.stringify({
  output: outputPath,
  rows: annotationRows.length,
  ground_truth_cells_prefilled: 0,
  review_status: "待复核",
  preview_directory: previewDirectory,
}, null, 2));
