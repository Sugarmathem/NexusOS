'use client';

import { useLayoutEffect, useRef, useState } from "react";
import Link from "next/link";
import { usePathname } from "next/navigation";
import {
  ChevronDown,
  History,
  LogOut,
  MapPin,
  Menu,
  Moon,
  Package,
  Settings,
  Sun,
  Truck,
  Users,
  Zap,
} from "lucide-react";
import "./styles.css";
import NexusLogo from "@/components/ui/NexusLogo";
import { signOut } from "next-auth/react";
import { useTheme } from "@/lib/theme";

const navItems = [
  { id: "fleet", icon: Truck, label: "Fleet Overview", href: "/fleet" },
  { id: "inventory", icon: Package, label: "Inventory", href: "/inventory" },
  { id: "routes", icon: MapPin, label: "Route Management" },
  { id: "team", icon: Users, label: "Drivers & Staff" },
  { id: "logs", icon: History, label: "Audit Trail", href: "/logs" },
  { id: "ai-insights", icon: Zap, label: "AI Insights", href: "/ai-insights" },
  { id: "settings", icon: Settings, label: "Settings" },
];

const NavItem = ({ item, isOpen, isActive, onToggle }) => {
  const contentRef = useRef(null);
  const [height, setHeight] = useState(0);
  const Icon = item.icon;

  useLayoutEffect(() => {
    if (!contentRef.current) return;
    setHeight(isOpen ? contentRef.current.getBoundingClientRect().height : 0);
  }, [isOpen]);

  const content = (
    <>
      <Icon size={16} />
      <p>{item.label}</p>
      {item.submenu && <ChevronDown size={18} />}
    </>
  );

  return (
    <li>
      {item.href ? (
        <Link
          href={item.href}
          className="py-3"
          aria-current={isActive ? "page" : undefined}
        >
          {content}
        </Link>
      ) : (
        <button
          type="button"
          className="py-3"
          aria-expanded={item.submenu ? isOpen : undefined}
          aria-current={isActive ? "page" : undefined}
          onClick={onToggle}
        >
          {content}
        </button>
      )}

      {item.submenu && (
        <div className="sub-menu" style={{ height }}>
          <ul ref={contentRef}>
            {item.submenu.map((label) => (
              <li key={label}>
                <button type="button">{label}</button>
              </li>
            ))}
          </ul>
        </div>
      )}
    </li>
  );
};

export const Sidebar16 = () => {
  const [openId, setOpenId] = useState(null);
  const pathname = usePathname();
  const activeId = pathname && pathname !== "/" ? pathname.split("/")[1] : null;
  const { toggleTheme } = useTheme();

  return (
    <section className="page sidebar-16-page">
      <aside className="sidebar-16">
        <header>
          <span className="flex min-w-0 flex-1 items-center">
            <NexusLogo size={24} />
            <span className="ml-2 font-bold dark:text-emerald-100">NexusOS</span>
          </span>
          <Menu size={18} />
        </header>
        <ul>
          {navItems.map((item) => (
            <NavItem
              key={item.id}
              item={item}
              isOpen={openId === item.id}
              isActive={activeId === item.id}
              onToggle={() => {
                setOpenId((prev) =>
                  !item.submenu || prev === item.id ? null : item.id,
                );
              }}
            />
          ))}
          <li>
            <button type="button" className="py-3" onClick={toggleTheme} aria-label="Toggle dark mode">
              <Moon className="hidden dark:block" size={16} aria-hidden="true" />
              <Sun className="dark:hidden" size={16} aria-hidden="true" />
              <p>
                <span className="dark:hidden">Dark Mode</span>
                <span className="hidden dark:inline">Light Mode</span>
              </p>
            </button>
          </li>
          <li>
            <button
              type="button"
              className="py-3"
              onClick={() => void signOut({ redirectTo: "/login" })}
            >
              <LogOut size={16} />
              <p>Logout</p>
            </button>
          </li>
        </ul>
      </aside>
    </section>
  );
};

export default Sidebar16;