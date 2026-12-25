import type { Metadata } from "next";
import { ForgotPasswordForm } from "@/components/email-forms";
import { AccountPage } from "@/components/login-page";

export const metadata: Metadata = { title: "Forgot your password?" };

export default function Page() {
  return (
    <AccountPage title="Forgot your password?">
      <ForgotPasswordForm />
    </AccountPage>
  );
}
