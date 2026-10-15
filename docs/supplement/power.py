import numpy as np
from scipy import stats
from scipy.special import expit, logit
rng = np.random.default_rng(1)

def find_mu(target, s_item, s_read, n=200000):
    # marginal accuracy target -> intercept on logit scale
    z = rng.normal(0, np.sqrt(s_item**2 + s_read**2), n)
    lo, hi = -5, 8
    for _ in range(60):
        mid = (lo+hi)/2
        if expit(mid+z).mean() < target: lo = mid
        else: hi = mid
    return mid

def sim(R, m, p0, p1, s_item=1.0, s_read=0.5, tau=0.3, period=0.1, nsim=2000):
    mu0 = find_mu(p0, s_item, s_read)
    mu1 = find_mu(p1, s_item, s_read)
    beta = mu1 - mu0
    rej = 0; hw = []
    for _ in range(nsim):
        b = rng.normal(0, s_item, 2*m)  # item difficulty (negative = harder)
        pools = [b[:m], b[m:]]
        diffs = []; seqs = []
        for r in range(R):
            seq = r % 2           # 0: plain->gam, 1: gam->plain
            poolorder = (r // 2) % 2
            a = rng.normal(0, s_read); br = rng.normal(beta, tau)
            acc = []
            for per in range(2):
                gam = (per == 1) if seq == 0 else (per == 0)
                pool = pools[(per + poolorder) % 2]
                eta = mu0 + a + pool + br*gam + period*per
                acc.append(rng.binomial(1, expit(eta)).mean())
            diffs.append(acc[1]-acc[0]); seqs.append(seq)
        diffs = np.array(diffs); seqs = np.array(seqs)
        d0 = diffs[seqs==0]; d1 = diffs[seqs==1]
        # treatment effect = (mean(d0) - mean(d1))/2 ; t-test on period differences
        est = (d0.mean() - d1.mean())/2
        se = 0.5*np.sqrt(d0.var(ddof=1)/len(d0) + d1.var(ddof=1)/len(d1))
        df = len(d0)+len(d1)-2
        t = est/se
        if 2*stats.t.sf(abs(t), df) < 0.05: rej += 1
        hw.append(stats.t.ppf(0.975, df)*se)
    return rej/nsim, np.median(hw), beta

for R in (8, 12, 16, 20, 24):
    for m in (60, 100):
        pw, hw, beta = sim(R, m, 0.85, 0.90)
        print(f"R={R:2d} m={m:3d} power={pw:.2f} median CI half-width={hw*100:.1f} pp  beta(logit)={beta:.2f}")
