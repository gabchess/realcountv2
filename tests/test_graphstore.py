"""Graph store port: Relate and Neo4j adapters, GDS runner, graph.json export and CLI."""

from __future__ import annotations

from dataclasses import replace
import importlib.util
import json
import os
from pathlib import Path
import subprocess
import sys
import unittest
from unittest import mock

from realcount.export import LeakError, assert_public
from realcount.graphstore import GraphStore, GraphStoreError
from realcount.graphstore import analysis as offline
from realcount.graphstore import cli, export, gds, neo4j_adapter
from realcount.graphstore.neo4j_adapter import Neo4jStore
from realcount.graphstore.protocol import Account, Edge, Feature, GraphSnapshot, Ring
from realcount.graphstore.relate_adapter import RelateStore

ROOT = Path(__file__).resolve().parents[1]
DEMO = ROOT / "data" / "realcount-demo.rl"
LIVE_URI = os.environ.get("NEO4J_TEST_URI")


# ---------------------------------------------------------------- fake driver

class FakeResult:
    def __init__(self, rows):
        self._rows = rows

    def __iter__(self):
        return iter(self._rows)


class FakeRecord(dict):
    def data(self):
        return dict(self)


class FakeTx:
    def __init__(self, driver):
        self.driver = driver

    def run(self, cypher, params=None):
        self.driver.calls.append((cypher, dict(params or {})))
        handler = self.driver.handler
        rows = handler(cypher, dict(params or {})) if handler else []
        return FakeResult([FakeRecord(r) for r in rows])


class FakeSession:
    def __init__(self, driver):
        self.driver = driver

    def __enter__(self):
        self.driver.sessions_opened += 1
        return self

    def __exit__(self, *exc):
        self.driver.sessions_closed += 1

    def execute_read(self, fn, *args):
        return fn(FakeTx(self.driver), *args)

    def execute_write(self, fn, *args):
        return fn(FakeTx(self.driver), *args)

    def run(self, *a, **k):  # unmanaged queries are not allowed
        raise AssertionError("use execute_read or execute_write")


class FakeDriver:
    def __init__(self, handler=None):
        self.handler = handler
        self.calls = []
        self.modes = []
        self.sessions_opened = 0
        self.sessions_closed = 0
        self.closed = 0
        self.session_kwargs = []

    def session(self, **kwargs):
        self.session_kwargs.append(kwargs)
        session = FakeSession(self)
        original_read, original_write = session.execute_read, session.execute_write

        def read(fn, *a):
            self.modes.append("read")
            return original_read(fn, *a)

        def write(fn, *a):
            self.modes.append("write")
            return original_write(fn, *a)

        session.execute_read, session.execute_write = read, write
        return session

    def close(self):
        self.closed += 1


def tiny_snapshot(**changes) -> GraphSnapshot:
    accounts = (
        Account("synthetic-0001", tier="ring", ring="ring-a"),
        Account("synthetic-0002", tier="ring", ring="ring-a"),
        Account("synthetic-0003", tier="protected", engaged=True, protected_by=("engaged",)),
        Account("synthetic-0004", tier="dormant", mutual=True),
    )
    snap = GraphSnapshot(
        engine="Relate", engine_version="1.4.0", origin="data/realcount-demo.rl@sha256:" + "ab" * 32,
        owner_id="synthetic-me", accounts=accounts,
        features=(Feature("Avatar", "av-1"), Feature("Cohort", "2026-01-05")),
        rings=(Ring("ring-a", 2, 1),), posts=("synthetic-post-1",),
        feature_edges=(Edge("synthetic-0001", "Avatar:av-1", "HAS_AVATAR"),
                       Edge("synthetic-0002", "Avatar:av-1", "HAS_AVATAR"),
                       Edge("synthetic-0001", "Cohort:2026-01-05", "CREATED_IN")),
        looks_like=(Edge("synthetic-0001", "synthetic-0002", "LOOKS_LIKE", 2),),
        memberships=(Edge("synthetic-0001", "ring-a", "MEMBER_OF"),
                     Edge("synthetic-0002", "ring-a", "MEMBER_OF")),
        follows=(Edge("synthetic-0001", "synthetic-me", "FOLLOWS"),
                 Edge("synthetic-me", "synthetic-0004", "FOLLOWS")),
        engaged=(Edge("synthetic-0003", "synthetic-post-1", "ENGAGED"),),
    )
    return replace(snap, **changes) if changes else snap


