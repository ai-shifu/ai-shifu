// Keep this aligned with FEEDBACK_MAX_LENGTH in the feedback persistence model.
export const PRODUCT_FEEDBACK_MAX_LENGTH = 300;

export function isProductFeedbackTooLong(feedback: string): boolean {
  // JavaScript string.length counts UTF-16 units. Storage counts code points.
  return Array.from(feedback).length > PRODUCT_FEEDBACK_MAX_LENGTH;
}
