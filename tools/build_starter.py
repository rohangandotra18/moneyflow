"""Makes moneyflow/data/starter.db.xz from a finished market run. Point MONEYFLOW_HOME at that run's folder first."""
from moneyflow import db, starter

if __name__ == "__main__":
    db.init()
    print("%d MB of figures in a %d MB file" % tuple(x / 1e6 for x in starter.build()))
