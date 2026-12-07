// The snapshot site's dossiers (P9): one static page per recorded parcel, for the dossier and its report. Built into the
// snapshot only (next.config.ts's pageExtensions); the live app renders any parcel on request.
import type { ReactNode } from "react";
import { RECORDED } from "@/lib/snapshot";

export const dynamicParams = false; // a parcel that was not recorded has no page

export function generateStaticParams() {
  return RECORDED.search.map((hit) => ({ id: String(hit.id) }));
}

export default function RecordedParcel({ children }: { children: ReactNode }) {
  return children;
}
