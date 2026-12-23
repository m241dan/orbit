/** Must match the role hues `orbit.css` has, `--role-1` to `--role-6`. */
export const ROLE_HUES = 6;

export function pickRoleHue(role: string): number {
  const sum = [...role].reduce((total, char) => (total * 31 + char.charCodeAt(0)) % 997, 0);
  return (sum % ROLE_HUES) + 1;
}

export function findRoleInitial(role: string): string {
  return role.slice(0, 1).toUpperCase();
}
