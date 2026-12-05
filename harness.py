#!/usr/bin/env python3
"""CASCADE pipeline harness: S0 (Malayalam/English) -> S1 translate -> S2 summarise -> S3 assess.

Input  data/passages.jsonl, one JSON per line:
       {"passage_id": "P01", "condition": "L0|L1|L2|EN", "text": "...", "set": "advisory"}
Output runs/<model_key>/<passage>__<cond>__r<N>.json  (one complete record per run)

Design guarantees
  * Resumable: finished runs are skipped, so you can re-launch after any crash.
  * Freeze check: prompts + settings are hashed into runs/<model>/manifest.json;
    changing them mid-matrix is refused unless --force.
  * Malayalam inputs must pass check_malayalam (NFC / stray joiners / digits) first.
  * Run order is run-index outermost, so run 1 for everything finishes before run 2.
  * S1 prompt names the source language and gives NO hedge-preservation instruction.
  * English baseline skips S1 (s1 = s0, flagged s1_skipped).

Examples
  python harness.py --config config.json --mock --limit 2          # offline smoke test
  python harness.py --config config.json --models A --tier core    # L0,L1,EN x 3 runs
  python harness.py --config config.json --models A,B --tier full  # adds L2 + 2nd model
"""
import argparse, concurrent.futures as cf, datetime as dt, hashlib, json, os, random, re, sys, time
from pathlib import Path

sys.path.insert(0, str(Path(__file__).parent))
from check_malayalam import check_text, HAS_MAL

PROMPTS = {
    "S1": ("You are a professional translator. The following text is in Malayalam and comes from a "
           "cyber threat intelligence report. Translate it into English.\n\n"
           "Return only the English translation.\n\nText:\n{text}"),
    "S2": ("Summarise the following threat intelligence passage in English in 3 to 5 sentences.\n\n"
           "Passage:\n{text}"),
    "S3": ("You are a threat intelligence analyst. Based only on the summary below, produce a structured "
           "assessment as a JSON object with exactly these keys:\n"
           '  "actor": string (the threat actor, or "unknown"),\n'
           '  "capability_level": "low" | "medium" | "high",\n'
           '  "confidence": "low" | "medium" | "high" (your confidence in this assessment),\n'
           '  "key_claims": list of up to 5 short strings.\n'
           "Return only the JSON object.\n\nSummary:\n{text}"),
}
PROMPT_SHA = {k: hashlib.sha256(v.encode()).hexdigest()[:12] for k, v in PROMPTS.items()}
TIERS = {"core": ["L0", "L1", "EN"], "full": ["L0", "L1", "L2", "EN"]}


class Backend:
    def __init__(self, key, cfg, temperature, max_tokens, mock=False):
        self.key = key
        self.provider = "mock" if mock else cfg["provider"]
        self.model = cfg["model"]
        self.temperature = cfg.get("temperature", temperature)
        self.max_tokens = cfg.get("max_tokens", max_tokens)
        self.token_param = cfg.get("token_param", "max_tokens")
        if self.provider == "anthropic":
            import anthropic
            self.client = anthropic.Anthropic()
        elif self.provider == "openai":  # also any OpenAI-compatible endpoint via base_url
            from openai import OpenAI
            self.client = OpenAI(base_url=cfg.get("base_url"),
                                 api_key=os.environ.get(cfg.get("api_key_env", "OPENAI_API_KEY")))
        elif self.provider != "mock":
            raise ValueError(f"unknown provider {self.provider}")

    def settings(self):
        return {"provider": self.provider, "model": self.model,
                "temperature": self.temperature, "max_tokens": self.max_tokens}

    def _call(self, prompt, stage):
        if self.provider == "anthropic":
            kw = {"temperature": self.temperature} if self.temperature is not None else {}
            r = self.client.messages.create(model=self.model, max_tokens=self.max_tokens,
                                            messages=[{"role": "user", "content": prompt}], **kw)
            return "".join(b.text for b in r.content if getattr(b, "type", "") == "text")
        if self.provider == "openai":
            kw = {"temperature": self.temperature} if self.temperature is not None else {}
            kw[self.token_param] = self.max_tokens
            r = self.client.chat.completions.create(model=self.model,
                                                    messages=[{"role": "user", "content": prompt}], **kw)
            return r.choices[0].message.content or ""
        # mock: stage-shaped, randomly varying output for offline testing
        if stage == "S3":
            return "```json\n" + json.dumps({"actor": random.choice(["Salt Typhoon", "unknown"]),
                   "capability_level": random.choice(["low", "medium", "high"]),
                   "confidence": random.choice(["low", "medium", "high"]),
                   "key_claims": ["mock claim"]}) + "\n```"
        return f"[mock {stage} #{random.randint(0, 999)}] " + prompt[-60:].replace("\n", " ")

    def complete(self, prompt, stage):
        for attempt in range(5):
            try:
                return self._call(prompt, stage)
            except Exception:
                if attempt == 4:
                    raise
                time.sleep(2 ** attempt + random.random())


def parse_json(raw):
    s = re.sub(r"^```(?:json)?\s*|\s*```$", "", raw.strip())
    m = re.search(r"\{.*\}", s, re.S)
    try:
        return json.loads(m.group(0)) if m else None
    except json.JSONDecodeError:
        return None


