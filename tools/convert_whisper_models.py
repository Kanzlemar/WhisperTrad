# convert_whisper_models.py — one-time conversion of HF whisper fine-tunes to
# CTranslate2 checkpoints stored in the repo-local `.models/` directory.
#
# Run under Python 3.10 (the interpreter WhisperTrad uses), e.g.:
#   <py310> tools/convert_whisper_models.py whisper-small-cantonese
#
# Requires `transformers` (the ctranslate2 WhisperConverter loads HF weights
# through it). ctranslate2 and huggingface_hub come with faster-whisper.
import argparse
import os
import sys

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
import model_resolution  # noqa: E402
import settings  # noqa: E402

CONVERT = {
    "whisper-small-cantonese": "alvanlii/whisper-small-cantonese",
    "whisper-large-v2-cantonese": "simonl0909/whisper-large-v2-cantonese",
    "whisper-large-v3": "openai/whisper-large-v3",
}


def main():
    parser = argparse.ArgumentParser(
        description="Download a Hugging Face whisper fine-tune and convert it "
                    "to a local CTranslate2 checkpoint for WhisperTrad presets.")
    parser.add_argument("preset", nargs="?", default=None,
                        help="one of: " + ", ".join(sorted(CONVERT)))
    parser.add_argument("--force", action="store_true",
                        help="re-convert even if the target dir already exists")
    parser.add_argument("--quantize", choices=["int8", "int8_float16", "int8_float32", "none"],
                        default="none",
                        help="CTranslate2 quantization (default: none = full precision)")
    args = parser.parse_args()

    if not args.preset or args.preset not in CONVERT:
        print("Usage: convert_whisper_models.py <{}> [--force]".format(
            " | ".join(sorted(CONVERT))))
        return 2

    repo = CONVERT[args.preset]
    out = model_resolution.PRESETS[args.preset]["source"]
    done = os.path.join(out, "model.bin")
    if os.path.isfile(done) and not args.force:
        print("already converted: %s (use --force to redo)" % done)
        return 0

    try:
        from huggingface_hub import snapshot_download
    except ImportError:
        print("huggingface_hub not found — it ships with faster-whisper; "
              "install with: pip install huggingface_hub")
        return 1

    print("downloading %s into the HF cache ..." % repo)
    src = snapshot_download(repo_id=repo)

    try:
        import transformers  # noqa: F401
    except ImportError:
        print("the converter needs transformers to read HF weights: "
              "pip install transformers")
        return 1
    try:
        from ctranslate2.converters import TransformersConverter
    except ImportError:
        print("ctranslate2 not found — it ships with faster-whisper; "
              "install with: pip install ctranslate2")
        return 1

    os.makedirs(out, exist_ok=True)
    print("converting %s -> %s ..." % (src, out))
    copy_files = [f for f in ("preprocessor_config.json", "generation_config.json")
                  if os.path.isfile(os.path.join(src, f))]
    TransformersConverter(
        src,
        low_cpu_mem_usage=True,
        copy_files=copy_files or None,
    ).convert(out, force=True, quantization=None if args.quantize == "none" else args.quantize)
    print("done:", out)
    return 0


if __name__ == "__main__":
    sys.exit(main())