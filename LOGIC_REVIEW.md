# Aegis 2.6 — logic review and improvement roadmap

## Changes implemented in this review

| Finding | Fix |
| --- | --- |
| A run that skipped every item during verification could displace the latest undo record | Start a journal only after a move passes verification. Stop subsequent moves if a journal append fails. |
| An unrelated file or damaged record could be processed as recovery data | Restrict journal locations and validate records, path relationships, item types and signatures before restoring anything. |
| A loose file could remain excluded after mixed mode reassigned it to a valid topic | Recalculate conflicts and inclusion using the final destination. |
| Non-Latin custom categories could hide unrelated folders | Match saved names by case-folded text and validate the category list before planning. |
| A filtered view could hide included items | Count off-page moves in the action bar and confirmation. Show actual moves and items left in place after execution. |
| The selected task and destination could be unclear | Keep the mode visible in compact view, show a live path while editing and preserve edits when the current option is selected again. |
| Download metadata could include credentials or a port | Use the hostname from supported web URLs only. |
| A report could replace an item in the plan or leave a partial CSV | Prevent writes to planned items and replace reports atomically. |
| A distribution could contain a stale or incomplete file | Compare the ZIP inventory and each file hash to the tested Windows build. |

## Existing safeguards

| Previous issue | Change |
| --- | --- |
| Disconnected screens obscured the workflow | Unified folder → preview → result workspace, with separate Recovery and Preferences |
| Users could not omit selected files | Per-file and bulk include/exclude; only included eligible rows execute |
| Destination collisions appeared only when moving | Preflight conflicts shown and excluded from the move count; execution rechecks |
| Manual corrections applied to one file at a time | Multi-selection and bulk destination assignment |
| Heuristic percentages looked more precise than the evidence | Plain Ready / Review name / Conflict labels and an explicit reason |
| Closely spaced downloads could join a session indefinitely | One-hour / 100-file session caps and distinct names for repeated sessions |
| Only one classification style | Session, extension category, and modification-month strategies |
| Background tasks had no cancellation | Cooperative cancellation within hashes and between file operations, with recovery kept |
| Large previews could overwhelm the UI | Bounded pages, debounced search, streaming hashes, and coalesced progress |
| Results disappeared after a run | Retained statuses and safe CSV export, including reasons for skipped files |
| Earlier recovery journals were inaccessible | Recovery screen lists current and archived sessions |
| Empty/excluded executions could replace a recovery journal | No-op operations leave recovery intact |
| UI scaling could make the window taller than the display | Initial geometry accounts for Windows scaling |
| UI and file intelligence were coupled | Separate UI, read-only analysis, and persistence/move modules |

## Roadmap implementation in 2.6

| Area | Implementation and boundaries |
| --- | --- |
| Custom rules | Ordered saved presets, condition validation, match samples, a filter for rule results and explicit review of conflicting destinations. |
| Content preview | Opt-in, bounded text, image and first-page PDF rendering in a time- and memory-limited process. |
| Recovery | Optional SHA-256 for loose files and folder contents, journal progress markers, retry support and an exclusive Windows folder lock. |
| Distribution | Per-user MSI with Windows uninstall registration, upgrades, downgrade checks and verified payload extraction. The build can sign the EXE and MSI with an owner certificate. This build is unsigned. |
| Resumable plans | One snapshot per folder. Resume compares the folder identity, inventory, nested metadata, duplicate state and occupied destinations. Only a confirmed preview moves items. |
| Monitoring | Session-only polling, two stable intervals, writer exclusion and notification. |
| Accessibility | Tab stops, keyboard actions, Contrast palette, native summary dialog, UI Automation notifications and optional Hindi navigation and workspace labels. |

## Deliberate limits and remaining risks

- The task selects immediate child files/folders only. Folder contents are recursively inventoried for safety, but are never rearranged. Links/junctions and oversized/inaccessible trees are skipped. Folder topic suggestions use names, not document understanding; ambiguous entries remain excluded for manual review.
- Name/type/time grouping cannot reliably infer document meaning; review remains essential. Gemini only sees names and origins.
- Hashing same-size large files can be slow. Cancellation is checked between blocks, but a blocked filesystem read or network share can still delay it.
- Recovery is identity-based, not a backup. Hard power loss, disk failure, externally edited journals, or changing directory junctions can still require manual recovery. Filesystem path checks are not a security boundary against a concurrent malicious local process.
- Archived sessions are listed newest first; restore newer sessions first if the same files were organized repeatedly. The interface displays up to 100 recovery sessions and 30 recent activity records per folder.
- Cancellation can leave an empty journal/folder if it arrives just before a rename. This is harmless; completed moves retain their recovery paths.
- Moves and restores require exclusive access to a temporary lock file. Shared-drive semantics and simultaneous changes by other applications still require care.
- Live Gemini requests, actual MSI installation and upgrades, other Windows versions, ARM64, assistive-technology speech output and very large network folders were not verified here. The MSI targets x64 only.

## Verification for this release

Run `build.ps1` to run the regression tests and the packaged workflow checks. The workflow uses disposable files, including nested folders and Unicode names. It exercises compact and wide windows, themes, filtering, confirmation, editing, results, CSV export, a 601-row preview and real Windows moves and undo in all three tasks. It initializes the optional Gemini client offline. No API key or live request is required.

A recovery record is written before a rename. A failed rename can leave a harmless intent in that session. Recovery checks whether the original is already present. If the newest session contains only failed attempts, the preceding session is available in Recovery. Keep backups of important files.
