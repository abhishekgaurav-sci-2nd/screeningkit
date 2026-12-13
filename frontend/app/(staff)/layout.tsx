"use client";
import { ReactNode } from "react";
import { StaffGate } from "@/components/StaffGate";
import { StaffShell } from "@/components/StaffShell";

export default function StaffLayout({ children }: { children: ReactNode }) {
  return (
    <StaffGate>
      <StaffShell>{children}</StaffShell>
    </StaffGate>
  );
}
