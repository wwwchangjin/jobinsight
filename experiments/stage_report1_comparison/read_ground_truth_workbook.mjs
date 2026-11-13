import fs from "node:fs/promises";
import { FileBlob, SpreadsheetFile } from "@oai/artifact-tool";


const [workbookArg, outputArg] = process.argv.slice(2);
if (!workbookArg || !outputArg) {
  throw new Error("Usage: read_ground_truth_workbook.mjs <workbook.xlsx> <output.json>");
}

const workbook = await SpreadsheetFile.importXlsx(await FileBlob.load(workbookArg));
const sheetSummary = await workbook.inspect({
  kind: "sheet",
  include: "id,name",
  maxChars: 3000,
});
const sheet = workbook.worksheets.getItem("标注表");
const used = sheet.getUsedRange(true);
const address = used.address;
const values = used.values;
const formulas = used.formulas;
const errors = await workbook.inspect({
  kind: "match",
  searchTerm: "#REF!|#DIV/0!|#VALUE!|#NAME\\?|#N/A|#NUM!|#NULL!|#SPILL!|#CALC!",
  options: { useRegex: true, maxResults: 100 },
  summary: "ground truth workbook formula error scan",
});

const payload = {
  workbook: workbookArg,
  sheet: "标注表",
  used_range: address,
  sheet_summary: sheetSummary.ndjson,
  formula_error_scan: errors.ndjson,
  values,
  formulas,
};
await fs.writeFile(outputArg, JSON.stringify(payload, null, 2), "utf8");
console.log(JSON.stringify({
  workbook: workbookArg,
  sheet: "标注表",
  used_range: address,
  rows: values.length,
  columns: Math.max(0, ...values.map((row) => row.length)),
  output: outputArg,
}, null, 2));
