export function format(cents: number): string {
  return pad(cents / 100);
}

function pad(value: number): string {
  return value.toFixed(2);
}
