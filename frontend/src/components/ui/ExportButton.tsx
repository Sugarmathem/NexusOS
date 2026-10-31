'use client';

import { Download } from 'lucide-react';

interface ExportButtonProps<T extends object> {
  data: T[];
  filename: string;
  headers?: string[];
}

const escapeCell = (cell: unknown) => {
  const value =
    typeof cell === 'object' && cell !== null ? JSON.stringify(cell) : String(cell ?? '');
  return /[",\n]/.test(value) ? `"${value.replace(/"/g, '""')}"` : value;
};

function buildCsv<T extends object>(rows: T[], headers?: string[]) {
  if (rows.length === 0) return headers ? headers.join(',') : '';
  const columns = headers ?? Object.keys(rows[0]);

  const lines = [columns.map(escapeCell).join(',')];
  for (const row of rows) {
    lines.push(
      columns.map((column) => escapeCell((row as Record<string, unknown>)[column])).join(','),
    );
  }
  return lines.join('\n');
}

export default function ExportButton<T extends object>({ data, filename, headers }: ExportButtonProps<T>) {
  const handleExport = () => {
    const csv = buildCsv(data, headers);
    const blob = new Blob([csv], { type: 'text/csv;charset=utf-8;' });
    const url = URL.createObjectURL(blob);

    const link = document.createElement('a');
    link.href = url;
    link.download = filename;
    document.body.appendChild(link);
    link.click();
    document.body.removeChild(link);
    URL.revokeObjectURL(url);
  };

  return (
    <button
      type="button"
      onClick={handleExport}
      disabled={data.length === 0}
      className="inline-flex min-h-10 items-center justify-center gap-2 rounded-lg border border-emerald-800/20 bg-emerald-800/10 px-3 py-2 text-sm font-semibold text-emerald-900 transition-colors hover:bg-emerald-800/15 disabled:cursor-not-allowed disabled:opacity-60"
    >
      <Download className="h-4 w-4" aria-hidden="true" />
      Download CSV
    </button>
  );
}