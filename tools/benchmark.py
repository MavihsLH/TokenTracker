"""Local synthetic timings. No provider directories or persistent user settings."""
import json
from pathlib import Path
from tempfile import TemporaryDirectory
from time import perf_counter

from exports import execute_export
from store import LocalStateStore, Repository, SelectionQuery


def measure(sessions, turns_per_session=50):
    with TemporaryDirectory() as tmp:
        root = Path(tmp)
        for session in range(sessions):
            events = []

            def emit(kind, **payload):
                events.append(json.dumps({"type": kind, "payload": payload,
                                          "timestamp": 1700000000 + len(events)}))

            emit("session_meta", id=f"synthetic-{session}")
            for i in range(turns_per_session):
                emit("event_msg", type="user_message", message=f"Synthetic prompt {session}/{i}")
                emit("token_usage_record", response_id=f"response-{session}-{i}",
                     model="gpt-6.2-sol", usage={"input_tokens": 2000, "cached_input_tokens": 500,
                                                "output_tokens": 100, "reasoning_output_tokens": 20})
            (root / f"{session}.jsonl").write_text("\n".join(events) + "\n", encoding="utf-8")

        repo = Repository({"codex": [root]}, local_state=LocalStateStore(None))
        start = perf_counter()
        repo.refresh()
        cold = perf_counter()
        repo.refresh()
        warm = perf_counter()
        selection = repo.resolve_selection(SelectionQuery())
        resolved = perf_counter()
        result = execute_export(repo, {"format": "json", "selection": {"scope_kind": "all_history"}})
        done = perf_counter()
        count = sessions * turns_per_session
        assert len(selection.turns) == len(selection.steps) == count
        assert selection.totals["processed_tokens"] == count * 2100
        print(f"{count} turns, {sessions} files: scan {cold-start:.3f}s, unchanged {warm-cold:.3f}s, "
              f"resolve {resolved-warm:.3f}s, JSON export {done-resolved:.3f}s "
              f"({len(result['bytes']):,} bytes)")


if __name__ == "__main__":
    for size in (1, 100):
        measure(size)
