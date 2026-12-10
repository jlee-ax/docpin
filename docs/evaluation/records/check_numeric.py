"""Recompute the selected numeric outputs from the source tables and equations."""
from decimal import Decimal
from fractions import Fraction
from math import exp, log

D = Decimal


def calculate():
    counts = (14, 12, 7, 5)
    baseline = list(map(D, ('38.1', '19.4', '9.5', '0.0')))
    candidate = list(map(D, ('40.5', '38.9', '14.3', '26.7')))
    gains = [n * (b - a) for n, a, b in zip(counts, baseline, candidate)]
    assert gains == list(map(D, ('33.6', '234', '33.6', '133.5')))
    share = 100 * max(gains) / sum(gains)
    assert gains.index(max(gains)) == 1 and round(share, 1) == D('53.8')

    theta, m, v = Fraction(1), Fraction(0), Fraction(0)
    b1, b2 = Fraction(1, 10), Fraction(1, 1000)
    updates = []
    for t, gradient in enumerate([2, -2], 1):
        m = b1 * gradient + (1 - b1) * m
        v = b2 * gradient**2 + (1 - b2) * v
        mhat = m / (1 - (1 - b1)**t)
        vhat = v / (1 - (1 - b2)**t)
        assert vhat == 4
        theta -= Fraction(1, 10) * mhat / 2
        updates.append(tuple(float(x) for x in (m, v, mhat, vhat, theta)))
    assert tuple(round(x, 7) for x in updates[1]) == (-.02, .007996, -.1052632, 4, .9052632)

    target = 1 / (1 + exp(-1))
    def losses(z):
        p = exp(z) / (exp(z) + .7)
        return (-(1-p)**2 * log(p), target*log(target/p) + (1-target)*log((1-target)/(1-p)))
    step = 1e-5
    low = losses(log(.3) - step)
    high = losses(log(.3) + step)
    derivatives = [(b-a)/(2*step) for a,b in zip(low,high)]
    assert [round(x, 3) for x in derivatives] == [-.697, -.431]

    ablations = sorted(D('77.5') - D(x) for x in ('74.4', '74.6', '75.9'))
    assert ablations[0] == D('1.6') and ablations[1] - ablations[0] == D('1.3')
    interaction_gap = D('33.3') - D('26.3')
    assert interaction_gap == D('7.0')
    return dict(E06=float(share), E09=updates, E20=derivatives,
                E22=[float(n) for n in ablations], H02=float(interaction_gap))


if __name__ == '__main__':
    import json
    print(json.dumps(calculate(), indent=2))
