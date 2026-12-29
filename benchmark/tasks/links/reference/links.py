"""Looks after the links on the command line."""
import argparse
import csv
import sys

from store import Bad, Store


def add(store, row):
    row = {k: v for k, v in row.items() if k in ("name", "url", "title", "uses") and v}
    if "uses" in row:
        row["uses"] = int(row["uses"]) if row["uses"].isascii() and row["uses"].isdigit() else row["uses"]
    store.add(row)


def main():
    p = argparse.ArgumentParser(description=__doc__)
    p.add_argument("--data", required=True)
    sub = p.add_subparsers(dest="do", required=True)
    sub.add_parser("list")
    sub.add_parser("import").add_argument("file")
    sub.add_parser("export")
    sub.add_parser("delete").add_argument("name")
    args = p.parse_args()
    store = Store(args.data)
    if args.do == "list":
        for x in store.all():
            print(x["name"], x["clicks"], x["url"], sep="\t")
    elif args.do == "export":
        out = csv.writer(sys.stdout, lineterminator="\n")
        out.writerow(["name", "url", "title", "uses", "clicks"])
        out.writerows([x["name"], x["url"], x["title"], "" if x["uses"] is None else x["uses"], x["clicks"]] for x in store.all())
    elif args.do == "delete":
        try:
            store.delete(args.name)
        except Bad:
            print(f"There is no link {args.name}", file=sys.stderr)
            return 1
    else:
        added = left = 0
        with open(args.file, encoding="utf-8-sig", newline="") as f:
            for n, row in enumerate(csv.DictReader(f), 1):
                try:
                    add(store, row)
                    added += 1
                except Bad as e:
                    print(f"Row {n}: {e}", file=sys.stderr)
                    left += 1
        print(f"Imported {added}")
        return int(left > 0)
    return 0


if __name__ == "__main__":
    for f in (sys.stdout, sys.stderr):
        f.reconfigure(encoding="utf-8")
    sys.exit(main())
