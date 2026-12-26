import json
import shutil
import subprocess
from pathlib import Path

BASE_DIR = Path(__file__).resolve().parent
REPOS_DIR = BASE_DIR / "repos"
MANIFEST_PATH = BASE_DIR / "manifest.json"

CASES = [
    {
        "id": "01_pagination_off_by_one",
        "category": "off-by-one",
        "file": "paginator.py",
        "code": (
            "def paginate(items: list, page: int, page_size: int) -> list:\n"
            "    if page < 1 or page_size < 1:\n"
            "        raise ValueError('page and page_size must be >= 1')\n"
            "    start = (page - 1) * page_size\n"
            "    end = start + page_size - 1\n"
            "    return items[start:end]\n"
        ),
        "test": (
            "from paginator import paginate\n\n"
            "def test_paginate_full_page():\n"
            "    assert paginate([1, 2, 3, 4, 5], page=1, page_size=3) == [1, 2, 3]\n"
            "    assert paginate([1, 2, 3, 4, 5], page=2, page_size=3) == [4, 5]\n"
        ),
    },
    {
        "id": "02_mutable_default_tags",
        "category": "mutable-default",
        "file": "tagging.py",
        "code": (
            "def build_record(name: str, tags: list[str] = []) -> dict:\n"
            "    tags.append('default')\n"
            "    return {'name': name, 'tags': tags}\n"
        ),
        "test": (
            "from tagging import build_record\n\n"
            "def test_independent_records():\n"
            "    r1 = build_record('a')\n"
            "    r2 = build_record('b')\n"
            "    assert r1['tags'] == ['default']\n"
            "    assert r2['tags'] == ['default']\n"
        ),
    },
    {
        "id": "03_token_expiry_inverted",
        "category": "logic-boundary",
        "file": "auth.py",
        "code": (
            "def is_token_expired(now_ts: int, expires_at: int) -> bool:\n"
            "    return now_ts < expires_at\n"
        ),
        "test": (
            "from auth import is_token_expired\n\n"
            "def test_expiry_check():\n"
            "    assert is_token_expired(100, 200) is False\n"
            "    assert is_token_expired(200, 200) is True\n"
            "    assert is_token_expired(250, 200) is True\n"
        ),
    },
    {
        "id": "04_lru_eviction_order",
        "category": "data-structure",
        "file": "cache.py",
        "code": (
            "from collections import OrderedDict\n\n"
            "class LRUCache:\n"
            "    def __init__(self, capacity: int):\n"
            "        self.capacity = capacity\n"
            "        self.store = OrderedDict()\n\n"
            "    def get(self, key: str):\n"
            "        if key not in self.store:\n"
            "            return None\n"
            "        self.store.move_to_end(key)\n"
            "        return self.store[key]\n\n"
            "    def put(self, key: str, value):\n"
            "        if key in self.store:\n"
            "            self.store.move_to_end(key)\n"
            "        self.store[key] = value\n"
            "        if len(self.store) > self.capacity:\n"
            "            self.store.popitem(last=True)\n"
        ),
        "test": (
            "from cache import LRUCache\n\n"
            "def test_evicts_least_recently_used():\n"
            "    c = LRUCache(2)\n"
            "    c.put('a', 1)\n"
            "    c.put('b', 2)\n"
            "    assert c.get('a') == 1\n"
            "    c.put('c', 3)\n"
            "    assert c.get('b') is None\n"
            "    assert c.get('a') == 1\n"
            "    assert c.get('c') == 3\n"
        ),
    },
    {
        "id": "05_deep_merge_mutation",
        "category": "aliasing",
        "file": "config.py",
        "code": (
            "def deep_merge(base: dict, override: dict) -> dict:\n"
            "    result = base\n"
            "    for k, v in override.items():\n"
            "        if isinstance(v, dict) and isinstance(result.get(k), dict):\n"
            "            result[k] = deep_merge(result[k], v)\n"
            "        else:\n"
            "            result[k] = v\n"
            "    return result\n"
        ),
        "test": (
            "from config import deep_merge\n\n"
            "def test_deep_merge_does_not_mutate_base():\n"
            "    base = {'db': {'host': 'localhost', 'port': 5432}}\n"
            "    merged = deep_merge(base, {'db': {'port': 6432}})\n"
            "    assert merged['db']['port'] == 6432\n"
            "    assert base['db']['port'] == 5432\n"
        ),
    },
    {
        "id": "06_retry_backoff_exponent",
        "category": "math",
        "file": "retry.py",
        "code": (
            "def compute_backoff(attempt: int, base_sec: float = 1.0, max_sec: float = 30.0) -> float:\n"
            "    delay = base_sec * attempt\n"
            "    return min(delay, max_sec)\n"
        ),
        "test": (
            "from retry import compute_backoff\n\n"
            "def test_exponential_backoff():\n"
            "    assert compute_backoff(0, 1.0) == 1.0\n"
            "    assert compute_backoff(1, 1.0) == 2.0\n"
            "    assert compute_backoff(3, 1.0) == 8.0\n"
            "    assert compute_backoff(6, 1.0, max_sec=30.0) == 30.0\n"
        ),
    },
    {
        "id": "07_rate_limiter_window",
        "category": "time-window",
        "file": "limiter.py",
        "code": (
            "class SlidingWindowLimiter:\n"
            "    def __init__(self, limit: int, window_sec: float):\n"
            "        self.limit = limit\n"
            "        self.window_sec = window_sec\n"
            "        self.hits: list[float] = []\n\n"
            "    def allow(self, now: float) -> bool:\n"
            "        cutoff = now - self.window_sec\n"
            "        self.hits = [t for t in self.hits if t <= cutoff]\n"
            "        if len(self.hits) >= self.limit:\n"
            "            return False\n"
            "        self.hits.append(now)\n"
            "        return True\n"
        ),
        "test": (
            "from limiter import SlidingWindowLimiter\n\n"
            "def test_sliding_window_enforces_limit():\n"
            "    lim = SlidingWindowLimiter(limit=2, window_sec=10.0)\n"
            "    assert lim.allow(1.0) is True\n"
            "    assert lim.allow(2.0) is True\n"
            "    assert lim.allow(3.0) is False\n"
            "    assert lim.allow(12.0) is True\n"
        ),
    },
    {
        "id": "08_csv_quoted_commas",
        "category": "parsing",
        "file": "csv_parser.py",
        "code": (
            "def parse_row(line: str) -> list[str]:\n"
            "    return [cell.strip() for cell in line.split(',')]\n"
        ),
        "test": (
            "from csv_parser import parse_row\n\n"
            "def test_parse_quoted_comma():\n"
            "    assert parse_row('alice,\"Hyderabad, India\",42') == ['alice', 'Hyderabad, India', '42']\n"
        ),
    },
    {
        "id": "09_semver_compare",
        "category": "comparison",
        "file": "versioning.py",
        "code": (
            "def is_newer(candidate: str, current: str) -> bool:\n"
            "    return candidate > current\n"
        ),
        "test": (
            "from versioning import is_newer\n\n"
            "def test_semver_ordering():\n"
            "    assert is_newer('1.10.0', '1.2.0') is True\n"
            "    assert is_newer('1.2.0', '1.10.0') is False\n"
            "    assert is_newer('2.0.0', '1.9.9') is True\n"
        ),
    },
    {
        "id": "10_toposort_cycle",
        "category": "graph",
        "file": "scheduler.py",
        "code": (
            "from collections import deque\n\n"
            "def topo_sort(graph: dict[str, list[str]]) -> list[str]:\n"
            "    indeg = {u: 0 for u in graph}\n"
            "    for u, nbrs in graph.items():\n"
            "        for v in nbrs:\n"
            "            indeg[v] = indeg.get(v, 0) + 1\n"
            "    q = deque([u for u, d in indeg.items() if d == 0])\n"
            "    order = []\n"
            "    while q:\n"
            "        u = q.popleft()\n"
            "        order.append(u)\n"
            "        for v in graph.get(u, []):\n"
            "            indeg[v] -= 1\n"
            "            if indeg[v] == 0:\n"
            "                q.append(v)\n"
            "    return order\n"
        ),
        "test": (
            "import pytest\n"
            "from scheduler import topo_sort\n\n"
            "def test_cycle_raises_value_error():\n"
            "    with pytest.raises(ValueError):\n"
            "        topo_sort({'a': ['b'], 'b': ['a']})\n"
        ),
    },
    {
        "id": "11_url_join_slashes",
        "category": "string-handling",
        "file": "urls.py",
        "code": (
            "def join_url(base: str, path: str) -> str:\n"
            "    return base + '/' + path\n"
        ),
        "test": (
            "from urls import join_url\n\n"
            "def test_join_url_normalizes_slashes():\n"
            "    assert join_url('https://api.example.com/', '/v1/users') == 'https://api.example.com/v1/users'\n"
            "    assert join_url('https://api.example.com', 'v1/users') == 'https://api.example.com/v1/users'\n"
        ),
    },
    {
        "id": "12_slugify_hyphens",
        "category": "regex",
        "file": "slug.py",
        "code": (
            "import re\n\n"
            "def slugify(text: str) -> str:\n"
            "    return re.sub(r'[^a-z0-9]+', '-', text.lower())\n"
        ),
        "test": (
            "from slug import slugify\n\n"
            "def test_slugify_strips_edges():\n"
            "    assert slugify('  Hello, World!!  ') == 'hello-world'\n"
        ),
    },
]


