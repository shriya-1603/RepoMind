#!/usr/bin/env python3
import os
import sys
import unittest

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))

from app.graph.neo4j_client import get_neo4j_client
from app.services.graph_service import GraphService
from app.api.routes import get_repository_commits

class IntegrationValidationHarness(unittest.TestCase):
    def setUp(self):
        self.client = get_neo4j_client()

    def tearDown(self):
        self.client.close()

    def test_discover_git_repositories_and_generate_report(self):
        print("\n" + "=" * 80)
        print("RepoMind Phase 12.5.1 Non-Destructive Validation Harness")
        print("=" * 80)

        # 1. Discover all repositories that contain HAS_COMMIT relationships
        query = """
        MATCH (r:Repository)-[:HAS_COMMIT]->(c:Commit)
        RETURN r.id AS id, r.name AS name, count(c) AS commit_count
        ORDER BY commit_count DESC
        """
        repos = self.client.run_query(query)
        
        print("\n### 1. Discovered Repositories with Git History:")
        for repo in repos:
            print(f"- Repository ID: {repo['id']} | Name: {repo['name']} | Commits: {repo['commit_count']}")

        # Ensure we have at least 2 distinct repositories with git history
        self.assertTrue(
            len(repos) >= 2,
            f"Expected at least 2 repositories with Git history in Neo4j, found {len(repos)}."
        )

        # 2. Extract baseline metrics for the two primary repositories
        repo_a = repos[0]
        repo_b = repos[1]

        for repo in (repo_a, repo_b):
            repo_id = repo["id"]
            repo_name = repo["name"]

            print(f"\n### Baseline Metrics for {repo_name} ({repo_id}):")

            # Commits count
            commits_res = self.client.run_query(
                "MATCH (r:Repository {id: $repo_id})-[:HAS_COMMIT]->(c:Commit) RETURN count(c) as count",
                {"repo_id": repo_id}
            )
            print(f"  - Commits: {commits_res[0]['count']}")

            # Authors/Developers count
            devs_res = self.client.run_query(
                "MATCH (r:Repository {id: $repo_id})-[:HAS_COMMIT]->(c:Commit)-[:AUTHORED_BY]->(d:Developer) RETURN count(distinct d) as count",
                {"repo_id": repo_id}
            )
            print(f"  - Distinct Developers: {devs_res[0]['count']}")

            # Changed files count
            files_res = self.client.run_query(
                "MATCH (r:Repository {id: $repo_id})-[:HAS_COMMIT]->(c:Commit)-[:CHANGED]->(f:File) RETURN count(distinct f) as count",
                {"repo_id": repo_id}
            )
            print(f"  - Distinct Changed Files: {files_res[0]['count']}")

            # Relationship counts (AUTHORED_BY, CHANGED, PARENT_OF) inside this repository context
            authored_by_res = self.client.run_query(
                "MATCH (r:Repository {id: $repo_id})-[:HAS_COMMIT]->(c:Commit)-[rel:AUTHORED_BY]->(d:Developer) RETURN count(rel) as count",
                {"repo_id": repo_id}
            )
            changed_res = self.client.run_query(
                "MATCH (r:Repository {id: $repo_id})-[:HAS_COMMIT]->(c:Commit)-[rel:CHANGED]->(f:File) RETURN count(rel) as count",
                {"repo_id": repo_id}
            )
            parent_of_res = self.client.run_query(
                "MATCH (r:Repository {id: $repo_id})-[:HAS_COMMIT]->(c1:Commit)-[rel:PARENT_OF]->(c2:Commit) RETURN count(rel) as count",
                {"repo_id": repo_id}
            )
            print(f"  - Relationship AUTHORED_BY: {authored_by_res[0]['count']}")
            print(f"  - Relationship CHANGED: {changed_res[0]['count']}")
            print(f"  - Relationship PARENT_OF: {parent_of_res[0]['count']}")

    def test_repository_isolation_and_idempotent_reingestion(self):
        print("\n" + "=" * 80)
        print("RepoMind Phase 12.5.2 Repository Isolation & Idempotency Validation")
        print("=" * 80)

        # PART 1: Repository Isolation Validation
        print("\n--- Part 1: Repository Isolation ---")
        
        # Discover one commit hash from RepoMind
        repomind_hashes = self.client.run_query(
            "MATCH (r:Repository {id: 'repo:analysis-repomind1'})-[:HAS_COMMIT]->(c:Commit) RETURN c.hash AS hash LIMIT 1"
        )
        self.assertTrue(len(repomind_hashes) > 0, "No commits found in RepoMind baseline.")
        repomind_hash = repomind_hashes[0]["hash"]
        print(f"Discovered RepoMind Commit Hash: {repomind_hash}")

        # Discover one commit hash from rag-qa-system
        rag_hashes = self.client.run_query(
            "MATCH (r:Repository {id: 'repo:analysis-rag-qa-system-id'})-[:HAS_COMMIT]->(c:Commit) RETURN c.hash AS hash LIMIT 1"
        )
        self.assertTrue(len(rag_hashes) > 0, "No commits found in rag-qa-system baseline.")
        rag_hash = rag_hashes[0]["hash"]
        print(f"Discovered rag-qa-system Commit Hash: {rag_hash}")

        # Assertion A: Searching RepoMind for its own hash -> returns 1 commit
        res_aa = get_repository_commits("analysis-repomind1", commit_hash=repomind_hash)
        self.assertEqual(len(res_aa["commits"]), 1, "RepoMind should resolve its own commit.")

        # Assertion B: Searching rag-qa-system for RepoMind's hash -> returns 0 commits
        res_ab = get_repository_commits("analysis-rag-qa-system-id", commit_hash=repomind_hash)
        self.assertEqual(len(res_ab["commits"]), 0, "rag-qa-system should NOT resolve RepoMind's commit.")

        # Assertion C: Searching rag-qa-system for its own hash -> returns 1 commit
        res_ac = get_repository_commits("analysis-rag-qa-system-id", commit_hash=rag_hash)
        self.assertEqual(len(res_ac["commits"]), 1, "rag-qa-system should resolve its own commit.")

        # Assertion D: Searching RepoMind for rag-qa-system's hash -> returns 0 commits
        res_ad = get_repository_commits("analysis-repomind1", commit_hash=rag_hash)
        self.assertEqual(len(res_ad["commits"]), 0, "RepoMind should NOT resolve rag-qa-system's commit.")

        print("[PASS] Repository Isolation validations successful.")

        # PART 2: Idempotent Re-ingestion
        print("\n--- Part 2: Idempotent Re-ingestion ---")
        temp_analysis_id = "idempotency-test"
        temp_repo_id = f"repo:{temp_analysis_id}"

        # Initialize GraphService
        graph_svc = GraphService(client=self.client)

        try:
            # Create/merge the temporary repository
            self.client.run_write_query(
                "MERGE (r:Repository {id: $repo_id}) SET r.name = 'Idempotency Test Repository'",
                {"repo_id": temp_repo_id}
            )

            # Ingest 1st Time
            graph_svc.store_git_history(temp_analysis_id, "/Users/shriyakotala/Documents/rag-qa-system")

            # Record baseline counts
            baseline_commits = self.client.run_query(
                "MATCH (r:Repository {id: $repo_id})-[:HAS_COMMIT]->(c:Commit) RETURN count(c) as count",
                {"repo_id": temp_repo_id}
            )[0]["count"]

            baseline_devs = self.client.run_query(
                "MATCH (r:Repository {id: $repo_id})-[:HAS_COMMIT]->(c:Commit)-[:AUTHORED_BY]->(d:Developer) RETURN count(distinct d) as count",
                {"repo_id": temp_repo_id}
            )[0]["count"]

            baseline_files = self.client.run_query(
                "MATCH (r:Repository {id: $repo_id})-[:HAS_COMMIT]->(c:Commit)-[:CHANGED]->(f:File) RETURN count(distinct f) as count",
                {"repo_id": temp_repo_id}
            )[0]["count"]

            baseline_has_commit = self.client.run_query(
                "MATCH (r:Repository {id: $repo_id})-[rel:HAS_COMMIT]->(c:Commit) RETURN count(rel) as count",
                {"repo_id": temp_repo_id}
            )[0]["count"]

            baseline_authored_by = self.client.run_query(
                "MATCH (r:Repository {id: $repo_id})-[:HAS_COMMIT]->(c:Commit)-[rel:AUTHORED_BY]->(d:Developer) RETURN count(rel) as count",
                {"repo_id": temp_repo_id}
            )[0]["count"]

            baseline_changed = self.client.run_query(
                "MATCH (r:Repository {id: $repo_id})-[:HAS_COMMIT]->(c:Commit)-[rel:CHANGED]->(f:File) RETURN count(rel) as count",
                {"repo_id": temp_repo_id}
            )[0]["count"]

            baseline_parent_of = self.client.run_query(
                "MATCH (r:Repository {id: $repo_id})-[:HAS_COMMIT]->(c1:Commit)-[rel:PARENT_OF]->(c2:Commit) RETURN count(rel) as count",
                {"repo_id": temp_repo_id}
            )[0]["count"]

            print(f"Baseline Counts established after 1st Ingestion:")
            print(f"  - Commits: {baseline_commits}")
            print(f"  - Developers: {baseline_devs}")
            print(f"  - Changed Files: {baseline_files}")
            print(f"  - HAS_COMMIT relationships: {baseline_has_commit}")
            print(f"  - AUTHORED_BY relationships: {baseline_authored_by}")
            print(f"  - CHANGED relationships: {baseline_changed}")
            print(f"  - PARENT_OF relationships: {baseline_parent_of}")

            # Ingest 2nd Time
            graph_svc.store_git_history(temp_analysis_id, "/Users/shriyakotala/Documents/rag-qa-system")

            self.assertEqual(
                self.client.run_query("MATCH (r:Repository {id: $repo_id})-[:HAS_COMMIT]->(c:Commit) RETURN count(c) as count", {"repo_id": temp_repo_id})[0]["count"],
                baseline_commits, "Commits count changed on 2nd ingestion."
            )
            self.assertEqual(
                self.client.run_query("MATCH (r:Repository {id: $repo_id})-[rel:HAS_COMMIT]->(c:Commit) RETURN count(rel) as count", {"repo_id": temp_repo_id})[0]["count"],
                baseline_has_commit, "HAS_COMMIT relationships count changed on 2nd ingestion."
            )
            self.assertEqual(
                self.client.run_query("MATCH (r:Repository {id: $repo_id})-[:HAS_COMMIT]->(c:Commit)-[rel:AUTHORED_BY]->(d:Developer) RETURN count(rel) as count", {"repo_id": temp_repo_id})[0]["count"],
                baseline_authored_by, "AUTHORED_BY relationships count changed on 2nd ingestion."
            )
            self.assertEqual(
                self.client.run_query("MATCH (r:Repository {id: $repo_id})-[:HAS_COMMIT]->(c:Commit)-[rel:CHANGED]->(f:File) RETURN count(rel) as count", {"repo_id": temp_repo_id})[0]["count"],
                baseline_changed, "CHANGED relationships count changed on 2nd ingestion."
            )
            self.assertEqual(
                self.client.run_query("MATCH (r:Repository {id: $repo_id})-[:HAS_COMMIT]->(c1:Commit)-[rel:PARENT_OF]->(c2:Commit) RETURN count(rel) as count", {"repo_id": temp_repo_id})[0]["count"],
                baseline_parent_of, "PARENT_OF relationships count changed on 2nd ingestion."
            )

            # Ingest 3rd Time
            graph_svc.store_git_history(temp_analysis_id, "/Users/shriyakotala/Documents/rag-qa-system")

            self.assertEqual(
                self.client.run_query("MATCH (r:Repository {id: $repo_id})-[:HAS_COMMIT]->(c:Commit) RETURN count(c) as count", {"repo_id": temp_repo_id})[0]["count"],
                baseline_commits, "Commits count changed on 3rd ingestion."
            )
            self.assertEqual(
                self.client.run_query("MATCH (r:Repository {id: $repo_id})-[rel:HAS_COMMIT]->(c:Commit) RETURN count(rel) as count", {"repo_id": temp_repo_id})[0]["count"],
                baseline_has_commit, "HAS_COMMIT relationships count changed on 3rd ingestion."
            )
            self.assertEqual(
                self.client.run_query("MATCH (r:Repository {id: $repo_id})-[:HAS_COMMIT]->(c:Commit)-[rel:AUTHORED_BY]->(d:Developer) RETURN count(rel) as count", {"repo_id": temp_repo_id})[0]["count"],
                baseline_authored_by, "AUTHORED_BY relationships count changed on 3rd ingestion."
            )
            self.assertEqual(
                self.client.run_query("MATCH (r:Repository {id: $repo_id})-[:HAS_COMMIT]->(c:Commit)-[rel:CHANGED]->(f:File) RETURN count(rel) as count", {"repo_id": temp_repo_id})[0]["count"],
                baseline_changed, "CHANGED relationships count changed on 3rd ingestion."
            )
            self.assertEqual(
                self.client.run_query("MATCH (r:Repository {id: $repo_id})-[:HAS_COMMIT]->(c1:Commit)-[rel:PARENT_OF]->(c2:Commit) RETURN count(rel) as count", {"repo_id": temp_repo_id})[0]["count"],
                baseline_parent_of, "PARENT_OF relationships count changed on 3rd ingestion."
            )

            print("[PASS] Idempotent re-ingestion validations successful.")

        finally:
            # Clean up the temporary repository node and scoped relationships
            print(f"Cleaning up temporary repository {temp_repo_id}...")
            self.client.run_write_query(
                "MATCH (r:Repository {id: $repo_id}) DETACH DELETE r",
                {"repo_id": temp_repo_id}
            )
            print("Temporary repository cleaned up.")

        print("\n" + "=" * 80)
        print("Phase 12.5.2 Repository Isolation & Idempotency Validations Successfully Passed.")
        print("=" * 80)

if __name__ == "__main__":
    unittest.main()
