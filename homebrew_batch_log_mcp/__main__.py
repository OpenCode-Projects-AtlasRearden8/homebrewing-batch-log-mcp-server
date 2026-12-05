"""Allow ``python -m homebrew_batch_log_mcp``."""

from .server import main

if __name__ == "__main__":
    raise SystemExit(main())
