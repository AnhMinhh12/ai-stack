"""HTTP session policy shared by Qwen page reads and RSS downloads."""


def page_session():
    # WebUI's adapter rejects compressed bodies at connect time. Request exactly
    # the accepted representation, including on redirects, without bypassing it.
    from open_webui.retrieval.web.utils import get_ssrf_safe_requests_session

    session = get_ssrf_safe_requests_session(store_cookies=False)
    session.headers["Accept-Encoding"] = "identity"
    return session
