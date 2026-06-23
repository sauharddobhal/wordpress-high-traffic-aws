"""Cache invalidation Lambda.

Triggered by a WordPress `save_post` webhook (wired to this function's Lambda Function
URL) whenever a post is published or updated. Invalidates just the specific path(s) in
CloudFront rather than the whole distribution, since a full-distribution invalidation
on every edit would cause a cache-miss storm against the origin right after every
single publish, exactly the problem this architecture is built to avoid.

Expected request body (JSON):
    {
        "shared_secret": "...",
        "paths": ["/2026/06/some-post-slug/", "/"]
    }

The shared secret is a basic webhook authentication mechanism appropriate for this use
case (a WordPress plugin calling a public Function URL); it is not a substitute for
IAM auth in contexts where that's available, but WordPress webhooks calling a public
HTTPS endpoint can't easily do SigV4 signing, so a shared secret checked here is the
pragmatic real-world choice.
"""

from __future__ import annotations

import json
import os
from typing import Any

import boto3

MAX_PATHS_PER_REQUEST = 15  # keep invalidation requests small and frequent, not large and rare


class InvalidRequest(Exception):
    pass


def _validate_request(body: dict[str, Any]) -> list[str]:
    expected_secret = os.environ.get("WEBHOOK_SHARED_SECRET")
    if not expected_secret:
        raise InvalidRequest("WEBHOOK_SHARED_SECRET is not configured on the function.")

    if body.get("shared_secret") != expected_secret:
        raise InvalidRequest("Invalid shared secret.")

    paths = body.get("paths")
    if not paths or not isinstance(paths, list):
        raise InvalidRequest("'paths' must be a non-empty list of strings.")

    if len(paths) > MAX_PATHS_PER_REQUEST:
        raise InvalidRequest(
            f"Too many paths in one request ({len(paths)}); "
            f"max is {MAX_PATHS_PER_REQUEST}. Send multiple smaller requests instead."
        )

    for path in paths:
        if not isinstance(path, str) or not path.startswith("/"):
            raise InvalidRequest(f"Invalid path '{path}': paths must start with '/'.")

    return paths


def create_invalidation(cloudfront_client, distribution_id: str, paths: list[str]) -> str:
    response = cloudfront_client.create_invalidation(
        DistributionId=distribution_id,
        InvalidationBatch={
            "Paths": {"Quantity": len(paths), "Items": paths},
            # CallerReference must be unique per request; using the sorted path list
            # keeps repeated identical requests idempotent-ish rather than always
            # generating a fresh, billable invalidation for the exact same paths.
            "CallerReference": "|".join(sorted(paths)),
        },
    )
    return response["Invalidation"]["Id"]


def handler(event: dict[str, Any], context: Any) -> dict[str, Any]:
    try:
        raw_body = event.get("body", "{}")
        body = json.loads(raw_body) if isinstance(raw_body, str) else raw_body
        paths = _validate_request(body)
    except (InvalidRequest, json.JSONDecodeError, TypeError) as exc:
        return {
            "statusCode": 400,
            "body": json.dumps({"error": str(exc)}),
        }

    distribution_id = os.environ["CLOUDFRONT_DISTRIBUTION_ID"]
    cloudfront_client = boto3.client("cloudfront")

    invalidation_id = create_invalidation(cloudfront_client, distribution_id, paths)

    return {
        "statusCode": 200,
        "body": json.dumps({"invalidation_id": invalidation_id, "paths": paths}),
    }