def _git(repo: Path, *args: str) -> None:
    subprocess.run(["git", "-C", str(repo), *args], check=True, capture_output=True, text=True)


def main() -> None:
    if REPOS_DIR.exists():
        shutil.rmtree(REPOS_DIR)
    REPOS_DIR.mkdir(parents=True, exist_ok=True)

    manifest = []
    for case in CASES:
        repo = REPOS_DIR / case["id"]
        repo.mkdir(parents=True)
        _git(repo, "init")
        _git(repo, "config", "user.email", "bench@example.com")
        _git(repo, "config", "user.name", "Benchmark")

        test_file = f"test_{case['file']}"
        (repo / test_file).write_text(case["test"], encoding="utf-8")
        _git(repo, "add", test_file)
        _git(repo, "commit", "-m", f"Add tests for {case['id']}")

        (repo / case["file"]).write_text(case["code"], encoding="utf-8")
        _git(repo, "add", case["file"])
        _git(repo, "commit", "-m", f"Implement {case['file']}")

        proc = subprocess.run(
            ["pytest", "-q"],
            cwd=repo,
            capture_output=True,
            text=True,
            check=False,
        )
        failure_output = (proc.stdout + "\n" + proc.stderr).strip()

        manifest.append(
            {
                "id": case["id"],
                "category": case["category"],
                "repo_path": str(repo),
                "test_command": "pytest -q",
                "expected_file": case["file"],
                "issue_prompt": (
                    f"Failing test output:\n{failure_output}\n\n"
                    "Test command: pytest -q\n"
                    "Investigate the root cause, propose a minimal unified diff, and verify the fix in the sandbox."
                ),
            }
        )

    MANIFEST_PATH.write_text(json.dumps(manifest, indent=2), encoding="utf-8")
    print(f"Created {len(manifest)} benchmark repos and wrote {MANIFEST_PATH}")


if __name__ == "__main__":
    main()