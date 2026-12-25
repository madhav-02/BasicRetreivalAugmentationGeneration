import type { Metadata } from "next";
import { LoginPage } from "@/components/login-page";

export const metadata: Metadata = { title: "Create your account" };

export default function Page({ searchParams }: PageProps<"/signup">) {
  return <LoginPage isNew search={searchParams} />;
}