# ---------------------------------------------------------------- protocol

class ProtocolTests(unittest.TestCase):
    def test_relate_store_satisfies_protocol(self):
        with RelateStore(DEMO) as store:
            self.assertIsInstance(store, GraphStore)
            self.assertEqual(store.engine, "Relate")

    def test_neo4j_store_satisfies_protocol(self):
        store = Neo4jStore(driver=FakeDriver())
        self.assertIsInstance(store, GraphStore)
        self.assertEqual(store.engine, "Neo4j")

    def test_relate_snapshot_matches_the_bundled_store(self):
        with RelateStore(DEMO) as store:
            snap = store.snapshot()
            clusters = {c.id: c.members for c in store.clusters()}
        self.assertEqual(len(snap.accounts), 2000)
        self.assertEqual(len(snap.looks_like), 1185)
        self.assertEqual(sorted(r.size for r in snap.rings), [15, 25, 40])
        self.assertEqual(snap.owner_id, "synthetic-me")
        self.assertTrue(snap.origin.startswith("data/realcount-demo.rl@sha256:50eb8d7f"))
        self.assertEqual(clusters, {"engaged_core": 60, "dormant_60": 300,
                                    "likely_bot_ring": 80, "protected_mutual": 100})
        # FOLLOWS only ever touches the owner.
        self.assertTrue(all("synthetic-me" in (e.source, e.target) for e in snap.follows))

    def test_relate_store_is_read_only_and_closes_once(self):
        store = RelateStore(DEMO)
        store.close()
        store.close()
        with self.assertRaises(GraphStoreError):
            store.read("MATCH (a:Account) RETURN count(a) AS n")

    def test_relate_missing_store(self):
        with self.assertRaises(GraphStoreError):
            RelateStore(ROOT / "data" / "does-not-exist.rl")


# ---------------------------------------------------------------- neo4j adapter

