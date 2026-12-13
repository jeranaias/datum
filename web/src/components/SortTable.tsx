// Sortable table on @tanstack/react-table (as OpenTraveler's review tables).
import { useEffect, useState, type ReactNode } from "react";
import {
  flexRender, getCoreRowModel, getSortedRowModel, useReactTable, type ColumnDef, type SortingState,
} from "@tanstack/react-table";
import { Empty } from "./ui";

export function SortTable<T>({ data, columns, initial, rowClass, onRow, getRowId, empty }: {
  data: T[];
  columns: ColumnDef<T, unknown>[];
  initial?: SortingState;
  rowClass?: (r: T) => string;
  onRow?: (r: T) => void;
  getRowId?: (row: T, index: number) => string;
  empty?: ReactNode;
}) {
  const [sorting, setSorting] = useState<SortingState>(initial ?? []);
  const initialKey = JSON.stringify(initial ?? []);
  useEffect(() => {
    setSorting(JSON.parse(initialKey) as SortingState);
  }, [initialKey]);
  const table = useReactTable({
    data,
    columns,
    state: { sorting },
    onSortingChange: setSorting,
    getRowId,
    getCoreRowModel: getCoreRowModel(),
    getSortedRowModel: getSortedRowModel(),
  });
  return (
    <table className="grid">
      <thead>
        {table.getHeaderGroups().map((hg) => (
          <tr key={hg.id}>
            {hg.headers.map((h) => {
              const s = h.column.getIsSorted();
              const canSort = h.column.getCanSort();
              const meta = h.column.columnDef.meta as { r?: boolean; cls?: string } | undefined;
              const toggle = h.column.getToggleSortingHandler();
              return (
                <th
                  key={h.id}
                  className={`${meta?.r ? "r " : ""}${meta?.cls ?? ""}${canSort ? " sortable" : ""}`}
                  tabIndex={canSort ? 0 : undefined}
                  onClick={toggle}
                  onKeyDown={(e) => {
                    if (canSort && (e.key === "Enter" || e.key === " ")) {
                      e.preventDefault();
                      toggle?.(e);
                    }
                  }}
                  aria-sort={s === "asc" ? "ascending" : s === "desc" ? "descending" : canSort ? "none" : undefined}
                >
                  {flexRender(h.column.columnDef.header, h.getContext()) as ReactNode}
                  {s && <span className="sort" aria-hidden="true">{s === "asc" ? "▲" : "▼"}</span>}
                </th>
              );
            })}
          </tr>
        ))}
      </thead>
      <tbody>
        {table.getRowModel().rows.length === 0 ? (
          <tr>
            <td colSpan={Math.max(1, table.getVisibleLeafColumns().length)}>
              {empty ?? <Empty title="No matching rows" />}
            </td>
          </tr>
        ) : table.getRowModel().rows.map((row) => (
          <tr
            key={row.id}
            className={`${onRow ? "clickable " : ""}${rowClass?.(row.original) ?? ""}`}
            onClick={(e) => {
              if (
                onRow
                && !e.defaultPrevented
                && !(e.target as HTMLElement).closest("a,button,input,select,textarea,[role='button'],[tabindex]")
              ) {
                onRow(row.original);
              }
            }}
          >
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
