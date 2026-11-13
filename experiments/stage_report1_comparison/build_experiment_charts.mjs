import fs from "node:fs/promises";
import os from "node:os";
import path from "node:path";
import { SpreadsheetFile, Workbook } from "@oai/artifact-tool";


const [metricsArg, outputArg] = process.argv.slice(2);
if (!metricsArg || !outputArg) {
  throw new Error("Usage: build_experiment_charts.mjs <comparison_metrics.json> <output-directory>");
}
const metrics = JSON.parse(await fs.readFile(metricsArg, "utf8"));
const outputDirectory = path.resolve(outputArg);
const chartDirectory = path.join(outputDirectory, "charts");
const confusionDirectory = path.join(outputDirectory, "confusion_matrices");
await fs.mkdir(chartDirectory, { recursive: true });
await fs.mkdir(confusionDirectory, { recursive: true });

const workbook = Workbook.create();
const fontFamily = "Arial";
const navy = "#1F4E78";
const traditionalColor = "#5B9BD5";
const deepseekColor = "#ED7D31";
const headerFormat = {
  fill: navy,
  font: { name: fontFamily, size: 10, bold: true, color: "#FFFFFF" },
  horizontalAlignment: "center",
  verticalAlignment: "center",
};

function prepareSheet(name, title) {
  const sheet = workbook.worksheets.add(name);
  sheet.showGridLines = false;
  sheet.getRange("A1:L24").format.font = { name: fontFamily, size: 10, color: "#1F1F1F" };
  sheet.getRange("A2:L2").merge();
  sheet.getRange("A2").values = [[title]];
  sheet.getRange("A2").format.font = { name: fontFamily, size: 14, bold: true, color: navy };
  return sheet;
}

function styleChart(chart, title, yTitle, valueFormat = "0.0") {
  chart.title = title;
  chart.titleTextStyle.typeface = fontFamily;
  chart.titleTextStyle.fontSize = 14;
  chart.legend = { position: "top", textStyle: { typeface: fontFamily, fontSize: 10 } };
  chart.xAxis = { axisType: "textAxis", textStyle: { typeface: fontFamily, fontSize: 10 } };
  chart.yAxis = {
    numberFormatCode: valueFormat,
    numberFormatSourceLinked: false,
    textStyle: { typeface: fontFamily, fontSize: 10 },
  };
  chart.yAxis.title.text = yTitle;
  if (chart.series.items[0]) chart.series.items[0].fill = traditionalColor;
  if (chart.series.items[1]) chart.series.items[1].fill = deepseekColor;
}

const accuracy = prepareSheet("学历经验准确率", "学历和经验 Accuracy 对比");
accuracy.getRange("A4:C6").values = [
  ["字段", "传统规则", "DeepSeek"],
  ["学历", metrics.methods.traditional.education.accuracy * 100, metrics.methods.deepseek.education.accuracy * 100],
  ["经验", metrics.methods.traditional.experience.accuracy * 100, metrics.methods.deepseek.experience.accuracy * 100],
];
accuracy.getRange("A4:C4").format = headerFormat;
accuracy.getRange("B5:C6").format.numberFormat = "0.0";
accuracy.getRange("A:A").format.columnWidth = 16;
accuracy.getRange("B:C").format.columnWidth = 14;
const accuracyChart = accuracy.charts.add("bar", accuracy.getRange("A4:C6"));
styleChart(accuracyChart, "学历和经验 Accuracy", "Accuracy (%)", "0.0");
accuracyChart.setPosition("E3", "L20");

const skillF1 = prepareSheet("技能F1", "技能 Micro F1 对比");
skillF1.getRange("A4:C7").values = [
  ["技能组", "传统规则", "DeepSeek"],
  ["专业技能", metrics.methods.traditional.skills.professional.micro.f1 * 100, metrics.methods.deepseek.skills.professional.micro.f1 * 100],
  ["软技能", metrics.methods.traditional.skills.soft.micro.f1 * 100, metrics.methods.deepseek.skills.soft.micro.f1 * 100],
  ["合并技能", metrics.methods.traditional.skills.combined.micro.f1 * 100, metrics.methods.deepseek.skills.combined.micro.f1 * 100],
];
skillF1.getRange("A4:C4").format = headerFormat;
skillF1.getRange("B5:C7").format.numberFormat = "0.0";
skillF1.getRange("A:A").format.columnWidth = 16;
skillF1.getRange("B:C").format.columnWidth = 14;
const skillF1Chart = skillF1.charts.add("bar", skillF1.getRange("A4:C7"));
styleChart(skillF1Chart, "技能 Micro F1", "Micro F1 (%)", "0.0");
skillF1Chart.setPosition("E3", "L20");

