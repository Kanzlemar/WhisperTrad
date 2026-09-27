# Verify the packaging/verify_bundle.py "no bundled models" guard with fake
# bundle layouts (no real build needed):
#   1. a bundle whose _internal/model has a checkpoint -> must FAIL
#   2. a bundle with an empty _internal/model          -> must pass that check
#   3. a bundle with no _internal/model at all         -> must pass that check
import os
import subprocess
import sys
import tempfile

REPO = r"D:\Kevin\Git-Repo\WhisperTrad"
VERIFY = os.path.join(REPO, "packaging", "verify_bundle.py")


def run(bundle):
    p = subprocess.run([sys.executable, VERIFY, "--dist-dir", bundle],
                       capture_output=True, text=True)
    return p.returncode, p.stdout + p.stderr


def make(bundle, model_entries):
    internal = os.path.join(bundle, "_internal")
    os.makedirs(internal, exist_ok=True)
    if model_entries is not None:
        m = os.path.join(internal, "model")
        os.makedirs(m, exist_ok=True)
        for e in model_entries:
            d = os.path.join(m, e)
            os.makedirs(d, exist_ok=True)
            with open(os.path.join(d, "model.bin"), "wb") as f:
                f.write(b"x" * 16)
    return bundle


# 1. bundled checkpoint present -> must fail
with tempfile.TemporaryDirectory() as d:
    b = make(os.path.join(d, "WhisperTrad"),
             ["whisper-large-v2-cantonese", "sensevoice"])
    rc, out = run(b)
    print("=== case 1: checkpoints bundled -> rc", rc, "(expect non-zero)")
    assert rc != 0, "verify_bundle must FAIL when models are bundled"
    assert "BUNDLED MODELS" in out, out
    print("ok  -> guard fires:\n   " + "\n   ".join(
        l for l in out.splitlines() if "BUNDLED" in l))

# 2. empty _internal/model -> that check passes (other asset checks will fail
#    on the fake layout, so only look for the model verdict)
with tempfile.TemporaryDirectory() as d:
    b = make(os.path.join(d, "WhisperTrad"), [])
    rc, out = run(b)
    print("=== case 2: empty _internal/model -> model check passes")
    assert "BUNDLED MODELS" not in out, out
    assert "_internal/model empty" in out, out
    print("ok  ->", [l for l in out.splitlines() if "_internal/model" in l][0])

# 3. no _internal/model dir at all -> that check passes
with tempfile.TemporaryDirectory() as d:
    b = make(os.path.join(d, "WhisperTrad"), None)
    rc, out = run(b)
    print("=== case 3: no _internal/model -> model check passes")
    assert "BUNDLED MODELS" not in out, out
    assert "no _internal/model dir" in out, out
    print("ok  ->", [l for l in out.splitlines() if "_internal/model" in l][0])

print("\nVERIFY BUNDLE NO-MODELS GUARD: PASS")
