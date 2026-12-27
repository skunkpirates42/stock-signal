"use client";

import Link from "next/link";
import { useState, type ComponentProps } from "react";

export type IntentPrefetchLinkProps = Omit<
  ComponentProps<typeof Link>,
  | "prefetch"
  | "onMouseEnter"
  | "onMouseLeave"
  | "onFocus"
  | "onBlur"
  | "onTouchStart"
  | "onTouchEnd"
  | "onTouchCancel"
>;

export default function IntentPrefetchLink(props: IntentPrefetchLinkProps) {
  const [hovered, setHovered] = useState(false);
  const [focused, setFocused] = useState(false);
  const [touching, setTouching] = useState(false);
  return (
    <Link
      {...props}
      prefetch={hovered || focused || touching ? null : false}
      onMouseEnter={() => setHovered(true)}
      onMouseLeave={() => setHovered(false)}
      onFocus={() => setFocused(true)}
      onBlur={() => setFocused(false)}
      onTouchStart={() => setTouching(true)}
      onTouchEnd={() => setTouching(false)}
      onTouchCancel={() => setTouching(false)}
    />
  );
}