const precisionRecall = prepareSheet("技能精确率召回率", "专业技能与软技能 Precision、Recall 对比");
precisionRecall.getRange("A4:E6").values = [
  ["技能组", "传统 Precision", "传统 Recall", "DeepSeek Precision", "DeepSeek Recall"],
  [
    "专业技能",
    metrics.methods.traditional.skills.professional.micro.precision * 100,
    metrics.methods.traditional.skills.professional.micro.recall * 100,
    metrics.methods.deepseek.skills.professional.micro.precision * 100,
    metrics.methods.deepseek.skills.professional.micro.recall * 100,
  ],
  [
    "软技能",
    metrics.methods.traditional.skills.soft.micro.precision * 100,
    metrics.methods.traditional.skills.soft.micro.recall * 100,
    metrics.methods.deepseek.skills.soft.micro.precision * 100,
    metrics.methods.deepseek.skills.soft.micro.recall * 100,
  ],
];
precisionRecall.getRange("A4:E4").format = headerFormat;
precisionRecall.getRange("B5:E6").format.numberFormat = "0.0";
precisionRecall.getRange("A:A").format.columnWidth = 16;
precisionRecall.getRange("B:E").format.columnWidth = 17;
const precisionRecallChart = precisionRecall.charts.add("bar", precisionRecall.getRange("A4:E6"));
precisionRecallChart.title = "专业技能与软技能 Precision、Recall";
precisionRecallChart.titleTextStyle.typeface = fontFamily;
precisionRecallChart.titleTextStyle.fontSize = 14;
precisionRecallChart.legend = { position: "top", textStyle: { typeface: fontFamily, fontSize: 9 } };
precisionRecallChart.xAxis = { axisType: "textAxis", textStyle: { typeface: fontFamily, fontSize: 10 } };
precisionRecallChart.yAxis = {
  numberFormatCode: "0.0",
  numberFormatSourceLinked: false,
  textStyle: { typeface: fontFamily, fontSize: 10 },
};
precisionRecallChart.yAxis.title.text = "指标值 (%)";
const prColors = ["#5B9BD5", "#A5C4E3", "#ED7D31", "#F4B183"];
precisionRecallChart.series.items.forEach((series, index) => { series.fill = prColors[index]; });
precisionRecallChart.setPosition("G3", "N20");

const processing = prepareSheet("处理时间", "两种方法处理时间对比");
processing.getRange("A4:B6").values = [
  ["方法", "平均处理时间（ms/条）"],
  ["传统规则", metrics.efficiency.traditional.average_processing_time_ms],
  ["DeepSeek", metrics.efficiency.deepseek.average_processing_time_ms],
];
processing.getRange("A9:C10").values = [
  ["指标", "传统规则", "DeepSeek"],
  ["总处理时间（ms）", metrics.efficiency.traditional.total_processing_time_ms, metrics.efficiency.deepseek.total_processing_time_ms],
];
processing.getRange("A4:B4").format = headerFormat;
processing.getRange("A9:C9").format = headerFormat;
processing.getRange("B5:B6").format.numberFormat = "0.000";
processing.getRange("B10:C10").format.numberFormat = "0.000";
processing.getRange("A:A").format.columnWidth = 22;
processing.getRange("B:C").format.columnWidth = 20;
processing.getRange("A12:C13").merge();
processing.getRange("A12").values = [["DeepSeek 为历史 F2 持久化耗时，本阶段未重新调用模型；规则耗时来自阶段一 perf_counter。"]];
processing.getRange("A12").format = { wrapText: true, font: { name: fontFamily, size: 10, italic: true, color: "#595959" } };
const timeChart = processing.charts.add("bar", processing.getRange("A4:B6"));
timeChart.title = "平均处理时间（ms/条）";
timeChart.titleTextStyle.typeface = fontFamily;
timeChart.titleTextStyle.fontSize = 14;
timeChart.hasLegend = false;
timeChart.xAxis = { axisType: "textAxis", textStyle: { typeface: fontFamily, fontSize: 10 } };
timeChart.yAxis = {
  numberFormatCode: "0.0",
  numberFormatSourceLinked: false,
  textStyle: { typeface: fontFamily, fontSize: 10 },
};
timeChart.yAxis.title.text = "毫秒/条";
if (timeChart.series.items[0]) timeChart.series.items[0].fill = traditionalColor;
timeChart.setPosition("E3", "L20");

