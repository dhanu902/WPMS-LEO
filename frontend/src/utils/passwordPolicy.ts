/**
 * Client-side guidance mirroring the backend password policy
 * (backend/app/security/passwords.py). The server is authoritative and
 * re-validates every password.
 */
export const PASSWORD_RULES_TEXT =
  'At least 12 characters, letters plus a number or symbol, no leading/trailing spaces, ' +
  'and not containing the username or email name.';

export function passwordProblems(password: string, username = '', email = ''): string[] {
  const problems: string[] = [];
  if (!password || !password.trim()) return ['Enter a password.'];
  if (password.length < 12) problems.push('Use at least 12 characters.');
  if (password.length > 128) problems.push('Use at most 128 characters.');
  if (password !== password.trim()) problems.push('Remove spaces at the start or end.');
  if (new Set(password).size < 4) problems.push('Use at least 4 different characters.');
  const lower = password.toLowerCase();
  if (username.length >= 3 && lower.includes(username.toLowerCase())) problems.push('Do not include the username.');
  const local = email.split('@')[0]?.toLowerCase() ?? '';
  if (local.length >= 3 && lower.includes(local)) problems.push('Do not include the email name.');
  const hasLetter = /\p{L}/u.test(password);
  const hasOther = /[^\p{L}]/u.test(password);
  if (!(hasLetter && hasOther)) problems.push('Mix letters with at least one number or symbol.');
  return problems;
}
