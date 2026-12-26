"""List public GCS objects (name,size) under a prefix into a TSV. Usage: bucket prefix out.tsv [delimiter]"""
import sys, json, urllib.request, urllib.parse
UA = {"User-Agent": "hargawajar-research/0.1"}
def listing(bucket, prefix, delimiter=None):
    tok = None
    while True:
        q = {"prefix": prefix, "maxResults": "5000", "fields": "items(name,size),prefixes,nextPageToken"}
        if delimiter: q["delimiter"] = delimiter
        if tok: q["pageToken"] = tok
        url = f"https://storage.googleapis.com/storage/v1/b/{bucket}/o?" + urllib.parse.urlencode(q)
        d = json.load(urllib.request.urlopen(urllib.request.Request(url, headers=UA), timeout=120))
        for p in d.get("prefixes", []): yield p, -1
        for it in d.get("items", []): yield it["name"], int(it["size"])
        tok = d.get("nextPageToken")
        if not tok: break
if __name__ == "__main__":
    b, p, out = sys.argv[1:4]
    delim = sys.argv[4] if len(sys.argv) > 4 else None
    n = tot = 0
    with open(out, "w", encoding="utf-8") as f:
        for name, size in listing(b, p, delim):
            f.write(f"{name}\t{size}\n"); n += 1; tot += max(size, 0)
            if n % 50000 == 0: print(n, tot / 1e9, name, flush=True)
    print("done", n, "objects", round(tot / 1e9, 2), "GB")
