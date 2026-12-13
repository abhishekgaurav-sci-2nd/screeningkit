"use client";
import { Suspense } from "react";
import { RoleForm } from "@/components/RoleForm";

export default function NewRolePage() {
  return <Suspense fallback={null}><RoleForm /></Suspense>;  // RoleForm reads ?client= (set by New requirement on a client's page)
}
