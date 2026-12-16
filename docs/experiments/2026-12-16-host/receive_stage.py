"""Run receiver variants in the same hardware window, with their own results."""
import argparse
import csv
from pathlib import Path
import campaign


def select(validation=False):
    campaign.PLAN=Path('validation-rounds.csv' if validation else 'receive-rounds.csv')
    with campaign.PLAN.open() as f:
        campaign.ROWS={int(r['order']):r for r in csv.DictReader(f)}
    assert set(campaign.ROWS)==set(range(1,631))


if __name__=='__main__':
    args=argparse.ArgumentParser()
    args.add_argument('orders',type=int,nargs='*')
    args.add_argument('--stop-on-error',action='store_true')
    args.add_argument('--validation',action='store_true')
    a=args.parse_args()
    select(a.validation)
    src=Path('runs/session1')
    assert (src/'first.json').is_file() and not (src/'finish').exists()
    assert len(list((src/'records').glob('r*/ok.json')))==630
    if a.validation:
        assert len(list(Path('runs/session-rx/records').glob('r*/ok.json')))==630
    a.window='session-validation' if a.validation else 'session-rx'
    dst=src.parent/a.window
    dst.mkdir(exist_ok=True)
    for name in ('first.json','finish','campaign.lock','pause'):
        path=dst/name
        if not path.is_symlink():
            path.symlink_to('../session1/'+name)
    campaign.main(a)
