"use client";
// The top bar on signed-in screens: role-aware links (in a menu below 1024 px), the theme switch and the account menu
// (FR-12).
import Link from "next/link";
import { usePathname, useRouter } from "next/navigation";
import { useEffect } from "react";
import { Icon } from "@/components/Icon";
import { Logo } from "@/components/Logo";
import { ThemeToggle } from "@/components/ThemeToggle";
import { api, useMe, type Role } from "@/lib/api";
import { ROLES } from "@/lib/roles";

// Every screen and the roles that may open it (no `roles` = everyone), as ARCHITECTURE §12 lists them
const LINKS: { href: string; label: string; roles?: Role[] }[] = [
  { href: "/", label: "Overview" },
  { href: "/map", label: "Map" },
  { href: "/model", label: "Model" },
  { href: "/options", label: "Options", roles: ["BUYER", "DEVELOPER", "ADMIN"] },
  { href: "/assembly", label: "Assembly", roles: ["DEVELOPER", "ADMIN"] },
  { href: "/admin", label: "Admin", roles: ["ADMIN"] },
];

export function Nav() {
  // The login page has its own header; TopBar would also ask for a session that does not exist yet
  return usePathname() === "/login" ? null : <TopBar />;
}

function TopBar() {
  const pathname = usePathname();
  const router = useRouter();
  const { data: user, error, mutate } = useMe();
  const links = LINKS.filter((link) => !link.roles || (user && link.roles.includes(user.role)));

  // Every signed-in screen shows this bar, so an expired or invalid session is caught here once
  useEffect(() => {
    if (error?.status === 401) router.replace("/login");
  }, [error, router]);

  async function signOut() {
    await api("/auth/logout", { method: "POST" });
    await mutate(undefined, { revalidate: false }); // forget the cached user
    router.replace("/login");
  }

  const items = links.map((link) => (
    <Link key={link.href} href={link.href} className="topbar-link" aria-current={pathname === link.href ? "page" : undefined}>
      {link.label}
    </Link>
  ));

  return (
    <header className="topbar">
      <Link href="/" className="brand" aria-label="Pramaan">
        <Logo />
        <span className="brand-name">Pramaan</span>
      </Link>
      <nav aria-label="Main" className="topbar-links">
        {items}
      </nav>
      <div className="topbar-actions">
        {/* Below 1024 px an admin's six links no longer fit beside the account button, so they move into this menu: a
            native popover, like the account menu. Choosing a link closes it. */}
        <button type="button" className="icon-btn menu-button" popoverTarget="nav-menu" aria-label="Menu">
          <Icon name="menu" />
        </button>
        <nav
          id="nav-menu"
          popover="auto"
          className="panel nav-menu"
          aria-label="Menu"
          onClick={(event) => event.currentTarget.hidePopover()}
        >
          {items}
        </nav>
        <ThemeToggle />
        {user ? (
          <>
            <button type="button" className="user-button" popoverTarget="account-menu">
              <span className="avatar" aria-hidden="true">
                {initials(user.name)}
              </span>
              <span className="user-name">{user.name}</span>
              <span className="badge">{ROLES[user.role].label}</span>
            </button>
            <div id="account-menu" popover="auto" className="panel user-menu">
              <strong>{user.name}</strong>
              <span className="mono muted">{user.email}</span>
              <span>
                Signed in as <span className="badge">{ROLES[user.role].label}</span>
              </span>
              <button type="button" className="btn" onClick={signOut}>
                <Icon name="logOut" />
                Sign out
              </button>
            </div>
          </>
        ) : (
          <span className="skeleton user-skeleton" role="status" aria-label="Loading your account" />
        )}
      </div>
    </header>
  );
}

function initials(name: string) {
  return name
    .split(" ")
    .map((part) => part[0])
    .join("")
    .slice(0, 2)
    .toUpperCase();
}