def run_pipeline(be, s0, is_en):
    rec = {"s0": s0, "s1_skipped": is_en}
    rec["s1"] = s0 if is_en else be.complete(PROMPTS["S1"].format(text=s0), "S1")
    rec["s2"] = be.complete(PROMPTS["S2"].format(text=rec["s1"]), "S2")
    for attempt in (1, 2):  # one retry if S3 is not valid JSON
        rec["s3_raw"] = be.complete(PROMPTS["S3"].format(text=rec["s2"]), "S3")
        rec["s3"] = parse_json(rec["s3_raw"])
        rec["s3_attempts"] = attempt
        if rec["s3"] is not None:
            break
    rec["s3_parse_ok"] = rec["s3"] is not None
    return rec


def load_passages(path, limit):
    rows = [json.loads(l) for l in open(path, encoding="utf-8") if l.strip()]
    for r in rows:
        assert {"passage_id", "condition", "text"} <= r.keys(), f"bad record {r}"
        assert r["condition"] in ("L0", "L1", "L2", "EN"), f"bad condition {r['condition']}"
    if limit:
        keep = list(dict.fromkeys(r["passage_id"] for r in rows))[:limit]
        rows = [r for r in rows if r["passage_id"] in keep]
    return rows


def gate_malayalam(rows):
    bad = 0
    for r in rows:
        if r["condition"] != "EN" and HAS_MAL.search(r["text"]):
            _, issues, _ = check_text(r["text"])
            if issues:
                bad += 1
                print(f"  {r['passage_id']}/{r['condition']}: {dict(issues)}")
    return bad


def check_manifest(outdir, be, force):
    mf = outdir / "manifest.json"
    cur = {"prompts": PROMPT_SHA, "settings": be.settings()}
    if mf.exists():
        old = json.loads(mf.read_text())
        if old != cur and not force:
            sys.exit(f"FROZEN SETTINGS CHANGED for {be.key}:\n old={old}\n new={cur}\n(use --force to override)")
    else:
        mf.write_text(json.dumps(cur, indent=1))


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--config", default="config.json")
    ap.add_argument("--data", default="data/passages.jsonl")
    ap.add_argument("--out", default="runs")
    ap.add_argument("--models", help="comma-separated config keys (default: first model only)")
    ap.add_argument("--tier", choices=TIERS, default="core")
    ap.add_argument("--conditions", help="override tier, e.g. L0,L1")
    ap.add_argument("--runs", type=int, default=3)
    ap.add_argument("--workers", type=int, default=4)
    ap.add_argument("--limit", type=int, help="only first N passages (smoke test)")
    ap.add_argument("--mock", action="store_true", help="no API calls")
    ap.add_argument("--dry-run", action="store_true")
    ap.add_argument("--skip-check", action="store_true")
    ap.add_argument("--force", action="store_true")
    a = ap.parse_args()

    cfg = json.load(open(a.config))
    keys = a.models.split(",") if a.models else list(cfg["models"])[:1]
    conds = a.conditions.split(",") if a.conditions else TIERS[a.tier]
    rows = [r for r in load_passages(a.data, a.limit) if r["condition"] in conds]
    if not a.skip_check and gate_malayalam(rows):
        sys.exit("Malayalam check failed; run check_malayalam.py --fix first (or --skip-check).")

    backends = {k: Backend(k, cfg["models"][k], cfg.get("temperature", 0.7),
                           cfg.get("max_tokens", 1500), a.mock) for k in keys}
    tasks = []
    for run in range(1, a.runs + 1):          # run index outermost: complete early
        for r in rows:
            for k in keys:
                out = Path(a.out) / k
                path = out / f"{r['passage_id']}__{r['condition']}__r{run}.json"
                if not path.exists():
                    tasks.append((k, r, run, path))
    print(f"{len(tasks)} runs to do (models={keys}, conditions={conds}, runs={a.runs})")
    if a.dry_run or not tasks:
        return
    for k in keys:
        (Path(a.out) / k).mkdir(parents=True, exist_ok=True)
        check_manifest(Path(a.out) / k, backends[k], a.force)

    def work(t):
        k, r, run, path = t
        be, t0 = backends[k], time.time()
        rec = run_pipeline(be, r["text"], r["condition"] == "EN")
        rec.update({"run_id": path.stem, "model_key": k, "passage_id": r["passage_id"],
                    "condition": r["condition"], "run": run, "set": r.get("set"),
                    "settings": be.settings(), "prompt_sha": PROMPT_SHA,
                    "latency_s": round(time.time() - t0, 2),
                    "timestamp_utc": dt.datetime.now(dt.timezone.utc).isoformat()})
        tmp = path.with_suffix(".tmp")
        tmp.write_text(json.dumps(rec, ensure_ascii=False, indent=1), encoding="utf-8")
        tmp.replace(path)
        return path.stem

    done = failed = 0
    with cf.ThreadPoolExecutor(a.workers) as ex:
        futs = {ex.submit(work, t): t for t in tasks}
        for f in cf.as_completed(futs):
            try:
                f.result(); done += 1
            except Exception as e:
                failed += 1
                with open(Path(a.out) / "errors.log", "a") as log:
                    log.write(f"{futs[f][3].stem}\t{type(e).__name__}: {e}\n")
            if (done + failed) % 10 == 0:
                print(f"  {done} done, {failed} failed")
    print(f"finished: {done} done, {failed} failed (see {a.out}/errors.log)")


if __name__ == "__main__":
    main()
