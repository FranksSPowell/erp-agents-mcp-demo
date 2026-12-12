from evals.run_evals import numbers_in


def test_numbers_in_reads_both_styles():
    assert 4586.45 in numbers_in("owes $4,586.45 today")
    assert 4586.45 in numbers_in("debe $4.586,45 hoy")
    assert 1200.0 in numbers_in("about $1.2k")
    assert 33.5 in numbers_in("margin 33.5%")
