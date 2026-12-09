import requests


def http_error_message(status_code):
    if status_code in (401, 403):
        return (
            f"API-Sports returned HTTP {status_code} (unauthorized/forbidden). "
            "The configured key may be invalid or lack access. Use an active "
            "API-Sports key and verify your plan includes the fixtures endpoint."
        )
    if status_code == 429:
        return (
            "API-Sports returned HTTP 429 (rate limit/quota reached). Check your "
            "plan's request allowance and try again after it resets."
        )
    if isinstance(status_code, int):
        return (
            f"API-Sports returned HTTP {status_code}. Check API-Sports service "
            "status and account access."
        )
    return "API-Sports returned an HTTP error. Check account access and try again."


def request_error_message(error):
    if isinstance(error, requests.exceptions.HTTPError):
        response = getattr(error, "response", None)
        return http_error_message(getattr(response, "status_code", None))
    if isinstance(error, requests.exceptions.Timeout):
        return "The request to API-Sports timed out. Check network connectivity and try again."
    if isinstance(error, requests.exceptions.ConnectionError):
        return "Could not connect to API-Sports. Check network access or service availability."
    return "The API-Sports request failed. Check network connectivity and try again."


def response_error_message(errors):
    if isinstance(errors, dict):
        keys = {
            key.strip().lower()
            for key in errors
            if isinstance(key, str)
        }
        if "requests" in keys or "quota" in keys or "rate_limit" in keys:
            return (
                "API-Sports reported a request limit or quota error. Check your "
                "plan's request allowance and try again after it resets."
            )
        if "token" in keys or "auth" in keys or "authentication" in keys:
            return (
                "API-Sports rejected the configured key. Use an active "
                "API-Sports key and verify account access."
            )
        if "access" in keys or "plan" in keys:
            return (
                "API-Sports denied account or endpoint access. Check that your "
                "plan includes the fixtures endpoint."
            )
    return (
        "API-Sports reported a request error. Check the configured key, account "
        "access, and plan quota."
    )
