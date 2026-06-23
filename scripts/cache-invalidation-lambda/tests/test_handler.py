import json
import os
from unittest.mock import MagicMock

import pytest

os.environ["WEBHOOK_SHARED_SECRET"] = "test-secret"
os.environ["CLOUDFRONT_DISTRIBUTION_ID"] = "EDFDVBD6EXAMPLE"

from handler import InvalidRequest, _validate_request, create_invalidation, handler  # noqa: E402


def test_validate_request_accepts_valid_body():
    body = {"shared_secret": "test-secret", "paths": ["/", "/2026/06/some-post/"]}
    paths = _validate_request(body)
    assert paths == ["/", "/2026/06/some-post/"]


def test_validate_request_rejects_wrong_secret():
    body = {"shared_secret": "wrong", "paths": ["/"]}
    with pytest.raises(InvalidRequest, match="Invalid shared secret"):
        _validate_request(body)


def test_validate_request_rejects_missing_paths():
    body = {"shared_secret": "test-secret", "paths": []}
    with pytest.raises(InvalidRequest, match="non-empty list"):
        _validate_request(body)


def test_validate_request_rejects_path_without_leading_slash():
    body = {"shared_secret": "test-secret", "paths": ["no-leading-slash"]}
    with pytest.raises(InvalidRequest, match="must start with"):
        _validate_request(body)


def test_validate_request_rejects_too_many_paths():
    body = {"shared_secret": "test-secret", "paths": [f"/post-{i}/" for i in range(20)]}
    with pytest.raises(InvalidRequest, match="Too many paths"):
        _validate_request(body)


def test_create_invalidation_calls_cloudfront_with_expected_args():
    mock_client = MagicMock()
    mock_client.create_invalidation.return_value = {
        "Invalidation": {"Id": "I2EXAMPLE"}
    }

    invalidation_id = create_invalidation(mock_client, "EDFDVBD6EXAMPLE", ["/", "/about/"])

    assert invalidation_id == "I2EXAMPLE"
    mock_client.create_invalidation.assert_called_once()
    call_kwargs = mock_client.create_invalidation.call_args.kwargs
    assert call_kwargs["DistributionId"] == "EDFDVBD6EXAMPLE"
    assert call_kwargs["InvalidationBatch"]["Paths"]["Items"] == ["/", "/about/"]


def test_handler_returns_400_on_bad_secret(monkeypatch):
    event = {
        "body": json.dumps({"shared_secret": "wrong", "paths": ["/"]})
    }
    result = handler(event, None)
    assert result["statusCode"] == 400


def test_handler_returns_200_on_success(monkeypatch):
    mock_client = MagicMock()
    mock_client.create_invalidation.return_value = {
        "Invalidation": {"Id": "I3EXAMPLE"}
    }
    monkeypatch.setattr("handler.boto3.client", lambda service: mock_client)

    event = {
        "body": json.dumps({"shared_secret": "test-secret", "paths": ["/", "/blog/"]})
    }
    result = handler(event, None)

    assert result["statusCode"] == 200
    body = json.loads(result["body"])
    assert body["invalidation_id"] == "I3EXAMPLE"
    assert body["paths"] == ["/", "/blog/"]