class Neo4jAdapterTests(unittest.TestCase):
    def test_reads_use_execute_read_and_writes_use_execute_write(self):
        driver = FakeDriver(lambda q, p: [{"n": 1}])
        store = Neo4jStore(driver=driver)
        self.assertEqual(store.read("MATCH (a:Account) RETURN count(a) AS n"), [{"n": 1}])
        store.write("MERGE (m:Me {id: $owner_id})", owner_id="synthetic-me")
        self.assertEqual(driver.modes, ["read", "write"])
        self.assertEqual(driver.sessions_opened, driver.sessions_closed)
        self.assertEqual(driver.calls[1], ("MERGE (m:Me {id: $owner_id})", {"owner_id": "synthetic-me"}))

    def test_named_constraints_cover_accounts_and_feature_nodes(self):
        driver = FakeDriver()
        Neo4jStore(driver=driver).ensure_schema()
        statements = [q for q, _ in driver.calls]
        self.assertIn("CREATE CONSTRAINT account_id IF NOT EXISTS FOR (a:Account) REQUIRE a.id IS UNIQUE",
                      statements)
        for label in ("Avatar", "Cohort", "FollowWave", "Pattern", "Template", "Ring", "Me"):
            self.assertTrue(any(f"FOR (n:{label})" in s or f"(m:{label})" in s or f"(r:{label})" in s
                                for s in statements), label)
        for s in statements:
            self.assertRegex(s, r"^CREATE (CONSTRAINT|INDEX) [a-z_]+ IF NOT EXISTS ")

    def test_ingest_is_parameterized_and_uses_merge(self):
        driver = FakeDriver()
        counts = Neo4jStore(driver=driver).ingest(tiny_snapshot())
        self.assertEqual(counts["accounts"], 4)
        writes = [(q, p) for q, p in driver.calls]
        for query, params in writes:
            self.assertNotIn("synthetic-000", query)
            self.assertNotIn("ring-a", query)
            self.assertNotIn("av-1", query)
            if "UNWIND" in query:
                self.assertIn("rows", params)
            if query.lstrip().startswith(("MERGE", "UNWIND")):
                self.assertIn("MERGE", query)
                self.assertNotIn("CREATE (", query)
        account_rows = [p["rows"] for q, p in writes if "MERGE (a:Account" in q][0]
        self.assertEqual(account_rows[0]["id"], "synthetic-0001")
        looks = [p["rows"] for q, p in writes if "LOOKS_LIKE" in q][0]
        self.assertEqual(looks, [{"source": "synthetic-0001", "target": "synthetic-0002",
                                  "family_count": 2}])
        mutual = [p["rows"] for q, p in writes if "MATCH (m:Me {id: row.source})" in q][0]
        self.assertEqual(mutual[0], {"source": "synthetic-me", "target": "synthetic-0004",
                                     "family_count": None})

    def test_ingest_refuses_non_synthetic_ids(self):
        driver = FakeDriver()
        snap = tiny_snapshot(accounts=(Account("acct-real-1"),))
        with self.assertRaises(GraphStoreError):
            Neo4jStore(driver=driver).ingest(snap)
        self.assertEqual(driver.calls, [])

    def test_ingest_clears_previous_graph_by_default(self):
        driver = FakeDriver()
        Neo4jStore(driver=driver).ingest(tiny_snapshot())
        queries = [q for q, _ in driver.calls]
        clear = next(i for i, q in enumerate(queries) if "DETACH DELETE" in q)
        first_merge = next(i for i, q in enumerate(queries) if "MERGE" in q)
        self.assertLess(clear, first_merge)
        labels = [p for q, p in driver.calls if "DETACH DELETE" in q][0]["labels"]
        self.assertIn("Account", labels)
        self.assertNotIn("DemoMeta", labels)

    def test_ingest_without_replace_keeps_stored_graph(self):
        driver = FakeDriver()
        Neo4jStore(driver=driver).ingest(tiny_snapshot(), replace=False)
        self.assertFalse(any("DETACH DELETE" in q for q, _ in driver.calls))

    def test_ingest_runs_clear_and_load_in_one_transaction(self):
        driver = FakeDriver()
        Neo4jStore(driver=driver).ingest(tiny_snapshot())
        # Schema statements run on their own; the clear and every load share one write session.
        load_sessions = driver.sessions_opened - len(neo4j_adapter.CONSTRAINTS) - len(
            neo4j_adapter.INDEXES)
        self.assertEqual(load_sessions, 1)
        self.assertEqual(driver.sessions_opened, driver.sessions_closed)

    def test_lifecycle_closes_driver_once(self):
        driver = FakeDriver()
        with Neo4jStore(driver=driver) as store:
            store.read("RETURN 1 AS n")
        store.close()
        self.assertEqual(driver.closed, 1)
        with self.assertRaises(GraphStoreError):
            store.read("RETURN 1 AS n")

    def test_database_is_passed_to_sessions(self):
        driver = FakeDriver()
        Neo4jStore(driver=driver, database="neo4j").read("RETURN 1 AS n")
        self.assertEqual(driver.session_kwargs, [{"database": "neo4j"}])

    def test_env_config(self):
        self.assertEqual(neo4j_adapter.config_from_env(
            {"NEO4J_URI": "bolt://db:7687", "NEO4J_USER": "u", "NEO4J_PASSWORD": "p"}),
            ("bolt://db:7687", "u", "p"))
        self.assertEqual(neo4j_adapter.config_from_env(
            {"NEO4J_USERNAME": "v", "NEO4J_PASSWORD": "p"})[1], "v")
        with self.assertRaises(GraphStoreError):
            neo4j_adapter.config_from_env({})


# ---------------------------------------------------------------- optional extras

BLOCK_IMPORT = """
import sys
class Block:
    def __init__(self, names): self.names = names
    def find_spec(self, name, path=None, target=None):
        if name.split('.')[0] in self.names:
            raise ImportError('blocked ' + name)
        return None
sys.meta_path.insert(0, Block({names}))
{body}
"""


def run_blocked(*names, body):
    code = BLOCK_IMPORT.replace("{names}", repr(names)).replace("{body}", body)
    return subprocess.run([sys.executable, "-c", code], cwd=ROOT, capture_output=True, text=True)


