import React from "react";

export function RtlText({
  children,
  className = "",
}: {
  children: React.ReactNode;
  className?: string;
}) {
  return (
    <span dir="auto" className={`unicode-bidi-plaintext ${className}`}>
      {children}
    </span>
  );
}
