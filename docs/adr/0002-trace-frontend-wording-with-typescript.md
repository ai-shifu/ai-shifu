# Trace frontend wording with a syntax-aware parser

Use TypeScript and its compiler API for the checker prototype. It can resolve an imported helper through a renamed export, while the handwritten scanner can mistake a quote inside a regular expression for the start of a string and silently skip later JSX. Keep the rewrite in development tooling: the checker, its tests, its CI and hook commands, and the associated instructions. The checker reads the existing application's source. Fixing a confirmed localization defect in that source is a separate rollout task.

Pin the checker's `typescript` dependency to exactly `5.8.3`, the compiler version already resolved in the frontend lockfile and used for the import-resolution experiment. Keep the checker's manifest and npm-generated lockfile together so local and CI runs can install the same compiler independently of the frontend. Upgrade the pin deliberately with the checker's regression tests.

Start from places that present wording to the user and follow the expressions that supply it, including constants, imports, and helper return values. A helper-only change can introduce a finding in an unchanged component. Report the place the user encounters the wording and the expression responsible for it. Adding another forwarding helper preserves the verdict.

Trace product-authored wording up to the lookup controlled by the language picker. Its catalogue values are outside the scan. Identified user-authored content and provider-owned wording are separate origins. An unresolved expression records a limit of the analysis and is insufficient evidence of hardcoding. For a new or changed use with an unsupported operation, identify that operation and trace any evidence of application-supplied wording. Running out of time or failing to read a source file is an incomplete check.

Measure the complete gate on the CI runner, including setup and cross-file analysis, against the agreed ten-second budget for added CI time.
