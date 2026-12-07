"use client";
// Sign-in: one-click demo role cards plus an email/password form (FR-12, ARCHITECTURE §3, §12).
import { useRouter } from "next/navigation";
import { useState, type CSSProperties, type FormEvent } from "react";
import { mutate } from "swr";
import { Icon } from "@/components/Icon";
import { Logo } from "@/components/Logo";
import { ThemeToggle } from "@/components/ThemeToggle";
import { ApiError, api, type Role, type User } from "@/lib/api";
import { DEMO_PASSWORD, ROLES } from "@/lib/roles";
import styles from "./login.module.css";

export default function LoginPage() {
  const router = useRouter();
  const [busy, setBusy] = useState<string | null>(null); // email being signed in, so its card can say so
  const [error, setError] = useState<string | null>(null);

  async function signIn(email: string, password: string) {
    setBusy(email);
    setError(null);
    try {
      const user = await api<User>("/auth/login", { method: "POST", body: JSON.stringify({ email, password }) });
      await mutate("/auth/me", user, { revalidate: false }); // the Overview can show this user at once
      router.replace("/");
    } catch (err) {
      setError(err instanceof ApiError ? err.message : "Something went wrong. Please try again.");
      setBusy(null);
    }
  }

  function submit(event: FormEvent<HTMLFormElement>) {
    event.preventDefault();
    const form = new FormData(event.currentTarget);
    signIn(String(form.get("email")), String(form.get("password")));
  }

  return (
    <main className={styles.page}>
      <header className={styles.top}>
        <span className="brand">
          <Logo />
          Pramaan
        </span>
        <ThemeToggle />
      </header>

      <div className={styles.grid}>
        <section className={`${styles.story} rise`}>
          <h1>Every flag points to the record that proves it.</h1>
          <p className={styles.lede}>
            Pramaan rebuilds a parcel&apos;s 30-year ownership chain from its 7/12 extract, Index-II deeds and CERSAI
            charges, flags each gap with its source record, and prices the bayana to the risk.
          </p>
        </section>

        <section className={`panel ${styles.signin} rise`} style={{ "--i": 1 } as CSSProperties}>
          <h2>Sign in</h2>
          <p className="muted">Open a demo role in one click, or use your own account.</p>

          <div className={styles.roles}>
            {(Object.keys(ROLES) as Role[]).map((role) => {
              const { label, icon, demoEmail, job } = ROLES[role];
              return (
                <button
                  key={role}
                  type="button"
                  className={styles.role}
                  onClick={() => signIn(demoEmail, DEMO_PASSWORD)}
                  disabled={busy !== null}
                >
                  <span className={styles.roleIcon}>
                    <Icon name={icon} size={20} />
                  </span>
                  <span className={styles.roleName}>{label}</span>
                  <span className={styles.roleJob}>{busy === demoEmail ? "Signing in…" : job}</span>
                </button>
              );
            })}
          </div>

          <p className={styles.divider}>or sign in with email</p>

          <form className={styles.form} onSubmit={submit}>
            <div className="field">
              <label htmlFor="email">Email</label>
              <input id="email" name="email" type="email" autoComplete="username" required className="input" />
            </div>
            <div className="field">
              <label htmlFor="password">Password</label>
              <input
                id="password"
                name="password"
                type="password"
                autoComplete="current-password"
                required
                className="input"
              />
            </div>
            {error && (
              <p role="alert" className="error">
                <Icon name="alert" size={16} />
                {error}
              </p>
            )}
            <button type="submit" className="btn btn-primary" disabled={busy !== null}>
              Sign in
              <Icon name="arrowRight" size={16} />
            </button>
          </form>

          <p className={styles.note}>
            Demo accounts use the password <span className="mono">{DEMO_PASSWORD}</span>.
          </p>
        </section>

        <figure className={`panel hero ${styles.specimen} rise`} style={{ "--i": 2 } as CSSProperties}>
          <figcaption className={styles.specimenHead}>
            <span>How a title chain reads</span>
            <span className="muted">Illustrative</span>
          </figcaption>
          <ol className={styles.chain}>
            <li>
              <span className={`mono ${styles.year}`}>1994</span>
              <span>Sale</span>
              <span className={`mono muted ${styles.reg}`}>HVL-1994-0087</span>
            </li>
            <li>
              <span className={`mono ${styles.year}`}>2006</span>
              <span>Inheritance</span>
              <span className={`mono muted ${styles.reg}`}>HVL-2006-0311</span>
            </li>
            <li className={styles.flagged}>
              <span className={`mono ${styles.year}`}>2019</span>
              <span>Sale</span>
              <span className={`mono muted ${styles.reg}`}>HVL-2019-0412</span>
              <p className={styles.flag}>
                <span className="tier tier-high">HIGH</span>
                Mutation entered 31 months after the sale
              </p>
            </li>
          </ol>
          <div className={styles.legend} aria-label="Risk tiers">
            <span className="tier tier-low">LOW</span>
            <span className="tier tier-medium">MEDIUM</span>
            <span className="tier tier-high">HIGH</span>
            <span className="tier tier-unclear">UNCLEAR</span>
          </div>
        </figure>
      </div>
    </main>
  );
}
