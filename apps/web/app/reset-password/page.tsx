import type { Metadata } from "next";
import { ResetPasswordForm } from "@/components/email-forms";
import { AccountPage } from "@/components/login-page";

export const metadata: Metadata = { title: "Choose a new password" };

export default function Page() {
  return (
    <AccountPage title="Choose a new password">
      <ResetPasswordForm />
    </AccountPage>
  );
}
