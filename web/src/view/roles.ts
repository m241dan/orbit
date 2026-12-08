/** How a role is told apart at a glance: the hue of its avatar and tag, and its avatar's initial. */

/** How many role hues `orbit.css` has, `--role-1` to `--role-6`. */
export const ROLE_HUES = 6;

/** The hue, from 1 to `ROLE_HUES`, of the role `role`, by a hash of its name: the same each time. */
export function pickRoleHue(role: string): number {
  const sum = [...role].reduce((total, char) => (total * 31 + char.charCodeAt(0)) % 997, 0);
  return (sum % ROLE_HUES) + 1;
}

/** The initial of the role `role`'s avatar: its name's first letter, upper case. */
export function findRoleInitial(role: string): string {
  return role.slice(0, 1).toUpperCase();
}
