from app.eval.__main__ import DEFAULT_MIN_FIELD_EXACT, main, run_eval


def test_run_eval_passes_current_fixtures():
    summary, exit_code = run_eval(timed=False, min_field_exact=0.90)
    assert summary["types"]
    assert summary["overall_field_exact"] >= 0.90
    assert exit_code == 0


def test_run_eval_fails_when_threshold_impossible():
    summary, exit_code = run_eval(timed=False, min_field_exact=1.01)
    assert summary["types"]
    assert exit_code == 1


def test_main_exit_code(capsys):
    code = main(["--min-field-exact", str(DEFAULT_MIN_FIELD_EXACT)])
    assert code == 0
    out = capsys.readouterr().out
    assert "Overall field exact-match" in out