class OptionalDependencyTests(unittest.TestCase):
    def test_package_imports_without_relate_or_neo4j(self):
        result = run_blocked("relate", "neo4j", body=(
            "import realcount.graphstore, realcount.graphstore.cli, realcount.graphstore.gds\n"
            "import realcount.graphstore.neo4j_adapter, realcount.graphstore.relate_adapter\n"
            "print('ok')"))
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertIn("ok", result.stdout)

    def test_neo4j_store_without_driver_points_to_extra(self):
        result = run_blocked("neo4j", body=(
            "from realcount.graphstore.neo4j_adapter import Neo4jStore\n"
            "try:\n    Neo4jStore('bolt://x', 'u', 'p')\n"
            "except ImportError as exc:\n    print(exc)"))
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertIn("pip install -e '.[neo4j]'", result.stdout)

    def test_relate_store_without_relate(self):
        result = run_blocked("relate", body=(
            "from realcount.graphstore.relate_adapter import RelateStore\n"
            "try:\n    RelateStore('data/realcount-demo.rl')\n"
            "except ImportError as exc:\n    print(exc)"))
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertIn("relate-db", result.stdout)

    def test_export_leak_check_works_without_relate(self):
        result = run_blocked("relate", body=(
            "from realcount.graphstore.export import _assert_public, ExportLeak\n"
            "for bad in ['@someone', '123456789012', '/home/box/x']:\n"
            "    try:\n        _assert_public({'a': bad})\n"
            "    except (ExportLeak, ValueError):\n        print('refused')\n"
            "_assert_public({'a': 'synthetic-0001'})\n"))
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertEqual(result.stdout.count("refused"), 3)


# ---------------------------------------------------------------- GDS

def gds_handler(fail_on=None):
    def handler(query, params):
        if "gds.graph.exists" in query:
            return [{"exists": False}]
        if "gds.graph.project" in query:
            return [{"projection": {"nodeCount": 3, "relationshipCount": 2}}]
        if fail_on and fail_on in query:
            raise RuntimeError("algorithm failed")
        if "gds.graph.drop" in query:
            return [{"graphName": params["graph_name"]}]
        if "gds." in query:
            return [{"id": "synthetic-0001", "value": 1}, {"id": "synthetic-0002", "value": 1},
                    {"id": "synthetic-0003", "value": 7}]
        return []
    return handler


class GdsTests(unittest.TestCase):
    def run_gds(self, handler):
        driver = FakeDriver(handler)
        store = Neo4jStore(driver=driver)
        return driver, gds.GdsRunner(store, seed=7)

    def test_runs_every_algorithm_then_drops_projection(self):
        driver, runner = self.run_gds(gds_handler())
        result = runner.run()
        queries = [q for q, _ in driver.calls]
        order = [next(i for i, q in enumerate(queries) if key in q) for key in (
            "gds.graph.project", "gds.wcc", "gds.louvain", "gds.leiden", "gds.degree",
            "gds.pageRank", "gds.betweenness", "gds.graph.drop")]
        self.assertEqual(order, sorted(order))
        self.assertEqual(result.method, "neo4j-gds")
        self.assertEqual(result.component["synthetic-0003"], 1)
        self.assertEqual(result.component["synthetic-0001"], 0)

    def test_projection_is_the_looks_like_subgraph_and_parameters_carry_values(self):
        driver, runner = self.run_gds(gds_handler())
        runner.run()
        project = [(q, p) for q, p in driver.calls if "gds.graph.project" in q][0]
        self.assertIn("LOOKS_LIKE", project[0])
        self.assertIn("undirectedRelationshipTypes", project[0])
        self.assertNotIn("FOLLOWS", project[0])
        for query, params in driver.calls:
            self.assertNotIn(runner.graph_name, query)
            if "gds." in query:
                self.assertEqual(params.get("graph_name"), runner.graph_name)
        leiden = [(q, p) for q, p in driver.calls if "gds.leiden" in q][0]
        self.assertIn("randomSeed: $seed", leiden[0])
        self.assertEqual(leiden[1]["seed"], 7)
        louvain = [q for q, _ in driver.calls if "gds.louvain" in q][0]
        self.assertIn("concurrency: $concurrency", louvain)

    def test_projection_dropped_when_an_algorithm_fails(self):
        driver, runner = self.run_gds(gds_handler(fail_on="gds.leiden"))
        with self.assertRaises(RuntimeError):
            runner.run()
        self.assertIn("gds.graph.drop", driver.calls[-1][0])

    def test_empty_database_returns_empty_analysis(self):
        base = gds_handler()

        def handler(query, params):
            if "gds.graph.project" in query:
                return [{"projection": None}]
            return base(query, params)
        driver = FakeDriver(handler)
        result = gds.GdsRunner(Neo4jStore(driver=driver)).run()
        self.assertEqual(result.degree, {})
        self.assertEqual(result.community, {})
        queries = [q for q, _ in driver.calls]
        self.assertFalse(any("gds.wcc" in q or "gds.leiden" in q for q in queries))
        self.assertIn("gds.graph.drop", queries[-1])

    def test_graph_without_looks_like_edges_skips_leiden(self):
        base = gds_handler()

        def handler(query, params):
            if "gds.graph.project" in query:
                return [{"projection": {"nodeCount": 3, "relationshipCount": 0}}]
            return base(query, params)
        driver = FakeDriver(handler)
        result = gds.GdsRunner(Neo4jStore(driver=driver)).run()
        self.assertFalse(any("gds.leiden" in q for q, _ in driver.calls))
        self.assertEqual(len(set(result.community.values())), 3)
        self.assertIn("gds.graph.drop", driver.calls[-1][0])

    def test_projection_failure_does_not_drop(self):
        base = gds_handler()

        def handler(query, params):
            if "gds.graph.project" in query:
                raise RuntimeError("projection failed")
            return base(query, params)
        driver = FakeDriver(handler)
        with self.assertRaises(RuntimeError):
            gds.GdsRunner(Neo4jStore(driver=driver)).run()
        self.assertFalse(any("gds.graph.drop" in q for q, _ in driver.calls))

    def test_each_run_uses_its_own_projection_name(self):
        driver = FakeDriver(gds_handler())
        store = Neo4jStore(driver=driver)
        first, second = gds.GdsRunner(store), gds.GdsRunner(store)
        self.assertNotEqual(first.graph_name, second.graph_name)
        first.run()
        names = {p["graph_name"] for q, p in driver.calls if "gds." in q}
        self.assertEqual(names, {first.graph_name})
        drops = [p["graph_name"] for q, p in driver.calls if "gds.graph.drop" in q]
        self.assertEqual(drops, [first.graph_name])


