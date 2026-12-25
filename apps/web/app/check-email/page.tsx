import type { Metadata } from "next";
import { redirect } from "next/navigation";
import { Suspense } from "react";
import { CheckEmail } from "@/components/email-forms";
import { AccountPage } from "@/components/login-page";
import { readUser } from "@/lib/user";

export const metadata: Metadata = { title: "Check your inbox" };

async function Content() {
  const user = await readUser();
  if (user === null) redirect("/login");
  if (user === undefined) return <p role="alert">Can&apos;t reach the API. Try again soon.</p>;
  if (user.email_confirmed) redirect("/");
  return <CheckEmail email={user.email} />;
}

/** Where you wait after signing up, until your email is confirmed. */
export default function Page() {
  return (
    <AccountPage title="Check your inbox">
      <Suspense>
        <Content />
      </Suspense>
    </AccountPage>
  );
}
