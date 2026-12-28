import { SignInButton, SignUpButton, UserButton } from "@clerk/nextjs";
import { auth } from "@clerk/nextjs/server";
import { AuthSyncGate } from "@/src/components/auth-sync-gate";

export default async function HomePage() {
  const { userId } = await auth();

  return (
    <div className="min-h-screen bg-[#0c0b0a] text-[#f5f2eb]">
      <div className="sticky top-0 z-20 border-b border-amber-500/15 bg-[#0c0b0a]/95 backdrop-blur">
        <div className="mx-auto flex max-w-5xl items-center justify-between px-6 py-3.5">
          <div className="flex items-center gap-3">
            <span className="h-2.5 w-2.5 rounded-full bg-amber-400" />
            <span className="text-xs font-semibold uppercase tracking-[0.22em] text-amber-300">
              Shadow Edge
            </span>
          </div>

          <div className="flex items-center gap-3">
            {userId ? (
              <>
                <AuthSyncGate />
                <UserButton
                  appearance={{
                    elements: {
                      rootBox: "bg-transparent",
                      userButtonTrigger:
                        "bg-[#171411] border border-amber-500/25 rounded-full p-0.5",
                      avatarBox: "h-8 w-8",
                    },
                  }}
                />
              </>
            ) : (
              <>
                <SignInButton mode="modal">
                  <button
                    type="button"
                    className="rounded-lg border border-stone-700 bg-[#141210] px-3.5 py-1.5 text-xs font-medium text-stone-200 hover:border-amber-500/40"
                  >
                    Sign In
                  </button>
                </SignInButton>
                <SignUpButton mode="modal">
                  <button
                    type="button"
                    className="rounded-lg bg-amber-400 px-3.5 py-1.5 text-xs font-semibold text-[#0c0b0a] hover:bg-amber-300"
                  >
                    Sign Up
                  </button>
                </SignUpButton>
              </>
            )}
          </div>
        </div>
      </div>

      <main className="mx-auto max-w-5xl px-6 py-10">
        <div className="mb-8">
          <h1 className="text-2xl font-semibold tracking-tight text-[#faf7f0]">
            Execution &amp; Journal Hub
          </h1>
          <p className="mt-1 text-sm text-stone-400">
            Session and Supabase provisioning status for your workspace.
          </p>
        </div>

        <section className="grid gap-4 sm:grid-cols-2">
          <div className="rounded-2xl border border-stone-800 bg-[#141210] p-6">
            <div className="flex items-center justify-between">
              <span className="text-xs uppercase tracking-wider text-stone-400">
                Session Status
              </span>
              <span className="rounded-md border border-amber-400/25 bg-amber-400/10 px-2.5 py-1 text-xs font-medium text-amber-300">
                {userId ? "Active" : "Signed Out"}
              </span>
            </div>
            <p className="mt-4 text-sm text-stone-300">
              {userId
                ? "Clerk session verified. Automatic Supabase check/create runs on web and extension sync."
                : "Click Sign Up or Sign In above to create a fresh account and provision Supabase."}
            </p>
          </div>

          <div className="rounded-2xl border border-stone-800 bg-[#141210] p-6">
            <span className="text-xs uppercase tracking-wider text-stone-400">
              Clerk User ID
            </span>
            <div className="mt-3 rounded-xl border border-stone-800 bg-[#0c0b0a] px-3.5 py-2.5 font-mono text-xs text-amber-200 break-all">
              {userId ?? "Not signed in"}
            </div>
          </div>
        </section>
      </main>
    </div>
  );
}