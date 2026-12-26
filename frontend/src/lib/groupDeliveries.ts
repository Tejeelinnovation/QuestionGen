import type { Delivery } from '../types';

export interface GroupedDeliveryEntry extends Delivery {
  _groupCount: number;
  _groupAssignedTotal: number;
  _groupTrackCount: number;
  _isTieredGroup: boolean;
}

/**
 * Collapse multiple Delivery records sharing the same `batch_id` into one clean
 * exam card for Teacher Dashboard (Desktop, Tablet & Mobile).
 */
export function groupDeliveriesByBatch(deliveries: Delivery[]): GroupedDeliveryEntry[] {
  const byKey = new Map<string, { primary: Delivery; items: Delivery[]; tracks: Set<string> }>();
  const order: string[] = [];

  for (const d of deliveries) {
    const key = d.batch_id ? `batch:${d.batch_id}` : `single:${d.id}`;
    if (!byKey.has(key)) {
      byKey.set(key, { primary: d, items: [], tracks: new Set() });
      order.push(key);
    }
    const bucket = byKey.get(key)!;
    bucket.items.push(d);
    if (d.proficiency_tier) {
      bucket.tracks.add(d.proficiency_label || `Track ${d.proficiency_tier}`);
    } else if (d.version_label) {
      bucket.tracks.add(d.version_label);
    }
  }

  return order.map((key) => {
    const { primary, items, tracks } = byKey.get(key)!;
    const assignedSum = items.reduce(
      (acc, item) => acc + (item.assigned_students_count ?? item.assigned_students?.length ?? 0),
      0
    );
    return {
      ...primary,
      _groupCount: items.length,
      _groupAssignedTotal: assignedSum,
      _groupTrackCount: tracks.size,
      _isTieredGroup: items.some((i) => Boolean(i.proficiency_tier)),
    };
  });
}

export function getDeliveryResultsPath(d: Delivery): string {
  return d.batch_id ? `/deliveries/batch/${d.batch_id}/results` : `/deliveries/${d.id}/results`;
}