# ---------------------------------------------------------------- offline analysis

class OfflineAnalysisTests(unittest.TestCase):
    NODES = ["a", "b", "c", "d", "e", "f"]
    EDGES = [("a", "b"), ("b", "c"), ("a", "c"), ("d", "e")]

    def test_components_degree_and_determinism(self):
        first = offline.analyze(self.NODES, self.EDGES)
        second = offline.analyze(reversed(self.NODES), reversed(self.EDGES))
        self.assertEqual(first, second)
        self.assertEqual(first.component["a"], first.component["c"])
        self.assertNotEqual(first.component["a"], first.component["d"])
        self.assertNotEqual(first.component["f"], first.component["d"])
        self.assertEqual(first.degree, {"a": 2, "b": 2, "c": 2, "d": 1, "e": 1, "f": 0})

    def test_betweenness_of_a_path(self):
        adj = offline.adjacency(["a", "b", "c"], [("a", "b"), ("b", "c")])
        self.assertEqual(offline.betweenness(adj), {"a": 0.0, "b": 1.0, "c": 0.0})

    def test_pagerank_sums_to_one(self):
        result = offline.analyze(self.NODES, self.EDGES)
        self.assertAlmostEqual(sum(result.pagerank.values()), 1.0, places=6)


# ---------------------------------------------------------------- export

class ExportTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        with RelateStore(DEMO) as store:
            cls.snapshot = store.snapshot()
        cls.payload = export.build_graph_json(cls.snapshot)

    def test_schema_matches_the_demo_contract(self):
        p = self.payload
        self.assertEqual(p["schema"], "realcount.graph.v1")
        self.assertEqual(p["source"], "relate-export")
        self.assertEqual(p["engine"], {"name": "Relate", "version": "1.4.0"})
        self.assertEqual(p["generated_from"], "data/realcount-demo.rl#sha256:50eb-8d7f")
        self.assertEqual(p["analysis"]["community_method"], "label-propagation")

        self.assertEqual([g["id"] for g in p["groups"]],
                         ["engaged_core", "dormant_60", "likely_bot_ring", "protected_mutual"])
        for node in p["nodes"]:
            self.assertTrue({"id", "kind", "x", "y"} <= set(node))
            self.assertTrue(0 <= node["x"] <= 1 and 0 <= node["y"] <= 1)
        accounts = [n for n in p["nodes"] if n["kind"] == "account"]
        self.assertEqual(len(accounts), 400)
        for node in accounts:
            self.assertTrue({"group", "tier", "community", "component", "degree"} <= set(node))
        ids = {n["id"] for n in p["nodes"]}
        for edge in p["edges"]:
            self.assertIn(edge["source"], ids)
            self.assertIn(edge["target"], ids)
        self.assertEqual(sum(e["kind"] == "LOOKS_LIKE" for e in p["edges"]), 1185)
        self.assertEqual(sorted(n["id"] for n in p["nodes"] if n["kind"] == "ring"),
                         ["ring-15", "ring-25", "ring-40"])

    def test_all_digit_digest_prefix_still_exports(self):
        snap = replace(self.snapshot, origin="data/realcount-demo.rl@sha256:" + "12345678" + "ab" * 28)
        payload = export.build_graph_json(snap)
        self.assertEqual(payload["generated_from"], "data/realcount-demo.rl#sha256:1234-5678")
        assert_public(payload)

    def test_export_is_deterministic_and_public(self):
        again = export.build_graph_json(self.snapshot)
        self.assertEqual(json.dumps(self.payload, sort_keys=True), json.dumps(again, sort_keys=True))
        assert_public(self.payload)
        text = json.dumps(self.payload)
        self.assertNotIn("/home/", text)
        self.assertNotIn("/workspace/", text)
        self.assertTrue(all(n["id"].startswith("synthetic-") for n in self.payload["nodes"]
                            if n["kind"] in ("account", "owner")))

    def test_rejects_handles_ids_and_paths(self):
        for bad in ("@somehandle", "1234567890123", "/workspace/private"):
            snap = tiny_snapshot(origin=bad)
            with self.assertRaises(LeakError):
                export.build_graph_json(snap)

    def test_rejects_non_synthetic_accounts(self):
        snap = tiny_snapshot(accounts=(Account("acct-1"),))
        with self.assertRaises(GraphStoreError):
            export.build_graph_json(snap)

    def test_write_checks_again(self, tmp=None):
        import tempfile
        with tempfile.TemporaryDirectory() as folder:
            out = Path(folder) / "graph.json"
            export.write_graph_json(out, self.payload)
            self.assertEqual(json.loads(out.read_text())["schema"], "realcount.graph.v1")
            with self.assertRaises(LeakError):
                export.write_graph_json(out, {"id": "@leaked_handle"})


# ---------------------------------------------------------------- CLI

class CliTests(unittest.TestCase):
    def test_export_from_relate(self):
        import tempfile
        with tempfile.TemporaryDirectory() as folder:
            out = Path(folder) / "graph.json"
            self.assertEqual(cli.main(["export", "--database", str(DEMO), "--out", str(out)]), 0)
            self.assertEqual(json.loads(out.read_text())["source"], "relate-export")

    def test_analyze_offline(self):
        self.assertEqual(cli.main(["analyze", "--offline", "--database", str(DEMO)]), 0)

    def test_missing_password_is_a_clean_error(self):
        with mock.patch.dict(os.environ, {}, clear=False):
            os.environ.pop("NEO4J_PASSWORD", None)
            self.assertEqual(cli.main(["analyze"]), 2)

    def test_missing_out_directory_is_a_clean_error(self):
        import contextlib
        import io
        import tempfile
        with tempfile.TemporaryDirectory() as folder:
            out = Path(folder) / "missing" / "graph.json"
            err = io.StringIO()
            with contextlib.redirect_stderr(err):
                code = cli.main(["export", "--database", str(DEMO), "--out", str(out)])
        self.assertEqual(code, 2)
        self.assertTrue(err.getvalue().startswith("error: "))
        self.assertNotIn("Traceback", err.getvalue())

    @unittest.skipUnless(importlib.util.find_spec("neo4j"), "needs the neo4j extra")
    def test_driver_errors_are_clean_errors(self):
        import contextlib
        import io
        from neo4j.exceptions import AuthError, ServiceUnavailable
        for failure in (AuthError("wrong password"), ServiceUnavailable("unreachable"),
                        ValueError("bad scheme")):
            err = io.StringIO()
            with mock.patch.object(cli, "_neo4j", side_effect=failure):
                with contextlib.redirect_stderr(err):
                    code = cli.main(["analyze"])
            self.assertEqual(code, 2, failure)
            self.assertTrue(err.getvalue().startswith("error: "), failure)

    def test_missing_gds_plugin_gets_a_hint(self):
        text = cli._message(RuntimeError("There is no procedure with the name gds.wcc.stream"))
        self.assertIn("Graph Data Science plugin is not installed", text)
        self.assertEqual(cli._message(RuntimeError("other")), "other")

    def test_driver_errors_absent_without_neo4j(self):
        result = run_blocked("neo4j", body=(
            "from realcount.graphstore import cli\n"
            "print(cli._driver_errors())"))
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertEqual(result.stdout.strip(), "()")

    def test_module_entrypoint(self):
        result = subprocess.run([sys.executable, "-m", "realcount.graphstore", "--help"],
                                cwd=ROOT, capture_output=True, text=True)
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertIn("export", result.stdout)


