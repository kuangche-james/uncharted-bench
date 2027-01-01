"""Rerun a saved notebook on this machine, compare it with its saved outputs, then test pgvector.

Run it through rocky/compose.yaml. Exit status: 0 everything passed, 1 something did not.
It names the cells that differ but prints no calculated value, so its output can be published.
"""

import copy
import math
import platform
import re
import sys
import tempfile
from importlib.metadata import version
from pathlib import Path

import nbformat
import numpy as np
import psycopg
from nbclient import NotebookClient

TOLERANCE = 1e-8  # currency units, the limit notebook 01 uses
# These lines name the machine, the time or a file, so they differ on every run.
RUN_DETAILS = re.compile(r"'(python|platform|colab|run_at_utc)':|^Saved ")
NUMBER = re.compile(r"[-+]?\d+\.\d+")


def printed(cell):
    text = "".join(o.get("text") or o.get("data", {}).get("text/plain", "") for o in cell.get("outputs", []))
    return [line for line in text.splitlines() if line.strip() and not RUN_DETAILS.search(line)]


def same(saved, new):
    """Words, statuses and whole numbers must match exactly. Decimals may differ by the tolerance."""
    a, b = saved.split(), new.split()
    return len(a) == len(b) and all(
        x == y or (NUMBER.fullmatch(x) and NUMBER.fullmatch(y)
                   and math.isclose(float(x), float(y), rel_tol=0, abs_tol=TOLERANCE * 1.001))
        for x, y in zip(a, b))


def compare(saved_cells, new_cells):
    """Return the numbers of the cells whose outputs differ, and how many lines were compared."""
    different, lines = [], 0
    for number, (saved, new) in enumerate(zip(saved_cells, new_cells, strict=True), 1):
        a, b = printed(saved), printed(new)
        lines += len(a)
        if len(a) != len(b) or not all(map(same, a, b)):
            different.append(number)
    return different, lines


def check_notebook(path):
    started = 0

    def count(**_):
        nonlocal started
        started += 1

    try:
        notebook = nbformat.read(path, as_version=4)
        notebook.cells = [c for c in notebook.cells if c.cell_type == "code" and not c.source.startswith("%pip")]
        saved = copy.deepcopy(notebook.cells)
        with tempfile.TemporaryDirectory() as folder:
            NotebookClient(notebook, timeout=300, kernel_name="python3", on_cell_start=count,
                           resources={"metadata": {"path": folder}}).execute()
    except Exception as error:  # the message can hold the private cell and its values, so name only the type
        print(f"Notebook: stopped at cell {started} with {type(error).__name__}. Run the notebook itself for details.")
        return False

    different, lines = compare(saved, notebook.cells)
    print(f"Notebook: {lines} saved lines compared, cells that differ: {different or 'none'}")
    identical = [printed(c) for c in saved] == [printed(c) for c in notebook.cells]
    print(f"Notebook: outputs are {'identical' if identical else 'not identical'} as printed")

    # A comparison that cannot fail proves nothing, so change one saved status.
    wrong = copy.deepcopy(saved)
    for cell in wrong:
        for output in cell.get("outputs", []):
            if "VALUED" in output.get("text", ""):
                output["text"] = output["text"].replace("VALUED", "WITHHELD", 1)
    caught = bool(compare(wrong, notebook.cells)[0])
    print(f"Notebook: a changed status is {'caught' if caught else 'MISSED'}")
    return lines > 0 and not different and caught


def literal(vector):
    return "[" + ",".join(repr(float(x)) for x in vector) + "]"


def check_pgvector(size=1024):
    """Write three made-up vectors, then read them back and search them over a new connection."""
    vectors = np.random.default_rng(26).normal(size=(3, size)).astype(np.float32)
    question = vectors[1] + 0.01
    similarity = vectors @ question / np.linalg.norm(vectors, axis=1)
    expected = [int(i) for i in np.argsort(-similarity)]

    with psycopg.connect("host=db user=postgres") as db:
        db.execute("CREATE EXTENSION IF NOT EXISTS vector")
        db.execute("DROP TABLE IF EXISTS round_trip")
        db.execute(f"CREATE TABLE round_trip (id int PRIMARY KEY, embedding vector({size}))")
        for i, vector in enumerate(vectors):
            db.execute("INSERT INTO round_trip VALUES (%s, %s::vector)", (i, literal(vector)))

    with psycopg.connect("host=db user=postgres", autocommit=True) as db:
        server, extension = db.execute("SELECT current_setting('server_version'), extversion FROM pg_extension WHERE extname = 'vector'").fetchone()
        rows = db.execute("SELECT embedding::real[] FROM round_trip ORDER BY id").fetchall()
        order = [r[0] for r in db.execute("SELECT id FROM round_trip ORDER BY embedding <=> %s::vector", (literal(question),))]
        try:
            db.execute("INSERT INTO round_trip VALUES (9, '[1,2,3]')")
            rejected = False
        except psycopg.errors.DataException:
            rejected = True

    unchanged = np.array_equal(np.array([r[0] for r in rows], dtype=np.float32), vectors)
    print(f"pgvector: PostgreSQL {server}, pgvector {extension}, {size} numbers per vector")
    print(f"pgvector: vectors read back {'unchanged' if unchanged else 'CHANGED'}")
    print(f"pgvector: search order is {'right' if order == expected else 'WRONG'}")
    print(f"pgvector: a vector of the wrong length is {'rejected' if rejected else 'ACCEPTED'}")
    return unchanged and order == expected and rejected


def main():
    release = platform.freedesktop_os_release()
    print(f"Environment: {release['PRETTY_NAME']}, {platform.machine()}, {' '.join(platform.libc_ver())}, "
          f"Python {platform.python_version()}, QuantLib {version('quantlib')}")
    right_machine = release["ID"] == "rocky" and release["VERSION_ID"].startswith("10") and sys.version_info[:2] == (3, 14)
    results = {"environment": right_machine, "notebook": check_notebook(Path("/input/notebook.ipynb")), "pgvector": check_pgvector()}
    for name, passed in results.items():
        print(f"{'PASS' if passed else 'FAIL'}  {name}")
    return 0 if all(results.values()) else 1


if __name__ == "__main__":
    sys.exit(main())
