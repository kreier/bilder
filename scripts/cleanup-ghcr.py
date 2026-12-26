#!/usr/bin/env python3
"""Multi-arch-safe GHCR package cleanup utility for ghcr.io/<owner>/<package>.

Deletes:
1. Optional commit-SHA-only tagged versions (tags like ``sha-xxxxxxx`` without any
   SemVer or ``latest`` tag).
2. Truly orphaned untagged versions (digests NOT referenced by any kept tagged
   multi-arch OCI index or manifest).

Preserves every child platform manifest (e.g. linux/amd64, linux/arm64)
referenced by kept tagged multi-arch images so pulling on both x86_64 and
Raspberry Pi (arm64) always remains intact.
"""

from __future__ import annotations

import argparse
import base64
import json
import os
import re
import sys
import urllib.error
import urllib.parse
import urllib.request
from typing import Any

SEMVER_TAG_RE = re.compile(r"^\d+\.\d+(?:\.\d+)?$")
SHA_TAG_RE = re.compile(r"^sha-[0-9a-f]{7,}$")

MANIFEST_ACCEPT = ", ".join(
    [
        "application/vnd.oci.image.index.v1+json",
        "application/vnd.docker.distribution.manifest.list.v2+json",
        "application/vnd.oci.image.manifest.v1+json",
        "application/vnd.docker.distribution.manifest.v2+json",
    ]
)


def _github_headers(token: str) -> dict[str, str]:
    return {
        "Authorization": f"Bearer {token}",
        "Accept": "application/vnd.github+json",
        "X-GitHub-Api-Version": "2022-11-28",
        "User-Agent": "bilder-ghcr-cleanup",
    }


def list_package_versions(
    owner: str,
    package: str,
    token: str,
) -> tuple[str, list[dict[str, Any]]]:
    """List all GHCR package versions, trying /users/{owner} then /user."""

    encoded_pkg = urllib.parse.quote(package, safe="")
    bases = [
        f"https://api.github.com/users/{owner}/packages/container/{encoded_pkg}/versions",
        f"https://api.github.com/user/packages/container/{encoded_pkg}/versions",
    ]

    last_error: Exception | None = None
    for base in bases:
        try:
            versions: list[dict[str, Any]] = []
            page = 1
            while True:
                url = f"{base}?per_page=100&page={page}"
                req = urllib.request.Request(url, headers=_github_headers(token))
                with urllib.request.urlopen(req, timeout=15) as resp:
                    batch = json.loads(resp.read().decode("utf-8"))
                if not batch:
                    break
                versions.extend(batch)
                if len(batch) < 100:
                    break
                page += 1
            return base, versions
        except urllib.error.HTTPError as exc:
            last_error = exc
            if exc.code in {403, 404}:
                continue
            raise

    raise RuntimeError(f"Could not list GHCR package versions: {last_error}")


def delete_package_version(base_url: str, version_id: int, token: str) -> None:
    """Delete a single GHCR package version by ID."""

    req = urllib.request.Request(
        f"{base_url}/{version_id}",
        headers=_github_headers(token),
        method="DELETE",
    )
    with urllib.request.urlopen(req, timeout=15):
        return


def fetch_ghcr_pull_token(owner: str, package: str, github_token: str | None) -> str:
    """Obtain an OCI registry bearer token for reading manifests on ghcr.io."""

    repo = f"{owner.lower()}/{package.lower()}"
    url = f"https://ghcr.io/token?scope=repository:{repo}:pull"
    headers: dict[str, str] = {"User-Agent": "bilder-ghcr-cleanup"}
    if github_token:
        basic = base64.b64encode(f"{owner}:{github_token}".encode("utf-8")).decode("ascii")
        headers["Authorization"] = f"Basic {basic}"
    req = urllib.request.Request(url, headers=headers)
    with urllib.request.urlopen(req, timeout=15) as resp:
        data = json.loads(resp.read().decode("utf-8"))
    return str(data["token"])


def fetch_referenced_digests(
    owner: str,
    package: str,
    digest: str,
    registry_token: str,
) -> set[str]:
    """Return child manifest digests referenced by an OCI index / manifest list."""

    repo = f"{owner.lower()}/{package.lower()}"
    url = f"https://ghcr.io/v2/{repo}/manifests/{digest}"
    req = urllib.request.Request(
        url,
        headers={
            "Authorization": f"Bearer {registry_token}",
            "Accept": MANIFEST_ACCEPT,
            "User-Agent": "bilder-ghcr-cleanup",
        },
    )
    try:
        with urllib.request.urlopen(req, timeout=15) as resp:
            manifest = json.loads(resp.read().decode("utf-8"))
    except urllib.error.HTTPError as exc:
        if exc.code == 404:
            return set()
        raise

    children: set[str] = set()
    for entry in manifest.get("manifests") or []:
        child_digest = entry.get("digest")
        if isinstance(child_digest, str) and child_digest.startswith("sha256:"):
            children.add(child_digest)
    return children


