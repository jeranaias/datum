// Sortable table on @tanstack/react-table (as OpenTraveler's review tables).
import { useState, type ReactNode } from "react";
import {
  flexRender, getCoreRowModel, getSortedRowModel, useReactTable, type ColumnDef, type SortingState,
} from "@tanstack/react-table";

export function SortTable<T>({ data, columns, initial, rowClass, onRow }: {
  data: T[]; columns: ColumnDef<T, unknown>[]; initial?: SortingState; rowClass?: (r: T) => string; onRow?: (r: T) => void;
}) {
  const [sorting, setSorting] = useState<SortingState>(initial ?? []);
  const table = useReactTable({
    data, columns, state: { sorting }, onSortingChange: setSorting,
    getCoreRowModel: getCoreRowModel(), getSortedRowModel: getSortedRowModel(),
  });
  return (
    <table className="grid">
      <thead>
        {table.getHeaderGroups().map((hg) => (
          <tr key={hg.id}>
            {hg.headers.map((h) => {
              const s = h.column.getIsSorted();
              const meta = h.column.columnDef.meta as { r?: boolean; cls?: string } | undefined;
              return (
                <th key={h.id} className={`${meta?.r ? "r " : ""}${meta?.cls ?? ""}${h.column.getCanSort() ? " sortable" : ""}`}
                  onClick={h.column.getToggleSortingHandler()} aria-sort={s === "asc" ? "ascending" : s === "desc" ? "descending" : undefined}>
                  {flexRender(h.column.columnDef.header, h.getContext()) as ReactNode}
                  {s && <span className="sort">{s === "asc" ? "▲" : "▼"}</span>}
                </th>
              );
            })}
          </tr>
        ))}
      </thead>
      <tbody>
        {table.getRowModel().rows.map((row) => (
          <tr key={row.id} className={`${onRow ? "clickable " : ""}${rowClass?.(row.original) ?? ""}`}
            onClick={(e) => { if (onRow && !(e.target as HTMLElement).closest("a,button")) onRow(row.original); }}>
            {row.getVisibleCells().map((c) => {
              const meta = c.column.columnDef.meta as { r?: boolean; cls?: string } | undefined;
              return <td key={c.id} className={`${meta?.r ? "r " : ""}${meta?.cls ?? ""}`}>{flexRender(c.column.columnDef.cell, c.getContext()) as ReactNode}</td>;
            })}
          </tr>
        ))}
      </tbody>
    </table>
  );
}
