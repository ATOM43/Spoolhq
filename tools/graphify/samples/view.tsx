import { format } from "./format";

export interface Row {
  name: string;
  cents: number;
}

export function View({ rows }: { rows: Row[] }) {
  return <ul>{rows.map((row) => line(row))}</ul>;
}

function line(row: Row) {
  return <li key={row.name}>{format(row.cents)}</li>;
}