def plan_cleanup(
    versions: list[dict[str, Any]],
    *,
    referenced_digests_by_parent: dict[str, set[str]],
    prune_sha_only: bool = True,
    keep_releases: int | None = None,
) -> dict[str, list[dict[str, Any]]]:
    """Compute which GHCR package versions to keep vs. delete safely.

    Guarantees that no child digest referenced by a kept tagged multi-arch
    manifest is ever marked for deletion.
    """

    tagged: list[dict[str, Any]] = []
    untagged: list[dict[str, Any]] = []

    for ver in versions:
        tags = list((ver.get("metadata") or {}).get("container", {}).get("tags") or [])
        if tags:
            tagged.append(ver)
        else:
            untagged.append(ver)

    # Sort tagged newest first by created_at / id
    tagged.sort(
        key=lambda v: (str(v.get("created_at") or ""), int(v.get("id") or 0)),
        reverse=True,
    )

    kept_tagged: list[dict[str, Any]] = []
    delete_tagged: list[dict[str, Any]] = []
    semver_kept = 0

    for ver in tagged:
        tags = list((ver.get("metadata") or {}).get("container", {}).get("tags") or [])
        has_latest = "latest" in tags
        has_semver = any(SEMVER_TAG_RE.match(t) for t in tags)
        is_sha_only = all(SHA_TAG_RE.match(t) for t in tags)

        if prune_sha_only and is_sha_only:
            delete_tagged.append(ver)
            continue

        if has_latest:
            kept_tagged.append(ver)
            if has_semver:
                semver_kept += 1
            continue

        if has_semver:
            if keep_releases is None or semver_kept < keep_releases:
                kept_tagged.append(ver)
                semver_kept += 1
            else:
                delete_tagged.append(ver)
            continue

        kept_tagged.append(ver)

    protected_digests: set[str] = set()
    for ver in kept_tagged:
        digest = str(ver.get("name") or "")
        if digest:
            protected_digests.add(digest)
            protected_digests.update(referenced_digests_by_parent.get(digest, set()))

    kept_untagged: list[dict[str, Any]] = []
    delete_untagged: list[dict[str, Any]] = []
    for ver in untagged:
        digest = str(ver.get("name") or "")
        if digest in protected_digests:
            kept_untagged.append(ver)
        else:
            delete_untagged.append(ver)

    return {
        "keep_tagged": kept_tagged,
        "keep_untagged_children": kept_untagged,
        "delete_tagged": delete_tagged,
        "delete_untagged_orphans": delete_untagged,
    }


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(
        description="Safely prune orphaned untagged and stale sha-* GHCR package versions."
    )
    parser.add_argument("--owner", required=True, help="GitHub username or org (e.g. kreier)")
    parser.add_argument("--package", required=True, help="Container package name (e.g. bilder)")
    parser.add_argument(
        "--prune-sha-only",
        action="store_true",
        help="Delete versions whose only tags are sha-* commit tags",
    )
    parser.add_argument(
        "--keep-releases",
        type=int,
        default=None,
        help="Maximum number of SemVer-tagged versions to retain (always keeps latest)",
    )
    parser.add_argument(
        "--dry-run",
        action="store_true",
        help="Report planned deletions without modifying GHCR",
    )
    args = parser.parse_args(argv)

    token = os.environ.get("GITHUB_TOKEN") or os.environ.get("GH_TOKEN") or ""
    if not token:
        print("Error: GITHUB_TOKEN or GH_TOKEN environment variable is required.", file=sys.stderr)
        return 1

    base_url, versions = list_package_versions(args.owner, args.package, token)
    print(f"Found {len(versions)} total GHCR versions for {args.owner}/{args.package}.")

    registry_token = fetch_ghcr_pull_token(args.owner, args.package, token)
    referenced_by_parent: dict[str, set[str]] = {}
    for ver in versions:
        tags = list((ver.get("metadata") or {}).get("container", {}).get("tags") or [])
        digest = str(ver.get("name") or "")
        if tags and digest.startswith("sha256:"):
            referenced_by_parent[digest] = fetch_referenced_digests(
                args.owner, args.package, digest, registry_token
            )

    plan = plan_cleanup(
        versions,
        referenced_digests_by_parent=referenced_by_parent,
        prune_sha_only=args.prune_sha_only,
        keep_releases=args.keep_releases,
    )

    print(
        f"Plan: keep {len(plan['keep_tagged'])} tagged + "
        f"{len(plan['keep_untagged_children'])} referenced multi-arch child manifests; "
        f"delete {len(plan['delete_tagged'])} stale tagged + "
        f"{len(plan['delete_untagged_orphans'])} orphaned untagged versions."
    )

    to_delete = plan["delete_tagged"] + plan["delete_untagged_orphans"]
    deleted = 0
    for ver in to_delete:
        vid = int(ver["id"])
        tags = list((ver.get("metadata") or {}).get("container", {}).get("tags") or [])
        digest = str(ver.get("name") or "")[:19]
        label = f"id={vid} digest={digest} tags={tags}"
        if args.dry_run:
            print(f"[dry-run] Would delete {label}")
            continue
        delete_package_version(base_url, vid, token)
        deleted += 1
        print(f"Deleted {label}")

    if not args.dry_run:
        print(f"Cleanup complete: deleted {deleted} GHCR package version(s).")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
