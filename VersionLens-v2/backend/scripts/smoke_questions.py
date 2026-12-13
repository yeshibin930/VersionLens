"""Real-corpus smoke probe. Prints status/version/evidence counts, no secrets.

    backend\\.venv\\Scripts\\python.exe backend\\scripts\\smoke_questions.py
"""

from __future__ import annotations

import sys
from pathlib import Path

BACKEND_DIR = Path(__file__).resolve().parents[1]
if str(BACKEND_DIR) not in sys.path:
    sys.path.insert(0, str(BACKEND_DIR))

from core.answer import answer_question  # noqa: E402
from core.config import Settings  # noqa: E402
from core.db import Store  # noqa: E402

QUESTIONS = [
    ("What is the default timeout for sqlite3.connect?", "3.11"),
    ("What is the default timeout for sqlite3.connect?", "3.12"),
    ("sqlite3 的默认超时时间是多少", "3.12"),
    ("Is distutils removed in Python 3.12?", "3.12"),
    ("distutils 在 Python 3.12 里还支持吗", None),
    ("What is the default timeout for sqlite3.connect?", None),
    ("How do I mount a network drive on Windows?", "3.12"),
    ("What new sqlite3 features were added in Python 3.12?", "3.12"),
]


def main() -> int:
    settings = Settings()
    store = Store(settings.db_path)
    for question, version in QUESTIONS:
        result = answer_question(store, settings, question=question, product="Python", version=version)
        print("=" * 80)
        print(f"Q: {question}  [version={version}]")
        print(f"status={result['status']} version={result['version']} mode={result['mode']} evidence={len(result['evidence'])}")
        print("answer:", result["answer"].replace("\n", " ")[:280])
        for conflict in result["conflicts"]:
            print(f"conflict[{conflict['type']}]:", conflict["description"][:220])
        for item in result["evidence"][:2]:
            print(f"  - {item['version']} | {item['title'][:50]} | {item['text'][:110]}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
