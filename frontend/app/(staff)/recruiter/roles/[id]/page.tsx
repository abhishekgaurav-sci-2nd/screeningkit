"use client";
import { useParams } from "next/navigation";
import { Suspense } from "react";
import { RoleForm } from "@/components/RoleForm";

export default function EditRolePage() {
  const { id } = useParams<{ id: string }>();
  return <Suspense fallback={null}><RoleForm roleId={id} /></Suspense>;
}
