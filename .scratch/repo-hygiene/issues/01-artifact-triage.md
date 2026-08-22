# 01 — 根目錄 artifact 溯源 + gitignore 歸位

**What to build:** a clean `git status`. Every untracked root artifact
(checkpoints, hyperparams yaml, voice-profile backup, delivery history) is
traced to the code that writes it; each gets an ignore pattern with a comment
naming its writer — or, if something turns out to be real source data, it gets
committed deliberately instead. The floating .gitignore working-tree change is
reviewed and committed on its own.

**Blocked by:** None — can start immediately.

**Status:** resolved

- [x] Each artifact's writer identified and recorded (comment beside its
      ignore rule); nothing deleted blind
- [x] Ignore patterns land; fresh-clone-plus-run leaves `git status` clean
- [x] The pre-existing .gitignore diff reviewed and committed separately
      — annotation: the review verdict was reviewed-and-RESTORED, not
      committed. The floating diff deleted the portable-build ignore rules
      added in 985f2b6 (pre-portable content — same fingerprint as the
      overnight-revert incident), so committing it would have permanently
      dirtied `git status` against this very ticket's criterion. It was
      reverted via `git checkout`; no commit of the harmful diff exists by
      design, and the verdict is recorded here and in the triage commit.

## Comments

- Triage findings (all writers live on the unmerged voice-gate-wip-backup
  branch — main-branch code never touches these files):
  `classifier.ckpt` / `embedding_model.ckpt` / `hyperparams.yaml` /
  `label_encoder.ckpt` / `mean_var_norm_emb.ckpt` ← SpeechBrain ECAPA bundle
  dropped in CWD by speaker_verify.py's from_hparams(savedir="")
  (c5bae8d); `voice_profile.npz.bak` ← speaker_verify.save_profile backup;
  `delivery_history.jsonl` ← old delivery.py history logger (941c9b7).
  `.models/`, `build/`, `dist/`, `packaging/inputs/` keep their existing
  rules, now with writer comments.
- Floating .gitignore diff review verdict: ACCIDENTAL CLOBBER — the working
  tree held the pre-985f2b6 content (it deleted the portable-build rules).
  Same fingerprint as the overnight-revert incident. Resolution: restored
  via checkout rather than committed (committing a deletion of live rules
  would contradict this ticket's own clean-status criterion). No commit of
  the harmful diff exists by design; this comment is the record.
- Nothing was deleted from disk; every artifact stays on the machine.
