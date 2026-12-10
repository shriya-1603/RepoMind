#!/usr/bin/env python3
import os
import json
import sys
from pathlib import Path

# Add backend to python path
sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from app.graph.neo4j_client import get_neo4j_client

def main():
    client = get_neo4j_client()
    
    activity_dir = Path(__file__).resolve().parents[1] / '.repomind' / 'activity'
    if not activity_dir.exists():
        print("Activity directory not found.")
        client.close()
        return

    # Find all repository nodes in Neo4j
    repos = client.run_query("MATCH (r:Repository) RETURN r.id AS id, r.name AS name")
    print(f"Found {len(repos)} repositories in Neo4j.")

    for repo in repos:
        repo_id = repo["id"]
        repo_name = repo["name"]
        analysis_id = repo_id.replace("repo:", "")

        # Check commits count in Neo4j
        commits_count = client.run_query(
            "MATCH (r:Repository {id: $repo_id})-[:HAS_COMMIT]->(c:Commit) RETURN count(c) AS count",
            {"repo_id": repo_id}
        )[0]["count"]

        print(f"Repository: {repo_name} ({repo_id}) | Commits in Neo4j: {commits_count}")

        if commits_count == 0:
            json_file = activity_dir / f"{analysis_id}.json"
            if json_file.exists():
                print(f"  -> Found git activity file: {json_file.name}. Syncing to Neo4j...")
                try:
                    data = json.loads(json_file.read_text())
                    recent_commits = data.get("recentCommits", [])
                    if not recent_commits:
                        print("  -> No recent commits in JSON file.")
                        continue

                    # 1. Merge Developers
                    devs_batch = []
                    seen_emails = set()
                    for c in recent_commits:
                        email = c.get("authorEmail")
                        if email and email not in seen_emails:
                            seen_emails.add(email)
                            devs_batch.append({
                                "name": c.get("authorName"),
                                "email": email
                            })
                    if devs_batch:
                        client.run_write_query("""
                        UNWIND $batch AS dev
                        MERGE (d:Developer {email: dev.email})
                        ON CREATE SET d.name = dev.name
                        """, {"batch": devs_batch})

                    # 2. Merge Commits & HAS_COMMIT
                    for c in recent_commits:
                        sha = c.get("sha")
                        short_sha = sha[:12] if sha else ""
                        msg = c.get("message")
                        author_name = c.get("authorName")
                        author_email = c.get("authorEmail")
                        timestamp = c.get("date")

                        commit_props = {
                            "hash": sha,
                            "short_hash": short_sha,
                            "message": msg,
                            "author_name": author_name,
                            "author_email": author_email,
                            "committer_name": author_name,
                            "timestamp": timestamp,
                            "insertions": 0,
                            "deletions": 0
                        }

                        # Merge commit node
                        client.run_write_query("""
                        MERGE (co:Commit {hash: $hash})
                        ON CREATE SET co.short_hash = $short_hash,
                                      co.message = $message,
                                      co.author_name = $author_name,
                                      co.author_email = $author_email,
                                      co.committer_name = $committer_name,
                                      co.timestamp = $timestamp,
                                      co.insertions = $insertions,
                                      co.deletions = $deletions
                        """, commit_props)

                        # Merge HAS_COMMIT relationship
                        client.run_write_query("""
                        MATCH (r:Repository {id: $repo_id})
                        MATCH (co:Commit {hash: $hash})
                        MERGE (r)-[:HAS_COMMIT]->(co)
                        """, {"repo_id": repo_id, "hash": sha})

                        # Merge AUTHORED_BY relationship
                        if author_email:
                            client.run_write_query("""
                            MATCH (co:Commit {hash: $hash})
                            MATCH (d:Developer {email: $email})
                            MERGE (co)-[:AUTHORED_BY]->(d)
                            """, {"hash": sha, "email": author_email})

                        # Merge CHANGED relationships for filesChanged list
                        files_changed = c.get("filesChanged", [])
                        for filepath in files_changed:
                            # Try to match existing file or create historical file node
                            rel_path = filepath
                            filename = os.path.basename(filepath)
                            
                            # First, check if File node exists under this repo
                            file_exists = client.run_query("""
                            MATCH (r:Repository {id: $repo_id})-[:REPOSITORY_CONTAINS_FILE]->(f:File {rel_path: $rel_path})
                            RETURN f
                            """, {"repo_id": repo_id, "rel_path": rel_path})

                            if not file_exists:
                                # Create historical File node
                                client.run_write_query("""
                                MATCH (r:Repository {id: $repo_id})
                                MERGE (f:File {rel_path: $rel_path})
                                ON CREATE SET f.name = $name, f.exists_in_current_snapshot = false
                                MERGE (r)-[:REPOSITORY_CONTAINS_FILE]->(f)
                                """, {"repo_id": repo_id, "rel_path": rel_path, "name": filename})

                            # Merge CHANGED relationship
                            client.run_write_query("""
                            MATCH (co:Commit {hash: $hash})
                            MATCH (r:Repository {id: $repo_id})-[:REPOSITORY_CONTAINS_FILE]->(f:File {rel_path: $rel_path})
                            MERGE (co)-[ch:CHANGED]->(f)
                            ON CREATE SET ch.change_type = "modified", ch.insertions = 0, ch.deletions = 0
                            """, {"hash": sha, "repo_id": repo_id, "rel_path": rel_path})

                    print(f"  -> Successfully synced commits for {repo_name}!")
                except Exception as e:
                    print(f"  -> Error syncing: {e}")

    client.close()

if __name__ == "__main__":
    main()
