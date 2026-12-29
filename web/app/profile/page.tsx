import type { Metadata } from "next";
import { Header } from "@/components/Header";
import { Profile } from "@/components/Profile";
import { type Profile as Data, type Status } from "@/lib/gateway";
import { load } from "@/lib/server";

export const metadata: Metadata = {
  title: "Profile",
  description: "Your account, your use, and your data.",
};

export default async function ProfilePage({ searchParams }: { searchParams: Promise<Record<string, string | string[] | undefined>> }) {
  const failed = (await searchParams)["sign-in"] === "failed";
  const [profile, status] = await Promise.all([load<Data>("/profile"), load<Status>("/status")]);
  return (
    <>
      <Header page="Profile" />
      <main className="page">
        <h1>Your profile</h1>
        <Profile profile={profile} status={status} failed={failed} />
      </main>
    </>
  );
}
