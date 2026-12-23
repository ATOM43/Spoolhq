import { HardDrive, Upload } from "lucide-react";

import { deliveryText, type Delivery } from "../model/delivery";

/** One line saying where merged tickets go. */
export function DeliveryLine(delivery: Delivery) {
  const Icon = delivery.remote === "" ? HardDrive : Upload;
  return (
    <p className="flex min-w-0 items-start gap-2 text-sm">
      <Icon aria-hidden className="mt-0.5 size-4 shrink-0 text-ink-muted" />
      <span className="min-w-0 wrap-anywhere">{deliveryText(delivery)}</span>
    </p>
  );
}
