import { isValidEmail } from '@/lib/validators';
import type { UserInfo } from '@/types';

// A numeric account identifier can also appear in the mobile field. Match
// the SMS provider's normalized contact format before offering delivery.
export function passwordContacts(user: UserInfo | null) {
  const phone =
    typeof user?.mobile === 'string'
      ? user.mobile.trim().replace(/^\+86\s*/, '')
      : '';
  const email = typeof user?.email === 'string' ? user.email.trim() : '';
  return {
    phone: /^1\d{10}$/.test(phone) ? phone : '',
    email: email.length <= 320 && isValidEmail(email) ? email : '',
  };
}

// An image challenge is a normal response, but no SMS has been sent yet.
export function requiresSmsCaptcha(response: unknown): boolean {
  return (
    typeof response === 'object' &&
    response !== null &&
    'captcha_required' in response &&
    response.captcha_required === true
  );
}
