// Tables for a spreadsheet.

/** A name that a spreadsheet would take for a formula gets an apostrophe in front. Numbers stay. */
const plain = (cell) => (/^[=+\-@\t]/.test(cell) && Number.isNaN(Number(cell)) ? `'${cell}` : cell);
const quoted = (cell) => (/[",\n]/.test(cell) ? `"${cell.replace(/"/g, '""')}"` : cell);

/** Rows of cells as the text of a .csv file. */
export const csvOf = (rows) => `${rows.map((row) => row.map((c) => quoted(plain(String(c ?? "")))).join(",")).join("\n")}\n`;

/** The file. Excel reads "cm³" right only when the file says that it is UTF-8. */
export const csvBlob = (text) => new Blob(["\ufeff", text], { type: "text/csv" });