const confusionOutputs = [];
for (const [fieldKey, fieldName] of [["education", "学历"], ["experience", "经验"]]) {
  for (const [methodKey, methodName] of [["traditional", "传统规则"], ["deepseek", "DeepSeek"]]) {
    const matrix = metrics.methods[methodKey][fieldKey].confusion_matrix;
    const sheetName = `${fieldName}-${methodName}`.slice(0, 31);
    const sheet = prepareSheet(sheetName, `${fieldName}混淆矩阵：${methodName}`);
    const labels = matrix.labels;
    const rows = [
      ["实际\\预测", ...labels],
      ...matrix.matrix.map((row, index) => [labels[index], ...row]),
    ];
    const endColumn = String.fromCharCode("A".charCodeAt(0) + labels.length);
    const endRow = 4 + rows.length - 1;
    sheet.getRange(`A4:${endColumn}${endRow}`).values = rows;
    sheet.getRange(`A4:${endColumn}4`).format = headerFormat;
    sheet.getRange(`A5:A${endRow}`).format = headerFormat;
    sheet.getRange(`B5:${endColumn}${endRow}`).format.horizontalAlignment = "center";
    sheet.getRange(`B5:${endColumn}${endRow}`).format.numberFormat = "0";
    sheet.getRange(`B5:${endColumn}${endRow}`).conditionalFormats.add("colorScale", {
      colors: ["#FFFFFF", "#9DC3E6", "#1F4E78"],
      thresholds: ["min", { type: "percentile", value: 50 }, "max"],
    });
    sheet.getRange("A:A").format.columnWidth = 18;
    sheet.getRange(`B:${endColumn}`).format.columnWidth = 14;
    sheet.getRange(`A4:${endColumn}${endRow}`).format.rowHeight = 26;
    confusionOutputs.push({
      sheetName,
      range: `A2:${endColumn}${endRow}`,
      output: path.join(confusionDirectory, `${fieldKey}_${methodKey}.png`),
    });
  }
}

workbook.recalculate();
const drawingCheck = await workbook.inspect({ kind: "drawing", maxChars: 6000 });
const errorCheck = await workbook.inspect({
  kind: "match",
  searchTerm: "#REF!|#DIV/0!|#VALUE!|#NAME\\?|#N/A|#NUM!|#NULL!|#SPILL!|#CALC!",
  options: { useRegex: true, maxResults: 100 },
  summary: "experiment chart formula error scan",
});
console.log(drawingCheck.ndjson);
console.log(errorCheck.ndjson);

const renderTargets = [
  { sheetName: "学历经验准确率", range: "A2:L20", output: path.join(chartDirectory, "education_experience_accuracy.png") },
  { sheetName: "技能F1", range: "A2:L20", output: path.join(chartDirectory, "skill_micro_f1.png") },
  { sheetName: "技能精确率召回率", range: "A2:N20", output: path.join(chartDirectory, "skill_precision_recall.png") },
  { sheetName: "处理时间", range: "A2:L20", output: path.join(chartDirectory, "processing_time.png") },
  ...confusionOutputs,
];
for (const target of renderTargets) {
  const image = await workbook.render({
    sheetName: target.sheetName,
    range: target.range,
    scale: 1.5,
    format: "png",
  });
  await fs.writeFile(target.output, new Uint8Array(await image.arrayBuffer()));
}

const temporaryDirectory = await fs.mkdtemp(path.join(os.tmpdir(), "jobinsight-stage-report1-charts-"));
const workbookBlob = await SpreadsheetFile.exportXlsx(workbook);
await workbookBlob.save(path.join(temporaryDirectory, "chart_sources.xlsx"));
console.log(JSON.stringify({
  chart_count: 4,
  confusion_matrix_png_count: confusionOutputs.length,
  outputs: renderTargets.map((target) => target.output),
  temporary_source_workbook: path.join(temporaryDirectory, "chart_sources.xlsx"),
}, null, 2));
