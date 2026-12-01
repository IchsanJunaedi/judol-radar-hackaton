from app.core.config import Settings


def test_secrets_not_in_repr_or_str():
    s = Settings(otx_api_key="SUPERSECRET123", abuse_ch_auth_key="SECRET456")
    assert "SUPERSECRET123" not in repr(s) and "SUPERSECRET123" not in str(s)
    assert "SECRET456" not in repr(s)
    assert s.otx_api_key.get_secret_value() == "SUPERSECRET123"


def test_submission_limits_are_configurable():
    s = Settings(submission_max_batch_size=5, submission_batch_interval_seconds=7)
    assert (s.submission_max_batch_size, s.submission_batch_interval_seconds) == (5, 7)