# ---------------------------------------------------------------- live Neo4j

@unittest.skipUnless(LIVE_URI, "set NEO4J_TEST_URI to run against a live Neo4j")
class LiveNeo4jTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        from neo4j import GraphDatabase
        cls.driver = GraphDatabase.driver(LIVE_URI, auth=(
            os.environ.get("NEO4J_TEST_USER", "neo4j"), os.environ["NEO4J_TEST_PASSWORD"]))
        with RelateStore(DEMO) as source:
            cls.source = source.snapshot()
        cls.store = Neo4jStore(driver=cls.driver)
        cls.store.write("MATCH (n) DETACH DELETE n")
        cls.counts = cls.store.ingest(cls.source)
        cls.store.ingest(cls.source)

    @classmethod
    def tearDownClass(cls):
        cls.store.close()

    def test_ingest_is_idempotent_and_round_trips(self):
        loaded = self.store.snapshot()
        self.assertEqual(len(loaded.accounts), 2000)
        self.assertEqual(len(loaded.looks_like), 1185)
        self.assertEqual(sorted((e.source, e.target) for e in loaded.looks_like),
                         sorted((e.source, e.target) for e in self.source.looks_like))
        self.assertEqual(len(loaded.feature_edges), len(self.source.feature_edges))
        self.assertEqual({c.id: c.members for c in self.store.clusters()},
                         {"engaged_core": 60, "dormant_60": 300, "likely_bot_ring": 80,
                          "protected_mutual": 100})
        names = {r["name"] for r in self.store.read("SHOW CONSTRAINTS YIELD name RETURN name")}
        self.assertTrue({name for name, _ in neo4j_adapter.CONSTRAINTS} <= names)

    def test_no_follower_to_follower_follows(self):
        rows = self.store.read(
            "MATCH (:Account)-[f:FOLLOWS]->(:Account) RETURN count(f) AS n")
        self.assertEqual(rows[0]["n"], 0)

    def test_gds_matches_offline_components_and_leaves_no_projection(self):
        result = gds.GdsRunner(self.store).run()
        again = gds.GdsRunner(self.store).run()
        reference = offline.analyze((a.id for a in self.source.accounts),
                                    ((e.source, e.target) for e in self.source.looks_like))
        self.assertEqual(result.component, reference.component)
        self.assertEqual(result.degree, reference.degree)
        self.assertEqual(result.community, again.community)
        linked = [n for n, d in result.degree.items() if d > 0]
        self.assertEqual(sorted(
            sum(1 for m in linked if result.component[m] == c)
            for c in {result.component[n] for n in linked}), [15, 25, 40])
        graphs = self.store.read("CALL gds.graph.list() YIELD graphName RETURN graphName")
        self.assertEqual(graphs, [])

    def test_gds_export_is_public(self):
        result = gds.GdsRunner(self.store).run()
        payload = export.build_graph_json(self.store.snapshot(), result)
        self.assertEqual(payload["source"], "neo4j-export")
        self.assertEqual(payload["analysis"]["method"], "neo4j-gds")
        assert_public(payload)


    def test_reingest_smaller_snapshot_leaves_no_stale_data(self):
        from dataclasses import replace as dc_replace
        try:
            self.store.ingest(self.source)
            keep = {a.id for a in self.source.accounts[:100]}
            smaller = dc_replace(
                self.source,
                accounts=tuple(a for a in self.source.accounts if a.id in keep),
                looks_like=tuple(e for e in self.source.looks_like
                                 if e.source in keep and e.target in keep),
                memberships=tuple(e for e in self.source.memberships if e.source in keep),
                follows=tuple(e for e in self.source.follows
                              if e.source in keep or e.target in keep),
                engaged=tuple(e for e in self.source.engaged if e.source in keep),
                feature_edges=tuple(e for e in self.source.feature_edges if e.source in keep),
            )
            self.store.ingest(smaller)
            loaded = self.store.snapshot()
            self.assertEqual(len(loaded.accounts), 100)
            self.assertEqual({a.id for a in loaded.accounts}, keep)
            self.assertEqual(len(loaded.looks_like), len(smaller.looks_like))
            payload = export.build_graph_json(loaded, gds.GdsRunner(self.store).run())
            exported = {n["id"] for n in payload["nodes"] if n["kind"] == "account"}
            self.assertTrue(exported <= keep)
            self.assertEqual(payload["sample"]["accounts_total"], 100)
        finally:
            self.store.ingest(self.source)

    def test_gds_on_empty_database_and_graph_without_edges(self):
        try:
            self.store.write("MATCH (n) DETACH DELETE n")
            empty = gds.GdsRunner(self.store).run()
            self.assertEqual(empty.degree, {})
            self.store.write("UNWIND $ids AS id CREATE (:Account {id: id})",
                             ids=["synthetic-1", "synthetic-2", "synthetic-3"])
            no_edges = gds.GdsRunner(self.store).run()
            self.assertEqual(no_edges.degree, {"synthetic-1": 0, "synthetic-2": 0, "synthetic-3": 0})
            self.assertEqual(len(set(no_edges.community.values())), 3)
            self.assertEqual(
                self.store.read("CALL gds.graph.list() YIELD graphName RETURN graphName"), [])
        finally:
            self.store.ingest(self.source)

    def test_live_cli_errors_exit_2(self):
        import contextlib
        import io
        cases = [{"wrong_password": True}, {"NEO4J_URI": "bolt://127.0.0.1:1"},
                 {"NEO4J_URI": "not-a-uri"}]
        for override in cases:
            env = {"NEO4J_URI": LIVE_URI, "NEO4J_PASSWORD": os.environ["NEO4J_TEST_PASSWORD"]}
            if override.get("wrong_password"):
                env["NEO4J_PASSWORD"] = "wrong-password"
            env.update({k: v for k, v in override.items() if k == "NEO4J_URI"})
            err = io.StringIO()
            with mock.patch.dict(os.environ, env):
                with contextlib.redirect_stderr(err):
                    code = cli.main(["analyze"])
            self.assertEqual(code, 2, override)
            self.assertTrue(err.getvalue().startswith("error: "), err.getvalue())
            self.assertNotIn("Traceback", err.getvalue())


