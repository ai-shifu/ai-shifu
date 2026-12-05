# Preserve the original label baseline

Keep the agreed baseline as an immutable historical record. An exemption belongs to one existing occurrence and expires permanently when that occurrence is fixed or removed. This prevents a contributor from spending a retired exemption on another control with the same wording or reviving it in a later pull request.

For each user-facing string the app supplies, ask one question: did this string come from the language picker? In code, the picker sets the active language and a shared wording lookup reads a key for that language.

If the lookup returns the same Chinese string for every language, the check passes. If a screen or helper supplies that same string directly, flag the hardcoded wording and point to its use. The verdict depends only on the source. A lookup on the server and a lookup in the browser follow the same rule.

Check visible controls, accessible names, toasts and dialogs. When a shared dialog forwards its caller's message, trace the message to its source. Existing catalogue checks handle key parity.

Before enabling the gate, resolve misclassified findings, move genuine product wording into the shared language catalogue and take the snapshot on a pinned target-branch commit. The intended starting count of exempt product labels is zero.

If any historical exemption is needed, it follows the same use through a demonstrable refactor. A second use of that control in another dialog is a new occurrence. An unchanged historical label produces neither a failure nor a review comment on an unrelated pull request, even when the pull request edits another part of the same file.

CI uses the trusted target branch as the reference when judging changes. An incomplete scan reports the affected file and preserves the baseline. The initial performance budget is ten seconds of added CI time on the runner, including any new setup.

Library-owned wording passes automatically. The application is responsible for the wording it supplies to a library control, including children, labels, overrides, and fallback text. Trace those values to the lookup controlled by the language picker. The origin of a component or function alone does not establish who chose a particular string. When an opaque library call takes application inputs and ownership is unclear, identify the unresolved operation. This rule needs no registration list.
