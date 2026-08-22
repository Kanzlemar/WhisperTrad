# 02 ??.scratch checkbox ? + 蝝啁?摨?commit ???

**What to build:** a tracker that tells the truth. Every resolved issue under
`.scratch` gets its acceptance boxes ticked (or annotated why they don't
apply) so prose and checkboxes agree; Status lines are consistent throughout.
The small-commits convention ??commit small and often, never leave
multi-file working-tree drift overnight, per the silent-revert incident ??is
written into the agent docs.

**Blocked by:** None ??can start immediately (independent of 01).

**Status:** resolved

- [x] No resolved `.scratch` issue has unticked boxes without an annotation;
      Status lines consistent
- [x] The small-commits convention recorded in the agent docs, referencing
      the overnight-revert incident
- [x] Sweep committed with the incident noted in the message

## Comments

- Sweep: 31 issue files updated — every remaining acceptance box ticked
  after verification against the code (grep-checked seams: paths two-root,
  atomic save fsync/replace, no Popen anywhere, hotkey_chord delegation from
  decision module + GUI, autostart switch wiring, backend_label single
  owner, session purity, bundled model routing); `done` statuses normalized
  to `resolved`. After the post-sweep code review, three boxes carry
  annotations where shipped reality differs from the literal wording:
  single-instance #02 (manual two-launch check still owed), build-fingerprint
  #01 (real packaging run still owed — code-complete, not field-proven),
  portable-exe #06 (HF id remains a dev-only fallback; frozen raises) and
  settings-gui #01 (converter-path selector deliberately dropped in the
  Fluent GUI; in-window InfoBar instead of tray balloon).
- AGENTS.md gained the Process section: commit small and often, never leave
  multi-file working-tree drift uncommitted overnight, war story included.
- This commit is the sweep commit — see its message for the incident note.
