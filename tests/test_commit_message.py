from healer.agent import commit_message


def test_subject_is_short_and_names_the_incident():
    msg = commit_message("error", "20261210142600-001", 1,
                         "error in application log: [2026-12-10 14:25:56,314] ERROR in app: Exception on /history [GET]")
    subject, _, body = msg.partition("\n\n")
    assert subject == "Repair error incident 20261210142600-001 (attempt 1)"
    assert len(subject) <= 72


def test_body_keeps_the_evidence_without_the_log_timestamp():
    msg = commit_message("error", "x", 2, "error in application log: [2026-12-10 14:25:56,314] ERROR in app: Exception on /history [GET]")
    assert "Evidence: ERROR in app: Exception on /history [GET]" in msg
    assert "2026-12-10" not in msg
    assert "passed the test gate" in msg
