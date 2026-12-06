// Pramaan's logo: the brand mark in app/icon.svg, which Next.js also serves as the favicon (ARCHITECTURE §12).
import Image from "next/image";

export function Logo({ size = 30 }: { size?: number }) {
  // alt="" because the word "Pramaan" always sits next to it; next/image serves SVGs as-is
  return <Image src="/icon.svg" alt="" width={size} height={size} />;
}
