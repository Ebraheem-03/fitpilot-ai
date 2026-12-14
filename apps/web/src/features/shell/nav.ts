import type { Role } from "@/lib/api-types";

export type NavItem = { href: string; label: string };

const BASE: NavItem[] = [
  { href: "/app", label: "Home" },
  { href: "/app/plan", label: "Plan" },
  { href: "/app/workouts", label: "Workouts" },
  { href: "/app/exercises", label: "Exercises" },
  { href: "/app/nutrition", label: "Nutrition" },
  { href: "/app/progress", label: "Progress" },
  { href: "/app/profile", label: "Profile" },
];
const GYM: NavItem = { href: "/app/gym", label: "Gym" };
const TRAINER: NavItem = { href: "/app/trainer", label: "My members" };
const GYM_ADMIN: NavItem = { href: "/app/admin", label: "Gym admin" };
const PLATFORM_ADMIN: NavItem = { href: "/app/admin", label: "Admin" };

/**
 * Navigation shown per role (blueprint §2, FR-11). Cosmetic only: the API enforces access. Members
 * and trainers belong to a gym through /app/gym; a gym admin runs theirs from "Gym admin"; a
 * platform admin manages gyms from "Admin".
 */
export function navFor(role: Role): NavItem[] {
  switch (role) {
    case "member":
      return [...BASE, GYM];
    case "trainer":
      return [...BASE, GYM, TRAINER];
    case "gym_admin":
      return [...BASE, GYM_ADMIN];
    case "platform_admin":
      return [...BASE, PLATFORM_ADMIN];
  }
}
