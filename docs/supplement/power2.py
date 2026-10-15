import sys; sys.path.insert(0, '.')
exec(open('power.py').read().split("for R in")[0])
for args in [dict(R=16,m=100,p0=0.85,p1=0.88), dict(R=16,m=100,p0=0.85,p1=0.90,tau=0.5), dict(R=16,m=100,p0=0.80,p1=0.85), dict(R=16,m=100,p0=0.85,p1=0.90,s_item=1.5)]:
    pw, hw, beta = sim(nsim=1500, **args)
    print(args, f"power={pw:.2f} hw={hw*100:.1f}pp")
