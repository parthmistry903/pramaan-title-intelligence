"use client";
// Overview: welcomes the signed-in user by role (NFR-11). P6 adds role-aware numbers and the guided demo.
import type { CSSProperties } from "react";
import { Icon } from "@/components/Icon";
import { useMe } from "@/lib/api";
import { ROLES } from "@/lib/roles";
import styles from "./page.module.css";

export default function OverviewPage() {
  const { data: user, error, mutate } = useMe();

  // A 401 shows the skeleton: the top bar is already sending the user to /login
  if (error && error.status !== 401) {
    return (
      <main className={styles.page}>
        <div role="alert" className={`panel ${styles.problem}`}>
          <p className="error">
            <Icon name="alert" size={16} />
            {error.message}
          </p>
          <button type="button" className="btn" onClick={() => mutate()}>
            Try again
          </button>
        </div>
      </main>
    );
  }

  if (!user) {
    return (
      <main className={styles.page} aria-busy="true">
        <div className={`skeleton ${styles.titleSkeleton}`} />
        <div className={`skeleton ${styles.panelSkeleton}`} />
      </main>
    );
  }

  const role = ROLES[user.role];
  return (
    <main className={styles.page}>
      <header className="rise">
        <h1>Welcome, {user.name.split(" ")[0]}.</h1>
        <p className={styles.signedIn}>
          Signed in as <span className="badge">{role.label}</span>
          <span className="mono muted">{user.email}</span>
        </p>
      </header>
      <section className={`panel ${styles.role} rise`} style={{ "--i": 1 } as CSSProperties}>
        <span className={styles.roleIcon}>
          <Icon name={role.icon} size={22} />
        </span>
        <div>
          <h2>Your job here</h2>
          <p>{role.job}.</p>
        </div>
        <div>
          <h2>What Pramaan gives you</h2>
          <p>{role.gives}</p>
        </div>
      </section>
    </main>
  );
}
