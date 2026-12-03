"""Offline provider metadata preflight. No network, deployment or production admission.

Use trusted, freshly queried resource/deployment records and independently selected
expected IDs and source commit. Render deployment listing must be scoped to the
expected service; an offline snapshot alone is not a cryptographic attestation.
"""
import argparse
import json
import re
from pathlib import Path


def check_source(provider, resource, deployment, expected):
    def result(reason, observed=None):
        return {"schema": "omega.deployment-source-preflight.v1", "provider": provider,
                "status": "PASS" if reason == "SOURCE_MATCH" else "HOLD",
                "reason": reason, "observed_sha": observed,
                "production_accepted": False}

    def sha(value):
        return isinstance(value, str) and re.fullmatch(r"[0-9a-f]{40}", value) is not None

    def mapping(value):
        return value if isinstance(value, dict) else {}

    if not isinstance(expected, dict) or not sha(expected.get("sha")) or any(
        not isinstance(expected.get(k), str) or not expected[k]
        for k in ("resource_id", "deployment_id", "repo")
    ):
        return result("EXPECTED_CONTEXT_INVALID")
    if not re.fullmatch(r"[A-Za-z0-9_.-]+/[A-Za-z0-9_.-]+", expected["repo"]):
        return result("EXPECTED_CONTEXT_INVALID")
    resource, deployment = mapping(resource), mapping(deployment)
    if resource.get("id") != expected["resource_id"]:
        return result("RESOURCE_ID_MISMATCH")
    if deployment.get("id") != expected["deployment_id"]:
        return result("DEPLOYMENT_ID_MISMATCH")
    if provider == "render":
        if resource.get("repo") not in ("https://github.com/" + expected["repo"],
                                        "https://github.com/" + expected["repo"] + ".git"):
            return result("REPOSITORY_MISMATCH")
        if deployment.get("status") != "live":
            return result("DEPLOYMENT_NOT_READY")
        observed = mapping(deployment.get("commit")).get("id")
    elif provider == "vercel":
        if mapping(deployment.get("project")).get("id", deployment.get("projectId")) != expected["resource_id"]:
            return result("RESOURCE_ID_MISMATCH")
        if deployment.get("readyState") != "READY":
            return result("DEPLOYMENT_NOT_READY")
        source = mapping(deployment.get("gitSource"))
        if not source:
            return result("SOURCE_METADATA_MISSING")
        rid = expected.get("repo_id")
        if type(rid) is not int or rid <= 0:
            return result("EXPECTED_CONTEXT_INVALID")
        link = mapping(resource.get("link"))
        if (source.get("type") != "github" or source.get("repoId") != rid
                or link.get("type") != "github" or link.get("repoId") != rid):
            return result("REPOSITORY_MISMATCH")
        observed = source.get("sha")
    else:
        return result("PROVIDER_UNSUPPORTED")
    if not sha(observed):
        return result("SOURCE_METADATA_MISSING")
    return result("SOURCE_MATCH" if observed == expected["sha"] else "SOURCE_SHA_MISMATCH", observed)


def main():
    p = argparse.ArgumentParser(description=__doc__)
    p.add_argument("--provider", choices=("render", "vercel"), required=True)
    p.add_argument("--resource", type=Path, required=True)
    p.add_argument("--deployment", type=Path, required=True)
    p.add_argument("--expected", type=Path, required=True)
    args = p.parse_args()
    def load(path):
        with path.open("rb") as f:
            data = f.read(1024 * 1024 + 1)
        if len(data) > 1024 * 1024:
            raise ValueError("input too large")
        return json.loads(data)
    try:
        outcome = check_source(args.provider, load(args.resource), load(args.deployment), load(args.expected))
    except (OSError, ValueError, RecursionError):
        print(json.dumps({"status": "HOLD", "reason": "INPUT_INVALID", "production_accepted": False}))
        return 2
    print(json.dumps(outcome, sort_keys=True))
    return 0 if outcome["status"] == "PASS" else 2


if __name__ == "__main__":
    raise SystemExit(main())