if __name__ == "__main__":
    unittest.main()


class MaxAccountsTests(unittest.TestCase):
    def test_rejects_max_accounts_below_one(self):
        with RelateStore(DEMO) as store:
            snap = store.snapshot()
        for bad in (0, -5):
            with self.assertRaises(ValueError):
                export.build_graph_json(snap, max_accounts=bad)


@unittest.skipUnless(LIVE_URI, "set NEO4J_TEST_URI to run against a live Neo4j")
class LiveAtomicIngestTests(unittest.TestCase):
    def test_failed_load_rolls_back_the_clear(self):
        import neo4j
        from neo4j import GraphDatabase
        driver = GraphDatabase.driver(LIVE_URI, auth=(
            os.environ.get("NEO4J_TEST_USER", "neo4j"), os.environ["NEO4J_TEST_PASSWORD"]))
        store = Neo4jStore(driver=driver)
        try:
            with RelateStore(DEMO) as source:
                snapshot = source.snapshot()
            store.ingest(snapshot)
            before = store.read("MATCH (a:Account) RETURN count(a) AS n")[0]["n"]
            with self.assertRaises(neo4j.exceptions.CypherSyntaxError):
                store.write_all([
                    (neo4j_adapter.CLEAR_GRAPH, {"labels": list(neo4j_adapter.GRAPH_LABELS)}),
                    ("CREATE (:Account {id: 'synthetic-x'})", {}),
                    ("THIS IS NOT CYPHER", {}),
                ])
            after = store.read("MATCH (a:Account) RETURN count(a) AS n")[0]["n"]
            self.assertEqual(before, 2000)
            self.assertEqual(after, 2000)
            self.assertEqual(
                store.read("MATCH (a:Account {id: 'synthetic-x'}) RETURN count(a) AS n")[0]["n"], 0)
        finally:
            store.close()
