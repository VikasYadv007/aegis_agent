# Aegis 2.6 — Windows File Organizer

Aegis previews how loose files and intact folders will be organized. Review the proposed moves, edit destinations and undo a session if needed.

## Download for Windows x64

| Download | How to use it |
| --- | --- |
| [Windows installer](https://github.com/VikasYadv007/aegis_agent/releases/download/v2.6.0/Aegis-Setup-x64.msi) | Run the MSI to install Aegis for your account and add shortcuts. |
| [Portable ZIP](https://github.com/VikasYadv007/aegis_agent/releases/download/v2.6.0/Aegis-Windows-x64.zip) | Extract the entire archive and open `Aegis\Aegis.exe`. Keep `_internal` alongside it. Run `Install-Shortcuts.cmd` in the extracted folder if you want shortcuts. |
| [SHA-256 checksums](https://github.com/VikasYadv007/aegis_agent/releases/download/v2.6.0/SHA256SUMS.txt) | Compare the download with the corresponding hash using PowerShell's `Get-FileHash`. |

Both downloads include Python. The EXE and MSI are unsigned. The [release page](https://github.com/VikasYadv007/aegis_agent/releases/tag/v2.6.0) lists verification details and limitations. GitHub's source archives are for development.

## New in 2.6

**Installer**. Run Aegis-Setup-x64.msi for a per-user installation, Desktop and Start menu shortcuts, and Windows Installed apps registration. Close Aegis before upgrading. A newer MSI upgrades a previous MSI installation. Portable copies stay separate. Uninstall keeps settings, saved plans and recovery journals.

**Rules**. Analyze a folder, open Rules and enter a preset name. For statements, try extension pdf, pattern *statement* and destination Bank Statements. All conditions on one row must match. Modified dates are inclusive in YYYY-MM-DD format. Size uses KiB. Choose Add rule, select a row to inspect matches, and use Up or Down to set priority. Use Update after editing an existing rule. Save & use activates the preset for the next analysis. Reanalyze and filter by Rule matches. Exact duplicates retain their review destination. A disagreement proposes the first destination and leaves the file unchecked. Disable rules restores standard planning for the next analysis.

**Save plan and Resume plan**. Keep one preview per folder under %LOCALAPPDATA%\Aegis\plans. Resume rechecks the folder identity, inventory, rules, exclusions and destinations locally. If the inventory has changed or a destination is occupied, make a fresh preview. Resume never repeats a Gemini call. Review selections before moving. A new analysis uses current preferences.

**Preview content**. Open details on one supported file. Choose Preview content for a 16 KiB UTF-8 text sample, image thumbnail or first PDF page. Images and PDFs have a 16 MiB input limit. The separate renderer uses a 384 MiB Windows job limit and 12-second timeout. It never launches the file. It runs under your account. Treat untrusted files with care.

**Recovery**. Enable SHA-256 verification in Preferences before organizing to hash moved files, including nested files. Undo checks those hashes even after a restart. Partial restores record progress for retries. Concurrent moves and restores use an exclusive temporary lock in the working folder.

**Watch folder**. Check top-level files about every four seconds. After two stable intervals and a writer check, Aegis offers a new analysis. Monitoring skips partial downloads, reparse points and offline placeholders. Choose Files only or Files & folders to include loose downloads. Changing folders or closing Aegis stops monitoring. Nothing moves automatically.

**Accessibility**. Preferences includes a Contrast palette and Hindi workspace labels after restart. Detailed descriptions and some prompts remain English. Use Tab to navigate, Enter or Space to activate a button and Ctrl+I on a row for a native summary. Focus and selection changes send Windows accessibility notifications when supported.

## Choose the task

Choose one of three workflows in the workspace.

| Task | What moves | Destination structure |
| --- | --- | --- |
| Files only | Loose files immediately inside the selected folder | Existing Smart sessions / File type / By month / Gemini naming |
| Folders only | Eligible immediate subfolders, intact | Clear topic parent → original folder name → unchanged contents |
| Files & folders | Eligible subfolders plus related loose files | Shared topic parents for both kinds of item |

A combined run in Downloads could produce this layout.

```text
Resumes/
  Resumes January 2024/
    [original contents]
  CV March 2025/
    [original contents]
  Vikas Resume.pdf             # combined mode only
Company Applications/
  Google Job Application/
Software/
  Software November/
```

Folder modes use offline topic rules: Resumes, Company Applications, Software, Projects, Learning Materials, Financial Documents, Photos and Images, Videos, and Audio. Loose files without a topic match use readable type categories. Existing recognized category folders remain in place on future runs. Custom parent names used in folder tasks are remembered in `.aegis-categories.json`, so they are not nested again. Keep that hidden file with the working folder.

Names are checked for whole keywords, including accented résumé/CV and dated folder names. When the folder name is inconclusive, up to 200 nested entry names provide classification evidence. Topic classification uses names only. Duplicate detection reads candidate files locally. Mixed/unclear folders are **excluded by default** under a proposed `Review - Unclassified` parent. Double-click a row, enter a parent folder name in Item details and click **Apply destination** to include it. You can always override a suggested category before execution.

Original subfolder names are retained, so months, years, and company names remain visible. Aegis does not flatten contents or merge same-named folders. Conflicts are left untouched. It only selects the immediate children of your working folder; to group folders elsewhere, choose their parent directory separately.

## Preview and recovery safeguards

- The selected address, task, grouping and status stay visible when settings are hidden. A repeated scan can confirm that previously moved items are still present when there is nothing left to organize.
- The preview and confirmation count included items on other pages or hidden by filters. Selecting the same task or folder again keeps your edits.
- Item details shows the proposed path as you type. Conflicts, changed sources and interrupted runs have clearer results.
- Combined mode checks the final topic destination before including files. Custom categories keep distinct Unicode names.
- Recovery validates the journal before restoring items. CSV export protects planned items and writes the new report completely before replacing an existing report.

## Everyday workflow

1. Choose a working folder and select Files only, Folders only, or Files & folders.
2. For Files only, choose an organizing mode. Folder tasks use topic categories. Click **Analyze folder**. Nothing moves during analysis.
3. Search or filter the preview. Select files to inspect their reasons and edit destinations. Ctrl-click / Shift-click selects several rows. Use the **Use** column or Space to include/exclude selected files. Include/exclude page affects only the displayed page.
4. **Organize N items** applies all included items after confirmation, including those outside the current filter and page. Existing destination files are never overwritten. The result stays visible and can be exported.
5. Use **Undo latest** or **Recovery** to restore a session. Restore newer sessions first when they involve the same files. Resolve conflicts and retry the retained session if necessary.

Small windows automatically hide the right settings panel. Use **Show settings** to change the task. **Preferences** offers Ocean, Emerald, Violet and Amber palettes with Light, Dark or System appearance. Double-click or press Enter for item details. The preview shows 250 rows per page. Highlighting selects rows for editing. The inclusion column controls what moves. CSV export includes the complete plan.

| Shortcut | Action |
| --- | --- |
| Ctrl+S / Ctrl+R | Save or resume the selected folder's preview |
| Ctrl+L / Alt+1 | Rules or Workspace |
| Ctrl+I | Read selected item details |
| Ctrl+O | Choose folder |
| F5 | Analyze or refresh |
| Ctrl+F | Search |
| Ctrl+Shift+F | Show or hide settings |
| Ctrl+A in preview | Select the displayed page |
| Space in preview | Toggle inclusion |
| Ctrl+Enter | Review the move confirmation |
| Escape | Request cancellation of active work |

Cancellation stops at the next safe point. Completed moves remain available for recovery.

## Modes and privacy

**Smart sessions** uses timestamps, filename keywords, and website origins when present in Windows download metadata. Sessions are limited to an hour and 100 files. Name suggestions marked “Review name” deserve your attention; they are heuristic suggestions, not statistically calibrated confidence scores.

**File type** groups into Documents, Images, Spreadsheets, Presentations, Video, Audio, Archives, Installers, Code, or Other files. **By month** uses modification time, not creation time.

**Gemini assisted** requires an API key entered in Preferences for the current session. After confirmation, Gemini receives filenames and website hostnames for naming. Document and image contents stay local. Each naming request has a 20-second timeout and one attempt, with offline fallback on failure. Model availability and API charges depend on your Google account. `AEGIS_GEMINI_MODEL` overrides the default model. Live Gemini network requests were not exercised in verification.

Duplicate detection uses file size to narrow candidates, followed by streamed SHA-256 hashing. Duplicates are moved to a review folder, never deleted. Disable this check in Preferences for faster scans of very large files. Exclusions are saved for the next analysis. Partial downloads, symlinks, app state files, and the running executable are excluded automatically.

## Folder safety

Before moving a folder, Aegis inventories its nested relative paths, types, sizes, modification times, and file identities. It checks that manifest again immediately before moving and before undo. Nested edits/additions/removals cause the folder to stay untouched, with recovery retained for review. These are metadata signatures, not hashes of every document's contents; deliberate changes preserving metadata are not detected.

Folders containing symlinks, junctions, cloud reparse points, unsupported entries, inaccessible contents, or more than 100,000 entries are left untouched with a warning. The application and settings folders are protected. Directory inspection supports cancellation. Large folders take longer because the complete safety inventory is checked, even though only a bounded name sample is used for categorization.

## Recovery and data

Windows same-volume rename preserves existing file metadata without copy/delete overhead. Before every rename, a recovery intent is flushed to `.aegis-undo.jsonl` inside the selected folder. New sessions archive the preceding journal under `.aegis-history`. Keep these files with the organized directory. Recovery refuses occupied original locations and files whose size, modification time, or identity changed. These checks do not detect deliberate modifications that preserve those values and are not a substitute for backups.

Settings, recent folders, activity, and rotating logs are stored in `%LOCALAPPDATA%\Aegis`. Project-local legacy API keys are not migrated or bundled. Both `agent-1.py` and `agent-2.py` launch the maintained application. Legacy Agent 1 undo logs require the original legacy tool.

## Source and rebuild

Use 64-bit Python 3.14 on Windows. Run the following from the project directory.

```powershell
powershell -NoProfile -ExecutionPolicy Bypass -File .\build.ps1
```

The build installs pinned dependencies, runs the tests, packages the executable and exercises the Windows app with disposable files. It verifies every portable ZIP entry against the tested build and writes a SHA-256 checksum next to the archive under `dist\v2.6`. Keep personal files out of this generated directory. Run the source app with `.\.venv\Scripts\python.exe main.py`.

The launcher is `main.py`. The interface and worker coordination live in `aegis_app.py`. File and folder planning use `aegis_analysis.py` and `aegis_folders.py`. Move and recovery logic lives in `aegis_core.py`, with CSV handling in `aegis_report.py`. Checks live in `tests/`, `aegis_smoke.py` and `package_release.py`.

See `LOGIC_REVIEW.md` for the review, limitations and possible future improvements.

The build uses a checksum-pinned WiX 3.14.1 download to create a per-user MSI, extracts its payload and checks each file against the distribution. SHA256SUMS.txt covers the installer, ZIP and application. To sign both binaries, pass -SigningThumbprint and -TimestampServer to build.ps1 with a valid current-user code-signing certificate and HTTPS timestamp service. No keys are stored in the project.
