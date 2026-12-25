import type { Metadata } from "next";
import Link from "next/link";
import { Suspense } from "react";
import { ProfileMenu } from "@/components/profile-menu";
import { ThemeSwitch } from "@/components/theme-switch";
import { APPLY_SAVED_THEME } from "@/lib/theme";
import { readUser } from "@/lib/user";
import "./globals.css";

export const metadata: Metadata = {
  title: "Ask your documents",
  description: "Ask questions about your own documents",
};

async function Profile() {
  const user = await readUser();
  return user ? <ProfileMenu user={user} /> : null;
}

export default function RootLayout({ children }: LayoutProps<"/">) {
  return (
    // The script below changes <html> before React sees it, which is fine.
    <html lang="en" className="h-full" suppressHydrationWarning>
      <head>
        <script dangerouslySetInnerHTML={{ __html: APPLY_SAVED_THEME }} />
      </head>
      <body className="flex min-h-full flex-col">
        <header className="flex h-11 shrink-0 items-center justify-between border-b border-line bg-surface px-4">
          <Link href="/" className="text-sm font-semibold">
            Ask your documents
          </Link>
          <div className="flex items-center gap-3">
            <ThemeSwitch />
            <Suspense>
              <Profile />
            </Suspense>
          </div>
        </header>
        {children}
      </body>
    </html>
  );
}
