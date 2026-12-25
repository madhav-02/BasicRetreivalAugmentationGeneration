import type { Metadata } from "next";
import { ConfirmEmailForm } from "@/components/email-forms";
import { AccountPage } from "@/components/login-page";

export const metadata: Metadata = { title: "Confirm your email" };

export default function Page() {
  return (
    <AccountPage title="Confirm your email">
      <ConfirmEmailForm />
    </AccountPage>
  );
}
